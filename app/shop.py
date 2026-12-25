import asyncio
import json
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from . import services
from .auth import current_user
from .db import SessionLocal, get_db
from .models import User

router = APIRouter(prefix="/api")


class Add(BaseModel):
    dish_id: str
    quantity: int = Field(1, ge=1)


class Quantity(BaseModel):
    quantity: int = Field(ge=0)


class Preview(BaseModel):
    max_total: int | None = None
    max_eta: int | None = None
    acknowledge_high_value: bool = False


class Place(BaseModel):
    confirmation_id: str


@router.get("/restaurants")
def restaurants(query: str | None = None, cuisine: str | None = None, veg: bool = False,
                max_price: int | None = None, min_rating: float | None = None,
                max_eta: int | None = None, min_spice: int | None = None,
                max_spice: int | None = None, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    return services.search(db, user, query, cuisine, veg, max_price, min_rating,
                           max_eta, min_spice, max_spice)


@router.get("/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return services.menu(db, user, restaurant_id)


@router.get("/cart")
def cart(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return services.view_cart(db, user)


@router.post("/cart/items")
def add(body: Add, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return services.set_quantity(db, user, body.dish_id, body.quantity, add=True)


@router.put("/cart/items/{dish_id}")
def change(dish_id: str, body: Quantity, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return services.set_quantity(db, user, dish_id, body.quantity)


@router.delete("/cart", status_code=204)
def clear(user: User = Depends(current_user), db: Session = Depends(get_db)):
    services.clear_cart(db, user)


@router.post("/orders/preview")
def preview(body: Preview, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return services.preview_order(db, user, body.max_total, body.acknowledge_high_value, body.max_eta)


@router.post("/orders", status_code=201)
def place(body: Place, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return services.place_order(db, user, body.confirmation_id)


@router.get("/orders/{order_id}")
def track(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return services.track_order(db, user, order_id)


@router.get("/orders/{order_id}/events")
def events(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Server-Sent Events: one message each time the order status changes."""
    services.track_order(db, user, order_id)  # 404 for someone else's order

    async def stream():
        last = None
        while last not in ("DELIVERED", "CANCELLED"):
            with SessionLocal() as session:
                order = services.track_order(session, user, order_id)
            if order["status"] != last:
                last = order["status"]
                yield f"data: {json.dumps({'status': last})}\n\n"
            await asyncio.sleep(2)

    return StreamingResponse(stream(), media_type="text/event-stream")


@router.post("/orders/{order_id}/cancel")
def cancel(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return services.cancel_order(db, user, order_id)
