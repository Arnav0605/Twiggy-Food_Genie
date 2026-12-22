TOOLS = {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order",
         "place_order", "track_order", "cancel_order"}



def rpc(client, token, method, params=None):
    headers = {"Accept": "application/json, text/event-stream"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return client.post("/mcp", json=body, headers=headers)


def new_token(client):
    body = {"diet": "veg", "allergens": [], "city": "Pune", "budget": 500}
    return client.post("/api/eval/token", json=body).json()["token"]


def test_mcp_needs_a_token(client):
    assert rpc(client, None, "tools/list").status_code == 401
    assert rpc(client, "fake", "tools/list").status_code == 401


def test_exactly_the_eight_tools_with_schemas(client):
    tools = rpc(client, new_token(client), "tools/list").json()["result"]["tools"]
    assert {t["name"] for t in tools} == TOOLS
    assert all(t["inputSchema"] and t["outputSchema"] for t in tools)


def test_place_order_rejects_made_up_confirmation(client):
    call = {"name": "place_order", "arguments": {"confirmation_id": "made-up"}}
    result = rpc(client, new_token(client), "tools/call", call).json()["result"]
    assert result["isError"] and "preview the order again" in result["content"][0]["text"]
