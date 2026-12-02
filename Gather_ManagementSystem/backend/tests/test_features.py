"""Accounts, ownership, participant registration, scheduling, attendee management and the AI providers."""
import sqlite3
import subprocess
import sys
import os

import pytest
import requests
from fastapi.testclient import TestClient

from test_api import account, app, client, iso, mk, HERE  # shares the throw-away database
from app import llm

GEMINI = "http://127.0.0.1:9100/v1beta"


def person(c, event, email, name="Pat Lee"):
    r = c.post("/api/attendees", json={"event_id": event["id"], "full_name": name, "email": email})
    assert r.status_code == 201, r.text
    return r.json()


# ---------- accounts ----------

def test_everything_needs_sign_in():
    anon = TestClient(app)
    for path in ("/api/dashboard", "/api/events", "/api/attendees", "/api/public/events", "/api/ai/status", "/api/auth/me"):
        assert anon.get(path).status_code == 401, path
    assert anon.post("/api/ai/chat", json={"messages": [{"role": "user", "content": "hi"}]}).status_code == 401


def test_register_login_logout():
    c = account("attendee", "sam@example.com", "Sam Uy")
    assert c.get("/api/auth/me").json()["role"] == "attendee"
    cookie = c.cookies.get("gather_session")
    assert c.post("/api/auth/logout").status_code == 200
    stolen = TestClient(app, cookies={"gather_session": cookie})
    assert stolen.get("/api/auth/me").status_code == 401, "signing out must end the session on the server"
    assert c.post("/api/auth/login", json={"email": "SAM@example.com", "password": "correct horse"}).status_code == 200
    assert c.get("/api/auth/me").status_code == 200


def test_bad_accounts_are_rejected():
    c = TestClient(app)
    base = {"full_name": "Short Pw", "email": "short@example.com", "password": "1234567", "role": "attendee"}
    assert c.post("/api/auth/register", json=base).status_code == 422
    assert c.post("/api/auth/register", json={**base, "email": "main@example.com", "password": "long enough"}).status_code == 409
    assert c.post("/api/auth/register", json={**base, "password": "long enough", "role": "admin"}).status_code == 422
    assert "password" not in str(c.get("/api/auth/options").json())


def test_wrong_password_is_limited():
    account("attendee", "lock@example.com", "Lock Test")
    c = TestClient(app)
    codes = [c.post("/api/auth/login", json={"email": "lock@example.com", "password": "nope nope"}).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]


def test_organizer_code(monkeypatch):
    monkeypatch.setenv("ORGANIZER_SIGNUP_CODE", "s3cret")
    c = TestClient(app)
    body = {"full_name": "New Org", "email": "neworg@example.com", "password": "long enough", "role": "organizer",
            "org_name": "New Org Events"}
    assert c.post("/api/auth/register", json=body).status_code == 403
    assert c.post("/api/auth/register", json={**body, "organizer_code": "s3cret"}).status_code == 201


def test_organizers_cannot_touch_each_others_data():
    mine = mk("Private Gala")
    a = person(client, mine, "guest@example.com")
    s = client.post(f"/api/events/{mine['id']}/sessions", json={"title": "Opening", "starts_at": mine["starts_at"],
                                                              "ends_at": iso(days=3, hours=1)}).json()
    other = account("organizer", "rival@example.com", "Rival Org")
    assert other.get("/api/events").json() == [] and other.get("/api/attendees").json() == []
    assert other.get(f"/api/attendees?event_id={mine['id']}").json() == []
    e = mine["id"]
    for method, path, body in [
        ("get", f"/api/events/{e}", None), ("delete", f"/api/events/{e}", None), ("patch", f"/api/events/{e}", {"title": "Hijack"}),
        ("get", f"/api/events/{e}/sessions", None), ("delete", f"/api/sessions/{s['id']}", None),
        ("patch", f"/api/attendees/{a['id']}/attendance", None), ("delete", f"/api/attendees/{a['id']}", None),
        ("put", f"/api/attendees/{a['id']}", {"full_name": "Xx", "email": "x@example.com"}),
        ("post", f"/api/events/{e}/check-in", {"code": a["ticket_code"]}),
        ("post", "/api/attendees", {"event_id": e, "full_name": "Intruder", "email": "i@example.com"}),
        ("post", "/api/ai/actions/execute", {"type": "update_event", "payload": {"event_id": e, "title": "Hijack"}}),
        ("post", "/api/ai/actions/execute", {"type": "set_check_in", "payload": {"attendee_id": a["id"], "checked_in": True}}),
    ]:
        r = other.request(method.upper(), path, json=body)
        assert r.status_code == 404, (method, path, r.status_code, r.text)
    assert client.get(f"/api/events/{e}").json()["title"] == "Private Gala"


