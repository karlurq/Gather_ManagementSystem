"""Event budget tracking: the arithmetic, access rules, validation, alerts and the assistant's read tool.

Run from backend/:  python -m pytest tests/test_budget.py -q
"""
from datetime import timezone
from itertools import count

from sqlalchemy import func, select

from test_api import account, iso
from app import ai, budget, models
from app.database import SessionLocal

_n = count(1)


def organizer():
    return account(email=f"budget{next(_n)}@example.com", name="Budget Owner")


def make(c, title="Budget Event", **kw):
    body = {"title": title, "capacity": 10, "venue": "Hall B", "description": "d", "starts_at": iso(days=30), **kw}
    r = c.post("/api/events", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def line(c, event, planned=0, actual=None, status=201, **kw):
    body = {"description": "Catering", "category": "Food", "planned": planned, "actual": actual, **kw}
    r = c.post(f"/api/events/{event['id']}/budget/items", json=body)
    assert r.status_code == status, r.text
    return r.json()


def limit(c, event, value):
    r = c.put(f"/api/events/{event['id']}/budget", json={"limit": value})
    assert r.status_code == 200, r.text
    return r.json()


def get(c, event):
    r = c.get(f"/api/events/{event['id']}/budget")
    assert r.status_code == 200, r.text
    return r.json()


# ---------- the pure rules ----------

def _item(kind="expense", planned=0, actual=None, paid=False, category="Food", i=1):
    return dict(id=i, kind=kind, category=category, description="x", vendor="", notes="", paid=paid,
                planned_cents=planned, actual_cents=actual)


def test_health_boundaries():
    assert budget.health(None, 10) == "none"
    assert budget.health(1000, 899) == "ok"
    assert budget.health(1000, 900) == "near"
    assert budget.health(1000, 1000) == "near", "spending exactly the budget is not over it"
    assert budget.health(1000, 1001) == "over"
    assert budget.health(0, 0) == "ok" and budget.health(0, 1) == "over"


def test_used_percent_never_contradicts_the_status():
    assert budget.used_percent(1000, 996) == 99
    assert budget.used_percent(1000, 1000) == 100
    assert budget.used_percent(1000, 1001) == 101
    assert budget.used_percent(0, 5) is None and budget.used_percent(None, 5) is None


def test_forecast_uses_actual_when_known_and_a_recorded_zero_counts():
    assert budget.forecast(_item(planned=500)) == 500
    assert budget.forecast(_item(planned=500, actual=700)) == 700
    assert budget.forecast(_item(planned=500, actual=0)) == 0
    assert budget.forecast(_item(planned=500), cancelled=True) == 0


def test_summary_totals_categories_and_per_person():
    items = [_item(planned=10000, actual=12000, paid=True, i=1), _item(planned=5000, category=" food ", i=2),
             _item(planned=2000, actual=1500, category="Venue", i=3), _item("income", planned=30000, actual=20000, i=4)]
    r = budget.summarize_event(dict(status="Upcoming", budget_limit_cents=20000), items, 4)
    s = r["summary"]
    assert (s["planned_expense"], s["actual_expense"], s["forecast_expense"]) == (170.0, 135.0, 185.0)
    assert (s["remaining"], s["used_percent"], s["health"]) == (15.0, 92, "near")
    assert (s["forecast_income"], s["forecast_net"], s["actual_net"]) == (200.0, 15.0, 65.0)
    assert (s["outstanding_expense"], s["outstanding_income"], s["awaiting_actual"]) == (15.0, 200.0, 1)
    assert s["cost_per_person"] == 46.25
    food = [g for g in r["categories"] if g["kind"] == "expense" and g["name"].lower() == "food"]
    assert len(food) == 1 and food[0]["items"] == 2, "spelling and spaces don't split a category"
    assert r["items"][0]["difference"] == 20.0 and r["items"][1]["difference"] is None


def test_currency_setting(monkeypatch):
    monkeypatch.delenv("CURRENCY", raising=False)
    assert budget.currency() == "PHP"
    monkeypatch.setenv("CURRENCY", " usd ")
    assert budget.currency() == "USD"
    monkeypatch.setenv("CURRENCY", "pesos")
    assert budget.currency() == "PHP"


# ---------- through the API ----------

def test_empty_budget():
    c = organizer()
    r = get(c, make(c))
    assert r["items"] == [] and r["categories"] == []
    s = r["summary"]
    assert (s["limit"], s["remaining"], s["used_percent"], s["health"], s["cost_per_person"]) == (None, None, None, "none", None)


def test_add_edit_delete_and_cents_stay_exact():
    c = organizer()
    e = make(c)
    limit(c, e, 1)
    for _ in range(10):
        r = line(c, e, planned=0.1)
    assert r["summary"]["forecast_expense"] == 1.0 and r["summary"]["health"] == "near", "ten times 0.10 is exactly 1.00"
    item = r["items"][0]
    body = {"description": "Snacks", "category": "", "planned": "0.10", "actual": "0.35", "paid": True}
    r = c.put(f"/api/budget/items/{item['id']}", json=body).json()
    changed = next(i for i in r["items"] if i["id"] == item["id"])
    assert (changed["actual"], changed["paid"], changed["category"]) == (0.35, True, "Other")
    assert r["summary"]["health"] == "over" and r["summary"]["remaining"] == -0.25
    r = c.delete(f"/api/budget/items/{item['id']}")
    assert r.status_code == 200 and len(r.json()["items"]) == 9
    assert c.delete(f"/api/budget/items/{item['id']}").status_code == 404
    assert limit(c, e, None)["summary"]["health"] == "none"


def test_validation():
    c = organizer()
    e = make(c)
    for bad in (dict(planned=-1), dict(planned=1.005), dict(planned=10_000_000_000), dict(planned="abc"),
                dict(planned="NaN"), dict(planned="Infinity"), dict(actual=-0.01), dict(kind="refund"),
                dict(description=" x "), dict(paid=True)):
        line(c, e, status=422, **bad)
    assert c.put(f"/api/events/{e['id']}/budget", json={"limit": -5}).status_code == 422
    assert c.put(f"/api/events/{e['id']}/budget", json={}).status_code == 422, "leaving it out must not wipe the budget"
    assert get(c, e)["items"] == []
    big = line(c, e, planned=1_000_000_000)
    assert big["summary"]["planned_expense"] == 1_000_000_000


def test_only_the_owner_organizer_can_see_or_change_a_budget():
    owner, other = organizer(), organizer()
    e = make(owner)
    item = line(owner, e, planned=100)["items"][0]
    attendee = account("attendee", "budget-attendee@example.com", "At Tendee")
    from fastapi.testclient import TestClient
    from app.main import app
    for who, expected in ((other, 404), (attendee, 403), (TestClient(app), 401)):
        body = {"description": "Hack", "planned": 1}
        assert who.get(f"/api/events/{e['id']}/budget").status_code == expected
        assert who.put(f"/api/events/{e['id']}/budget", json={"limit": 1}).status_code == expected
        assert who.post(f"/api/events/{e['id']}/budget/items", json=body).status_code == expected
        assert who.put(f"/api/budget/items/{item['id']}", json=body).status_code == expected
        assert who.delete(f"/api/budget/items/{item['id']}").status_code == expected
    assert other.get("/api/budget").json()["events"] == []
    assert attendee.get("/api/budget").status_code == 403
    assert get(owner, e)["summary"]["planned_expense"] == 100
    shown = next(x for x in attendee.get("/api/public/events").json() if x["id"] == e["id"])
    assert not any("budget" in key for key in shown), "attendees never see money"


def test_overview_totals_and_cancelled_events():
    c = organizer()
    a, b, plain = make(c, "Alpha"), make(c, "Beta"), make(c, "No budget")
    limit(c, a, 100)
    line(c, a, planned=150)
    limit(c, b, 500)
    line(c, b, planned=300, actual=40)
    line(c, b, planned=200)
    line(c, plain, planned=1000)
    line(c, plain, kind="income", planned=50)
    r = c.get("/api/budget").json()
    t = r["totals"]
    assert r["currency"] == "PHP" and len(r["events"]) == 3
    assert (t["budgeted_events"], t["limit"], t["remaining"], t["over_budget"]) == (2, 600, 210, 1)
    assert (t["forecast_expense"], t["forecast_income"], t["forecast_net"]) == (1390, 50, -1340)
    assert c.patch(f"/api/events/{b['id']}", json={"status": "Cancelled"}).status_code == 200
    row = next(x for x in c.get("/api/budget").json()["events"] if x["id"] == b["id"])
    assert (row["planned_expense"], row["forecast_expense"], row["awaiting_actual"]) == (500, 40, 0)
    after = c.get("/api/budget").json()["totals"]
    assert (after["budgeted_events"], after["limit"], after["remaining"]) == (1, 100, -50), "a cancelled budget isn't money left"


def test_editing_an_event_keeps_its_budget_and_deleting_removes_the_lines():
    c = organizer()
    e = make(c)
    limit(c, e, 250)
    line(c, e, planned=10)
    assert c.patch(f"/api/events/{e['id']}", json={"title": "Renamed"}).status_code == 200
    full = {"title": "Renamed again", "starts_at": iso(days=31), "capacity": 10}
    assert c.put(f"/api/events/{e['id']}", json=full).status_code == 200
    assert get(c, e)["summary"]["limit"] == 250
    assert c.delete(f"/api/events/{e['id']}").status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(func.count(models.BudgetItem.id)).where(models.BudgetItem.event_id == e["id"])) == 0


