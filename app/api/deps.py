"""Shared FastAPI dependencies: DB session and authenticated user id."""
from __future__ import annotations

from typing import Iterator

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.services import auth


def get_db() -> Iterator[Session]:
    if SessionLocal is None:
        raise HTTPException(status_code=503, detail="database not configured")
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def bearer_token(request: Request) -> str:
    header = request.headers.get("Authorization", "")
    if not header.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    return header[7:].strip()


def get_user_id(token: str = Depends(bearer_token)) -> int:
    try:
        return auth.user_id_from_token(token)
    except auth.AuthError as e:
        raise HTTPException(status_code=401, detail=str(e))