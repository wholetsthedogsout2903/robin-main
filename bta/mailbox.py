"""Mailbox reader for emailed sign-in codes (LG-1.4a). Deterministic code, no LLM is involved.

Only the login runner calls this. Message text stays inside this module: the code is pulled out with the site
profile's pattern and nothing else is returned, logged, or sent to a model (CR-2.1, GA-3.4). Only messages from
the site's expected sender, received after the sign-in form was submitted, are considered.

Backends (`login_config.email_code_mailbox` in the site profile, else config/settings.yaml `mailbox.backend`):
- sandbox: the sandbox's fake inbox at /__sandbox/mailbox.
- gmail:   the agent's company Gmail account, read-only, with the token stored by `bta mailbox connect`.
"""

import asyncio
import base64
import json
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass

from bta import credentials
from bta.config import SiteProfile, settings
from bta.run_context import RunContext

GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
CLOCK_SKEW_SECONDS = 5


class MailboxError(Exception):
    pass


@dataclass
class Message:
    id: str
    sender: str
    received: float  # epoch seconds
    text: str


def _sandbox_messages(site: SiteProfile, sender: str, since: float) -> list[Message]:
    u = urllib.parse.urlsplit(site.login_config.login_url)
    url = f"{u.scheme}://127.0.0.1:{u.port or 80}/__sandbox/mailbox"
    with urllib.request.urlopen(url, timeout=5) as r:
        raw = json.load(r)["messages"]
    return [Message(m["id"], m["from"], m["received"], m["subject"] + "\n" + m["body"])
            for m in raw if m["from"].lower() == sender.lower() and m["received"] >= since]


def _gmail_text(payload: dict) -> str:
    parts, out = [payload], []
    while parts:
        p = parts.pop()
        parts.extend(p.get("parts", []))
        if p.get("mimeType") == "text/plain" and p.get("body", {}).get("data"):
            out.append(base64.urlsafe_b64decode(p["body"]["data"] + "==").decode("utf-8", "replace"))
    return "\n".join(out)


def _gmail_messages(token: dict, sender: str, since: float) -> list[Message]:
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.credentials import Credentials

    session = AuthorizedSession(Credentials.from_authorized_user_info(token, GMAIL_SCOPES))
    base = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
    q = f"from:{sender} after:{int(since) - 60}"
    listing = session.get(base, params={"q": q, "maxResults": 10}, timeout=10)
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


def _messages(ctx: RunContext, site: SiteProfile, since: float) -> list[Message]:
    sender = site.login_config.email_code_sender
    if site.login_config.mailbox_backend == "sandbox":
        return _sandbox_messages(site, sender, since)
    token = credentials.mailbox_token(ctx.agent.id, ctx.run_id)
    if not token:
        raise MailboxError("no mailbox token stored; run `bta mailbox connect`")
    return _gmail_messages(token, sender, since)


def extract_code(text: str, pattern: str) -> str | None:
    m = re.search(pattern, text)
    return m.group(1) if m else None


async def wait_for_code(ctx: RunContext, site: SiteProfile, since: float, used: set[str]) -> str | None:
    """Polls until a new code arrives or `mailbox.wait_seconds` passes. Returns None on timeout.

    `used` holds message ids already tried in this run, so a late or repeated email is never typed twice.
    """
    cfg = settings().mailbox
    since -= CLOCK_SKEW_SECONDS
    deadline = time.monotonic() + cfg.wait_seconds
    while time.monotonic() < deadline:
        ctx.check_controls()
        msgs = await asyncio.to_thread(_messages, ctx, site, since)
        for m in sorted(msgs, key=lambda m: m.received, reverse=True):
            if m.id in used:
                continue
            code = extract_code(m.text, site.login_config.email_code_pattern)
            if code:
                used.add(m.id)
                return code
        await asyncio.sleep(cfg.poll_seconds)
    return None
