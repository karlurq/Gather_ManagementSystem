"""Uploaded images: profile pictures and event banners / photos.

Nothing here trusts the browser. The file's own bytes decide whether it is an image (PNG, JPEG, WebP or GIF), how big
it is, and what content type it is served with. SVG is refused on purpose: it can carry scripts. The web app already
shrinks pictures before sending them (see frontend/src/imageTools.ts), so these limits are generous safety nets.
"""
import struct

from sqlalchemy.orm import Session

from . import models
from .errors import ServiceError
from .locks import writes as _lock

MAX_AVATAR_BYTES = 1_000_000
MAX_EVENT_IMAGE_BYTES = 5_000_000
MAX_SIDE = 8000          # pixels; larger pictures are refused (a browser has to decode every one it shows)
MIN_SIDE = 16
MAX_GALLERY = 6          # photos besides the banner

KINDS = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}
FRIENDLY = "Use a JPG, PNG, WebP or GIF picture."


# ---------- reading the file itself ----------

def _png(d: bytes):
    if d[:8] == b"\x89PNG\r\n\x1a\n" and d[12:16] == b"IHDR" and len(d) >= 24:
        return "png", *struct.unpack(">II", d[16:24])


def _gif(d: bytes):
    if d[:6] in (b"GIF87a", b"GIF89a") and len(d) >= 10:
        return "gif", *struct.unpack("<HH", d[6:10])


