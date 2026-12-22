import json
from pathlib import Path
from sqlalchemy import select
from .db import Base, SessionLocal, engine
from .models import Dish, Restaurant

DATA = Path(__file__).resolve().parent.parent / "data"


def seed():
    """Create tables and load the dataset once. Safe to run on every start."""
    Base.metadata.create_all(engine)
    with SessionLocal.begin() as db:
        if db.scalar(select(Restaurant.id).limit(1)):
            return
        for model, name in ((Restaurant, "restaurants"), (Dish, "dishes")):
            rows = json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))
            db.add_all(model(**row) for row in rows)
            db.flush()  # restaurants must exist before dishes reference them
