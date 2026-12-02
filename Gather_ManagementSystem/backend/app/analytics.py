"""Reports and analytics: turns events, registrations and check-ins into the numbers an organizer reports on.

Pure functions over plain dicts (like insights.py and attendance.py), standard library only, so every rule
is easy to read and test. Every datetime coming in is naive UTC. Sign-up days are bucketed in the viewer's
own time zone and leave this module as calendar dates ("2030-01-31"); other timestamps are ISO strings ending in Z.

Vocabulary
- scope:      the events that start inside the chosen period (events that have not started yet are always included)
- registered: people with a confirmed spot. Waitlisted people are counted separately. The headline totals, the
              breakdowns and the sign-up chart count events that were open for sign-ups (not Draft, not Cancelled),
              so registered people and the fill rate always describe the same events. The events table still lists
              every event with its own numbers.
- held:       an event that has finished and was not cancelled or left as a draft. Only held events can have a
              show-up rate, because an event that has not happened yet has nobody to check in.
- fill rate:  registered / capacity, over events that were open for sign-ups (not Draft, not Cancelled)
- show-up:    checked in / registered, over held events
- late:       checked in more than LATE_AFTER after the scheduled start (same rule as attendance.py)

Comparison with the previous period uses held events only on both sides: an event that is still collecting
sign-ups would always look worse than one that is finished.
"""
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .attendance import LATE_AFTER, event_phase, iso

PERIODS: dict[str, int | None] = {"30d": 30, "90d": 90, "365d": 365, "all": None}
STATUSES = ("Draft", "Upcoming", "Published", "Completed", "Cancelled")
NOT_OPEN = ("Draft", "Cancelled")  # never counted towards fill rate
MIN_FOR_SHOW_UP_HIGHLIGHT = 5  # a lowest show-up rate means little with fewer registered people
MAX_POINTS = 400
MAX_ROWS = 500

_EARLY = timedelta(minutes=15)
_ARRIVAL_BUCKETS = (
    ("early", "More than 15 min early"),
    ("just_before", "Up to 15 min early"),
    ("on_time", "First 15 min"),
    ("late", "15 to 30 min late"),
    ("very_late", "More than 30 min late"),
)


def _rate(part: int, whole: int) -> int | None:
    """Whole percent, or None when there is nothing to divide by (so the screen can say 'no data', not '0%')."""
    return round(100 * part / whole) if whole else None


def _zone(name: str | None):
    try:
        return ZoneInfo(name) if name else timezone.utc
    except Exception:  # unknown or malformed zone names fall back to UTC instead of failing the report
        return timezone.utc


def _local_date(t: datetime, tz) -> date:
    return t.replace(tzinfo=timezone.utc).astimezone(tz).date()


def _stats(e: dict, people: list[dict], session_count: int, now: datetime) -> dict:
    """Everything the reports need to know about one event."""
    phase = event_phase(e, now)
    confirmed = [a for a in people if a["status"] == "confirmed"]
    registered = len(confirmed)
    checked = [a for a in confirmed if a["checked_in"]]
    timed = [a["checked_in_at"] for a in checked if a["checked_in_at"]]
    late_after = e["starts_at"] + LATE_AFTER
    late = sum(1 for t in timed if t > late_after)
    open_for_signups = e["status"] not in NOT_OPEN
    held = phase == "ended" and e["status"] != "Draft"
    return {
        "id": e["id"], "title": e["title"], "category": (e.get("category") or "").strip() or "General",
        "venue": (e.get("venue") or "").strip(), "status": e["status"], "phase": phase,
        "starts_at": e["starts_at"], "capacity": e["capacity"],
        "registered": registered, "waitlisted": len(people) - registered, "checked_in": len(checked),
        "late": late, "on_time": len(timed) - late, "untimed": len(checked) - len(timed),
        "self_service": sum(1 for a in people if a.get("has_account")), "signups": len(people),
        "counts_for_fill": open_for_signups, "held": held, "sessions": session_count,
        "fill_rate": _rate(registered, e["capacity"]) if open_for_signups else None,
        "show_up_rate": _rate(len(checked), registered) if held else None,
        "no_shows": registered - len(checked) if held else 0,
        "timed_times": [(t - e["starts_at"]) for t in timed] if held else [],
    }


