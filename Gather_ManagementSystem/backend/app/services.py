"""Business rules shared by the REST routes and the AI assistant, so both follow the same checks.

Organizer functions take an `owner_id` and only ever touch that organizer's events.
"""
import hmac
from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo
from pydantic import ValidationError
from sqlalchemy import select, func, case
from sqlalchemy.orm import Session, selectinload

from . import analytics as analytics_logic
from . import attendance as attendance_report_logic
from . import budget as budget_logic
from . import venues as venue_logic
from . import access, emailer, models, notifications, schemas, team
from .errors import ServiceError
from .insights import compute_insights, ACTIVE
from .locks import writes as _seats  # "is there a spot?" and "take the spot" as one step
from .models import utcnow

PUBLIC_STATUSES = ("Upcoming", "Published")
DEFAULT_LENGTH = timedelta(hours=2)
OPEN_ENDED_SCHEDULE = timedelta(days=7)  # how far sessions may run when an event has no end time


def validation_message(err: ValidationError) -> str:
    parts = []
    for e in err.errors():
        field = ".".join(str(x) for x in e["loc"] if x != "body")
        msg = str(e["msg"]).removeprefix("Value error, ")
        parts.append(f"{field}: {msg}" if field else msg)
    return "; ".join(parts)


def event_end(event) -> datetime:
    return event.ends_at or event.starts_at + DEFAULT_LENGTH


# ---------- events ----------

def counts_by_event(db: Session) -> dict[int, tuple[int, int, int]]:
    """event id -> (confirmed, checked in, waitlisted)"""
    confirmed = models.Attendee.status == "confirmed"
    rows = db.execute(
        select(models.Attendee.event_id,
               func.sum(case((confirmed, 1), else_=0)),
               func.sum(case((models.Attendee.checked_in.is_(True), 1), else_=0)),
               func.sum(case((confirmed, 0), else_=1)))
        .group_by(models.Attendee.event_id)
    ).all()
    return {r[0]: (int(r[1] or 0), int(r[2] or 0), int(r[3] or 0)) for r in rows}


def serialize_event(e: models.Event, counts: dict) -> schemas.EventOut:
    out = schemas.EventOut.model_validate(e)
    out.registered, out.checked_in, out.waitlisted = counts.get(e.id, (0, 0, 0))
    return out


def _owned(owner_id: int):
    return (select(models.Event).where(models.Event.owner_id == owner_id).order_by(models.Event.starts_at.asc())
            .options(selectinload(models.Event.images)))


def list_events(db: Session, owner_id: int) -> list[schemas.EventOut]:
    counts = counts_by_event(db)
    return [serialize_event(e, counts) for e in db.scalars(_owned(owner_id)).all()]


def get_event(db: Session, owner_id: int, event_id) -> models.Event:
    event = db.get(models.Event, event_id) if isinstance(event_id, int) else None
    if not event or event.owner_id != owner_id:
        raise ServiceError(404, "Event not found. It may have been deleted.")
    return event


def _registered(db: Session, event_id: int) -> int:
    return db.scalar(select(func.count(models.Attendee.id)).where(
        models.Attendee.event_id == event_id, models.Attendee.status == "confirmed")) or 0


# ---------- event dates can't be set in the past ----------

def _zone(name: str | None) -> tzinfo | None:
    try:
        return ZoneInfo(name) if name else None
    except Exception:
        return None


def check_dates_not_past(update, event: models.Event | None = None, tz_name: str | None = None) -> None:
    """Refuse a start or end date before today. Only dates being set or changed are checked, so an event that
    has already happened can still be renamed, marked completed, and so on.

    "Today" is the organizer's own calendar day (`tz_name`, e.g. Asia/Manila). Without a usable time zone,
    anything from the last 24 hours is allowed, because that may still be today where the caller is.
    """
    zone = _zone(tz_name)
    if zone:
        midnight = datetime.now(zone).replace(hour=0, minute=0, second=0, microsecond=0)
        earliest = midnight.astimezone(timezone.utc).replace(tzinfo=None)
    else:
        earliest = utcnow() - timedelta(days=1)
    minute = lambda d: d and d.replace(second=0, microsecond=0)  # the form edits to the minute
    for field, label in (("starts_at", "start"), ("ends_at", "end")):
        value = getattr(update, field)
        if value is None or (event is not None and minute(value) == minute(getattr(event, field))):
            continue
        if value < earliest:
            raise ServiceError(422, f"The event can't {label} on a past date. Choose today or a later date.")


def create_event(db: Session, owner_id: int, payload: schemas.EventCreate, tz_name: str | None = None) -> schemas.EventOut:
    check_dates_not_past(payload, tz_name=tz_name)
    with _seats:
        venue = _link_venue(db, owner_id, None, payload)
        if venue:
            _check_venue_booking(db, venue, None, payload)
        event = models.Event(owner_id=owner_id, **payload.model_dump())
        if event.is_exclusive:
            event.access_code = access.new_code(db)
        db.add(event)
        db.commit()
    db.refresh(event)
    return serialize_event(event, counts_by_event(db))


def _check_capacity(db: Session, event: models.Event, capacity: int):
    reg = _registered(db, event.id)
    if capacity < reg:
        raise ServiceError(400, f"{reg} people are already registered, so capacity can't be lower than {reg}. "
                                "Remove attendees first or choose a higher capacity.")


