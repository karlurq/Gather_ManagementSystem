"""Event teams: who handles what.

Organizer functions take an `owner_id` and only ever touch that organizer's team and events.
Member functions take the signed-in `user` and only ever touch duties linked to that account.
They never return attendees, budgets or the organizer's private notes.
"""
import secrets
from datetime import datetime, timedelta

from sqlalchemy import delete, select, func
from sqlalchemy.orm import Session, selectinload

from . import emailer, models, notifications, role_templates, schemas, team_rules
from .errors import ServiceError
from .insights import ACTIVE
from .locks import writes as _lock
from .models import utcnow
from .schemas import iso_z

MAX_MEMBERS, MAX_ROLES, MAX_TASKS = 500, 100, 500
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I


def _new_code() -> str:
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(10))


def normalize_code(code: str) -> str:
    """Codes are shown as ABCDE-FGHJK; people type them with dashes, spaces and any capitalization."""
    return code.strip().upper().replace("-", "").replace(" ", "")


def _retire_member_account(db: Session, user_id: int) -> None:
    """Sign a code-login (`member`) account out everywhere, and delete it once no team uses it.

    Ordinary accounts (attendees, organizers) are never touched: they belong to a real person who signed up.
    """
    user = db.get(models.User, user_id)
    if user is None or user.role != "member":
        return
    db.execute(delete(models.AuthSession).where(models.AuthSession.user_id == user_id))
    if not db.scalar(select(func.count(models.TeamMember.id)).where(models.TeamMember.user_id == user_id)):
        db.execute(delete(models.Notification).where(models.Notification.user_id == user_id))
        db.delete(user)


# ---------- lookups (each one checks ownership) ----------

def _event(db: Session, owner_id: int, event_id) -> models.Event:
    event = db.get(models.Event, event_id) if isinstance(event_id, int) else None
    if not event or event.owner_id != owner_id:
        raise ServiceError(404, "Event not found. It may have been deleted.")
    return event


def _member(db: Session, owner_id: int, member_id) -> models.TeamMember:
    member = db.get(models.TeamMember, member_id)
    if not member or member.owner_id != owner_id:
        raise ServiceError(404, "Team member not found. They may have been removed.")
    return member


def _role(db: Session, owner_id: int, role_id) -> models.EventRole:
    role = db.get(models.EventRole, role_id)
    if not role or role.event.owner_id != owner_id:
        raise ServiceError(404, "Role not found. It may have been removed.")
    return role


def _assignment(db: Session, owner_id: int, assignment_id: int) -> models.RoleAssignment:
    item = db.get(models.RoleAssignment, assignment_id)
    if not item or item.role.event.owner_id != owner_id:
        raise ServiceError(404, "Assignment not found. It may have been removed.")
    return item


def _task(db: Session, owner_id: int, task_id: int) -> models.EventTask:
    task = db.get(models.EventTask, task_id)
    if not task or task.event.owner_id != owner_id:
        raise ServiceError(404, "Task not found. It may have been removed.")
    return task


# ---------- shared helpers ----------

def _window(role: models.EventRole, event: models.Event) -> tuple[datetime, datetime]:
    return team_rules.shift_window(role.starts_at, role.ends_at, event.starts_at, event.ends_at)


def _holds_time(a: models.RoleAssignment) -> bool:
    return a.duty == "primary" and a.status in team_rules.HOLDING


def _bookings(db: Session, member_id: int) -> list[dict]:
    rows = db.execute(
        select(models.RoleAssignment, models.EventRole, models.Event)
        .join(models.EventRole, models.EventRole.id == models.RoleAssignment.role_id)
        .join(models.Event, models.Event.id == models.EventRole.event_id)
        .where(models.RoleAssignment.member_id == member_id, models.RoleAssignment.duty == "primary",
               models.RoleAssignment.status.in_(team_rules.HOLDING))).all()
    out = []
    for _, role, event in rows:
        start, end = _window(role, event)
        out.append(dict(event_id=event.id, status=event.status, start=start, end=end,
                        event=event.title, role=role.name))
    return out


def _refuse_clash(db: Session, member: models.TeamMember, role: models.EventRole) -> None:
    event = role.event
    if event.status not in ACTIVE:
        return
    hit = team_rules.clash(_window(role, event), event.id, _bookings(db, member.id), utcnow())
    if hit:
        raise ServiceError(409, f"{member.full_name} is already on duty as {hit['role']} for “{hit['event']}” "
                                "at that time. Choose someone else, change the shift, or add them as a backup.")


def _refuse_full(role: models.EventRole, ignore_id: int | None = None) -> None:
    taken = sum(1 for a in role.assignments if a.id != ignore_id and _holds_time(a))
    if taken >= role.headcount:
        raise ServiceError(409, f"{role.name} already has the {role.headcount} "
                                f"{'person' if role.headcount == 1 else 'people'} it needs. "
                                "Add them as a backup, or raise the number needed.")


def _tell(db: Session, member: models.TeamMember | None, kind: str, title: str, body: str, event: models.Event) -> None:
    """Notify a team member who has linked an account. Draft events are included: the team plans them."""
    if member is not None:
        notifications.add(db, member.user_id, kind, title, body, event)


def _open_for_team(event: models.Event) -> bool:
    return event.status not in team_rules.CLOSED and team_rules.event_window(event.starts_at, event.ends_at)[1] >= utcnow()


def _linked_members(event: models.Event) -> list[models.TeamMember]:
    """Everyone with a live assignment on the event, once each."""
    found = {a.member_id: a.member for r in event.roles for a in r.assignments if a.status != "declined"}
    return list(found.values())


