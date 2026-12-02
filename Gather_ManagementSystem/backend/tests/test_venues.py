"""Venue management through the real API: saving venues, booking them from events, and the rules around it.

Run from backend/:  python -m pytest tests/test_venues.py -q   (the pure rules are in test_venue_rules.py)
"""
from itertools import count

from fastapi.testclient import TestClient

from test_api import account, app

_n = count(1)


def organizer():
    return account(email=f"venue{next(_n)}@example.com", name="Venue Owner")


def when(day, hour):
    return f"2031-03-{day:02d}T{hour:02d}:00:00Z"


def venue(c, name="Hall A", expect=201, **kw):
    r = c.post("/api/venues", json={"name": name, **kw})
    assert r.status_code == expect, r.text
    return r.json()["venue"] if expect < 300 else r.json()


def event(c, title, venue_id=None, start=(1, 9), end=(1, 11), expect=201, **kw):
    body = {"title": title, "capacity": 10, "description": "d", "starts_at": when(*start),
            "ends_at": when(*end), "venue_id": venue_id, **kw}
    r = c.post("/api/events", json=body)
    assert r.status_code == expect, r.text
    return r.json()


def patch(c, e, expect=200, **fields):
    r = c.patch(f"/api/events/{e['id']}", json=fields)
    assert r.status_code == expect, r.text
    return r.json()


def put_venue(c, v, expect=200, **changes):
    body = {k: v[k] for k in ("name", "address", "city", "capacity", "contact_name", "contact_phone", "contact_email",
                              "rental", "amenities", "notes", "active")}
    body.update(changes)
    r = c.put(f"/api/venues/{v['id']}", json=body)
    assert r.status_code == expect, r.text
    return r.json()["venue"] if expect < 300 else r.json()


# ---------- saving venues ----------

def test_create_list_and_read_back():
    c = organizer()
    v = venue(c, "  Barangay Court ", address="12 Rizal St", city="Quezon City", capacity=120, rental="1500.50",
              amenities="Wi-Fi, parking, wi-fi", contact_email="Desk@Example.com")
    assert v["name"] == "Barangay Court" and v["rental"] == 1500.5 and v["capacity"] == 120
    assert v["amenities"] == ["Wi-Fi", "parking"] and v["contact_email"] == "desk@example.com"
    assert v["active"] is True and v["events"] == 0 and v["upcoming"] == 0 and v["next_booking"] is None
    listing = c.get("/api/venues").json()
    assert listing["currency"] and [x["name"] for x in listing["venues"]] == ["Barangay Court"]


def test_validation_messages():
    c = organizer()
    assert "name" in venue(c, "x", expect=422)["detail"]
    assert "email" in venue(c, "Okay Hall", expect=422, contact_email="nope")["detail"].lower()
    assert "capacity" in venue(c, "Okay Hall", expect=422, capacity=0)["detail"]
    assert "rental" in venue(c, "Okay Hall", expect=422, rental="1.234")["detail"]
    assert "rental" in venue(c, "Okay Hall", expect=422, rental="-5")["detail"]


def test_names_are_unique_per_organizer_ignoring_case_and_spacing():
    a, b = organizer(), organizer()
    venue(a, "Grand Hall")
    assert "already have a venue" in venue(a, "grand   HALL", expect=409)["detail"]
    venue(b, "Grand Hall")  # someone else's list is separate
    other = venue(a, "Small Hall")
    assert "already have a venue" in put_venue(a, other, expect=409, name="GRAND HALL")["detail"]
    put_venue(a, other, name="Small Hall")  # keeping its own name is fine


def test_only_the_owner_organizer_can_see_or_change_a_venue():
    a, b = organizer(), organizer()
    v = venue(a, "Private Hall")
    assert b.get(f"/api/venues/{v['id']}").status_code == 404
    assert b.put(f"/api/venues/{v['id']}", json={"name": "Taken"}).status_code == 404
    assert b.delete(f"/api/venues/{v['id']}").status_code == 404
    assert b.get("/api/venues").json()["venues"] == []
    attendee = account("attendee", f"venue-guest{next(_n)}@example.com", "Guest")
    assert attendee.get("/api/venues").status_code == 403
    assert attendee.get("/api/venues/availability", params={"starts_at": when(1, 9)}).status_code == 403
    assert TestClient(app).get("/api/venues").status_code == 401