def merged_update(db: Session, owner_id: int, event_id: int, fields: dict) -> tuple[models.Event, schemas.EventUpdate]:
    """Apply a partial change on top of the current event and validate the result (without saving)."""
    event = get_event(db, owner_id, event_id)
    current = {k: getattr(event, k) for k in
               ("title", "category", "description", "venue", "venue_id", "starts_at", "ends_at", "capacity", "status",
                "is_free", "price_cents", "is_exclusive")}
    current.update({k: v for k, v in fields.items() if v is not None or k in ("ends_at", "venue_id")})
    # Typing a different place (without choosing a saved venue) means the event no longer uses the saved one.
    typed = fields.get("venue")
    if "venue_id" not in fields and typed is not None and typed.strip() != event.venue:
        current["venue_id"] = None
    try:
        update = schemas.EventUpdate(**current)
    except ValidationError as err:
        raise ServiceError(422, validation_message(err))
    _check_capacity(db, event, update.capacity)
    return event, update


def _save_event(db: Session, event: models.Event, update: schemas.EventUpdate,
                tz_name: str | None = None) -> schemas.EventOut:
    check_dates_not_past(update, event, tz_name)
    with _seats:
        _check_capacity(db, event, update.capacity)
        venue = _link_venue(db, event.owner_id, event, update)
        if venue:
            _check_venue_booking(db, venue, event, update)
        before = notifications.snapshot(event)
        old_start, old_end = event.starts_at, event.ends_at
        # Moving the whole event (same length) moves its agenda with it.
        # Making it longer or shorter leaves sessions where they are.
        old_length = event.ends_at - event.starts_at if event.ends_at else None
        new_length = update.ends_at - update.starts_at if update.ends_at else None
        shift = update.starts_at - event.starts_at if old_length == new_length else timedelta(0)
        window_end = update.ends_at or update.starts_at + OPEN_ENDED_SCHEDULE
        outside = [s.title for s in event.sessions
                   if s.starts_at + shift < update.starts_at or s.ends_at + shift > window_end]
        if outside:
            raise ServiceError(400, f"These sessions would fall outside the event: {', '.join(outside[:3])}. "
                                    "Extend the event or change the agenda first.")
        for s in event.sessions:
            s.starts_at += shift
            s.ends_at += shift
        for key, value in update.model_dump().items():
            setattr(event, key, value)
        # The code lives exactly as long as the event is exclusive. Switching off and on again makes a fresh one.
        if not event.is_exclusive:
            event.access_code = None
        elif not event.access_code:
            event.access_code = access.new_code(db)
        db.flush()
        team.event_moved(db, event, old_start, old_end, before["status"], before["venue"])
        notifications.event_changed(db, event, before)
        promote_waitlist(db, event)
        db.commit()
    db.refresh(event)
    return serialize_event(event, counts_by_event(db))


def renew_access_code(db: Session, owner_id: int, event_id: int) -> schemas.EventOut:
    """Replace an exclusive event's code (say it was shared too widely). People already registered keep their tickets."""
    with _seats:
        event = get_event(db, owner_id, event_id)
        if not event.is_exclusive:
            raise ServiceError(400, "This event isn't exclusive, so it has no invitation code.")
        event.access_code = access.new_code(db)
        db.commit()
    db.refresh(event)
    return serialize_event(event, counts_by_event(db))


def update_event(db: Session, owner_id: int, event_id: int, payload: schemas.EventUpdate,
                 tz_name: str | None = None) -> schemas.EventOut:
    return _save_event(db, get_event(db, owner_id, event_id), payload, tz_name)


def patch_event(db: Session, owner_id: int, event_id: int, fields: dict, tz_name: str | None = None) -> schemas.EventOut:
    event, update = merged_update(db, owner_id, event_id, fields)
    return _save_event(db, event, update, tz_name)


def delete_event(db: Session, owner_id: int, event_id: int):
    with _seats:
        event = get_event(db, owner_id, event_id)
        notifications.event_deleted(db, event)
        team.event_deleted(db, event)
        db.delete(event)
        db.commit()


# ---------- agenda (event scheduling) ----------

def list_sessions(db: Session, owner_id: int, event_id: int) -> list[models.AgendaItem]:
    return list(get_event(db, owner_id, event_id).sessions)


def check_session(event: models.Event, data: schemas.SessionIn, ignore_id: int | None = None) -> None:
    window_end = event.ends_at or event.starts_at + OPEN_ENDED_SCHEDULE
    if data.starts_at < event.starts_at or data.ends_at > window_end:
        raise ServiceError(400, "The session must fall between the event's start and end time.")
    for other in event.sessions:
        if other.id == ignore_id or not (data.starts_at < other.ends_at and other.starts_at < data.ends_at):
            continue
        if data.room and data.room.lower() == other.room.lower():
            raise ServiceError(409, f"{data.room} is already used by “{other.title}” at that time.")
        if data.speaker and data.speaker.lower() == other.speaker.lower():
            raise ServiceError(409, f"{data.speaker} is already speaking in “{other.title}” at that time.")


def add_session(db: Session, owner_id: int, event_id: int, data: schemas.SessionIn) -> models.AgendaItem:
    with _seats:
        event = get_event(db, owner_id, event_id)
        check_session(event, data)
        item = models.AgendaItem(**data.model_dump())
        event.sessions.append(item)
        notifications.agenda_changed(db, event)
        db.commit()
    db.refresh(item)
    return item


def _session(db: Session, owner_id: int, session_id: int) -> models.AgendaItem:
    item = db.get(models.AgendaItem, session_id)
    if not item or item.event.owner_id != owner_id:
        raise ServiceError(404, "Session not found. It may have been removed.")
    return item


def update_session(db: Session, owner_id: int, session_id: int, data: schemas.SessionIn) -> models.AgendaItem:
    with _seats:
        item = _session(db, owner_id, session_id)
        check_session(item.event, data, ignore_id=item.id)
        changed = any(getattr(item, key) != value for key, value in data.model_dump().items())
        for key, value in data.model_dump().items():
            setattr(item, key, value)
        if changed:
            notifications.agenda_changed(db, item.event)
        db.commit()
    db.refresh(item)
    return item