def test_attendee_accounts_cannot_use_organizer_tools():
    p = account("attendee", "nosy@example.com", "Nosy One")
    assert p.get("/api/events").status_code == 403
    assert p.get("/api/attendees").status_code == 403
    assert p.post("/api/ai/chat", json={"messages": [{"role": "user", "content": "hi"}]}).status_code == 403
    assert client.get("/api/my/registrations").status_code == 403


# ---------- participant registration ----------

def test_self_registration_waitlist_and_cancel():
    e = mk("Pottery Night", capacity=1)
    draft = mk("Secret Draft", status="Draft")
    one = account("attendee", "one@example.com", "First Person")
    two = account("attendee", "two@example.com", "Second Person")
    listed = {x["title"]: x for x in one.get("/api/public/events").json()}
    assert "Pottery Night" in listed and "Secret Draft" not in listed
    assert "attendees" not in listed["Pottery Night"] and "one@example.com" not in str(listed)
    assert one.post(f"/api/public/events/{draft['id']}/register", json={}).status_code == 404

    first = one.post(f"/api/public/events/{e['id']}/register", json={"phone": "0917"}).json()
    assert first["status"] == "confirmed" and len(first["ticket_code"]) == 8
    assert one.post(f"/api/public/events/{e['id']}/register", json={}).status_code == 409
    second = two.post(f"/api/public/events/{e['id']}/register", json={}).json()
    assert second["status"] == "waitlisted"
    assert two.get("/api/my/registrations").json()[0]["waitlist_position"] == 1
    assert two.delete(f"/api/my/registrations/{first['id']}").status_code == 404, "not your ticket"

    assert one.delete(f"/api/my/registrations/{first['id']}").status_code == 200
    assert two.get("/api/my/registrations").json()[0]["status"] == "confirmed", "waitlist moves up"


def test_registration_closes_when_event_starts_or_is_cancelled():
    p = account("attendee", "late@example.com", "Late Comer")
    started = mk("Already Started", starts_at=iso(hours=-1))
    off = mk("Called Off", status="Cancelled")
    for e in (started, off):
        assert p.post(f"/api/public/events/{e['id']}/register", json={}).status_code == 400


# ---------- attendee management ----------

def test_capacity_increase_promotes_in_order():
    e = mk("Tiny", capacity=1)
    people = [person(client, e, f"t{i}@example.com", f"Tiny {i}") for i in range(3)]
    assert [x["status"] for x in people] == ["confirmed", "waitlisted", "waitlisted"]
    r = client.patch(f"/api/events/{e['id']}", json={"capacity": 2}).json()
    assert r["registered"] == 2 and r["waitlisted"] == 1
    status = {a["email"]: a["status"] for a in client.get(f"/api/attendees?event_id={e['id']}").json()}
    assert status["t1@example.com"] == "confirmed" and status["t2@example.com"] == "waitlisted"


def test_ticket_code_check_in_and_edit():
    e = mk("Gate", capacity=1)
    a = person(client, e, "gate@example.com")
    w = person(client, e, "wait@example.com")
    url = f"/api/events/{e['id']}/check-in"
    spaced = a["ticket_code"][:4].lower() + "-" + a["ticket_code"][4:].lower()
    assert client.post(url, json={"code": spaced}).json()["checked_in"] is True
    assert client.post(url, json={"code": a["ticket_code"]}).status_code == 409
    assert client.post(url, json={"code": w["ticket_code"]}).status_code == 400
    assert client.post(url, json={"code": "ZZZZZZZZ"}).status_code == 404
    edit = {"full_name": "Renamed", "email": "gate@example.com", "phone": "123", "notes": "Vegetarian"}
    assert client.put(f"/api/attendees/{a['id']}", json=edit).json()["notes"] == "Vegetarian"
    assert client.put(f"/api/attendees/{a['id']}", json={**edit, "email": "wait@example.com"}).status_code == 409


