"""The pure team rules (no database or server needed)."""
from datetime import datetime, timedelta

from app import team_rules as rules

NOW = datetime(2030, 1, 1)
H = timedelta(hours=1)


def booking(start, end, event_id=2, status="Upcoming"):
    return dict(event_id=event_id, status=status, start=NOW + start * H, end=NOW + end * H, event="E", role="R")


def test_clash_rules():
    window = (NOW + 10 * H, NOW + 12 * H)
    assert rules.clash(window, 1, [booking(11, 13)], NOW)
    assert rules.clash(window, 1, [booking(12, 13)], NOW) is None  # back to back
    assert rules.clash(window, 1, [booking(11, 13, event_id=1)], NOW) is None  # same event
    assert rules.clash(window, 1, [booking(11, 13, status="Cancelled")], NOW) is None
    assert rules.clash(window, 1, [booking(11, 13)], NOW + 100 * H) is None  # history


def test_summary_counts_only_primary_people():
    roles = [{"id": 1, "name": "A", "headcount": 2,
              "assignments": [{"duty": "primary", "status": "confirmed"}, {"duty": "backup", "status": "confirmed"}]}]
    tasks = [{"role_id": 1, "member_id": None, "status": "done", "due_at": None},
             {"role_id": None, "member_id": None, "status": "todo", "due_at": NOW - H}]
    s = rules.summarize(roles, tasks, NOW)
    assert (s["needed"], s["filled"], s["confirmed"], s["unfilled"]) == (2, 1, 1, 1)
    assert (s["done"], s["overdue"], s["unowned"], s["readiness"]) == (1, 1, 1, 50)
    assert rules.summarize([], [], NOW)["readiness"] is None


def test_reporting_loop():
    parents = {1: None, 2: 1, 3: 2}
    assert rules.reporting_loop(1, 3, parents)
    assert not rules.reporting_loop(3, 1, parents)
    assert not rules.reporting_loop(1, None, parents)
