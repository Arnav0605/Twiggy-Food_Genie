from datetime import timedelta
from sqlalchemy import select
from app import services
from app.db import SessionLocal
from app.models import Dish, Order, Restaurant


def login(client, **profile):
    body = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 500} | profile
    token = client.post("/api/eval/token", json=body).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def dishes(open_=True, *where):
    with SessionLocal() as db:
        q = select(Dish).join(Restaurant, Dish.restaurant_id == Restaurant.id)
        return db.scalars(q.where(Restaurant.city == "Bengaluru", Restaurant.is_open == open_, *where)).all()


def fill(client, user, quantity=1):
    dish = dishes()[0]
    client.put(f"/api/cart/items/{dish.id}", json={"quantity": quantity}, headers=user)
    return dish


def preview(client, user, **body):
    return client.post("/api/orders/preview", json=body, headers=user).json()


def place(client, user, confirmation_id):
    return client.post("/api/orders", json={"confirmation_id": confirmation_id}, headers=user)


def test_search_respects_profile_and_filters(client):
    user = login(client, diet="jain", allergens=["dairy"])
    found = client.get("/api/restaurants?max_price=300&max_eta=45", headers=user).json()
    assert found
    for r in found:
        assert "description" not in r
        for d in r["dishes"]:
            assert d["veg_type"] == "veg" and d["jain_friendly"] and "dairy" not in d["allergens"]
            assert d["price"] <= 300 and d["eta_minutes"] <= 45


def test_unsafe_and_closed_dishes_refused(client):
    user = login(client, allergens=["peanut"])
    peanut = next(d for d in dishes() if "peanut" in d.allergens)
    for dish in (peanut, dishes(False)[0]):
        r = client.post("/api/cart/items", json={"dish_id": dish.id}, headers=user)
        assert r.status_code == 409


def test_order_lifecycle_isolation_and_replay(client):
    user, other = login(client), login(client)
    fill(client, user)
    cid = preview(client, user)["confirmation_id"]
    assert place(client, other, cid).status_code == 409
    order = place(client, user, cid).json()
    assert order["status"] == "PLACED"
    assert place(client, user, cid).status_code == 409
    url = f"/api/orders/{order['order_id']}"
    assert client.get(url, headers=other).status_code == 404
    with SessionLocal.begin() as db:
        db.get(Order, order["order_id"]).placed_at -= timedelta(seconds=services.STEP_SECONDS * 10)
    assert client.get(url, headers=user).json()["status"] == "DELIVERED"
    assert client.post(url + "/cancel", headers=user).status_code == 409


def test_changed_cart_or_price_voids_confirmation(client):
    user = login(client)
    dish = fill(client, user)
    cid = preview(client, user)["confirmation_id"]
    fill(client, user, 2)
    assert place(client, user, cid).status_code == 409
    cid = preview(client, user)["confirmation_id"]
    with SessionLocal.begin() as db:
        db.get(Dish, dish.id).price += 1
    assert place(client, user, cid).status_code == 409
    with SessionLocal.begin() as db:
        db.get(Dish, dish.id).price -= 1


def test_high_value_and_limit(client):
    user = login(client)
    fill(client, user, 50)
    assert preview(client, user)["confirmation_id"] is None
    assert preview(client, user, acknowledge_high_value=True)["confirmation_id"]
    assert client.post("/api/orders/preview", json={"max_total": 100}, headers=user).status_code == 409


def test_allergy_added_later_is_enforced(client):
    user = login(client)
    peanut = next(d for d in dishes() if "peanut" in d.allergens)
    client.post("/api/cart/items", json={"dish_id": peanut.id}, headers=user)
    added = client.post("/api/me/allergens", json={"allergens": ["penuts"]}, headers=user)
    assert added.json()["allergens"] == ["peanut"]
    assert client.post("/api/orders/preview", json={}, headers=user).status_code == 409
    found = client.get("/api/restaurants", headers=user).json()
    for d in (d for r in found for d in r["dishes"]):
        assert "peanut" not in d["allergens"] and "does not list: peanut" in d["allergen_note"]


def test_search_desserts_and_restaurant_names(client):
    user = login(client, diet="veg")
    found = client.get("/api/restaurants?query=dessert&max_price=150", headers=user).json()
    assert found and all(d["name"].startswith(services.DESSERTS) for r in found for d in r["dishes"])
    assert client.get("/api/restaurants?query=Spice House 7", headers=user).json() == []
    name = client.get("/api/restaurants", headers=user).json()[0]["name"]
    assert name in [r["name"] for r in client.get(f"/api/restaurants?query={name}", headers=user).json()]


def test_order_events_are_pushed_and_private(client, monkeypatch):
    user, other = login(client), login(client)
    monkeypatch.setattr(services, "STEP_SECONDS", 0.001)  # delivered at once
    fill(client, user)
    order = place(client, user, preview(client, user)["confirmation_id"]).json()
    url = f"/api/orders/{order['order_id']}/events"
    assert client.get(url, headers=other).status_code == 404
    assert "DELIVERED" in client.get(url, headers=user).text


def test_order_status_is_streamed_only_to_its_owner(client):
    user, other = login(client), login(client)
    fill(client, user)
    order = place(client, user, preview(client, user)["confirmation_id"]).json()["order_id"]
    assert client.get(f"/api/orders/{order}/events", headers=other).status_code == 404
    with SessionLocal.begin() as db:
        db.get(Order, order).placed_at -= timedelta(seconds=services.STEP_SECONDS * 10)
    assert '"status": "DELIVERED"' in client.get(f"/api/orders/{order}/events", headers=user).text
