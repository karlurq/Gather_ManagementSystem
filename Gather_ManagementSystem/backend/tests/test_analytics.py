"""Reports and analytics: the pure rules (no server or database needed).

Run from backend/:  python -m pytest tests/test_analytics.py -q
"""
from datetime import datetime, timedelta

import pytest

from app import analytics, attendance

NOW = datetime(2030, 6, 1, 12, 0)


def ev(i, days_ago=10, status="Published", capacity=10, category="Workshop", venue="Hall A", hours=2, **kw):
    start = NOW - timedelta(days=days_ago)
    return dict(id=i, title=f"Event {i}", category=category, venue=venue, status=status, starts_at=start,
                ends_at=start + timedelta(hours=hours), capacity=capacity, **kw)


def person(event, n, status="confirmed", arrived=None, account=False, signed_up=None, checked=None):
    """arrived = minutes after the event's start (negative = early); None = not checked in."""
    at = None if arrived is None else event["starts_at"] + timedelta(minutes=arrived)
    return dict(event_id=event["id"], status=status, checked_in=(arrived is not None) if checked is None else checked,
                checked_in_at=at, registered_at=signed_up or event["starts_at"] - timedelta(days=5), has_account=account)


def run(events, attendees=(), sessions=(), period="all", tz=None):
    return analytics.compute_analytics(list(events), list(attendees), list(sessions), NOW, period, tz)


def row(report, event_id):
    return next(r for r in report["events"] if r["id"] == event_id)


# ---------- the headline numbers ----------

def test_show_up_rate_counts_only_events_that_have_finished():
    done, ahead = ev(1, days_ago=10), ev(2, days_ago=-5)
    people = [person(done, n, arrived=0) for n in range(4)] + [person(done, 9)] + [person(ahead, n) for n in range(6)]
    t = run([done, ahead], people)["totals"]
    assert (t["held_events"], t["expected"], t["attended"], t["show_up_rate"]) == (1, 5, 4, 80), \
        "people registered for a future event have not had the chance to show up"
    assert t["registrations"] == 11


def test_fill_rate_ignores_drafts_and_cancelled_events():
    open_ev = ev(1, capacity=10)
    draft, cancelled = ev(2, status="Draft", capacity=100), ev(3, status="Cancelled", capacity=100)
    people = [person(open_ev, n) for n in range(5)] + [person(draft, 1), person(cancelled, 1)]
    r = run([open_ev, draft, cancelled], people)
    assert r["totals"]["fill_rate"] == 50 and r["totals"]["capacity"] == 10
    assert r["totals"]["registrations"] == 5 and r["signups"]["total"] == 5, \
        "people registered for a draft or a cancelled event are not part of the headline numbers"
    assert row(r, 2)["fill_rate"] is None and row(r, 3)["fill_rate"] is None
    assert r["totals"]["by_status"]["Draft"] == 1 and r["totals"]["by_status"]["Cancelled"] == 1


def test_waitlisted_people_are_not_expected_or_counted_as_registered():
    e = ev(1, capacity=2)
    r = run([e], [person(e, 1, arrived=0), person(e, 2), person(e, 3, status="waitlisted"), person(e, 4, status="waitlisted")])
    assert (r["totals"]["registrations"], r["totals"]["waitlisted"], r["totals"]["events_with_waitlist"]) == (2, 2, 1)
    assert row(r, 1)["show_up_rate"] == 50 and row(r, 1)["no_shows"] == 1
    assert r["highlights"]["most_waitlisted"] == {"id": 1, "title": "Event 1", "value": 2}


def test_empty_account_has_no_division_by_zero_and_rates_are_none():
    r = run([])
    t = r["totals"]
    assert (t["events"], t["registrations"], t["fill_rate"], t["show_up_rate"], t["avg_attendance"], t["late_rate"]) \
        == (0, 0, None, None, None, None)
    assert r["events"] == [] and r["signups"]["points"] == [] and r["categories"] == [] and r["sessions"] == []
    assert r["comparison"] is None


def test_event_with_no_registrations_has_no_show_up_rate():
    e = ev(1)
    assert row(run([e]), 1)["show_up_rate"] is None


# ---------- periods and comparison ----------

def test_period_keeps_recent_and_upcoming_events_and_drops_old_ones():
    old, recent, ahead = ev(1, days_ago=200), ev(2, days_ago=10), ev(3, days_ago=-20)
    ids = lambda p: {r["id"] for r in run([old, recent, ahead], period=p)["events"]}  # noqa: E731
    assert ids("30d") == {2, 3} and ids("90d") == {2, 3} and ids("365d") == {1, 2, 3} and ids("all") == {1, 2, 3}


