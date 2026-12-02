import secrets
from datetime import datetime, timezone
from sqlalchemy import false, true, BigInteger, String, Integer, DateTime, ForeignKey, Boolean, LargeBinary, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .database import Base


def utcnow() -> datetime:
    """Naive UTC timestamp. Every datetime in the database is UTC."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I, easy to read aloud


def new_ticket_code() -> str:
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))


def new_media_id() -> str:
    """Uploaded images are addressed by a random 128-bit id, so a link can't be guessed from another one."""
    return secrets.token_hex(16)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    email: Mapped[str] = mapped_column(String(180), nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)  # "organizer" | "attendee" | "member" (team sign-in only)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # Organizer accounts are organization accounts: one sign-in that stands for a company or for one person
    # running events under their own name. Blank on attendee and member accounts.
    org_name: Mapped[str] = mapped_column(String(160), nullable=False, default="", server_default="")
    org_type: Mapped[str] = mapped_column(String(20), nullable=False, default="", server_default="")  # "individual" | "company"
    # Light account customization, available to every account type. `avatar_id` points at a Media row but is
    # deliberately not a foreign key (users and media would point at each other); accounts.py keeps them in step.
    avatar_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    accent: Mapped[str] = mapped_column(String(20), nullable=False, default="", server_default="")  # a key of schemas.ACCENTS, "" = default

    @property
    def avatar_url(self) -> str | None:
        return f"/api/media/{self.avatar_id}" if self.avatar_id else None

    @property
    def host_name(self) -> str:
        """The name attendees and team members see as the host: the organization, else the person."""
        return self.org_name or self.full_name


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    user: Mapped[User] = relationship()


class Venue(Base):
    """A place an organizer reuses for events. Only that organizer can see or change it."""
    __tablename__ = "venues"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    address: Mapped[str] = mapped_column(String(240), default="")
    city: Mapped[str] = mapped_column(String(100), default="")
    capacity: Mapped[int | None] = mapped_column(Integer, nullable=True)  # None = no limit (an online room, say)
    contact_name: Mapped[str] = mapped_column(String(160), default="")
    contact_phone: Mapped[str] = mapped_column(String(40), default="")
    contact_email: Mapped[str] = mapped_column(String(180), default="")
    rental_cents: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # cost of one booking; None = unknown
    amenities: Mapped[str] = mapped_column(String(900), default="")  # comma separated, see venues.py
    notes: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)  # False = archived: hidden from the event form
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    category: Mapped[str] = mapped_column(String(80), default="General")
    description: Mapped[str] = mapped_column(Text, default="")
    # The place as text. Everything that shows an event's location reads this. When venue_id is set it always
    # holds that venue's name (kept in step by the services); otherwise it is whatever the organizer typed.
    venue: Mapped[str] = mapped_column(String(180), default="")
    # A saved venue this event books. None = a typed place (or none). Deliberately no cascade: a venue
    # that events still use cannot be deleted.
    venue_id: Mapped[int | None] = mapped_column(ForeignKey("venues.id"), nullable=True, index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    capacity: Mapped[int] = mapped_column(Integer, default=100)
    status: Mapped[str] = mapped_column(String(30), default="Upcoming")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # The most the organizer plans to spend, in cents. None = no budget set. Never shown to attendees.
    budget_limit_cents: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Admission. There is no payment step in Gather: a price is shown to attendees, collected by the organizer.
    is_free: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    price_cents: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # None when free
    # Exclusive = by invitation. Hidden from the public list; joiners need the access code (typed or scanned from its QR).
    is_exclusive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    access_code: Mapped[str | None] = mapped_column(String(20), unique=True, nullable=True)
    owner: Mapped[User | None] = relationship()
    place: Mapped[Venue | None] = relationship()  # the saved venue behind venue_id
    attendees: Mapped[list["Attendee"]] = relationship(back_populates="event", cascade="all, delete-orphan")
    sessions: Mapped[list["AgendaItem"]] = relationship(
        back_populates="event", cascade="all, delete-orphan", order_by="AgendaItem.starts_at")
    budget_items: Mapped[list["BudgetItem"]] = relationship(
        back_populates="event", cascade="all, delete-orphan", order_by="BudgetItem.id")
    # The event's team plan: who is needed (roles) and what has to be done (tasks).
    roles: Mapped[list["EventRole"]] = relationship(
        back_populates="event", cascade="all, delete-orphan", order_by="EventRole.id")
    tasks: Mapped[list["EventTask"]] = relationship(
        back_populates="event", cascade="all, delete-orphan", order_by="EventTask.id")
    # Reports team members sent to the organization (see TeamSubmission).
    submissions: Mapped[list["TeamSubmission"]] = relationship(
        back_populates="event", cascade="all, delete-orphan", order_by="TeamSubmission.id")
    # The banner and gallery photos the organizer uploaded (the bytes are only loaded when an image is served).
    images: Mapped[list["Media"]] = relationship(
        back_populates="event", cascade="all, delete-orphan", order_by=lambda: (Media.created_at, Media.id))

    @property
    def banner(self) -> "Media | None":
        return next((m for m in self.images if m.kind == "banner"), None)

    @property
    def banner_url(self) -> str | None:
        banner = self.banner
        return banner.url if banner else None

    @property
    def gallery(self) -> list["Media"]:
        return [m for m in self.images if m.kind == "gallery"]


class Media(Base):
    """An uploaded image kept in the database (so backups and the PostgreSQL option need nothing extra).

    kind "avatar"  : an account's profile picture (event_id is None). Only its owner can load it.
    kind "banner"  : the one wide picture at the top of an event.
    kind "gallery" : extra event photos.
    Replacing an image makes a new row with a new id, so a served image never changes and can be cached.
    """
    __tablename__ = "media"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_media_id)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)  # "avatar" | "banner" | "gallery"
    content_type: Mapped[str] = mapped_column(String(40), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)  # not loaded with the row: lists stay light
    event: Mapped["Event | None"] = relationship(back_populates="images")

    @property
    def url(self) -> str:
        return f"/api/media/{self.id}"


