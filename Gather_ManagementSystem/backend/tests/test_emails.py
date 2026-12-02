"""Registration emails: who gets one, when, and what it says. No real mail server is needed."""
import socket
import threading
from datetime import datetime

import pytest

from app import emailer, qrpng, services
from test_api import account, client, mk  # shares the throw-away database


@pytest.fixture
def outbox(monkeypatch):
    """Collect emails instead of sending them, and send them immediately instead of in the background."""
    sent = []
    monkeypatch.setenv("EMAIL_SYNC", "1")
    monkeypatch.setattr(emailer, "deliver", sent.append)
    return sent


def body(msg) -> str:
    return msg.get_body(("plain",)).get_content()


def pictures(msg) -> list:
    """The inline images attached to an email (the QR code)."""
    return [part for part in msg.walk() if part.get_content_type() == "image/png"]


def join(c, event, **extra):
    r = c.post(f"/api/public/events/{event['id']}/register", json=extra)
    assert r.status_code == 201, r.text
    return r.json()


def test_self_registration_emails_the_attendee_with_ticket_and_local_time(outbox):
    e = mk("Email Basics", starts_at="2030-12-05T01:00:00Z", capacity=5)
    c = account("attendee", "mail-a@example.com", "Mia Lopez")
    ticket = join(c, e, timezone="Asia/Manila")
    assert len(outbox) == 1
    msg = outbox[0]
    assert msg["To"] == "mail-a@example.com"
    assert msg["Subject"] == "You're registered: Email Basics"
    text = body(msg)
    assert "Hi Mia Lopez" in text
    assert f"{ticket['ticket_code'][:4]}-{ticket['ticket_code'][4:]}" in text
    assert "09:00" in text and "Asia/Manila" in text      # 01:00 UTC is 09:00 in Manila
    assert "Hall A" in text
    assert msg.get_body(("html",)) is not None


def test_unknown_timezone_falls_back_to_utc_and_never_blocks_registration(outbox):
    e = mk("Email Zone", starts_at="2030-12-05T01:00:00Z")
    join(account("attendee", "mail-z@example.com", "Zed Zone"), e, timezone="Not/AZone")
    assert "01:00" in body(outbox[0]) and "(UTC)" in body(outbox[0])


def test_waitlist_email_then_promotion_email(outbox):
    e = mk("Email Queue", capacity=1)
    first = account("attendee", "mail-q1@example.com", "Queue One")
    second = account("attendee", "mail-q2@example.com", "Queue Two")
    ticket = join(first, e)
    join(second, e)
    assert [m["Subject"] for m in outbox] == ["You're registered: Email Queue", "You're on the waitlist: Email Queue"]
    assert "Your ticket code:" not in body(outbox[1])

    assert first.delete(f"/api/my/registrations/{ticket['id']}").status_code == 200
    assert len(outbox) == 3
    promoted = outbox[2]
    assert promoted["To"] == "mail-q2@example.com"
    assert promoted["Subject"] == "You're in: Email Queue"
    assert "Your ticket code:" in body(promoted)


def test_registration_added_by_the_organizer_is_emailed_too(outbox):
    e = mk("Email Manual")
    r = client.post("/api/attendees", json={"event_id": e["id"], "full_name": "Walk In", "email": "walkin@example.com"})
    assert r.status_code == 201
    assert [(m["To"], m["Subject"]) for m in outbox] == [("walkin@example.com", "You're registered: Email Manual")]


def test_failed_registration_sends_nothing(outbox):
    e = mk("Email Duplicate")
    c = account("attendee", "mail-d@example.com", "Dup Licate")
    join(c, e)
    assert c.post(f"/api/public/events/{e['id']}/register", json={}).status_code == 409
    assert client.post("/api/attendees", json={"event_id": e["id"], "full_name": "Bad", "email": "nope"}).status_code == 422
    assert len(outbox) == 1


