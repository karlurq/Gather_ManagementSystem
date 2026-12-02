import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Literal
from zoneinfo import ZoneInfo
from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator, model_validator

from . import venues

Status = Literal["Draft", "Upcoming", "Published", "Completed", "Cancelled"]
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")


def to_utc_naive(value: datetime | None) -> datetime | None:
    """Accept aware or naive datetimes; store naive UTC (naive input is taken as UTC)."""
    if value is None:
        return None
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def iso_z(value: datetime | None) -> str | None:
    """Serialise naive-UTC datetimes with an explicit Z so browsers convert them correctly."""
    return None if value is None else value.replace(microsecond=0).isoformat() + "Z"


class EventBase(BaseModel):
    title: str = Field(min_length=2, max_length=180)
    category: str = Field(default="General", max_length=80)
    description: str = Field(default="", max_length=5000)
    venue: str = Field(default="", max_length=180)
    # A saved venue (see /api/venues). When set, `venue` is replaced by that venue's name.
    venue_id: int | None = Field(default=None, ge=1)
    starts_at: datetime
    ends_at: datetime | None = None
    capacity: int = Field(default=100, ge=1, le=100000)
    status: Status = "Upcoming"
    is_free: bool = True
    price_cents: int | None = Field(default=None, ge=0, le=10_000_000_00)  # only meaningful when not free
    is_exclusive: bool = False  # by invitation: attendees need the access code

    @field_validator("title", "category", "venue", "description", mode="before")
    @classmethod
    def _strip(cls, v: Any):
        return v.strip() if isinstance(v, str) else v

    @field_validator("starts_at", "ends_at")
    @classmethod
    def _utc(cls, v):
        return to_utc_naive(v)

    @model_validator(mode="after")
    def _order(self):
        if self.ends_at and self.ends_at < self.starts_at:
            raise ValueError("The end time must be after the start time.")
        if self.is_free:
            self.price_cents = None
        return self


class EventCreate(EventBase):
    pass


class EventUpdate(EventBase):
    pass


class EventPatch(BaseModel):
    """Partial update: only the fields that are sent are changed."""
    title: str | None = None
    category: str | None = None
    description: str | None = None
    venue: str | None = None
    venue_id: int | None = None  # send null to unlink the saved venue
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    capacity: int | None = None
    status: Status | None = None


class ImageOut(BaseModel):
    """One uploaded picture. `url` is where the browser loads it from."""
    id: str
    url: str
    model_config = ConfigDict(from_attributes=True)


class EventOut(EventBase):
    id: int
    created_at: datetime
    registered: int = 0
    checked_in: int = 0
    waitlisted: int = 0
    access_code: str | None = None  # organizer's eyes only; set while the event is exclusive
    banner_url: str | None = None   # the wide picture on top of the event (see media.py)
    gallery: list[ImageOut] = []    # extra photos
    model_config = ConfigDict(from_attributes=True)

    @field_serializer("starts_at", "ends_at", "created_at")
    def _ser(self, v):
        return iso_z(v)


def _clean_email(v: Any) -> str:
    v = v.strip().lower() if isinstance(v, str) else v
    if not isinstance(v, str) or not EMAIL_RE.match(v):
        raise ValueError("Enter a valid email address, like name@example.com.")
    return v


def _strip_text(v: Any):
    return v.strip() if isinstance(v, str) else v


def _known_zone(v: Any) -> str:
    """A valid IANA time zone name, or "" (an unknown zone must never block a registration)."""
    if not isinstance(v, str) or not v.strip():
        return ""
    try:
        ZoneInfo(v.strip())
        return v.strip()
    except Exception:
        return ""


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=160)
    email: str = Field(max_length=180)
    password: str = Field(min_length=8, max_length=128)
    role: Literal["organizer", "attendee"] = "attendee"
    organizer_code: str = Field(default="", max_length=100)
    # Organizers register an organization (a company or team) and must name it. full_name is then the event leader's name.
    org_name: str = Field(default="", max_length=160)

    _name = field_validator("full_name", "org_name", mode="before")(_strip_text)
    _email = field_validator("email", mode="before")(_clean_email)


class LoginRequest(BaseModel):
    email: str = Field(max_length=180)
    password: str = Field(min_length=1, max_length=128)

    _email = field_validator("email", mode="before")(_clean_email)


