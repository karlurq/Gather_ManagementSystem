"""In-app notifications: who gets them, and reading them back.

Functions that create notifications only add rows to the caller's database session. The caller
commits, so a notification is saved if, and only if, the change it describes is saved.

Only people with an account can be notified. Registrations the organizer typed in by hand are
not linked to an account (email addresses aren't verified, so matching on email would let a
stranger read someone else's notifications).
"""
import threading

from sqlalchemy import select, func, update
from sqlalchemy.orm import Session

from . import models, notify_rules
from .errors import ServiceError
from .models import utcnow

PAGE_SIZE = 100
# Stops two requests from creating the same reminder at once (one server process).
_reminders = threading.Lock()


def add(db: Session, user_id: int | None, kind: str, title: str, body: str,
        event: models.Event | None = None, dedupe_key: str | None = None) -> None:
    if user_id is None:
        return
    db.add(models.Notification(
        user_id=user_id, kind=kind, title=title[:250], body=body, dedupe_key=dedupe_key,
        event_id=event.id if event else None,
        event_starts_at=event.starts_at if event else None,
        event_ends_at=event.ends_at if event else None))


def to_organizer(db: Session, event: models.Event, kind: str, title: str, body: str) -> None:
    add(db, event.owner_id, kind, title, body, event)


def registered_users(db: Session, event_id: int) -> list[int]:
    """Accounts registered (confirmed or waitlisted) for an event, each once."""
    return list(db.scalars(select(models.Attendee.user_id).where(
        models.Attendee.event_id == event_id, models.Attendee.user_id.is_not(None)).distinct()).all())


def snapshot(event: models.Event) -> dict:
    return {k: getattr(event, k) for k in ("title", "venue", "status", "starts_at", "ends_at")}


def event_changed(db: Session, event: models.Event, before: dict) -> None:
    message = notify_rules.event_change(before, snapshot(event), utcnow())
    if message:
        for user_id in registered_users(db, event.id):
            add(db, user_id, *message, event=event)


def event_deleted(db: Session, event: models.Event) -> None:
    """Call before deleting the event."""
    # Database ids can be reused, so old notifications must stop pointing at this one.
    db.execute(update(models.Notification).where(models.Notification.event_id == event.id)
               .values(event_id=None, dedupe_key=None))
    if event.status in ("Cancelled", "Completed") or notify_rules.end_of(snapshot(event)) < utcnow():
        return
    for user_id in registered_users(db, event.id):
        db.add(models.Notification(
            user_id=user_id, kind="event_cancelled", title=f"Removed: {event.title}"[:250],
            body="The organizer deleted this event, so your registration no longer exists.",
            event_starts_at=event.starts_at, event_ends_at=event.ends_at))


def agenda_changed(db: Session, event: models.Event) -> None:
    """Many agenda edits in a row leave each person with a single unread notice."""
    if event.status not in notify_rules.VISIBLE or notify_rules.end_of(snapshot(event)) < utcnow():
        return
    db.flush()
    db.execute(update(models.Notification).where(
        models.Notification.event_id == event.id, models.Notification.kind == "agenda_updated",
        models.Notification.read_at.is_(None)).values(dismissed=True))
    for user_id in registered_users(db, event.id):
        add(db, user_id, "agenda_updated", f"Agenda updated: {event.title}",
            "The schedule for this event changed. See the agenda for the latest version.", event)


def ensure_reminders(db: Session, user: models.User) -> None:
    """Create any "starts within 24 hours" reminders this person is due. Commits.

    Runs when notifications are fetched, so no background scheduler is needed.
    """
    now = utcnow()
    soon = (models.Event.status.in_(notify_rules.VISIBLE), models.Event.starts_at > now,
            models.Event.starts_at <= now + notify_rules.REMINDER_WINDOW)
    if user.role == "organizer":
        query = select(models.Event).where(models.Event.owner_id == user.id, *soon)
    else:
        query = select(models.Event).join(models.Attendee).where(
            models.Attendee.user_id == user.id, models.Attendee.status == "confirmed", *soon)
    with _reminders:
        added = False
        for event in db.scalars(query).unique().all():
            key = notify_rules.reminder_key(event.id, event.starts_at)
            if db.scalar(select(models.Notification.id).where(
                    models.Notification.user_id == user.id, models.Notification.dedupe_key == key)):
                continue
            if user.role == "organizer":
                n = db.scalar(select(func.count(models.Attendee.id)).where(
                    models.Attendee.event_id == event.id, models.Attendee.status == "confirmed")) or 0
                body = f"Your event starts within 24 hours. {n} of {event.capacity} spots are taken."
            else:
                body = "It starts within 24 hours. Have your ticket code ready."
            add(db, user.id, "reminder", f"Starting soon: {event.title}", body, event, key)
            db.flush()
            added = True
        # Team members get their own reminder before a duty.
        duties = select(models.Event).join(models.EventRole).join(models.RoleAssignment).join(models.TeamMember).where(
            models.TeamMember.user_id == user.id, models.RoleAssignment.status != "declined",
            models.Event.status.not_in(("Cancelled", "Completed")), models.Event.starts_at > now,
            models.Event.starts_at <= now + notify_rules.REMINDER_WINDOW)
        for event in db.scalars(duties).unique().all():
            key = "duty-" + notify_rules.reminder_key(event.id, event.starts_at)
            if db.scalar(select(models.Notification.id).where(
                    models.Notification.user_id == user.id, models.Notification.dedupe_key == key)):
                continue
            add(db, user.id, "duty_reminder", f"You're on duty soon: {event.title}",
                "It starts within 24 hours. Check your shift in My duties.", event, key)
            db.flush()
            added = True
        if added:
            db.commit()


# ---------- reading ----------

def _visible(user_id: int):
    return models.Notification.user_id == user_id, models.Notification.dismissed.is_(False)


def inbox(db: Session, user: models.User) -> dict:
    ensure_reminders(db, user)
    items = db.scalars(select(models.Notification).where(*_visible(user.id))
                       .order_by(models.Notification.id.desc()).limit(PAGE_SIZE)).all()
    unread = db.scalar(select(func.count(models.Notification.id)).where(
        *_visible(user.id), models.Notification.read_at.is_(None))) or 0
    return {"unread": unread, "items": items}


def _own(db: Session, user: models.User, notification_id: int) -> models.Notification:
    item = db.get(models.Notification, notification_id)
    if not item or item.user_id != user.id or item.dismissed:
        raise ServiceError(404, "Notification not found.")
    return item


def mark_read(db: Session, user: models.User, notification_id: int) -> None:
    item = _own(db, user, notification_id)
    item.read_at = item.read_at or utcnow()
    db.commit()


def mark_all_read(db: Session, user: models.User, up_to: int) -> None:
    """`up_to` is the newest id the person has seen, so later arrivals stay unread."""
    db.execute(update(models.Notification).where(
        *_visible(user.id), models.Notification.read_at.is_(None), models.Notification.id <= up_to)
        .values(read_at=utcnow()))
    db.commit()


def dismiss(db: Session, user: models.User, notification_id: int) -> None:
    # Hidden rather than deleted, so a dismissed reminder isn't created again.
    _own(db, user, notification_id).dismissed = True
    db.commit()
