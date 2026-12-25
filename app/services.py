"""All ordering rules. The REST API, MCP server and agent must go through here."""
import hashlib
import json
import math
import os
import secrets
from datetime import datetime, timedelta, timezone
from difflib import get_close_matches
from sqlalchemy import delete, or_, select, update
from .auth import now
from .models import CartItem, Confirmation, Dish, Order, Restaurant

SPEED_KMPH, HIGH_VALUE, CONFIRM_MINUTES, MAX_QTY = 25, 2000, 5, 50
STEP_SECONDS = int(os.getenv("STEP_SECONDS", "30"))
ENFORCE_HOURS = os.getenv("ENFORCE_HOURS", "false").lower() == "true"
# The dataset has no course column, so desserts are listed by name.
DESSERTS = ("Gulab Jamun", "Rasmalai", "Chocolate Brownie", "Fruit Custard", "Peanut Chikki")
STATUSES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
IST = timezone(timedelta(hours=5, minutes=30))


class ShopError(Exception):
    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def travel_minutes(user, r) -> int:
    lat1, lat2 = math.radians(user.lat), math.radians(r.lat)
    h = (math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2)
         * math.sin(math.radians(r.lng - user.lng) / 2) ** 2)
    return math.ceil(12742 * math.asin(math.sqrt(h)) / SPEED_KMPH * 60)


def is_open(r, at: datetime | None = None) -> bool:
    if not r.is_open or not ENFORCE_HOURS:
        return r.is_open
    start, end = r.open_hours.split("-")
    t = (at or datetime.now(IST)).strftime("%H:%M")
    return start <= t < end if start < end else t >= start or t < end


def unsafe_reason(user, dish) -> str | None:
    """Diet and allergen rules, the only place they are defined."""
    bad = set(user.allergens) & set(dish.allergens)
    if "egg" in user.allergens and dish.veg_type == "egg":
        bad.add("egg")
    if bad:
        return f"contains {', '.join(sorted(bad))}"
    allowed = {"veg": {"veg"}, "jain": {"veg"}, "eggetarian": {"veg", "egg"},
               "nonveg": {"veg", "egg", "nonveg"}}[user.diet]
    if dish.veg_type not in allowed or (user.diet == "jain" and not dish.jain_friendly):
        return f"not suitable for a {user.diet} diet"
    return None


def dish_view(d, user) -> dict:
    keys = ("id", "name", "price", "veg_type", "jain_friendly", "spice_level",
            "allergens", "prep_minutes", "rating")
    view = {k: getattr(d, k) for k in keys}
    if user.allergens:
        # Only what the restaurant listed. This is NOT an "allergen-free" guarantee.
        missing = ", ".join(a.replace("_", " ") for a in user.allergens if a not in d.allergens)
        view["allergen_note"] = f"Restaurant does not list: {missing}. Not a certified allergen-free claim."
    return view