def delete_session(db: Session, owner_id: int, session_id: int):
    with _seats:
        item = _session(db, owner_id, session_id)
        event = item.event
        db.delete(item)
        notifications.agenda_changed(db, event)
        db.commit()


# ---------- venues ----------

MAX_VENUES = 200  # per organizer


def _owned_venue(db: Session, owner_id: int, venue_id) -> models.Venue:
    venue = db.get(models.Venue, venue_id) if isinstance(venue_id, int) else None
    if not venue or venue.owner_id != owner_id:
        raise ServiceError(404, "Venue not found. It may have been removed.")
    return venue


def _venue_bookings(db: Session, owner_id: int) -> dict[int, list[dict]]:
    """venue id -> the events that use it (any status), for all of one organizer's venues (one query)."""
    counts = counts_by_event(db)
    out: dict[int, list[dict]] = {}
    for e in db.scalars(select(models.Event).where(
            models.Event.owner_id == owner_id, models.Event.venue_id.is_not(None))).all():
        out.setdefault(e.venue_id, []).append(
            dict(id=e.id, title=e.title, status=e.status, starts_at=e.starts_at, ends_at=e.ends_at,
                 capacity=e.capacity, registered=counts.get(e.id, (0, 0, 0))[0]))
    return out


def _booking_out(b: dict) -> dict:
    return {**b, "starts_at": schemas.iso_z(b["starts_at"]), "ends_at": schemas.iso_z(b["ends_at"])}


def venue_out(v: models.Venue, bookings: list[dict], detail: bool = False) -> dict:
    upcoming, earlier = venue_logic.split_bookings(bookings, utcnow())
    out = {
        "id": v.id, "name": v.name, "address": v.address, "city": v.city, "capacity": v.capacity,
        "contact_name": v.contact_name, "contact_phone": v.contact_phone, "contact_email": v.contact_email,
        "rental": budget_logic.money(v.rental_cents), "amenities": venue_logic.split_amenities(v.amenities),
        "notes": v.notes, "active": v.active, "created_at": schemas.iso_z(v.created_at),
        "events": len(bookings), "upcoming": len(upcoming),
        "next_booking": _booking_out(upcoming[0]) if upcoming else None,
    }
    if detail:
        out["upcoming_bookings"] = [_booking_out(b) for b in upcoming]
        out["earlier_bookings"] = [_booking_out(b) for b in earlier[:50]]
    return out


def list_venues(db: Session, owner_id: int) -> dict:
    bookings = _venue_bookings(db, owner_id)
    rows = db.scalars(select(models.Venue).where(models.Venue.owner_id == owner_id)).all()
    rows = sorted(rows, key=lambda v: (not v.active, venue_logic.name_key(v.name)))
    return {"currency": budget_logic.currency(), "venues": [venue_out(v, bookings.get(v.id, [])) for v in rows]}


def get_venue(db: Session, owner_id: int, venue_id: int) -> dict:
    venue = _owned_venue(db, owner_id, venue_id)
    return {"currency": budget_logic.currency(),
            "venue": venue_out(venue, _venue_bookings(db, owner_id).get(venue.id, []), detail=True)}


def _venue_fields(data: schemas.VenueIn) -> dict:
    fields = data.model_dump(exclude={"rental", "amenities"})
    return {**fields, "rental_cents": _cents(data.rental), "amenities": venue_logic.join_amenities(data.amenities)}


def _check_venue_name(db: Session, owner_id: int, name: str, ignore_id: int | None = None) -> None:
    key = venue_logic.name_key(name)
    for v in db.scalars(select(models.Venue).where(models.Venue.owner_id == owner_id)).all():
        if v.id != ignore_id and venue_logic.name_key(v.name) == key:
            raise ServiceError(409, f"You already have a venue called “{v.name}”. Edit that one or choose a different name.")


def create_venue(db: Session, owner_id: int, data: schemas.VenueIn) -> dict:
    with _seats:
        count = db.scalar(select(func.count(models.Venue.id)).where(models.Venue.owner_id == owner_id)) or 0
        if count >= MAX_VENUES:
            raise ServiceError(400, f"You can save up to {MAX_VENUES} venues. Delete ones you no longer use.")
        _check_venue_name(db, owner_id, data.name)
        venue = models.Venue(owner_id=owner_id, **_venue_fields(data))
        db.add(venue)
        db.commit()
    db.refresh(venue)
    return get_venue(db, owner_id, venue.id)


def update_venue(db: Session, owner_id: int, venue_id: int, data: schemas.VenueIn) -> dict:
    with _seats:
        venue = _owned_venue(db, owner_id, venue_id)
        _check_venue_name(db, owner_id, data.name, ignore_id=venue.id)
        linked = list(db.scalars(select(models.Event).where(models.Event.venue_id == venue.id)).all())
        now = utcnow()
        if data.capacity is not None:
            too_big = [e.title for e in linked if e.status in venue_logic.ACTIVE and event_end(e) >= now
                       and e.capacity > data.capacity]
            if too_big:
                raise ServiceError(400, f"These upcoming events need more than {data.capacity} places: "
                                        f"{', '.join(too_big[:3])}. Lower their capacity first or keep a larger venue capacity.")
        before = {e.id: notifications.snapshot(e) for e in linked}
        for key, value in _venue_fields(data).items():
            setattr(venue, key, value)
        for e in linked:
            e.venue = venue.name  # a rename reaches every event that uses it
        db.flush()
        for e in linked:
            notifications.event_changed(db, e, before[e.id])  # registered people hear about a changed venue name
            if e.venue != before[e.id]["venue"]:
                team.event_moved(db, e, e.starts_at, e.ends_at, e.status, before[e.id]["venue"])
        db.commit()
    return get_venue(db, owner_id, venue_id)


