"""A new event is visible to attendees straight away (unless it is a draft or already started)."""
from test_api import account, client, iso, mk  # shares the throw-away database


def titles(c):
    r = c.get("/api/public/events")
    assert r.status_code == 200, r.text
    return [e["title"] for e in r.json()]


def test_new_event_shows_up_for_attendees_immediately():
    viewer = account("attendee", "pub-viewer@example.com", "Pub Viewer")
    before = titles(viewer)
    mk("Brand New Public Event")
    after = titles(viewer)
    assert "Brand New Public Event" in after and len(after) == len(before) + 1


def test_drafts_and_started_events_stay_hidden():
    viewer = account("attendee", "pub-viewer2@example.com", "Pub Viewer Two")
    mk("Hidden Draft", status="Draft")
    r = client.post("/api/events", json={"title": "Already Started", "starts_at": iso(hours=-1), "status": "Upcoming"})
    assert r.status_code == 201
    seen = titles(viewer)
    assert "Hidden Draft" not in seen and "Already Started" not in seen
    # publishing the draft makes it appear
    draft = next(e for e in client.get("/api/events").json() if e["title"] == "Hidden Draft")
    assert client.patch(f"/api/events/{draft['id']}", json={"status": "Published"}).status_code == 200
    assert "Hidden Draft" in titles(viewer)
