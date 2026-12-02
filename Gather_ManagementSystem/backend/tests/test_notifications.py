"""The notification system through the real API: who is told what, and who can read it."""
from fastapi.testclient import TestClient

from test_api import account, app, client, iso, mk  # shares the throw-away database


def inbox(c, event=None):
    r = c.get("/api/notifications")
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    return [n for n in items if event is None or n["event_id"] == event["id"]]


def kinds(c, event):
    """Oldest first."""
    return [n["kind"] for n in reversed(inbox(c, event))]


def join(c, event):
    r = c.post(f"/api/public/events/{event['id']}/register", json={})
    assert r.status_code == 201, r.text
    return r.json()


def attendee(slug, name):
    return account("attendee", f"n-{slug}@example.com", name)


def test_sign_up_waitlist_cancel_and_promotion():
    e = mk("Notify Queue", capacity=1)
    first, second = attendee("q1", "Queue One"), attendee("q2", "Queue Two")
    ticket = join(first, e)
    join(second, e)
    assert kinds(first, e) == ["registration"]
    assert kinds(second, e) == ["waitlist"]
    assert kinds(client, e) == ["registration", "event_full", "waitlist"]

    assert first.delete(f"/api/my/registrations/{ticket['id']}").status_code == 200
    assert kinds(first, e) == ["registration"], "no notice for your own cancellation"
    assert kinds(second, e) == ["waitlist", "waitlist_promoted"]
    assert kinds(client, e)[-2:] == ["registration_cancelled", "waitlist_promoted"]


def test_removal_by_organizer():
    e = mk("Notify Removal")
    p = attendee("rm", "Removed Person")
    ticket = join(p, e)
    assert client.delete(f"/api/attendees/{ticket['id']}").status_code == 200
    assert kinds(p, e) == ["registration", "registration_removed"]


def test_event_edits_notify_only_for_changes_that_matter():
    e = mk("Notify Edits", capacity=5)
    p = attendee("ed", "Edit Watcher")
    join(p, e)
    url = f"/api/events/{e['id']}"
    assert client.patch(url, json={"description": "new text", "capacity": 6}).status_code == 200
    assert kinds(p, e) == ["registration"]
    assert client.patch(url, json={"venue": "Hall Z"}).status_code == 200
    assert "Hall Z" in inbox(p, e)[0]["body"]
    assert client.patch(url, json={"status": "Cancelled"}).status_code == 200
    assert kinds(p, e) == ["registration", "event_updated", "event_cancelled"]


def test_deleted_event_notice_survives_and_is_unlinked():
    e = mk("Notify Delete")
    p = attendee("del", "Delete Watcher")
    join(p, e)
    assert client.delete(f"/api/events/{e['id']}").status_code == 200
    items = [n for n in inbox(p) if "Notify Delete" in n["title"]]
    assert [n["kind"] for n in items] == ["event_cancelled", "registration"]
    assert all(n["event_id"] is None for n in items)


def test_agenda_edits_collapse_into_one_unread_notice():
    e = mk("Notify Agenda", starts_at="2032-01-01T01:00:00Z", ends_at="2032-01-01T09:00:00Z")
    p = attendee("ag", "Agenda Watcher")
    join(p, e)
    slot = lambda hour: {"title": f"Talk {hour}", "starts_at": f"2032-01-01T0{hour}:00:00Z",
                         "ends_at": f"2032-01-01T0{hour}:30:00Z"}
    url = f"/api/events/{e['id']}/sessions"
    one = client.post(url, json=slot(2)).json()
    client.post(url, json=slot(3))
    assert kinds(p, e) == ["registration", "agenda_updated"]
    note = inbox(p, e)[0]
    assert p.post(f"/api/notifications/{note['id']}/read").status_code == 200
    # saving without changing anything is quiet; a real change after reading is announced again
    client.put(f"/api/sessions/{one['id']}", json=slot(2))
    assert len(inbox(p, e)) == 2
    assert client.delete(f"/api/sessions/{one['id']}").status_code == 200
    assert kinds(p, e) == ["registration", "agenda_updated", "agenda_updated"]


def test_announcement_reaches_only_accounts_in_the_chosen_group():
    e = mk("Notify Announce", capacity=1)
    inside, waiting = attendee("an1", "In Side"), attendee("an2", "Wait Ing")
    join(inside, e)
    join(waiting, e)
    client.post("/api/attendees", json={"event_id": e["id"], "full_name": "By Hand", "email": "hand@example.com"})
    url = f"/api/events/{e['id']}/announcements"
    r = client.post(url, json={"message": "Doors open early", "audience": "confirmed"})
    assert r.status_code == 201 and r.json()["sent"] == 1 and r.json()["skipped"] == 0, r.text
    assert inbox(inside, e)[0]["body"] == "Doors open early"
    assert "announcement" not in kinds(waiting, e)
    r = client.post(url, json={"message": "Hello all"}).json()
    assert r["sent"] == 2 and r["skipped"] == 1
    assert client.post(url, json={"message": " "}).status_code == 422
    assert inside.post(url, json={"message": "Spam"}).status_code == 403
    rival = account("organizer", "n-rival@example.com", "Other Org")
    assert rival.post(url, json={"message": "Spam"}).status_code == 404


def test_reminders_are_created_once_and_stay_dismissed():
    e = mk("Notify Soon", starts_at=iso(hours=5))
    p = attendee("rem", "Remind Me")
    join(p, e)
    assert kinds(p, e).count("reminder") == 1
    assert kinds(p, e).count("reminder") == 1
    assert kinds(client, e).count("reminder") == 1
    reminder = next(n for n in inbox(p, e) if n["kind"] == "reminder")
    assert p.delete(f"/api/notifications/{reminder['id']}").status_code == 200
    assert "reminder" not in kinds(p, e)
    assert client.patch(f"/api/events/{e['id']}", json={"starts_at": iso(hours=7)}).status_code == 200
    assert kinds(p, e).count("reminder") == 1, "a new time earns a new reminder"


def test_read_state_and_privacy():
    e = mk("Notify Private")
    owner, other = attendee("pv1", "Owner Person"), attendee("pv2", "Other Person")
    join(owner, e)
    note = inbox(owner)[0]
    assert owner.get("/api/notifications").json()["unread"] == 1
    assert other.get("/api/notifications").json() == {"unread": 0, "items": []}
    assert other.post(f"/api/notifications/{note['id']}/read").status_code == 404
    assert other.delete(f"/api/notifications/{note['id']}").status_code == 404
    assert other.post(f"/api/notifications/read-all?up_to={note['id']}").status_code == 200
    assert owner.get("/api/notifications").json()["unread"] == 1
    # a notice arriving after the ones on screen stays unread
    client.patch(f"/api/events/{e['id']}", json={"venue": "Later Hall"})
    assert owner.post(f"/api/notifications/read-all?up_to={note['id']}").status_code == 200
    assert owner.get("/api/notifications").json()["unread"] == 1
    assert TestClient(app).get("/api/notifications").status_code == 401
