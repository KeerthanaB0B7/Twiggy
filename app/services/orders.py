"""Order lifecycle: preview -> confirm -> place -> track -> cancel. M2/M3/M5.

Confirmation rules (the confirmation id lives in CODE, never in the prompt):
- preview_order issues a confirmation bound to (user, cart hash, total) with an
  expiry. Single use.
- Any cart change deletes pending confirmations (see cart._invalidate_confirmations)
  and place_order re-checks the hash, so a changed cart can never be placed.
- place_order NEVER succeeds without a valid, unexpired confirmation from
  preview_order, re-runs all guardrails, and requires acknowledge_high_value=true
  for totals above the high-value threshold (default Rs 2,000).
- Stated budget: preview accepts optional max_total and refuses to issue a
  confirmation above it. Totals above the profile budget are flagged.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Cart, Confirmation, Order, OrderItem, User
from app.services import cart as cart_service
from app.services import guardrails
from app.services.errors import ServiceError

HIGH_VALUE_THRESHOLD = 2000  # rupees; above this, placement needs explicit ack
CANCELLABLE_STATUSES = ("PLACED", "ACCEPTED")
LIFECYCLE = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime) -> datetime:
    """SQLite returns naive datetimes; treat them as UTC."""
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _recheck_guardrails(db: Session, user: User, c: Cart) -> int:
    """Re-run every guardrail on the current cart; return total. Raises ServiceError."""
    total = 0
    for item in c.items:
        reason = guardrails.check_item(item.dish, user.profile.allergens, user.profile.diet)
        if reason:
            raise ServiceError(reason, "guardrail")
        total += item.dish.price * item.quantity
    return total


def preview_order(db: Session, user: User, max_total: int | None = None) -> dict:
    """Issue a confirmation id for the current cart. Never places an order."""
    c = cart_service.get_or_create_cart(db, user)
    if not c.items:
        raise ServiceError("cart is empty; add items before previewing", "empty_cart")

    total = _recheck_guardrails(db, user, c)

    if max_total is not None:
        if total > max_total:
            raise ServiceError(
                f"cart total Rs {total} is above the stated budget of Rs {max_total}; "
                "remove items or raise the budget",
                "over_budget",
            )

    ttl = get_settings().CONFIRMATION_TTL_SECONDS
    conf = Confirmation(
        user_id=user.id,
        cart_id=c.id,
        cart_hash=cart_service.cart_hash(c, total),
        total=total,
        expires_at=_utcnow() + timedelta(seconds=ttl),
    )
    db.add(conf)
    db.commit()
    db.refresh(conf)

    warnings = []
    if total > (user.profile.default_budget or 0):
        warnings.append(f"total Rs {total} is above your default budget of Rs {user.profile.default_budget}")
    if total > HIGH_VALUE_THRESHOLD:
        warnings.append(f"total Rs {total} is above Rs {HIGH_VALUE_THRESHOLD}; placement requires explicit high-value acknowledgement")

    return {
        "confirmation_id": conf.id,
        "total": total,
        "expires_at": conf.expires_at.isoformat(),
        "restaurant_id": c.items[0].dish.restaurant_id,
        "item_count": sum(i.quantity for i in c.items),
        "warnings": warnings,
        "next_step": "show this cart to the user and wait for an explicit yes before calling place_order",
    }


def place_order(db: Session, user: User, confirmation_id: str, acknowledge_high_value: bool = False) -> dict:
    """Place the order. Requires a valid, unexpired, single-use confirmation id."""
    conf = db.get(Confirmation, confirmation_id)
    if conf is None or conf.user_id != user.id:
        raise ServiceError("unknown confirmation id; call preview_order first", "bad_confirmation")
    if conf.used:
        raise ServiceError("this confirmation was already used; call preview_order again", "confirmation_used")
    if _as_utc(conf.expires_at) < _utcnow():
        conf.used = True
        db.commit()
        raise ServiceError("confirmation expired; call preview_order again", "confirmation_expired")

    c = cart_service.get_or_create_cart(db, user)
    if not c.items:
        raise ServiceError("cart is empty", "empty_cart")
    if conf.cart_hash != cart_service.cart_hash(c, conf.total):
        raise ServiceError("cart changed since preview; call preview_order again", "cart_changed")

    total = _recheck_guardrails(db, user, c)

    if total > HIGH_VALUE_THRESHOLD and not acknowledge_high_value:
        raise ServiceError(
            f"total Rs {total} is above Rs {HIGH_VALUE_THRESHOLD}. Ask the user to confirm the high value, "
            "then place the order with acknowledge_high_value=true",
            "high_value_not_acknowledged",
        )

    order = Order(
        user_id=user.id,
        restaurant_id=c.items[0].dish.restaurant_id,
        status="PLACED",
        total=total,
        delivery_address=user.profile.address,
    )
    db.add(order)
    db.flush()
    for item in c.items:
        db.add(
            OrderItem(
                order_id=order.id,
                dish_id=item.dish_id,
                name=item.dish.name,
                unit_price=item.dish.price,
                quantity=item.quantity,
            )
        )
    conf.used = True
    db.flush()  # make 'used' visible before clear_cart's unused-confirmation sweep
    cart_service.clear_cart(db, user)
    db.commit()
    db.refresh(order)
    return order_view(order)


def _order_to_view(order: Order) -> dict:
    return {
        "order_id": order.id,
        "restaurant_id": order.restaurant_id,
        "status": order.status,
        "total": order.total,
        "placed_at": order.placed_at.isoformat() if order.placed_at else None,
        "updated_at": order.updated_at.isoformat() if order.updated_at else None,
        "delivery_address": order.delivery_address,
        "items": [
            {"dish_id": i.dish_id, "name": i.name, "unit_price": i.unit_price, "quantity": i.quantity}
            for i in order.items
        ],
    }


def order_view(order: Order) -> dict:
    return _order_to_view(order)


def get_order(db: Session, user: User, order_id: str) -> dict:
    order = db.get(Order, order_id)
    if order is None or order.user_id != user.id:
        raise ServiceError("order not found", "not_found")
    return _order_to_view(order)


def list_orders(db: Session, user: User, limit: int = 20) -> list[dict]:
    orders = db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.placed_at.desc()).limit(limit)).all()
    return [_order_to_view(o) for o in orders]


def cancel_order(db: Session, user: User, order_id: str) -> dict:
    order = db.get(Order, order_id)
    if order is None or order.user_id != user.id:
        raise ServiceError("order not found", "not_found")
    if order.status not in CANCELLABLE_STATUSES:
        raise ServiceError(
            f"order is {order.status}; cancellation is only allowed in {CANCELLABLE_STATUSES}",
            "not_cancellable",
        )
    order.status = "CANCELLED"
    db.commit()
    db.refresh(order)
    return _order_to_view(order)