def test_over_budget_alert_on_today():
    c = organizer()
    e = make(c, "Costly")
    limit(c, e, 100)
    line(c, e, planned=100)

    def alerts():
        return [i for i in c.get("/api/insights").json() if i["kind"] == "over_budget"]
    assert alerts() == []
    line(c, e, planned=1250.5)
    found = alerts()
    assert len(found) == 1 and found[0]["event_ids"] == [e["id"]]
    assert "PHP 1,250.50 over" in found[0]["detail"]
    c.patch(f"/api/events/{e['id']}", json={"status": "Cancelled"})
    assert alerts() == []


def test_assistant_can_read_only_its_own_organizers_budget():
    c, other = organizer(), organizer()
    e = make(c, "Assistant Budget")
    limit(c, e, 100)
    line(c, e, planned=60, notes="private note")
    me, them = c.get("/api/auth/me").json()["id"], other.get("/api/auth/me").json()["id"]
    with SessionLocal() as db:
        one = ai.run_tool(db, me, "get_budget", {"event_id": str(e["id"])}, timezone.utc, [])
        assert one["summary"]["remaining"] == 40 and "notes" not in one["lines"][0]
        assert ai.run_tool(db, me, "get_budget", {}, timezone.utc, [])["events"][0]["title"] == "Assistant Budget"
        assert "error" in ai.run_tool(db, them, "get_budget", {"event_id": e["id"]}, timezone.utc, [])
        assert ai.run_tool(db, them, "get_budget", {}, timezone.utc, [])["events"] == []