def test_organizer_email_is_off_by_default_and_opt_in(outbox, monkeypatch):
    e = mk("Email Organizer", capacity=5)
    join(account("attendee", "mail-o1@example.com", "Org One"), e)
    assert [m["To"] for m in outbox] == ["mail-o1@example.com"]

    monkeypatch.setenv("EMAIL_ORGANIZER", "true")
    join(account("attendee", "mail-o2@example.com", "Org Two"), e)
    assert [m["To"] for m in outbox[1:]] == ["mail-o2@example.com", "main@example.com"]
    assert "Org Two" in body(outbox[-1]) and "2 of 5" in body(outbox[-1])


def test_html_is_escaped_and_headers_cannot_be_injected():
    msg = emailer.registration_message(
        name="<b>Eve</b>", to="eve@example.com", status="confirmed", event_title="Fun\r\nBcc: x@y.com <script>",
        starts_at=datetime(2030, 1, 1, 10), ends_at=None, venue="", host="", ticket_code="ABCD2345")
    assert "\n" not in msg["Subject"] and "\r" not in msg["Subject"]
    assert msg["Bcc"] is None
    html = msg.get_body(("html",)).get_content()
    assert "<script>" not in html and "&lt;b&gt;Eve&lt;/b&gt;" in html
    with pytest.raises(ValueError):
        emailer.registration_message(name="x", to="a@b.co,c@d.co", status="confirmed", event_title="t",
                                     starts_at=datetime(2030, 1, 1), ends_at=None,
                                     venue="", host="", ticket_code=None)


def test_smtp_delivery_round_trip(monkeypatch):
    """The real deliver() talking to a tiny SMTP server running in this process."""
    got = {}
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)

    def serve():
        conn, _ = server.accept()
        f = conn.makefile("rwb")
        send = lambda line: (f.write(line.encode() + b"\r\n"), f.flush())
        send("220 fake ready")
        data_mode, lines = False, []
        while True:
            raw = f.readline()
            if not raw:
                break
            line = raw.decode().rstrip("\r\n")
            if data_mode:
                if line == ".":
                    got["data"] = "\n".join(lines)
                    data_mode = False
                    send("250 queued")
                else:
                    lines.append(line)
                continue
            cmd = line.upper()
            if cmd.startswith("EHLO") or cmd.startswith("HELO"):
                send("250 fake")
            elif cmd.startswith("MAIL FROM"):
                got["from"] = line
                send("250 ok")
            elif cmd.startswith("RCPT TO"):
                got.setdefault("rcpt", []).append(line)
                send("250 ok")
            elif cmd == "DATA":
                data_mode = True
                send("354 go")
            elif cmd == "QUIT":
                send("221 bye")
                break
            else:
                send("250 ok")
        conn.close()

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("SMTP_PORT", str(server.getsockname()[1]))
    monkeypatch.setenv("SMTP_SECURITY", "none")
    monkeypatch.setenv("SMTP_FROM", "events@example.com")
    msg = emailer.registration_message(
        name="Sam", to="sam@example.com", status="confirmed", event_title="Round Trip",
        starts_at=datetime(2030, 1, 1, 10), ends_at=None, venue="Hall", host="", ticket_code="ABCD2345")
    emailer.deliver(msg)
    t.join(timeout=5)
    server.close()
    assert "events@example.com" in got["from"]
    assert len(got["rcpt"]) == 1 and "<sam@example.com>" in got["rcpt"][0]
    assert "Subject: You're registered: Round Trip" in got["data"]


