"""Email notifications, sent over SMTP with the standard library (no new packages).

How it fits together
--------------------
* Code that registers someone calls `queue_registration(...)` BEFORE it commits. The email is
  only written down on the database session (`session.info`), nothing is sent yet.
* When that session commits, `_after_commit` hands the queued emails to a small background
  thread pool. If the commit fails and rolls back, `_after_rollback` throws them away. So an
  email is sent if, and only if, the registration it talks about was really saved.
* Sending happens in the background, so a slow or broken mail server never slows down or breaks
  a registration. Failures are written to the server log.
* A confirmed email carries the ticket's QR code as an inline picture: the same code as "Show QR
  code" in the web app, so attendees can show it at the door straight from their inbox. It is drawn
  by qrpng.py (standard library only). If drawing fails the email still goes out, without the picture.

* Team emails use the same pipe: `queue_team_invite` (someone is given a role and told how to join the
  team with their code) and `queue_team_submission` (a team member pressed Submit, so the organization is told).

Setup is in backend/.env (see .env.example). With `SMTP_HOST` empty nothing is sent: a one-line
note goes to the log, or the whole email with `EMAIL_CONSOLE=true` (handy while developing).
"""
import html
import logging
import os
import smtplib
import ssl
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from zoneinfo import ZoneInfo

from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from . import models, qrpng

# "uvicorn.error" is the logger whose INFO lines show up in the terminal by default.
log = logging.getLogger("uvicorn.error")

_PENDING = "pending_emails"
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="gather-email")


# ---------- settings (read when used, so changing .env + restarting is all it takes) ----------

def _flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name, "").strip().lower()
    return default if not value else value in ("1", "true", "yes", "on")


def configured() -> bool:
    return bool(os.getenv("SMTP_HOST", "").strip())


def can_send() -> bool:
    """True when emails will go out, or be printed in the server log (EMAIL_CONSOLE) while developing."""
    return configured() or _flag("EMAIL_CONSOLE")


def _from_address() -> str:
    return os.getenv("SMTP_FROM", "").strip() or os.getenv("SMTP_USERNAME", "").strip() or "no-reply@localhost"


def _app_url() -> str:
    return os.getenv("APP_URL", "").strip().rstrip("/") or "http://localhost:5173"


# ---------- formatting helpers ----------

def _one_line(value: str) -> str:
    """Header values must not contain line breaks (that is how header injection works)."""
    return " ".join(str(value).split())


def _zone(name: str):
    try:
        return ZoneInfo(name) if name else timezone.utc
    except Exception:  # unknown name, or no tz database on this machine
        return timezone.utc


def when_text(starts_at: datetime, ends_at: datetime | None, tz_name: str = "") -> str:
    """'Sat 12 Dec 2026, 14:00 to 16:00 (Asia/Manila)'. Stored times are naive UTC."""
    zone = _zone(tz_name)
    start = starts_at.replace(tzinfo=timezone.utc).astimezone(zone)
    label = zone.key if hasattr(zone, "key") else "UTC"
    text = f"{start:%a %d %b %Y, %H:%M}"
    if ends_at:
        end = ends_at.replace(tzinfo=timezone.utc).astimezone(zone)
        text += f" to {end:%H:%M}" if end.date() == start.date() else f" to {end:%a %d %b %Y, %H:%M}"
    return f"{text} ({label})"


def ticket_label(code: str | None) -> str:
    return f"{code[:4]}-{code[4:]}" if code else ""


# What a ticket's QR code carries. Kept in step with services.QR_PREFIX and frontend/src/qr.ts, so the
# scanner on the Attendance page reads an emailed QR code exactly like one shown in the web app.
QR_PREFIX = "GATHER:"


def ticket_payload(code: str) -> str:
    return f"{QR_PREFIX}{code.upper()}"


def ticket_qr_png(code: str | None) -> bytes | None:
    """The ticket's QR code as PNG bytes, or None when there is no ticket, EMAIL_QR=false, or drawing fails.

    Never raises: a QR code is a convenience, and the ticket code in the text is always there as a backup.
    """
    if not code or not _flag("EMAIL_QR", True):
        return None
    try:
        return qrpng.qr_png(ticket_payload(code))
    except Exception:
        log.exception("Could not draw the ticket QR code (the email is sent without it)")
        return None


# ---------- building the emails ----------

