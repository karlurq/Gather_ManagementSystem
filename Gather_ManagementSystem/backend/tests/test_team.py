"""Event teams through the real API: who handles what, and the rules around it.

Run from backend/:  python -m pytest tests/test_team.py -q
"""
from datetime import datetime, timedelta, timezone
from itertools import count

from sqlalchemy import select, text

from test_api import account, app  # noqa: F401  (test_api sets up the throwaway database)

_n = count(1)


def organizer():
    return account(email=f"team{next(_n)}@example.com", name="Team Owner")


def crew_account(role="attendee", name="Crew Person"):
    return account(role, f"crew{next(_n)}@example.com", name)


def when(day, hour=9):
    return f"2032-05-{day:02d}T{hour:02d}:00:00Z"


def soon(**delta):
    return (datetime.now(timezone.utc) + timedelta(**delta)).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def ok(response, status=None):
    assert response.status_code == (status or response.status_code) and response.status_code < 300, response.text
    return response.json()


def fails(response, status, words=""):
    assert response.status_code == status, response.text
    assert words.lower() in response.json()["detail"].lower(), response.json()
    return response.json()["detail"]


def event(c, title="Summit", start=when(10), end=when(10, 17), **kw):
    return ok(c.post("/api/events", json={"title": title, "starts_at": start, "ends_at": end, "capacity": 50, **kw}), 201)


def member(c, name, **kw):
    return ok(c.post("/api/team", json={"full_name": name, **kw}), 201)


def team_of(c, e):
    return ok(c.get(f"/api/events/{e['id']}/team"))


def role(c, e, name="Registration", **kw):
    plan = ok(c.post(f"/api/events/{e['id']}/roles", json={"name": name, **kw}), 201)
    return next(r for r in plan["roles"] if r["name"] == name)


def find_role(plan, name):
    return next(r for r in plan["roles"] if r["name"] == name)


def assign(c, r, m, duty="primary"):
    return c.post(f"/api/roles/{r['id']}/assignments", json={"member_id": m["id"], "duty": duty})


def assigned(c, r, m, duty="primary"):
    plan = ok(assign(c, r, m, duty), 201)
    return next(a for x in plan["roles"] if x["id"] == r["id"] for a in x["assignments"] if a["member_id"] == m["id"])


def task(c, e, title="Print badges", **kw):
    plan = ok(c.post(f"/api/events/{e['id']}/tasks", json={"title": title, **kw}), 201)
    return next(t for t in plan["tasks"] if t["title"] == title)


def test_organizers_cannot_join_a_team_with_a_code():
    """Organizers assign duties and roles; they are never assigned any, so a team code is refused for them."""
    owner = organizer()
    m = member(owner, "Dana Cruz")
    other_org = account("organizer", f"boss{next(_n)}@example.com", "Another Boss")
    fails(other_org.post("/api/my/duties/join", json={"code": m["invite_code"]}), 403, "assign duties")
    # the code is untouched, so the real team member can still use it
    ok(crew_account(name="Dana Cruz").post("/api/my/duties/join", json={"code": m["invite_code"]}))


def linked(c, name="Maria Santos", **kw):
    """A team member with their own signed-in account."""
    m = member(c, name, **kw)
    who = crew_account(name=name)
    ok(who.post("/api/my/duties/join", json={"code": m["invite_code"]}))
    return m, who


def notices(who):
    return ok(who.get("/api/notifications"))["items"]


# ---------- the team directory ----------