def _jpeg(d: bytes):
    if d[:3] != b"\xff\xd8\xff":
        return None
    i, n = 2, len(d)
    while i + 4 <= n:
        if d[i] != 0xFF:
            i += 1
            continue
        marker = d[i + 1]
        if marker == 0xFF:           # padding
            i += 1
            continue
        if marker in (0x01, 0xD8) or 0xD0 <= marker <= 0xD7:  # markers without a length
            i += 2
            continue
        length = struct.unpack(">H", d[i + 2:i + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):  # start of frame
            if i + 9 > n:
                return None
            h, w = struct.unpack(">HH", d[i + 5:i + 9])
            return "jpeg", w, h
        i += 2 + length
    return None


def _webp(d: bytes):
    if d[:4] != b"RIFF" or d[8:12] != b"WEBP" or len(d) < 30:
        return None
    chunk = d[12:16]
    if chunk == b"VP8 ":                                  # lossy
        w, h = struct.unpack("<HH", d[26:30])
        return "webp", w & 0x3FFF, h & 0x3FFF
    if chunk == b"VP8L":                                  # lossless
        bits = int.from_bytes(d[21:25], "little")
        return "webp", (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if chunk == b"VP8X":                                  # extended (animation, alpha)
        w = int.from_bytes(d[24:27], "little") + 1
        h = int.from_bytes(d[27:30], "little") + 1
        return "webp", w, h
    return None


def inspect(data: bytes) -> tuple[str, int, int] | None:
    """(kind, width, height) when the bytes are a PNG, JPEG, WebP or GIF, else None."""
    for reader in (_png, _jpeg, _gif, _webp):
        try:
            found = reader(data)
        except (struct.error, IndexError):
            found = None
        if found:
            return found
    return None


def check(data: bytes, limit: int) -> tuple[str, int, int]:
    """Validate an upload. Returns (content type, width, height) or raises a ServiceError the UI can show."""
    if not data:
        raise ServiceError(400, "No picture was sent. Choose an image file.")
    if len(data) > limit:
        raise ServiceError(413, f"That picture is too big ({len(data) / 1e6:.1f} MB). The most allowed is {limit // 1_000_000} MB.")
    found = inspect(data)
    if not found:
        raise ServiceError(415, f"That file isn't a picture Gather can use. {FRIENDLY}")
    kind, width, height = found
    if width < MIN_SIDE or height < MIN_SIDE:
        raise ServiceError(400, f"That picture is too small. Use one at least {MIN_SIDE} pixels wide and tall.")
    if width > MAX_SIDE or height > MAX_SIDE:
        raise ServiceError(400, f"That picture is too large ({width} × {height}). Use one under {MAX_SIDE} pixels on each side.")
    return KINDS[kind], width, height


async def read_limited(request, limit: int) -> bytes:
    """The request body, refusing it as soon as it passes `limit` (so a huge upload is never held in memory)."""
    declared = request.headers.get("content-length", "")
    if declared.isdecimal() and int(declared) > limit:
        raise ServiceError(413, f"That picture is too big. The most allowed is {limit // 1_000_000} MB.")
    chunks, total = [], 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limit:
            raise ServiceError(413, f"That picture is too big. The most allowed is {limit // 1_000_000} MB.")
        chunks.append(chunk)
    return b"".join(chunks)


# ---------- who may load an image ----------

def can_view(db: Session, user: models.User, media: models.Media) -> bool:
    """Profile pictures are private to their owner. Event pictures follow the event: its organizer always sees them, and
    everyone signed in can see them once the event is out of Draft. They are addressed by an unguessable id, which is how
    the images of an invitation-only event stay with the people who were shown the event."""
    if media.kind == "avatar":
        return media.owner_id == user.id
    event = media.event
    if event is None:
        return False
    return event.owner_id == user.id or event.status != "Draft"


def get(db: Session, media_id: str) -> models.Media | None:
    return db.get(models.Media, media_id) if len(media_id) == 32 else None


# ---------- profile picture ----------

def _drop(db: Session, media_id: str | None) -> None:
    old = db.get(models.Media, media_id) if media_id else None
    if old is not None:
        db.delete(old)


def set_avatar(db: Session, user: models.User, data: bytes) -> models.User:
    content_type, width, height = check(data, MAX_AVATAR_BYTES)
    with _lock:
        row = models.Media(owner_id=user.id, kind="avatar", content_type=content_type, size=len(data),
                           width=width, height=height, data=data)
        db.add(row)
        db.flush()
        _drop(db, user.avatar_id)
        user.avatar_id = row.id
        db.commit()
    db.refresh(user)
    return user


def clear_avatar(db: Session, user: models.User) -> models.User:
    with _lock:
        _drop(db, user.avatar_id)
        user.avatar_id = None
        db.commit()
    db.refresh(user)
    return user


# ---------- event banner and photos (organizers) ----------

def _owned_event(db: Session, owner_id: int, event_id: int) -> models.Event:
    event = db.get(models.Event, event_id)
    if not event or event.owner_id != owner_id:
        raise ServiceError(404, "Event not found. It may have been deleted.")
    return event


def set_banner(db: Session, owner_id: int, event_id: int, data: bytes) -> models.Event:
    content_type, width, height = check(data, MAX_EVENT_IMAGE_BYTES)
    with _lock:
        event = _owned_event(db, owner_id, event_id)
        for old in [m for m in event.images if m.kind == "banner"]:
            event.images.remove(old)  # delete-orphan removes the row
        event.images.append(models.Media(owner_id=owner_id, kind="banner", content_type=content_type,
                                         size=len(data), width=width, height=height, data=data))
        db.commit()
    db.refresh(event)
    return event


def remove_banner(db: Session, owner_id: int, event_id: int) -> models.Event:
    with _lock:
        event = _owned_event(db, owner_id, event_id)
        for old in [m for m in event.images if m.kind == "banner"]:
            event.images.remove(old)
        db.commit()
    db.refresh(event)
    return event


def add_photo(db: Session, owner_id: int, event_id: int, data: bytes) -> models.Event:
    content_type, width, height = check(data, MAX_EVENT_IMAGE_BYTES)
    with _lock:
        event = _owned_event(db, owner_id, event_id)
        if len(event.gallery) >= MAX_GALLERY:
            raise ServiceError(400, f"An event can have up to {MAX_GALLERY} photos besides its banner. Remove one first.")
        event.images.append(models.Media(owner_id=owner_id, kind="gallery", content_type=content_type,
                                         size=len(data), width=width, height=height, data=data))
        db.commit()
    db.refresh(event)
    return event


def remove_photo(db: Session, owner_id: int, event_id: int, media_id: str) -> models.Event:
    with _lock:
        event = _owned_event(db, owner_id, event_id)
        photo = next((m for m in event.gallery if m.id == media_id), None)
        if photo is None:
            raise ServiceError(404, "That photo isn't on this event. It may already have been removed.")
        event.images.remove(photo)
        db.commit()
    db.refresh(event)
    return event