def _build(to: str, subject: str, lines: list[str], button: tuple[str, str] | None = None,
           qr: tuple[bytes, str] | None = None) -> EmailMessage:
    """`lines` are plain paragraphs; '' is a blank line. Sent as plain text plus a simple HTML copy.

    `qr` is (PNG bytes, ticket label). The picture is attached to the HTML part as an inline image
    and shown after the text. It is referenced by Content-ID rather than a data: URL because Gmail
    and Outlook block data: images but show attached ones.
    """
    if any(ch in to for ch in ',;<>"()\\ ') or to.count("@") != 1:
        raise ValueError(f"Not a single plain email address: {to!r}")
    msg = EmailMessage()
    msg["From"] = formataddr(("Gather", _from_address()))
    msg["To"] = to
    msg["Subject"] = _one_line(subject)[:200]
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid(domain=_from_address().rpartition("@")[2] or "localhost")

    text = "\n".join(lines)
    if button:
        text += f"\n\n{button[0]}: {button[1]}"
    text += "\n\n-- \nGather event management"
    msg.set_content(text)

    paragraphs = []
    for chunk in "\n".join(lines).split("\n\n"):
        paragraphs.append("<p style=\"margin:0 0 14px\">" + "<br>".join(html.escape(l) for l in chunk.split("\n")) + "</p>")
    picture = ""
    qr_cid = make_msgid(domain=_from_address().rpartition("@")[2] or "localhost") if qr else ""
    if qr:
        png, label = qr
        side = _png_width(png) // 2  # drawn at 2x, so it stays sharp on high-density screens
        picture = (f"<p style=\"margin:20px 0 6px\"><img src=\"cid:{qr_cid[1:-1]}\" width=\"{side}\" height=\"{side}\" "
                   f"alt=\"QR code for ticket {html.escape(label, quote=True)}\" "
                   "style=\"display:block;border:1px solid #e5e7eb;border-radius:8px\"></p>"
                   "<p style=\"margin:0 0 14px;color:#6b7280;font-size:13px\">"
                   f"Show this QR code at the door to check in. Ticket code: {html.escape(label)}</p>")
    link = ""
    if button:
        link = (f"<p style=\"margin:20px 0\"><a href=\"{html.escape(button[1], quote=True)}\" "
                "style=\"background:#4f46e5;color:#fff;padding:10px 18px;border-radius:8px;text-decoration:none\">"
                f"{html.escape(button[0])}</a></p>")
    msg.add_alternative(
        "<div style=\"font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:1.5;color:#1f2937;max-width:560px\">"
        + "".join(paragraphs) + picture + link
        + "<p style=\"color:#6b7280;font-size:13px;margin-top:28px\">Gather event management</p></div>",
        subtype="html")
    if qr:
        # message = multipart/alternative [text, html]; turn the html part into multipart/related [html, picture]
        msg.get_payload()[1].add_related(qr[0], "image", "png", cid=qr_cid, filename="ticket-qr.png", disposition="inline")
    return msg


def _png_width(png: bytes) -> int:
    """Width in pixels, read from the PNG header (bytes 16 to 20)."""
    return int.from_bytes(png[16:20], "big")


def _details(event_title: str, when: str, venue: str, host: str) -> list[str]:
    return [f"Event: {event_title}", f"When: {when}", f"Where: {venue or 'To be announced'}"] + ([f"Host: {host}"] if host else [])


def registration_message(*, name: str, to: str, status: str, event_title: str, starts_at: datetime,
                         ends_at: datetime | None, venue: str, host: str, ticket_code: str | None,
                         tz_name: str = "", promoted: bool = False) -> EmailMessage:
    """The email an attendee gets: confirmed, on the waitlist, or moved off the waitlist."""
    details = _details(event_title, when_text(starts_at, ends_at, tz_name), venue, host)
    tickets = ("View my tickets", _app_url() + "/#/tickets")
    qr = None
    if status == "confirmed":
        png = ticket_qr_png(ticket_code)
        qr = (png, ticket_label(ticket_code)) if png else None
        subject = f"You're in: {event_title}" if promoted else f"You're registered: {event_title}"
        intro = ("Good news: a spot opened up and you moved off the waitlist." if promoted
                 else "Your registration is confirmed.")
        at_the_door = ("At the door, show the QR code in this email (or just this code) to check in." if qr
                       else "Show this code at the door to check in.")
        lines = [f"Hi {name},", "", intro, "", *details, "",
                 f"Your ticket code: {ticket_label(ticket_code)}", at_the_door]
    else:
        subject = f"You're on the waitlist: {event_title}"
        lines = [f"Hi {name},", "", "The event is full, so we've added you to the waitlist.", "", *details, "",
                 "If a spot opens up you will move in automatically and we'll email you your ticket code."]
    return _build(to, subject, lines, tickets, qr)


