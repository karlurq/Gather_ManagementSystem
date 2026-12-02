"""Detects real problems in an organizer's event list.

Pure functions over plain dicts so the rules are easy to read and test.
Every datetime is naive UTC.
"""
from datetime import datetime, timedelta

from . import budget

ACTIVE = ("Draft", "Upcoming", "Published")
RANK = {"high": 0, "medium": 1, "low": 2, "info": 3}
DEFAULT_LENGTH = timedelta(hours=2)


def _end(e: dict) -> datetime:
    return e["ends_at"] or e["starts_at"] + DEFAULT_LENGTH


def _when(delta: timedelta) -> str:
    hours = delta.total_seconds() / 3600
    if hours < 1:
        return "within the hour"
    if hours < 24:
        n = round(hours)
        return f"in {n} hour{'s' if n != 1 else ''}"
    days = round(hours / 24)
    return f"in {days} day{'s' if days != 1 else ''}"


def _venue_key(e: dict) -> str:
    return " ".join((e.get("venue") or "").lower().split())


def compute_insights(events: list[dict], now: datetime) -> list[dict]:
    out: list[dict] = []
    active = [e for e in events if e["status"] in ACTIVE]

    def add(kind, severity, title, detail, event_ids, fix=None, ask=None):
        out.append({
            "id": f"{kind}:{'-'.join(map(str, event_ids))}",
            "kind": kind, "severity": severity, "title": title, "detail": detail,
            "event_ids": list(event_ids), "fix": fix, "ask": ask,
        })

    # 1. Same venue booked at overlapping times.
    upcoming = [e for e in active if _end(e) >= now and _venue_key(e)]
    for i, a in enumerate(upcoming):
        for b in upcoming[i + 1:]:
            if _venue_key(a) == _venue_key(b) and a["starts_at"] < _end(b) and b["starts_at"] < _end(a):
                add("double_booking", "high",
                    f"{a['venue'].strip()} is booked twice",
                    f"“{a['title']}” and “{b['title']}” overlap at the same venue.",
                    [a["id"], b["id"]],
                    ask=f"“{a['title']}” and “{b['title']}” are both at {a['venue'].strip()} "
                        "at overlapping times. How can I resolve this?")

    for e in active:
        start, end = e["starts_at"], _end(e)
        cap, reg = e["capacity"], e["registered"]
        name = f"“{e['title']}”"

        # Expected to cost more than its budget (before or after the event, until it is closed out).
        limit, spend = e.get("budget_limit_cents"), e.get("forecast_expense_cents", 0)
        if budget.health(limit, spend) == "over":
            code = budget.currency()
            over = f"{code} {(spend - limit) / 100:,.2f}"
            add("over_budget", "medium", f"{name} is over budget",
                f"Expected spending is {code} {spend / 100:,.2f} against a budget of {code} {limit / 100:,.2f} "
                f"({over} over).", [e["id"]],
                ask=f"{name} is expected to go {over} over its budget. Which costs should I look at?")

        # 2. Finished but never closed out.
        if end < now:
            add("ended_open", "medium", f"{name} has ended",
                f"It is still marked {e['status']}. Close it out so reports stay accurate.",
                [e["id"]], fix={"label": "Mark completed", "event_id": e["id"], "status": "Completed"})
            continue

        # 3. Happening right now.
        if start <= now <= end:
            add("live", "info", f"{name} is happening now",
                f"{e['checked_in']} of {reg} registered attendees checked in.", [e["id"]])

            # Half an hour in and under half the confirmed people are checked in: either they are
            # not coming or nobody is recording arrivals. Either way the organizer should know.
            minutes = int((now - start).total_seconds() // 60)
            if reg >= 5 and minutes >= 30 and e["checked_in"] * 2 < reg:
                add("low_attendance", "low", f"{name} has low attendance",
                    f"{minutes} minutes in, only {e['checked_in']} of {reg} registered people are checked in. "
                    "Check people in as they arrive so attendance stays accurate.", [e["id"]],
                    ask=f"{name} started {minutes} minutes ago and only {e['checked_in']} of {reg} registered people "
                        "have checked in. What should I do?")

        # Who handles what (team plan). Checked while the event is running too.
        plan = e.get("team")
        if plan:
            until_start = start - now
            soon = until_start <= timedelta(days=14)
            if plan["uncovered_declines"]:
                roles = ", ".join(plan["uncovered_declines"][:3])
                add("team_declined", "high" if soon else "medium", f"{name} needs a replacement",
                    f"Someone declined and the role is still open: {roles}.", [e["id"]])
            elif plan["unfilled"] and soon:
                roles = ", ".join(r["name"] for r in plan["open_roles"][:3])
                n = plan["unfilled"]
                add("team_gaps", "high" if until_start <= timedelta(days=2) else "medium",
                    f"{name} has {n} unfilled position{'s' if n != 1 else ''}",
                    f"Nobody is covering: {roles}.", [e["id"]])
            if plan["pending"] and until_start <= timedelta(days=3):
                n = plan["pending"]
                add("team_unconfirmed", "medium", f"{name} has unconfirmed team members",
                    f"{n} assignment{'s have' if n != 1 else ' has'} not been confirmed.", [e["id"]])
            if plan["overdue"] or plan["blocked"]:
                parts = ([f"{plan['overdue']} overdue"] if plan["overdue"] else []) + \
                        ([f"{plan['blocked']} blocked"] if plan["blocked"] else [])
                add("team_tasks", "medium", f"{name} has tasks that need help", f"Tasks: {', '.join(parts)}.", [e["id"]])
            if not plan["roles"] and e["status"] != "Draft" and timedelta(0) < until_start <= timedelta(days=14):
                add("no_team", "low", f"{name} has no team roles yet",
                    "Decide who handles check-in, the venue and the program.", [e["id"]])

        if start <= now:
            continue
        until = start - now

        # 4. Capacity.
        if reg >= cap:
            add("full", "medium", f"{name} is full",
                f"{reg} of {cap} spots taken" + (f", {e['waitlisted']} waiting. Raising the capacity moves them in."
                    if e.get("waitlisted") else ". New sign-ups join the waitlist."), [e["id"]],
                ask=f"{name} is full ({reg}/{cap}). Should I raise the capacity? What should I consider?")
        elif cap and reg / cap >= 0.9:
            add("nearly_full", "low", f"{name} is almost full",
                f"{cap - reg} spot{'s' if cap - reg != 1 else ''} left.", [e["id"]])

        # 5. Soon, but few sign-ups.
        if e["status"] != "Draft" and until <= timedelta(days=7) and cap and reg / cap < 0.3:
            add("low_signups", "medium", f"{name} starts {_when(until)} with few sign-ups",
                f"{reg} of {cap} spots filled.", [e["id"]],
                ask=f"{name} starts {_when(until)} and only {reg} of {cap} spots are filled. "
                    "What can I do to get more people to register?")

        # 6. Still a draft.
        if e["status"] == "Draft" and until <= timedelta(days=7):
            add("draft_soon", "medium", f"{name} is still a draft",
                f"It starts {_when(until)}. Publish it so people can register.", [e["id"]],
                fix={"label": "Publish", "event_id": e["id"], "status": "Published"})

        # 7. Missing essentials.
        if until <= timedelta(days=14):
            missing = []
            if not (e.get("venue") or "").strip():
                missing.append("a venue")
            if not (e.get("description") or "").strip():
                missing.append("a description")
            if missing:
                add("missing_details", "medium" if until <= timedelta(days=3) else "low",
                    f"{name} needs {' and '.join(missing)}",
                    f"It starts {_when(until)}. Attendees need this to decide and to find you.",
                    [e["id"]])

    out.sort(key=lambda i: (RANK[i["severity"]], i["id"]))
    return out
