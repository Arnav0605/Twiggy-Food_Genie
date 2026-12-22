# Twiggy Genie

Status: stage 5 of 6 (API, guardrails, MCP server, Genie); evals and deployment remain. MCP server and agent are not built yet.

## Run
    pip install -r requirements.txt
    uvicorn app.main:app --reload --env-file .env   # then open http://localhost:8000
    pytest

API docs: http://localhost:8000/docs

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
