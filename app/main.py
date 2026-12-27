"""Twiggy Genie: FastAPI entrypoint. One service serves REST, /mcp and the built UI."""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response

from app.api.routes_auth import router as auth_router
from app.api.routes_chat import router as chat_router
from app.api.routes_commerce import router as commerce_router
from app.db.models import Base
from app.db.session import engine
from app.mcp.server import MCPDispatchMiddleware, build_mcp_app, mcp
from app.services import simulator


@asynccontextmanager
async def lifespan(app: FastAPI):
    if engine is not None:
        Base.metadata.create_all(engine)
    simulator.start_background()
    async with mcp.session_manager.run():
        yield
    await simulator.stop_background()


app = FastAPI(title="Twiggy Genie", version="0.5.0", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(commerce_router)
app.include_router(chat_router)

# Streamable HTTP MCP endpoint at /mcp, bearer-token gated.
app.add_middleware(MCPDispatchMiddleware, mcp_app=build_mcp_app())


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
    except Exception:  # pragma: no cover - health check
        response.status_code = 503
        return {"status": "unhealthy", "database": "unreachable"}