def delete_venue(db: Session, owner_id: int, venue_id: int) -> dict:
    with _seats:
        venue = _owned_venue(db, owner_id, venue_id)
        used = db.scalar(select(func.count(models.Event.id)).where(models.Event.venue_id == venue.id)) or 0
        if used:
            raise ServiceError(409, f"“{venue.name}” is used by {used} event{'s' if used != 1 else ''}. "
                                    "Archive it instead, or choose another venue for those events first.")
        db.delete(venue)
        db.commit()
    return {"message": "Venue deleted."}


def venue_availability(db: Session, owner_id: int, starts_at: datetime, ends_at: datetime | None,
                       capacity: int | None, ignore_event_id: int | None = None) -> dict:
    """Every active venue, whether it is free at that time and big enough."""
    if ends_at is not None and ends_at < starts_at:
        raise ServiceError(422, "The end time must be after the start time.")
    mine = db.scalars(select(models.Venue).where(models.Venue.owner_id == owner_id, models.Venue.active.is_(True))).all()
    rows = venue_logic.availability(
        [dict(id=v.id, name=v.name, city=v.city, capacity=v.capacity) for v in mine],
        _venue_bookings(db, owner_id), starts_at, ends_at, capacity, ignore_event_id)
    rental = {v.id: budget_logic.money(v.rental_cents) for v in mine}
    return {"currency": budget_logic.currency(),
            "venues": [{**r, "rental": rental[r["id"]], "conflicts": [_booking_out(c) for c in r["conflicts"]]} for r in rows]}


def _link_venue(db: Session, owner_id: int, event: models.Event | None, update) -> models.Venue | None:
    """Check the saved venue an event asks for and make the event's venue text its name.

    `update` is the EventCreate/EventUpdate being applied; `event` is the current row (None when creating).
    """
    if update.venue_id is None:
        return None
    venue = db.get(models.Venue, update.venue_id)
    if not venue or venue.owner_id != owner_id:
        raise ServiceError(404, "That venue wasn't found. Choose another one, or type the place instead.")
    if not venue.active and not (event and event.venue_id == venue.id):
        raise ServiceError(400, f"“{venue.name}” is archived. Restore it on the Venues page or choose another venue.")
    update.venue = venue.name
    return venue


def _check_venue_booking(db: Session, venue: models.Venue, event: models.Event | None, update) -> None:
    """Refuse a double booking, or more people than the venue holds. Only checks what the edit changes, so
    renaming an event or marking it completed is never blocked by an older problem."""
    moved = (event is None or event.venue_id != venue.id or event.starts_at != update.starts_at
             or event.ends_at != update.ends_at or event.status not in venue_logic.ACTIVE)
    if update.status in venue_logic.ACTIVE and moved:
        bookings = _venue_bookings(db, venue.owner_id).get(venue.id, [])
        clash = venue_logic.conflicts(bookings, update.starts_at, update.ends_at, ignore_id=event.id if event else None)
        if clash:
            raise ServiceError(409, f"“{venue.name}” is already booked for “{clash[0]['title']}” during that time. "
                                    "Choose another time or another venue.")
    resized = event is None or event.venue_id != venue.id or event.capacity != update.capacity
    if update.status in venue_logic.ACTIVE and resized and venue_logic.too_small(venue.capacity, update.capacity):
        raise ServiceError(400, f"“{venue.name}” holds {venue.capacity} people, but this event's capacity is "
                                f"{update.capacity}. Lower the event's capacity or choose a bigger venue.")


def add_venue_cost_to_budget(db: Session, owner_id: int, event_id: int) -> dict:
    """Add the event's venue rental as a planned expense (once)."""
    with _seats:
        event = get_event(db, owner_id, event_id)
        venue = event.place
        if venue is None:
            raise ServiceError(400, "This event doesn't use a saved venue. Choose one in the event form first.")
        if not venue.rental_cents:
            raise ServiceError(400, f"“{venue.name}” has no rental cost saved. Add one on the Venues page first.")
        description = f"Venue rental: {venue.name}"
        if any(i.kind == "expense" and i.description == description for i in event.budget_items):
            raise ServiceError(409, "The venue rental is already in this event's budget.")
        if len(event.budget_items) >= MAX_BUDGET_ITEMS:
            raise ServiceError(400, f"An event can have up to {MAX_BUDGET_ITEMS} budget lines. Combine some smaller ones.")
        event.budget_items.append(models.BudgetItem(kind="expense", category="Venue", description=description,
                                                    vendor=venue.name, planned_cents=venue.rental_cents))
        db.commit()
    return event_budget(db, owner_id, event_id)


# ---------- budget tracking ----------

MAX_BUDGET_ITEMS = 500  # per event


def _cents(amount) -> int | None:
    """An amount already validated to two decimal places, as whole cents."""
    return None if amount is None else int(amount * 100)


def _budget_row(i: models.BudgetItem) -> dict:
    return dict(id=i.id, kind=i.kind, category=i.category, description=i.description, vendor=i.vendor, notes=i.notes,
                planned_cents=i.planned_cents, actual_cents=i.actual_cents, paid=i.paid)


def _budget_rows(db: Session, owner_id: int) -> dict[int, list[dict]]:
    """event id -> budget lines, for all of one organizer's events (one query)."""
    out: dict[int, list[dict]] = {}
    for item in db.scalars(select(models.BudgetItem).join(models.Event)
                           .where(models.Event.owner_id == owner_id).order_by(models.BudgetItem.id)).all():
        out.setdefault(item.event_id, []).append(_budget_row(item))
    return out


def event_budget(db: Session, owner_id: int, event_id: int) -> dict:
    event = get_event(db, owner_id, event_id)
    report = budget_logic.summarize_event(
        dict(status=event.status, budget_limit_cents=event.budget_limit_cents),
        [_budget_row(i) for i in event.budget_items], _registered(db, event.id))
    return {"currency": budget_logic.currency(),
            "event": {"id": event.id, "title": event.title, "status": event.status,
                      "starts_at": schemas.iso_z(event.starts_at)},
            **report}