def test_members_are_private_to_their_organizer():
    a, b = organizer(), organizer()
    m = member(a, "  Ana Cruz ", email="Ana@Example.com", phone="0917", notes="private")
    assert m["full_name"] == "Ana Cruz" and m["email"] == "ana@example.com" and m["linked"] is False
    assert len(m["invite_code"]) == 10
    assert [x["full_name"] for x in ok(a.get("/api/team"))] == ["Ana Cruz"]
    assert ok(b.get("/api/team")) == []
    fails(b.put(f"/api/team/{m['id']}", json={"full_name": "Hijack"}), 404)
    fails(b.delete(f"/api/team/{m['id']}"), 404)
    fails(b.post(f"/api/team/{m['id']}/invite"), 404)
    fails(a.post("/api/team", json={"full_name": "Other", "email": "ana@example.com"}), 409, "already")
    fails(a.post("/api/team", json={"full_name": "ana  cruz"}), 409, "already")
    fails(a.post("/api/team", json={"full_name": "Bo Lim", "email": "nope"}), 422, "email")
    attendee = crew_account()
    for r in (attendee.get("/api/team"), attendee.post("/api/team", json={"full_name": "Zed"}),
              attendee.get("/api/role-templates")):
        fails(r, 403)


def test_a_member_with_work_is_archived_not_deleted():
    c = organizer()
    e, m, spare = event(c), member(c, "Ben Reyes"), member(c, "Spare Person")
    r = role(c, e)
    a = assigned(c, r, m)
    fails(c.delete(f"/api/team/{m['id']}"), 409, "archive")
    ok(c.put(f"/api/team/{m['id']}", json={"full_name": "Ben Reyes", "active": False}))
    fails(assign(c, role(c, e, "Venue"), m), 400, "archived")
    assert find_role(team_of(c, e), "Registration")["assignments"][0]["id"] == a["id"]  # old work stays
    ok(c.delete(f"/api/team/{spare['id']}"))


# ---------- roles ----------

def test_role_details_shift_and_reporting_chain():
    c = organizer()
    e = event(c)
    boss = role(c, e, "Event Director")
    r = role(c, e, "Check-in", area="Guest services", headcount=2, location="Main door",
             responsibilities="Scan tickets\nHelp walk-ins", reports_to_id=boss["id"],
             starts_at=when(10, 7), ends_at=when(10, 12))
    assert r["custom_shift"] and r["starts_at"] == when(10, 7) and r["reports_to"] == "Event Director"
    assert boss["custom_shift"] is False and boss["starts_at"] == when(10) and boss["ends_at"] == when(10, 17)
    url = f"/api/events/{e['id']}/roles"
    fails(c.post(url, json={"name": "check-in"}), 409, "already has a role")
    fails(c.post(url, json={"name": "Half", "starts_at": when(10)}), 422, "both")
    fails(c.post(url, json={"name": "Back", "starts_at": when(10, 12), "ends_at": when(10, 8)}), 422, "after")
    fails(c.post(url, json={"name": "Early", "starts_at": when(1), "ends_at": when(1, 12)}), 422, "7 days")
    fails(c.post(url, json={"name": "Lost", "reports_to_id": 999999}), 404)
    # A circle: the director cannot answer to someone who answers to the director.
    fails(c.put(f"/api/roles/{boss['id']}", json={"name": "Event Director", "reports_to_id": r["id"]}), 400, "circle")
    fails(c.put(f"/api/roles/{boss['id']}", json={"name": "Event Director", "reports_to_id": boss["id"]}), 400, "circle")


def test_deleting_a_middle_role_keeps_the_chain_and_flags_its_tasks():
    c = organizer()
    e = event(c)
    top = role(c, e, "Director")
    mid = role(c, e, "Operations", reports_to_id=top["id"])
    role(c, e, "Technical", reports_to_id=mid["id"])
    m = member(c, "Cara Dizon")
    assigned(c, mid, m)
    task(c, e, "Order chairs", role_id=mid["id"], member_id=m["id"])
    plan = ok(c.delete(f"/api/roles/{mid['id']}"))
    assert find_role(plan, "Technical")["reports_to"] == "Director"
    t = plan["tasks"][0]
    assert t["role_id"] is None and t["member_id"] is None and t["owned"] is False
    assert plan["summary"]["unowned"] == 1