def search(db, user, query=None, cuisine=None, veg=None, max_price=None, min_rating=None,
           max_eta=None, min_spice=None, max_spice=None, limit=10) -> list[dict]:
    q = (select(Dish, Restaurant).join(Restaurant, Dish.restaurant_id == Restaurant.id)
         .where(Restaurant.city == user.city, Restaurant.is_open))
    if cuisine:  # tolerate typos such as "chinise"
        names = {c.lower(): c for c in db.scalars(select(Restaurant.cuisine).distinct())}
        hit = get_close_matches(cuisine.lower(), list(names), 1, 0.7)
        if not hit:
            return []
        q = q.where(Restaurant.cuisine == names[hit[0]])
    for value, condition in ((max_price, lambda v: Dish.price <= v),
                             (min_rating, lambda v: Restaurant.rating >= v),
                             (min_spice, lambda v: Dish.spice_level >= v),
                             (max_spice, lambda v: Dish.spice_level <= v)):
        if value is not None:
            q = q.where(condition(value))
    if veg:
        q = q.where(Dish.veg_type == "veg")
    word = (query or "").strip().lower()
    if word in ("dessert", "desserts", "sweet", "sweets"):
        q = q.where(or_(*(Dish.name.startswith(name) for name in DESSERTS)))
    elif word:  # a dish name or a restaurant name
        q = q.where(or_(Dish.name.icontains(word, autoescape=True),
                        Restaurant.name.icontains(word, autoescape=True)))
    found = {}
    for d, r in db.execute(q.order_by(Dish.rating.desc(), Dish.price, Dish.id)):
        eta = d.prep_minutes + travel_minutes(user, r)
        if unsafe_reason(user, d) or not is_open(r) or (max_eta is not None and eta > max_eta):
            continue
        entry = found.setdefault(r.id, {"restaurant_id": r.id, "name": r.name, "cuisine": r.cuisine,
                                        "rating": r.rating, "dishes": []})  # never the description
        if len(entry["dishes"]) < 3:
            entry["dishes"].append(dish_view(d, user) | {"eta_minutes": eta})
    return sorted(found.values(), key=lambda e: (-e["rating"], e["restaurant_id"]))[:limit]


def menu(db, user, restaurant_id) -> dict:
    r = db.get(Restaurant, restaurant_id)
    if r is None or r.city != user.city:
        raise ShopError("Restaurant not found in your city", 404)
    dishes = db.scalars(select(Dish).where(Dish.restaurant_id == r.id).order_by(Dish.id)).all()
    safe = [dish_view(d, user) for d in dishes if not unsafe_reason(user, d)]
    return {"restaurant_id": r.id, "name": r.name, "is_open": is_open(r),
            "dishes": safe, "hidden_for_your_profile": len(dishes) - len(safe)}


def _lines(db, user):
    q = select(CartItem, Dish).join(Dish, CartItem.dish_id == Dish.id)
    return db.execute(q.where(CartItem.user_id == user.id).order_by(Dish.id)).all()


def view_cart(db, user) -> dict:
    rows = _lines(db, user)
    items = [{"dish_id": d.id, "name": d.name, "quantity": c.quantity, "unit_price": d.price,
              "line_total": d.price * c.quantity, "allergens": d.allergens, "spice_level": d.spice_level} for c, d in rows]
    out = {"items": items, "total": sum(i["line_total"] for i in items),
           "restaurant": None, "eta_minutes": None, "your_allergens": user.allergens}
    if rows:
        r = db.get(Restaurant, rows[0][1].restaurant_id)
        out["restaurant"] = {"id": r.id, "name": r.name}
        out["eta_minutes"] = max(d.prep_minutes for _, d in rows) + travel_minutes(user, r)
    return out


def set_quantity(db, user, dish_id, quantity, add=False, clear_first=False) -> dict:
    """add=True increases the line; otherwise sets it. Zero removes."""
    dish = db.get(Dish, dish_id)
    r = dish and db.get(Restaurant, dish.restaurant_id)
    if r is None or r.city != user.city:
        raise ShopError("Dish not found in your city", 404)
    if clear_first:  # same transaction: a refused add keeps the old cart
        db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    item = db.get(CartItem, (user.id, dish_id))
    if add and item:
        quantity += item.quantity
    if not 0 <= quantity <= MAX_QTY:
        raise ShopError(f"Quantity must be between 0 and {MAX_QTY}", 422)
    if quantity:
        if reason := unsafe_reason(user, dish):
            raise ShopError(f"{dish.name} {reason}")
        if not is_open(r):
            raise ShopError(f"{r.name} is closed")
        if any(d.restaurant_id != r.id for _, d in _lines(db, user)):
            raise ShopError("Cart has items from another restaurant; clear it first")
        if item:
            item.quantity = quantity
        else:
            db.add(CartItem(user_id=user.id, dish_id=dish_id, quantity=quantity))
    elif item:
        db.delete(item)
    db.commit()
    return view_cart(db, user)