def budget_overview(db: Session, owner_id: int) -> dict:
    events = [dict(id=e.id, title=e.title, status=e.status, starts_at=schemas.iso_z(e.starts_at),
                   budget_limit_cents=e.budget_limit_cents) for e in db.scalars(_owned(owner_id)).all()]
    return {"currency": budget_logic.currency(), **budget_logic.summarize_all(events, _budget_rows(db, owner_id))}


def set_budget_limit(db: Session, owner_id: int, event_id: int, data: schemas.BudgetLimitIn) -> dict:
    get_event(db, owner_id, event_id).budget_limit_cents = _cents(data.limit)
    db.commit()
    return event_budget(db, owner_id, event_id)


def _budget_fields(data: schemas.BudgetItemIn) -> dict:
    fields = data.model_dump(exclude={"planned", "actual"})
    return {**fields, "planned_cents": _cents(data.planned), "actual_cents": _cents(data.actual)}


def add_budget_item(db: Session, owner_id: int, event_id: int, data: schemas.BudgetItemIn) -> dict:
    event = get_event(db, owner_id, event_id)
    if len(event.budget_items) >= MAX_BUDGET_ITEMS:
        raise ServiceError(400, f"An event can have up to {MAX_BUDGET_ITEMS} budget lines. Combine some smaller ones.")
    event.budget_items.append(models.BudgetItem(**_budget_fields(data)))
    db.commit()
    return event_budget(db, owner_id, event_id)


def _budget_item(db: Session, owner_id: int, item_id: int) -> models.BudgetItem:
    item = db.get(models.BudgetItem, item_id)
    if not item or item.event.owner_id != owner_id:
        raise ServiceError(404, "Budget line not found. It may have been removed.")
    return item


def update_budget_item(db: Session, owner_id: int, item_id: int, data: schemas.BudgetItemIn) -> dict:
    item = _budget_item(db, owner_id, item_id)
    for key, value in _budget_fields(data).items():
        setattr(item, key, value)
    db.commit()
    return event_budget(db, owner_id, item.event_id)


def delete_budget_item(db: Session, owner_id: int, item_id: int) -> dict:
    item = _budget_item(db, owner_id, item_id)
    event_id = item.event_id
    db.delete(item)
    db.commit()
    return event_budget(db, owner_id, event_id)


# ---------- attendees ----------

def promote_waitlist(db: Session, event: models.Event) -> int:
    """Move the longest-waiting people into free spots. Does not commit."""
    if event.status in ("Cancelled", "Completed") or event_end(event) < utcnow():
        return 0
    free = event.capacity - _registered(db, event.id)
    if free <= 0:
        return 0
    waiting = db.scalars(select(models.Attendee).where(
        models.Attendee.event_id == event.id, models.Attendee.status == "waitlisted")
        .order_by(models.Attendee.registered_at, models.Attendee.id).limit(free)).all()
    for a in waiting:
        a.status = "confirmed"
        notifications.add(db, a.user_id, "waitlist_promoted", f"You're in: {event.title}",
                          "A spot opened and you moved off the waitlist. Your ticket code is in My tickets.", event)
        emailer.queue_registration(db, a, event, promoted=True)
    if waiting:
        names = ", ".join(a.full_name for a in waiting[:3]) + (f" and {len(waiting) - 3} more" if len(waiting) > 3 else "")
        notifications.to_organizer(db, event, "waitlist_promoted", f"Waitlist moved up: {event.title}",
                                   f"Now confirmed: {names}.")
    db.flush()
    return len(waiting)


def _duplicate(db: Session, event_id: int, email: str, ignore_id: int | None = None) -> bool:
    stmt = select(models.Attendee.id).where(
        models.Attendee.event_id == event_id, func.lower(models.Attendee.email) == email)
    if ignore_id is not None:
        stmt = stmt.where(models.Attendee.id != ignore_id)
    return db.scalar(stmt.limit(1)) is not None


def check_registration(db: Session, owner_id: int, payload: schemas.AttendeeCreate) -> tuple[models.Event, str]:
    """Returns the event and the status the new registration would get."""
    event = get_event(db, owner_id, payload.event_id)
    if event.status == "Cancelled":
        raise ServiceError(400, "This event is cancelled, so it can't take new registrations.")
    if _duplicate(db, event.id, payload.email):
        raise ServiceError(409, f"{payload.email} is already registered for “{event.title}”.")
    return event, "confirmed" if _registered(db, event.id) < event.capacity else "waitlisted"


def register_attendee(db: Session, owner_id: int, payload: schemas.AttendeeCreate) -> models.Attendee:
    with _seats:
        event, status = check_registration(db, owner_id, payload)
        attendee = models.Attendee(status=status, **payload.model_dump())
        db.add(attendee)
        db.flush()  # gives the registration its ticket code, which the email contains
        emailer.queue_registration(db, attendee, event)
        db.commit()
    db.refresh(attendee)
    return attendee


def list_attendees(db: Session, owner_id: int, event_id: int | None = None) -> list[models.Attendee]:
    stmt = (select(models.Attendee).join(models.Event).where(models.Event.owner_id == owner_id)
            .order_by(models.Attendee.registered_at.desc(), models.Attendee.id.desc()))
    if event_id is not None:
        stmt = stmt.where(models.Attendee.event_id == event_id)
    return list(db.scalars(stmt).all())


def get_attendee(db: Session, owner_id: int, attendee_id) -> models.Attendee:
    attendee = db.get(models.Attendee, attendee_id) if isinstance(attendee_id, int) else None
    if not attendee or attendee.event.owner_id != owner_id:
        raise ServiceError(404, "Attendee not found. They may have been removed.")
    return attendee


