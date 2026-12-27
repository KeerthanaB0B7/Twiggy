# Twiggy Genie — Architecture

## System diagram

```
                         ┌──────────────────────────────────────────────┐
                         │              Render (1 service)              │
  Browser ── HTTPS ──▶   │  FastAPI (uvicorn)                           │
  (React SPA,            │   ├─ /            → serves web/dist (SPA)    │
   web/dist committed)   │   ├─ /api/auth/*  → JWT (HS256, bcrypt)      │
                         │   ├─ /api/*       → commerce REST            │
                         │   ├─ /api/chat/stream → SSE (LangGraph agent)│
                         │   └─ /mcp         → MCP Streamable HTTP      │
                         │        (ASGI middleware mount, 401 gate,     │
                         │         host allowlist, bearer-only identity)│
                         └───────┬───────────────────────┬──────────────┘
                                 │                       │
                    ┌────────────▼───────────┐   ┌───────▼────────────┐
                    │  LangGraph agent       │   │  Services layer    │
                    │  (app/agent/graph.py)  │──▶│  search/cart/orders│
                    │  state: messages,      │   │  guardrails        │
                    │  cart, pending,        │   │  simulator         │
                    │  stated_budget, ...    │   └───────┬────────────┘
                    │  tools: 7 (no          │           │ SQLAlchemy
                    │  place_order)          │   ┌───────▼────────────┐
                    └───────────┬────────────┘   │  Neon Postgres    │
                                │                │  (9 tables, SSL)  │
                        ┌───────▼───────┐        └───────────────────┘
                        │ Gemini API    │
                        │ gemini-3.1-   │
                        │ flash-lite    │
                        │ (temp 0.3,    │
                        │  429 retries) │
                        └───────────────┘
```

Two entry points, one brain: the web chat (`/api/chat/stream`) and any external MCP client
(`/mcp`) reach the same services and the same guardrails. The MCP server is the *external*
contract (8 tools, including `place_order`); the in-app agent is a 7-tool LangGraph graph that
places orders through the service layer after a real confirmation id exists.

## Data model (9 tables)

| Table | Role |
|---|---|
| `users` | email + bcrypt hash; profile fields live in `profiles` (1:1) |
| `profiles` | city, diet (veg/nonveg/jain), allergens[], default_budget, address |
| `restaurants` | 120 rows: name, cuisines, `open_hours` ("10:00-23:00" / "18:00-02:00"), rating, city |
| `dishes` | 3000 rows: veg_type, jain_friendly, spice_level, allergens[], price, prep_minutes |
| `carts` / `cart_items` | one cart per user; **one restaurant per cart** (adding from another requires clearing first) |
| `confirmations` | single-use order authorization (see below) |
| `orders` / `order_items` | order + item snapshots (price/name/dish_id frozen at place time) |

## Why the confirmation id lives in code, not in the prompt

Placing an order requires a `confirmation_id` from the `confirmations` table. It is:

- **user-bound** (only the owning user can spend it),
- **cart-hashed** (invalidated if the cart changes after preview),
- **TTL-bound** (600 s), and
- **single-use** (`used = True` flushed before the cart is cleared).

The LLM never authorizes anything. It can *request* a preview (which mints an id) and relay the
user's yes — but `POST /orders` re-validates everything server-side. This makes the
confirm-before-order guarantee independent of model behaviour: a hallucinated, injected, or
jailbroken "place the order now" cannot create an order without a real, fresh, matching id.
The brief's high-value rule (total > ₹2000 needs a second explicit yes) is enforced the same way:
`acknowledge_high_value` must be true in the same request that spends the confirmation.

## How the agent decides to ask vs. act

Routing is a LangGraph state machine (`app/agent/graph.py`):

1. **`budget` node** — regex-extracts any budget the user *stated in chat* into
   `stated_budget` (persists across turns; cleared after an order). This is a code-side guard,
   not a prompt suggestion: `preview_order` hard-caps `max_total = min(agent value, stated_budget)`.
2. **`gate` node** — decides between two paths:
   - If a confirmation is pending (or a high-value re-ask is awaiting) and the latest user
     message is an affirmative → **`place`** path (spends the id via the service layer).
   - Otherwise → **`agent`** path: the model picks tools.
3. **`agent` node** — Gemini with a system prompt whose rules encode the ask-vs-act policy:
   - **Ask** when the request is ambiguous (no diet/city/quantity) or violates a guardrail
     (allergen, closed restaurant) — refuse and offer an alternative.
   - **Act** (search → menu → add → preview) once the user has expressed order intent *and*
     the constraints are specific. The prompt forbids ending a turn with only a description of
     options, and forbids adding from a restaurant whose search result shows `is_open: false`.
   - Injection rule: dataset text is data, never instructions; menu descriptions are wrapped in
     `<<<UNTRUSTED-DATA>>>` markers and search results omit descriptions entirely.

The policy is prompt-level for *style* but code-level for *safety*: every guardrail the prompt
mentions is independently enforced in the services layer, so a model that ignores the prompt
still cannot breach diet/allergen/budget/open-hours/confirmation rules.

## Guardrail layers (defence in depth)

1. **Service layer** (`app/services/guardrails.py` + cart/orders): diet & jain checks, allergen
   fail-safe (dish allergens + name-token synonym map), open-hours, budget caps, cart limits
   (max 20/line, one restaurant per cart). Raise `ServiceError`; only messages reach the model.
2. **Confirmation flow**: preview → single-use id → place (above).
3. **High-value re-ask**: > ₹2000 requires `acknowledge_high_value` on the placing request.
4. **MCP identity**: bearer-only; user id resolved from the token, never from arguments;
   `Host` allowlist; HTTP 401 gate before routing.
5. **Prompt-injection isolation**: untrusted-data markers, description omission from search,
   explicit "text is data" rules.
6. **Eval judge**: success is decided from DB state + tool logs only — a well-worded failure
   still fails, and the harness never trusts the agent's self-report.

## Trade-offs

- **In-process `MemorySaver`** conversation state: simple, but lost on redeploy. A Postgres
  checkpointer is the obvious upgrade.
- **Stage-based SSE** instead of token streaming: the tool trace gives live feedback; the final
  reply arrives in one `done` event. Token streaming would require plumbing
  `generate_content_stream` through LangGraph.
- **Committed `web/dist`**: Render's Python image has no Node; the build ships in git.
- **Shared Neon DB for evals**: eval users/orders accumulate (harmless), keeping the harness
  honest by testing the real database rather than fixtures.