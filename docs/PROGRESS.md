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

## Step 2: Database, seed and auth — DONE (approved 2026-12-25)
- `app/db/models.py`: users, profiles, restaurants, dishes, carts, cart_items, confirmations, orders, order_items. Dataset ids verbatim (Rxxx/Dxxxx); every cart/confirmation/order has `user_id`. JSON columns for allergens.
- `app/db/seed.py`: batched INSERT ... ON CONFLICT upsert (remote-DB friendly). Verified: 120 restaurants / 3000 dishes; second run creates no duplicates (~7s per run).
- `app/services/auth.py`: bcrypt password hashing, JWT (HS256, 7-day expiry) via PyJWT; profile = address/city/diet(veg|jain|eggetarian|nonveg)/allergens/default_budget.
- Routes: `POST /api/auth/signup`, `POST /api/auth/login`, `GET /api/me` (bearer), `POST /api/eval/token` per brief contract.
- Verified live: signup/login 200; wrong password 401; garbage token 401; invalid diet 400; two eval tokens resolved to two different users (ids 4 and 5) with their own profiles; all stored passwords are bcrypt hashes.
- Added pinned deps: bcrypt 5.1.0, pyjwt 2.15.1.

## Step 3: Commerce services and guardrails — BUILT, awaiting manual verification
- `app/services/guardrails.py`: allergen check (list + dish-name fail-safe, synonym normalisation), diet rules (fail-safe on unclear data), IST open-hours incl. overnight ranges.
- `app/services/search.py`: filters city/cuisine/veg/max_price/min_rating/max_spice/max_eta/q. ETA = min(prep) + travel; travel = ceil(km/25kmh*60)+5 from city centroid (haversine).
- `app/services/cart.py`: one cart/user, single-restaurant, set-quantity semantics (0 removes), cart hash, mutations invalidate pending confirmations.
- `app/services/orders.py`: preview (max_total refusal, budget flag, TTL), place (user-bound single-use confirmation, hash re-check, guardrail re-check, >Rs2000 needs acknowledge_high_value), track, cancel (PLACED/ACCEPTED only).
- `app/services/simulator.py`: PLACED→…→DELIVERED, SIMULATOR_STAGE_SECONDS configurable, background task + deterministic advance_once().
- REST routes `/api/restaurants/search`, `/api/restaurants/{id}/menu`, `/api/cart`, `/api/cart/items`, `/api/orders/preview`, `/api/orders`, `/api/orders/{id}`, cancel — all via services.
- Tests: `tests/test_commerce.py` 35 tests, in-memory SQLite (never main DB). All pass.
- Live smoke test on Neon: search → add → allergen trap rejected (Lemon Rice/peanut) → preview → place → reuse rejected → cancel. Found+fixed stale-cart-view bug (db.expire after commit).
- NOTE: JWT_SECRET in .env is only 13 bytes; PyJWT warns. Recommend ≥32 bytes.

## Step 4: MCP server and first deploy — DONE (deployed & verified live)
- `app/mcp/server.py`: MCPServer (official SDK v2 — FastMCP renamed), 8 tools with typed pydantic input fields + output models, user ONLY from bearer token, HTTP-level bearer gate (401 before protocol), ToolError so actionable reasons reach the model, DNS-rebinding host allowlist via MCP_ALLOWED_HOSTS.
- Mounted at /mcp via ASGI middleware (avoids Starlette 307 trailing-slash redirects).
- `scripts/mcp_smoke.py`: full client flow (SDK client) — 16/16 PASS locally incl. allergen trap, bad/reused confirmation rejection.
- Fixed: stale cart collections after clear (db.expire), confirmation used-flag flush order, tests aligned to production session settings.
- `render.yaml` prepared. Deploy steps for user.
- **Live:** https://twiggy-genie-j5so.onrender.com — /health OK (real Neon query), bearer gate 401s, smoke 16/16 PASS against production (commits c5a94ba, 5ea99cb, fa6923a).

## Step 5: Genie agent — BUILT, awaiting manual verification
- `app/agent/`: graph.py (LangGraph StateGraph + Command routing, MemorySaver checkpointer), llm.py (google-genai 3.12 async + retry/backoff), tools.py (7 tools = MCP minus place_order, untrusted-text markers), prompts.py.
- Confirmation in CODE: preview stores confirmation_id in state; deterministic yes/no gate; place_order only via explicit yes; >Rs2000 needs second yes.
- `POST /api/chat` + `scripts/genie_chat.py` terminal REPL.
- tests/test_agent.py: 11 tests w/ scripted fake LLM (all acceptance scenarios). Suite: 46 passed.
- Live Gemini verified: tool calls, injection resistance (R023), multi-turn memory.

## Step 6: Genie web app — BUILT, awaiting manual verification + redeploy
- `web/` Vite+React: signup/login+profile modal, streaming chat (SSE) with visible tool-call chips, Yes/No confirm buttons, live cart panel (auto-refresh + remove), orders panel w/ status + cancel. Mobile tabs <800px.
- Backend: `POST /api/chat/stream` (SSE via graph.astream updates), `PATCH /api/me`, FastAPI serves committed `web/dist` (Render has no Node) + SPA fallback.
- Verified locally: build ok, / serves index, assets 200, SSE stream real events w/ Gemini, PATCH /api/me ok, 46 tests pass.

## Next: Step 7 — Evals (M6, >=25/40 intents)