# Accent colours an account can pick for its own screens (the colours themselves live in frontend/src/accent.ts).
# "" is the default look. "plum" is the retired purple default: still accepted so old accounts load, no longer offered.
ACCENTS = ("plum", "ocean", "teal", "rose", "amber", "forest")


class UserOut(BaseModel):
    id: int
    full_name: str
    email: str
    role: str
    org_name: str = ""
    org_type: str = ""
    avatar_url: str | None = None
    accent: str = ""  # "" = the default look
    model_config = ConfigDict(from_attributes=True)


class ProfileUpdate(BaseModel):
    """The slight customization every account type has: a display name and an accent colour."""
    full_name: str = Field(min_length=2, max_length=160)
    accent: Literal["", "plum", "ocean", "teal", "rose", "amber", "forest"] = ""

    _name = field_validator("full_name", mode="before")(_strip_text)


class DeleteAccount(BaseModel):
    """Deleting an account asks for the password (accounts that have one) and the word DELETE."""
    password: str = Field(default="", max_length=128)
    confirm: str = Field(default="", max_length=20)


class OrganizationUpdate(BaseModel):
    org_name: str = Field(min_length=2, max_length=160)

    _name = field_validator("org_name", mode="before")(_strip_text)


class AttendeeDetails(BaseModel):
    full_name: str = Field(min_length=2, max_length=160)
    email: str = Field(max_length=180)
    phone: str = Field(default="", max_length=40)
    notes: str = Field(default="", max_length=1000)

    _text = field_validator("full_name", "phone", "notes", mode="before")(_strip_text)
    _email = field_validator("email", mode="before")(_clean_email)


class AttendeeCreate(AttendeeDetails):
    event_id: int


class CheckInByCode(BaseModel):
    code: str = Field(min_length=4, max_length=20)


class SessionCheckInRequest(BaseModel):
    """Mark someone present at a session: by registration id (button) or by ticket code (scanner/typed)."""
    attendee_id: int | None = None
    code: str | None = Field(default=None, max_length=20)

    @model_validator(mode="after")
    def _one(self):
        if (self.attendee_id is None) == (not (self.code or "").strip()):
            raise ValueError("Send either attendee_id or a ticket code.")
        return self


class SelfRegistration(BaseModel):
    phone: str = Field(default="", max_length=40)
    notes: str = Field(default="", max_length=1000)
    timezone: str = Field(default="", max_length=64)  # sent by the browser, used for times in emails
    access_code: str = Field(default="", max_length=40)  # required for exclusive events; not stored on the registration

    _text = field_validator("phone", "notes", mode="before")(_strip_text)
    _zone = field_validator("timezone", mode="before")(_known_zone)


class UnlockRequest(BaseModel):
    code: str = Field(min_length=1, max_length=40)  # typed, or read from a scanned invitation QR code


class SessionIn(BaseModel):
    title: str = Field(min_length=2, max_length=180)
    speaker: str = Field(default="", max_length=160)
    room: str = Field(default="", max_length=120)
    starts_at: datetime
    ends_at: datetime

    _text = field_validator("title", "speaker", "room", mode="before")(_strip_text)

    @field_validator("starts_at", "ends_at")
    @classmethod
    def _utc(cls, v):
        return to_utc_naive(v)

    @model_validator(mode="after")
    def _order(self):
        if self.ends_at <= self.starts_at:
            raise ValueError("The session must end after it starts.")
        return self


MAX_AMOUNT = Decimal("1000000000")  # one billion: far above any real event, small enough to add up safely


class BudgetLimitIn(BaseModel):
    """The event's budget. Send null to remove it."""
    limit: Decimal | None = Field(ge=0, le=MAX_AMOUNT, decimal_places=2)


class BudgetItemIn(BaseModel):
    kind: Literal["expense", "income"] = "expense"
    category: str = Field(default="Other", max_length=60)
    description: str = Field(min_length=2, max_length=180)
    vendor: str = Field(default="", max_length=160)
    notes: str = Field(default="", max_length=1000)
    planned: Decimal = Field(default=Decimal(0), ge=0, le=MAX_AMOUNT, decimal_places=2)
    actual: Decimal | None = Field(default=None, ge=0, le=MAX_AMOUNT, decimal_places=2)
    paid: bool = False

    _text = field_validator("category", "description", "vendor", "notes", mode="before")(_strip_text)

    @model_validator(mode="after")
    def _consistent(self):
        self.category = self.category or "Other"
        if self.paid and self.actual is None:
            raise ValueError("Enter the actual amount before marking this as paid or received.")
        return self


