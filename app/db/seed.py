"""Idempotent seed from data/twiggy_genie_v1.

Uses INSERT ... ON CONFLICT DO UPDATE so it is safe to run any number of times
(and fast against a remote database: two batched statements, no per-row round trips).

Run:  .venv/Scripts/python -m app.db.seed
Dataset text (names, descriptions) is stored verbatim as untrusted data.
"""
from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.db.models import Base, Dish, Restaurant
from app.db.session import SessionLocal, engine

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "twiggy_genie_v1"


def _upsert(db, model, rows: list[dict], pk: str, update_cols: list[str]) -> None:
    stmt = pg_insert(model).values(rows)
    stmt = stmt.on_conflict_do_update(index_elements=[pk], set_={c: stmt.excluded[c] for c in update_cols})
    db.execute(stmt)


def seed(db) -> None:
    restaurants = json.loads((DATA_DIR / "restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((DATA_DIR / "dishes.json").read_text(encoding="utf-8"))

    _upsert(
        db,
        Restaurant,
        restaurants,
        pk="id",
        update_cols=["name", "city", "cuisine", "description", "lat", "lng", "rating", "open_hours", "is_open", "price_band"],
    )
    _upsert(
        db,
        Dish,
        dishes,
        pk="id",
        update_cols=["restaurant_id", "name", "veg_type", "jain_friendly", "spice_level", "allergens", "price", "prep_minutes", "rating"],
    )
    db.commit()


def main() -> None:
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seed(db)
        r_ids = db.execute(select(Restaurant.id)).scalars().all()
        d_ids = db.execute(select(Dish.id)).scalars().all()
        print(f"in db: restaurants={len(r_ids)} (distinct {len(set(r_ids))}), dishes={len(d_ids)} (distinct {len(set(d_ids))})")
        assert len(set(r_ids)) == 120, "expected 120 restaurants"
        assert len(set(d_ids)) == 3000, "expected 3000 dishes"
        print("OK: counts match dataset (120 restaurants, 3000 dishes)")


if __name__ == "__main__":
    main()