def test_templates_build_a_complete_plan_once():
    c = organizer()
    e = event(c)
    names = [t["key"] for t in ok(c.get("/api/role-templates"))]
    assert names == ["essential", "workshop", "conference"]
    role(c, e, "Event Director", responsibilities="mine")
    plan = ok(c.post(f"/api/events/{e['id']}/team/template", json={"template": "conference"}), 201)
    assert len(plan["roles"]) == 11
    assert find_role(plan, "Event Director")["responsibilities"] == "mine"  # existing roles are left alone
    assert find_role(plan, "Technical & AV")["reports_to"] == "Venue & Logistics"
    assert find_role(plan, "Venue & Logistics")["starts_at"] == when(10, 6)
    assert all(t["role"] and t["due_at"] for t in plan["tasks"])
    assert plan["summary"]["unfilled"] == 12 and plan["summary"]["readiness"] == 0
    fails(c.post(f"/api/events/{e['id']}/team/template", json={"template": "essential"}), 409, "already")


def test_short_notice_template_tasks_are_not_born_overdue():
    c = organizer()
    e = event(c, start=soon(days=1), end=soon(days=1, hours=3))
    plan = ok(c.post(f"/api/events/{e['id']}/team/template", json={"template": "conference"}), 201)
    assert plan["summary"]["overdue"] == 0


# ---------- assigning ----------

def test_headcount_and_backups():
    c = organizer()
    e = event(c)
    r = role(c, e)
    first, second = member(c, "Dan One"), member(c, "Eva Two")
    a = assigned(c, r, first)
    assert a["duty"] == "primary" and a["status"] == "pending"
    fails(assign(c, r, first), 409, "already listed")
    fails(assign(c, r, second), 409, "already has")
    b = assigned(c, r, second, "backup")
    fails(c.patch(f"/api/assignments/{b['id']}", json={"duty": "primary"}), 409, "already has")
    ok(c.patch(f"/api/assignments/{a['id']}", json={"status": "declined"}))
    plan = ok(c.patch(f"/api/assignments/{b['id']}", json={"duty": "primary"}))
    assert plan["summary"]["unfilled"] == 0 and plan["summary"]["declined"] == 1
    # The first person can't come back into a place that is taken.
    fails(c.patch(f"/api/assignments/{a['id']}", json={"status": "confirmed"}), 409, "already has")
    fails(c.put(f"/api/roles/{r['id']}", json={"name": r["name"], "headcount": 0}), 422)
    extra = member(c, "Fe Three")
    ok(c.put(f"/api/roles/{r['id']}", json={"name": r["name"], "headcount": 2}))
    assigned(c, r, extra)
    fails(c.put(f"/api/roles/{r['id']}", json={"name": r["name"], "headcount": 1}), 400, "lowering")


def test_nobody_is_booked_on_two_events_at_once():
    c = organizer()
    one = event(c, "Morning Fair", when(12, 9), when(12, 12))
    two = event(c, "Clash Talk", when(12, 11), when(12, 14))
    later = event(c, "Afternoon", when(12, 12), when(12, 15))
    m, other = member(c, "Gil Ramos"), member(c, "Hana Sy")
    first = role(c, one, "Host")
    assigned(c, first, m)
    assigned(c, role(c, one, "Sound"), m)  # two hats on one event is fine
    clash_role = role(c, two, "Host")
    assert str(m["id"]) in clash_role["busy"]
    fails(assign(c, clash_role, m), 409, "Morning Fair")
    backup = assigned(c, clash_role, m, "backup")  # standing by is allowed
    fails(c.patch(f"/api/assignments/{backup['id']}", json={"duty": "primary"}), 409, "Morning Fair")
    assigned(c, role(c, later, "Host"), m)  # back to back is fine
    # A shift that reaches into the other event counts too.
    far = event(c, "Evening", when(12, 18), when(12, 20))
    early = role(c, far, "Setup", starts_at=when(12, 11), ends_at=when(12, 20))
    fails(assign(c, early, m), 409, "already on duty")
    setup = role(c, far, "Setup late", starts_at=when(12, 17), ends_at=when(12, 20))
    assigned(c, setup, m)
    fails(c.put(f"/api/roles/{setup['id']}", json={"name": "Setup late", "starts_at": when(12, 11), "ends_at": when(12, 20)}),
          409, "already on duty")
    assert find_role(team_of(c, far), "Setup late")["starts_at"] == when(12, 17)  # nothing was saved
    assigned(c, role(c, two, "Door"), other)