def test_older_database_gets_the_budget_column_and_table(tmp_path):
    """The upgrade path: a database from before this feature keeps its events."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    from sqlalchemy import create_engine, inspect, text

    url = f"sqlite:///{(tmp_path / 'old.db').as_posix()}"
    env = {**os.environ, "DATABASE_URL": url}
    backend = Path(__file__).resolve().parents[1]

    def start():
        subprocess.run([sys.executable, "-c", "from app.database import init_db; init_db()"], cwd=backend, env=env, check=True)
    start()
    engine = create_engine(url)
    with engine.begin() as db:
        db.execute(text("DROP TABLE budget_items"))
        db.execute(text("ALTER TABLE events DROP COLUMN budget_limit_cents"))
        db.execute(text("INSERT INTO events (title, category, description, venue, starts_at, capacity, status, created_at) "
                        "VALUES ('Old', 'General', '', '', '2030-01-01 00:00:00', 5, 'Upcoming', '2029-01-01 00:00:00')"))
    start()
    start()  # running it twice is harmless
    found = inspect(engine)
    assert "budget_items" in found.get_table_names()
    assert "budget_limit_cents" in {col["name"] for col in found.get_columns("events")}
    with engine.connect() as db:
        assert db.execute(text("SELECT title, budget_limit_cents FROM events")).all() == [("Old", None)]
    engine.dispose()
