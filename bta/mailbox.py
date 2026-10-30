"""Email channel backends (CH-2.4). Deterministic code, no LLM is involved.

Each backend returns the messages from one sender received after a given time. Message text stays inside the
channel service: callers only ever get the code pulled out of it (CH-2.2). Backends never change the mailbox
(IMAP uses a read-only select and BODY.PEEK; Gmail uses the read-only scope).

- sandbox: the sandbox's fake inbox at /__sandbox/mailbox (tests and evals).
- imap:    any provider with IMAP and an app password. TODO(OQ-7): the production backend isn't chosen yet.
- gmail:   the Gmail API through the customer's connected Google account (doc 10), read-only scope.
"""

import base64
import email
import imaplib
import json
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from email.utils import parseaddr

class MailboxError(Exception):
    pass


@dataclass
class Message:
    id: str
    sender: str
    received: float  # epoch seconds
    text: str


def sandbox_messages(login_url: str, sender: str, since: float) -> list[Message]:
    u = urllib.parse.urlsplit(login_url)
    with urllib.request.urlopen(f"{u.scheme}://127.0.0.1:{u.port or 80}/__sandbox/mailbox", timeout=5) as r:
        raw = json.load(r)["messages"]
    return [Message(m["id"], m["from"], m["received"], m["subject"] + "\n" + m["body"])
            for m in raw if m["from"].lower() == sender.lower() and m["received"] >= since]


def _text_of(msg: email.message.Message) -> str:
    plain, html = [], []
    for part in msg.walk():
        if part.get_content_maintype() != "text":
            continue
        body = (part.get_payload(decode=True) or b"").decode(part.get_content_charset() or "utf-8", "replace")
        (plain if part.get_content_subtype() == "plain" else html).append(body)
    if plain:
        return "\n".join(plain)
    text = re.sub(r"<(style|script)[^>]*>.*?</\1>", " ", "\n".join(html), flags=re.S | re.I)
    return re.sub(r"<[^>]+>", " ", text)


def imap_messages(secret: dict, sender: str, since: float) -> list[Message]:
    conn = imaplib.IMAP4_SSL(secret["host"], 993, timeout=15)
    try:
        conn.login(secret["address"], secret["password"])
        conn.select("INBOX", readonly=True)
        day = time.strftime("%d-%b-%Y", time.gmtime(since - 86400))
        _, data = conn.search(None, "FROM", f'"{sender}"', "SINCE", day)
        out = []
        for num in data[0].split()[-10:]:
            _, parts = conn.fetch(num, "(INTERNALDATE BODY.PEEK[])")
            received = time.mktime(imaplib.Internaldate2tuple(parts[0][0]))
            if received < since:
                continue
            msg = email.message_from_bytes(parts[0][1])
            if parseaddr(msg.get("From", ""))[1].lower() != sender.lower():
                continue
            out.append(Message(msg.get("Message-ID", f"imap:{num.decode()}"), sender, received,
                               (msg.get("Subject", "") + "\n" + _text_of(msg))))
        return out
    finally:
        try:
            conn.logout()
        except Exception:
            pass


def imap_check(secret: dict) -> str:
    conn = imaplib.IMAP4_SSL(secret["host"], 993, timeout=15)
    try:
        conn.login(secret["address"], secret["password"])
        conn.select("INBOX", readonly=True)
        return secret["address"]
    finally:
        conn.logout()


def _gmail_text(payload: dict) -> str:
    parts, out = [payload], []
    while parts:
        p = parts.pop()
        parts.extend(p.get("parts", []))
        if p.get("mimeType") == "text/plain" and p.get("body", {}).get("data"):
            out.append(base64.urlsafe_b64decode(p["body"]["data"] + "==").decode("utf-8", "replace"))
    return "\n".join(out)


def gmail_messages(session, sender: str, since: float) -> list[Message]:
    """`session` is an authorized session from connected.google_session."""
    base = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
    listing = session.get(base, params={"q": f"from:{sender} after:{int(since) - 60}", "maxResults": 10}, timeout=10)
    if listing.status_code != 200:
        raise MailboxError(f"Gmail returned HTTP {listing.status_code}")
    out = []
    for ref in listing.json().get("messages", []):
        m = session.get(f"{base}/{ref['id']}", params={"format": "full"}, timeout=10).json()
        received = int(m["internalDate"]) / 1000
        if received < since:
            continue
        headers = {h["name"].lower(): h["value"] for h in m["payload"].get("headers", [])}
        text = headers.get("subject", "") + "\n" + (_gmail_text(m["payload"]) or m.get("snippet", ""))
        out.append(Message(m["id"], headers.get("from", ""), received, text))
    return out


def extract_code(text: str, pattern: str) -> str | None:
    m = re.search(pattern, text)
    return m.group(1) if m else None
