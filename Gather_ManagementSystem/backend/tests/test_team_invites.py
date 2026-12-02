"""Team invitations by email, team code sign-in, and Submit to the organization.

Run from backend/:  python -m pytest tests/test_team_invites.py -q
"""
import pytest
from fastapi.testclient import TestClient

from app import auth
from test_api import app  # noqa: F401  (test_api sets up the throwaway database)
from test_emails import body, outbox  # noqa: F401  (outbox is a fixture: it collects emails instead of sending them)
from test_team import assign, assigned, crew_account, event, fails, find_role, member, notices, ok, organizer, role, task, team_of

LOGIN = "/api/auth/team-login"


@pytest.fixture(autouse=True)
def fresh_throttle():
    """Wrong codes are throttled per client, and every test client looks the same, so start each test clean."""
    auth._failures.clear()
    yield
    auth._failures.clear()


def sign_in(code):
    guest = TestClient(app)
    ok(guest.post(LOGIN, json={"code": code}))
    return guest


# ---------- the invitation email ----------

def test_assigning_someone_emails_the_invitation_with_their_team_code(outbox, monkeypatch):
    monkeypatch.setenv("EMAIL_CONSOLE", "1")
    c = organizer()
    e, m = event(c, "Gala Night"), member(c, "Ana Cruz", email="ana@example.com")
    r = role(c, e, "Registration", location="Main door")
    plan = ok(assign(c, r, m), 201)
    assert plan["invite"] == {"member": "Ana Cruz", "email": "ana@example.com", "status": "queued"}
    assert len(outbox) == 1
    msg, code = outbox[0], m["invite_code"]
    assert msg["To"] == "ana@example.com"
    assert "invited to join" in msg["Subject"] and "Gala Night" in msg["Subject"]
    text = body(msg)
    assert f"{code[:5]}-{code[5:]}" in text
    assert "Registration" in text and "Main door" in text and "Team sign-in" in text


def test_a_person_without_an_email_is_assigned_and_the_organizer_is_told(outbox):
    c = organizer()
    plan = ok(assign(c, role(c, event(c)), member(c, "No Mail")), 201)
    assert plan["invite"]["status"] == "no_email"
    assert outbox == []


def test_the_organizer_is_told_when_email_is_not_set_up(outbox, monkeypatch):
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.delenv("EMAIL_CONSOLE", raising=False)
    c = organizer()
    plan = ok(assign(c, role(c, event(c)), member(c, "Needs Setup", email="ns@example.com")), 201)
    assert plan["invite"]["status"] == "email_off"


def test_a_refused_assignment_sends_no_email(outbox):
    c = organizer()
    r = role(c, event(c))
    ok(assign(c, r, member(c, "First", email="first@example.com")), 201)
    fails(assign(c, r, member(c, "Second", email="second@example.com")), 409, "already has")
    assert [m["To"] for m in outbox] == ["first@example.com"]


def test_someone_who_already_has_access_is_not_sent_a_code_again(outbox):
    c = organizer()
    m = member(c, "Lee Ng", email="lee@example.com")
    code = m["invite_code"]
    crew_account().post("/api/my/duties/join", json={"code": code})
    ok(assign(c, role(c, event(c)), m), 201)
    text = body(outbox[0])
    assert "Open My duties" in text and code not in text


def test_the_invitation_can_be_sent_again(outbox):
    c, other = organizer(), organizer()
    e = event(c)
    nobody = member(c, "Nobody Mail")
    fails(c.post(f"/api/team/{nobody['id']}/invite/email"), 400, "no email")
    m = member(c, "Has Mail", email="hm@example.com")
    fails(c.post(f"/api/team/{m['id']}/invite/email"), 409, "role")
    fails(other.post(f"/api/team/{m['id']}/invite/email"), 404)
    assigned(c, role(c, e), m)
    outbox.clear()
    result = ok(c.post(f"/api/team/{m['id']}/invite/email"))
    assert len(outbox) == 1 and outbox[0]["To"] == "hm@example.com"
    assert result["email_status"] in ("queued", "email_off")


# ---------- team code sign-in ----------

def test_a_team_code_signs_a_member_in_without_a_password():
    c = organizer()
    e, m = event(c), member(c, "Code Person")
    assigned(c, role(c, e), m)
    code = m["invite_code"]
    guest = TestClient(app)
    user = ok(guest.post(LOGIN, json={"code": f" {code[:5].lower()}-{code[5:]} "}))
    assert user["role"] == "member" and user["full_name"] == "Code Person"
    assert ok(guest.get("/api/my/duties"))["events"][0]["event"]["id"] == e["id"]
    # the same code signs the same person in again, from another device
    assert ok(TestClient(app).post(LOGIN, json={"code": code}))["id"] == user["id"]
    # the organizer sees them linked, and was told
    assert ok(c.get("/api/team"))[0]["linked"] is True
    assert any(n["kind"] == "team_joined" and "Code Person" in n["title"] for n in notices(c))
    # a team member is not an organizer or an attendee
    for url in ("/api/team", "/api/events", "/api/my/registrations"):
        fails(guest.get(url), 403)


def test_wrong_codes_are_refused_and_throttled():
    guest = TestClient(app)
    for _ in range(5):
        fails(guest.post(LOGIN, json={"code": "WRONGCODE1"}), 404, "isn't valid")
    fails(guest.post(LOGIN, json={"code": "WRONGCODE1"}), 429, "too many")
    fails(guest.post(LOGIN, json={"code": "abc"}), 422)