class VenueIn(BaseModel):
    """What an organizer enters for a venue. Rental is the cost of one booking, in the site's currency."""
    name: str = Field(min_length=2, max_length=160)
    address: str = Field(default="", max_length=240)
    city: str = Field(default="", max_length=100)
    capacity: int | None = Field(default=None, ge=1, le=1000000)
    contact_name: str = Field(default="", max_length=160)
    contact_phone: str = Field(default="", max_length=40)
    contact_email: str = Field(default="", max_length=180)
    rental: Decimal | None = Field(default=None, ge=0, le=MAX_AMOUNT, decimal_places=2)
    amenities: list[str] = Field(default_factory=list, max_length=60)
    notes: str = Field(default="", max_length=2000)
    active: bool = True

    _text = field_validator("name", "address", "city", "contact_name", "contact_phone", "contact_email", "notes",
                            mode="before")(_strip_text)

    @field_validator("contact_email")
    @classmethod
    def _email(cls, v: str):
        if v and not EMAIL_RE.match(v):
            raise ValueError("Enter a valid contact email, like name@example.com, or leave it empty.")
        return v.lower()

    @field_validator("amenities", mode="before")
    @classmethod
    def _amenity_list(cls, v: Any):
        # Accept "Wi-Fi, Parking" as well as ["Wi-Fi", "Parking"].
        if isinstance(v, str):
            v = v.split(",")
        return v

    @model_validator(mode="after")
    def _tidy(self):
        self.amenities = venues.clean_amenities(self.amenities)
        return self


class TeamMemberIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=160)
    email: str = Field(default="", max_length=180)
    phone: str = Field(default="", max_length=40)
    skills: str = Field(default="", max_length=300)
    notes: str = Field(default="", max_length=1000)
    active: bool = True

    _text = field_validator("full_name", "email", "phone", "skills", "notes", mode="before")(_strip_text)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str):
        if v and not EMAIL_RE.match(v):
            raise ValueError("Enter a valid email address, like name@example.com, or leave it empty.")
        return v.lower()


class EventRoleIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    area: str = Field(default="General", max_length=60)
    responsibilities: str = Field(default="", max_length=3000)  # one duty per line
    headcount: int = Field(default=1, ge=1, le=100)
    location: str = Field(default="", max_length=120)
    starts_at: datetime | None = None  # send both shift times, or neither to use the event's hours
    ends_at: datetime | None = None
    reports_to_id: int | None = None

    _text = field_validator("name", "area", "responsibilities", "location", mode="before")(_strip_text)

    @field_validator("starts_at", "ends_at")
    @classmethod
    def _utc(cls, v):
        return to_utc_naive(v)

    @model_validator(mode="after")
    def _tidy(self):
        self.area = self.area or "General"
        return self


Duty = Literal["primary", "backup"]
AssignmentStatus = Literal["pending", "confirmed", "declined"]
TaskStatus = Literal["todo", "doing", "blocked", "done"]


class AssignmentIn(BaseModel):
    member_id: int
    duty: Duty = "primary"


class AssignmentUpdate(BaseModel):
    """The organizer's change to an assignment: only what is sent changes."""
    duty: Duty | None = None
    status: AssignmentStatus | None = None


class AssignmentReply(BaseModel):
    """A team member's own answer."""
    status: Literal["confirmed", "declined"]
    reason: str = Field(default="", max_length=300)

    _text = field_validator("reason", mode="before")(_strip_text)


class TaskIn(BaseModel):
    title: str = Field(min_length=2, max_length=180)
    details: str = Field(default="", max_length=2000)
    role_id: int | None = None
    member_id: int | None = None
    phase: Literal["before", "during", "after"] = "before"
    due_at: datetime | None = None
    priority: Literal["low", "normal", "high"] = "normal"
    status: TaskStatus = "todo"
    status_note: str = Field(default="", max_length=300)

    _text = field_validator("title", "details", "status_note", mode="before")(_strip_text)

    @field_validator("due_at")
    @classmethod
    def _utc(cls, v):
        return to_utc_naive(v)

    @model_validator(mode="after")
    def _blocked_needs_why(self):
        if self.status == "blocked" and not self.status_note:
            raise ValueError("Say what is blocking this task.")
        return self