def _totals(rows: list[dict]) -> dict:
    """Roll a list of per-event stats up into the headline numbers."""
    held = [r for r in rows if r["held"]]
    fill = [r for r in rows if r["counts_for_fill"]]
    expected = sum(r["registered"] for r in held)
    attended = sum(r["checked_in"] for r in held)
    timed = sum(r["on_time"] + r["late"] for r in held)
    return {
        "events": len(rows),
        "by_status": {s: sum(1 for r in rows if r["status"] == s) for s in STATUSES},
        "registrations": sum(r["registered"] for r in fill),
        "waitlisted": sum(r["waitlisted"] for r in fill),
        "events_with_waitlist": sum(1 for r in fill if r["waitlisted"]),
        "capacity": sum(r["capacity"] for r in fill),
        "fill_rate": _rate(sum(r["registered"] for r in fill), sum(r["capacity"] for r in fill)),
        "held_events": len(held),
        "expected": expected,
        "attended": attended,
        "no_shows": expected - attended,
        "show_up_rate": _rate(attended, expected),
        "avg_attendance": round(attended / len(held), 1) if held else None,
        "late_rate": _rate(sum(r["late"] for r in held), timed),
        "self_service_rate": _rate(sum(r["self_service"] for r in fill), sum(r["signups"] for r in fill)),
    }


