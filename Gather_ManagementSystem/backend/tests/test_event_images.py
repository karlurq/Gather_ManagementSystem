"""Event banners and photos, and profile pictures, through the real API.

Run from backend/:  python -m pytest tests/test_event_images.py -q
"""
from fastapi.testclient import TestClient

from test_api import account, app  # noqa: F401  (test_api sets up the throwaway database)
from test_media_logic import jpeg, png
from test_team import crew_account, event, fails, member, ok, organizer


def put(c, url, data, kind="image/png"):
    return c.put(url, content=data, headers={"Content-Type": kind})


def post(c, url, data, kind="image/png"):
    return c.post(url, content=data, headers={"Content-Type": kind})


def test_an_organizer_sets_a_banner_and_it_is_served_back_unchanged():
    c = organizer()
    e = event(c)
    assert e["banner_url"] is None and e["gallery"] == []
    out = ok(put(c, f"/api/events/{e['id']}/banner", png(1200, 400)))
    assert out["banner_url"].startswith("/api/media/")
    shown = c.get(out["banner_url"])
    assert shown.status_code == 200 and shown.content == png(1200, 400)
    assert shown.headers["content-type"] == "image/png"
    assert shown.headers["x-content-type-options"] == "nosniff"
    assert ok(c.get(f"/api/events/{e['id']}"))["banner_url"] == out["banner_url"]


def test_replacing_a_banner_leaves_one_and_the_old_link_stops_working():
    c = organizer()
    e = event(c)
    first = ok(put(c, f"/api/events/{e['id']}/banner", png()))["banner_url"]
    second = ok(put(c, f"/api/events/{e['id']}/banner", jpeg(800, 300), "image/jpeg"))["banner_url"]
    assert first != second
    assert c.get(first).status_code == 404
    assert c.get(second).headers["content-type"] == "image/jpeg"


def test_a_banner_can_be_removed():
    c = organizer()
    e = event(c)
    url = ok(put(c, f"/api/events/{e['id']}/banner", png()))["banner_url"]
    assert ok(c.delete(f"/api/events/{e['id']}/banner"))["banner_url"] is None
    assert c.get(url).status_code == 404


def test_editing_the_event_keeps_its_pictures():
    c = organizer()
    e = event(c)
    url = ok(put(c, f"/api/events/{e['id']}/banner", png()))["banner_url"]
    ok(c.patch(f"/api/events/{e['id']}", json={"title": "Renamed summit"}))
    changed = ok(c.put(f"/api/events/{e['id']}", json={"title": "Renamed again", "starts_at": e["starts_at"], "capacity": 50}))
    assert changed["banner_url"] == url


def test_the_gallery_holds_six_photos():
    c = organizer()
    e = event(c)
    for i in range(6):
        out = ok(post(c, f"/api/events/{e['id']}/images", png(100 + i, 100)), 201)
    assert len(out["gallery"]) == 6
    fails(post(c, f"/api/events/{e['id']}/images", png()), 400, "up to 6")
    gone = out["gallery"][0]
    out = ok(c.delete(f"/api/events/{e['id']}/images/{gone['id']}"))
    assert len(out["gallery"]) == 5 and c.get(gone["url"]).status_code == 404
    fails(c.delete(f"/api/events/{e['id']}/images/{gone['id']}"), 404)


def test_bad_uploads_are_refused_with_a_readable_reason():
    c = organizer()
    e = event(c)
    fails(put(c, f"/api/events/{e['id']}/banner", b"<svg><script>alert(1)</script></svg>", "image/svg+xml"), 415, "JPG, PNG")
    fails(put(c, f"/api/events/{e['id']}/banner", b""), 400)
    fails(put(c, f"/api/events/{e['id']}/banner", png() + b"0" * 5_000_100), 413, "too big")
    assert ok(c.get(f"/api/events/{e['id']}"))["banner_url"] is None


