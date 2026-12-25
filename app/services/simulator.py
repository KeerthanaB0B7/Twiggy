"""Order-status simulator: drives PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED.

Speed is configurable: SIMULATOR_STAGE_SECONDS in .env = how long each stage lasts
(default 45s). advance_once() moves every active order whose updated_at is older
than one stage interval to its next stage. A background asyncio task runs it
every few seconds while the app is up (started in app/main.py); tests call
advance_once() directly for deterministic behaviour.

CANCELLED and DELIVERED are terminal and never advanced.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import ORDER_STATUSES, Order
from app.db.session import SessionLocal

TERMINAL = ("DELIVERED", "CANCELLED")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def next_status(status: str) -> str | None:
    if status in TERMINAL or status not in ORDER_STATUSES:
        return None
    i = ORDER_STATUSES.index(status)
    return ORDER_STATUSES[i + 1] if i + 1 < len(ORDER_STATUSES) else None


def advance_once(db: Session, stage_seconds: int | None = None) -> int:
    """Advance all due orders one stage. Returns number of orders advanced."""
    if stage_seconds is None:
        stage_seconds = get_settings().SIMULATOR_STAGE_SECONDS
    now = _utcnow()
    advanced = 0
    orders = db.scalars(
        select(Order).where(Order.status.not_in(TERMINAL))
    ).all()
    for order in orders:
        nxt = next_status(order.status)
        if nxt is None:
            continue
        if _as_utc(order.updated_at) <= now - timedelta(seconds=stage_seconds):
            order.status = nxt
            order.updated_at = now
            advanced += 1
    db.commit()
    return advanced


_task: asyncio.Task | None = None


async def _loop() -> None:
    while True:
        try:
            if SessionLocal is not None:
                with SessionLocal() as db:
                    advance_once(db)
        except Exception:
            pass  # a health endpoint reports DB state; the loop must not die
        await asyncio.sleep(3)


def start_background() -> None:
    global _task
    if SessionLocal is not None and _task is None:
        _task = asyncio.create_task(_loop())


async def stop_background() -> None:
    global _task
    if _task is not None:
        _task.cancel()
        try:
            await _task
        except asyncio.CancelledError:
            pass
        _task = None