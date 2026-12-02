"""Free and exclusive events: the invitation code, who can see an exclusive event, and who can join it.

Run from backend/:  python -m pytest tests/test_exclusive.py -q
"""
import pytest

from app import access
from test_api import account  # also sets up the throwaway database


@pytest.fixture(autouse=True)
def fresh_throttle():
    access._misses.clear()
    yield
    access._misses.clear()


def make_event(c, title, **extra):
    r = c.post("/api/events", json={"title": title, "starts_at": "2031-06-01T10:00:00", "capacity": 2, "status": "Upcoming", **extra})
    assert r.status_code == 201, r.text
    return r.json()


def public_titles(c):
    return {e["title"] for e in c.get("/api/public/events").json()}


def test_a_normal_event_is_free_and_public_without_a_code():
    host = account(email="x-host1@example.com")
    e = make_event(host, "Open Mic X1")
    assert (e["is_free"], e["is_exclusive"], e["access_code"], e["price_cents"]) == (True, False, None, None)
    assert "Open Mic X1" in public_titles(account("attendee", "x-guest1@example.com"))


def test_an_exclusive_event_gets_a_code_and_is_hidden_from_the_public_list():
    host = account(email="x-host2@example.com")
    e = make_event(host, "Private Dinner X2", is_exclusive=True)
    assert e["is_exclusive"] and len(e["access_code"]) == 8
    guest = account("attendee", "x-guest2@example.com")
    assert "Private Dinner X2" not in public_titles(guest)


def test_the_price_only_counts_when_the_event_is_not_free():
    host = account(email="x-host3@example.com")
    assert make_event(host, "Gala X3", is_free=False, price_cents=50000)["price_cents"] == 50000
    assert make_event(host, "Picnic X3", is_free=True, price_cents=999)["price_cents"] is None


def test_the_code_unlocks_the_event_however_it_is_written_and_never_leaks():
    host = account(email="x-host4@example.com")
    e = make_event(host, "Secret Launch X4", is_exclusive=True)
    code = e["access_code"]
    guest = account("attendee", "x-guest4@example.com")
    for written in (code, code.lower(), f"{code[:4]}-{code[4:]}", f"GATHER-INVITE:{code}"):
        r = guest.post("/api/public/events/unlock", json={"code": written})
        assert r.status_code == 200, (written, r.text)
        assert r.json()["title"] == "Secret Launch X4" and r.json()["is_exclusive"] is True
        assert "access_code" not in r.json()
    assert guest.post("/api/public/events/unlock", json={"code": "ZZZZ2222"}).status_code == 404


def test_only_attendee_accounts_can_unlock():
    host = account(email="x-host5@example.com")
    code = make_event(host, "Closed Door X5", is_exclusive=True)["access_code"]
    assert host.post("/api/public/events/unlock", json={"code": code}).status_code == 403


def test_registering_for_an_exclusive_event_needs_its_code():
    host = account(email="x-host6@example.com")
    e = make_event(host, "VIP Night X6", is_exclusive=True)
    guest = account("attendee", "x-guest6@example.com")
    no = guest.post(f"/api/public/events/{e['id']}/register", json={})
    assert no.status_code == 403 and "invitation" in no.json()["detail"]
    wrong = guest.post(f"/api/public/events/{e['id']}/register", json={"access_code": "ZZZZ2222"})
    assert wrong.status_code == 403
    yes = guest.post(f"/api/public/events/{e['id']}/register", json={"access_code": e["access_code"]})
    assert yes.status_code == 201 and yes.json()["status"] == "confirmed"
    mine = guest.get("/api/my/registrations").json()
    assert [t["event"]["title"] for t in mine] == ["VIP Night X6"]


def test_open_events_still_register_without_a_code():
    host = account(email="x-host7@example.com")
    e = make_event(host, "Open Day X7")
    guest = account("attendee", "x-guest7@example.com")
    assert guest.post(f"/api/public/events/{e['id']}/register", json={}).status_code == 201


def test_wrong_codes_are_throttled():
    guest = account("attendee", "x-guest8@example.com")
    for _ in range(access.MAX_MISSES):
        assert guest.post("/api/public/events/unlock", json={"code": "ZZZZ2222"}).status_code == 404
    assert guest.post("/api/public/events/unlock", json={"code": "ZZZZ2222"}).status_code == 429


def test_switching_exclusive_off_clears_the_code_and_on_makes_a_new_one():
    host = account(email="x-host9@example.com")
    e = make_event(host, "Flip X9", is_exclusive=True)
    first = e["access_code"]
    body = {k: e[k] for k in ("title", "category", "description", "venue", "venue_id", "starts_at", "ends_at", "capacity", "status", "is_free", "price_cents")}
    off = host.put(f"/api/events/{e['id']}", json={**body, "is_exclusive": False}).json()
    assert off["access_code"] is None
    assert "Flip X9" in public_titles(account("attendee", "x-guest9@example.com"))
    on = host.put(f"/api/events/{e['id']}", json={**body, "is_exclusive": True}).json()
    assert on["access_code"] and on["access_code"] != first


def test_an_organizer_can_renew_the_code_and_the_old_one_stops_working():
    host = account(email="x-host10@example.com")
    e = make_event(host, "Renew X10", is_exclusive=True)
    old = e["access_code"]
    new = host.post(f"/api/events/{e['id']}/access-code").json()["access_code"]
    assert new != old
    guest = account("attendee", "x-guest10@example.com")
    assert guest.post("/api/public/events/unlock", json={"code": old}).status_code == 404
    assert guest.post("/api/public/events/unlock", json={"code": new}).status_code == 200
    plain = make_event(host, "Plain X10")
    assert host.post(f"/api/events/{plain['id']}/access-code").status_code == 400
    stranger = account(email="x-host10b@example.com")
    assert stranger.post(f"/api/events/{e['id']}/access-code").status_code == 404


def test_normalize_reads_typed_and_scanned_codes():
    assert access.normalize(" ab3d-9kq2 ") == "AB3D9KQ2"
    assert access.normalize("GATHER-INVITE:AB3D9KQ2") == "AB3D9KQ2"