def update_attendee(db: Session, owner_id: int, attendee_id: int, data: schemas.AttendeeDetails) -> models.Attendee:
    attendee = get_attendee(db, owner_id, attendee_id)
    if attendee.user_id and data.email != attendee.email:
        raise ServiceError(400, "This person registered with their own account, so their email can't be changed.")
    if _duplicate(db, attendee.event_id, data.email, ignore_id=attendee.id):
        raise ServiceError(409, f"{data.email} is already registered for this event.")
    for key, value in data.model_dump().items():
        setattr(attendee, key, value)
    db.commit()
    db.refresh(attendee)
    return attendee


def _apply_check_in(db: Session, attendee: models.Attendee, value: bool) -> models.Attendee:
    if value and attendee.status != "confirmed":
        raise ServiceError(400, f"{attendee.full_name} is on the waitlist. Free a spot or raise the capacity first.")
    if value and attendee.event.status == "Cancelled":
        raise ServiceError(400, "This event is cancelled, so nobody can be checked in.")
    if value and not attendee.checked_in:
        attendee.checked_in_at = utcnow()
    elif not value:
        attendee.checked_in_at = None
        attendee.session_checkins.clear()  # not here, so not at any session either
    attendee.checked_in = value
    db.commit()
    db.refresh(attendee)
    return attendee


def set_check_in(db: Session, owner_id: int, attendee_id: int, value: bool | None = None) -> models.Attendee:
    attendee = get_attendee(db, owner_id, attendee_id)
    return _apply_check_in(db, attendee, (not attendee.checked_in) if value is None else value)


QR_PREFIX = "GATHER:"


def normalize_ticket_code(raw: str) -> str:
    """Accepts what a person types (AB3D-9KQ2) and what a ticket's QR code carries (GATHER:AB3D9KQ2)."""
    code = raw.strip().upper()
    if code.startswith(QR_PREFIX):
        code = code[len(QR_PREFIX):]
    return code.replace("-", "").replace(" ", "")


def check_in_by_code(db: Session, owner_id: int, event_id: int, code: str) -> models.Attendee:
    event = get_event(db, owner_id, event_id)
    code = normalize_ticket_code(code)
    attendee = db.scalar(select(models.Attendee).where(
        models.Attendee.event_id == event.id, models.Attendee.ticket_code == code))
    if not attendee:
        raise ServiceError(404, "No registration for this event has that ticket code.")
    if attendee.checked_in:
        raise ServiceError(409, f"{attendee.full_name} is already checked in.")
    return _apply_check_in(db, attendee, True)


# ---------- attendance monitoring ----------

def attendance(db: Session, owner_id: int, event_id: int) -> dict:
    """Live attendance for one event: totals, no-shows, arrivals over time, per-session turnout and the roster."""
    event = get_event(db, owner_id, event_id)
    marks: dict[int, set[int]] = {}
    session_ids = [s.id for s in event.sessions]
    if session_ids:
        for session_id, attendee_id in db.execute(select(models.SessionCheckIn.session_id, models.SessionCheckIn.attendee_id)
                                                  .where(models.SessionCheckIn.session_id.in_(session_ids))).all():
            marks.setdefault(session_id, set()).add(attendee_id)
    return attendance_report_logic.summarize(
        dict(id=event.id, title=event.title, status=event.status, starts_at=event.starts_at,
             ends_at=event.ends_at, capacity=event.capacity),
        [dict(id=a.id, full_name=a.full_name, email=a.email, phone=a.phone, ticket_code=a.ticket_code, status=a.status,
              checked_in=a.checked_in, checked_in_at=a.checked_in_at) for a in event.attendees],
        [dict(id=s.id, title=s.title, speaker=s.speaker, room=s.room, starts_at=s.starts_at, ends_at=s.ends_at)
         for s in event.sessions],
        marks, utcnow())


def _mark_session(db: Session, item: models.AgendaItem, attendee: models.Attendee, present: bool) -> dict:
    existing = db.scalar(select(models.SessionCheckIn).where(
        models.SessionCheckIn.session_id == item.id, models.SessionCheckIn.attendee_id == attendee.id))
    if present:
        if attendee.status != "confirmed":
            raise ServiceError(400, f"{attendee.full_name} is on the waitlist, so they can't be marked present.")
        if item.event.status == "Cancelled":
            raise ServiceError(400, "This event is cancelled, so nobody can be marked present.")
        if not existing:
            db.add(models.SessionCheckIn(session_id=item.id, attendee_id=attendee.id))
        if not attendee.checked_in:  # being in a session means they are at the event
            attendee.checked_in, attendee.checked_in_at = True, utcnow()
    elif existing:
        db.delete(existing)
    db.commit()
    return {"session_id": item.id, "attendee_id": attendee.id, "full_name": attendee.full_name, "present": present,
            "already": bool(existing) == present}


def set_session_attendance(db: Session, owner_id: int, session_id: int, attendee_id: int, present: bool = True) -> dict:
    item = _session(db, owner_id, session_id)
    attendee = get_attendee(db, owner_id, attendee_id)
    if attendee.event_id != item.event_id:
        raise ServiceError(400, "That person isn't registered for this session's event.")
    return _mark_session(db, item, attendee, present)


def session_check_in_by_code(db: Session, owner_id: int, session_id: int, code: str) -> dict:
    item = _session(db, owner_id, session_id)
    code = normalize_ticket_code(code)
    attendee = db.scalar(select(models.Attendee).where(
        models.Attendee.event_id == item.event_id, models.Attendee.ticket_code == code))
    if not attendee:
        raise ServiceError(404, "No registration for this event has that ticket code.")
    result = _mark_session(db, item, attendee, True)
    if result["already"]:
        raise ServiceError(409, f"{attendee.full_name} is already marked present for “{item.title}”.")
    return result


