"""Organization accounts: organizers register a named organization (there is no personal organizer) and sign in on the regular sign-in.

Run from backend/:  python -m pytest tests/test_organization.py -q
"""
import pytest
from fastapi.testclient import TestClient

from app import auth
from test_api import app  # noqa: F401  (test_api sets up the throwaway database)

PASSWORD = "correct horse"


@pytest.fixture(autouse=True)
def fresh_throttle():
    auth._failures.clear()
    yield
    auth._failures.clear()


def register(**body):
    c = TestClient(app)
    base = {"full_name": "Maria Santos", "email": "org-default@example.com", "password": PASSWORD, "role": "organizer"}
    return c, c.post("/api/auth/register", json={**base, **body})


def test_a_company_registers_with_its_name_and_type():
    c, r = register(email="acme@example.com", org_name="Acme Events Co.")
    assert r.status_code == 201, r.text
    assert (r.json()["org_name"], r.json()["org_type"], r.json()["full_name"]) == ("Acme Events Co.", "company", "Maria Santos")
    assert c.get("/api/auth/me").json()["org_name"] == "Acme Events Co."


def test_a_company_needs_a_name():
    _, r = register(email="noname@example.com")
    assert r.status_code == 422
    assert "organization's name" in r.json()["detail"]


def test_there_is_no_personal_organizer():
    # "Just me" is gone: an organizer without an organization name is refused, and a stray org_type can't bring it back.
    _, r = register(email="solo@example.com", full_name="Juan dela Cruz")
    assert r.status_code == 422 and "organization's name" in r.json()["detail"]
    _, r = register(email="solo2@example.com", full_name="Juan dela Cruz", org_type="individual")
    assert r.status_code == 422
    _, r = register(email="solo3@example.com", full_name="Juan dela Cruz", org_name="Dela Cruz Events", org_type="individual")
    assert r.status_code == 201, r.text
    assert (r.json()["org_name"], r.json()["org_type"], r.json()["full_name"]) == ("Dela Cruz Events", "company", "Juan dela Cruz")


def test_attendees_have_no_organization():
    _, r = register(email="guest@example.com", role="attendee", org_name="Ignored Inc", org_type="company")
    assert r.status_code == 201
    assert (r.json()["org_name"], r.json()["org_type"]) == ("", "")


def test_organizations_and_attendees_share_one_sign_in():
    register(email="boardroom@example.com", org_name="Boardroom Ltd")
    register(email="fan@example.com", role="attendee")
    org = TestClient(app).post("/api/auth/login", json={"email": "boardroom@example.com", "password": PASSWORD})
    assert org.status_code == 200 and org.json()["org_name"] == "Boardroom Ltd" and org.json()["role"] == "organizer"
    fan = TestClient(app).post("/api/auth/login", json={"email": "fan@example.com", "password": PASSWORD})
    assert fan.status_code == 200 and fan.json()["role"] == "attendee"
    bad = TestClient(app).post("/api/auth/login", json={"email": "boardroom@example.com", "password": "nope-nope"})
    assert bad.status_code == 401


def test_the_organization_is_the_host_attendees_see():
    c, _ = register(email="host@example.com", org_name="Hosts R Us")
    r = c.post("/api/events", json={"title": "Open House", "starts_at": "2031-05-01T10:00:00", "capacity": 20, "status": "Upcoming"})
    assert r.status_code == 201, r.text
    guest, _ = register(email="visitor@example.com", role="attendee")
    shown = [e for e in guest.get("/api/public/events").json() if e["title"] == "Open House"]
    assert shown and shown[0]["organizer"] == "Hosts R Us"


def test_an_organizer_can_rename_the_organization():
    c, _ = register(email="rename@example.com", org_name="Old Name")
    r = c.put("/api/auth/organization", json={"org_name": "New Name Studio"})
    assert r.status_code == 200, r.text
    assert (r.json()["org_name"], r.json()["org_type"]) == ("New Name Studio", "company")
    guest, _ = register(email="rename-guest@example.com", role="attendee")
    assert guest.put("/api/auth/organization", json={"org_name": "Nope Nope"}).status_code == 403
