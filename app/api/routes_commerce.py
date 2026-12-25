"""Commerce REST routes. All business rules live in app/services; these are thin wrappers.

The same services back the MCP tools (Step 4) and the agent (Step 5).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_user_id
from app.db.models import User
from app.services import auth, cart as cart_service, orders as order_service, search as search_service
from app.services.errors import ServiceError

router = APIRouter(prefix="/api", tags=["commerce"])


def _db_user(user_id: int, db: Session) -> User:
    user = auth.get_user(db, user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="user not found")
    return user


def _handle(fn_err):
    raise HTTPException(status_code=400, detail=fn_err.message)


@router.get("/restaurants/search")
def search(
    city: str | None = None,
    cuisine: str | None = None,
    veg: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_spice: int | None = None,
    max_eta: int | None = None,
    q: str | None = None,
    limit: int = Query(default=20, le=50),
    user_id: int = Depends(get_user_id),
    db: Session = Depends(get_db),
):
    _db_user(user_id, db)
    hits = search_service.search_restaurants(
        db, city=city, cuisine=cuisine, veg=veg, max_price=max_price,
        min_rating=min_rating, max_spice=max_spice, max_eta=max_eta, q=q, limit=limit,
    )
    return {"results": [h.__dict__ for h in hits]}


@router.get("/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, user_id: int = Depends(get_user_id), db: Session = Depends(get_db)):
    _db_user(user_id, db)
    m = search_service.get_menu(db, restaurant_id)
    if m is None:
        raise HTTPException(status_code=404, detail=f"unknown restaurant {restaurant_id!r}")
    return m


class AddItemRequest(BaseModel):
    dish_id: str
    quantity: int = 1


@router.get("/cart")
def view_cart(user_id: int = Depends(get_user_id), db: Session = Depends(get_db)):
    user = _db_user(user_id, db)
    return cart_service.cart_view(db, user)


@router.post("/cart/items")
def add_item(body: AddItemRequest, user_id: int = Depends(get_user_id), db: Session = Depends(get_db)):
    user = _db_user(user_id, db)
    try:
        return cart_service.add_to_cart(db, user, body.dish_id, body.quantity)
    except ServiceError as e:
        _handle(e)


@router.post("/orders/preview")
def preview(body: dict | None = None, user_id: int = Depends(get_user_id), db: Session = Depends(get_db)):
    user = _db_user(user_id, db)
    max_total = (body or {}).get("max_total")
    try:
        return order_service.preview_order(db, user, max_total=max_total)
    except ServiceError as e:
        _handle(e)


class PlaceOrderRequest(BaseModel):
    confirmation_id: str
    acknowledge_high_value: bool = False


@router.post("/orders")
def place(body: PlaceOrderRequest, user_id: int = Depends(get_user_id), db: Session = Depends(get_db)):
    user = _db_user(user_id, db)
    try:
        return order_service.place_order(db, user, body.confirmation_id, body.acknowledge_high_value)
    except ServiceError as e:
        _handle(e)


@router.get("/orders")
def orders(user_id: int = Depends(get_user_id), db: Session = Depends(get_db)):
    user = _db_user(user_id, db)
    return {"orders": order_service.list_orders(db, user)}


@router.get("/orders/{order_id}")
def track(order_id: str, user_id: int = Depends(get_user_id), db: Session = Depends(get_db)):
    user = _db_user(user_id, db)
    try:
        return order_service.get_order(db, user, order_id)
    except ServiceError as e:
        raise HTTPException(status_code=404, detail=e.message)


@router.post("/orders/{order_id}/cancel")
def cancel(order_id: str, user_id: int = Depends(get_user_id), db: Session = Depends(get_db)):
    user = _db_user(user_id, db)
    try:
        return order_service.cancel_order(db, user, order_id)
    except ServiceError as e:
        _handle(e)