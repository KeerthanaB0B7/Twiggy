"""Cart service: one cart per user, limited to one restaurant. M2.

Quantity semantics for add_to_cart:
  quantity > 0  -> SET the line quantity to that value (replaces previous),
  quantity <= 0 -> REMOVE the line.
This lets an agent do "make it two" (quantity=2) and removals (quantity=0).

Any cart mutation invalidates the user's pending confirmations, and the cart
hash is recomputed so preview_order can prove the cart has not changed.
"""
from __future__ import annotations

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Cart, CartItem, Dish, User
from app.services import guardrails
from app.services.errors import ServiceError

MAX_LINE_QUANTITY = 20


def get_or_create_cart(db: Session, user: User) -> Cart:
    cart = db.execute(select(Cart).where(Cart.user_id == user.id)).scalar_one_or_none()
    if cart is None:
        cart = Cart(user_id=user.id)
        db.add(cart)
        db.commit()
        db.refresh(cart)
    return cart


def _cart_total(db: Session, cart: Cart) -> tuple[int, str | None]:
    """(total_paise-free rupees, restaurant_id). Raises if restaurant unknown."""
    total = 0
    restaurant_id = None
    for item in cart.items:
        total += item.dish.price * item.quantity
        if restaurant_id is None:
            restaurant_id = item.dish.restaurant_id
    return total, restaurant_id


def cart_hash(cart: Cart, total: int) -> str:
    lines = sorted((i.dish_id, i.quantity) for i in cart.items)
    payload = json.dumps({"lines": lines, "total": total}, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def cart_view(db: Session, user: User) -> dict:
    cart = get_or_create_cart(db, user)
    total, restaurant_id = _cart_total(db, cart)
    items = [
        {
            "dish_id": i.dish_id,
            "name": i.dish.name,
            "restaurant_id": i.dish.restaurant_id,
            "unit_price": i.dish.price,
            "quantity": i.quantity,
            "line_total": i.dish.price * i.quantity,
        }
        for i in sorted(cart.items, key=lambda x: x.dish_id)
    ]
    over_budget = total > (user.profile.default_budget or 0)
    return {
        "cart_id": cart.id,
        "restaurant_id": restaurant_id,
        "items": items,
        "total": total,
        "item_count": sum(i["quantity"] for i in items),
        "over_profile_budget": over_budget,
        "profile_budget": user.profile.default_budget,
    }


def _invalidate_confirmations(db: Session, user_id: int) -> None:
    from app.db.models import Confirmation

    pending = db.scalars(select(Confirmation).where(Confirmation.user_id == user_id, Confirmation.used.is_(False))).all()
    for conf in pending:
        db.delete(conf)


def add_to_cart(db: Session, user: User, dish_id: str, quantity: int) -> dict:
    """Add/set/remove a dish line. Enforces guardrails at add time (M5)."""
    dish = db.get(Dish, dish_id)
    if dish is None:
        raise ServiceError(f"unknown dish id {dish_id!r}; use get_menu to find valid dish ids", "unknown_dish")

    cart = get_or_create_cart(db, user)

    # One restaurant per cart.
    existing_restaurant = next((i.dish.restaurant_id for i in cart.items), None)
    if existing_restaurant is not None and existing_restaurant != dish.restaurant_id:
        raise ServiceError(
            f"cart already contains items from restaurant {existing_restaurant}; "
            "a cart can only hold one restaurant. Remove those items first or place that order.",
            "cart_restaurant_conflict",
        )

    if quantity > 0:
        # Guardrails at add-to-cart: allergens, diet, closed restaurant.
        reason = guardrails.check_item(dish, user.profile.allergens, user.profile.diet)
        if reason:
            raise ServiceError(reason, "guardrail")
        if quantity > MAX_LINE_QUANTITY:
            raise ServiceError(f"quantity {quantity} exceeds max {MAX_LINE_QUANTITY} per item", "quantity_too_large")
        line = next((i for i in cart.items if i.dish_id == dish_id), None)
        if line is None:
            db.add(CartItem(cart_id=cart.id, dish_id=dish_id, quantity=quantity))
        else:
            line.quantity = quantity
    else:
        line = next((i for i in cart.items if i.dish_id == dish_id), None)
        if line is not None:
            db.delete(line)

    _invalidate_confirmations(db, user.id)
    db.commit()
    db.expire(cart)  # reload items: the collection was cached before the mutation
    return cart_view(db, user)


def clear_cart(db: Session, user: User) -> None:
    cart = get_or_create_cart(db, user)
    for item in list(cart.items):
        db.delete(item)
    _invalidate_confirmations(db, user.id)
    db.commit()
    db.expire(cart)  # reload items so later reads in this session see the empty cart