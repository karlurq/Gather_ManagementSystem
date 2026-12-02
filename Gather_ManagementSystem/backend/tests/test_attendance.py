"""Attendance monitoring: arrival times, per-session check-in, no-shows, late arrivals, ownership."""
from datetime import datetime, timedelta

from test_api import account, client, iso, mk
from test_features import person
from app import attendance, insights


# ---------- the pure rules ----------

START = datetime(2030, 1, 1, 9, 0)
EVENT = dict(id=1, title="T", status="Published", starts_at=START, ends_at=START + timedelta(hours=4), capacity=10)


def _a(i, status="confirmed", at=None, checked=None):
    return dict(id=i, full_name=f"P{i}", email=f"p{i}@x.com", phone="", ticket_code=f"CODE{i:04d}", status=status,
                checked_in=bool(at) if checked is None else checked, checked_in_at=at)


def test_summary_counts_late_untimed_and_waitlist():
    people = [_a(1, at=START - timedelta(minutes=5)), _a(2, at=START + timedelta(minutes=20)),
              _a(3, checked=True), _a(4), _a(5, status="waitlisted")]
    sessions = [dict(id=10, title="Keynote", speaker="", room="A", starts_at=START, ends_at=START + timedelta(hours=1))]
    s = attendance.summarize(EVENT, people, sessions, {10: {1, 2, 5}}, START + timedelta(minutes=45))
    assert (s["phase"], s["expected"], s["present"], s["rate"]) == ("live", 4, 3, 75)
    assert (s["not_arrived"], s["no_shows"], s["waitlisted"]) == (1, 0, 1)
    assert (s["late"], s["on_time"], s["untimed"]) == (1, 1, 1)
    assert s["sessions"][0]["present"] == 2, "a waitlisted person never counts as present at a session"
    assert s["roster"][0]["state"] == "not_arrived" and s["roster"][-1]["state"] == "waitlisted"
    assert s["timeline"][-1]["total"] == 2


def test_missing_people_become_no_shows_only_after_the_event():
    people = [_a(1, at=START), _a(2)]
    during = attendance.summarize(EVENT, people, [], {}, START + timedelta(hours=1))
    after = attendance.summarize(EVENT, people, [], {}, START + timedelta(hours=5))
    assert (during["not_arrived"], during["no_shows"]) == (1, 0)
    assert (after["not_arrived"], after["no_shows"]) == (0, 1)
    assert attendance.summarize(dict(EVENT, status="Completed"), people, [], {}, START)["phase"] == "ended"
    assert attendance.summarize(dict(EVENT, status="Cancelled"), people, [], {}, START)["phase"] == "cancelled"


def test_empty_event_has_no_division_by_zero():
    s = attendance.summarize(EVENT, [], [], {}, START)
    assert (s["expected"], s["rate"], s["timeline"]) == (0, 0, [])


def test_low_attendance_insight():
    base = dict(venue="H", description="d", status="Published", ends_at=START + timedelta(hours=4), capacity=20, category="x", waitlisted=0)

    def kinds(**kw):
        return {i["kind"] for i in insights.compute_insights([dict(base, id=1, title="E", starts_at=START, **kw)], START + timedelta(minutes=40))}
    assert "low_attendance" in kinds(registered=10, checked_in=2)
    assert "low_attendance" not in kinds(registered=10, checked_in=6)
    assert "low_attendance" not in kinds(registered=3, checked_in=0), "too few people to judge"


# ---------- through the API ----------

def live_event(title, **kw):
    return mk(title, starts_at=iso(hours=-1), ends_at=iso(hours=3), capacity=10, **kw)


def add_session(event, title="Keynote"):
    r = client.post(f"/api/events/{event['id']}/sessions", json={
        "title": title, "room": "A", "starts_at": iso(hours=-1), "ends_at": iso(hours=1)})
    assert r.status_code == 201, r.text
    return r.json()


def report(event):
    r = client.get(f"/api/events/{event['id']}/attendance")
    assert r.status_code == 200, r.text
    return r.json()


def test_check_in_records_the_arrival_time_and_undo_clears_it():
    e = live_event("Att Time")
    p = person(client, e, "time@example.com")
    assert report(e)["not_arrived"] == 1
    r = client.patch(f"/api/attendees/{p['id']}/attendance")
    assert r.json()["checked_in"] and r.json()["checked_in_at"].endswith("Z")
    s = report(e)
    assert (s["present"], s["not_arrived"], s["rate"], s["phase"]) == (1, 0, 100, "live")
    assert s["first_arrival"] and len(s["timeline"]) >= 1
    r = client.patch(f"/api/attendees/{p['id']}/attendance")
    assert not r.json()["checked_in"] and r.json()["checked_in_at"] is None


