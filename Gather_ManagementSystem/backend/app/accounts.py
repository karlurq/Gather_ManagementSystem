"""Account settings for every account type (organizer, attendee, team member): a light profile, and deleting the account.

Deleting is one transaction: either everything below happens or nothing does.

* Organizer : their events (with registrations, agenda, budget, team plan and pictures), venues and team list go.
              People registered for upcoming events are told the event was deleted, exactly as when an event is deleted by hand.
              Team sign-in accounts that only existed for this organizer are removed.
* Attendee  : registrations for upcoming events are cancelled (the waitlist moves up, the organizer is told). Past or
              checked-in registrations stay for the organizer's attendance numbers, but lose the person's name, email,
              phone and notes.
* Member    : the sign-in account goes. The organizer keeps their team list entry, now with a fresh team code, and is told.
              (Anyone's account can also be on another organizer's team: that link is cut the same way.)
Everyone loses their notifications, sessions and profile picture.
"""
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from . import auth, models, notifications, schemas, services, team
from .errors import ServiceError
from .locks import writes as _lock
from .models import utcnow


# ---------- profile ----------

def update_profile(db: Session, user: models.User, payload: schemas.ProfileUpdate) -> models.User:
    with _lock:
        # A one-person organization is named after its person (registration does that). Keep it so when they rename themselves.
        if user.role == "organizer" and user.org_type == "individual" and user.org_name == user.full_name:
            user.org_name = payload.full_name
        user.full_name = payload.full_name
        user.accent = payload.accent
        db.commit()
    db.refresh(user)
    return user


# ---------- deleting the account ----------

def _count(db: Session, column, *where) -> int:
    return db.scalar(select(func.count(column)).where(*where)) or 0


def deletion_summary(db: Session, user: models.User) -> dict:
    """What deleting this account would remove, so the confirmation can say so plainly."""
    out = {"role": user.role, "needs_password": user.role != "member"}
    if user.role == "organizer":
        mine = select(models.Event.id).where(models.Event.owner_id == user.id)
        out.update(
            events=_count(db, models.Event.id, models.Event.owner_id == user.id),
            upcoming_events=_count(db, models.Event.id, models.Event.owner_id == user.id,
                                   models.Event.starts_at > utcnow(), models.Event.status.in_(services.PUBLIC_STATUSES)),
            registrations=_count(db, models.Attendee.id, models.Attendee.event_id.in_(mine)),
            venues=_count(db, models.Venue.id, models.Venue.owner_id == user.id),
            team_members=_count(db, models.TeamMember.id, models.TeamMember.owner_id == user.id))
    else:
        out["teams"] = _count(db, models.TeamMember.id, models.TeamMember.user_id == user.id)
        if user.role == "attendee":
            rows = db.scalars(select(models.Attendee).where(models.Attendee.user_id == user.id)).all()
            out["cancelled"] = sum(1 for a in rows if services._can_cancel(a))   # upcoming: given up
            out["kept_anonymous"] = len(rows) - out["cancelled"]                  # past: kept without their details
    return out


def _erase_organizer_data(db: Session, uid: int) -> None:
    for event in db.scalars(select(models.Event).where(models.Event.owner_id == uid)).all():
        notifications.event_deleted(db, event)   # tells registered people (upcoming events only), detaches old notices
        team.event_deleted(db, event)            # tells linked team members, untangles roles that report to each other
        db.delete(event)                         # registrations, agenda, budget, roles, tasks, reports and pictures follow
    db.flush()
    for member in db.scalars(select(models.TeamMember).where(models.TeamMember.owner_id == uid)).all():
        linked, member.user_id = member.user_id, None
        db.flush()                               # pending notices must exist before a code-login account is removed
        if linked is not None:
            team._retire_member_account(db, linked)   # only ever removes code-login accounts, never real ones
        db.delete(member)
    db.flush()
    db.execute(delete(models.Venue).where(models.Venue.owner_id == uid))


def _leave_other_teams(db: Session, user: models.User) -> None:
    """This account may stand for someone on another organizer's team. Cut that link and tell the organizer."""
    for member in db.scalars(select(models.TeamMember).where(models.TeamMember.user_id == user.id)).all():
        member.user_id = None
        member.invite_code = team._new_code()   # the old code must not walk them straight back in
        notifications.add(
            db, member.owner_id, "team_left", f"{member.full_name} deleted their account",
            "Their roles and tasks are unchanged, but nobody can answer them now. Open Team & roles to reassign them, "
            "or share their new team code if they should rejoin.")


def _leave_events(db: Session, user: models.User) -> None:
    """Give up upcoming registrations; make past ones anonymous."""
    gave_up: dict[int, models.Event] = {}
    for a in db.scalars(select(models.Attendee).where(models.Attendee.user_id == user.id)).all():
        if services._can_cancel(a):
            place = "waitlist place" if a.status == "waitlisted" else "registration"
            notifications.to_organizer(db, a.event, "registration_cancelled", f"Cancellation: {a.event.title}",
                                       f"{a.full_name} cancelled their {place} (they deleted their account).")
            gave_up[a.event_id] = a.event
            db.delete(a)
        else:
            a.user_id, a.full_name, a.phone, a.notes = None, "Former attendee", "", ""
            a.email = f"removed-{a.id}@deleted.invalid"   # unique per registration, and can never receive mail
    db.flush()
    for event in gave_up.values():
        services.promote_waitlist(db, event)


def delete_account(db: Session, user: models.User, payload: schemas.DeleteAccount) -> None:
    if payload.confirm.strip().upper() != "DELETE":
        raise ServiceError(422, "Type DELETE to confirm that you want to delete this account.")
    if user.role != "member":  # team members have no password; they confirm with the word alone
        auth.confirm_password(user, payload.password, "delete-account")
    uid = user.id
    with _lock:
        if user.role == "organizer":
            _erase_organizer_data(db, uid)
        _leave_other_teams(db, user)
        _leave_events(db, user)
        db.flush()
        db.execute(delete(models.Notification).where(models.Notification.user_id == uid))
        db.execute(delete(models.AuthSession).where(models.AuthSession.user_id == uid))
        db.execute(delete(models.Media).where(models.Media.owner_id == uid))
        db.delete(user)
        db.commit()