# ---------- scheduling ----------

def test_agenda_rules_and_rescheduling():
    e = mk("Summit", starts_at="2031-03-01T01:00:00Z", ends_at="2031-03-01T09:00:00Z")
    url = f"/api/events/{e['id']}/sessions"
    slot = lambda a, b, **kw: {"title": "Talk", "starts_at": f"2031-03-01T{a}:00Z", "ends_at": f"2031-03-01T{b}:00Z", **kw}
    first = client.post(url, json=slot("02:00", "03:00", room="Blue", speaker="Mia"))
    assert first.status_code == 201
    assert client.post(url, json=slot("02:30", "03:30", room="blue")).status_code == 409
    assert client.post(url, json=slot("02:30", "03:30", room="Red", speaker="mia")).status_code == 409
    assert client.post(url, json=slot("03:00", "04:00", room="Blue")).status_code == 201, "back to back is fine"
    assert client.post(url, json=slot("00:00", "01:00")).status_code == 400
    assert client.post(url, json=slot("08:30", "09:30")).status_code == 400
    assert client.post(url, json=slot("05:00", "04:00")).status_code == 422
    assert client.put(f"/api/sessions/{first.json()['id']}", json=slot("02:00", "02:45", room="Blue")).status_code == 200
    # too short for the agenda
    assert client.patch(f"/api/events/{e['id']}", json={"ends_at": "2031-03-01T03:00:00Z"}).status_code == 400
    # moving the event moves the agenda with it
    moved = client.patch(f"/api/events/{e['id']}", json={"starts_at": "2031-03-02T01:00:00Z", "ends_at": "2031-03-02T09:00:00Z"})
    assert moved.status_code == 200, moved.text
    assert client.get(url).json()[0]["starts_at"] == "2031-03-02T02:00:00Z"
    # starting earlier only (a longer event) leaves sessions where they are
    assert client.patch(f"/api/events/{e['id']}", json={"starts_at": "2031-03-02T00:00:00Z"}).status_code == 200
    assert client.get(url).json()[0]["starts_at"] == "2031-03-02T02:00:00Z"
    # starting after the first session is refused
    assert client.patch(f"/api/events/{e['id']}", json={"starts_at": "2031-03-02T04:00:00Z"}).status_code == 400
    assert client.delete(f"/api/events/{e['id']}").status_code == 200


# ---------- upgrading an existing database ----------