def test_session_check_in_by_button_and_by_code():
    e = live_event("Att Session")
    sess = add_session(e)
    a, b = person(client, e, "a@example.com", "Ann Lee"), person(client, e, "b@example.com", "Ben Lee")
    r = client.post(f"/api/sessions/{sess['id']}/check-in", json={"attendee_id": a["id"]})
    assert r.status_code == 200 and r.json()["present"] is True
    s = report(e)
    row = next(x for x in s["roster"] if x["id"] == a["id"])
    assert row["checked_in"] and row["session_ids"] == [sess["id"]], "a session check-in also checks them into the event"
    assert s["sessions"][0]["present"] == 1 and s["sessions"][0]["rate"] == 50
    # idempotent for buttons, but a scanned duplicate is reported
    assert client.post(f"/api/sessions/{sess['id']}/check-in", json={"attendee_id": a["id"]}).status_code == 200
    r = client.post(f"/api/sessions/{sess['id']}/check-in", json={"code": b["ticket_code"].lower()})
    assert r.status_code == 200 and r.json()["full_name"] == "Ben Lee"
    assert client.post(f"/api/sessions/{sess['id']}/check-in", json={"code": b["ticket_code"]}).status_code == 409
    assert client.post(f"/api/sessions/{sess['id']}/check-in", json={"code": "ZZZZZZZZ"}).status_code == 404
    assert report(e)["sessions"][0]["present"] == 2
    assert client.delete(f"/api/sessions/{sess['id']}/check-in/{a['id']}").status_code == 200
    assert report(e)["sessions"][0]["present"] == 1


def test_qr_payload_and_typed_codes_both_check_in():
    from app import services
    assert services.normalize_ticket_code(" gather:ab3d-9kq2 ") == "AB3D9KQ2"
    assert services.normalize_ticket_code("AB3D 9KQ2") == "AB3D9KQ2"
    e = live_event("Att QR")
    sess = add_session(e)
    a, b = person(client, e, "qr1@example.com", "Qui Ray"), person(client, e, "qr2@example.com", "Que Ray")
    r = client.post(f"/api/events/{e['id']}/check-in", json={"code": f"GATHER:{a['ticket_code']}"})
    assert r.status_code == 200 and r.json()["full_name"] == "Qui Ray"
    assert client.post(f"/api/events/{e['id']}/check-in", json={"code": f"GATHER:{a['ticket_code']}"}).status_code == 409
    r = client.post(f"/api/sessions/{sess['id']}/check-in", json={"code": f"GATHER:{b['ticket_code']}"})
    assert r.status_code == 200 and r.json()["full_name"] == "Que Ray"


def test_session_check_in_rules():
    e = live_event("Att Rules")
    sess = add_session(e)
    other = live_event("Att Other")
    outsider = person(client, other, "out@example.com")
    assert client.post(f"/api/sessions/{sess['id']}/check-in", json={"attendee_id": outsider["id"]}).status_code == 400
    assert client.post(f"/api/sessions/{sess['id']}/check-in", json={}).status_code == 422
    assert client.post(f"/api/sessions/{sess['id']}/check-in", json={"attendee_id": 1, "code": "ABCD2345"}).status_code == 422
    full = mk("Att Full", starts_at=iso(hours=-1), ends_at=iso(hours=3), capacity=1)
    person(client, full, "first@example.com")
    waiting = person(client, full, "second@example.com")
    assert waiting["status"] == "waitlisted"
    fs = client.post(f"/api/events/{full['id']}/sessions", json={
        "title": "Side talk", "starts_at": iso(hours=-1), "ends_at": iso(hours=1)}).json()
    assert client.post(f"/api/sessions/{fs['id']}/check-in", json={"attendee_id": waiting["id"]}).status_code == 400


def test_undoing_event_check_in_clears_session_attendance():
    e = live_event("Att Undo")
    sess = add_session(e)
    p = person(client, e, "undo@example.com")
    client.post(f"/api/sessions/{sess['id']}/check-in", json={"attendee_id": p["id"]})
    client.patch(f"/api/attendees/{p['id']}/attendance", params={"checked_in": "false"})
    s = report(e)
    assert s["present"] == 0 and s["sessions"][0]["present"] == 0


def test_no_shows_appear_once_the_event_is_over():
    e = mk("Att Over", starts_at=iso(hours=-6), ends_at=iso(hours=-4), capacity=10)
    here, gone = person(client, e, "here@example.com"), person(client, e, "gone@example.com")
    client.patch(f"/api/attendees/{here['id']}/attendance")
    s = report(e)
    assert (s["phase"], s["present"], s["no_shows"], s["not_arrived"]) == ("ended", 1, 1, 0)
    assert next(x for x in s["roster"] if x["id"] == gone["id"])["state"] == "no_show"


def test_attendance_belongs_to_the_organizer():
    e = live_event("Att Private")
    sess = add_session(e)
    p = person(client, e, "private@example.com")
    rival = account("organizer", "rival-att@example.com", "Rival")
    assert rival.get(f"/api/events/{e['id']}/attendance").status_code == 404
    assert rival.post(f"/api/sessions/{sess['id']}/check-in", json={"attendee_id": p["id"]}).status_code == 404
    assert rival.delete(f"/api/sessions/{sess['id']}/check-in/{p['id']}").status_code == 404
    fan = account("attendee", "fan-att@example.com", "Fan")
    assert fan.get(f"/api/events/{e['id']}/attendance").status_code == 403


def test_deleting_sessions_and_people_with_attendance_works():
    e = live_event("Att Delete")
    sess = add_session(e)
    p = person(client, e, "del@example.com")
    client.post(f"/api/sessions/{sess['id']}/check-in", json={"attendee_id": p["id"]})
    assert client.delete(f"/api/sessions/{sess['id']}").status_code == 200
    assert client.delete(f"/api/attendees/{p['id']}").status_code == 200
    keep = add_session(e, "Second")
    q = person(client, e, "del2@example.com")
    client.post(f"/api/sessions/{keep['id']}/check-in", json={"attendee_id": q["id"]})
    assert client.delete(f"/api/events/{e['id']}").status_code == 200