def test_only_the_organizer_of_an_event_can_change_its_pictures():
    owner, other, guest = organizer(), organizer(), crew_account()
    e = event(owner)
    fails(put(other, f"/api/events/{e['id']}/banner", png()), 404)
    assert put(guest, f"/api/events/{e['id']}/banner", png()).status_code == 403
    assert put(TestClient(app), f"/api/events/{e['id']}/banner", png()).status_code == 401


def test_joiners_see_the_banner_of_an_open_event_but_not_of_a_draft():
    c = organizer()
    guest = crew_account()
    open_event = event(c, "Open Gala", start="2033-03-01T10:00:00Z", end="2033-03-01T12:00:00Z", status="Upcoming")
    draft = event(c, "Secret Draft", start="2033-03-02T10:00:00Z", end="2033-03-02T12:00:00Z", status="Draft")
    url = ok(put(c, f"/api/events/{open_event['id']}/banner", png()))["banner_url"]
    hidden = ok(put(c, f"/api/events/{draft['id']}/banner", png()))["banner_url"]
    listed = next(x for x in ok(guest.get("/api/public/events")) if x["id"] == open_event["id"])
    assert listed["banner_url"] == url and listed["gallery"] == []
    assert guest.get(url).status_code == 200
    assert guest.get(hidden).status_code == 404
    assert c.get(hidden).status_code == 200


def test_an_unlocked_exclusive_event_carries_its_banner():
    c = organizer()
    guest = crew_account()
    e = event(c, "Invite Only", start="2033-04-01T10:00:00Z", end="2033-04-01T12:00:00Z", status="Upcoming", is_exclusive=True)
    url = ok(put(c, f"/api/events/{e['id']}/banner", png()))["banner_url"]
    assert all(x["id"] != e["id"] for x in ok(guest.get("/api/public/events")))
    unlocked = ok(guest.post("/api/public/events/unlock", json={"code": e["access_code"]}))
    assert unlocked["banner_url"] == url and guest.get(url).status_code == 200


def test_pictures_need_a_signed_in_person_and_disappear_with_the_event():
    c = organizer()
    e = event(c)
    url = ok(put(c, f"/api/events/{e['id']}/banner", png()))["banner_url"]
    assert TestClient(app).get(url).status_code == 401
    ok(c.delete(f"/api/events/{e['id']}"))
    assert c.get(url).status_code == 404


def test_an_unknown_picture_id_is_not_found():
    c = organizer()
    assert c.get("/api/media/" + "0" * 32).status_code == 404
    assert c.get("/api/media/short").status_code == 404


# ---------- profile pictures (every account type) ----------

def test_every_account_type_can_have_a_private_profile_picture():
    org, guest = organizer(), crew_account()
    for who in (org, guest):
        out = ok(put(who, "/api/account/avatar", png(128, 128)))
        assert out["avatar_url"].startswith("/api/media/")
        assert who.get(out["avatar_url"]).content == png(128, 128)
        assert ok(who.get("/api/auth/me"))["avatar_url"] == out["avatar_url"]
    mine = ok(guest.get("/api/auth/me"))["avatar_url"]
    assert org.get(mine).status_code == 404  # private to its owner
    fails(put(guest, "/api/account/avatar", b"not a picture"), 415)
    fails(put(guest, "/api/account/avatar", png() + b"0" * 1_000_100), 413)
    out = ok(put(guest, "/api/account/avatar", png(64, 64)))
    assert guest.get(mine).status_code == 404 and out["avatar_url"] != mine  # replaced
    assert ok(guest.delete("/api/account/avatar"))["avatar_url"] is None


def test_a_team_member_signed_in_with_a_code_can_set_a_picture_too():
    c = organizer()
    m = member(c, "Code Person")
    crew = TestClient(app)
    ok(crew.post("/api/auth/team-login", json={"code": m["invite_code"]}))
    assert ok(put(crew, "/api/account/avatar", png(90, 90)))["avatar_url"]
