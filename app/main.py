"""Twiggy Genie: FastAPI entrypoint. One service serves REST, /mcp and the built UI."""
from fastapi import FastAPI, Response

from app.db.session import engine

app = FastAPI(title="Twiggy Genie", version="0.1.0")


@app.get("/health")
def health(response: Response):
    """Reports whether the database is reachable (runs a real query)."""
    if engine is None:
        response.status_code = 503
        return {"status": "unhealthy", "database": "not configured (set DATABASE_URL in .env)"}
    try:
        from sqlalchemy import text

        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "healthy", "database": "reachable"}
    except Exception as exc:  # pragma: no cover - health check
        response.status_code = 503
        return {"status": "unhealthy", "database": f"unreachable: {type(exc).__name__}"}