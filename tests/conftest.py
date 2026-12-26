"""Test fixtures: an isolated in-memory SQLite DB (never the main Neon DB).

Commerce tests create rows directly (no bcrypt) to stay fast; auth itself was
verified end-to-end in Step 2 against the real service.
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Base, Dish, Profile, Restaurant, User


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    yield session
    session.close()


def make_user(db, *, diet="nonveg", allergens=None, budget=500, city="Bengaluru", address="HSR Layout") -> User:
    user = User(email=f"u-{uuid.uuid4().hex[:8]}@test.local", password_hash="!not-a-real-hash!")
    db.add(user)
    db.flush()
    db.add(
        Profile(
            user_id=user.id,
            address=address,
            city=city,
            diet=diet,
            allergens=allergens or [],
            default_budget=budget,
        )
    )
    db.commit()
    return user


def make_restaurant(db, rid="R900", *, city="Bengaluru", is_open=True, open_hours=None, **kw) -> Restaurant:
    if open_hours is None:
        # Default: open around the clock relative to now (IST), so guardrail tests
        # don't depend on the wall-clock time they run at.
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo

        now = datetime.now(ZoneInfo("Asia/Kolkata"))
        start = (now - timedelta(hours=1)).strftime("%H:%M")
        end = (now + timedelta(hours=1)).strftime("%H:%M")
        open_hours = f"{start}-{end}"
    r = Restaurant(
        id=rid,
        name=kw.get("name", f"Test Rest {rid}"),
        city=city,
        cuisine=kw.get("cuisine", "North Indian"),
        description=kw.get("description", "A test restaurant."),
        lat=kw.get("lat", 12.9716),
        lng=kw.get("lng", 77.5946),
        rating=kw.get("rating", 4.2),
        open_hours=open_hours,
        is_open=is_open,
        price_band=kw.get("price_band", 2),
    )
    db.add(r)
    db.commit()
    return r


def make_dish(db, did, restaurant, *, name=None, veg_type="veg", jain_friendly=False, spice=2,
              allergens=None, price=200, prep=15, rating=4.0) -> Dish:
    d = Dish(
        id=did,
        restaurant_id=restaurant.id,
        name=name or f"Dish {did}",
        veg_type=veg_type,
        jain_friendly=jain_friendly,
        spice_level=spice,
        allergens=allergens or [],
        price=price,
        prep_minutes=prep,
        rating=rating,
    )
    db.add(d)
    db.commit()
    return d