# ---------- team directory ----------

def _member_out(m: models.TeamMember, upcoming: list[dict]) -> dict:
    return {"id": m.id, "full_name": m.full_name, "email": m.email, "phone": m.phone, "skills": m.skills,
            "notes": m.notes, "active": m.active, "linked": m.user_id is not None, "invite_code": m.invite_code,
            "upcoming": upcoming}


def list_members(db: Session, owner_id: int) -> list[dict]:
    members = db.scalars(select(models.TeamMember).where(models.TeamMember.owner_id == owner_id)).all()
    rows = db.execute(
        select(models.RoleAssignment, models.EventRole, models.Event)
        .join(models.EventRole, models.EventRole.id == models.RoleAssignment.role_id)
        .join(models.Event, models.Event.id == models.EventRole.event_id)
        .where(models.Event.owner_id == owner_id, models.Event.status.in_(ACTIVE),
               models.RoleAssignment.status.in_(team_rules.HOLDING))).all()
    upcoming: dict[int, list[dict]] = {}
    now = utcnow()
    for a, role, event in rows:
        start, end = _window(role, event)
        if end >= now:
            upcoming.setdefault(a.member_id, []).append(dict(
                event_id=event.id, event=event.title, role=role.name, duty=a.duty, status=a.status,
                starts_at=iso_z(start), ends_at=iso_z(end)))
    members = sorted(members, key=lambda m: (not m.active, m.full_name.casefold()))
    return [_member_out(m, sorted(upcoming.get(m.id, []), key=lambda u: u["starts_at"])) for m in members]


def _check_member_name(db: Session, owner_id: int, data: schemas.TeamMemberIn, ignore_id: int | None = None) -> None:
    for m in db.scalars(select(models.TeamMember).where(models.TeamMember.owner_id == owner_id)).all():
        if m.id == ignore_id:
            continue
        if data.email and m.email == data.email:
            raise ServiceError(409, f"{m.full_name} is already on your team with that email.")
        # Two people can share a name, but then something has to tell them apart.
        if " ".join(m.full_name.casefold().split()) == " ".join(data.full_name.casefold().split()) \
                and not (data.email and m.email):
            raise ServiceError(409, f"You already have a team member called {m.full_name}. "
                                    "Add an email to both, or use a different name.")


def create_member(db: Session, owner_id: int, data: schemas.TeamMemberIn) -> dict:
    with _lock:
        count = db.scalar(select(func.count(models.TeamMember.id)).where(models.TeamMember.owner_id == owner_id)) or 0
        if count >= MAX_MEMBERS:
            raise ServiceError(400, f"You can have up to {MAX_MEMBERS} team members. Remove ones you no longer need.")
        _check_member_name(db, owner_id, data)
        member = models.TeamMember(owner_id=owner_id, invite_code=_new_code(), **data.model_dump())
        db.add(member)
        db.commit()
    return _member_out(member, [])


def update_member(db: Session, owner_id: int, member_id: int, data: schemas.TeamMemberIn) -> dict:
    with _lock:
        member = _member(db, owner_id, member_id)
        _check_member_name(db, owner_id, data, ignore_id=member.id)
        was_active = member.active
        for key, value in data.model_dump().items():
            setattr(member, key, value)
        if was_active and not member.active and member.user_id is not None:
            # Archived people can't be given work, and a code-login account must not keep working either.
            account = db.get(models.User, member.user_id)
            if account is not None and account.role == "member":
                db.execute(delete(models.AuthSession).where(models.AuthSession.user_id == account.id))
        db.commit()
    return next(m for m in list_members(db, owner_id) if m["id"] == member_id)


def delete_member(db: Session, owner_id: int, member_id: int) -> dict:
    with _lock:
        member = _member(db, owner_id, member_id)
        used = (db.scalar(select(func.count(models.RoleAssignment.id)).where(models.RoleAssignment.member_id == member.id)) or 0) \
            + (db.scalar(select(func.count(models.EventTask.id)).where(models.EventTask.member_id == member.id)) or 0) \
            + (db.scalar(select(func.count(models.TeamSubmission.id)).where(models.TeamSubmission.member_id == member.id)) or 0)
        if used:
            raise ServiceError(409, f"{member.full_name} has roles or tasks on your events. Archive them instead, "
                                    "or remove those assignments first.")
        db.delete(member)
        db.commit()
    return {"message": "Team member removed."}


def new_invite(db: Session, owner_id: int, member_id: int) -> dict:
    """A fresh invite code. Disconnects any linked account (a team sign-in account is signed out and removed)."""
    with _lock:
        member = _member(db, owner_id, member_id)
        old_user = member.user_id
        member.user_id, member.invite_code = None, _new_code()
        db.flush()
        if old_user is not None:
            _retire_member_account(db, old_user)
        db.commit()
    return next(m for m in list_members(db, owner_id) if m["id"] == member_id)


def _next_duty(db: Session, member: models.TeamMember):
    """The soonest live assignment of this person on an event that is still open, as (assignment, role, event)."""
    rows = db.execute(
        select(models.RoleAssignment, models.EventRole, models.Event)
        .join(models.EventRole, models.EventRole.id == models.RoleAssignment.role_id)
        .join(models.Event, models.Event.id == models.EventRole.event_id)
        .where(models.RoleAssignment.member_id == member.id, models.RoleAssignment.status != "declined")
        .order_by(models.Event.starts_at)).all()
    return next(((a, r, e) for a, r, e in rows if _open_for_team(e)), None)


