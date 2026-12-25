"""Database engine and session factory (SQLAlchemy 2 + psycopg 3)."""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import get_settings

_settings = get_settings()

engine = create_engine(_settings.DATABASE_URL, pool_pre_ping=True) if _settings.DATABASE_URL else None

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False) if engine else None