def _group(rows: list[dict], key, limit: int | None = None) -> list[dict]:
    """Group events by a label (category, venue). Labels match regardless of case and spacing; the name shown is
    the most common spelling, so the screen does not change with the order events happen to be listed in."""
    groups: dict[str, list[dict]] = {}
    spellings: dict[str, Counter] = {}
    for r in rows:
        label = " ".join((key(r) or "").split())
        if not label:
            continue
        norm = label.lower()
        groups.setdefault(norm, []).append(r)
        spellings.setdefault(norm, Counter())[label] += 1
    out = []
    for norm, items in groups.items():
        name = sorted(spellings[norm].items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        t = _totals(items)
        out.append({"name": name, "events": t["events"], "registered": t["registrations"],
                    "waitlisted": t["waitlisted"], "fill_rate": t["fill_rate"], "held_events": t["held_events"],
                    "show_up_rate": t["show_up_rate"], "avg_attendance": t["avg_attendance"]})
    out.sort(key=lambda g: (-g["registered"], -g["events"], g["name"].lower()))
    return out[:limit] if limit else out


def _signups(times: list[datetime], tz) -> dict:
    """Sign-ups per day (per week for long spans) with a running total."""
    days = sorted(_local_date(t, tz) for t in times)
    if not days:
        return {"bucket": "day", "total": 0, "points": [], "peak": None}
    weekly = (days[-1] - days[0]).days + 1 > 120
    bucket = (lambda d: d - timedelta(days=d.weekday())) if weekly else (lambda d: d)
    step = timedelta(days=7 if weekly else 1)
    counts = Counter(bucket(d) for d in days)
    points, total, cur = [], 0, min(counts)
    while cur <= max(counts) and len(points) < MAX_POINTS:
        total += counts.get(cur, 0)
        points.append({"at": cur.isoformat(), "count": counts.get(cur, 0), "total": total})
        cur += step
    peak = max(points, key=lambda p: (p["count"], p["at"]))
    return {"bucket": "week" if weekly else "day", "total": len(times), "points": points,
            "peak": {"at": peak["at"], "count": peak["count"]}}


def _arrivals(rows: list[dict]) -> dict:
    """When people turn up, relative to the scheduled start, across held events."""
    counts = dict.fromkeys((k for k, _ in _ARRIVAL_BUCKETS), 0)
    for r in rows:
        for d in r["timed_times"]:
            if d < -_EARLY:
                counts["early"] += 1
            elif d < timedelta(0):
                counts["just_before"] += 1
            elif d <= LATE_AFTER:
                counts["on_time"] += 1
            elif d <= LATE_AFTER * 2:
                counts["late"] += 1
            else:
                counts["very_late"] += 1
    total = sum(counts.values())
    return {"total": total, "untimed": sum(r["untimed"] for r in rows if r["held"]),
            "buckets": [{"key": k, "label": label, "count": counts[k], "share": _rate(counts[k], total)}
                        for k, label in _ARRIVAL_BUCKETS]}


def _change(current, previous, points: bool) -> int | float | None:
    if current is None or previous is None:
        return None
    if points:
        return current - previous
    return round(100 * (current - previous) / previous) if previous else None


def _comparison(current: list[dict], previous: list[dict], days: int) -> dict:
    """Held events in this period against held events in the period of the same length just before it."""
    cur, prev = _totals([r for r in current if r["held"]]), _totals([r for r in previous if r["held"]])
    metrics = [  # (key, label, now, before, difference is in percentage points)
        ("held_events", "Events held", cur["held_events"], prev["held_events"], False),
        ("attended", "People attended", cur["attended"], prev["attended"], False),
        ("avg_attendance", "Average turnout", cur["avg_attendance"], prev["avg_attendance"], False),
        ("show_up_rate", "Show-up rate", cur["show_up_rate"], prev["show_up_rate"], True),
        ("fill_rate", "Fill rate", cur["fill_rate"], prev["fill_rate"], True),
    ]
    return {"label": f"the previous {days} days", "has_previous": prev["held_events"] > 0,
            "metrics": [{"key": k, "label": label, "current": c, "previous": p, "unit": "points" if pts else "percent",
                         "change": _change(c, p, pts)} for k, label, c, p, pts in metrics]}


def _highlights(rows: list[dict]) -> dict:
    """Best and worst performers. Best-filled and lowest show-up need at least two events to compare."""
    def pick(candidates: list[dict], value, highest: bool) -> dict | None:
        if len(candidates) < 2:
            return None
        ordered = sorted(candidates, key=lambda r: (value(r), r["title"].lower()), reverse=highest)
        return ordered[0]

    def brief(r: dict | None, field: str) -> dict | None:
        return None if r is None else {"id": r["id"], "title": r["title"], "value": r[field]}

    filled = [r for r in rows if r["fill_rate"] is not None and r["registered"] > 0]
    # An event with registrations but not one check-in almost certainly never took attendance (a note says so).
    # Calling it "the lowest show-up" would present a gap in the records as a finding.
    shown = [r for r in rows if r["held"] and r["registered"] >= MIN_FOR_SHOW_UP_HIGHLIGHT and r["checked_in"] > 0]
    waiting = [r for r in rows if r["waitlisted"] > 0]
    return {
        "best_filled": brief(pick(filled, lambda r: (r["fill_rate"], r["registered"]), True), "fill_rate"),
        "lowest_show_up": brief(pick(shown, lambda r: r["show_up_rate"], False), "show_up_rate"),
        "most_waitlisted": brief(max(waiting, key=lambda r: (r["waitlisted"], r["title"].lower())) if waiting else None,
                                 "waitlisted"),
    }


def compute_analytics(events: list[dict], attendees: list[dict], sessions: list[dict], now: datetime,
                      period: str = "90d", tz_name: str | None = None) -> dict:
    """The full report for one organizer.

    events:    id, title, category, venue, status, starts_at, ends_at, capacity
    attendees: event_id, status, checked_in, checked_in_at, registered_at, has_account
    sessions:  id, event_id, title, starts_at, ends_at, present (confirmed people marked present)
    """
    if period not in PERIODS:
        raise ValueError(f"Unknown period {period!r}")
    days = PERIODS[period]
    since = None if days is None else now - timedelta(days=days)
    tz = _zone(tz_name)

    people: dict[int, list[dict]] = {}
    for a in attendees:
        people.setdefault(a["event_id"], []).append(a)
    session_counts = Counter(s["event_id"] for s in sessions)
    everyone = {e["id"]: _stats(e, people.get(e["id"], []), session_counts[e["id"]], now) for e in events}

    in_scope = [e for e in events if since is None or e["starts_at"] >= since]
    rows = sorted((everyone[e["id"]] for e in in_scope), key=lambda r: (r["starts_at"], r["id"]), reverse=True)
    scope_ids = {r["id"] for r in rows}
    open_ids = {r["id"] for r in rows if r["counts_for_fill"]}  # whose sign-ups the totals and the chart describe
    previous = []
    if days is not None:
        before = since - timedelta(days=days)
        previous = [everyone[e["id"]] for e in events if before <= e["starts_at"] < since]
    current_held = [r for r in rows if r["held"] and r["starts_at"] <= now]

    session_rows = []
    for s in sessions:
        r = everyone.get(s["event_id"])
        if not r or r["id"] not in scope_ids or not r["held"] or s["ends_at"] >= now or not r["registered"]:
            continue
        session_rows.append({
            "id": s["id"], "title": s["title"], "event_id": r["id"], "event_title": r["title"],
            "present": s["present"], "expected": r["registered"], "rate": _rate(s["present"], r["registered"]),
        })
    session_rows.sort(key=lambda s: (-s["rate"], s["title"].lower(), s["id"]))

    held_rows = [r for r in rows if r["held"]]
    notes = []
    untracked = [r for r in held_rows if r["registered"] and not r["checked_in"]]
    if untracked:
        notes.append({"kind": "no_attendance", "count": len(untracked),
                      "text": f"{len(untracked)} finished event{'s have' if len(untracked) != 1 else ' has'} registrations but no "
                              "check-ins, so the show-up rate counts everyone as a no-show. If attendance was not taken, "
                              "treat those events' show-up rates as unknown."})
    unclosed = [r for r in held_rows if r["status"] != "Completed"]
    if unclosed:
        notes.append({"kind": "not_completed", "count": len(unclosed),
                      "text": f"{len(unclosed)} finished event{'s are' if len(unclosed) != 1 else ' is'} still marked open. "
                              "They are included here; mark them Completed to keep your records tidy."})
    arrivals = _arrivals(rows)
    if arrivals["untimed"]:
        notes.append({"kind": "untimed", "count": arrivals["untimed"],
                      "text": f"{arrivals['untimed']} check-in{'s have' if arrivals['untimed'] != 1 else ' has'} no recorded time "
                              "(checked in before arrival times were kept), so they are left out of the arrival chart."})
    notes.append({"kind": "removed_registrations",
                  "text": "Cancelled registrations are removed, not kept, so these numbers show who is registered now, not "
                          "everyone who ever signed up."})

    return {
        "period": {"key": period, "days": days, "since": iso(since), "generated_at": iso(now)},
        "totals": _totals(rows),
        "comparison": _comparison(current_held, previous, days) if days is not None else None,
        "signups": _signups([a["registered_at"] for a in attendees if a["event_id"] in open_ids and a["registered_at"]], tz),
        "arrivals": arrivals,
        "categories": _group(rows, lambda r: r["category"]),
        "venues": _group(rows, lambda r: r["venue"], limit=8),
        "sessions": session_rows[:100],
        "highlights": _highlights(rows),
        "notes": notes,
        "events_total": len(rows),
        "events": [{
            "id": r["id"], "title": r["title"], "category": r["category"], "venue": r["venue"], "status": r["status"],
            "phase": r["phase"], "starts_at": iso(r["starts_at"]), "capacity": r["capacity"], "registered": r["registered"],
            "waitlisted": r["waitlisted"], "checked_in": r["checked_in"], "fill_rate": r["fill_rate"],
            "show_up_rate": r["show_up_rate"], "no_shows": r["no_shows"], "late": r["late"], "sessions": r["sessions"],
        } for r in rows[:MAX_ROWS]],
    }