class TaskProgress(BaseModel):
    """A team member's progress on a task."""
    status: TaskStatus
    note: str = Field(default="", max_length=300)

    _text = field_validator("note", mode="before")(_strip_text)

    @model_validator(mode="after")
    def _blocked_needs_why(self):
        if self.status == "blocked" and not self.note:
            raise ValueError("Say what is blocking this task.")
        return self


class JoinTeam(BaseModel):
    code: str = Field(min_length=6, max_length=24)


class TeamLogin(BaseModel):
    """Team sign-in: the code the organizer gave (dashes and spaces are ignored)."""
    code: str = Field(min_length=6, max_length=24)


class TeamReport(BaseModel):
    """A team member's Submit: an optional note that goes to the organization with their numbers."""
    note: str = Field(default="", max_length=500)

    _text = field_validator("note", mode="before")(_strip_text)


class TemplateIn(BaseModel):
    template: Literal["essential", "workshop", "conference"]


class SessionOut(BaseModel):
    id: int
    event_id: int
    title: str
    speaker: str
    room: str
    starts_at: datetime
    ends_at: datetime
    model_config = ConfigDict(from_attributes=True)

    @field_serializer("starts_at", "ends_at")
    def _ser(self, v):
        return iso_z(v)


class PublicEvent(BaseModel):
    """What a participant may see: never the attendee list."""
    id: int
    title: str
    category: str
    description: str
    venue: str
    venue_address: str = ""
    starts_at: datetime
    ends_at: datetime | None
    capacity: int
    status: str
    organizer: str
    registered: int
    waitlisted: int
    sessions: list[SessionOut]
    is_free: bool = True
    price_cents: int | None = None
    is_exclusive: bool = False  # never the code itself
    currency: str = ""  # the site's currency, for price_cents
    banner_url: str | None = None
    gallery: list[ImageOut] = []

    @field_serializer("starts_at", "ends_at")
    def _ser(self, v):
        return iso_z(v)


class AttendeeOut(BaseModel):
    id: int
    event_id: int
    full_name: str
    email: str
    phone: str
    notes: str
    status: str
    ticket_code: str
    registered_at: datetime
    checked_in: bool
    checked_in_at: datetime | None = None
    has_account: bool
    model_config = ConfigDict(from_attributes=True)

    @field_serializer("registered_at", "checked_in_at")
    def _ser(self, v):
        return iso_z(v)


class NotificationOut(BaseModel):
    id: int
    kind: str
    title: str
    body: str
    event_id: int | None
    event_starts_at: datetime | None
    event_ends_at: datetime | None
    created_at: datetime
    read: bool
    model_config = ConfigDict(from_attributes=True)

    @field_serializer("event_starts_at", "event_ends_at", "created_at")
    def _ser(self, v):
        return iso_z(v)


class NotificationList(BaseModel):
    unread: int
    items: list[NotificationOut]


class AnnouncementIn(BaseModel):
    message: str = Field(min_length=2, max_length=1000)
    audience: Literal["all", "confirmed", "waitlisted"] = "all"

    _text = field_validator("message", mode="before")(_strip_text)


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=20000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=200)
    timezone: str | None = Field(default=None, max_length=64)


class DescriptionRequest(BaseModel):
    title: str = Field(min_length=2, max_length=180)
    category: str = "General"
    venue: str = ""
    notes: str = Field(default="", max_length=1000)
    timezone: str | None = None
    starts_at: datetime | None = None


class ActionExecute(BaseModel):
    type: Literal["create_event", "update_event", "register_attendee", "set_check_in", "add_session"]
    payload: dict[str, Any]


class MyRegistration(BaseModel):
    id: int
    status: str
    ticket_code: str
    checked_in: bool
    waitlist_position: int | None = None
    can_cancel: bool
    event: PublicEvent


class EventRecommendation(BaseModel):
    """One suggested event for an attendee, with the reason it was suggested."""
    event: PublicEvent
    score: int                                          # 0 to 100
    match: Literal["strong", "good", "explore", "popular"]
    reason: str                                         # the headline: the AI's sentence when there is one
    reasons: list[str]                                  # the facts behind it
    warning: str | None = None                          # e.g. overlaps an event they are already going to
    source: Literal["rules", "ai"]


class RecommendationList(BaseModel):
    items: list[EventRecommendation]
    ai_available: bool      # an AI key is set, so asking again with ai=true can personalise the list
    ai_used: bool           # the order and wording of these items came from the AI
    cold_start: bool        # no history yet: ranked by popularity and start time