def _email_state() -> str:
    """"queued" when the server can send email (or prints it in console mode), otherwise "email_off"."""
    return "queued" if emailer.can_send() else "email_off"


def resend_invite(db: Session, owner_id: int, member_id: int) -> dict:
    """Email the person their team code again, described by their next duty."""
    with _lock:
        member = _member(db, owner_id, member_id)
        if not member.active:
            raise ServiceError(400, f"{member.full_name} is archived. Restore them before sending an invitation.")
        if not (member.email or "").strip():
            raise ServiceError(400, f"{member.full_name} has no email address. Add one in Edit, then send the invitation.")
        if not member.invite_code:
            raise ServiceError(409, f"{member.full_name} already joined with their own account, so there is no code to send.")
        duty = _next_duty(db, member)
        if duty is None:
            raise ServiceError(409, f"Give {member.full_name} a role on an upcoming event first. "
                                    "The invitation tells them what they are invited to do.")
        assignment, role, event = duty
        start, end = _window(role, event)
        status = emailer.queue_team_invite(db, member, role, event, assignment.duty, _shift_text(start, end))
        db.commit()
    out = next(m for m in list_members(db, owner_id) if m["id"] == member_id)
    out["email_status"] = _email_state() if status == "queued" else status
    return out


def _shift_text(start: datetime, end: datetime) -> str:
    return emailer.when_text(start, end)


# ---------- one event's team plan ----------

def _task_dict(t: models.EventTask) -> dict:
    return dict(id=t.id, role_id=t.role_id, member_id=t.member_id, status=t.status, due_at=t.due_at)


def _role_dict(r: models.EventRole) -> dict:
    return dict(id=r.id, name=r.name, headcount=r.headcount,
                assignments=[dict(member_id=a.member_id, duty=a.duty, status=a.status) for a in r.assignments])


def _summary(event: models.Event) -> dict:
    return team_rules.summarize([_role_dict(r) for r in event.roles], [_task_dict(t) for t in event.tasks], utcnow())


def _task_out(t: models.EventTask, roles: dict[int, dict], now: datetime) -> dict:
    d = _task_dict(t)
    return {"id": t.id, "event_id": t.event_id, "role_id": t.role_id, "member_id": t.member_id,
            "role": t.role.name if t.role else None, "member": t.member.full_name if t.member else None,
            "title": t.title, "details": t.details, "phase": t.phase, "due_at": iso_z(t.due_at),
            "priority": t.priority, "status": t.status, "status_note": t.status_note,
            "completed_at": iso_z(t.completed_at), "overdue": team_rules.is_overdue(d, now),
            "owned": team_rules.has_owner(d, roles)}


_PHASES = {"before": 0, "during": 1, "after": 2}


def _task_order(t: models.EventTask):
    return (_PHASES.get(t.phase, 0), t.due_at is None, t.due_at or datetime.max, t.id)


def event_team(db: Session, owner_id: int, event_id: int) -> dict:
    event = _event(db, owner_id, event_id)
    now = utcnow()
    members = db.scalars(select(models.TeamMember).where(
        models.TeamMember.owner_id == owner_id, models.TeamMember.active.is_(True))).all()
    bookings = {m.id: _bookings(db, m.id) for m in members} if event.roles else {}
    names = {r.id: r.name for r in event.roles}
    roles = []
    for r in event.roles:
        start, end = _window(r, event)
        busy = {}
        if event.status in ACTIVE:
            for m in members:
                hit = team_rules.clash((start, end), event.id, bookings[m.id], now)
                if hit:
                    busy[str(m.id)] = f"{hit['role']} at {hit['event']}"
        people = []
        for a in r.assignments:
            # An older clash can appear when a cancelled event is reopened elsewhere, so show it.
            hit = None
            if _holds_time(a) and event.status in ACTIVE:
                if a.member_id not in bookings:  # an archived member who is still assigned
                    bookings[a.member_id] = _bookings(db, a.member_id)
                hit = team_rules.clash((start, end), event.id, bookings[a.member_id], now)
            people.append({"id": a.id, "member_id": a.member_id, "full_name": a.member.full_name,
                           "phone": a.member.phone, "email": a.member.email, "linked": a.member.user_id is not None,
                           "duty": a.duty, "status": a.status, "decline_reason": a.decline_reason,
                           "responded_at": iso_z(a.responded_at),
                           "clash": f"{hit['role']} at {hit['event']}" if hit else None})
        roles.append({"id": r.id, "name": r.name, "area": r.area, "responsibilities": r.responsibilities,
                      "headcount": r.headcount, "location": r.location, "custom_shift": r.starts_at is not None,
                      "starts_at": iso_z(start), "ends_at": iso_z(end), "reports_to_id": r.reports_to_id,
                      "reports_to": names.get(r.reports_to_id), "assignments": people, "busy": busy})
    role_dicts = {r.id: _role_dict(r) for r in event.roles}
    return {"event": {"id": event.id, "title": event.title, "status": event.status, "venue": event.venue,
                      "starts_at": iso_z(event.starts_at), "ends_at": iso_z(event.ends_at)},
            "summary": _summary(event), "roles": roles,
            "tasks": [_task_out(t, role_dicts, now) for t in sorted(event.tasks, key=_task_order)],
            "submissions": _latest_submissions(event)}


def _submission_out(x: models.TeamSubmission) -> dict:
    return {"id": x.id, "member_id": x.member_id, "full_name": x.member.full_name, "note": x.note,
            "roles_confirmed": x.roles_confirmed, "tasks_done": x.tasks_done, "tasks_total": x.tasks_total,
            "blocked": x.blocked, "submitted_at": iso_z(x.submitted_at)}


