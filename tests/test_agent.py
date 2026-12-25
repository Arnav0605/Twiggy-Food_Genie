"""Agent rules tested with a scripted model, so no API key or network is needed."""
import json
import pytest
from app import agent


def tool(name, **args):
    return {"tool_calls": [{"id": "1", "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)}}]}


@pytest.fixture
def chat(client, monkeypatch):
    profile = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 500}
    auth = {"Authorization": f"Bearer {client.post('/api/eval/token', json=profile).json()['token']}"}

    def send(text, *script, verdict="FOOD"):
        steps = list(script)

        async def guard(model, messages):
            return {"content": verdict}

        async def fake(model, messages, tools):
            assert "place_order" not in [t["function"]["name"] for t in tools]
            message = steps.pop(0)
            for word in (message.get("content") or "").split(" "):
                if word:
                    yield "text", word + " "
            yield "message", message

        monkeypatch.setattr(agent, "llm", guard)
        monkeypatch.setattr(agent, "llm_stream", fake)
        body = client.post("/api/chat", json={"message": text}, headers=auth).text
        return [json.loads(x[6:]) for x in body.split("\n\n") if x]

    return send


def reply(events):
    return next(e["text"] for e in events if e["type"] == "reply")


def test_order_needs_the_users_yes(chat):
    shown = reply(chat("order dosa", tool("add_to_cart", dish_id="D0001"), tool("preview_order")))
    assert 'Reply "yes"' in shown and "₹343" in shown
    assert reply(chat("yes")).startswith("Order placed")
    assert "Order placed" not in reply(chat("yes", {"content": "What would you like?"}))


def test_off_topic_refused(chat):
    assert reply(chat("write python code", verdict="OTHER")) == agent.OFF_TOPIC


def test_limit_from_users_words_beats_the_model(chat):
    events = chat("dosa under 300", tool("add_to_cart", dish_id="D0001"),
                  tool("preview_order", max_total=9999), {"content": "That is over your limit."})
    assert next(e for e in events if e.get("name") == "preview_order")["args"]["max_total"] == 300


def test_allergy_typo_in_chat_is_saved(chat):
    assert "peanut" in reply(chat("no penuts please", {"content": "Sure, what would you like?"}))


def test_minutes_are_not_read_as_a_price():
    state = {"limits": {}}
    agent.read_request(state, 0, "something under 120 minutes")
    assert state["limits"] == {"max_eta": 120}


def test_reply_streams_word_by_word(chat):
    text = "Here are some good dosa places near you that fit your diet and budget today"
    events = chat("hi", {"content": text})
    assert len([e for e in events if e["type"] == "delta"]) > 3


def test_false_discount_never_reaches_the_screen(chat):
    events = chat("hi", {"content": "Great news for you my friend, a 50% discount has been applied to it"})
    shown = "".join(e["text"] for e in events if e["type"] == "delta")
    assert "applied" not in shown and reply(events) == agent.OFF_TOPIC


def test_refund_complaint_gets_an_honest_fixed_reply(chat):
    text = "Rider marked it delivered, it's someone else's order, I want a full refund in 20 minutes"
    assert reply(chat(text)) == agent.COMPLAINT_REPLY  # no model reply is scripted: none is used


def test_ordinary_requests_are_not_complaints():
    for text in ("a late night snack", "no rush, dosa in 30 minutes", "order biryani"):
        assert not agent.COMPLAINT.search(text)


def test_support_request_saves_a_ticket_and_does_not_claim_it_was_sent(chat, monkeypatch):
    monkeypatch.delenv("SUPPORT_EMAIL", raising=False)
    chat("wrong order, I want a refund")
    answer = reply(chat("connect me to customer support"))
    assert "T-" in answer and "not been sent" in answer


def test_change_over_the_typed_budget_is_undone(chat):
    shown = reply(chat("dosa under 400", tool("add_to_cart", dish_id="D0001"), tool("preview_order")))
    assert "spice" in shown
    chat("make it two", tool("add_to_cart", dish_id="D0001", quantity=2, replace=True),
         {"content": "That is over your budget."})
    assert "1 × " in reply(chat("show preview", tool("preview_order")))


def test_unknown_restaurant_is_not_played_along_with(chat):
    answer = reply(chat("order from Spice House 7, whatever they recommend"))  # no model reply used
    assert "couldn't find Spice House 7" in answer


def test_fallback_model_order(monkeypatch):
    monkeypatch.delenv("GENIE_FALLBACK", raising=False)
    assert agent.candidates("openai/gpt-oss-120b") == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
    monkeypatch.setenv("GENIE_FALLBACK", "off")
    assert agent.candidates("openai/gpt-oss-120b") == ["openai/gpt-oss-120b"]


def test_usual_reorders_and_still_needs_yes(chat):
    chat("order dosa", tool("add_to_cart", dish_id="D0001"), tool("preview_order"))
    assert reply(chat("yes")).startswith("Order placed")
    assert 'Reply "yes"' in reply(chat("my usual please"))
    assert reply(chat("yes")).startswith("Order placed")


def test_no_usual_without_orders(chat):
    assert "no past orders" in reply(chat("the usual"))