class AgendaItem(Base):
    """One slot in an event's schedule: a talk, a break, a workshop block."""
    __tablename__ = "agenda_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"), index=True)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    speaker: Mapped[str] = mapped_column(String(160), default="")
    room: Mapped[str] = mapped_column(String(120), default="")
    starts_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    event: Mapped[Event] = relationship(back_populates="sessions")
    checkins: Mapped[list["SessionCheckIn"]] = relationship(back_populates="session", cascade="all, delete-orphan")


class BudgetItem(Base):
    """One line of an event's budget: something to pay for, or money coming in. Amounts are in cents."""
    __tablename__ = "budget_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)  # "expense" | "income"
    category: Mapped[str] = mapped_column(String(60), default="Other")
    description: Mapped[str] = mapped_column(String(180), nullable=False)
    vendor: Mapped[str] = mapped_column(String(160), default="")  # who is paid, or who the money comes from
    notes: Mapped[str] = mapped_column(Text, default="")
    planned_cents: Mapped[int] = mapped_column(BigInteger, default=0)
    actual_cents: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # None = not known yet
    paid: Mapped[bool] = mapped_column(Boolean, default=False)  # paid (expense) or received (income)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    event: Mapped[Event] = relationship(back_populates="budget_items")


class TeamMember(Base):
    """Someone an organizer can give work to. Only that organizer can see or change the record.

    The person gets their duties in one of two ways, both started by the invite code:
    * Team sign-in: they enter the code on the "Team sign-in" page. Gather makes them a lightweight
      `member` account and the code stays valid as their sign-in code until the organizer renews it.
    * Existing account: they enter the code under My duties with a normal account. The code is then spent.
    Accounts are never matched by email, because email addresses aren't verified.
    """
    __tablename__ = "team_members"
    __table_args__ = (UniqueConstraint("owner_id", "user_id", name="ux_team_member_account"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    email: Mapped[str] = mapped_column(String(180), default="")
    phone: Mapped[str] = mapped_column(String(40), default="")
    skills: Mapped[str] = mapped_column(String(300), default="")
    notes: Mapped[str] = mapped_column(Text, default="")  # private to the organizer
    active: Mapped[bool] = mapped_column(Boolean, default=True)  # False = archived: can't be given new work
    # Spent (None) when an existing account joins with it. Kept for team sign-in accounts, where it is
    # the person's sign-in code. Renewing it (Disconnect account) signs the person out everywhere.
    invite_code: Mapped[str | None] = mapped_column(String(20), unique=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    assignments: Mapped[list["RoleAssignment"]] = relationship(back_populates="member")


class EventRole(Base):
    """One job on one event: what it covers, how many people it needs, when and where."""
    __tablename__ = "event_roles"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"), index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    area: Mapped[str] = mapped_column(String(60), default="General")
    responsibilities: Mapped[str] = mapped_column(Text, default="")  # one duty per line
    headcount: Mapped[int] = mapped_column(Integer, default=1)  # primary people needed
    location: Mapped[str] = mapped_column(String(120), default="")  # post or station on the day
    # Own shift times (setup before the event, say). Both None = the event's own hours.
    starts_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # The role this one answers to. None = answers to the organizer.
    reports_to_id: Mapped[int | None] = mapped_column(ForeignKey("event_roles.id"), nullable=True)
    event: Mapped[Event] = relationship(back_populates="roles")
    assignments: Mapped[list["RoleAssignment"]] = relationship(
        back_populates="role", cascade="all, delete-orphan", order_by="RoleAssignment.id")


class RoleAssignment(Base):
    """One person in one role."""
    __tablename__ = "role_assignments"
    __table_args__ = (UniqueConstraint("role_id", "member_id", name="ux_role_member"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    role_id: Mapped[int] = mapped_column(ForeignKey("event_roles.id"), index=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("team_members.id"), index=True)
    duty: Mapped[str] = mapped_column(String(10), default="primary")  # "primary" | "backup"
    status: Mapped[str] = mapped_column(String(12), default="pending")  # "pending" | "confirmed" | "declined"
    decline_reason: Mapped[str] = mapped_column(String(300), default="")
    assigned_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    role: Mapped[EventRole] = relationship(back_populates="assignments")
    member: Mapped[TeamMember] = relationship(back_populates="assignments")


class EventTask(Base):
    """A concrete thing to be done, owned by a role and optionally one named person in it."""
    __tablename__ = "event_tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"), index=True)
    role_id: Mapped[int | None] = mapped_column(ForeignKey("event_roles.id"), nullable=True, index=True)
    member_id: Mapped[int | None] = mapped_column(ForeignKey("team_members.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    details: Mapped[str] = mapped_column(Text, default="")
    phase: Mapped[str] = mapped_column(String(10), default="before")  # "before" | "during" | "after"
    due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    priority: Mapped[str] = mapped_column(String(10), default="normal")  # "low" | "normal" | "high"
    status: Mapped[str] = mapped_column(String(10), default="todo")  # "todo" | "doing" | "blocked" | "done"
    status_note: Mapped[str] = mapped_column(String(300), default="")  # why it is blocked, or how it went
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    event: Mapped[Event] = relationship(back_populates="tasks")
    role: Mapped[EventRole | None] = relationship()
    member: Mapped[TeamMember | None] = relationship()


class TeamSubmission(Base):
    """A report one team member sent to the organization for one event: "my part is ready".

    The numbers are a snapshot of what the member had confirmed and finished at that moment, so the
    organizer sees what was true when the button was pressed even if things change later.
    """
    __tablename__ = "team_submissions"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"), index=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("team_members.id"), index=True)
    note: Mapped[str] = mapped_column(String(500), default="")
    roles_confirmed: Mapped[int] = mapped_column(Integer, default=0)
    tasks_done: Mapped[int] = mapped_column(Integer, default=0)
    tasks_total: Mapped[int] = mapped_column(Integer, default=0)
    blocked: Mapped[int] = mapped_column(Integer, default=0)
    submitted_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    event: Mapped[Event] = relationship(back_populates="submissions")
    member: Mapped[TeamMember] = relationship()


class Attendee(Base):
    """A registration: one person on one event."""
    __tablename__ = "attendees"
    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    email: Mapped[str] = mapped_column(String(180), nullable=False)
    phone: Mapped[str] = mapped_column(String(40), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    # The attendee's own time zone (e.g. "Asia/Manila"), so emails show times they understand. "" = unknown (UTC).
    timezone: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(20), default="confirmed")  # "confirmed" | "waitlisted"
    ticket_code: Mapped[str | None] = mapped_column(String(20), default=new_ticket_code)
    registered_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    checked_in: Mapped[bool] = mapped_column(Boolean, default=False)
    # When they arrived (UTC). None for people checked in before arrival times were recorded.
    checked_in_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    event: Mapped[Event] = relationship(back_populates="attendees")
    session_checkins: Mapped[list["SessionCheckIn"]] = relationship(back_populates="attendee", cascade="all, delete-orphan")

    @property
    def has_account(self) -> bool:
        """True when the person registered themselves, so the app can notify them."""
        return self.user_id is not None


class SessionCheckIn(Base):
    """Proof that one person was present at one agenda session (attendance monitoring)."""
    __tablename__ = "session_checkins"
    __table_args__ = (UniqueConstraint("session_id", "attendee_id", name="ux_session_checkin"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("agenda_items.id"), index=True)
    attendee_id: Mapped[int] = mapped_column(ForeignKey("attendees.id"), index=True)
    checked_in_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    session: Mapped[AgendaItem] = relationship(back_populates="checkins")
    attendee: Mapped[Attendee] = relationship(back_populates="session_checkins")


class Notification(Base):
    """A message in one person's in-app inbox."""
    __tablename__ = "notifications"
    __table_args__ = (UniqueConstraint("user_id", "dedupe_key", name="ux_notifications_dedupe"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    body: Mapped[str] = mapped_column(Text, default="")
    # Deliberately not a foreign key: a notice about a deleted event must survive it.
    event_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    event_starts_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    event_ends_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    dismissed: Mapped[bool] = mapped_column(Boolean, default=False)
    dedupe_key: Mapped[str | None] = mapped_column(String(80), nullable=True)

    @property
    def read(self) -> bool:
        return self.read_at is not None
