"""Venue booking rules, kept apart from the database so they are easy to read and test.

A venue is a place an organizer saves once and reuses. An event linked to a venue "books" it for the event's
time. Two active events may not book the same venue at overlapping times; back-to-back events (one ends
exactly when the next starts) are fine. Drafts count, because the organizer is planning to hold them;
cancelled and completed events free the venue.

Bookings are plain dicts: id, title, status, starts_at, ends_at (naive UTC datetimes), capacity.
"""
from datetime import datetime, timedelta

ACTIVE = ("Draft", "Upcoming", "Published")
DEFAULT_LENGTH = timedelta(hours=2)  # an event without an end time is assumed to last this long
MAX_AMENITIES = 20
MAX_AMENITY_LENGTH = 40


def end_of(booking: dict) -> datetime:
    return booking["ends_at"] or booking["starts_at"] + DEFAULT_LENGTH


def overlaps(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> bool:
    """True when the two time ranges share any time. Touching ends do not overlap."""
    return a_start < b_end and b_start < a_end


def name_key(name: str) -> str:
    """Names match regardless of case and spacing: "Hall  A" and "hall a" are the same venue."""
    return " ".join(name.lower().split())


def clean_amenities(values: list[str]) -> list[str]:
    """Trimmed, no blanks, no repeats (any case), no commas (they are the storage separator), bounded."""
    seen, out = set(), []
    for raw in values:
        text = " ".join(str(raw).replace(",", " ").split())[:MAX_AMENITY_LENGTH]
        if text and text.lower() not in seen:
            seen.add(text.lower())
            out.append(text)
    return out[:MAX_AMENITIES]


def split_amenities(stored: str) -> list[str]:
    return [a for a in (p.strip() for p in (stored or "").split(",")) if a]


def join_amenities(values: list[str]) -> str:
    return ", ".join(clean_amenities(values))


def conflicts(bookings: list[dict], starts_at: datetime, ends_at: datetime | None, ignore_id: int | None = None) -> list[dict]:
    """Active bookings that overlap the proposed time, earliest first. `ignore_id` is the event being edited."""
    end = ends_at or starts_at + DEFAULT_LENGTH
    hits = [b for b in bookings
            if b["id"] != ignore_id and b["status"] in ACTIVE and overlaps(starts_at, end, b["starts_at"], end_of(b))]
    return sorted(hits, key=lambda b: (b["starts_at"], b["id"]))


def too_small(venue_capacity: int | None, event_capacity: int | None) -> bool:
    """A venue with no capacity set (an online room, say) fits anything."""
    return bool(venue_capacity and event_capacity and event_capacity > venue_capacity)


def split_bookings(bookings: list[dict], now: datetime) -> tuple[list[dict], list[dict]]:
    """(upcoming or happening now, earlier). Upcoming is soonest first, earlier is most recent first.
    Cancelled events are listed with the earlier ones because they no longer use the venue."""
    upcoming = [b for b in bookings if b["status"] in ACTIVE and end_of(b) >= now]
    coming = {b["id"] for b in upcoming}
    rest = [b for b in bookings if b["id"] not in coming]
    return (sorted(upcoming, key=lambda b: (b["starts_at"], b["id"])),
            sorted(rest, key=lambda b: (b["starts_at"], b["id"]), reverse=True))


def availability(venues: list[dict], bookings_by_venue: dict[int, list[dict]], starts_at: datetime,
                 ends_at: datetime | None, capacity: int | None, ignore_id: int | None = None) -> list[dict]:
    """One row per venue, saying whether it is free at that time and big enough.

    state is "available", "booked" (someone else has it then) or "too_small". A booked venue wins over too_small
    because the time is the harder problem to fix. Available venues come first, then by name.
    """
    rows = []
    for v in venues:
        hits = conflicts(bookings_by_venue.get(v["id"], []), starts_at, ends_at, ignore_id)
        small = too_small(v["capacity"], capacity)
        rows.append({"id": v["id"], "name": v["name"], "city": v["city"], "capacity": v["capacity"],
                     "state": "booked" if hits else "too_small" if small else "available",
                     "conflicts": hits})
    order = {"available": 0, "too_small": 1, "booked": 2}
    return sorted(rows, key=lambda r: (order[r["state"]], name_key(r["name"])))