def organizer_message(*, organizer_name: str, to: str, attendee_name: str, attendee_email: str, status: str,
                      event_title: str, taken: int, capacity: int) -> EmailMessage:
    waitlisted = status != "confirmed"
    subject = f"{'New on the waitlist' if waitlisted else 'New registration'}: {event_title}"
    what = "joined the waitlist for" if waitlisted else "registered for"
    lines = [f"Hi {organizer_name},", "", f"{attendee_name} ({attendee_email}) {what} “{event_title}”.",
             f"{taken} of {capacity} spots are taken."]
    return _build(to, subject, lines, ("Open Gather", _app_url() + "/"))


def code_label(code: str | None) -> str:
    """'ABCDEFGHJK' -> 'ABCDE-FGHJK', easier to read aloud. Sign-in ignores the dash."""
    return f"{code[:5]}-{code[5:]}" if code and len(code) > 5 else (code or "")


def team_invite_message(*, name: str, to: str, organizer: str, event_title: str, role: str, duty: str,
                        shift: str, post: str, venue: str, code: str | None, linked: bool) -> EmailMessage:
    """Tells someone they were given a role and are invited to join the organizer's team.

    `code` is the person's team code. It is None only when nothing can be used to sign in (it never is for
    a person who has not linked an account). `linked` means they already see their duties in the app.
    """
    backup = duty == "backup"
    subject = f"You're invited to join {organizer}'s team: {event_title}"
    lines = [f"Hi {name},", "",
             f"{organizer} invited you to join their team as {'backup for ' if backup else ''}{role} "
             f"at “{event_title}”.", "",
             f"Event: {event_title}", f"Your shift: {shift}"]
    if post:
        lines.append(f"Your post: {post}")
    lines.append(f"Where: {venue or 'To be announced'}")
    if linked or not code:
        lines += ["", "Open My duties in Gather to confirm or decline."]
        return _build(to, subject, lines, ("Open My duties", _app_url() + "/#/duties"))
    lines += ["", f"Your team code: {code_label(code)}", "",
              "How to join:",
              "1. Open the link below and choose Team sign-in.",
              "2. Enter your team code. You don't need to create a password.",
              "3. Confirm or decline your role.", "",
              "Keep this code private: anyone who has it can sign in as you. "
              "If it gets out, ask the organizer for a new one."]
    return _build(to, subject, lines, ("Join the team", _app_url() + "/#/team"))


def team_submission_message(*, organizer_name: str, to: str, member_name: str, event_title: str,
                            roles_confirmed: int, tasks_done: int, tasks_total: int, blocked: int,
                            note: str) -> EmailMessage:
    subject = f"{member_name} submitted their report: {event_title}"
    lines = [f"Hi {organizer_name},", "",
             f"{member_name} sent in their report for “{event_title}”.", "",
             f"Roles confirmed: {roles_confirmed}", f"Tasks finished: {tasks_done} of {tasks_total}"]
    if blocked:
        lines.append(f"Blocked tasks: {blocked}")
    if note:
        lines += ["", f"Note from {member_name}:", note]
    return _build(to, subject, lines, ("Open the team plan", _app_url() + "/#/team"))


# ---------- queueing (called before commit) ----------

def _queue(db: Session, msg: EmailMessage) -> None:
    db.info.setdefault(_PENDING, []).append(msg)


def queue_registration(db: Session, attendee, event, promoted: bool = False, notify_organizer: bool = True) -> None:
    """Queue the emails for one registration. Never raises: email must not break a registration.

    Call after the attendee has been flushed (so it has its ticket code) and before the commit.
    """
    try:
        _queue(db, registration_message(
            name=attendee.full_name, to=attendee.email, status=attendee.status, event_title=event.title,
            starts_at=event.starts_at, ends_at=event.ends_at, venue=event.venue,
            host=event.owner.host_name if event.owner else "", ticket_code=attendee.ticket_code,
            tz_name=getattr(attendee, "timezone", "") or "", promoted=promoted))
        if notify_organizer and not promoted and _flag("EMAIL_ORGANIZER") and event.owner and event.owner.email:
            taken = db.scalar(select(func.count(models.Attendee.id)).where(
                models.Attendee.event_id == event.id, models.Attendee.status == "confirmed")) or 0
            _queue(db, organizer_message(
                organizer_name=event.owner.full_name, to=event.owner.email, attendee_name=attendee.full_name,
                attendee_email=attendee.email, status=attendee.status, event_title=event.title,
                taken=taken, capacity=event.capacity))
    except Exception:
        log.exception("Could not prepare the registration email (the registration itself is fine)")


