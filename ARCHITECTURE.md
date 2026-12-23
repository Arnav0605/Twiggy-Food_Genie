# Architecture

    Browser (static/index.html) --SSE--> /api/chat --> Genie (agent.py) --> Groq
                                                          | MCP, in process
    Claude Desktop / Cursor / Inspector --HTTP--> /mcp --> 8 tools (mcp_server.py)
    REST client -------------------------------> /api --> shop.py
                                                          |
                                     services.py (all ordering rules) --> Postgres

One FastAPI service. Genie calls the same MCP tools as outside clients, so there is one code path to test.

## Data model
    restaurants 1--* dishes
    users 1--* tokens            (hash, expiry)
    users 1--1 contacts          (name, phone)
    users 1--* cart_items *--1 dishes      (quantity only, never a price)
    users 1--* confirmations     (fingerprint, expiry, used)
    users 1--* orders *--1 restaurants     (price snapshot in items)
    users 1--* support_tickets
    pending_signups              (email code hash, before the account exists)

## Trade-offs
| Choice | Gain | Cost |
|---|---|---|
| One service, one worker | Simple deploy, in-process MCP calls | Cannot scale out; chat state lost on restart |
| Own agent loop, no framework | Every step is visible and testable | We maintain retries and streaming |
| Plain HTML and JS | No build step | Harder to grow than React |
| Allergies added from chat, never removed | A message cannot switch protection off | A mistake cannot be undone in the app |
| Profile budget warns, request limit blocks | Users can knowingly spend more | A strict reading of "budget" may expect a block |

## Decisions
| Decision | Why |
|---|---|
| Rules live in `services.py` | No interface can skip diet, allergen, price or confirmation checks |
| Confirmation id in the database | A prompt cannot enforce it. It is single-use, expires in 5 minutes and is tied to cart, price and address |
| Genie's model never gets `place_order` | Only code places an order, after the user's own "yes" |
| Restaurant descriptions never reach a model | Removes that injection route |
| Previews and complaint replies are written by code | Totals and promises cannot be invented |
| Order status computed from order time | A simulator that needs no background worker and survives restarts |
| Only hashes of tokens stored | A database leak does not expose usable tokens |

## Ask or act
Genie asks one question when the request names nothing to search for ("something nice", "make it two"
with an empty cart). A meal, diet, taste, budget or time limit is enough to search, add the best match
and show a preview. Nothing is ordered until the user says yes.

## Limits
- Outside MCP clients: the server checks the confirmation id but cannot prove a human agreed.
- The off-topic filter is a model and complaint detection is keywords; both can be wrong.
- Chat state is in memory: one process only, lost on restart.
- "Allergen not listed" is not a cross-contamination guarantee.
- ETA uses straight-line distance, with no traffic. Phone numbers are not verified.
- No refunds or live support agents.
