"""The venue booking rules, with no database or server.

Run from backend/:  python -m pytest tests/test_venue_rules.py -q
"""
from datetime import datetime, timedelta

from app import venues

T = datetime(2030, 1, 10, 9, 0)


def booking(i, start_h, end_h=None, status="Upcoming", capacity=50):
    return dict(id=i, title=f"Event {i}", status=status, capacity=capacity,
                starts_at=T + timedelta(hours=start_h), ends_at=None if end_h is None else T + timedelta(hours=end_h))


def at(h):
    return T + timedelta(hours=h)


def test_overlap_and_touching_ends():
    assert venues.overlaps(at(0), at(2), at(1), at(3))
    assert venues.overlaps(at(0), at(4), at(1), at(2)), "one inside the other"
    assert not venues.overlaps(at(0), at(2), at(2), at(4)), "back to back is fine"
    assert not venues.overlaps(at(2), at(4), at(0), at(2))


def test_conflicts_only_count_active_events():
    existing = [booking(1, 0, 2), booking(2, 0, 2, status="Cancelled"), booking(3, 0, 2, status="Completed"),
                booking(4, 0, 2, status="Draft")]
    hits = venues.conflicts(existing, at(1), at(3))
    assert [b["id"] for b in hits] == [1, 4], "drafts hold the venue, cancelled and completed events free it"


def test_conflicts_ignore_the_event_being_edited_and_back_to_back():
    existing = [booking(1, 0, 2)]
    assert venues.conflicts(existing, at(0), at(2), ignore_id=1) == []
    assert venues.conflicts(existing, at(2), at(4)) == []
    assert len(venues.conflicts(existing, at(1), at(4))) == 1


def test_no_end_time_assumes_two_hours_on_both_sides():
    existing = [booking(1, 0)]  # 0:00 to 2:00 assumed
    assert venues.conflicts(existing, at(1), None)
    assert not venues.conflicts(existing, at(2), None)


def test_proposed_event_without_end_overlaps_a_later_booking():
    # 4:00 to 6:00 (assumed) overlaps a 5:00 to 7:00 booking.
    assert len(venues.conflicts([booking(2, 5, 7)], at(4), None)) == 1


def test_too_small_only_when_both_sizes_are_known():
    assert venues.too_small(50, 51)
    assert not venues.too_small(50, 50)
    assert not venues.too_small(None, 5000), "no capacity set means no limit"
    assert not venues.too_small(50, None)


def test_split_bookings_orders_and_separates():
    now = at(10)
    items = [booking(1, 0, 2), booking(2, 20, 22), booking(3, 12, 14), booking(4, 30, 32, status="Cancelled"),
             booking(5, 9, 11)]  # still running at 10:00
    upcoming, earlier = venues.split_bookings(items, now)
    assert [b["id"] for b in upcoming] == [5, 3, 2]
    assert [b["id"] for b in earlier] == [4, 1], "most recent first; cancelled events are not upcoming"


def test_availability_states_and_order():
    vs = [dict(id=1, name="Zeta Hall", city="", capacity=100), dict(id=2, name="Alpha Room", city="", capacity=10),
          dict(id=3, name="Beta Loft", city="", capacity=None), dict(id=4, name="Gamma Barn", city="", capacity=100)]
    taken = {1: [booking(9, 0, 4)], 4: [booking(8, 10, 12)]}
    rows = venues.availability(vs, taken, at(1), at(3), 50)
    states = {r["name"]: r["state"] for r in rows}
    assert states == {"Zeta Hall": "booked", "Alpha Room": "too_small", "Beta Loft": "available", "Gamma Barn": "available"}
    assert [r["name"] for r in rows] == ["Beta Loft", "Gamma Barn", "Alpha Room", "Zeta Hall"]
    assert rows[-1]["conflicts"][0]["id"] == 9


def test_booked_beats_too_small():
    rows = venues.availability([dict(id=1, name="Tiny", city="", capacity=5)], {1: [booking(1, 0, 4)]}, at(1), at(2), 50)
    assert rows[0]["state"] == "booked"


def test_name_key_ignores_case_and_spacing():
    assert venues.name_key("  Hall   A ") == venues.name_key("hall a")


def test_amenities_are_cleaned():
    assert venues.clean_amenities(["Wi-Fi", " wi-fi ", "", "Car, park", "Projector"]) == ["Wi-Fi", "Car park", "Projector"]
    assert len(venues.clean_amenities([f"a{i}" for i in range(50)])) == venues.MAX_AMENITIES
    assert venues.split_amenities(venues.join_amenities(["Wi-Fi", "Stage"])) == ["Wi-Fi", "Stage"]
    assert venues.split_amenities("") == []
