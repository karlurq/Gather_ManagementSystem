import os
from pathlib import Path
from datetime import datetime
from typing import Literal
from fastapi import FastAPI, Depends, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from . import config  # noqa: F401  (loads backend/.env first)
from . import accounts, ai, auth, llm, media, models, notifications, recommendations, role_templates, schemas, services, team
from .database import get_db, init_db

init_db()

app = FastAPI(title="Gather Event Management API", version="3.6.0")
origins = ["http://localhost:5173", "http://127.0.0.1:5173"] + [
    o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


# Every error reaches the UI as {"detail": "<one readable sentence>"}.
@app.exception_handler(services.ServiceError)
async def _service_error(_: Request, exc: services.ServiceError):
    return JSONResponse({"detail": exc.message}, status_code=exc.status)


@app.exception_handler(llm.AIError)
async def _ai_error(_: Request, exc: llm.AIError):
    return JSONResponse({"detail": exc.message}, status_code=exc.status)


@app.exception_handler(RequestValidationError)
async def _validation_error(_: Request, exc: RequestValidationError):
    parts = []
    for e in exc.errors():
        field = ".".join(str(x) for x in e["loc"] if x not in ("body", "query"))
        msg = str(e["msg"]).removeprefix("Value error, ")
        parts.append(f"{field}: {msg}" if field else msg)
    return JSONResponse({"detail": "; ".join(parts) or "Some details are invalid."}, status_code=422)


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "Gather API"}


Organizer = Depends(auth.organizer)
Participant = Depends(auth.participant)


# ---------- accounts ----------

@app.post("/api/auth/register", response_model=schemas.UserOut, status_code=201)
def register(payload: schemas.RegisterRequest, response: Response, db: Session = Depends(get_db)):
    user = auth.register(db, payload)
    auth.start_session(db, user, response)
    return user