def test_moving_an_event_into_a_clash_is_refused_and_cancelled_events_free_people():
    c = organizer()
    one = event(c, "Fixed", when(14, 9), when(14, 12))
    two = event(c, "Movable", when(15, 9), when(15, 12))
    m = member(c, "Ivan Tan")
    assigned(c, role(c, one, "Host"), m)
    assigned(c, role(c, two, "Host"), m)
    fails(c.patch(f"/api/events/{two['id']}", json={"starts_at": when(14, 10), "ends_at": when(14, 13)}), 409, "Ivan Tan")
    assert ok(c.get(f"/api/events/{two['id']}"))["starts_at"] == when(15, 9)
    ok(c.patch(f"/api/events/{two['id']}", json={"status": "Cancelled"}))
    third = event(c, "Third", when(15, 9), when(15, 12))
    assigned(c, role(c, third, "Host"), m)
    fails(c.patch(f"/api/events/{two['id']}", json={"status": "Upcoming"}), 409, "Third")
    fails(assign(c, role(c, two, "Door"), member(c, "Jo Uy")), 400, "cancelled")


# ---------- accounts and the member's own view ----------

def test_invite_code_links_one_account_once():
    c = organizer()
    m = member(c, "Kim Go", notes="owes me money")
    who = crew_account()
    assert ok(who.get("/api/my/duties")) == {"teams": [], "events": []}
    fails(who.post("/api/my/duties/join", json={"code": "WRONGCODE1"}), 404)
    code = m["invite_code"]
    assert "joined" in ok(who.post("/api/my/duties/join", json={"code": f" {code[:5].lower()}-{code[5:]} "}))["message"]
    fresh = ok(c.get("/api/team"))[0]
    assert fresh["linked"] is True and fresh["invite_code"] is None
    fails(crew_account().post("/api/my/duties/join", json={"code": code}), 404)  # single use
    second = member(c, "Kim Again")
    fails(who.post("/api/my/duties/join", json={"code": second["invite_code"]}), 409, "already")
    reset = ok(c.post(f"/api/team/{m['id']}/invite"))
    assert reset["linked"] is False and reset["invite_code"] != code
    assert ok(who.get("/api/my/duties"))["events"] == []


def test_an_archived_member_cannot_join():
    c = organizer()
    m = member(c, "Lea Ong", active=False)
    fails(crew_account().post("/api/my/duties/join", json={"code": m["invite_code"]}), 404)


def test_member_sees_their_duty_and_nothing_private():
    c = organizer()
    e = event(c, venue="Town Hall", description="d")
    ok(c.put(f"/api/events/{e['id']}/budget", json={"limit": "999"}))
    ok(c.post("/api/attendees", json={"event_id": e["id"], "full_name": "Secret Guest", "email": "guest@example.com"}), 201)
    ok(c.post(f"/api/events/{e['id']}/sessions", json={"title": "Keynote", "starts_at": when(10), "ends_at": when(10, 10)}), 201)
    m, who = linked(c, "Mia Lopez", notes="private note")
    boss_m = member(c, "Boss Person", phone="0999")
    boss = role(c, e, "Director")
    assigned(c, boss, boss_m)
    r = role(c, e, "Check-in", reports_to_id=boss["id"], responsibilities="Scan tickets", location="Door A")
    assigned(c, r, m)
    task(c, e, "Test scanner", role_id=r["id"])
    task(c, e, "Not mine", role_id=boss["id"])
    data = ok(who.get("/api/my/duties"))
    assert data["teams"][0]["name"] == "Mia Lopez"
    [mine] = data["events"]
    [duty] = mine["duties"]
    assert duty["role"] == "Check-in" and duty["location"] == "Door A" and duty["status"] == "pending"
    assert duty["reports_to"] == "Director" and duty["reports_to_contacts"] == [{"name": "Boss Person", "phone": "0999"}]
    assert [t["title"] for t in mine["tasks"]] == ["Test scanner"]
    assert [s["title"] for s in mine["agenda"]] == ["Keynote"] and len(mine["team"]) == 2
    raw = who.get("/api/my/duties").text
    for secret in ("Secret Guest", "guest@example.com", "private note", "999.0", "budget", "invite_code"):
        assert secret not in raw
    # Linking gives no organizer powers.
    fails(who.get(f"/api/events/{e['id']}/team"), 403)
    fails(who.get("/api/attendees"), 403)