def test_old_database_is_upgraded_without_losing_data(tmp_path):
    db = tmp_path / "old.db"
    c = sqlite3.connect(db)
    c.executescript("""
      CREATE TABLE events (id INTEGER PRIMARY KEY, title VARCHAR(180) NOT NULL, category VARCHAR(80) NOT NULL,
        description TEXT NOT NULL, venue VARCHAR(180) NOT NULL, starts_at DATETIME NOT NULL, ends_at DATETIME,
        capacity INTEGER NOT NULL, status VARCHAR(30) NOT NULL, created_at DATETIME NOT NULL);
      CREATE TABLE attendees (id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL REFERENCES events(id),
        full_name VARCHAR(160) NOT NULL, email VARCHAR(180) NOT NULL, registered_at DATETIME NOT NULL, checked_in BOOLEAN NOT NULL);
      INSERT INTO events VALUES (1,'Old Event','General','d','Hall','2031-01-01 10:00:00',NULL,10,'Upcoming','2026-01-01 00:00:00');
      INSERT INTO attendees VALUES (1,1,'Old Guest','old@example.com','2026-01-02 00:00:00',1);
    """)
    c.commit(); c.close()
    script = """
from fastapi.testclient import TestClient
from app.main import app
from app.database import init_db
init_db()  # running twice is safe
c = TestClient(app)
c.post('/api/auth/register', json={'full_name':'First Org','email':'f@example.com','password':'long enough','role':'organizer','org_name':'First Org Events'})
assert [e['title'] for e in c.get('/api/events').json()] == ['Old Event']
a = c.get('/api/attendees').json()[0]
assert a['status'] == 'confirmed' and len(a['ticket_code']) == 8 and a['checked_in']
d = TestClient(app)
d.post('/api/auth/register', json={'full_name':'Second Org','email':'s@example.com','password':'long enough','role':'organizer','org_name':'Second Org Events'})
assert d.get('/api/events').json() == []
"""
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db}"}
    r = subprocess.run([sys.executable, "-c", script], cwd=HERE.parent, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


# ---------- AI providers ----------

@pytest.fixture
def gemini(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "AQ.test-gemini-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.openai.com/v1")  # what the old .env contained
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4.1-mini")
    monkeypatch.setenv("GEMINI_BASE_URL", GEMINI)
    requests.delete("http://127.0.0.1:9100/log")


def chat(text):
    return client.post("/api/ai/chat", json={"messages": [{"role": "user", "content": text}], "timezone": "Asia/Manila"})


@pytest.mark.parametrize("key,base,provider", [
    ("AQ.abc", "https://api.openai.com/v1", "gemini"),
    ("AIzaSyabc", "", "gemini"),
    ('  "AQ.abc"  ', "", "gemini"),
    ("sk-proj-abc", "", "openai"),
    ("sk-proj-abc", "https://generativelanguage.googleapis.com/v1beta/openai/", "openai"),
    ("gsk_abc", "https://api.groq.com/openai/v1", "openai"),
])
def test_provider_is_chosen_from_the_key(monkeypatch, key, base, provider):
    monkeypatch.setenv("OPENAI_API_KEY", key)
    monkeypatch.setenv("OPENAI_BASE_URL", base)
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4.1-mini")
    s = llm.settings()
    assert s.provider == provider
    if provider == "gemini":
        assert s.model == llm.GEMINI_MODEL and s.base_url == llm.GEMINI_URL and not s.key.startswith('"')
    if "googleapis" in base:
        assert s.base_url is None


def test_gemini_chat_uses_tools_and_returns_signatures(gemini):
    mk("Gemini Meetup")
    r = chat("What problems need attention?")
    assert r.status_code == 200, r.text
    assert r.json()["reply"].startswith("FROM_TOOL") and "problems" in r.json()["reply"]
    log = requests.get("http://127.0.0.1:9100/log").json()
    assert log[0]["key"] == "AQ.test-gemini-key" and log[0]["model"] == llm.GEMINI_MODEL and not log[0]["key_in_url"]
    assert log[-1]["signature_returned"], "thoughtSignature must be sent back with the tool result"


def test_gemini_proposal_and_description(gemini):
    r = chat("Create a launch party").json()
    assert r["actions"][0]["type"] == "create_event"
    d = client.post("/api/ai/event-description", json={"title": "Clay Workshop"})
    assert d.status_code == 200 and "hands-on" in d.json()["description"]
    assert client.post("/api/ai/test").json()["message"].startswith("Connected to Google Gemini")


@pytest.mark.parametrize("key,status,words", [
    ("AQ.bad-key", 502, "rejected the API key"),
    ("AQ.quota-key", 429, "quota"),
    ("AQ.nomodel-key", 502, "wasn't found"),
])
def test_gemini_errors_are_explained_without_leaking_the_key(gemini, monkeypatch, key, status, words):
    monkeypatch.setenv("OPENAI_API_KEY", key)
    r = chat("hi")
    assert r.status_code == status and words in r.json()["detail"], r.text
    assert key not in r.json()["detail"]


def test_agenda_proposal_needs_confirmation():
    e = mk("Agenda AI", starts_at="2031-05-01T01:00:00Z", ends_at="2031-05-01T09:00:00Z")
    payload = {"event_id": e["id"], "title": "Keynote", "starts_at": "2031-05-01T02:00:00Z", "ends_at": "2031-05-01T03:00:00Z"}
    r = client.post("/api/ai/actions/execute", json={"type": "add_session", "payload": payload})
    assert r.status_code == 200 and client.get(f"/api/events/{e['id']}/sessions").json()[0]["title"] == "Keynote"


def test_long_chats_keep_working():
    msgs = [{"role": "user" if i % 2 == 0 else "assistant", "content": "x" * 6000} for i in range(60)] + [{"role": "user", "content": "hi"}]
    assert client.post("/api/ai/chat", json={"messages": msgs}).status_code == 200