@app.post("/api/auth/login", response_model=schemas.UserOut)
def login(payload: schemas.LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    user = auth.login(db, payload, request.client.host if request.client else "")
    auth.end_session(db, request, response)
    auth.start_session(db, user, response)
    return user


@app.post("/api/auth/team-login", response_model=schemas.UserOut)
def team_login(payload: schemas.TeamLogin, request: Request, response: Response, db: Session = Depends(get_db)):
    """Team members sign in with the code the organizer gave them. No password and no sign-up."""
    user = auth.team_login(db, payload, request.client.host if request.client else "")
    auth.end_session(db, request, response)
    auth.start_session(db, user, response)
    return user


@app.post("/api/auth/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    auth.end_session(db, request, response)
    return {"message": "Signed out."}


@app.get("/api/auth/me", response_model=schemas.UserOut)
def me(user: models.User = Depends(auth.current_user)):
    return user


@app.put("/api/auth/organization", response_model=schemas.UserOut)
def update_organization(payload: schemas.OrganizationUpdate, user: models.User = Organizer, db: Session = Depends(get_db)):
    """Rename the organization or switch between a one-person and a company account."""
    return auth.update_organization(db, user, payload)


# ---------- account settings (every account type) ----------

@app.put("/api/account", response_model=schemas.UserOut)
def update_profile(payload: schemas.ProfileUpdate, user: models.User = Depends(auth.current_user), db: Session = Depends(get_db)):
    """Change your display name and accent colour."""
    return accounts.update_profile(db, user, payload)


@app.put("/api/account/avatar", response_model=schemas.UserOut)
async def set_avatar(request: Request, user: models.User = Depends(auth.current_user), db: Session = Depends(get_db)):
    """Upload a profile picture: send the image file itself as the request body (Content-Type: image/...)."""
    data = await media.read_limited(request, media.MAX_AVATAR_BYTES)
    return await run_in_threadpool(media.set_avatar, db, user, data)


@app.delete("/api/account/avatar", response_model=schemas.UserOut)
def remove_avatar(user: models.User = Depends(auth.current_user), db: Session = Depends(get_db)):
    return media.clear_avatar(db, user)


@app.get("/api/account/deletion-summary")
def deletion_summary(user: models.User = Depends(auth.current_user), db: Session = Depends(get_db)):
    """What deleting this account would remove, for the confirmation screen."""
    return accounts.deletion_summary(db, user)


@app.post("/api/account/delete")
def delete_account(payload: schemas.DeleteAccount, response: Response, user: models.User = Depends(auth.current_user),
                   db: Session = Depends(get_db)):
    """Permanently delete the signed-in account and the data that goes with it (see accounts.py)."""
    accounts.delete_account(db, user, payload)
    response.delete_cookie(auth.COOKIE, path="/")
    return {"message": "Your account was deleted."}


@app.get("/api/media/{media_id}")
def get_media(media_id: str, user: models.User = Depends(auth.current_user), db: Session = Depends(get_db)):
    """A profile picture (its owner only) or an event's banner or photo."""
    row = media.get(db, media_id)
    if row is None or not media.can_view(db, user, row):
        raise services.ServiceError(404, "Picture not found.")
    return Response(content=row.data, media_type=row.content_type, headers={
        "Cache-Control": "private, max-age=86400",   # a picture never changes: replacing it makes a new id
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Content-Disposition": "inline",
    })


@app.get("/api/auth/options")
def auth_options():
    return {"organizer_code_required": bool(os.getenv("ORGANIZER_SIGNUP_CODE", "").strip())}


# ---------- organizer overview ----------

@app.get("/api/dashboard")
def dashboard(user: models.User = Organizer, db: Session = Depends(get_db)):
    ov = services.overview(db, user.id)
    by_id = {e.id: e for e in services.list_events(db, user.id)}
    ov["events"] = [by_id[i].model_dump(mode="json") for i in ov.pop("next_event_ids")]
    return ov


@app.get("/api/insights")
def insights(user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.insights(db, user.id)


@app.get("/api/analytics")
def analytics(period: Literal["30d", "90d", "365d", "all"] = Query("90d", alias="range"), tz: str | None = Query(None, max_length=64),
              user: models.User = Organizer, db: Session = Depends(get_db)):
    """Reports and analytics. `range` picks the events by start date; `tz` (e.g. Asia/Manila) decides where each sign-up day starts."""
    return services.analytics(db, user.id, period, tz)


# ---------- events ----------

@app.get("/api/events", response_model=list[schemas.EventOut])
def list_events(user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.list_events(db, user.id)


@app.post("/api/events", response_model=schemas.EventOut, status_code=201)
def create_event(payload: schemas.EventCreate, user: models.User = Organizer, db: Session = Depends(get_db),
                 x_timezone: str | None = Header(None)):
    return services.create_event(db, user.id, payload, x_timezone)


@app.get("/api/events/{event_id}", response_model=schemas.EventOut)
def get_event(event_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.serialize_event(services.get_event(db, user.id, event_id), services.counts_by_event(db))


@app.put("/api/events/{event_id}", response_model=schemas.EventOut)
def update_event(event_id: int, payload: schemas.EventUpdate, user: models.User = Organizer, db: Session = Depends(get_db),
                 x_timezone: str | None = Header(None)):
    return services.update_event(db, user.id, event_id, payload, x_timezone)


@app.patch("/api/events/{event_id}", response_model=schemas.EventOut)
def patch_event(event_id: int, payload: schemas.EventPatch, user: models.User = Organizer, db: Session = Depends(get_db),
                x_timezone: str | None = Header(None)):
    return services.patch_event(db, user.id, event_id, payload.model_dump(exclude_unset=True), x_timezone)


@app.post("/api/events/{event_id}/access-code", response_model=schemas.EventOut)
def renew_access_code(event_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    """Make a new invitation code for an exclusive event. The old code (and its QR code) stop working."""
    return services.renew_access_code(db, user.id, event_id)


@app.delete("/api/events/{event_id}")
def delete_event(event_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    services.delete_event(db, user.id, event_id)
    return {"message": "Event deleted."}


# ---------- event banner and photos (organizers) ----------

@app.put("/api/events/{event_id}/banner", response_model=schemas.EventOut)
async def set_banner(event_id: int, request: Request, user: models.User = Organizer, db: Session = Depends(get_db)):
    """Set or replace the event's banner: send the image file itself as the request body."""
    data = await media.read_limited(request, media.MAX_EVENT_IMAGE_BYTES)
    event = await run_in_threadpool(media.set_banner, db, user.id, event_id, data)
    return services.serialize_event(event, services.counts_by_event(db))


@app.delete("/api/events/{event_id}/banner", response_model=schemas.EventOut)
def remove_banner(event_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.serialize_event(media.remove_banner(db, user.id, event_id), services.counts_by_event(db))


@app.post("/api/events/{event_id}/images", response_model=schemas.EventOut, status_code=201)
async def add_photo(event_id: int, request: Request, user: models.User = Organizer, db: Session = Depends(get_db)):
    """Add a photo to the event's gallery: send the image file itself as the request body."""
    data = await media.read_limited(request, media.MAX_EVENT_IMAGE_BYTES)
    event = await run_in_threadpool(media.add_photo, db, user.id, event_id, data)
    return services.serialize_event(event, services.counts_by_event(db))


@app.delete("/api/events/{event_id}/images/{image_id}", response_model=schemas.EventOut)
def remove_photo(event_id: int, image_id: str, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.serialize_event(media.remove_photo(db, user.id, event_id, image_id), services.counts_by_event(db))


# ---------- agenda ----------

@app.get("/api/events/{event_id}/sessions", response_model=list[schemas.SessionOut])
def list_sessions(event_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.list_sessions(db, user.id, event_id)


@app.post("/api/events/{event_id}/sessions", response_model=schemas.SessionOut, status_code=201)
def add_session(event_id: int, payload: schemas.SessionIn, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.add_session(db, user.id, event_id, payload)


@app.put("/api/sessions/{session_id}", response_model=schemas.SessionOut)
def update_session(session_id: int, payload: schemas.SessionIn, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.update_session(db, user.id, session_id, payload)


@app.delete("/api/sessions/{session_id}")
def delete_session(session_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    services.delete_session(db, user.id, session_id)
    return {"message": "Session removed."}


# ---------- budget tracking (organizers only) ----------

@app.get("/api/budget")
def budget_overview(user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.budget_overview(db, user.id)


@app.get("/api/events/{event_id}/budget")
def event_budget(event_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.event_budget(db, user.id, event_id)


@app.put("/api/events/{event_id}/budget")
def set_budget_limit(event_id: int, payload: schemas.BudgetLimitIn, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.set_budget_limit(db, user.id, event_id, payload)


@app.post("/api/events/{event_id}/budget/items", status_code=201)
def add_budget_item(event_id: int, payload: schemas.BudgetItemIn, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.add_budget_item(db, user.id, event_id, payload)


@app.put("/api/budget/items/{item_id}")
def update_budget_item(item_id: int, payload: schemas.BudgetItemIn, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.update_budget_item(db, user.id, item_id, payload)


@app.delete("/api/budget/items/{item_id}")
def delete_budget_item(item_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.delete_budget_item(db, user.id, item_id)


# ---------- venue management (organizers only) ----------

@app.get("/api/venues")
def list_venues(user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.list_venues(db, user.id)


@app.post("/api/venues", status_code=201)
def create_venue(payload: schemas.VenueIn, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.create_venue(db, user.id, payload)


# Declared before /api/venues/{venue_id} so "availability" is not read as an id.
@app.get("/api/venues/availability")
def venue_availability(starts_at: datetime, ends_at: datetime | None = None, capacity: int | None = Query(None, ge=1, le=1000000),
                       exclude_event_id: int | None = None, user: models.User = Organizer, db: Session = Depends(get_db)):
    """Which of your venues are free (and big enough) for a time. `exclude_event_id` is the event being edited."""
    return services.venue_availability(db, user.id, schemas.to_utc_naive(starts_at), schemas.to_utc_naive(ends_at), capacity, exclude_event_id)


@app.get("/api/venues/{venue_id}")
def get_venue(venue_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.get_venue(db, user.id, venue_id)


@app.put("/api/venues/{venue_id}")
def update_venue(venue_id: int, payload: schemas.VenueIn, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.update_venue(db, user.id, venue_id, payload)


@app.delete("/api/venues/{venue_id}")
def delete_venue(venue_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.delete_venue(db, user.id, venue_id)


@app.post("/api/events/{event_id}/venue/budget", status_code=201)
def add_venue_cost_to_budget(event_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    """Add the event's venue rental to its budget as a planned expense."""
    return services.add_venue_cost_to_budget(db, user.id, event_id)


# ---------- event teams: who handles what (organizers) ----------

@app.get("/api/team")
def list_team(user: models.User = Organizer, db: Session = Depends(get_db)):
    return team.list_members(db, user.id)


@app.post("/api/team", status_code=201)
def create_team_member(payload: schemas.TeamMemberIn, user: models.User = Organizer, db: Session = Depends(get_db)):
    return team.create_member(db, user.id, payload)


@app.put("/api/team/{member_id}")
def update_team_member(member_id: int, payload: schemas.TeamMemberIn, user: models.User = Organizer, db: Session = Depends(get_db)):
    return team.update_member(db, user.id, member_id, payload)


@app.delete("/api/team/{member_id}")
def delete_team_member(member_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    return team.delete_member(db, user.id, member_id)


@app.post("/api/team/{member_id}/invite")
def new_invite_code(member_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    """A new invite code for this member. Any linked account is disconnected."""
    return team.new_invite(db, user.id, member_id)


@app.post("/api/team/{member_id}/invite/email")
def email_invite(member_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    """Email this person their team code again. They need an email address and a role on an upcoming event."""
    return team.resend_invite(db, user.id, member_id)


@app.get("/api/role-templates")
def list_role_templates(_: models.User = Organizer):
    return role_templates.template_list()


@app.get("/api/events/{event_id}/team")
def event_team(event_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    return team.event_team(db, user.id, event_id)


@app.post("/api/events/{event_id}/team/template", status_code=201)
def apply_role_template(event_id: int, payload: schemas.TemplateIn, user: models.User = Organizer, db: Session = Depends(get_db)):
    return team.apply_template(db, user.id, event_id, payload.template)


@app.post("/api/events/{event_id}/roles", status_code=201)
def add_role(event_id: int, payload: schemas.EventRoleIn, user: models.User = Organizer, db: Session = Depends(get_db)):
    return team.add_role(db, user.id, event_id, payload)


@app.put("/api/roles/{role_id}")
def update_role(role_id: int, payload: schemas.EventRoleIn, user: models.User = Organizer, db: Session = Depends(get_db)):
    return team.update_role(db, user.id, role_id, payload)


@app.delete("/api/roles/{role_id}")
def delete_role(role_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    return team.delete_role(db, user.id, role_id)


@app.post("/api/roles/{role_id}/assignments", status_code=201)
def assign_member(role_id: int, payload: schemas.AssignmentIn, user: models.User = Organizer, db: Session = Depends(get_db)):
    return team.assign(db, user.id, role_id, payload)


@app.patch("/api/assignments/{assignment_id}")
def update_assignment(assignment_id: int, payload: schemas.AssignmentUpdate, user: models.User = Organizer, db: Session = Depends(get_db)):
    return team.update_assignment(db, user.id, assignment_id, payload)


@app.delete("/api/assignments/{assignment_id}")
def remove_assignment(assignment_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    return team.unassign(db, user.id, assignment_id)


@app.post("/api/events/{event_id}/tasks", status_code=201)
def add_task(event_id: int, payload: schemas.TaskIn, user: models.User = Organizer, db: Session = Depends(get_db)):
    return team.add_task(db, user.id, event_id, payload)


@app.put("/api/tasks/{task_id}")
def update_task(task_id: int, payload: schemas.TaskIn, user: models.User = Organizer, db: Session = Depends(get_db)):
    return team.update_task(db, user.id, task_id, payload)


@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    return team.delete_task(db, user.id, task_id)


# ---------- a team member's own duties (any signed-in account) ----------

@app.get("/api/my/duties")
def my_duties(user: models.User = Depends(auth.current_user), db: Session = Depends(get_db)):
    return team.my_duties(db, user)


@app.post("/api/my/duties/join")
def join_team(payload: schemas.JoinTeam, user: models.User = Depends(auth.current_user), db: Session = Depends(get_db)):
    return team.join(db, user, payload.code)


@app.post("/api/my/duties/{event_id}/submit")
def submit_report(event_id: int, payload: schemas.TeamReport, user: models.User = Depends(auth.current_user),
                  db: Session = Depends(get_db)):
    """Submit to the organization: tell the organizer your part of this event is ready."""
    return team.submit_report(db, user, event_id, payload)


@app.put("/api/my/assignments/{assignment_id}")
def answer_assignment(assignment_id: int, payload: schemas.AssignmentReply,
                      user: models.User = Depends(auth.current_user), db: Session = Depends(get_db)):
    return team.reply(db, user, assignment_id, payload)


@app.put("/api/my/tasks/{task_id}")
def task_progress(task_id: int, payload: schemas.TaskProgress,
                  user: models.User = Depends(auth.current_user), db: Session = Depends(get_db)):
    return team.progress(db, user, task_id, payload)


# ---------- attendees ----------

@app.get("/api/attendees", response_model=list[schemas.AttendeeOut])
def list_attendees(event_id: int | None = None, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.list_attendees(db, user.id, event_id)


@app.post("/api/attendees", response_model=schemas.AttendeeOut, status_code=201)
def register_attendee(payload: schemas.AttendeeCreate, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.register_attendee(db, user.id, payload)


@app.put("/api/attendees/{attendee_id}", response_model=schemas.AttendeeOut)
def update_attendee(attendee_id: int, payload: schemas.AttendeeDetails, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.update_attendee(db, user.id, attendee_id, payload)


@app.patch("/api/attendees/{attendee_id}/attendance", response_model=schemas.AttendeeOut)
def toggle_attendance(attendee_id: int, checked_in: bool | None = None, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.set_check_in(db, user.id, attendee_id, checked_in)


@app.post("/api/events/{event_id}/check-in", response_model=schemas.AttendeeOut)
def check_in_by_code(event_id: int, payload: schemas.CheckInByCode, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.check_in_by_code(db, user.id, event_id, payload.code)


# ---------- attendance monitoring ----------

@app.get("/api/events/{event_id}/attendance")
def event_attendance(event_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.attendance(db, user.id, event_id)


@app.post("/api/sessions/{session_id}/check-in")
def session_check_in(session_id: int, payload: schemas.SessionCheckInRequest, user: models.User = Organizer, db: Session = Depends(get_db)):
    if payload.attendee_id is not None:
        return services.set_session_attendance(db, user.id, session_id, payload.attendee_id, True)
    return services.session_check_in_by_code(db, user.id, session_id, payload.code or "")


@app.delete("/api/sessions/{session_id}/check-in/{attendee_id}")
def session_check_out(session_id: int, attendee_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.set_session_attendance(db, user.id, session_id, attendee_id, False)


@app.delete("/api/attendees/{attendee_id}")
def delete_attendee(attendee_id: int, user: models.User = Organizer, db: Session = Depends(get_db)):
    services.delete_attendee(db, user.id, attendee_id)
    return {"message": "Attendee removed."}


# ---------- participants ----------

@app.get("/api/public/events", response_model=list[schemas.PublicEvent])
def public_events(_: models.User = Depends(auth.current_user), db: Session = Depends(get_db)):
    return services.public_events(db)


@app.post("/api/public/events/unlock", response_model=schemas.PublicEvent)
def unlock_event(payload: schemas.UnlockRequest, user: models.User = Participant, db: Session = Depends(get_db)):
    """Joiners enter (or scan) an exclusive event's invitation code to see it and register."""
    return services.unlock_event(db, user, payload.code)


@app.post("/api/public/events/{event_id}/register", status_code=201)
def self_register(event_id: int, payload: schemas.SelfRegistration, user: models.User = Participant, db: Session = Depends(get_db)):
    a = services.self_register(db, user, event_id, payload)
    return {"id": a.id, "status": a.status, "ticket_code": a.ticket_code}


@app.get("/api/my/registrations", response_model=list[schemas.MyRegistration])
def my_registrations(user: models.User = Participant, db: Session = Depends(get_db)):
    return services.my_registrations(db, user)


@app.get("/api/my/recommendations", response_model=schemas.RecommendationList)
def my_recommendations(limit: int = Query(6, ge=1, le=12), use_ai: bool = Query(False, alias="ai"),
                       exclude: str = Query("", max_length=600, description="comma-separated event ids the person dismissed"),
                       user: models.User = Participant, db: Session = Depends(get_db)):
    """Events picked for this attendee. Fast and rule-based by default; `ai=true` lets the AI re-rank and explain them."""
    ids = [int(x) for x in exclude.split(",") if x.strip().isdecimal() and len(x.strip()) < 10]
    return recommendations.recommendations(db, user, limit, use_ai, ids)


@app.delete("/api/my/registrations/{attendee_id}")
def cancel_registration(attendee_id: int, user: models.User = Participant, db: Session = Depends(get_db)):
    services.cancel_registration(db, user, attendee_id)
    return {"message": "Registration cancelled."}


# ---------- notifications (both account types) ----------

@app.get("/api/notifications", response_model=schemas.NotificationList)
def list_notifications(user: models.User = Depends(auth.current_user), db: Session = Depends(get_db)):
    return notifications.inbox(db, user)


@app.post("/api/notifications/read-all")
def read_all_notifications(up_to: int, user: models.User = Depends(auth.current_user), db: Session = Depends(get_db)):
    notifications.mark_all_read(db, user, up_to)
    return {"message": "Marked as read."}


@app.post("/api/notifications/{notification_id}/read")
def read_notification(notification_id: int, user: models.User = Depends(auth.current_user), db: Session = Depends(get_db)):
    notifications.mark_read(db, user, notification_id)
    return {"message": "Marked as read."}


@app.delete("/api/notifications/{notification_id}")
def dismiss_notification(notification_id: int, user: models.User = Depends(auth.current_user), db: Session = Depends(get_db)):
    notifications.dismiss(db, user, notification_id)
    return {"message": "Notification dismissed."}


@app.post("/api/events/{event_id}/announcements", status_code=201)
def announce(event_id: int, payload: schemas.AnnouncementIn, user: models.User = Organizer, db: Session = Depends(get_db)):
    return services.announce(db, user.id, event_id, payload)


# ---------- AI ----------

@app.get("/api/ai/status")
def ai_status(_: models.User = Organizer):
    if not llm.enabled():
        return {"enabled": False, "model": None, "provider": None}
    s = llm.settings()
    return {"enabled": True, "model": s.model, "provider": s.label}


@app.post("/api/ai/test")
def ai_test(_: models.User = Organizer):
    llm.start("Reply with the single word OK.", [{"role": "user", "content": "Say OK"}]).step()
    s = llm.settings()
    return {"message": f"Connected to {s.label} ({s.model})."}


@app.post("/api/ai/chat")
def ai_chat(payload: schemas.ChatRequest, user: models.User = Organizer, db: Session = Depends(get_db)):
    return ai.chat(db, user.id, payload.messages, payload.timezone)


@app.post("/api/ai/event-description")
def ai_event_description(payload: schemas.DescriptionRequest, _: models.User = Organizer):
    return {"description": ai.describe_event(payload)}


@app.post("/api/ai/actions/execute")
def ai_execute(payload: schemas.ActionExecute, user: models.User = Organizer, db: Session = Depends(get_db),
               x_timezone: str | None = Header(None)):
    return ai.execute_action(db, user.id, payload, x_timezone)


# ---------- built frontend (optional): `npm run build` then one server serves everything ----------

DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if DIST.is_dir():
    if (DIST / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            return JSONResponse({"detail": "Not found."}, status_code=404)
        target = (DIST / path).resolve()
        if path and target.is_file() and DIST in target.parents:
            return FileResponse(target)
        return FileResponse(DIST / "index.html")
