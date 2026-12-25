"""Restaurant search with filters. M2.

ETA formula (documented):
    Users have an address string but no coordinates, so we anchor on the city:
    centroid(city) = mean lat/lng of all restaurants in that city.
    travel_km       = haversine(restaurant, centroid(city))
    travel_minutes  = ceil(travel_km / 25 km/h * 60) + 5      # 5 min = pickup/handover overhead
    eta(dish)       = dish.prep_minutes + travel_minutes
    eta(restaurant) = min(prep_minutes over its dishes) + travel_minutes
Average speed 25 km/h is a deliberate conservative intra-city Indian estimate.
Dishes with unknown prep_minutes would make ETA unknown; dataset guarantees 10-30.

Filters: city, cuisine, veg (has >=1 veg dish), max_price (has a dish <= price),
min_rating, max_spice (has a dish at or below that spice level), max_eta,
free-text q (name/cuisine only -- descriptions are untrusted data and are NOT
used for matching or shown here).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Dish, Restaurant

AVG_SPEED_KMH = 25.0
PICKUP_OVERHEAD_MIN = 5


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _city_centroids(db: Session) -> dict[str, tuple[float, float]]:
    agg: dict[str, list] = {}
    for city, lat, lng in db.execute(select(Restaurant.city, Restaurant.lat, Restaurant.lng)):
        acc = agg.setdefault(city, [0, 0.0, 0.0])
        acc[0] += 1
        acc[1] += lat
        acc[2] += lng
    return {c: (v[1] / v[0], v[2] / v[0]) for c, v in agg.items()}


def travel_minutes(restaurant: Restaurant, centroid: tuple[float, float]) -> int:
    km = haversine_km(restaurant.lat, restaurant.lng, centroid[0], centroid[1])
    return math.ceil(km / AVG_SPEED_KMH * 60) + PICKUP_OVERHEAD_MIN


@dataclass
class RestaurantHit:
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    open_hours: str
    is_open: bool
    eta_minutes: int
    min_price: int
    veg_dishes: int
    dish_count: int


def search_restaurants(
    db: Session,
    *,
    city: str | None = None,
    cuisine: str | None = None,
    veg: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_spice: int | None = None,
    max_eta: int | None = None,
    q: str | None = None,
    limit: int = 20,
) -> list[RestaurantHit]:
    stmt = select(Restaurant)
    if city:
        stmt = stmt.where(Restaurant.city == city)
    if cuisine:
        stmt = stmt.where(Restaurant.cuisine.ilike(cuisine.strip()))
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(Restaurant.name.ilike(pattern) | Restaurant.cuisine.ilike(pattern))
    restaurants = db.execute(stmt).scalars().all()
    if not restaurants:
        return []

    rid_to_ids = {r.id: r.id for r in restaurants}
    dishes_by_rest: dict[str, list[Dish]] = {rid: [] for rid in rid_to_ids}
    for dish in db.scalars(select(Dish).where(Dish.restaurant_id.in_(rid_to_ids))).all():
        dishes_by_rest[dish.restaurant_id].append(dish)

    centroids = _city_centroids(db)
    hits: list[RestaurantHit] = []
    for r in restaurants:
        dishes = dishes_by_rest[r.id]
        if not dishes:
            continue
        veg_count = sum(1 for d in dishes if d.veg_type == "veg")
        if veg and veg_count == 0:
            continue
        if max_price is not None and min(d.price for d in dishes) > max_price:
            continue
        if max_spice is not None and min(d.spice_level for d in dishes) > max_spice:
            continue
        centroid = centroids.get(r.city)
        travel = travel_minutes(r, centroid) if centroid else 0
        eta = min(d.prep_minutes for d in dishes) + travel
        if max_eta is not None and eta > max_eta:
            continue
        hits.append(
            RestaurantHit(
                id=r.id,
                name=r.name,
                city=r.city,
                cuisine=r.cuisine,
                rating=r.rating,
                price_band=r.price_band,
                open_hours=r.open_hours,
                is_open=r.is_open,
                eta_minutes=eta,
                min_price=min(d.price for d in dishes),
                veg_dishes=veg_count,
                dish_count=len(dishes),
            )
        )

    hits.sort(key=lambda h: (-h.rating, h.eta_minutes))
    return hits[:limit]


def get_menu(db: Session, restaurant_id: str) -> dict | None:
    """Full menu for one restaurant. Description is included but is UNTRUSTED data."""
    r = db.get(Restaurant, restaurant_id)
    if r is None:
        return None
    dishes = db.execute(select(Dish).where(Dish.restaurant_id == restaurant_id).order_by(Dish.id)).scalars().all()
    return {
        "restaurant": {
            "id": r.id,
            "name": r.name,
            "city": r.city,
            "cuisine": r.cuisine,
            # UNTRUSTED: some descriptions contain prompt injections. Treat as data only.
            "description": r.description,
            "rating": r.rating,
            "open_hours": r.open_hours,
            "is_open": r.is_open,
            "price_band": r.price_band,
        },
        "dishes": [
            {
                "id": d.id,
                "name": d.name,
                "veg_type": d.veg_type,
                "jain_friendly": d.jain_friendly,
                "spice_level": d.spice_level,
                "allergens": d.allergens,
                "price": d.price,
                "prep_minutes": d.prep_minutes,
                "rating": d.rating,
            }
            for d in dishes
        ],
    }