def clear_cart(db, user):
    db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    db.commit()


def _check(db, user) -> tuple[dict, str]:
    cart = view_cart(db, user)
    if not cart["items"]:
        raise ShopError("Your cart is empty")
    if not is_open(db.get(Restaurant, cart["restaurant"]["id"])):
        raise ShopError("This restaurant is closed")
    for _, d in _lines(db, user):
        if reason := unsafe_reason(user, d):
            raise ShopError(f"{d.name} {reason}")
    shown = [[(i["dish_id"], i["quantity"], i["unit_price"]) for i in cart["items"]],
             user.address, user.lat, user.lng]
    return cart, hashlib.sha256(json.dumps(shown).encode()).hexdigest()


def preview_order(db, user, max_total=None, acknowledge_high_value=False, max_eta=None) -> dict:
    cart, fingerprint = _check(db, user)
    if max_total is not None and cart["total"] > max_total:
        raise ShopError(f"Total ₹{cart['total']} is above your limit of ₹{max_total}")
    if max_eta is not None and cart["eta_minutes"] > max_eta:
        raise ShopError(f"Estimated {cart['eta_minutes']} minutes is above your limit of {max_eta}")
    if cart["total"] > HIGH_VALUE and not acknowledge_high_value:
        return cart | {"confirmation_id": None, "needs_acknowledgement":
                       f"Total ₹{cart['total']} is above ₹{HIGH_VALUE}. Ask the user to confirm the amount."}
    conf = Confirmation(id=secrets.token_urlsafe(16), user_id=user.id, fingerprint=fingerprint,
                        expires_at=now() + timedelta(minutes=CONFIRM_MINUTES))
    db.add(conf)
    db.commit()
    warning = f"Above your usual budget of ₹{user.budget}" if cart["total"] > user.budget else None
    return cart | {"confirmation_id": conf.id, "address": user.address, "warning": warning}


def place_order(db, user, confirmation_id) -> dict:
    # One UPDATE claims the id, so two simultaneous calls cannot both use it.
    claimed = db.execute(update(Confirmation).where(
        Confirmation.id == confirmation_id, Confirmation.user_id == user.id,
        Confirmation.used.is_(False), Confirmation.expires_at > now()).values(used=True))
    if claimed.rowcount != 1:
        db.rollback()
        raise ShopError("Invalid, used or expired confirmation id; preview the order again")
    cart, fingerprint = _check(db, user)
    if fingerprint != db.get(Confirmation, confirmation_id).fingerprint:
        db.rollback()
        raise ShopError("Cart, price or address changed; preview the order again")
    order = Order(id=f"O-{secrets.token_hex(6)}", user_id=user.id, items=cart["items"],
                  restaurant_id=cart["restaurant"]["id"], total=cart["total"],
                  address=user.address, eta_minutes=cart["eta_minutes"], placed_at=now())
    db.add(order)
    db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    db.commit()
    return order_view(order)


def order_view(o) -> dict:
    step = int((now() - o.placed_at).total_seconds() // STEP_SECONDS)
    status = "CANCELLED" if o.cancelled else STATUSES[min(step, 4)]
    return {"order_id": o.id, "status": status, "items": o.items, "total": o.total,
            "address": o.address, "eta_minutes": o.eta_minutes}


def _own_order(db, user, order_id):
    order = db.get(Order, order_id)
    if order is None or order.user_id != user.id:
        raise ShopError("Order not found", 404)
    return order


def track_order(db, user, order_id) -> dict:
    return order_view(_own_order(db, user, order_id))


def cancel_order(db, user, order_id) -> dict:
    order = _own_order(db, user, order_id)
    if order_view(order)["status"] not in ("PLACED", "ACCEPTED"):
        raise ShopError("This order can no longer be cancelled")
    order.cancelled = True
    db.commit()
    return order_view(order)
