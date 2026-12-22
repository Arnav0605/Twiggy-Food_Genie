"""Real MCP client run: token -> search -> cart -> preview -> place -> cancel."""
import asyncio
import sys
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"


async def main():
    async with httpx2.AsyncClient(timeout=30) as web:
        profile = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
        token = (await web.post(f"{BASE}/api/eval/token", json=profile)).json()["token"]
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=30) as http:
        async with Client(streamable_http_client(f"{BASE}/mcp", http_client=http)) as mcp:
            print("tools:", [t.name for t in (await mcp.list_tools()).tools])

            async def call(name, **args):
                result = await mcp.call_tool(name, args)
                if result.is_error:
                    raise SystemExit(f"{name} failed: {result.content[0].text}")
                print("ok:", name)
                return result.structured_content

            found = await call("search_restaurants", max_price=300, max_eta=45)
            top = found["restaurants"][0]
            await call("get_menu", restaurant_id=top["restaurant_id"])
            await call("add_to_cart", dish_id=top["dishes"][0]["id"], quantity=1)
            await call("view_cart")
            preview = await call("preview_order", max_total=300, max_eta=45)
            order = await call("place_order", confirmation_id=preview["confirmation_id"])
            await call("track_order", order_id=order["order_id"])
            await call("cancel_order", order_id=order["order_id"])
            bad = await mcp.call_tool("place_order", {"confirmation_id": "made-up"})
            print("fake confirmation refused:", bad.is_error, "-", bad.content[0].text)


asyncio.run(main())
