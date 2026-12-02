"""Rules for event teams: shift times, double bookings, coverage and readiness.

Pure functions over plain values (no database), so the rules are easy to read and test.
Every datetime is naive UTC.
"""
from datetime import datetime, timedelta

from .insights import ACTIVE, DEFAULT_LENGTH

SHIFT_MARGIN = timedelta(days=7)  # setup and pack-down may start or end this far outside the event
HOLDING = ("pending", "confirmed")  # assignment statuses that take a place and hold the person's time
CLOSED = ("Cancelled", "Completed")  # events whose team plan the team can no longer answer


def event_window(starts_at: datetime, ends_at: datetime | None) -> tuple[datetime, datetime]:
    return starts_at, ends_at or starts_at + DEFAULT_LENGTH


def shift_window(role_start: datetime | None, role_end: datetime | None,
                 event_start: datetime, event_end: datetime | None) -> tuple[datetime, datetime]:
    """When a role is on duty: its own shift, or the event's hours."""
    if role_start and role_end:
        return role_start, role_end
    return event_window(event_start, event_end)


def shift_error(role_start: datetime | None, role_end: datetime | None,
                event_start: datetime, event_end: datetime | None) -> str | None:
    if (role_start is None) != (role_end is None):
        return "Give both a shift start and a shift end, or leave both empty to use the event's hours."
    if role_start is None:
        return None
    if role_end <= role_start:
        return "The shift must end after it starts."
    start, end = event_window(event_start, event_end)
    if role_start < start - SHIFT_MARGIN or role_end > end + SHIFT_MARGIN:
        return "A shift can start up to 7 days before the event and end up to 7 days after it."
    return None


def clash(window: tuple[datetime, datetime], event_id: int, bookings: list[dict], now: datetime) -> dict | None:
    """The first duty on ANOTHER event that overlaps `window`, or None.

    `bookings` are one person's primary, not declined duties: event_id, status, start, end, event, role.
    Two roles on the same event never clash (wearing two hats is normal). Back-to-back shifts are fine.
    Cancelled and completed events free the person, and so does anything already over.
    """
    start, end = window
    if end < now:
        return None
    for b in bookings:
        if b["event_id"] == event_id or b["status"] not in ACTIVE or b["end"] < now:
            continue
        if start < b["end"] and b["start"] < end:
            return b
    return None


def reporting_loop(role_id: int, reports_to: int | None, parents: dict[int, int | None]) -> bool:
    """Would making `role_id` answer to `reports_to` create a circle?"""
    seen = set()
    node = reports_to
    while node is not None and node not in seen:
        if node == role_id:
            return True
        seen.add(node)
        node = parents.get(node)
    return False


def is_overdue(task: dict, now: datetime) -> bool:
    return task["status"] != "done" and task["due_at"] is not None and task["due_at"] < now


def has_owner(task: dict, roles: dict[int, dict]) -> bool:
    """Someone is on the hook: the named person (while they still have a role on the event),
    or a primary person in the task's role."""
    if task["member_id"] is not None:
        return any(a["member_id"] == task["member_id"] and a["status"] in HOLDING
                   for r in roles.values() for a in r["assignments"])
    role = roles.get(task["role_id"])
    return bool(role) and any(a["duty"] == "primary" and a["status"] in HOLDING for a in role["assignments"])


def summarize(roles: list[dict], tasks: list[dict], now: datetime) -> dict:
    """Readiness of one event's team.

    roles: id, name, headcount, assignments [{member_id, duty, status}]. tasks: role_id, member_id, status, due_at.
    """
    by_id = {r["id"]: r for r in roles}
    needed = filled = confirmed = pending = declined = 0
    open_roles, uncovered_declines = [], []
    for r in roles:
        primary = [a for a in r["assignments"] if a["duty"] == "primary"]
        holding = [a for a in primary if a["status"] in HOLDING]
        needed += r["headcount"]
        filled += min(len(holding), r["headcount"])
        confirmed += min(sum(a["status"] == "confirmed" for a in holding), r["headcount"])
        pending += sum(a["status"] == "pending" for a in holding)
        short = r["headcount"] - len(holding)
        if short > 0:
            open_roles.append({"id": r["id"], "name": r["name"], "short": short})
        said_no = sum(a["status"] == "declined" for a in r["assignments"])
        declined += said_no
        if said_no and short > 0:
            uncovered_declines.append(r["name"])
    open_tasks = [t for t in tasks if t["status"] != "done"]
    out = {
        "roles": len(roles), "needed": needed, "filled": filled, "confirmed": confirmed,
        "unfilled": needed - filled, "pending": pending, "declined": declined,
        "open_roles": open_roles, "uncovered_declines": uncovered_declines,
        "tasks": len(tasks), "done": len(tasks) - len(open_tasks),
        "overdue": sum(is_overdue(t, now) for t in open_tasks),
        "blocked": sum(t["status"] == "blocked" for t in open_tasks),
        "unowned": sum(not has_owner(t, by_id) for t in open_tasks),
    }
    # The share of positions confirmed and tasks done. None when there is no plan yet.
    total = needed + len(tasks)
    out["readiness"] = int(100 * (confirmed + out["done"]) / total) if total else None
    return out
