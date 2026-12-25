# Progress log

## Step 1: Setup — DONE (approved 2026-12-25)
- Scaffolded structure: `app/{main,config,db,services,api,mcp,agent}`, `web/`, `evals/`, `tests/`, `data/`, `docs/`.
- `requirements.txt` pinned to current PyPI versions (fastapi 0.168.5, uvicorn 0.58.0, sqlalchemy 2.1.10, psycopg[binary] 3.3.11, pydantic 2.14.4, pydantic-settings 2.16.4, httpx 0.29.0, mcp 2.4.1, langgraph 1.3.6, google-genai 3.12.0).
- `.gitignore`, `.env.example` (`DATABASE_URL` in `postgresql+psycopg://...?sslmode=require` form, `GEMINI_API_KEY`, `GEMINI_MODEL`, `JWT_SECRET`).
- `GET /health` runs `SELECT 1` against Neon; verified HTTP 200 `{"status":"healthy","database":"reachable"}`.
- Dataset in `data/twiggy_genie_v1/` (120 restaurants, 3000 dishes, 40 intents). 6 prompt injections found in restaurant descriptions (R023, R041, R058, R096, R111, R118).
- Assumptions accepted: ETA distance model to be proposed in Step 3; "spicy" = `spice_level >= 3`.
- Dataset oddities: `spice_level` includes 0; `price_band` only 1-3; two `open_hours` shapes incl. overnight `18:00-02:00`; no user coordinates in dataset.
- Pushed to https://github.com/KeerthanaB0B7/Twiggy.git (branch `main`).

## Next: Step 2 — Database, seed and auth