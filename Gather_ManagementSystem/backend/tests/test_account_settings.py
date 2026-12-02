"""Account settings for every account type: customization and deleting the account.

Run from backend/:  python -m pytest tests/test_account_settings.py -q
"""
from itertools import count

import pytest
from fastapi.testclient import TestClient

from app import auth
from test_api import account, app  # noqa: F401  (test_api sets up the throwaway database)
from test_media_logic import png
from test_team import crew_account, event, fails, member, notices, ok, organizer, role, assigned

PASSWORD = "correct horse"
_n = count(1)


@pytest.fixture(autouse=True)
def fresh_throttle():
    auth._failures.clear()
    yield
    auth._failures.clear()


def delete_body(**kw):
    return {"password": PASSWORD, "confirm": "DELETE", **kw}


def code_login(m):
    c = TestClient(app)
    ok(c.post("/api/auth/team-login", json={"code": m["invite_code"]}))
    return c


# ---------- customization ----------

def test_name_and_accent_colour_can_be_changed_by_every_account_type():
    org, guest = organizer(), crew_account()
    m = member(org, "Code Person")
    crew = code_login(m)
    for who, name in ((org, "Boss Renamed"), (guest, "Guest Renamed"), (crew, "Crew Renamed")):
        out = ok(who.put("/api/account", json={"full_name": f"  {name} ", "accent": "teal"}))
        assert (out["full_name"], out["accent"]) == (name, "teal")
        assert ok(who.get("/api/auth/me"))["accent"] == "teal"
    assert ok(guest.put("/api/account", json={"full_name": "Guest Renamed", "accent": ""}))["accent"] == ""


def test_bad_customization_is_refused():
    c = crew_account()
    assert c.put("/api/account", json={"full_name": "A", "accent": ""}).status_code == 422
    assert c.put("/api/account", json={"full_name": "Fine Name", "accent": "hotpink"}).status_code == 422
    assert TestClient(app).put("/api/account", json={"full_name": "Fine Name"}).status_code == 401


def test_renaming_the_event_leader_never_renames_the_organization():
    firm = TestClient(app)
    ok(firm.post("/api/auth/register", json={"full_name": "Cora Lim", "email": f"firm{next(_n)}@example.com", "password": PASSWORD,
                                             "role": "organizer", "org_name": "Acme Events"}), 201)
    assert ok(firm.put("/api/account", json={"full_name": "Cora L."}))["org_name"] == "Acme Events"


# ---------- deleting ----------

def test_the_confirmation_says_what_will_be_deleted():
    org, guest = organizer(), crew_account()
    e = event(org, "Soon", start="2034-01-10T10:00:00Z", end="2034-01-10T12:00:00Z", status="Upcoming")
    ok(guest.post(f"/api/public/events/{e['id']}/register", json={}), 201)
    summary = ok(org.get("/api/account/deletion-summary"))
    assert (summary["events"], summary["upcoming_events"], summary["registrations"], summary["needs_password"]) == (1, 1, 1, True)
    mine = ok(guest.get("/api/account/deletion-summary"))
    assert (mine["cancelled"], mine["kept_anonymous"], mine["needs_password"]) == (1, 0, True)
    code = code_login(member(org, "Mem"))
    assert ok(code.get("/api/account/deletion-summary"))["needs_password"] is False


def test_nothing_is_deleted_without_the_word_and_the_right_password():
    c = crew_account()
    assert c.post("/api/account/delete", json=delete_body(confirm="yes")).status_code == 422
    r = c.post("/api/account/delete", json=delete_body(password="wrong password"))
    assert r.status_code == 403 and "password" in r.json()["detail"]  # a 403, so the app doesn't think the session ended
    assert c.get("/api/auth/me").status_code == 200


def test_wrong_passwords_are_throttled():
    c = crew_account()
    for _ in range(5):
        assert c.post("/api/account/delete", json=delete_body(password="nope nope")).status_code == 403
    assert c.post("/api/account/delete", json=delete_body()).status_code == 429
    assert c.get("/api/auth/me").status_code == 200


def test_a_deleted_attendee_is_signed_out_and_their_spot_goes_to_the_waitlist():
    host = organizer()
    e = event(host, "Tiny", start="2034-02-10T10:00:00Z", end="2034-02-10T12:00:00Z", status="Upcoming", capacity=1)
    first, second = crew_account(), crew_account()
    ok(first.post(f"/api/public/events/{e['id']}/register", json={}), 201)
    waiting = ok(second.post(f"/api/public/events/{e['id']}/register", json={}), 201)
    assert waiting["status"] == "waitlisted"
    email = ok(first.get("/api/auth/me"))["email"]
    ok(first.put("/api/account/avatar", content=png(), headers={"Content-Type": "image/png"}))

    ok(first.post("/api/account/delete", json=delete_body()))
    assert first.get("/api/auth/me").status_code == 401
    assert TestClient(app).post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 401
    mine = ok(second.get("/api/my/registrations"))
    assert mine[0]["status"] == "confirmed"
    assert any("Cancellation" in n["title"] for n in notices(host))
    assert [a["email"] for a in ok(host.get("/api/attendees")) if a["event_id"] == e["id"]] == [ok(second.get("/api/auth/me"))["email"]]


def test_a_deleted_organizer_takes_their_events_with_them_and_registered_people_are_told():
    host = organizer()
    e = event(host, "Doomed", start="2034-03-10T10:00:00Z", end="2034-03-10T12:00:00Z", status="Upcoming")
    guest = crew_account()
    ok(guest.post(f"/api/public/events/{e['id']}/register", json={}), 201)
    banner = ok(host.put(f"/api/events/{e['id']}/banner", content=png(), headers={"Content-Type": "image/png"}))["banner_url"]
    assert guest.get(banner).status_code == 200
    ok(host.post("/api/account/delete", json=delete_body()))
    assert host.get("/api/events").status_code == 401
    assert all(x["id"] != e["id"] for x in ok(guest.get("/api/public/events")))
    assert guest.get(banner).status_code == 404
    assert ok(guest.get("/api/my/registrations")) == []
    assert any("Doomed" in n["title"] for n in notices(guest))


def test_a_deleted_team_member_account_leaves_the_organizers_list_with_a_new_code():
    host = organizer()
    m = member(host, "Leaver")
    e = event(host, "Crewed", start="2034-04-10T10:00:00Z", end="2034-04-10T12:00:00Z", status="Upcoming")
    assigned(host, role(host, e, "Door"), m)
    crew = code_login(m)
    assert ok(crew.post("/api/account/delete", json={"confirm": "DELETE"}))
    assert crew.get("/api/auth/me").status_code == 401
    listed = next(x for x in ok(host.get("/api/team")) if x["id"] == m["id"])
    assert listed["linked"] is False and listed["invite_code"] != m["invite_code"]
    assert any("deleted their account" in n["title"] for n in notices(host))
    assert TestClient(app).post("/api/auth/team-login", json={"code": m["invite_code"]}).status_code == 404  # the old code is dead
    assert TestClient(app).post("/api/auth/team-login", json={"code": listed["invite_code"]}).status_code == 200  # the new one works


def test_deleting_an_account_that_stands_for_a_team_member_cuts_that_link():
    host = organizer()
    m = member(host, "Joined With Account")
    guest = crew_account()
    ok(guest.post("/api/my/duties/join", json={"code": m["invite_code"]}))
    ok(guest.post("/api/account/delete", json=delete_body()))
    listed = next(x for x in ok(host.get("/api/team")) if x["id"] == m["id"])
    assert listed["linked"] is False and listed["invite_code"]
