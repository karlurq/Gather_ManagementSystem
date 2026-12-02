"""Decides when people should be told about something, and what to say.

Pure functions over plain values (no database), so the rules are easy to read and test.
Every datetime is naive UTC. Messages never contain clock times: the app shows the event's
time next to each notification, in the reader's own timezone.
"""
from datetime import datetime, timedelta

from .insights import DEFAULT_LENGTH

VISIBLE = ("Upcoming", "Published")  # statuses attendees can see
REMINDER_WINDOW = timedelta(hours=24)


def end_of(event: dict) -> datetime:
    return event["ends_at"] or event["starts_at"] + DEFAULT_LENGTH


def _minute(value: datetime | None) -> datetime | None:
    # The edit form works in whole minutes, so ignore seconds when looking for a change.
    return value.replace(second=0, microsecond=0) if value else None


def event_change(old: dict, new: dict, now: datetime) -> tuple[str, str, str] | None:
    """(kind, title, body) to send to registered people after an edit, or None to stay quiet.

    `old` and `new` need: title, venue, status, starts_at, ends_at.
    """
    title, was, status = new["title"], old["status"], new["status"]
    if end_of(old) < now and end_of(new) < now:
        return None  # tidying up a past event
    if status == "Cancelled":
        if was == "Cancelled":
            return None
        return "event_cancelled", f"Cancelled: {title}", "The organizer cancelled this event."
    if status == "Draft":
        if was not in VISIBLE:
            return None
        return ("event_updated", f"On hold: {title}",
                "The organizer moved this event back to draft. Details may change.")
    if status not in VISIBLE:
        return None  # marked completed

    changes = []
    if (_minute(old["starts_at"]), _minute(old["ends_at"])) != (_minute(new["starts_at"]), _minute(new["ends_at"])):
        changes.append("The date or time changed.")
    if old["venue"] != new["venue"]:
        changes.append(f"The venue is now {new['venue']}." if new["venue"] else "The venue is to be announced.")
    if old["title"] != title:
        changes.append(f"It was renamed from “{old['title']}”.")

    if was == "Cancelled":
        return "event_updated", f"Back on: {title}", " ".join(["This event is no longer cancelled.", *changes])
    if was == "Draft":
        return ("event_updated", f"Open again: {title}",
                " ".join(["Check the latest date and venue.", *changes]))
    if not changes:
        return None
    return "event_updated", f"Updated: {title}", " ".join(changes)


def reminder_due(status: str, starts_at: datetime, now: datetime) -> bool:
    return status in VISIBLE and now < starts_at <= now + REMINDER_WINDOW


def reminder_key(event_id: int, starts_at: datetime) -> str:
    """One reminder per event per start time: moving an event earns a fresh reminder."""
    return f"reminder:{event_id}:{starts_at:%Y%m%d%H%M}"