def test_confirm_decline_and_the_organizer_is_told():
    c = organizer()
    e = event(c)
    m, who = linked(c, "Nico Paz", phone="0917")
    r = role(c, e)
    a = assigned(c, r, m)
    t = task(c, e, "Count chairs", role_id=r["id"], member_id=m["id"])
    assert any(n["kind"] == "duty_assigned" for n in notices(who))
    assert any(n["kind"] == "task_assigned" for n in notices(who))
    stranger = crew_account()
    fails(stranger.put(f"/api/my/assignments/{a['id']}", json={"status": "confirmed"}), 404)
    fails(stranger.put(f"/api/my/tasks/{t['id']}", json={"status": "done"}), 404)
    ok(who.put(f"/api/my/assignments/{a['id']}", json={"status": "confirmed"}))
    assert team_of(c, e)["summary"]["confirmed"] == 1
    after = ok(who.put(f"/api/my/assignments/{a['id']}", json={"status": "declined", "reason": "Family trip"}))
    assert after["events"][0]["tasks"] == [] and after["events"][0]["team"] == []
    plan = team_of(c, e)
    assert plan["roles"][0]["assignments"][0]["decline_reason"] == "Family trip"
    assert plan["tasks"][0]["member_id"] is None and plan["summary"]["uncovered_declines"] == ["Registration"]
    told = [n for n in notices(c) if n["kind"] == "duty_declined"]
    assert told and "Family trip" in told[0]["body"]
    assert any(i["kind"] == "team_declined" for i in ok(c.get("/api/insights")))


def test_task_progress_is_limited_to_the_right_person():
    c = organizer()
    e = event(c)
    m, who = linked(c, "Ola Diaz")
    n, other = linked(c, "Pia Mora")
    r = role(c, e, headcount=2)
    assigned(c, r, m)
    assigned(c, r, n)
    shared = task(c, e, "Shared job", role_id=r["id"])
    named = task(c, e, "Pia only", role_id=r["id"], member_id=n["id"])
    fails(who.put(f"/api/my/tasks/{named['id']}", json={"status": "done"}), 404)
    fails(who.put(f"/api/my/tasks/{shared['id']}", json={"status": "blocked"}), 422, "blocking")
    ok(who.put(f"/api/my/tasks/{shared['id']}", json={"status": "blocked", "note": "No key"}))
    assert team_of(c, e)["summary"]["blocked"] == 1
    assert any(x["kind"] == "task_blocked" and "No key" in x["body"] for x in notices(c))
    ok(other.put(f"/api/my/tasks/{named['id']}", json={"status": "done"}))
    done = next(t for t in team_of(c, e)["tasks"] if t["id"] == named["id"])
    assert done["status"] == "done" and done["completed_at"]


