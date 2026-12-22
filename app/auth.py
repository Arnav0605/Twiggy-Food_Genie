import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session
from .db import get_db
from .models import Token, User

TOKEN_DAYS = 30
bearer = HTTPBearer(auto_error=False)


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)  # stored as naive UTC


def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}:{_scrypt(password, salt).hex()}"


def check_password(password: str, stored: str) -> bool:
    salt, digest = stored.split(":")
    return hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)).hex(), digest)


def _sha(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_token(db: Session, user: User) -> str:
    token = secrets.token_urlsafe(32)
    db.add(Token(token_hash=_sha(token), user_id=user.id,
                 expires_at=now() + timedelta(days=TOKEN_DAYS)))
    return token


def user_for_token(db: Session, token: str) -> User | None:
    """The one identity check. The MCP server will reuse it."""
    row = db.get(Token, _sha(token))
    if row is None or row.expires_at < now():
        return None
    return db.get(User, row.user_id)


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer),
                 db: Session = Depends(get_db)) -> User:
    user = user_for_token(db, creds.credentials) if creds else None
    if user is None:
        raise HTTPException(401, "Invalid or missing token")
    return user
