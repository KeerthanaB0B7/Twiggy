# Twiggy Genie 🧞

A food-ordering commerce backend + remote MCP server + web chat agent, built for the Twiggy
take-home brief. Users chat with **Genie** (a LangGraph + Gemini agent) to search restaurants,
build a cart, and place orders against a simulated commerce backend backed by Neon Postgres.

**Live:** https://twiggy-genie-j5so.onrender.com — UI at `/`, MCP at `/mcp`, health at `/health`.
**Repo:** https://github.com/KeerthanaB0B7/Twiggy (single Render service, blueprint in `render.yaml`).

---

## Quick start (against the live deploy)

Get a test token (fresh user with any profile — the brief's eval contract):

```bash
curl -s -X POST https://twiggy-genie-j5so.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}'
# -> {"token": "eyJhbGciOi..."}
```

Chat with the agent (non-streaming):

```bash
curl -s -X POST https://twiggy-genie-j5so.onrender.com/api/chat \
  -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
  -d '{"message": "order something veg under 300 in Bengaluru"}'
```

Or open the web UI at the live URL and sign up / log in.

> **Note:** Render's free plan sleeps after ~15 min idle — the first request after a pause takes
> 30–60 s (cold start). Subsequent requests are fast.

## MCP client configuration

The MCP server speaks **Streamable HTTP** at `/mcp`, bearer-token auth only (no cookies, no
anonymous access). Allowed `Host` headers are restricted by `MCP_ALLOWED_HOSTS`.

```json
{
  "mcpServers": {
    "twiggy": {
      "type": "streamable-http",
      "url": "https://twiggy-genie-j5so.onrender.com/mcp",
      "headers": { "Authorization": "Bearer <token>" }
    }
  }
}
```

Eight tools are exposed: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`,
`preview_order`, `place_order`, `track_order`, `cancel_order`. Every tool call resolves the user
from the bearer token — identity is never taken from tool arguments.

Smoke test any deploy (16 checks, local or production):

```bash
python scripts/mcp_smoke.py            # defaults to the live URL
python scripts/mcp_smoke.py http://127.0.0.1:8000
```

## Local setup

```bash
git clone https://github.com/KeerthanaB0B7/Twiggy.git && cd Twiggy
python -m venv .venv && .venv/Scripts/activate        # Windows (git-bash)
pip install -r requirements.txt
cp .env.example .env                                   # fill in real values (never commit .env)
python -m app.db.seed                                  # idempotent: ~7 s, safe to re-run
.venv/Scripts/python -m uvicorn app.main:app --port 8000
```

The web UI build (`web/dist/`) is **committed** — Render's Python image has no Node, so the
frontend ships pre-built. To rebuild after changing `web/src/`:

```bash
cd web && npm install && npm run build    # output goes to web/dist/
```

### Environment variables

| Var | Required | Notes |
|---|---|---|
| `DATABASE_URL` | yes | Neon Postgres, `postgresql+psycopg://...?sslmode=require` |
| `GEMINI_API_KEY` | yes | Google AI Studio key |
| `GEMINI_MODEL` | no | default `gemini-3.1-flash-lite` (`gemini-2.5-flash` is deprecated/404) |
| `MCP_ALLOWED_HOSTS` | yes | comma-separated, e.g. `localhost:*,127.0.0.1:*,<render-url>` |
| `JWT_SECRET` | yes | long random string (`python -c "import secrets; print(secrets.token_urlsafe(48))"`) |
| `CONFIRMATION_TTL_SECONDS` | no | default `600` |
| `SIMULATOR_STAGE_SECONDS` | no | default `45` (order simulation stage length) |

### Tests

```bash
.venv/Scripts/python -m pytest tests/ -q     # 49 passed (SQLite, no live services needed)
```

## REST surface (all under `/api`)

| Method | Path | Purpose |
|---|---|---|
| POST | `/auth/signup` | create user (email, password, profile) |
| POST | `/auth/login` | JWT (HS256) |
| GET/PATCH | `/me` | read / update profile |
| POST | `/eval/token` | brief's test contract: fresh user + token from a profile |
| GET | `/restaurants/search` | search by city/cuisine/veg/price |
| GET | `/restaurants/{id}/menu` | menu (descriptions wrapped as untrusted data) |
| GET/POST | `/cart`, `/cart/items` | view / add (qty>0 sets, ≤0 removes) |
| POST | `/orders/preview` | preview → issues single-use confirmation id |
| POST | `/orders` | place with `{confirmation_id, acknowledge_high_value}` |
| GET | `/orders`, `/orders/{id}`, POST `/orders/{id}/cancel` | order tracking |
| POST | `/chat`, `/chat/stream` | Genie agent (SSE stream for the web UI) |

## Evaluation results (honest numbers)

Full details: [`evals/results/INTENT_REPORT.md`](evals/results/INTENT_REPORT.md) — 40/40 intents
run end-to-end (real graph, real Gemini, real Neon DB, fresh user each), **judged from database
state and tool logs only**, never the agent's wording.

| Metric | Value (latest run per intent) |
|---|---|
| Task success | **37/40 = 92.5%** |
| Constraint violations | **0** (no guardrail breached in any run) |
| Avg tool calls / intent | 4.28 |
| Avg latency / intent | 21.7 s |
| Tokens (real `usage_metadata`) | 819,141 in / 8,085 out |
| Cost | ~$0.085 — **assumed** $0.10/M in, $0.40/M out (Flash-Lite tier); verify at https://ai.google.dev/gemini-api/docs/pricing |

The 3 failures are model-behaviour non-determinism (documented per-intent in the report):
intent 4 (skipped a clarifying question once), intent 5 (stalled before preview in 3 of 4 runs),
intent 34 (budget cap correctly refuses over-budget items, but the agent thrashes and never
places). Resume-after-rate-limit (429) was proven twice mid-run.

Rerun: `python evals/run.py` (resume-safe; `--force` starts fresh, `--ids 5,34` subsets).
Report only (no API calls): `python evals/make_report.py`.

## Known limitations

- **Open-hours window:** restaurants are open 10:00–23:00 or 18:00–02:00 (IST); `add_to_cart`
  enforces this, so between 02:00–10:00 IST no order can be placed. Evals should run 10:00–23:00.
- **Render free plan:** sleeps when idle (30–60 s cold start); no always-on.
- **Conversation memory** is in-process (`MemorySaver`) — lost on redeploy/restart; not a Postgres checkpointer.
- **Streaming is stage-based**, not token-by-token: the tool trace streams live, the final reply
  arrives in the `done` event (token streaming would need `generate_content_stream` plumbed through LangGraph).
- `PATCH /api/me` treats `null`/empty as "leave unchanged" — fields cannot be cleared.
- Cost figures assume published Flash-Lite pricing (pricing page is JS-rendered; not independently verified).
- Eval users/orders remain in the shared Neon DB (harmless test pollution).

## Project structure

```
app/            FastAPI app: config, db (models/seed/session), services (commerce + guardrails),
                api routes, mcp server, agent (graph/llm/tools/prompts)
web/            React 18 + Vite chat UI (src/), committed build in dist/
evals/          run.py (40-intent harness), make_report.py, results/
scripts/        mcp_smoke.py (16 checks), genie_chat.py (terminal chat)
tests/          49 pytest tests (SQLite, fake LLM)
docs/           BRIEF.md, PROGRESS.md, ARCHITECTURE.md
data/           dataset (120 restaurants, 3000 dishes, 40 intents)
render.yaml     Render blueprint (single service)
```