def queue_team_invite(db: Session, member, role, event, duty: str, shift: str) -> str:
    """Queue the invitation email for someone just given a role. Never raises.

    Returns "queued", or "no_email" when the person has no email address on file (so the organizer can be told
    to hand over the code another way). Call before the commit, like queue_registration.
    """
    if not (member.email or "").strip():
        return "no_email"
    try:
        _queue(db, team_invite_message(
            name=member.full_name, to=member.email, organizer=event.owner.host_name if event.owner else "Your organizer",
            event_title=event.title, role=role.name, duty=duty, shift=shift, post=role.location, venue=event.venue,
            code=member.invite_code, linked=member.user_id is not None))
        return "queued"
    except Exception:
        log.exception("Could not prepare the team invitation email (the assignment itself is fine)")
        return "failed"


def queue_team_submission(db: Session, event, member, report: dict) -> None:
    """Queue the email telling the organization a team member submitted. Never raises."""
    owner = event.owner
    if not owner or not owner.email:
        return
    try:
        _queue(db, team_submission_message(
            organizer_name=owner.full_name, to=owner.email, member_name=member.full_name, event_title=event.title,
            roles_confirmed=report["roles_confirmed"], tasks_done=report["tasks_done"],
            tasks_total=report["tasks_total"], blocked=report["blocked"], note=report["note"]))
    except Exception:
        log.exception("Could not prepare the team submission email (the submission itself is fine)")


# ---------- sending ----------

def _send_once(msg: EmailMessage, host: str, port: int, security: str) -> None:
    user = os.getenv("SMTP_USERNAME", "").strip()
    password = os.getenv("SMTP_PASSWORD", "").replace(" ", "")  # Google shows App Passwords with spaces
    context = ssl.create_default_context()
    # Python 3.13+ is stricter about certificates, which some antivirus/proxy certificates fail.
    context.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)
    if security == "ssl":
        server = smtplib.SMTP_SSL(host, port, timeout=20, context=context)
    else:
        server = smtplib.SMTP(host, port, timeout=20)
    with server:
        if security == "starttls":
            server.starttls(context=context)
        if user:
            server.login(user, password)
        server.send_message(msg, from_addr=_from_address(), to_addrs=[msg["To"]])


def send_now(msg: EmailMessage) -> None:
    """Send one email over SMTP right now. Raises if it fails (check_email.py shows the reason).

    If SMTP_SECURITY is not set and the first way of connecting is cut off, the other standard way
    is tried once (port 587 with STARTTLS <-> port 465 with SSL), because networks often block one.
    """
    host = os.environ["SMTP_HOST"].strip()
    port = int(os.getenv("SMTP_PORT", "").strip() or 587)
    forced = os.getenv("SMTP_SECURITY", "").strip().lower()
    security = forced or ("ssl" if port == 465 else "starttls")
    try:
        _send_once(msg, host, port, security)
    except (smtplib.SMTPServerDisconnected, ConnectionError, TimeoutError, OSError) as first:
        if forced or isinstance(first, smtplib.SMTPAuthenticationError):
            raise
        other = (587, "starttls") if security == "ssl" else (465, "ssl")
        log.warning("Email: %s:%s %s failed (%s). Trying port %s.", host, port, security, type(first).__name__, other[0])
        try:
            _send_once(msg, host, other[0], other[1])
        except Exception:
            raise first


def deliver(msg: EmailMessage) -> None:
    """Send one email in the background worker. Logs instead of raising. Tests replace this function."""
    to = msg["To"]
    if not configured():
        if _flag("EMAIL_CONSOLE"):
            log.info("EMAIL (console mode, nothing sent)\n%s", msg.get_body(("plain",)).get_content())
        else:
            log.warning("Email to %s not sent: set SMTP_HOST in backend/.env to turn on email "
                        "(or EMAIL_CONSOLE=true to print emails here).", to)
        return
    try:
        send_now(msg)
        log.info("Email sent to %s: %s", to, msg["Subject"])
    except Exception as err:
        hint = ""
        if isinstance(err, smtplib.SMTPServerDisconnected):
            hint = " Hint: something is blocking the port. Try SMTP_PORT=465 with SMTP_SECURITY=ssl, and run python check_email.py."
        elif isinstance(err, smtplib.SMTPAuthenticationError):
            hint = " Hint: Gmail needs an App Password, not your normal password."
        log.error("Could not send email to %s (%s: %s)%s", to, type(err).__name__, err, hint)


def _dispatch(messages: list[EmailMessage]) -> None:
    for msg in messages:
        if _flag("EMAIL_SYNC"):  # used by the tests: deliver right here instead of in the background
            deliver(msg)
        else:
            _pool.submit(deliver, msg)


# ---------- tie into the database session ----------

@event.listens_for(Session, "after_commit")
def _after_commit(session: Session) -> None:
    messages = session.info.pop(_PENDING, None)
    if messages:
        _dispatch(messages)


@event.listens_for(Session, "after_rollback")
def _after_rollback(session: Session) -> None:
    session.info.pop(_PENDING, None)
