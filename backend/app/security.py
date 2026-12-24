from __future__ import annotations
import hashlib, hmac, os, secrets
from datetime import datetime, timedelta, timezone
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, InvalidHashError
from fastapi import Depends, HTTPException, Request, Cookie
from sqlalchemy import select
from sqlalchemy.orm import Session as DBSession
from .db import get_db
from .models import Session, User

PASSWORDS = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)
COOKIE_NAME = "benchline_session"
SESSION_DAYS = int(os.getenv("SESSION_DAYS", "7"))


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def hash_password(password: str) -> str:
    return PASSWORDS.hash(password)

def verify_password(password: str, encoded: str) -> bool:
    try:
        return PASSWORDS.verify(encoded, password)
    except (VerifyMismatchError, InvalidHashError, ValueError):
        return False

def new_session(db: DBSession, user: User) -> str:
    token = secrets.token_urlsafe(48)
    db.add(Session(user_id=user.id, token_hash=hash_secret(token), expires_at=datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)))
    return token

def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)

def current_user(request: Request, db: DBSession = Depends(get_db), benchline_session: str | None = Cookie(default=None)) -> User:
    if not benchline_session:
        raise HTTPException(401, "Sign in required")
    record = db.scalar(select(Session).where(Session.token_hash == hash_secret(benchline_session), Session.revoked_at.is_(None)))
    if not record or utc(record.expires_at) <= datetime.now(timezone.utc):
        raise HTTPException(401, "Session expired. Please sign in again.")
    user = db.get(User, record.user_id)
    if not user or not user.is_active:
        raise HTTPException(401, "Account is inactive")
    request.state.session_id = record.id
    return user

def maybe_current_user(request: Request, db: DBSession = Depends(get_db), benchline_session: str | None = Cookie(default=None)) -> User | None:
    if not benchline_session:
        return None
    record = db.scalar(select(Session).where(Session.token_hash == hash_secret(benchline_session), Session.revoked_at.is_(None)))
    if not record or utc(record.expires_at) <= datetime.now(timezone.utc):
        return None
    user = db.get(User, record.user_id)
    return user if user and user.is_active else None

def require_same_origin(request: Request):
    origin = request.headers.get("origin")
    if not origin:
        return
    expected = str(request.base_url).rstrip("/")
    forwarded = request.headers.get("x-forwarded-proto")
    host = request.headers.get("host", "")
    allowed = {expected}
    configured = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    allowed.update(item.strip().rstrip("/") for item in configured.split(",") if item.strip())
    if host:
        allowed.add(f"{forwarded or request.url.scheme}://{host}")
    if origin.rstrip("/") not in allowed:
        raise HTTPException(403, "Cross-origin request rejected")
