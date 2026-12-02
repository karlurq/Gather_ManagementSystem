"""Checks your email settings by sending one real test email.

Run from backend/:   python check_email.py you@example.com
(With no address it sends to SMTP_FROM / SMTP_USERNAME.)
"""
import os
import smtplib
import socket
import sys
from datetime import datetime

from app import config  # noqa: F401  (loads backend/.env)
from app import emailer


def main() -> int:
    if not emailer.configured():
        print("SMTP_HOST is empty in backend/.env, so no email can be sent yet.\n"
              "Add SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD and SMTP_FROM (see .env.example), then run this again.")
        return 1
    to = sys.argv[1] if len(sys.argv) > 1 else (os.getenv("SMTP_FROM") or os.getenv("SMTP_USERNAME") or "")
    if not to:
        print("Tell me where to send it:  python check_email.py you@example.com")
        return 1
    print(f"Server:   {os.getenv('SMTP_HOST')}:{os.getenv('SMTP_PORT') or 587}"
          f"  ({os.getenv('SMTP_SECURITY') or 'default security'})")
    print(f"Login:    {os.getenv('SMTP_USERNAME') or '(none)'}  password {'set' if os.getenv('SMTP_PASSWORD') else 'NOT SET'}")
    print(f"From/To:  {emailer._from_address()}  ->  {to}")
    msg = emailer.registration_message(
        name="Test Person", to=to, status="confirmed", event_title="Gather test email",
        starts_at=datetime(2030, 1, 1, 10), ends_at=None, venue="Your venue", host="Gather", ticket_code="TEST2345")
    try:
        emailer.send_now(msg)
    except smtplib.SMTPAuthenticationError as err:
        print(f"\nLogin was refused: {err}\nGmail needs an App Password (not your normal password): "
              "Google Account > Security > 2-Step Verification > App passwords.")
        return 1
    except smtplib.SMTPServerDisconnected as err:
        print(f"\nThe server hung up before login ({err}).\n"
              "Usually something is blocking this port: antivirus email/SSL scanning, a firewall, or a network that blocks it.\n"
              "Try in .env:  SMTP_PORT=465  and  SMTP_SECURITY=ssl   (then run this again).\n"
              "Also try another network (phone hotspot), or pause the antivirus email shield for a minute.")
        return 1
    except (socket.timeout, TimeoutError, ConnectionError, socket.gaierror) as err:
        print(f"\nCouldn't reach the mail server: {type(err).__name__}: {err}\n"
              "Check SMTP_HOST and SMTP_PORT, your internet connection, and that no firewall blocks the port.")
        return 1
    except Exception as err:
        print(f"\nFailed: {type(err).__name__}: {err}")
        return 1
    print(f"\nSent. Check the inbox of {to} (and its spam folder).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