def test_venue_detail_lists_bookings_soonest_first():
    c = organizer()
    v = venue(c, "Busy Hall")
    event(c, "Later", v["id"], start=(5, 9), end=(5, 11))
    event(c, "Sooner", v["id"], start=(2, 9), end=(2, 11))
    event(c, "Called off", v["id"], start=(3, 9), end=(3, 11), status="Cancelled")
    detail = c.get(f"/api/venues/{v['id']}").json()["venue"]
    assert [b["title"] for b in detail["upcoming_bookings"]] == ["Sooner", "Later"]
    assert [b["title"] for b in detail["earlier_bookings"]] == ["Called off"]
    row = c.get("/api/venues").json()["venues"][0]
    assert row["events"] == 3 and row["upcoming"] == 2 and row["next_booking"]["title"] == "Sooner"


# ---------- events that use a venue ----------

def test_event_takes_the_venue_name_and_keeps_the_link():
    c = organizer()
    v = venue(c, "Main Hall")
    e = event(c, "Launch", v["id"], venue="something typed")
    assert e["venue"] == "Main Hall" and e["venue_id"] == v["id"]
    assert c.get(f"/api/events/{e['id']}").json()["venue_id"] == v["id"]


def test_cannot_use_a_venue_that_is_not_yours():
    a, b = organizer(), organizer()
    v = venue(a, "Mine Only")
    assert "wasn't found" in event(b, "Sneaky", v["id"], expect=404)["detail"]
    assert "wasn't found" in event(b, "Ghost", 999999, expect=404)["detail"]


def test_double_booking_is_refused_but_back_to_back_is_fine():
    c = organizer()
    v = venue(c, "Single Room")
    event(c, "Morning", v["id"], start=(1, 9), end=(1, 11))
    clash = event(c, "Overlap", v["id"], start=(1, 10), end=(1, 12), expect=409)
    assert "Single Room" in clash["detail"] and "Morning" in clash["detail"]
    event(c, "Right after", v["id"], start=(1, 11), end=(1, 13))
    event(c, "Next day", v["id"], start=(2, 9), end=(2, 11))
    other = venue(c, "Second Room")
    event(c, "Same time elsewhere", other["id"], start=(1, 9), end=(1, 11))


def test_moving_an_event_into_a_clash_is_refused_and_its_own_slot_is_not_a_clash():
    c = organizer()
    v = venue(c, "Shared Room")
    first = event(c, "First", v["id"], start=(1, 9), end=(1, 11))
    second = event(c, "Second", v["id"], start=(1, 12), end=(1, 14))
    patch(c, first, title="First, renamed")  # same slot, not a clash with itself
    patch(c, second, expect=409, starts_at=when(1, 10), ends_at=when(1, 13))
    r = c.put(f"/api/events/{second['id']}", json={"title": "Second", "starts_at": when(1, 10), "ends_at": when(1, 13),
                                                  "capacity": 10, "venue_id": v["id"]})
    assert r.status_code == 409, r.text
    assert patch(c, second, starts_at=when(1, 13), ends_at=when(1, 15))["starts_at"].startswith("2031-03-01T13")


def test_cancelled_and_completed_events_free_the_venue_and_drafts_hold_it():
    c = organizer()
    v = venue(c, "Flexible Room")
    a = event(c, "Will cancel", v["id"], start=(1, 9), end=(1, 11))
    event(c, "Blocked while active", v["id"], start=(1, 9), end=(1, 11), expect=409)
    patch(c, a, status="Cancelled")
    event(c, "Takes the slot", v["id"], start=(1, 9), end=(1, 11))
    event(c, "Draft holds it", v["id"], start=(2, 9), end=(2, 11), status="Draft")
    event(c, "Blocked by draft", v["id"], start=(2, 10), end=(2, 12), expect=409)