def test_renewing_the_code_signs_the_member_out_everywhere():
    c = organizer()
    m = member(c, "Renew Me")
    old = m["invite_code"]
    guest = sign_in(old)
    renewed = ok(c.post(f"/api/team/{m['id']}/invite"))
    assert renewed["linked"] is False and renewed["invite_code"] != old
    fails(guest.get("/api/my/duties"), 401)
    fails(TestClient(app).post(LOGIN, json={"code": old}), 404)
    sign_in(renewed["invite_code"])


def test_an_archived_member_is_signed_out_and_cannot_sign_in():
    c = organizer()
    m = member(c, "Archive Me")
    guest = sign_in(m["invite_code"])
    ok(c.put(f"/api/team/{m['id']}", json={"full_name": "Archive Me", "active": False}))
    fails(guest.get("/api/my/duties"), 401)
    fails(TestClient(app).post(LOGIN, json={"code": m["invite_code"]}), 404)


def test_a_code_that_signs_someone_in_cannot_be_claimed_by_another_account():
    c = organizer()
    m = member(c, "Taken Code")
    sign_in(m["invite_code"])
    fails(crew_account().post("/api/my/duties/join", json={"code": m["invite_code"]}), 409, "already in use")


def test_a_code_spent_on_an_existing_account_does_not_sign_anyone_in():
    c = organizer()
    m = member(c, "Spent Code")
    ok(crew_account().post("/api/my/duties/join", json={"code": m["invite_code"]}))
    fails(TestClient(app).post(LOGIN, json={"code": m["invite_code"] or "SPENTCODE1"}), 404)


# ---------- Submit to the organization ----------

def test_submit_tells_the_organizer_in_the_app_and_by_email(outbox):
    c = organizer()
    boss_email = ok(c.get("/api/auth/me"))["email"]
    e, m = event(c, "Summit Day"), member(c, "Sam Team")
    r = role(c, e, "Ushers")
    assigned(c, r, m)
    t = task(c, e, "Set chairs", role_id=r["id"])
    assert team_of(c, e)["submissions"] == []
    guest = sign_in(m["invite_code"])
    url = f"/api/my/duties/{e['id']}/submit"

    # a reply to the invitation comes first
    card = ok(guest.get("/api/my/duties"))["events"][0]
    assert card["can_submit"] is False and "confirm" in card["submit_hint"].lower()
    fails(guest.post(url, json={}), 400, "confirm or decline")
    ok(guest.put(f"/api/my/assignments/{card['duties'][0]['assignment_id']}", json={"status": "confirmed"}))
    ok(guest.put(f"/api/my/tasks/{t['id']}", json={"status": "done"}))

    outbox.clear()
    after = ok(guest.post(url, json={"note": "  All set  "}))
    sub = after["events"][0]["submission"]
    assert sub["note"] == "All set" and sub["roles_confirmed"] == 1
    assert sub["tasks_done"] == 1 and sub["tasks_total"] == 1 and sub["blocked"] == 0
    told = [n for n in notices(c) if n["kind"] == "team_submitted"]
    assert len(told) == 1 and "Sam Team" in told[0]["title"] and "All set" in told[0]["body"]
    assert len(outbox) == 1 and outbox[0]["To"] == boss_email
    assert "Sam Team submitted their report" in outbox[0]["Subject"]
    assert "1 of 1" in body(outbox[0])

    # a double click is not a second report
    ok(guest.post(url, json={"note": "All set"}))
    assert len([n for n in notices(c) if n["kind"] == "team_submitted"]) == 1 and len(outbox) == 1

    # the organizer sees it on the event's plan
    seen = team_of(c, e)["submissions"]
    assert [(x["full_name"], x["note"], x["tasks_done"]) for x in seen] == [("Sam Team", "All set", 1)]


def test_only_people_with_a_live_role_can_submit():
    c = organizer()
    e, m, outsider = event(c), member(c, "On It"), member(c, "Not On It")
    assigned(c, role(c, e), m)
    guest, stranger = sign_in(m["invite_code"]), sign_in(outsider["invite_code"])
    url = f"/api/my/duties/{e['id']}/submit"
    fails(stranger.post(url, json={}), 404)
    fails(TestClient(app).post(url, json={}), 401)
    aid = ok(guest.get("/api/my/duties"))["events"][0]["duties"][0]["assignment_id"]
    ok(guest.put(f"/api/my/assignments/{aid}", json={"status": "declined"}))
    fails(guest.post(url, json={}), 400, "declined")


def test_a_cancelled_event_cannot_be_submitted():
    c = organizer()
    e, m = event(c), member(c, "Too Late")
    assigned(c, role(c, e), m)
    guest = sign_in(m["invite_code"])
    aid = ok(guest.get("/api/my/duties"))["events"][0]["duties"][0]["assignment_id"]
    ok(guest.put(f"/api/my/assignments/{aid}", json={"status": "confirmed"}))
    ok(c.patch(f"/api/events/{e['id']}", json={"status": "Cancelled"}))
    fails(guest.post(f"/api/my/duties/{e['id']}/submit", json={}), 400, "cancelled")


def test_a_person_with_a_submission_is_archived_not_deleted():
    c = organizer()
    e, m = event(c), member(c, "Has Report")
    r = role(c, e)
    a = assigned(c, r, m)
    guest = sign_in(m["invite_code"])
    aid = ok(guest.get("/api/my/duties"))["events"][0]["duties"][0]["assignment_id"]
    ok(guest.put(f"/api/my/assignments/{aid}", json={"status": "confirmed"}))
    ok(guest.post(f"/api/my/duties/{e['id']}/submit", json={}))
    ok(c.delete(f"/api/assignments/{a['id']}"))  # no role or task is left, but the report still is
    fails(c.delete(f"/api/team/{m['id']}"), 409, "archive")
    assert find_role(team_of(c, e), "Registration")["assignments"] == []
