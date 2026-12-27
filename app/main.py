"""Twiggy Genie: FastAPI entrypoint. One service serves REST, /mcp and the built UI."""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.responses import FileResponse, HTMLResponse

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


# ---------- built React UI (web/dist, committed so Render needs no Node) ----------

WEB_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"


@app.get("/{full_path:path}", include_in_schema=False)
async def spa(full_path: str):
    """Serve static assets if they exist, otherwise the SPA index (client-side routing)."""
    if not WEB_DIST.is_dir():
        return HTMLResponse(
            "<h1>Twiggy Genie</h1><p>UI not built. Run: npm --prefix web install && npm --prefix web run build</p>",
            status_code=200,
        )
    candidate = (WEB_DIST / full_path).resolve()
    # Path-traversal guard: candidate must stay inside WEB_DIST.
    if candidate.is_file() and candidate.is_relative_to(WEB_DIST.resolve()):
        return FileResponse(candidate)
    return FileResponse(WEB_DIST / "index.html")