def test_tasks_need_someone_on_the_event():
    c = organizer()
    e, elsewhere = event(c), event(c, "Elsewhere", when(20), when(20, 12))
    outsider = member(c, "Quin Roa")
    foreign = role(c, elsewhere)
    url = f"/api/events/{e['id']}/tasks"
    fails(c.post(url, json={"title": "Job", "member_id": outsider["id"]}), 400, "role on this event")
    fails(c.post(url, json={"title": "Job", "role_id": foreign["id"]}), 404)
    fails(c.post(url, json={"title": "Job", "status": "blocked"}), 422, "blocking")
    t = task(c, e, "Late one", due_at="2020-01-01T00:00:00Z")
    assert t["overdue"] is True and t["owned"] is False
    plan = ok(c.put(f"/api/tasks/{t['id']}", json={"title": "Late one", "status": "done"}))
    assert plan["summary"]["done"] == 1 and plan["summary"]["overdue"] == 0
    stranger = organizer()
    fails(stranger.put(f"/api/tasks/{t['id']}", json={"title": "x y"}), 404)
    fails(stranger.delete(f"/api/tasks/{t['id']}"), 404)
    fails(stranger.get(f"/api/events/{e['id']}/team"), 404)
    fails(stranger.delete(f"/api/roles/{foreign['id']}"), 404)
    assert ok(c.delete(f"/api/tasks/{t['id']}"))["tasks"] == []


def test_another_organizers_member_cannot_be_assigned():
    a, b = organizer(), organizer()
    theirs = member(b, "Rey Sol")
    mine = role(a, event(a))
    fails(assign(a, mine, theirs), 404)


# ---------- changes to the event ----------

def test_moving_an_event_moves_shifts_and_deadlines_and_asks_again():
    c = organizer()
    e = event(c, start=when(22, 9), end=when(22, 17))
    m, who = linked(c, "Sam Ito")
    setup = role(c, e, "Setup", starts_at=when(22, 7), ends_at=when(22, 17))
    a = assigned(c, setup, m)
    task(c, e, "Open doors", role_id=setup["id"], due_at=when(21, 9))
    ok(who.put(f"/api/my/assignments/{a['id']}", json={"status": "confirmed"}))
    ok(c.patch(f"/api/events/{e['id']}", json={"title": "Renamed only"}))
    assert team_of(c, e)["roles"][0]["assignments"][0]["status"] == "confirmed"
    ok(c.patch(f"/api/events/{e['id']}", json={"starts_at": when(23, 9), "ends_at": when(23, 19)}))
    plan = team_of(c, e)
    r = plan["roles"][0]
    assert (r["starts_at"], r["ends_at"]) == (when(23, 7), when(23, 19))
    assert r["assignments"][0]["status"] == "pending" and plan["tasks"][0]["due_at"] == when(22, 9)
    assert any(n["kind"] == "duty_changed" for n in notices(who))


def test_seconds_lost_by_the_edit_form_do_not_reset_confirmations():
    c = organizer()
    e = event(c, start="2032-05-26T09:00:30Z", end="2032-05-26T17:00:30Z")
    r = role(c, e, "Setup", starts_at="2032-05-26T07:00:00Z", ends_at="2032-05-26T17:00:30Z")
    a = assigned(c, r, member(c, "Yan Co"))
    ok(c.patch(f"/api/assignments/{a['id']}", json={"status": "confirmed"}))
    ok(c.patch(f"/api/events/{e['id']}", json={"starts_at": when(26), "ends_at": when(26, 17), "title": "Same time"}))
    after = team_of(c, e)["roles"][0]
    assert after["assignments"][0]["status"] == "confirmed" and after["starts_at"] == "2032-05-26T07:00:00Z"


def test_a_reopened_task_for_someone_who_left_counts_as_unowned():
    c = organizer()
    e = event(c)
    r = role(c, e)
    m = member(c, "Zed Yu")
    a = assigned(c, r, m)
    t = task(c, e, "Wrap up", member_id=m["id"], status="done")
    ok(c.delete(f"/api/assignments/{a['id']}"))
    plan = ok(c.put(f"/api/tasks/{t['id']}", json={"title": "Wrap up", "member_id": m["id"], "status": "todo"}))
    assert plan["tasks"][0]["owned"] is False and plan["summary"]["unowned"] == 1


