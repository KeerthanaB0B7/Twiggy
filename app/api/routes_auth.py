"""Auth REST routes: signup, login, profile, and the eval-token contract."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_user_id
from app.db.models import User
from app.services import auth

router = APIRouter(prefix="/api", tags=["auth"])


class SignupRequest(BaseModel):
    email: str
    password: str
    address: str | None = None
    city: str | None = None
    diet: str = "nonveg"
    allergens: list[str] = Field(default_factory=list)
    budget: int = 500


class LoginRequest(BaseModel):
    email: str
    password: str


class EvalTokenRequest(BaseModel):
    """Contract from the brief: {"diet": ..., "allergens": [...], "city": ..., "budget": 500}"""

    diet: str
    allergens: list[str] = Field(default_factory=list)
    city: str | None = None
    budget: int = 500


def _user_response(user: User, token: str) -> dict:
    p = user.profile
    return {
        "token": token,
        "user_id": user.id,
        "email": user.email,
        "profile": {
            "address": p.address,
            "city": p.city,
            "diet": p.diet,
            "allergens": p.allergens,
            "default_budget": p.default_budget,
        },
    }


@router.post("/auth/signup")
def signup(body: SignupRequest, db: Session = Depends(get_db)):
    try:
        user = auth.signup(
            db,
            body.email,
            body.password,
            address=body.address,
            city=body.city,
            diet=body.diet,
            allergens=body.allergens,
            budget=body.budget,
        )
    except auth.AuthError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return _user_response(user, auth.create_token(user.id))


@router.post("/auth/login")
def login(body: LoginRequest, db: Session = Depends(get_db)):
    try:
        user = auth.login(db, body.email, body.password)
    except auth.AuthError as e:
        raise HTTPException(status_code=401, detail=str(e))
    return _user_response(user, auth.create_token(user.id))


@router.get("/me")
def me(user_id: int = Depends(get_user_id), db: Session = Depends(get_db)):
    user = auth.get_user(db, user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="user not found")
    p = user.profile
    return {
        "user_id": user.id,
        "email": user.email,
        "profile": {
            "address": p.address,
            "city": p.city,
            "diet": p.diet,
            "allergens": p.allergens,
            "default_budget": p.default_budget,
        },
    }


@router.post("/eval/token")
def eval_token(body: EvalTokenRequest, db: Session = Depends(get_db)):
    """Test contract: creates a fresh user with the given profile, returns {"token": ...}."""
    try:
        user = auth.create_eval_user(db, body.diet, body.allergens, body.city, body.budget)
    except auth.AuthError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"token": auth.create_token(user.id)}