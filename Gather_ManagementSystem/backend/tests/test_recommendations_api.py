"""Event recommendations through the API: who may ask, what comes back, and that the AI can't break it.

The scoring rules themselves are tested in test_recommend.py; these tests check the database wiring.
Each test uses its own categories and dates, because the test database is shared between test files.
"""
import subprocess
import sys
import time

import pytest
import requests
from fastapi.testclient import TestClient

from test_api import HERE, account, app, client, iso, mk
from app import llm, models, recommend_ai
from app import recommendations as service
from app.database import SessionLocal


def join(c, event):
    r = c.post(f"/api/public/events/{event['id']}/register", json={})
    assert r.status_code == 201, r.text
    return r.json()


def everything(c, **kw):
    """The whole ranked list (the web route stops at 12)."""
    uid = c.get("/api/auth/me").json()["id"]
    with SessionLocal() as db:
        return service.recommendations(db, db.get(models.User, uid), limit=1000, **kw).items


@pytest.fixture
def fake_ai():
    """The fake AI server on port 9100: reuse the one the other test files started, or start it (so this file runs alone too)."""
    def up():
        try:
            requests.get("http://127.0.0.1:9100/log", timeout=0.3)
            return True
        except Exception:
            return False
    proc = None
    if not up():
        proc = subprocess.Popen([sys.executable, str(HERE / "fake_llm.py"), "9100"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            if up():
                break
            time.sleep(0.1)
    yield
    if proc:
        proc.terminate()


@pytest.fixture(autouse=True)
def fresh_ai_cache():
    recommend_ai.clear_cache()
    yield
    recommend_ai.clear_cache()


# ---------------------------------------------------------------- access and input

def test_only_signed_in_attendees_may_ask():
    assert TestClient(app).get("/api/my/recommendations").status_code == 401
    assert client.get("/api/my/recommendations").status_code == 403          # an organizer account


@pytest.mark.parametrize("query", ["limit=0", "limit=13", "limit=abc"])
def test_a_bad_limit_is_a_readable_422(query):
    c = account("attendee", f"reco-limit-{query.replace('=', '-')}@example.com", "Limit Test")
    r = c.get(f"/api/my/recommendations?{query}")
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)


def test_junk_in_exclude_is_ignored_not_an_error():
    c = account("attendee", "reco-junk@example.com", "Junk Test")
    assert c.get("/api/my/recommendations?exclude=abc,,12x,99999999999,-3").status_code == 200


# ---------------------------------------------------------------- what comes back

def test_a_new_attendee_gets_a_popular_list_and_no_one_elses_details():
    mk("Anything Open", category="Zq Anything", starts_at=iso(days=9))
    c = account("attendee", "reco-new@example.com", "Nina Newcomer")
    body = c.get("/api/my/recommendations").json()
    assert body["cold_start"] is True and body["items"]
    assert {i["match"] for i in body["items"]} == {"popular"}
    assert all(i["reason"] and i["source"] == "rules" for i in body["items"])
    assert "attendees" not in body["items"][0]["event"]          # the public view: never the guest list


def test_picks_follow_what_the_person_has_joined_and_skip_what_they_already_hold():
    joined = mk("Jazz Night One", category="Zq Jazz", capacity=10, starts_at=iso(days=20))
    jazz = mk("Jazz Night Two", category="Zq Jazz", capacity=10, starts_at=iso(days=22))
    mk("Pottery Day", category="Zq Pottery", capacity=10, starts_at=iso(days=22))
    c = account("attendee", "reco-taste@example.com", "Taste Test")
    join(c, joined)
    body = c.get("/api/my/recommendations?limit=12").json()
    got = [i["event"]["id"] for i in body["items"]]
    assert joined["id"] not in got
    assert got[0] == jazz["id"] and not body["cold_start"]
    assert any("Zq Jazz" in reason for reason in body["items"][0]["reasons"])


def test_not_interested_removes_an_event():
    c = account("attendee", "reco-hide@example.com", "Hide Test")
    first = c.get("/api/my/recommendations").json()["items"][0]["event"]["id"]
    again = [i["event"]["id"] for i in c.get(f"/api/my/recommendations?exclude={first}&limit=12").json()["items"]]
    assert first not in again


def test_an_overlapping_event_is_flagged_and_a_clear_one_is_not():
    booked = mk("Booked Morning", category="Zq Clash", capacity=10, starts_at=iso(days=30), ends_at=iso(days=30, hours=2))
    clash = mk("Clashing Talk", category="Zq Clash", capacity=10, starts_at=iso(days=30, hours=1), ends_at=iso(days=30, hours=3))
    clear = mk("Clear Evening", category="Zq Clash", capacity=10, starts_at=iso(days=31), ends_at=iso(days=31, hours=2))
    c = account("attendee", "reco-clash@example.com", "Clash Test")
    join(c, booked)
    items = {i.event.id: i for i in everything(c)}
    assert items[clash["id"]].warning and "Booked Morning" in items[clash["id"]].warning
    assert items[clear["id"]].warning is None
    assert items[clear["id"]].score > items[clash["id"]].score


def test_people_who_joined_the_same_events_lift_an_event_without_being_named():
    shared = mk("Peer Shared", category="Zq PeerA", capacity=10, starts_at=iso(days=40))
    target = mk("Peer Target", category="Zq PeerB", capacity=10, starts_at=iso(days=41))
    me = account("attendee", "reco-me@example.com", "Me Myself")
    join(me, shared)
    for n, name in enumerate(("Pia Peer", "Quin Peer")):
        other = account("attendee", f"reco-peer{n}@example.com", name)
        join(other, shared)
        join(other, target)
    items = {i.event.id: i for i in everything(me)}
    assert "2 people who joined events you did are going." in items[target["id"]].reasons
    text = " ".join(str(i.model_dump(mode="json")) for i in items.values())
    assert "Pia Peer" not in text and "Quin Peer" not in text and "reco-peer" not in text


# ---------------------------------------------------------------- the AI step

def test_the_ai_can_reorder_and_explain(fake_ai):
    for n in range(6):
        mk(f"AI Pool {n}", category="Zq AiPool", capacity=10, starts_at=iso(days=50 + n))
    c = account("attendee", "reco-ai@example.com", "Ai Test")
    plain = c.get("/api/my/recommendations?limit=3").json()
    assert plain["ai_available"] is True and plain["ai_used"] is False
    smart = c.get("/api/my/recommendations?limit=3&ai=true").json()
    assert smart["ai_used"] is True
    assert smart["items"][0]["source"] == "ai" and smart["items"][0]["reason"].startswith("FAKE pick: ")
    assert [i["event"]["id"] for i in smart["items"]] != [i["event"]["id"] for i in plain["items"]]
    assert all(i["reasons"] for i in smart["items"])             # the facts are still there beside the AI's sentence


def test_a_broken_ai_never_breaks_the_page_or_leaks_its_error(monkeypatch):
    def down(*args, **kwargs):
        raise llm.AIError(502, "provider exploded, key sk-secret-123")
    monkeypatch.setattr(llm, "start", down)
    c = account("attendee", "reco-down@example.com", "Down Test")
    r = c.get("/api/my/recommendations?ai=true")
    assert r.status_code == 200
    assert r.json()["ai_used"] is False and r.json()["items"]
    assert "secret" not in r.text and "exploded" not in r.text


def test_without_an_ai_key_the_list_still_works(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY")
    monkeypatch.delenv("OPENAI_BASE_URL")
    c = account("attendee", "reco-nokey@example.com", "No Key")
    r = c.get("/api/my/recommendations?ai=true")
    assert r.status_code == 200
    assert r.json()["ai_available"] is False and r.json()["ai_used"] is False and r.json()["items"]