def _latest_submissions(event: models.Event) -> list[dict]:
    """Each person's most recent report on the event, newest first."""
    latest: dict[int, models.TeamSubmission] = {}
    for x in event.submissions:  # oldest first, so a later one replaces an earlier one
        latest[x.member_id] = x
    return [_submission_out(x) for x in sorted(latest.values(), key=lambda x: x.id, reverse=True)]


def summaries(db: Session, owner_id: int) -> dict[int, dict]:
    """event id -> readiness summary for all of one organizer's events (a fixed number of queries)."""
    events = db.scalars(select(models.Event).where(models.Event.owner_id == owner_id).options(
        selectinload(models.Event.roles).selectinload(models.EventRole.assignments),
        selectinload(models.Event.tasks))).all()
    return {e.id: _summary(e) for e in events}


# ---------- roles ----------

def _check_role(event: models.Event, data: schemas.EventRoleIn, role: models.EventRole | None) -> None:
    problem = team_rules.shift_error(data.starts_at, data.ends_at, event.starts_at, event.ends_at)
    if problem:
        raise ServiceError(422, problem)
    key = " ".join(data.name.casefold().split())
    if any(" ".join(r.name.casefold().split()) == key and r is not role for r in event.roles):
        raise ServiceError(409, f"This event already has a role called {data.name}. "
                                "Raise the number needed on that role, or choose a different name.")
    if data.reports_to_id is not None:
        if data.reports_to_id not in {r.id for r in event.roles}:
            raise ServiceError(404, "The role it reports to isn't part of this event.")
        if role and team_rules.reporting_loop(role.id, data.reports_to_id,
                                              {r.id: r.reports_to_id for r in event.roles}):
            raise ServiceError(400, "That would make roles report to each other in a circle.")


def add_role(db: Session, owner_id: int, event_id: int, data: schemas.EventRoleIn) -> dict:
    with _lock:
        event = _event(db, owner_id, event_id)
        if len(event.roles) >= MAX_ROLES:
            raise ServiceError(400, f"An event can have up to {MAX_ROLES} roles.")
        _check_role(event, data, None)
        event.roles.append(models.EventRole(**data.model_dump()))
        db.commit()
    return event_team(db, owner_id, event_id)


def update_role(db: Session, owner_id: int, role_id: int, data: schemas.EventRoleIn) -> dict:
    with _lock:
        role = _role(db, owner_id, role_id)
        event = role.event
        _check_role(event, data, role)
        holding = sum(1 for a in role.assignments if _holds_time(a))
        if data.headcount < holding:
            raise ServiceError(400, f"{holding} people are assigned to this role. Move or remove someone before "
                                    "lowering the number needed.")
        before_window, before_place = _window(role, event), role.location
        for key, value in data.model_dump().items():
            setattr(role, key, value)
        retimed = _window(role, event) != before_window
        if retimed:
            for a in role.assignments:
                if _holds_time(a):
                    _refuse_clash(db, a.member, role)  # raising here rolls the whole change back
        if (retimed or role.location != before_place) and _open_for_team(event):
            for a in role.assignments:
                if a.status == "declined":
                    continue
                if retimed:
                    a.status, a.responded_at = "pending", None
                _tell(db, a.member, "duty_changed", f"Your duty changed: {event.title}",
                      f"The {'shift time' if retimed else 'location'} for {role.name} changed. "
                      + ("Please confirm again in My duties." if retimed else "See My duties."), event)
        db.commit()
    return event_team(db, owner_id, event.id)


def delete_role(db: Session, owner_id: int, role_id: int) -> dict:
    with _lock:
        role = _role(db, owner_id, role_id)
        event = role.event
        if _open_for_team(event):
            for a in role.assignments:
                if a.status != "declined":
                    _tell(db, a.member, "duty_removed", f"Role removed: {event.title}",
                          f"The {role.name} role was removed, so you are no longer assigned to it.", event)
        for other in event.roles:
            if other.reports_to_id == role.id:
                other.reports_to_id = role.reports_to_id  # keep the chain of command unbroken
        members = [a.member_id for a in role.assignments]
        for task in event.tasks:
            if task.role_id == role.id:
                task.role = None
        event.roles.remove(role)
        db.flush()
        _release_tasks(db, event, members)
        db.commit()
    return event_team(db, owner_id, event.id)


def apply_template(db: Session, owner_id: int, event_id: int, key: str) -> dict:
    """Add a standard set of roles, with their tasks. Roles the event already has are left alone."""
    with _lock:
        event = _event(db, owner_id, event_id)
        start, end = team_rules.event_window(event.starts_at, event.ends_at)
        now = utcnow()
        have = {r.name.casefold(): r for r in event.roles}
        wanted = [spec for spec in role_templates.roles_in(key) if spec["name"].casefold() not in have]
        if not wanted:
            raise ServiceError(409, "This event already has every role in that set.")
        if len(event.roles) + len(wanted) > MAX_ROLES:
            raise ServiceError(400, f"An event can have up to {MAX_ROLES} roles.")
        new_tasks = sum(len(s["tasks"]) for s in wanted)
        if len(event.tasks) + new_tasks > MAX_TASKS:
            raise ServiceError(400, f"An event can have up to {MAX_TASKS} tasks.")
        added = []
        for spec in wanted:
            early = spec["setup_minutes"]
            role = models.EventRole(
                name=spec["name"], area=spec["area"], headcount=spec["headcount"],
                responsibilities="\n".join(spec["duties"]),
                starts_at=start - timedelta(minutes=early) if early else None,
                ends_at=end if early else None)
            event.roles.append(role)
            added.append((role, spec))
        db.flush()
        ids = {r.name.casefold(): r.id for r in event.roles}
        for role, spec in added:
            role.reports_to_id = ids.get((spec["reports_to"] or "").casefold())
            for title, phase, offset, priority in spec["tasks"]:
                due = (end if phase == "after" else start) + offset
                if phase != "after" and due < now < start:
                    due = now + (start - now) / 2  # short notice: still ahead of the event, not already late
                event.tasks.append(models.EventTask(title=title, phase=phase, due_at=due.replace(microsecond=0),
                                                    priority=priority, role=role))
        db.commit()
    return event_team(db, owner_id, event_id)


