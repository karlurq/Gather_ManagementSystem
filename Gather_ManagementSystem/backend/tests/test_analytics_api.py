"""Reports and analytics through the API: access rules, ownership, and the numbers an organizer would see.

Every test signs up its own organizer, so the totals are never mixed with other tests' events.
Run from backend/:  python -m pytest tests/test_analytics_api.py -q
"""
from datetime import datetime, timedelta, timezone
from itertools import count

from test_api import account, backdate, iso
from app import ai
from app.database import SessionLocal

_n = count(1)


def organizer():
    return account(email=f"analytics{next(_n)}@example.com", name="Report Owner")


def make(c, title, **kw):
    body = {"title": title, "capacity": 10, "venue": "Hall A", "description": "d", "category": "Workshop", **kw}
    r = c.post("/api/events", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def finished(c, title, **kw):
    """An event that started five hours ago and ended three hours ago."""
    return make(c, title, starts_at=iso(hours=-5), ends_at=iso(hours=-3), **kw)


def add_person(c, event, n):
    r = c.post("/api/attendees", json={"event_id": event["id"], "full_name": f"Person {n}", "email": f"p{n}-{event['id']}@example.com"})
    assert r.status_code == 201, r.text
    return r.json()


def report(c, **params):
    r = c.get("/api/analytics", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_analytics_needs_an_organizer_account():
    from fastapi.testclient import TestClient
    from app.main import app
    assert TestClient(app).get("/api/analytics").status_code == 401
    assert account(role="attendee", email="reader@example.com", name="Reader").get("/api/analytics").status_code == 403
    assert organizer().get("/api/analytics").status_code == 200


def test_a_new_organizer_gets_an_empty_report_not_an_error():
    r = report(organizer())
    assert r["totals"]["events"] == 0 and r["totals"]["show_up_rate"] is None and r["events"] == []
    assert r["period"]["key"] == "90d" and r["signups"]["points"] == []


def test_numbers_follow_registrations_and_check_ins():
    c = organizer()
    e = finished(c, "Show-up Workshop")
    people = [add_person(c, e, n) for n in range(3)]
    for p in people[:2]:
        assert c.patch(f"/api/attendees/{p['id']}/attendance").status_code == 200
    r = report(c)
    t = r["totals"]
    assert (t["events"], t["registrations"], t["held_events"], t["attended"], t["no_shows"], t["show_up_rate"]) == (1, 3, 1, 2, 1, 67)
    assert t["fill_rate"] == 30
    row = r["events"][0]
    assert (row["title"], row["registered"], row["checked_in"], row["show_up_rate"], row["phase"]) == ("Show-up Workshop", 3, 2, 67, "ended")
    assert r["signups"]["total"] == 3 and sum(b["count"] for b in r["arrivals"]["buckets"]) == 2


def test_upcoming_events_do_not_pull_down_the_show_up_rate():
    c = organizer()
    done = finished(c, "Done")
    ahead = make(c, "Ahead", starts_at=iso(days=4))
    for n in range(2):
        p = add_person(c, done, n)
        c.patch(f"/api/attendees/{p['id']}/attendance")
    for n in range(5):
        add_person(c, ahead, n + 10)
    t = report(c)["totals"]
    assert t["show_up_rate"] == 100 and t["registrations"] == 7 and t["held_events"] == 1


def test_only_the_owners_events_are_reported():
    mine, theirs = organizer(), organizer()
    make(mine, "Mine", starts_at=iso(days=2))
    make(theirs, "Theirs one", starts_at=iso(days=2))
    make(theirs, "Theirs two", starts_at=iso(days=3))
    assert [e["title"] for e in report(mine)["events"]] == ["Mine"]
    assert report(theirs)["totals"]["events"] == 2


def test_range_selects_events_by_start_date():
    c = organizer()
    for title, days in (("Long ago", -200), ("Last week", -7)):
        then = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=days)
        backdate(make(c, title, starts_at=iso(days=3)), then, then + timedelta(hours=2))
    make(c, "Next week", starts_at=iso(days=7))
    titles = lambda **p: {e["title"] for e in report(c, **p)["events"]}  # noqa: E731
    assert titles(range="30d") == {"Last week", "Next week"}
    assert titles() == {"Last week", "Next week"}
    assert titles(range="all") == {"Long ago", "Last week", "Next week"}
    assert report(c, range="all")["comparison"] is None and report(c, range="30d")["comparison"]["label"] == "the previous 30 days"


def test_a_bad_range_is_explained_in_one_sentence():
    r = organizer().get("/api/analytics", params={"range": "forever"})
    assert r.status_code == 422 and "range" in r.json()["detail"]


def test_a_bad_time_zone_does_not_break_the_report():
    c = organizer()
    e = make(c, "Zone", starts_at=iso(days=2))
    add_person(c, e, 1)
    assert report(c, tz="Not/AZone")["signups"]["total"] == 1
    assert report(c, tz="Asia/Manila")["signups"]["total"] == 1


def test_session_turnout_appears_once_the_event_has_ended():
    c = organizer()
    e = finished(c, "With agenda")
    s = c.post(f"/api/events/{e['id']}/sessions", json={"title": "Keynote", "room": "A", "starts_at": iso(hours=-5), "ends_at": iso(hours=-4)})
    assert s.status_code == 201, s.text
    people = [add_person(c, e, n) for n in range(4)]
    for p in people[:3]:
        assert c.post(f"/api/sessions/{s.json()['id']}/check-in", json={"attendee_id": p["id"]}).status_code == 200
    r = report(c)
    assert [(x["title"], x["present"], x["expected"], x["rate"]) for x in r["sessions"]] == [("Keynote", 3, 4, 75)]
    assert r["events"][0]["sessions"] == 1


def test_waitlisted_people_are_reported_separately():
    c = organizer()
    e = make(c, "Tiny", starts_at=iso(days=2), capacity=1)
    for n in range(3):
        add_person(c, e, n)
    t = report(c)["totals"]
    assert (t["registrations"], t["waitlisted"], t["fill_rate"], t["events_with_waitlist"]) == (1, 2, 100, 1)


def test_self_registered_attendees_show_in_the_sign_up_channel_split():
    c = organizer()
    e = make(c, "Open", starts_at=iso(days=2), status="Published")
    add_person(c, e, 1)
    guest = account(role="attendee", email="selfserve@example.com", name="Self Server")
    assert guest.post(f"/api/public/events/{e['id']}/register", json={}).status_code == 201
    assert report(c)["totals"]["self_service_rate"] == 50


def test_the_assistant_can_read_the_report():
    c = organizer()
    e = finished(c, "Assistant Workshop")
    p = add_person(c, e, 1)
    c.patch(f"/api/attendees/{p['id']}/attendance")
    owner_id = c.get("/api/auth/me").json()["id"]
    with SessionLocal() as db:
        out = ai.run_tool(db, owner_id, "get_analytics", {"period": "30d"}, timezone.utc, [])
        bad = ai.run_tool(db, owner_id, "get_analytics", {"period": "whenever"}, timezone.utc, [])
    assert out["period"] == "30d" and out["totals"]["attended"] == 1 and out["totals"]["show_up_rate"] == 100
    assert bad["period"] == "90d", "an unknown period falls back to the default instead of failing"
    assert "error" not in out