def test_bringing_a_cancelled_event_back_checks_the_venue_again():
    c = organizer()
    v = venue(c, "Contested Room")
    a = event(c, "Original", v["id"], start=(1, 9), end=(1, 11))
    patch(c, a, status="Cancelled")
    event(c, "Replacement", v["id"], start=(1, 9), end=(1, 11))
    r = c.patch(f"/api/events/{a['id']}", json={"status": "Upcoming"})
    assert r.status_code == 409, r.text


def test_event_cannot_be_bigger_than_the_venue():
    c = organizer()
    v = venue(c, "Cozy Room", capacity=20)
    assert "holds 20" in event(c, "Too big", v["id"], capacity=30, expect=400)["detail"]
    e = event(c, "Just right", v["id"], capacity=20)
    assert "holds 20" in patch(c, e, expect=400, capacity=25)["detail"]
    patch(c, e, capacity=15)
    big = venue(c, "Online Room")  # no capacity set means no limit
    event(c, "Webinar", big["id"], capacity=5000, start=(3, 9), end=(3, 10))


def test_unlinking_and_typing_a_different_place():
    c = organizer()
    v = venue(c, "Linked Hall")
    e = event(c, "Movable", v["id"])
    unlinked = patch(c, e, venue_id=None)
    assert unlinked["venue_id"] is None and unlinked["venue"] == "Linked Hall", "the text stays until it is changed"
    again = patch(c, e, venue_id=v["id"])
    assert again["venue_id"] == v["id"]
    typed = patch(c, e, venue="Someone's garden")
    assert typed["venue_id"] is None and typed["venue"] == "Someone's garden", "typing a place replaces the saved venue"
    event(c, "Overlapping text venue", None, venue="Linked Hall", start=(1, 9), end=(1, 11))  # typed venues are not blocked


def test_editing_other_details_does_not_recheck_an_unchanged_booking():
    c = organizer()
    v = venue(c, "Quiet Room", capacity=10)
    e = event(c, "Stable", v["id"], capacity=10)
    patch(c, e, description="new words", title="Renamed")
    patch(c, e, status="Completed")


def test_archived_venues_cannot_be_chosen_but_existing_events_keep_them():
    c = organizer()
    v = venue(c, "Old Hall")
    e = event(c, "Existing", v["id"])
    archived = put_venue(c, v, active=False)
    assert archived["active"] is False
    assert "archived" in event(c, "New one", v["id"], start=(4, 9), end=(4, 10), expect=400)["detail"]
    patch(c, e, title="Still editable")
    assert patch(c, e, venue_id=v["id"])["venue_id"] == v["id"]
    available = c.get("/api/venues/availability", params={"starts_at": when(9, 9)}).json()["venues"]
    assert available == [], "archived venues are not offered"
    put_venue(c, archived, active=True)
    event(c, "Works again", v["id"], start=(4, 9), end=(4, 10))


# ---------- changing a venue ----------

def test_renaming_a_venue_updates_its_events_and_tells_registered_people():
    c = organizer()
    v = venue(c, "Old Name")
    e = event(c, "Announced", v["id"])
    guest = account("attendee", f"venue-guest{next(_n)}@example.com", "Guest")
    assert guest.post(f"/api/public/events/{e['id']}/register", json={}).status_code == 201
    updated = put_venue(c, v, name="New Name")
    assert updated["name"] == "New Name"
    assert c.get(f"/api/events/{e['id']}").json()["venue"] == "New Name"
    notes = [n for n in guest.get("/api/notifications").json()["items"] if n["event_id"] == e["id"]]
    assert any(n["kind"] == "event_updated" and "New Name" in n["body"] for n in notes), notes


def test_venue_cannot_shrink_below_an_upcoming_event():
    c = organizer()
    v = venue(c, "Shrinking Hall", capacity=60)
    event(c, "Needs room", v["id"], capacity=40)
    assert "Needs room" in put_venue(c, v, expect=400, capacity=30)["detail"]
    put_venue(c, v, capacity=40)
    put_venue(c, v, capacity=None)