# ---------- assignments ----------

def assign(db: Session, owner_id: int, role_id: int, data: schemas.AssignmentIn) -> dict:
    with _lock:
        role = _role(db, owner_id, role_id)
        event = role.event
        member = _member(db, owner_id, data.member_id)
        if event.status in team_rules.CLOSED:
            raise ServiceError(400, f"This event is {event.status.lower()}, so nobody new can be assigned.")
        if not member.active:
            raise ServiceError(400, f"{member.full_name} is archived. Restore them before assigning work.")
        if any(a.member_id == member.id for a in role.assignments):
            raise ServiceError(409, f"{member.full_name} is already listed for {role.name}.")
        if data.duty == "primary":
            _refuse_full(role)
            _refuse_clash(db, member, role)
        role.assignments.append(models.RoleAssignment(member=member, duty=data.duty))
        invite = {"member": member.full_name, "email": member.email, "status": "not_sent"}
        if _open_for_team(event):
            _tell(db, member, "duty_assigned", f"New duty: {event.title}",
                  f"You were asked to be {'backup for ' if data.duty == 'backup' else ''}{role.name}. "
                  "Confirm or decline in My duties.", event)
            # The email tells them they are invited to join the team and carries their code. It is only sent
            # if this assignment is saved (the emailer waits for the commit).
            start, end = _window(role, event)
            status = emailer.queue_team_invite(db, member, role, event, data.duty, _shift_text(start, end))
            invite["status"] = _email_state() if status == "queued" else status
        db.commit()
    plan = event_team(db, owner_id, event.id)
    plan["invite"] = invite
    return plan


def update_assignment(db: Session, owner_id: int, assignment_id: int, data: schemas.AssignmentUpdate) -> dict:
    """The organizer moves someone between primary and backup, or records an answer given in person."""
    with _lock:
        item = _assignment(db, owner_id, assignment_id)
        role, event = item.role, item.role.event
        duty, status = data.duty or item.duty, data.status or item.status
        takes_place = duty == "primary" and status in team_rules.HOLDING
        if takes_place and not _holds_time(item):
            _refuse_full(role, ignore_id=item.id)
            _refuse_clash(db, item.member, role)
        if duty != item.duty and data.status is None and status != "declined":
            status = "pending"  # agreeing to be a backup isn't agreeing to be the main person, or the reverse
        if _open_for_team(event):
            if duty != item.duty:
                _tell(db, item.member, "duty_changed", f"Your duty changed: {event.title}",
                      f"You are now {'a backup for' if duty == 'backup' else 'assigned to'} {role.name}. "
                      "Check My duties.", event)
            elif status == "pending" and item.status == "declined":
                _tell(db, item.member, "duty_assigned", f"Asked again: {event.title}",
                      f"You were asked again to cover {role.name}. Confirm or decline in My duties.", event)
        if status != item.status:
            item.responded_at = None if status == "pending" else utcnow()
            item.decline_reason = ""
        item.duty, item.status = duty, status
        if status == "declined":
            db.flush()
            _release_tasks(db, event, [item.member_id])
        db.commit()
    return event_team(db, owner_id, event.id)


def unassign(db: Session, owner_id: int, assignment_id: int) -> dict:
    with _lock:
        item = _assignment(db, owner_id, assignment_id)
        role, event = item.role, item.role.event
        if item.status != "declined" and _open_for_team(event):
            _tell(db, item.member, "duty_removed", f"Duty removed: {event.title}",
                  f"You are no longer assigned to {role.name}.", event)
        member_id = item.member_id
        role.assignments.remove(item)
        db.flush()
        _release_tasks(db, event, [member_id])
        db.commit()
    return event_team(db, owner_id, event.id)


def _release_tasks(db: Session, event: models.Event, member_ids: list[int]) -> None:
    """Open tasks must not stay on someone who no longer has any live role on the event."""
    live = {a.member_id for r in event.roles for a in r.assignments if a.status != "declined"}
    for task in event.tasks:
        if task.member_id in member_ids and task.member_id not in live and task.status != "done":
            task.member = None


# ---------- tasks ----------

def _check_task(db: Session, event: models.Event, data: schemas.TaskIn, current_member: int | None) -> None:
    if data.role_id is not None and data.role_id not in {r.id for r in event.roles}:
        raise ServiceError(404, "That role isn't part of this event.")
    if data.member_id is not None and data.member_id != current_member:
        live = {a.member_id for r in event.roles for a in r.assignments if a.status != "declined"}
        if data.member_id not in live:
            raise ServiceError(400, "Give tasks only to people with a role on this event. Assign them a role first.")


