import math
import secrets
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Literal
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from .agent import router as genie_router
from .allergens import ALLERGENS, match_allergen
from . import otp
from .auth import now, check_password, current_user, hash_password, issue_token, user_for_token
from .db import SessionLocal, get_db
from .mcp_server import http_app, server as mcp_server
from .models import CartItem, Contact, PendingSignup, Restaurant, User
from .seed import seed
from .services import ShopError
from .shop import router

class Profile(BaseModel):
    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    allergens: list[str] = []
    city: str
    budget: int = Field(500, gt=0)

    @field_validator("allergens")
    @classmethod
    def known_allergens(cls, values):
        # Typos ("penut") are corrected towards protection. A word we cannot
        # match is rejected, never silently dropped.
        out = set()
        for value in values:
            found = match_allergen(value)
            if not found:
                raise ValueError(f"unknown allergen '{value}'; use {sorted(ALLERGENS)}")
            out.update(found)
        return sorted(out)


class Signup(Profile):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=128)
    address: str = Field(min_length=1, max_length=200)
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)
    name: str = Field("", max_length=60)
    phone: str = Field("", pattern=r"^([6-9]\d{9})?$")


class Login(BaseModel):
    email: str
    password: str = Field(max_length=128)


def locate(db: Session, city: str | None, lat: float | None, lng: float | None):
    """Returns (city, lat, lng). Coordinates must be within 50 km of a city we serve."""
    rows = db.execute(select(Restaurant.city, func.avg(Restaurant.lat), func.avg(Restaurant.lng))
                      .group_by(Restaurant.city)).all()
    if lat is not None and lng is not None:
        def km(row):
            return math.hypot(row[1] - lat, (row[2] - lng) * math.cos(math.radians(lat))) * 111
        best = min(rows, key=km)
        if km(best) > 50:
            raise HTTPException(422, f"We don't deliver at your location yet. Pick one of: "
                                     f"{', '.join(sorted(r[0] for r in rows))}")
        return best[0], lat, lng
    for row in rows:
        if city and row[0].lower() == city.strip().lower():
            return tuple(row)
    raise HTTPException(422, f"We do not deliver in '{city}'")


def new_user(db: Session, p: Profile, **extra) -> User:
    city, lat, lng = locate(db, p.city, extra.get("lat"), extra.get("lng"))
    extra.update(lat=lat, lng=lng)
    extra.setdefault("address", f"{city} city centre")
    user = User(city=city, diet=p.diet, allergens=p.allergens, budget=p.budget, **extra)
    db.add(user)
    db.flush()
    return user


@asynccontextmanager
async def lifespan(_app):
    seed()
    async with mcp_server.session_manager.run():
        yield


app = FastAPI(title="Twiggy Commerce API", lifespan=lifespan)
app.include_router(router)
app.include_router(genie_router)


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(Path(__file__).parent.parent / "static" / "index.html")


@app.middleware("http")
async def mcp_auth(request: Request, call_next):
    if request.url.path.rstrip("/") == "/mcp":
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        with SessionLocal() as db:
            if scheme != "Bearer" or user_for_token(db, token) is None:
                return JSONResponse({"detail": "Invalid or missing token"}, status_code=401,
                                    headers={"WWW-Authenticate": "Bearer"})
    return await call_next(request)


@app.exception_handler(ShopError)
def shop_error(_request, error: ShopError):
    return JSONResponse({"detail": str(error)}, status_code=error.status)


@app.post("/api/eval/token")
def eval_token(profile: Profile, db: Session = Depends(get_db)):
    user = new_user(db, profile, email=None, password_hash=None)
    token = issue_token(db, user)
    db.commit()
    return {"token": token}


def create_account(db: Session, data: dict):
    profile = Profile(**{k: data[k] for k in ("diet", "allergens", "city", "budget")})
    try:
        user = new_user(db, profile, **{k: data[k] for k in ("email", "address", "lat", "lng", "password_hash")})
        token = issue_token(db, user)
        db.add(Contact(user_id=user.id, name=data.get("name", ""), phone=data.get("phone", "")))
        db.commit()
    except IntegrityError:
        raise HTTPException(409, "Email already registered")
    return {"token": token, "allergens": user.allergens}


@app.post("/api/auth/signup", status_code=201)
def signup(body: Signup, db: Session = Depends(get_db)):
    email = body.email.lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "Email already registered")
    data = body.model_dump(exclude={"password"}) | {"email": email, "password_hash": hash_password(body.password)}
    if not otp.enabled():
        return create_account(db, data)
    locate(db, body.city, body.lat, body.lng)  # fail before sending an email
    old = db.get(PendingSignup, email)
    if old and old.expires_at - now() > timedelta(minutes=otp.CODE_MINUTES, seconds=-otp.RESEND_SECONDS):
        raise HTTPException(429, "Wait a minute before requesting another code")
    code = f"{secrets.randbelow(10**6):06d}"
    db.merge(PendingSignup(email=email, code_hash=hash_password(code), data=data, attempts=0,
                           expires_at=now() + timedelta(minutes=otp.CODE_MINUTES)))
    db.commit()
    try:
        otp.send_code(email, code)
    except (OSError, KeyError) as error:  # SMTP errors are OSError subclasses
        print("email error:", repr(error))
        raise HTTPException(503, "Could not send the code. Try again shortly.")
    return {"verify": True}


class Verify(BaseModel):
    email: str
    code: str = Field(pattern=r"^\d{6}$")


@app.post("/api/auth/verify", status_code=201)
def verify(body: Verify, db: Session = Depends(get_db)):
    pending = db.get(PendingSignup, body.email.lower())
    if not pending or pending.expires_at < now() or pending.attempts >= otp.MAX_ATTEMPTS:
        raise HTTPException(400, "Code expired. Sign up again to get a new one.")
    if not check_password(body.code, pending.code_hash):
        pending.attempts += 1
        db.commit()
        raise HTTPException(400, "Wrong code")
    data = pending.data
    db.delete(pending)
    return create_account(db, data)


class Location(BaseModel):
    city: str | None = None
    address: str = Field(min_length=1, max_length=200)
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)


@app.put("/api/me")
def update_location(body: Location, user: User = Depends(current_user), db: Session = Depends(get_db)):
    city, lat, lng = locate(db, body.city, body.lat, body.lng)
    if city != user.city:  # the old cart's restaurant cannot deliver here
        db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    user.city, user.lat, user.lng, user.address = city, lat, lng, body.address
    db.commit()
    return {"city": city, "address": body.address}


@app.post("/api/auth/login")
def login(body: Login, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not check_password(body.password, user.password_hash):
        raise HTTPException(401, "Wrong email or password")
    token = issue_token(db, user)
    db.commit()
    return {"token": token}


@app.get("/api/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    fields = ("email", "address", "city", "lat", "lng", "diet", "allergens", "budget")
    contact = db.get(Contact, user.id)
    return {f: getattr(user, f) for f in fields} | {"name": contact.name if contact else ""}


class MoreAllergens(BaseModel):
    allergens: list[str] = Field(min_length=1)


@app.post("/api/me/allergens")
def add_allergens(body: MoreAllergens, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    """Add only: a chat message can never switch protection off."""
    found = []
    for value in body.allergens:
        match = match_allergen(value)
        if not match:
            raise HTTPException(422, f"unknown allergen '{value}'; use {sorted(ALLERGENS)}")
        found += match
    user.allergens = sorted(set(user.allergens) | set(found))
    db.commit()
    return {"allergens": user.allergens}


# Mounted last so the API routes above take priority. Serves /mcp.
app.mount("/", http_app)
