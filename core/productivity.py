"""Local drafts and calendar events with reviewed Gmail access."""

import email
import email.policy
from email.message import EmailMessage
from email.utils import formatdate
import imaplib
import re
import smtplib
import ssl
from datetime import datetime, timezone, timedelta
from pathlib import Path
from uuid import uuid4

from .store import redact

ADDRESS = r"[A-Za-z0-9_.+-]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"


def validate_item(action: str, text: str) -> None:
    if action == "inbox":
        if not re.fullmatch(r"[A-Za-z0-9 ._-]{1,60}", text):
            raise ValueError("Use simple subject keywords")
        return
    lines = text.split("\n", 2)
    if len(lines) != 3 or any(not x.strip() for x in lines) or "\r" in text or len(lines[1]) > 150:
        raise ValueError("Enter three non-empty fields")
    if action == "event":
        datetime.strptime(lines[0], "%Y-%m-%d %H:%M")
        if (
            not lines[1].isdigit()
            or not 1 <= int(lines[1]) <= 1440
            or "\n" in lines[2]
            or len(lines[2]) > 160
        ):
            raise ValueError("Use minutes and a single-line event title")
    elif not re.fullmatch(ADDRESS, lines[0]):
        raise ValueError("Enter one email address")


def execute_item(action: str, text: str, folder: Path, account: str = "") -> str:
    validate_item(action, text)
    if action in ("send-mail", "inbox"):
        from .windows import credential

        address, _, password = credential(provider="gmail").partition("|")
        if not re.fullmatch(ADDRESS, address) or not password or address != account:
            raise PermissionError("Mailbox not configured or changed")
        context = ssl.create_default_context()
        if action == "inbox":
            with imaplib.IMAP4_SSL("imap.gmail.com", ssl_context=context, timeout=12) as client:
                client.login(address, password)
                client.select("INBOX", readonly=True)
                status, ids = client.search(None, "SUBJECT", '"' + text + '"')
                if status != "OK":
                    raise ValueError("Mail search failed")
                output = []
                for mid in ids[0].split()[-5:]:
                    status, items = client.fetch(mid, "(BODY.PEEK[]<0.32000>)")
                    if status != "OK":
                        continue
                    for item in items:
                        if not isinstance(item, tuple):
                            continue
                        msg = email.message_from_bytes(item[1], policy=email.policy.default)
                        part = msg.get_body(preferencelist=("plain",))
                        output.append(
                            str(msg.get("Subject", ""))
                            + "\n"
                            + (str(part.get_content())[:700] if part else "No plain text")
                        )
                return redact("\n\n".join(output) or "No matching messages")
    first, second, third = text.split("\n", 2)
    if action == "event":
        start = datetime.strptime(first, "%Y-%m-%d %H:%M").astimezone(timezone.utc)
        end = start + timedelta(minutes=int(second))

        def stamp(value: datetime) -> str:
            return value.strftime("%Y%m%dT%H%M%SZ")

        summary = third.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
        raw = "\r\n".join(
            [
                "BEGIN:VCALENDAR",
                "VERSION:2.0",
                "PRODID:-//AaravOS//Calendar//EN",
                "BEGIN:VEVENT",
                "UID:" + uuid4().hex + "@aaravos.local",
                "DTSTAMP:" + stamp(datetime.now(timezone.utc)),
                "DTSTART:" + stamp(start),
                "DTEND:" + stamp(end),
                "SUMMARY:" + summary,
                "END:VEVENT",
                "END:VCALENDAR",
                "",
            ]
        ).encode()
        extension = ".ics"
    else:
        message = EmailMessage()
        message["To"] = first
        message["Subject"] = second
        message["Date"] = formatdate(localtime=True)
        message.set_content(third)
        if action == "send-mail":
            message["From"] = address
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15, context=context) as smtp:
                smtp.login(address, password)
                if smtp.send_message(message):
                    raise OSError("Recipient refused")
            return "SMTP server accepted message. Delivery unconfirmed."
        message["X-Unsent"] = "1"
        raw = message.as_bytes(policy=email.policy.SMTP)
        extension = ".eml"
    path = folder / (uuid4().hex + extension)
    with path.open("xb") as target:
        target.write(raw)
    if path.read_bytes() != raw:
        raise OSError("Readback failed")
    return "Created " + path.name