def _apply_task(db: Session, task: models.EventTask, data: schemas.TaskIn) -> None:
    was_member, was_status = task.member_id, task.status
    for key, value in data.model_dump().items():
        setattr(task, key, value)
    task.completed_at = (task.completed_at or utcnow()) if data.status == "done" else None
    db.flush()
    db.expire(task, ["role", "member"])
    if task.member_id is not None and task.member_id != was_member and was_status != "done" \
            and _open_for_team(task.event):
        _tell(db, task.member, "task_assigned", f"New task: {task.title}",
              f"You were given a task for {task.event.title}. See My duties.", task.event)


def add_task(db: Session, owner_id: int, event_id: int, data: schemas.TaskIn) -> dict:
    with _lock:
        event = _event(db, owner_id, event_id)
        if len(event.tasks) >= MAX_TASKS:
            raise ServiceError(400, f"An event can have up to {MAX_TASKS} tasks.")
        _check_task(db, event, data, None)
        task = models.EventTask(event=event, title=data.title)
        db.add(task)
        _apply_task(db, task, data)
        db.commit()
    return event_team(db, owner_id, event_id)


def update_task(db: Session, owner_id: int, task_id: int, data: schemas.TaskIn) -> dict:
    with _lock:
        task = _task(db, owner_id, task_id)
        _check_task(db, task.event, data, task.member_id)
        _apply_task(db, task, data)
        db.commit()
    return event_team(db, owner_id, task.event_id)


def delete_task(db: Session, owner_id: int, task_id: int) -> dict:
    with _lock:
        task = _task(db, owner_id, task_id)
        event = task.event
        event.tasks.remove(task)
        db.commit()
    return event_team(db, owner_id, event.id)


# ---------- keeping the plan in step with its event (called by services; they commit) ----------

def event_moved(db: Session, event: models.Event, old_start: datetime, old_end: datetime | None, old_status: str,
                old_venue: str) -> None:
    """Call after the event's new values are set. Moves shifts and due dates, refuses new double bookings,
    and tells the team. Raising leaves the whole edit unsaved."""
    # The edit form works in whole minutes, so seconds lost in a save don't count as a change.
    def minute(value):
        return value.replace(second=0, microsecond=0) if value else None

    delta = event.starts_at - old_start if minute(event.starts_at) != minute(old_start) else timedelta(0)
    end_changed = minute(event.ends_at) != minute(old_end)
    old_finish = team_rules.event_window(old_start, old_end)[1]
    new_finish = team_rules.event_window(event.starts_at, event.ends_at)[1]
    shifted: set[int] = set()  # roles whose duty hours change
    for role in event.roles:
        if role.starts_at is None:
            if delta or end_changed:
                shifted.add(role.id)
            continue
        # A shift that ran to the end of the event (setup roles, say) still does.
        follows_end = role.ends_at == old_finish
        before = (role.starts_at, role.ends_at)
        role.starts_at += delta
        role.ends_at += delta
        if follows_end and (delta or end_changed) and new_finish > role.starts_at:
            role.ends_at = new_finish
        if (role.starts_at, role.ends_at) != before:
            shifted.add(role.id)
    if delta:
        for task in event.tasks:
            if task.due_at and task.status != "done":
                task.due_at += delta
    retimed = bool(delta) or end_changed
    reopened = old_status not in ACTIVE and event.status in ACTIVE
    db.flush()
    if retimed or reopened:
        for role in event.roles:
            for a in role.assignments:
                if _holds_time(a):
                    _refuse_clash(db, a.member, role)
    if event.status == "Cancelled":
        if old_status != "Cancelled" and team_rules.event_window(old_start, old_end)[1] >= utcnow():
            for member in _linked_members(event):
                _tell(db, member, "duty_cancelled", f"Cancelled: {event.title}",
                      "The organizer cancelled this event, so your duty is off.", event)
        return
    if not _open_for_team(event):
        return
    # People need to agree to new hours.
    asked: dict[int, models.TeamMember] = {}
    for role in event.roles:
        if role.id in shifted:
            for a in role.assignments:
                if a.status != "declined":
                    a.status, a.responded_at = "pending", None
                    asked[a.member_id] = a.member
    for member in asked.values():
        _tell(db, member, "duty_changed", f"New time: {event.title}",
              "The event's time changed. Check your shift and confirm again in My duties.", event)
    if reopened and old_status == "Cancelled" or event.venue != old_venue:
        for member in _linked_members(event):
            if member.id not in asked:
                _tell(db, member, "duty_changed", f"Event updated: {event.title}",
                      "The event's venue or status changed. Check My duties.", event)


def event_deleted(db: Session, event: models.Event) -> None:
    """Call before deleting the event (after notifications.event_deleted)."""
    for role in event.roles:
        role.reports_to_id = None  # roles point at each other; PostgreSQL needs that cleared before deleting them
    db.flush()
    if not _open_for_team(event):
        return
    for member in _linked_members(event):
        if member.user_id is not None:
            db.add(models.Notification(
                user_id=member.user_id, kind="duty_cancelled", title=f"Removed: {event.title}"[:250],
                body="The organizer deleted this event, so your duty is off.",
                event_starts_at=event.starts_at, event_ends_at=event.ends_at))


# ---------- a team member's own view ----------

def _my_members(db: Session, user: models.User) -> list[models.TeamMember]:
    return list(db.scalars(select(models.TeamMember).where(models.TeamMember.user_id == user.id)).all())