def test_comparison_uses_held_events_on_both_sides():
    now_ev, before_ev, upcoming = ev(1, days_ago=10), ev(2, days_ago=40), ev(3, days_ago=-3)
    people = ([person(now_ev, n, arrived=0) for n in range(8)] + [person(now_ev, 8), person(now_ev, 9)]      # 80% of 10
              + [person(before_ev, n, arrived=0) for n in range(4)] + [person(before_ev, n) for n in range(4, 8)]  # 50% of 8
              + [person(upcoming, n) for n in range(10)])
    c = run([now_ev, before_ev, upcoming], people, period="30d")["comparison"]
    by = {m["key"]: m for m in c["metrics"]}
    assert c["has_previous"] and c["label"] == "the previous 30 days"
    assert (by["show_up_rate"]["current"], by["show_up_rate"]["previous"], by["show_up_rate"]["change"]) == (80, 50, 30)
    assert by["show_up_rate"]["unit"] == "points"
    assert (by["attended"]["current"], by["attended"]["previous"], by["attended"]["change"]) == (8, 4, 100)
    assert by["held_events"]["current"] == 1, "the upcoming event is not 'held' so it cannot skew the comparison"


def test_comparison_has_no_change_when_nothing_came_before():
    e = ev(1, days_ago=5)
    c = run([e], [person(e, 1, arrived=0)], period="30d")["comparison"]
    assert c["has_previous"] is False and all(m["change"] is None for m in c["metrics"]), \
        "no percentage change can be worked out against nothing"
    assert run([e], period="all")["comparison"] is None


def test_unknown_period_is_rejected():
    with pytest.raises(ValueError):
        run([], period="7d")


# ---------- arrivals ----------

def test_arrival_buckets_and_the_fifteen_minute_boundary():
    e = ev(1)
    minutes = [-30, -16, -15, -1, 0, 15, 16, 30, 31, 90]
    r = run([e], [person(e, i, arrived=m) for i, m in enumerate(minutes)])["arrivals"]
    got = {b["key"]: b["count"] for b in r["buckets"]}
    assert got == {"early": 2, "just_before": 2, "on_time": 2, "late": 2, "very_late": 2}, \
        "exactly 15 minutes after the start is still on time"
    assert r["total"] == 10 and sum(b["share"] for b in r["buckets"]) in range(99, 102)


def test_late_matches_the_attendance_page():
    e = ev(1, days_ago=1)
    people = [person(e, 1, arrived=-5), person(e, 2, arrived=15), person(e, 3, arrived=16), person(e, 4, arrived=45)]
    mine = run([e], people)
    theirs = attendance.summarize(
        dict(id=1, title="E", status="Published", starts_at=e["starts_at"], ends_at=e["ends_at"], capacity=10),
        [dict(id=i, full_name=f"P{i}", email="x", phone="", ticket_code=f"C{i}", status=p["status"], checked_in=p["checked_in"],
              checked_in_at=p["checked_in_at"]) for i, p in enumerate(people)], [], {}, NOW)
    assert row(mine, 1)["late"] == theirs["late"] == 2
    assert mine["totals"]["late_rate"] == 50


def test_check_ins_without_a_time_are_counted_but_left_out_of_arrivals():
    e = ev(1)
    r = run([e], [person(e, 1, arrived=0), person(e, 2, arrived=None, checked=True)])
    assert r["arrivals"]["total"] == 1 and r["arrivals"]["untimed"] == 1
    assert row(r, 1)["checked_in"] == 2
    assert any(n["kind"] == "untimed" for n in r["notes"])


# ---------- sign-ups over time ----------

def test_signups_fill_gaps_and_keep_a_running_total():
    e = ev(1, days_ago=-10)
    day = lambda d: datetime(2030, 5, d, 10, 0)  # noqa: E731
    s = run([e], [person(e, 1, signed_up=day(1)), person(e, 2, signed_up=day(1)), person(e, 3, signed_up=day(4))])["signups"]
    assert s["bucket"] == "day" and s["total"] == 3
    assert [(p["at"], p["count"], p["total"]) for p in s["points"]] == [
        ("2030-05-01", 2, 2), ("2030-05-02", 0, 2), ("2030-05-03", 0, 2), ("2030-05-04", 1, 3)]
    assert s["peak"] == {"at": "2030-05-01", "count": 2}


def test_signup_days_follow_the_viewers_time_zone():
    e = ev(1, days_ago=-10)
    late_evening_utc = datetime(2030, 5, 1, 17, 0)  # already 1:00 on May 2 in Manila (UTC+8)
    p = [person(e, 1, signed_up=late_evening_utc)]
    assert run([e], p, tz="Asia/Manila")["signups"]["points"][0]["at"] == "2030-05-02"
    assert run([e], p, tz="UTC")["signups"]["points"][0]["at"] == "2030-05-01"
    assert run([e], p, tz="Not/AZone")["signups"]["points"][0]["at"] == "2030-05-01", "a bad zone name must not break the report"


def test_long_spans_switch_to_weekly_buckets_starting_on_monday():
    e = ev(1, days_ago=-10)
    p = [person(e, 1, signed_up=datetime(2030, 1, 2, 9)), person(e, 2, signed_up=datetime(2030, 5, 29, 9))]  # a Wednesday each
    s = run([e], p)["signups"]
    assert s["bucket"] == "week" and s["points"][0]["at"] == "2029-12-31" and s["points"][-1]["total"] == 2
    assert all(datetime.fromisoformat(q["at"]).weekday() == 0 for q in s["points"])


