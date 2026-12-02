"""Backend tests. Run from backend/:  python -m pytest tests -q

Uses a throw-away SQLite file and a fake OpenAI-compatible server, so no API key or internet is needed.
"""
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import requests

HERE = Path(__file__).parent
DB = Path(tempfile.mkdtemp()) / "test.db"
os.environ["GATHER_ENV_FILE"] = ""  # never read your real backend/.env during tests
for _var in ("AI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "AI_PROVIDER", "GEMINI_MODEL", "GEMINI_BASE_URL", "ORGANIZER_SIGNUP_CODE"):
    os.environ.pop(_var, None)
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
os.environ["DATABASE_URL"] = f"sqlite:///{DB}"
os.environ["OPENAI_API_KEY"] = "test-key"
os.environ["OPENAI_BASE_URL"] = "http://127.0.0.1:9100/v1"
os.environ["OPENAI_MODEL"] = "fake"

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app import insights, models  # noqa: E402
from app.database import SessionLocal  # noqa: E402

client = TestClient(app)  # signed in as the main organizer


def account(role="organizer", email="boss@example.com", name="Boss Reyes"):
    c = TestClient(app)
    body = {"full_name": name, "email": email, "password": "correct horse", "role": role}
    if role == "organizer":
        body["org_name"] = f"{name} Events"
    r = c.post("/api/auth/register", json=body)
    assert r.status_code == 201, r.text
    return c


_r = client.post("/api/auth/register", json={"full_name": "Main Organizer", "email": "main@example.com",
                                               "password": "correct horse", "role": "organizer",
                                               "org_name": "Main Organizer Events"})
assert _r.status_code == 201, _r.text


@pytest.fixture(scope="session", autouse=True)
def fake_llm():
    proc = subprocess.Popen([sys.executable, str(HERE / "fake_llm.py"), "9100"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            requests.get("http://127.0.0.1:9100/log", timeout=0.2)
            break
        except Exception:
            time.sleep(0.1)
    yield
    proc.terminate()


def iso(days=0, hours=0):
    return (datetime.now(timezone.utc) + timedelta(days=days, hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def mk(title="Workshop", **kw):
    body = {"title": title, "starts_at": iso(days=3), "capacity": 2, "venue": "Hall A", "description": "d", **kw}
    r = client.post("/api/events", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def backdate(event, starts_at, ends_at=None):
    """The API refuses past dates, so a test that needs an old event moves it in the database."""
    with SessionLocal() as db:
        row = db.get(models.Event, event["id"])
        row.starts_at, row.ends_at = starts_at, ends_at
        db.commit()


def test_new_events_cannot_start_in_the_past():
    body = {"title": "Too late", "starts_at": iso(days=-2), "capacity": 5}
    r = client.post("/api/events", json=body)
    assert r.status_code == 422 and "past date" in r.json()["detail"]


def test_today_follows_the_organizers_time_zone():
    zone = ZoneInfo("Asia/Manila")
    midnight = datetime.now(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    post = lambda when: client.post("/api/events", headers={"X-Timezone": "Asia/Manila"},
                                    json={"title": "Edge of today", "starts_at": when.isoformat(), "capacity": 5})
    assert post(midnight).status_code == 201
    assert post(midnight - timedelta(minutes=1)).status_code == 422


def test_dates_cannot_be_moved_into_the_past_but_old_events_stay_editable():
    e = mk("Reschedule me")
    assert client.patch(f"/api/events/{e['id']}", json={"starts_at": iso(days=-3)}).status_code == 422
    backdate(e, datetime(2020, 1, 1, 10, 0, 30), datetime(2020, 1, 1, 12))
    url = f"/api/events/{e['id']}"
    assert client.patch(url, json={"status": "Completed"}).status_code == 200
    # The edit form sends every field back, with times cut to the minute.
    full = {"title": "Renamed", "starts_at": "2020-01-01T10:00:00Z", "ends_at": "2020-01-01T12:00:00Z", "capacity": 2}
    assert client.put(url, json=full).status_code == 200
    assert client.put(url, json={**full, "ends_at": "2020-01-02T12:00:00Z"}).status_code == 422
    assert client.put(url, json={**full, "starts_at": iso(days=5), "ends_at": None}).status_code == 200


def test_assistant_action_cannot_create_a_past_event():
    r = client.post("/api/ai/actions/execute", json={"type": "create_event",
                    "payload": {"title": "Yesterday party", "starts_at": "2020-05-01T10:00:00Z"}})
    assert r.status_code == 422 and "past date" in r.json()["detail"]


def test_times_round_trip_with_zone_marker():
    e = mk(starts_at="2030-12-05T01:00:00.000Z")
    assert e["starts_at"] == "2030-12-05T01:00:00Z"
    # an offset is converted to UTC, not silently dropped
    e2 = mk("Offset", starts_at="2030-12-05T09:00:00+08:00")
    assert e2["starts_at"] == "2030-12-05T01:00:00Z"


def test_end_before_start_is_a_readable_error():
    r = client.post("/api/events", json={"title": "Bad", "starts_at": iso(days=2), "ends_at": iso(days=1)})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str) and "end time" in r.json()["detail"]


def test_registration_rules():
    e = mk("Small", capacity=2)
    ok = client.post("/api/attendees", json={"event_id": e["id"], "full_name": "Ana Cruz", "email": "Ana@Example.com"})
    assert ok.status_code == 201 and ok.json()["email"] == "ana@example.com"
    assert client.post("/api/attendees", json={"event_id": e["id"], "full_name": "Ana C", "email": "ANA@example.com"}).status_code == 409
    assert client.post("/api/attendees", json={"event_id": e["id"], "full_name": "Bad Mail", "email": "nope"}).status_code == 422
    assert client.post("/api/attendees", json={"event_id": e["id"], "full_name": "Ben Reyes", "email": "ben@example.com"}).status_code == 201
    full = client.post("/api/attendees", json={"event_id": e["id"], "full_name": "Cy Lim", "email": "cy@example.com"})
    assert full.status_code == 201 and full.json()["status"] == "waitlisted"
    # cannot shrink below current registrations
    r = client.patch(f"/api/events/{e['id']}", json={"capacity": 1})
    assert r.status_code == 400
    now = client.get(f"/api/events/{e['id']}").json()
    assert now["registered"] == 2 and now["waitlisted"] == 1


def test_check_in_toggle_and_delete_attendee():
    e = mk("Door")
    a = client.post("/api/attendees", json={"event_id": e["id"], "full_name": "Dee Tan", "email": "dee@example.com"}).json()
    assert client.patch(f"/api/attendees/{a['id']}/attendance").json()["checked_in"] is True
    assert client.patch(f"/api/attendees/{a['id']}/attendance?checked_in=false").json()["checked_in"] is False
    assert client.delete(f"/api/attendees/{a['id']}").status_code == 200
    assert client.delete(f"/api/attendees/{a['id']}").status_code == 404


def test_patch_changes_only_sent_fields_and_can_clear_end():
    e = mk("Patch me", ends_at=iso(days=3, hours=2))
    r = client.patch(f"/api/events/{e['id']}", json={"status": "Published"}).json()
    assert r["status"] == "Published" and r["title"] == "Patch me" and r["ends_at"]
    assert client.patch(f"/api/events/{e['id']}", json={"ends_at": None}).json()["ends_at"] is None


def test_dashboard_only_lists_upcoming_and_flags_problems():
    backdate(mk("Ancient", status="Published"), datetime(2020, 1, 1, 10))
    d = client.get("/api/dashboard").json()
    assert "Ancient" not in [e["title"] for e in d["events"]]
    assert any(i["kind"] == "ended_open" and i["fix"]["status"] == "Completed" for i in d["insights"])


def test_insight_rules_unit():
    now = datetime(2030, 1, 1, 12, 0)
    base = dict(venue="Hall", description="d", status="Published", ends_at=None, capacity=10, registered=0, checked_in=0, category="x")
    ev = [dict(base, id=1, title="A", starts_at=now + timedelta(days=2)),
          dict(base, id=2, title="B", starts_at=now + timedelta(days=2, hours=1), venue=" hall "),
          dict(base, id=3, title="C", starts_at=now + timedelta(days=30), venue="", description="", registered=10)]
    kinds = {i["kind"] for i in insights.compute_insights(ev, now)}
    assert {"double_booking", "low_signups", "full"} <= kinds
    assert "missing_details" not in kinds  # 30 days out is not urgent yet


def test_assistant_reads_real_data():
    mk("Zebra Summit")
    r = client.post("/api/ai/chat", json={"messages": [{"role": "user", "content": "What problems need attention?"}]})
    assert r.status_code == 200, r.text
    assert r.json()["reply"].startswith("FROM_TOOL") and "problems" in r.json()["reply"]
    log = requests.get("http://127.0.0.1:9100/log").json()
    assert "only help with this app" in log[-1]["system"] and log[-1]["has_tools"]


def test_assistant_proposes_then_user_confirms():
    r = client.post("/api/ai/chat", json={"messages": [{"role": "user", "content": "Create a launch party"}], "timezone": "Asia/Manila"}).json()
    assert len(r["actions"]) == 1 and "Launch Party" in r["actions"][0]["summary"]
    assert not any(e["title"] == "Launch Party" for e in client.get("/api/events").json()), "proposal must not write"
    done = client.post("/api/ai/actions/execute", json={"type": r["actions"][0]["type"], "payload": r["actions"][0]["payload"]})
    assert done.status_code == 200
    made = next(e for e in client.get("/api/events").json() if e["title"] == "Launch Party")
    assert made["starts_at"] == "2030-05-01T10:00:00Z"  # 18:00 Manila time


def test_assistant_tool_errors_are_returned_not_raised():
    r = client.post("/api/ai/chat", json={"messages": [{"role": "user", "content": "bad update"}]})
    assert r.status_code == 200 and "not found" in r.json()["reply"].lower() and r.json()["actions"] == []


def test_description_uses_ai():
    r = client.post("/api/ai/event-description", json={"title": "Clay Workshop", "category": "Workshop"})
    assert r.status_code == 200 and "hands-on" in r.json()["description"]


def test_ai_not_configured_says_so(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "")
    r = client.post("/api/ai/chat", json={"messages": [{"role": "user", "content": "hi"}]})
    assert r.status_code == 503 and "OPENAI_API_KEY" in r.json()["detail"]
    assert client.get("/api/ai/status").json()["enabled"] is False


def test_unreachable_provider_is_a_clear_error(monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:9/v1")
    r = client.post("/api/ai/chat", json={"messages": [{"role": "user", "content": "hi"}]})
    assert r.status_code == 502 and "reach" in r.json()["detail"]