def test_cancel_and_delete_tell_the_team_and_leave_nothing_behind():
    c = organizer()
    e = event(c)
    m, who = linked(c, "Tia Wu")
    boss = role(c, e, "Director")
    r = role(c, e, "Door", reports_to_id=boss["id"])
    assigned(c, r, m)
    task(c, e, "Job", role_id=r["id"], member_id=m["id"])
    ok(c.patch(f"/api/events/{e['id']}", json={"status": "Cancelled"}))
    assert any(n["kind"] == "duty_cancelled" for n in notices(who))
    ok(c.delete(f"/api/events/{e['id']}"))
    assert ok(who.get("/api/my/duties"))["events"] == []
    from app import models
    from app.database import SessionLocal
    with SessionLocal() as db:
        assert not db.scalars(select(models.EventRole).where(models.EventRole.event_id == e["id"])).all()
        assert not db.scalars(select(models.EventTask).where(models.EventTask.event_id == e["id"])).all()
        assert not db.scalars(select(models.RoleAssignment).where(models.RoleAssignment.member_id == m["id"])).all()
    ok(c.delete(f"/api/team/{m['id']}"))


def test_deleting_works_with_foreign_keys_enforced():
    """PostgreSQL enforces foreign keys; SQLite only does when asked. Delete in a valid order."""
    from sqlalchemy import event as sa_event
    from app.database import engine

    def enforce(conn, *_):
        conn.execute("PRAGMA foreign_keys=ON")

    c = organizer()
    e = event(c)
    m = member(c, "Uma Lee")
    top = role(c, e, "Top")
    mid = role(c, e, "Mid", reports_to_id=top["id"])
    low = role(c, e, "Low", reports_to_id=mid["id"])
    assigned(c, low, m)
    assigned(c, mid, m)
    task(c, e, "Job one", role_id=low["id"], member_id=m["id"])
    task(c, e, "Job two", role_id=mid["id"])
    engine.dispose()
    sa_event.listen(engine, "connect", enforce)
    try:
        with engine.connect() as conn:
            assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1
        ok(c.delete(f"/api/roles/{mid['id']}"))
        ok(c.delete(f"/api/events/{e['id']}"))
    finally:
        sa_event.remove(engine, "connect", enforce)
        engine.dispose()


def test_reminder_for_a_duty_starting_soon_is_sent_once():
    c = organizer()
    e = event(c, start=soon(hours=5), end=soon(hours=7))
    m, who = linked(c, "Vic Ang")
    assigned(c, role(c, e), m)
    for _ in range(2):
        found = [n for n in notices(who) if n["kind"] == "duty_reminder"]
    assert len(found) == 1


def test_today_flags_gaps():
    c = organizer()
    e = event(c, "Near event", start=soon(days=2), end=soon(days=2, hours=3), description="d", venue="v")
    assert any(i["kind"] == "no_team" for i in ok(c.get("/api/insights")))
    r = role(c, e, headcount=3)
    kinds = {i["kind"]: i for i in ok(c.get("/api/insights"))}
    assert "3 unfilled positions" in kinds["team_gaps"]["title"]
    assigned(c, r, member(c, "Wes Kho"))
    assert "team_unconfirmed" in {i["kind"] for i in ok(c.get("/api/insights"))}


def test_assistant_can_read_the_plan_without_contact_details():
    from zoneinfo import ZoneInfo
    from app import ai, models
    from app.database import SessionLocal
    c = organizer()
    e = event(c)
    m = member(c, "Xia Po", phone="0917-555", email="xia@example.com", notes="secret")
    r = role(c, e)
    assigned(c, r, m)
    task(c, e, "Job", role_id=r["id"], due_at=when(9))
    owner = ok(c.get("/api/auth/me"))["id"]
    with SessionLocal() as db:
        out = ai.run_tool(db, owner, "get_team", {"event_id": e["id"]}, ZoneInfo("Asia/Manila"), [])
        assert out["roles"][0]["people"] == [{"name": "Xia Po", "duty": "primary", "status": "pending"}]
        assert "5:00 PM" in out["roles"][0]["shift"]
        assert all(s not in str(out) for s in ("0917-555", "xia@example.com", "secret"))
        assert "error" in ai.run_tool(db, owner + 100000, "get_team", {"event_id": e["id"]}, ZoneInfo("UTC"), [])