def test_deleting_needs_the_venue_to_be_unused():
    c = organizer()
    v = venue(c, "Sticky Hall")
    e = event(c, "Uses it", v["id"])
    r = c.delete(f"/api/venues/{v['id']}")
    assert r.status_code == 409 and "1 event" in r.json()["detail"] and "Archive" in r.json()["detail"]
    assert c.delete(f"/api/events/{e['id']}").status_code == 200
    assert c.delete(f"/api/venues/{v['id']}").status_code == 200
    assert c.get(f"/api/venues/{v['id']}").status_code == 404


# ---------- finding a free venue ----------

def test_availability_reports_free_booked_and_too_small():
    c = organizer()
    busy = venue(c, "Busy Hall", capacity=100)
    free = venue(c, "Free Hall", capacity=100)
    tiny = venue(c, "Tiny Hall", capacity=5)
    booked = event(c, "Taken", busy["id"], start=(1, 9), end=(1, 12))

    def ask(**q):
        r = c.get("/api/venues/availability", params={"starts_at": when(1, 10), "ends_at": when(1, 11), **q})
        assert r.status_code == 200, r.text
        return {row["name"]: row for row in r.json()["venues"]}

    rows = ask(capacity=50)
    assert rows["Busy Hall"]["state"] == "booked" and rows["Busy Hall"]["conflicts"][0]["title"] == "Taken"
    assert rows["Free Hall"]["state"] == "available" and rows["Tiny Hall"]["state"] == "too_small"
    assert list(rows)[0] == "Free Hall", "free venues come first"
    assert ask(exclude_event_id=booked["id"])["Busy Hall"]["state"] == "available", "the event being edited does not block itself"
    assert ask()["Tiny Hall"]["state"] == "available", "without a headcount nothing is too small"
    r = c.get("/api/venues/availability", params={"starts_at": when(1, 11), "ends_at": when(1, 10)})
    assert r.status_code == 422 and "end time" in r.json()["detail"]
    assert c.get("/api/venues/availability").status_code == 422, "a start time is required"
    assert free["id"] and tiny["id"]


# ---------- budget and attendees ----------

def test_venue_rental_can_be_added_to_the_budget_once():
    c = organizer()
    paid = venue(c, "Paid Hall", rental="2500")
    free = venue(c, "Free Of Charge")
    e = event(c, "Costs money", paid["id"])
    r = c.post(f"/api/events/{e['id']}/venue/budget")
    assert r.status_code == 201, r.text
    line = [i for i in r.json()["items"] if i["description"] == "Venue rental: Paid Hall"]
    assert len(line) == 1 and line[0]["planned"] == 2500 and line[0]["category"] == "Venue" and line[0]["vendor"] == "Paid Hall"
    again = c.post(f"/api/events/{e['id']}/venue/budget")
    assert again.status_code == 409 and "already" in again.json()["detail"]
    assert "no rental cost" in c.post(f"/api/events/{event(c, 'No fee', free['id'], start=(2, 9), end=(2, 10))['id']}/venue/budget").json()["detail"]
    typed = event(c, "Typed place", None, venue="Garden", start=(3, 9), end=(3, 10))
    assert c.post(f"/api/events/{typed['id']}/venue/budget").status_code == 400
    other = organizer()
    assert other.post(f"/api/events/{e['id']}/venue/budget").status_code == 404


def test_attendees_see_the_venue_address_but_not_venue_internals():
    c = organizer()
    v = venue(c, "Public Hall", address="12 Rizal St", city="Quezon City", rental="900", contact_phone="0917", notes="secret")
    e = event(c, "Open to all", v["id"])
    guest = account("attendee", f"venue-guest{next(_n)}@example.com", "Guest")
    seen = [x for x in guest.get("/api/public/events").json() if x["id"] == e["id"]][0]
    assert seen["venue"] == "Public Hall" and seen["venue_address"] == "12 Rizal St, Quezon City"
    assert not {"rental", "notes", "contact_phone", "venue_id"} & set(seen)