def join(db: Session, user: models.User, code: str) -> dict:
    if user.role == "organizer":
        # Organizers assign duties and roles; they are never assigned any.
        raise ServiceError(403, "Organizer accounts assign duties, they don't take them. Team members sign in with their code on Team sign-in.")
    code = normalize_code(code)
    with _lock:
        member = db.scalar(select(models.TeamMember).where(models.TeamMember.invite_code == code))
        if not member or not member.active:
            raise ServiceError(404, "That invite code isn't valid. Ask the organizer for a new one.")
        if member.user_id is not None:
            # A code that already signs someone in must never hand its person over to a second account.
            raise ServiceError(409, "That code is already in use. Ask the organizer for a new one.")
        if any(m.owner_id == member.owner_id for m in _my_members(db, user)):
            raise ServiceError(409, "Your account is already on this organizer's team.")
        member.user_id, member.invite_code = user.id, None
        _tell_organizer_joined(db, member)
        db.commit()
    owner = db.get(models.User, member.owner_id)
    return {"message": f"You joined {owner.host_name}'s team as {member.full_name}."}


def _tell_organizer_joined(db: Session, member: models.TeamMember) -> None:
    notifications.add(db, member.owner_id, "team_joined", f"{member.full_name} joined your team",
                      f"{member.full_name} used their team code and can now see and answer their duties.")


def sign_in_with_code(db: Session, code: str) -> models.User:
    """Team sign-in: the code the organizer gave is all a team member needs.

    The first time, Gather creates a `member` account for the person (no password, and an address that can't
    receive mail, so it can never collide with or be claimed by a real email address). After that the same code
    signs them back in until the organizer renews it. Callers throttle wrong guesses (auth.team_login).
    """
    code = normalize_code(code)
    with _lock:
        member = db.scalar(select(models.TeamMember).where(models.TeamMember.invite_code == code)) if code else None
        if member is None or not member.active:
            raise ServiceError(404, "That team code isn't valid. Check it, or ask the organizer for a new one.")
        if member.user_id is None:
            user = models.User(full_name=member.full_name, role="member", password_hash="!",
                               email=f"team-{member.id}-{secrets.token_hex(4)}@members.gather.invalid")
            db.add(user)
            db.flush()
            member.user_id = user.id
            _tell_organizer_joined(db, member)
            db.commit()
            db.refresh(user)
            return user
        user = db.get(models.User, member.user_id)
        if user is None or user.role != "member":
            raise ServiceError(409, "That code belongs to a Gather account. Sign in with that account's email and password.")
        return user


def my_duties(db: Session, user: models.User) -> dict:
    """Every event this account has a role on, with the people needed to get the job done."""
    members = {m.id: m for m in _my_members(db, user)}
    teams = [{"organizer": db.get(models.User, m.owner_id).host_name, "name": m.full_name} for m in members.values()]
    if not members:
        return {"teams": [], "events": []}
    events = db.scalars(select(models.Event).join(models.EventRole).join(models.RoleAssignment)
                        .where(models.RoleAssignment.member_id.in_(members)).order_by(models.Event.starts_at)).unique().all()
    now = utcnow()
    out = []
    for event in events:
        mine = [(r, a) for r in event.roles for a in r.assignments if a.member_id in members]
        live_roles = {r.id for r, a in mine if a.status != "declined"}
        by_id = {r.id: r for r in event.roles}
        role_dicts = {r.id: _role_dict(r) for r in event.roles}

        def contacts(role: models.EventRole | None) -> list[dict]:
            return [] if role is None else [
                {"name": a.member.full_name, "phone": a.member.phone}
                for a in role.assignments if a.duty == "primary" and a.status != "declined"]

        duties = []
        for r, a in mine:
            start, end = _window(r, event)
            boss = by_id.get(r.reports_to_id)
            duties.append({"assignment_id": a.id, "role": r.name, "area": r.area, "duty": a.duty, "status": a.status,
                           "decline_reason": a.decline_reason, "responsibilities": r.responsibilities,
                           "location": r.location, "starts_at": iso_z(start), "ends_at": iso_z(end),
                           "reports_to": boss.name if boss else None, "reports_to_contacts": contacts(boss)})
        # My tasks: named to me, or belonging to my role with nobody named.
        tasks = [t for t in sorted(event.tasks, key=_task_order)
                 if live_roles and (t.member_id in members or (t.member_id is None and t.role_id in live_roles))]
        # Phone numbers and the agenda are shared only with people still on the event.
        on_it = bool(live_roles) and event.status != "Cancelled"
        team = [{"role": r.name, "name": a.member.full_name, "phone": a.member.phone, "duty": a.duty, "status": a.status}
                for r in event.roles for a in r.assignments if a.status != "declined"] if on_it else []
        if not on_it:
            for d in duties:
                d["reports_to_contacts"] = []
        organizer = event.owner.host_name if event.owner else ""
        last = max((x for x in event.submissions if x.member_id in members), key=lambda x: x.id, default=None)
        can_submit, why_not = _can_submit(event, [a for _, a in mine], on_it)
        out.append({
            "event": {"id": event.id, "title": event.title, "status": event.status, "venue": event.venue,
                      "venue_address": ", ".join(p for p in (event.place.address, event.place.city) if p) if event.place else "",
                      "starts_at": iso_z(event.starts_at), "ends_at": iso_z(event.ends_at), "organizer": organizer},
            "open": _open_for_team(event), "duties": duties,
            "can_submit": can_submit, "submit_hint": why_not, "submission": _submission_out(last) if last else None,
            "tasks": [_task_out(t, role_dicts, now) for t in tasks], "team": team,
            "agenda": [{"title": s.title, "speaker": s.speaker, "room": s.room, "starts_at": iso_z(s.starts_at),
                        "ends_at": iso_z(s.ends_at)} for s in event.sessions] if on_it else []})
    return {"teams": teams, "events": out}


