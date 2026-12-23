import pytest
from app import otp
from app.main import match_allergen


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_eval_token_creates_isolated_users(client):
    a = client.post("/api/eval/token", json={"diet": "jain", "allergens": ["Peanuts"], "city": "mumbai", "budget": 300}).json()["token"]
    b = client.post("/api/eval/token", json={"diet": "nonveg", "allergens": [], "city": "Pune", "budget": 900}).json()["token"]
    me_a = client.get("/api/me", headers=bearer(a)).json()
    assert (me_a["city"], me_a["allergens"], me_a["budget"]) == ("Mumbai", ["peanut"], 300)
    assert client.get("/api/me", headers=bearer(b)).json()["city"] == "Pune"


@pytest.mark.parametrize("bad", [{"allergens": ["pollen"]}, {"city": "Jaipur"}, {"diet": "keto"}, {"budget": 0}])
def test_bad_profiles_rejected(client, bad):
    body = {"diet": "veg", "allergens": [], "city": "Delhi", "budget": 500} | bad
    assert client.post("/api/eval/token", json=body).status_code == 422


def test_signup_and_login(client):
    body = {"email": "a@b.co", "password": "long-password", "address": "MG Road", "diet": "veg", "city": "Delhi"}
    assert client.post("/api/auth/signup", json=body).status_code == 201
    assert client.post("/api/auth/signup", json=body).status_code == 409
    assert client.post("/api/auth/login", json={"email": "a@b.co", "password": "wrong-password"}).status_code == 401
    token = client.post("/api/auth/login", json={"email": "A@B.co", "password": "long-password"}).json()["token"]
    assert client.get("/api/me", headers=bearer(token)).json()["address"] == "MG Road"


def test_no_or_fake_token(client):
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/me", headers=bearer("nope")).status_code == 401


@pytest.mark.parametrize("typed, saved", [
    ("penut", ["peanut"]), ("diary", ["dairy"]), ("glutten", ["gluten"]),
    ("shell fish", ["shellfish"]), ("soya", ["soy"]), ("nuts", ["peanut", "tree_nut"]),
])
def test_allergen_typos_are_corrected(typed, saved):
    assert match_allergen(typed) == saved


def test_signup_needs_the_emailed_code(client, monkeypatch):
    sent = {}
    monkeypatch.setattr(otp, "enabled", lambda: True)
    monkeypatch.setattr(otp, "send_code", lambda email, code: sent.update(code=code))
    body = {"email": "otp@b.co", "password": "long-password", "address": "x", "diet": "veg", "city": "Pune"}
    assert client.post("/api/auth/signup", json=body).json() == {"verify": True}
    assert client.post("/api/auth/login", json=body).status_code == 401  # no account yet
    wrong = "000000" if sent["code"] != "000000" else "111111"
    assert client.post("/api/auth/verify", json={"email": "otp@b.co", "code": wrong}).status_code == 400
    assert "token" in client.post("/api/auth/verify", json={"email": "otp@b.co", "code": sent["code"]}).json()


def test_change_location(client):
    body = {"diet": "veg", "allergens": [], "city": "Pune", "budget": 500}
    auth = {"Authorization": f"Bearer {client.post('/api/eval/token', json=body).json()['token']}"}
    moved = client.put("/api/me", json={"city": "Delhi", "address": "CP"}, headers=auth)
    assert moved.json()["city"] == "Delhi"
    far = {"address": "x", "lat": 26.84, "lng": 75.56}  # Jaipur is not served
    assert client.put("/api/me", json=far, headers=auth).status_code == 422


def test_readme_demo_logins_work(client):
    for name in ("veg", "jain", "nonveg"):
        body = {"email": f"{name}@demo.twiggy.app", "password": "demo-pass-123"}
        assert client.post("/api/auth/login", json=body).status_code == 200