def _remove(db: Session, attendee: models.Attendee, by_attendee: bool):
    with _seats:
        event = attendee.event
        if by_attendee:
            place = "waitlist place" if attendee.status == "waitlisted" else "registration"
            notifications.to_organizer(db, event, "registration_cancelled", f"Cancellation: {event.title}",
                                       f"{attendee.full_name} cancelled their {place}.")
        elif event.status not in ("Cancelled", "Completed") and event_end(event) >= utcnow():
            notifications.add(db, attendee.user_id, "registration_removed", f"Registration removed: {event.title}",
                              "The organizer removed your registration for this event.", event)
        db.delete(attendee)
        db.flush()
        promote_waitlist(db, event)
        db.commit()


def delete_attendee(db: Session, owner_id: int, attendee_id: int):
    _remove(db, get_attendee(db, owner_id, attendee_id), by_attendee=False)


# ---------- participants (self-service) ----------

def to_public(event: models.Event, counts: dict) -> schemas.PublicEvent:
    reg, _, wait = counts.get(event.id, (0, 0, 0))
    return schemas.PublicEvent(
        id=event.id, title=event.title, category=event.category, description=event.description, venue=event.venue,
        venue_address=", ".join(p for p in (event.place.address, event.place.city) if p) if event.place else "",
        starts_at=event.starts_at, ends_at=event.ends_at, capacity=event.capacity, status=event.status,
        organizer=event.owner.host_name if event.owner else "", registered=reg, waitlisted=wait,
        sessions=[schemas.SessionOut.model_validate(s) for s in event.sessions],
        is_free=event.is_free, price_cents=event.price_cents, is_exclusive=event.is_exclusive,
        currency=budget_logic.currency(), banner_url=event.banner_url,
        gallery=[schemas.ImageOut.model_validate(m) for m in event.gallery])


def open_events(db: Session) -> list[models.Event]:
    """Events attendees can browse and join: open for sign-ups and not started yet. The one place this rule lives.
    Exclusive (invitation-only) events are left out; people reach those with their code (see unlock_event)."""
    return list(db.scalars(select(models.Event).where(
        models.Event.owner_id.is_not(None), models.Event.status.in_(PUBLIC_STATUSES),
        models.Event.is_exclusive.is_(False),
        models.Event.starts_at > utcnow()).order_by(models.Event.starts_at)
        .options(selectinload(models.Event.images))).all())


def unlock_event(db: Session, user: models.User, raw_code: str) -> schemas.PublicEvent:
    """Show an exclusive event to someone who has its invitation code. Wrong codes are throttled per person."""
    access.check_not_throttled(user.id)
    code = access.normalize(raw_code)
    event = db.scalar(select(models.Event).where(models.Event.access_code == code)) if len(code) == access.LENGTH else None
    if (not event or not event.is_exclusive or event.owner_id is None or event.status not in PUBLIC_STATUSES
            or event.starts_at <= utcnow()):
        access.record_miss(user.id)
        raise ServiceError(404, "No open event has that invitation code. Check it and try again.")
    return to_public(event, counts_by_event(db))


def public_events(db: Session) -> list[schemas.PublicEvent]:
    """Open events that haven't started yet."""
    counts = counts_by_event(db)
    return [to_public(e, counts) for e in open_events(db)]


def self_register(db: Session, user: models.User, event_id: int, data: schemas.SelfRegistration) -> models.Attendee:
    with _seats:
        event = db.get(models.Event, event_id)
        if not event or event.owner_id is None or event.status == "Draft":
            raise ServiceError(404, "Event not found.")
        if event.status not in PUBLIC_STATUSES or event.starts_at <= utcnow():
            raise ServiceError(400, "Registration for this event is closed.")
        if event.is_exclusive:
            access.check_not_throttled(user.id)
            if not event.access_code or not hmac.compare_digest(access.normalize(data.access_code).encode(), event.access_code.encode()):
                access.record_miss(user.id)
                raise ServiceError(403, "This event is by invitation. Scan its QR code or enter its invitation code to join.")
        if _duplicate(db, event.id, user.email):
            raise ServiceError(409, f"{user.email} is already registered for this event. "
                                    "If it isn't in My tickets, contact the organizer.")
        status = "confirmed" if _registered(db, event.id) < event.capacity else "waitlisted"
        attendee = models.Attendee(event_id=event.id, user_id=user.id, full_name=user.full_name,
                                   email=user.email, status=status, **data.model_dump(exclude={"access_code"}))
        db.add(attendee)
        db.flush()
        _notify_sign_up(db, event, attendee)
        emailer.queue_registration(db, attendee, event)
        db.commit()
    db.refresh(attendee)
    return attendee


def _notify_sign_up(db: Session, event: models.Event, attendee: models.Attendee) -> None:
    """Confirm to the person who signed up, and tell the organizer. Does not commit."""
    taken = _registered(db, event.id)
    if attendee.status == "confirmed":
        notifications.add(db, attendee.user_id, "registration", f"You're registered: {event.title}",
                          "Your spot is confirmed. Your ticket code is in My tickets.", event)
        notifications.to_organizer(db, event, "registration", f"New registration: {event.title}",
                                   f"{attendee.full_name} registered. {taken} of {event.capacity} spots are taken.")
        if taken >= event.capacity:
            notifications.to_organizer(db, event, "event_full", f"Now full: {event.title}",
                                       "New sign-ups will join the waitlist.")
    else:
        notifications.add(db, attendee.user_id, "waitlist", f"On the waitlist: {event.title}",
                          "The event is full. You'll be told if a spot opens.", event)
        notifications.to_organizer(db, event, "waitlist", f"New on the waitlist: {event.title}",
                                   f"{attendee.full_name} joined the waitlist.")


def _can_cancel(a: models.Attendee) -> bool:
    return not a.checked_in and a.event.starts_at > utcnow()


