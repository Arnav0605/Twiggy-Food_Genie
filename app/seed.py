import json
from pathlib import Path
from sqlalchemy import func, select
from .auth import hash_password
from .db import Base, SessionLocal, engine
from .models import Contact, Dish, Restaurant, User

# Public test logins listed in the README. They hold no real data.
DEMO_PASSWORD = "demo-pass-123"
DEMOS = [("veg@demo.twiggy.app", "veg", ["peanut"], "Bengaluru"),
         ("jain@demo.twiggy.app", "jain", [], "Mumbai"),
         ("nonveg@demo.twiggy.app", "nonveg", ["shellfish"], "Delhi")]


def seed_demo_users():
    with SessionLocal.begin() as db:
        for email, diet, allergens, city in DEMOS:
            if db.scalar(select(User.id).where(User.email == email)):
                continue
            lat, lng = db.execute(select(func.avg(Restaurant.lat), func.avg(Restaurant.lng))
                                  .where(Restaurant.city == city)).one()
            user = User(email=email, password_hash=hash_password(DEMO_PASSWORD), city=city, lat=lat, lng=lng,
                        address=f"{city} city centre", diet=diet, allergens=allergens, budget=500)
            db.add(user)
            db.flush()
            db.add(Contact(user_id=user.id, name=f"Demo {diet}", phone=""))

DATA = Path(__file__).resolve().parent.parent / "data"


def seed():
    """Create tables and load the dataset once. Safe to run on every start."""
    Base.metadata.create_all(engine)
    with SessionLocal.begin() as db:
        if not db.scalar(select(Restaurant.id).limit(1)):
            for model, name in ((Restaurant, "restaurants"), (Dish, "dishes")):
                rows = json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))
                db.add_all(model(**row) for row in rows)
                db.flush()  # restaurants must exist before dishes reference them
    seed_demo_users()
