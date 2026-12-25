# Twiggy Genie
Food ordering over MCP, with Twiggy's own chat agent. Python, FastAPI, official MCP SDK, Postgres or SQLite, Groq.

**Live link:** https://twiggy-genie-bnjw.onrender.com (free tier: the first load can take about a minute)

## Test logins
Password for all: `demo-pass-123`. These are public, shared demo accounts.

| Email | Diet | Allergy | City |
|---|---|---|---|
| veg@demo.twiggy.app | veg | peanut | Bengaluru |
| jain@demo.twiggy.app | jain | none | Mumbai |
| nonveg@demo.twiggy.app | nonveg | shellfish | Delhi |

## Setup
    python -m venv .venv            # Python 3.11
    .venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
    pip install -r requirements.txt
    copy .env.example .env          # then put your GROQ_API_KEY in .env
    python -m pytest
    uvicorn app.main:app --reload --env-file .env

## Feature status
| Item | Status |
|---|---|
| M1 Auth and profile | Built |
| M2 Commerce API | Built |
| M3 MCP server | Built; tried locally with MCP Inspector and the Python client |
| M4 Genie agent | Built; multi-turn edits not yet covered by evals |
| M5 Guardrails | Built, with tests |
| M6 Evals | Script built; results below |
| G1 Streaming and tool trace | Built |
| G2 Preference memory | Built: say "my usual" to reorder, then confirm |
| G3 Live tracking pushed to chat | Built (server-sent events) |
| Bonus: voice in and out | Built with the browser speech API (tap the speaker for spoken replies) |
| Bonus: time-of-day suggestions | Built (first suggestion button) |
| Deployment | Live on Render with Neon |

## Eval results
<!-- evals:start -->
Baseline full run on 2026-12-26, `openai/gpt-oss-120b`, **before** the fixes for dessert search, over-asking and unknown restaurants.

| Measure | Result |
|---|---|
| Intents run | 40 of 40 |
| Task success | 31/40 (78%) |
| Intents with a violation | 0 |
| Average tool calls | 1.5 |
| Median / slowest latency | 3.9s / 6.8s (rate-limit waits excluded) |
| Average tokens | 5582 |
| Total cost at list price | $0.0772 |

Violations are checked in carts, orders and previews, not in free text. Some counted failures were requests for food not available in that city.
<!-- evals:end -->

## AI usage log
| Tool | Used for | My part |
|---|---|---|
| Claude (Anthropic) | Design, code, tests and docs | Ran and tested locally, chose requirements and UI direction |

## More detail
## Get a test token
    curl -X POST http://localhost:8000/api/eval/token -H "Content-Type: application/json" \
      -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'

## Ordering rules
- ETA = slowest dish's prep time + straight-line distance at 25 km/h.
- Order status advances every STEP_SECONDS (default 30), computed from the order time.
- Only `is_open` is enforced by default; set ENFORCE_HOURS=true to also enforce `open_hours` (IST).
- Prices are read from the database only. A confirmation id lasts 5 minutes, works once,
  and fails if the cart, price or address changes.

## MCP server
Streamable HTTP at `/mcp`, header `Authorization: Bearer <token>`.
Tools: search_restaurants, get_menu, add_to_cart, view_cart, preview_order, place_order,
track_order, cancel_order.

Check it with the server running:

    python scripts/mcp_smoke.py

Or use the inspector (needs Node): `npx @modelcontextprotocol/inspector`, choose
Streamable HTTP, URL http://localhost:8000/mcp, and add the Authorization header.

Limit: the server enforces the confirmation id, but cannot prove that an outside
client really asked the human.

## Deploy (Render + Neon)
1. Create a Neon project and copy its connection string.
2. In Render, choose New, Blueprint, and select this repository (it reads `render.yaml`).
3. Enter `DATABASE_URL` and `GROQ_API_KEY` when asked. Tables and data are created on first start.

Render's free plan blocks outgoing SMTP, so email codes need an HTTPS email API there.
See ARCHITECTURE.md for design decisions and limits.

## Known limit
Genie runs on Groq's free tier, which caps daily requests per model. It falls back to a second model;
if both are used up, chat replies "busy". The MCP tools do not call an LLM and keep working.
