"""Attendance monitoring: turns raw check-ins into the numbers an organizer needs.

Pure functions over plain dicts (like insights.py), so the rules are easy to read and test.
Every datetime is naive UTC. Timestamps leave this module as ISO strings ending in Z.

Vocabulary
- expected:     people with a confirmed spot (the waitlist is not expected to show up)
- present:      expected people who were checked in
- not arrived:  expected, not checked in, and the event has not finished yet
- no-show:      expected, not checked in, and the event is over
- late:         checked in more than LATE_AFTER after the scheduled start
"""
from datetime import datetime, timedelta

LATE_AFTER = timedelta(minutes=15)
DEFAULT_LENGTH = timedelta(hours=2)
_EPOCH = datetime(1970, 1, 1)


def iso(value: datetime | None) -> str | None:
    return None if value is None else value.replace(microsecond=0).isoformat() + "Z"


def event_phase(event: dict, now: datetime) -> str:
    """cancelled | before | live | ended"""
    if event["status"] == "Cancelled":
        return "cancelled"
    end = event["ends_at"] or event["starts_at"] + DEFAULT_LENGTH
    if event["status"] == "Completed" or now > end:
        return "ended"
    return "live" if now >= event["starts_at"] else "before"


def _rate(part: int, whole: int) -> int:
    return round(100 * part / whole) if whole else 0


def _timeline(times: list[datetime]) -> list[dict]:
    """Arrivals per bucket (15 minutes, or an hour for very long events) with a running total."""
    if not times:
        return []
    times = sorted(times)
    size = 900 if (times[-1] - times[0]) <= timedelta(hours=12) else 3600

    def floor(t: datetime) -> int:
        seconds = int((t - _EPOCH).total_seconds())
        return seconds - seconds % size

    counts: dict[int, int] = {}
    for t in times:
        counts[floor(t)] = counts.get(floor(t), 0) + 1
    first, last = min(counts), max(counts)
    out, total, key = [], 0, first
    while key <= last and len(out) < 400:
        total += counts.get(key, 0)
        out.append({"at": iso(_EPOCH + timedelta(seconds=key)), "count": counts.get(key, 0), "total": total})
        key += size
    return out


def summarize(event: dict, attendees: list[dict], sessions: list[dict],
              present_by_session: dict[int, set[int]], now: datetime) -> dict:
    """The full attendance picture for one event.

    event:    id, title, status, starts_at, ends_at, capacity
    attendees: id, full_name, email, phone, ticket_code, status, checked_in, checked_in_at
    sessions: id, title, speaker, room, starts_at, ends_at
    present_by_session: session id -> ids of attendees marked present there
    """
    phase = event_phase(event, now)
    expected = [a for a in attendees if a["status"] == "confirmed"]
    waitlisted = [a for a in attendees if a["status"] != "confirmed"]
    expected_ids = {a["id"] for a in expected}
    present = [a for a in expected if a["checked_in"]]
    missing = len(expected) - len(present)

    timed = [a["checked_in_at"] for a in present if a["checked_in_at"]]
    start = event["starts_at"]
    late_cutoff = start + LATE_AFTER
    late_ids = {a["id"] for a in present if a["checked_in_at"] and a["checked_in_at"] > late_cutoff}

    marks: dict[int, list[int]] = {}
    for session_id, ids in present_by_session.items():
        for attendee_id in ids & expected_ids:
            marks.setdefault(attendee_id, []).append(session_id)

    roster = []
    for a in attendees:
        if a["status"] != "confirmed":
            state = "waitlisted"
        elif a["checked_in"]:
            state = "present"
        else:
            state = "no_show" if phase == "ended" else "not_arrived"
        roster.append({
            "id": a["id"], "full_name": a["full_name"], "email": a["email"], "phone": a.get("phone", ""),
            "ticket_code": a["ticket_code"], "status": a["status"], "state": state,
            "checked_in": a["checked_in"], "checked_in_at": iso(a["checked_in_at"]),
            "late": a["id"] in late_ids, "session_ids": sorted(marks.get(a["id"], [])),
        })
    # Who is still missing first, then who is here, then the waitlist (each A to Z): what the door needs to see.
    order = {"not_arrived": 0, "no_show": 0, "present": 1, "waitlisted": 2}
    roster.sort(key=lambda r: (order[r["state"]], r["full_name"].lower()))

    session_rows = []
    for s in sessions:
        here = len(present_by_session.get(s["id"], set()) & expected_ids)
        state = "done" if now > s["ends_at"] else "live" if now >= s["starts_at"] else "upcoming"
        session_rows.append({
            "id": s["id"], "title": s["title"], "speaker": s["speaker"], "room": s["room"],
            "starts_at": iso(s["starts_at"]), "ends_at": iso(s["ends_at"]), "state": state,
            "present": here, "expected": len(expected), "rate": _rate(here, len(expected)),
        })

    return {
        "event": {"id": event["id"], "title": event["title"], "status": event["status"],
                  "starts_at": iso(event["starts_at"]), "ends_at": iso(event["ends_at"]), "capacity": event["capacity"]},
        "phase": phase,
        "expected": len(expected),
        "present": len(present),
        "not_arrived": missing if phase in ("before", "live") else 0,
        "no_shows": missing if phase == "ended" else 0,
        "waitlisted": len(waitlisted),
        "rate": _rate(len(present), len(expected)),
        "late": len(late_ids),
        "on_time": len(timed) - len(late_ids),
        "untimed": len(present) - len(timed),
        "first_arrival": iso(min(timed)) if timed else None,
        "last_arrival": iso(max(timed)) if timed else None,
        "timeline": _timeline(timed),
        "sessions": session_rows,
        "roster": roster,
        "generated_at": iso(now),
    }