def test_a_broken_mail_server_does_not_raise(monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("SMTP_PORT", "1")  # nothing listens here
    monkeypatch.setenv("SMTP_SECURITY", "none")
    msg = emailer.registration_message(
        name="Sam", to="sam@example.com", status="waitlisted", event_title="Nope",
        starts_at=datetime(2030, 1, 1, 10), ends_at=None, venue="", host="", ticket_code=None)
    emailer.deliver(msg)  # must just log the failure


# ---------- the ticket QR code inside the email ----------

def test_confirmation_email_carries_the_same_qr_code_as_the_web_app(outbox):
    e = mk("Email Qr", capacity=5)
    ticket = join(account("attendee", "mail-qr@example.com", "Qui Arr"), e)
    msg = outbox[0]
    [image] = pictures(msg)
    # the picture is the QR code of "GATHER:" + this ticket's code, exactly what the Attendance scanner reads
    assert image.get_payload(decode=True) == qrpng.qr_png(f"GATHER:{ticket['ticket_code']}")
    assert image.get_content_disposition() == "inline" and image["Content-ID"]
    html = msg.get_body(("html",)).get_content()
    assert f"cid:{image['Content-ID'][1:-1]}" in html          # the HTML points at the attached picture
    assert "QR code for ticket" in html                         # alt text for clients that block images
    text = body(msg)
    assert f"{ticket['ticket_code'][:4]}-{ticket['ticket_code'][4:]}" in text  # the typed code is still there
    assert "QR code" in text


def test_emailed_qr_prefix_matches_the_scanner():
    assert emailer.QR_PREFIX == services.QR_PREFIX
    assert emailer.ticket_payload("abcd2345") == "GATHER:ABCD2345"
    assert services.normalize_ticket_code(emailer.ticket_payload("ABCD2345")) == "ABCD2345"


def test_promoted_email_has_a_qr_but_the_waitlist_email_does_not(outbox):
    e = mk("Email Qr Queue", capacity=1)
    first = account("attendee", "mail-qq1@example.com", "Qq One")
    ticket = join(first, e)
    join(account("attendee", "mail-qq2@example.com", "Qq Two"), e)
    assert len(pictures(outbox[0])) == 1
    assert pictures(outbox[1]) == []          # waitlist: no ticket yet, so nothing to scan

    assert first.delete(f"/api/my/registrations/{ticket['id']}").status_code == 200
    promoted = outbox[2]
    assert promoted["Subject"] == "You're in: Email Qr Queue"
    assert len(pictures(promoted)) == 1


def test_organizer_email_has_no_qr(outbox, monkeypatch):
    monkeypatch.setenv("EMAIL_ORGANIZER", "true")
    e = mk("Email Qr Organizer", capacity=5)
    join(account("attendee", "mail-qo@example.com", "Qo Attendee"), e)
    assert [len(pictures(m)) for m in outbox] == [1, 0]  # attendee, then organizer


def test_qr_can_be_switched_off(outbox, monkeypatch):
    monkeypatch.setenv("EMAIL_QR", "false")
    e = mk("Email Qr Off", capacity=5)
    join(account("attendee", "mail-qf@example.com", "Qf Off"), e)
    assert pictures(outbox[0]) == []
    assert "Show this code at the door" in body(outbox[0])      # wording no longer promises a QR code
    assert "QR code" not in body(outbox[0])


def test_a_qr_failure_still_sends_the_email(outbox, monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("cannot draw")
    monkeypatch.setattr(qrpng, "qr_png", boom)
    e = mk("Email Qr Broken", capacity=5)
    ticket = join(account("attendee", "mail-qb@example.com", "Qb Broken"), e)
    assert len(outbox) == 1 and pictures(outbox[0]) == []
    assert f"{ticket['ticket_code'][:4]}-{ticket['ticket_code'][4:]}" in body(outbox[0])
    assert "QR code" not in body(outbox[0])


def test_the_picture_survives_the_trip_through_smtp_formatting():
    """What a mail client receives: a multipart/related HTML part holding the inline picture."""
    import email
    import email.policy
    msg = emailer.registration_message(
        name="Sam", to="sam@example.com", status="confirmed", event_title="Wire",
        starts_at=datetime(2030, 1, 1, 10), ends_at=None, venue="Hall", host="", ticket_code="ABCD2345")
    received = email.message_from_bytes(msg.as_bytes(), policy=email.policy.default)
    kinds = [part.get_content_type() for part in received.walk()]
    assert kinds == ["multipart/alternative", "text/plain", "multipart/related", "text/html", "image/png"]
    assert pictures(received)[0].get_payload(decode=True) == qrpng.qr_png("GATHER:ABCD2345")