def my_registrations(db: Session, user: models.User) -> list[schemas.MyRegistration]:
    counts = counts_by_event(db)
    rows = db.scalars(select(models.Attendee).join(models.Event).where(models.Attendee.user_id == user.id)
                      .order_by(models.Event.starts_at)).all()
    out = []
    for a in rows:
        position = None
        if a.status == "waitlisted":
            queue = db.scalars(select(models.Attendee.id).where(
                models.Attendee.event_id == a.event_id, models.Attendee.status == "waitlisted")
                .order_by(models.Attendee.registered_at, models.Attendee.id)).all()
            position = queue.index(a.id) + 1
        out.append(schemas.MyRegistration(
            id=a.id, status=a.status, ticket_code=a.ticket_code, checked_in=a.checked_in,
            waitlist_position=position, can_cancel=_can_cancel(a), event=to_public(a.event, counts)))
    return out


def cancel_registration(db: Session, user: models.User, attendee_id: int):
    attendee = db.get(models.Attendee, attendee_id)
    if not attendee or attendee.user_id != user.id:
        raise ServiceError(404, "Registration not found.")
    if not _can_cancel(attendee):
        raise ServiceError(400, "This registration can no longer be cancelled.")
    _remove(db, attendee, by_attendee=True)


# ---------- announcements ----------

def announce(db: Session, owner_id: int, event_id: int, data: schemas.AnnouncementIn) -> dict:
    """Send the organizer's own message to the people registered for one event."""
    event = get_event(db, owner_id, event_id)
    audience = [a for a in event.attendees if data.audience in ("all", a.status)]
    users = sorted({a.user_id for a in audience if a.user_id is not None})
    skipped = sum(1 for a in audience if a.user_id is None)
    if not users:
        raise ServiceError(400, "Nobody in that group has an account, so there is no one to notify in the app.")
    for user_id in users:
        notifications.add(db, user_id, "announcement", f"Message about {event.title}", data.message, event)
    db.commit()
    message = f"Sent to {len(users)} {'person' if len(users) == 1 else 'people'}."
    if skipped:
        message += f" {skipped} without an account won't see it."
    return {"sent": len(users), "skipped": skipped, "message": message}


# ---------- overview ----------

def event_dicts(db: Session, owner_id: int) -> list[dict]:
    counts = counts_by_event(db)
    lines = _budget_rows(db, owner_id)
    teams = team.summaries(db, owner_id)
    out = []
    for e in db.scalars(_owned(owner_id)).all():
        reg, chk, wait = counts.get(e.id, (0, 0, 0))
        out.append(dict(id=e.id, title=e.title, venue=e.venue, description=e.description, status=e.status,
                        starts_at=e.starts_at, ends_at=e.ends_at, capacity=e.capacity,
                        registered=reg, checked_in=chk, waitlisted=wait, category=e.category,
                        budget_limit_cents=e.budget_limit_cents, team=teams.get(e.id),
                        forecast_expense_cents=sum(budget_logic.forecast(i, e.status == "Cancelled")
                                                   for i in lines.get(e.id, []) if i["kind"] == "expense")))
    return out


def insights(db: Session, owner_id: int) -> list[dict]:
    return compute_insights(event_dicts(db, owner_id), utcnow())


def analytics(db: Session, owner_id: int, period: str = "90d", tz_name: str | None = None) -> dict:
    """Reports and analytics for one organizer: a fixed number of queries, however many events they have."""
    events = db.scalars(_owned(owner_id)).all()
    people = db.execute(
        select(models.Attendee.event_id, models.Attendee.status, models.Attendee.checked_in,
               models.Attendee.checked_in_at, models.Attendee.registered_at, models.Attendee.user_id)
        .join(models.Event, models.Event.id == models.Attendee.event_id)
        .where(models.Event.owner_id == owner_id)).all()
    items = db.scalars(select(models.AgendaItem).join(models.Event).where(models.Event.owner_id == owner_id)).all()
    present = dict(db.execute(
        select(models.SessionCheckIn.session_id, func.count(models.SessionCheckIn.id))
        .join(models.Attendee, models.Attendee.id == models.SessionCheckIn.attendee_id)
        .join(models.AgendaItem, models.AgendaItem.id == models.SessionCheckIn.session_id)
        .join(models.Event, models.Event.id == models.AgendaItem.event_id)
        .where(models.Event.owner_id == owner_id, models.Attendee.status == "confirmed")
        .group_by(models.SessionCheckIn.session_id)).all())
    return analytics_logic.compute_analytics(
        [dict(id=e.id, title=e.title, category=e.category, venue=e.venue, status=e.status, starts_at=e.starts_at,
              ends_at=e.ends_at, capacity=e.capacity) for e in events],
        [dict(event_id=r[0], status=r[1], checked_in=bool(r[2]), checked_in_at=r[3], registered_at=r[4], has_account=r[5] is not None)
         for r in people],
        [dict(id=s.id, event_id=s.event_id, title=s.title, starts_at=s.starts_at, ends_at=s.ends_at, present=int(present.get(s.id, 0)))
         for s in items],
        utcnow(), period, tz_name)


def overview(db: Session, owner_id: int) -> dict:
    now = utcnow()
    events = event_dicts(db, owner_id)
    live_or_next = [e for e in events if e["status"] in ACTIVE and
                    (e["ends_at"] or e["starts_at"] + DEFAULT_LENGTH) >= now]
    return {
        "total_events": len(events),
        "total_attendees": sum(e["registered"] for e in events),
        "checked_in": sum(e["checked_in"] for e in events),
        "waitlisted": sum(e["waitlisted"] for e in events),
        "upcoming_events": len([e for e in live_or_next if e["starts_at"] >= now]),
        "insights": compute_insights(events, now),
        "next_event_ids": [e["id"] for e in live_or_next[:5]],
    }
