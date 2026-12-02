"""The notification wording rules on their own (no database or web server involved)."""
from datetime import datetime, timedelta

import pytest

from app import notify_rules as rules

NOW = datetime(2030, 1, 10, 12, 0)
START = NOW + timedelta(days=3)


def ev(**kw):
    return {"title": "Summit", "venue": "Hall A", "status": "Published",
            "starts_at": START, "ends_at": START + timedelta(hours=2), **kw}


def change(old=None, **new):
    before = ev(**(old or {}))
    return rules.event_change(before, {**before, **new}, NOW)


def test_nothing_visible_changed_is_quiet():
    assert change() is None
    assert change(status="Upcoming") is None
    assert change(starts_at=START + timedelta(seconds=30)) is None
    assert change({"starts_at": START.replace(second=45)}, starts_at=START) is None


@pytest.mark.parametrize("new,words", [
    ({"starts_at": START + timedelta(hours=1)}, "date or time changed"),
    ({"ends_at": None}, "date or time changed"),
    ({"venue": "Hall B"}, "venue is now Hall B"),
    ({"venue": ""}, "to be announced"),
    ({"title": "Big Summit"}, "renamed from “Summit”"),
])
def test_changes_attendees_care_about(new, words):
    kind, _, body = change(**new)
    assert kind == "event_updated" and words in body


def test_several_changes_make_one_message():
    _, title, body = change(venue="Hall B", starts_at=START + timedelta(days=1))
    assert title == "Updated: Summit" and "venue" in body and "time" in body


def test_cancel_and_restore():
    assert change(status="Cancelled")[0] == "event_cancelled"
    assert change({"status": "Cancelled"}, venue="Elsewhere") is None
    _, title, body = change({"status": "Cancelled"}, status="Published")
    assert title == "Back on: Summit" and "no longer cancelled" in body


def test_drafts():
    assert change(status="Draft")[1] == "On hold: Summit"
    assert change({"status": "Draft"}, venue="Hall B") is None
    assert change({"status": "Draft"}, status="Published")[1] == "Open again: Summit"
    assert change({"status": "Cancelled"}, status="Draft") is None


def test_completed_and_past_events_are_quiet():
    assert change(status="Completed") is None
    long_ago = {"starts_at": NOW - timedelta(days=9), "ends_at": NOW - timedelta(days=8)}
    assert change(long_ago, venue="Corrected") is None
    assert change(long_ago, status="Cancelled") is None


def test_moving_a_past_event_into_the_future_is_announced():
    long_ago = {"starts_at": NOW - timedelta(days=9), "ends_at": NOW - timedelta(days=8)}
    assert change(long_ago, starts_at=START, ends_at=None)[0] == "event_updated"


@pytest.mark.parametrize("status,offset,due", [
    ("Published", timedelta(hours=1), True),
    ("Upcoming", timedelta(hours=24), True),
    ("Published", timedelta(hours=24, minutes=1), False),
    ("Published", timedelta(0), False),
    ("Published", -timedelta(minutes=1), False),
    ("Draft", timedelta(hours=1), False),
    ("Cancelled", timedelta(hours=1), False),
])
def test_reminder_window(status, offset, due):
    assert rules.reminder_due(status, NOW + offset, NOW) is due


def test_moving_an_event_gives_a_new_reminder_key():
    assert rules.reminder_key(1, START) != rules.reminder_key(1, START + timedelta(minutes=30))
    assert rules.reminder_key(1, START) != rules.reminder_key(2, START)
    assert len(rules.reminder_key(10**9, START)) <= 80
