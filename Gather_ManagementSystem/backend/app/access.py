"""Invitation codes for exclusive events: generating them, reading what a person typed or scanned, and throttling guesses.

A code is 8 characters from the same easy-to-read alphabet as ticket codes. Its QR code carries "GATHER-INVITE:<code>",
which differs from a ticket's "GATHER:<code>" so the door scanner never mistakes one for the other.
"""
import secrets
import threading
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models
from .errors import ServiceError

QR_PREFIX = "GATHER-INVITE:"
LENGTH = 8
MAX_MISSES, WINDOW = 8, 300  # 8 wrong codes, then wait 5 minutes
_misses: dict[int, list[float]] = {}
_lock = threading.Lock()


def new_code(db: Session) -> str:
    while True:
        code = "".join(secrets.choice(models._CODE_ALPHABET) for _ in range(LENGTH))
        if not db.scalar(select(models.Event.id).where(models.Event.access_code == code)):
            return code


def normalize(raw: str) -> str:
    """Accepts what a person types (AB3D-9KQ2) and what the QR code carries (GATHER-INVITE:AB3D9KQ2)."""
    code = (raw or "").strip().upper()
    if code.startswith(QR_PREFIX):
        code = code[len(QR_PREFIX):]
    return code.replace("-", "").replace(" ", "")


def check_not_throttled(user_id: int) -> None:
    now = time.monotonic()
    with _lock:
        recent = [t for t in _misses.get(user_id, []) if now - t < WINDOW]
        _misses[user_id] = recent
        if len(recent) >= MAX_MISSES:
            raise ServiceError(429, "Too many wrong invitation codes. Wait a few minutes and try again.")


def record_miss(user_id: int) -> None:
    with _lock:
        _misses.setdefault(user_id, []).append(time.monotonic())