def reply(db: Session, user: models.User, assignment_id: int, data: schemas.AssignmentReply) -> dict:
    with _lock:
        item = db.get(models.RoleAssignment, assignment_id)
        if not item or item.member.user_id != user.id:
            raise ServiceError(404, "Duty not found. It may have been removed.")
        role, event = item.role, item.role.event
        if not _open_for_team(event):
            raise ServiceError(400, "This event is over or cancelled, so duties can't be changed.")
        if item.status != data.status:
            if data.status == "confirmed" and item.duty == "primary" and not _holds_time(item):
                _refuse_full(role, ignore_id=item.id)
                _refuse_clash(db, item.member, role)
            item.status, item.responded_at = data.status, utcnow()
            item.decline_reason = data.reason if data.status == "declined" else ""
            verb = "confirmed" if data.status == "confirmed" else "declined"
            notifications.to_organizer(
                db, event, f"duty_{verb}", f"{item.member.full_name} {verb}: {role.name}",
                f"{item.member.full_name} {verb} the {role.name} role for {event.title}."
                + (f" Reason: {item.decline_reason}" if item.decline_reason else ""))
            if data.status == "declined":
                db.flush()
                _release_tasks(db, event, [item.member_id])
        db.commit()
    return my_duties(db, user)


def progress(db: Session, user: models.User, task_id: int, data: schemas.TaskProgress) -> dict:
    with _lock:
        task = db.get(models.EventTask, task_id)
        mine = {m.id for m in _my_members(db, user)}
        allowed = False
        if task and mine:
            live = {(r.id, a.member_id) for r in task.event.roles for a in r.assignments
                    if a.member_id in mine and a.status != "declined"}
            if task.member_id is not None:
                allowed = task.member_id in {m for _, m in live}
            else:
                allowed = task.role_id in {r for r, _ in live}
        if not allowed:
            raise ServiceError(404, "Task not found. It may have been given to someone else.")
        event = task.event
        if event.status == "Cancelled":
            raise ServiceError(400, "This event is cancelled, so its tasks can't be changed.")
        changed = task.status != data.status
        task.status, task.status_note = data.status, data.note
        task.completed_at = (task.completed_at or utcnow()) if data.status == "done" else None
        if changed and data.status in ("done", "blocked"):
            who = next(m.full_name for m in _my_members(db, user) if m.owner_id == event.owner_id)
            word = "finished" if data.status == "done" else "is blocked on"
            notifications.to_organizer(db, event, f"task_{data.status}", f"{who} {word}: {task.title}",
                                       f"Event: {event.title}." + (f" Note: {data.note}" if data.note else ""))
        db.commit()
    return my_duties(db, user)


# ---------- submitting a report to the organization ----------

def _can_submit(event: models.Event, mine: list[models.RoleAssignment], on_it: bool) -> tuple[bool, str]:
    """Whether the person may press Submit on this event, and if not, why (a sentence for the page)."""
    if event.status == "Cancelled":
        return False, "This event is cancelled."
    live = [a for a in mine if a.status != "declined"]
    if not on_it or not live:
        return False, "You declined every role on this event, so there is nothing to submit."
    if _open_for_team(event) and any(a.status == "pending" for a in live):
        return False, "Confirm or decline each of your roles first, then submit."
    return True, ""


def submit_report(db: Session, user: models.User, event_id: int, data: schemas.TeamReport) -> dict:
    """A team member tells the organization their part is ready. Saves a snapshot, notifies the organizer
    in the app and by email. Sending the same report again within a minute does nothing (a double click)."""
    with _lock:
        members = {m.id: m for m in _my_members(db, user)}
        event = db.get(models.Event, event_id) if members else None
        mine = [a for r in event.roles for a in r.assignments if a.member_id in members] if event else []
        if not event or not mine:
            raise ServiceError(404, "Event not found. It may no longer be on your duties.")
        can, why = _can_submit(event, mine, True)
        if not can:
            raise ServiceError(400, why)
        member = next(m for m in members.values() if m.owner_id == event.owner_id)
        live_roles = {a.role_id for a in mine if a.status != "declined"}
        tasks = [t for t in event.tasks if t.member_id in members or (t.member_id is None and t.role_id in live_roles)]
        report = dict(roles_confirmed=sum(1 for a in mine if a.status == "confirmed"),
                      tasks_done=sum(1 for t in tasks if t.status == "done"), tasks_total=len(tasks),
                      blocked=sum(1 for t in tasks if t.status == "blocked"), note=data.note)
        previous = max((x for x in event.submissions if x.member_id == member.id), key=lambda x: x.id, default=None)
        if previous and utcnow() - previous.submitted_at < timedelta(minutes=1) \
                and all(getattr(previous, k) == v for k, v in report.items()):
            return my_duties(db, user)
        db.add(models.TeamSubmission(event_id=event.id, member_id=member.id, **report))
        body = (f"{member.full_name} submitted their report for {event.title}: "
                f"{report['roles_confirmed']} role{'s' if report['roles_confirmed'] != 1 else ''} confirmed, "
                f"{report['tasks_done']} of {report['tasks_total']} tasks finished"
                + (f", {report['blocked']} blocked" if report["blocked"] else "") + "."
                + (f" Note: {data.note}" if data.note else ""))
        notifications.to_organizer(db, event, "team_submitted", f"{member.full_name} submitted: {event.title}", body)
        emailer.queue_team_submission(db, event, member, report)
        db.commit()
    return my_duties(db, user)