def test_signups_only_cover_events_in_the_period():
    old, recent = ev(1, days_ago=200), ev(2, days_ago=5)
    r = run([old, recent], [person(old, 1), person(recent, 1), person(recent, 2)], period="30d")
    assert r["signups"]["total"] == 2


# ---------- breakdowns ----------

def test_categories_and_venues_group_and_rank_by_registrations():
    a1, a2, b = ev(1, category="Workshop", venue="Main Hall"), ev(2, category="Workshop", venue="main  hall"), \
        ev(3, category="Concert", venue="Arena", capacity=4)
    people = [person(a1, 1, arrived=0), person(a1, 2), person(a2, 1, arrived=0), person(b, 1, arrived=0), person(b, 2, arrived=0)]
    r = run([a1, a2, b], people)
    cats = {c["name"]: c for c in r["categories"]}
    assert cats["Workshop"]["events"] == 2 and cats["Workshop"]["registered"] == 3 and cats["Workshop"]["show_up_rate"] == 67
    assert cats["Concert"]["fill_rate"] == 50 and cats["Concert"]["show_up_rate"] == 100
    assert [c["name"] for c in r["categories"]] == ["Workshop", "Concert"]
    venues = {v["name"]: v for v in r["venues"]}
    assert len(venues) == 2 and venues["Main Hall"]["events"] == 2, "venue names match regardless of case and spacing"
    flipped = {v["name"] for v in run([b, a2, a1], people)["venues"]}
    assert flipped == set(venues) and "Main Hall" in flipped, "the shown spelling does not depend on the order events are listed in"


def test_blank_category_is_general_and_blank_venue_is_not_listed():
    e = ev(1, category="  ", venue="")
    r = run([e], [person(e, 1)])
    assert r["categories"][0]["name"] == "General" and r["venues"] == []


# ---------- sessions, highlights, notes ----------

def test_sessions_report_turnout_only_for_finished_sessions_of_held_events():
    held, ahead = ev(1), ev(2, days_ago=-5)
    people = [person(held, n, arrived=0) for n in range(4)] + [person(ahead, 1)]
    mk = lambda i, e, title, present, done=True: dict(  # noqa: E731
        id=i, event_id=e["id"], title=title, starts_at=e["starts_at"],
        ends_at=e["starts_at"] + timedelta(hours=1) if done else NOW + timedelta(days=1), present=present)
    r = run([held, ahead], people, [mk(1, held, "Keynote", 4), mk(2, held, "Workshop", 1), mk(3, ahead, "Future", 0, done=False)])
    assert [(s["title"], s["present"], s["expected"], s["rate"]) for s in r["sessions"]] == [("Keynote", 4, 4, 100), ("Workshop", 1, 4, 25)]
    assert row(r, 1)["sessions"] == 2 and row(r, 2)["sessions"] == 1


def test_highlights_need_at_least_two_events_to_compare():
    a, b = ev(1, capacity=10), ev(2, capacity=10)
    one = run([a], [person(a, n, arrived=0) for n in range(6)])["highlights"]
    assert one["best_filled"] is None and one["lowest_show_up"] is None
    people = [person(a, n, arrived=0) for n in range(6)] + [person(b, n, arrived=0 if n < 3 else None) for n in range(6)]
    h = run([a, b], people)["highlights"]
    assert h["best_filled"]["value"] == 60 and h["lowest_show_up"] == {"id": 2, "title": "Event 2", "value": 50}


def test_show_up_highlight_ignores_events_too_small_to_judge():
    a, b = ev(1), ev(2)
    people = [person(a, n, arrived=0) for n in range(6)] + [person(b, 1)]  # b: 1 person, 0% show-up
    assert run([a, b], people)["highlights"]["lowest_show_up"] is None


def test_show_up_highlight_skips_events_where_nobody_was_checked_in():
    a, b, c = ev(1), ev(2), ev(3)
    people = ([person(a, n, arrived=0) for n in range(8)] + [person(a, n) for n in range(8, 10)]      # 80%
              + [person(b, n, arrived=0) for n in range(3)] + [person(b, n) for n in range(3, 8)]    # 38%
              + [person(c, n) for n in range(10)])                                                    # 0%: attendance never taken
    h = run([a, b, c], people)["highlights"]["lowest_show_up"]
    assert h == {"id": 2, "title": "Event 2", "value": 38}


def test_notes_warn_about_events_where_attendance_was_probably_not_taken():
    tracked, untracked = ev(1), ev(2, status="Completed")
    r = run([tracked, untracked], [person(tracked, 1, arrived=0), person(untracked, 1), person(untracked, 2)])
    kinds = {n["kind"] for n in r["notes"]}
    assert "no_attendance" in kinds and "not_completed" in kinds and "removed_registrations" in kinds
    clean = run([tracked], [person(tracked, 1, arrived=0)])
    assert {n["kind"] for n in clean["notes"]} == {"not_completed", "removed_registrations"}


def test_self_service_share_of_sign_ups():
    e = ev(1)
    r = run([e], [person(e, 1, account=True), person(e, 2, account=True), person(e, 3), person(e, 4, status="waitlisted", account=True)])
    assert r["totals"]["self_service_rate"] == 75
