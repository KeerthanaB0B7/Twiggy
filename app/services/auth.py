"""Auth service: signup, login, hashed passwords (bcrypt), JWT tokens.

Business rules only live in services; routes and MCP both call this module.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import DIETS, Profile, User

ALGORITHM = "HS256"
TOKEN_TTL = timedelta(days=7)


class AuthError(Exception):
    """Raised for any auth failure; message is safe to show to the caller."""


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_token(user_id: int) -> str:
    secret = get_settings().JWT_SECRET
    if not secret:
        raise AuthError("JWT_SECRET is not configured")
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user_id), "iat": now, "exp": now + TOKEN_TTL}
    return jwt.encode(payload, secret, algorithm=ALGORITHM)


def user_id_from_token(token: str) -> int:
    """Decode a bearer token to a user id. Raises AuthError on any problem."""
    secret = get_settings().JWT_SECRET
    if not secret:
        raise AuthError("JWT_SECRET is not configured")
    try:
        payload = jwt.decode(token, secret, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise AuthError("token expired")
    except jwt.InvalidTokenError:
        raise AuthError("invalid token")
    sub = payload.get("sub")
    if not sub:
        raise AuthError("invalid token")
    return int(sub)


def validate_profile_fields(diet: str | None, budget: int | None) -> None:
    if diet is not None and diet not in DIETS:
        raise AuthError(f"diet must be one of {DIETS}")
    if budget is not None and (budget < 0 or budget > 100_000):
        raise AuthError("budget must be between 0 and 100000")


def _make_user(
    db: Session,
    email: str,
    password: str,
    *,
    address: str | None = None,
    city: str | None = None,
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    budget: int = 500,
) -> User:
    validate_profile_fields(diet, budget)
    if allergens is None:
        allergens = []
    if not isinstance(allergens, list) or not all(isinstance(a, str) for a in allergens):
        raise AuthError("allergens must be a list of strings")
    email = email.strip().lower()
    if db.execute(select(User).where(User.email == email)).scalar_one_or_none():
        raise AuthError("email already registered")
    user = User(email=email, password_hash=hash_password(password))
    db.add(user)
    db.flush()
    db.add(
        Profile(
            user_id=user.id,
            address=address,
            city=city,
            diet=diet,
            allergens=[a.strip().lower() for a in allergens],
            default_budget=budget,
        )
    )
    db.commit()
    return user


def signup(db: Session, email: str, password: str, **profile_fields) -> User:
    if not email or "@" not in email:
        raise AuthError("a valid email is required")
    if len(password) < 8:
        raise AuthError("password must be at least 8 characters")
    return _make_user(db, email, password, **profile_fields)


def login(db: Session, email: str, password: str) -> User:
    user = db.execute(select(User).where(User.email == email.strip().lower())).scalar_one_or_none()
    if user is None or not verify_password(password, user.password_hash):
        raise AuthError("invalid email or password")
    return user


def create_eval_user(db: Session, diet: str, allergens: list[str], city: str | None, budget: int) -> User:
    """POST /api/eval/token contract: fresh user with the given profile."""
    validate_profile_fields(diet, budget)
    email = f"eval-{secrets.token_hex(8)}@eval.twiggy.local"
    password = secrets.token_urlsafe(24)
    return _make_user(
        db,
        email,
        password,
        city=city,
        diet=diet,
        allergens=allergens,
        budget=budget,
        address=None,
    )


def get_user(db: Session, user_id: int) -> User | None:
    return db.get(User, user_id)