"""Accounts, password hashing and cookie sessions. Standard library only."""
import hashlib
import hmac
import os
import secrets
import threading
import time
from datetime import timedelta

from fastapi import Depends, Request, Response
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models, schemas
from .database import get_db
from .errors import ServiceError
from .models import utcnow

COOKIE = "gather_session"
SESSION_DAYS = 7
_N, _R, _P = 2 ** 14, 8, 1
MAX_FAILURES, WINDOW = 5, 300  # 5 wrong passwords, then wait 5 minutes
_failures: dict[str, list[float]] = {}
_lock = threading.Lock()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
        got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=_N, r=_R, p=_P)
        return hmac.compare_digest(got, bytes.fromhex(digest))
    except ValueError:
        return False


_DUMMY = hash_password(secrets.token_hex(8))  # so unknown emails take as long as wrong passwords


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(db: Session, user: models.User, response: Response) -> None:
    db.execute(delete(models.AuthSession).where(models.AuthSession.expires_at < utcnow()))
    token = secrets.token_urlsafe(32)
    db.add(models.AuthSession(token_hash=_token_hash(token), user_id=user.id,
                              expires_at=utcnow() + timedelta(days=SESSION_DAYS)))
    db.commit()
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax",
                        secure=os.getenv("COOKIE_SECURE", "").lower() in ("1", "true", "yes"), path="/")


def end_session(db: Session, request: Request, response: Response) -> None:
    token = request.cookies.get(COOKIE)
    if token:
        db.execute(delete(models.AuthSession).where(models.AuthSession.token_hash == _token_hash(token)))
        db.commit()
    response.delete_cookie(COOKIE, path="/")


def register(db: Session, payload: schemas.RegisterRequest) -> models.User:
    code = os.getenv("ORGANIZER_SIGNUP_CODE", "").strip()
    if payload.role == "organizer" and code and not hmac.compare_digest(payload.organizer_code.encode(), code.encode()):
        raise ServiceError(403, "That organizer sign-up code isn't right. Ask the person who runs this Gather site.")
    if db.scalar(select(models.User.id).where(models.User.email == payload.email)):
        raise ServiceError(409, "An account with that email already exists. Sign in instead.")
    first_organizer = payload.role == "organizer" and not db.scalar(
        select(models.User.id).where(models.User.role == "organizer").limit(1))
    org_name, org_type = "", ""
    if payload.role == "organizer":
        # Every organizer account is an organization with a name; full_name is the event leader. There is no "personal organizer".
        org_type = "company"
        org_name = payload.org_name
        if not org_name:
            raise ServiceError(422, "Enter your organization's name.")
        if len(org_name) < 2:
            raise ServiceError(422, "The organization name needs at least 2 characters.")
    user = models.User(full_name=payload.full_name, email=payload.email, role=payload.role,
                       org_name=org_name, org_type=org_type, password_hash=hash_password(payload.password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ServiceError(409, "An account with that email already exists. Sign in instead.")
    if first_organizer:
        # Events created before accounts existed belong to the first organizer.
        db.execute(update(models.Event).where(models.Event.owner_id.is_(None)).values(owner_id=user.id))
    db.commit()
    db.refresh(user)
    return user


def login(db: Session, payload: schemas.LoginRequest, client: str) -> models.User:
    key = f"{client}|{payload.email}"
    now = time.monotonic()
    with _lock:
        recent = [t for t in _failures.get(key, []) if now - t < WINDOW]
        if len(recent) >= MAX_FAILURES:
            raise ServiceError(429, "Too many wrong passwords. Wait a few minutes and try again.")
        _failures[key] = recent
    user = db.scalar(select(models.User).where(models.User.email == payload.email))
    ok = verify_password(payload.password, user.password_hash if user else _DUMMY)
    if not user or not ok:
        with _lock:
            _failures.setdefault(key, []).append(now)
        raise ServiceError(401, "Wrong email or password.")
    with _lock:
        _failures.pop(key, None)
    return user


def update_organization(db: Session, user: models.User, payload: schemas.OrganizationUpdate) -> models.User:
    user.org_name, user.org_type = payload.org_name, "company"
    db.commit()
    db.refresh(user)
    return user


def confirm_password(user: models.User, password: str, purpose: str = "account") -> None:
    """Ask the signed-in person for their password again before something that can't be undone.

    Wrong passwords are throttled like sign-in (5 misses, then 5 minutes). The error is a 403, never a 401: the web app
    treats a 401 as "your session ended" and would sign the person out for a typing mistake.
    """
    key = f"{purpose}|{user.id}"
    now = time.monotonic()
    with _lock:
        recent = [t for t in _failures.get(key, []) if now - t < WINDOW]
        if len(recent) >= MAX_FAILURES:
            raise ServiceError(429, "Too many wrong passwords. Wait a few minutes and try again.")
        _failures[key] = recent
    if not verify_password(password, user.password_hash):
        with _lock:
            _failures.setdefault(key, []).append(now)
        raise ServiceError(403, "That password isn't right.")
    with _lock:
        _failures.pop(key, None)


def team_login(db: Session, payload: schemas.TeamLogin, client: str) -> models.User:
    """Sign in with a team code. Wrong codes are throttled like wrong passwords (5 misses, then 5 minutes)."""
    from . import team  # here, not at the top: team.py is not needed by anything else in this file
    key = f"{client}|team-code"
    now = time.monotonic()
    with _lock:
        recent = [t for t in _failures.get(key, []) if now - t < WINDOW]
        if len(recent) >= MAX_FAILURES:
            raise ServiceError(429, "Too many wrong codes. Wait a few minutes and try again.")
        _failures[key] = recent
    try:
        user = team.sign_in_with_code(db, payload.code)
    except ServiceError as err:
        if err.status in (404, 409):
            with _lock:
                _failures.setdefault(key, []).append(now)
        raise
    with _lock:
        _failures.pop(key, None)
    return user


def current_user(request: Request, db: Session = Depends(get_db)) -> models.User:
    token = request.cookies.get(COOKIE)
    if token:
        row = db.get(models.AuthSession, _token_hash(token))
        if row and row.expires_at > utcnow():
            return row.user
    raise ServiceError(401, "Please sign in to continue.")


def organizer(user: models.User = Depends(current_user)) -> models.User:
    if user.role != "organizer":
        raise ServiceError(403, "Only organizers can do that.")
    return user


def participant(user: models.User = Depends(current_user)) -> models.User:
    if user.role != "attendee":
        raise ServiceError(403, "Sign in with an attendee account to register for events.")
    return user
