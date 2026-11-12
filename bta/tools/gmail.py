"""Gmail operations (doc 10 GM-1): the agent writes emails as drafts in its own mailbox; a person sends them.

There is no send operation (GM-1.1). Attachments are files from the store (GM-1.3); the body is scanned for secrets
before anything is created (GM-1.4), and the draft is read back (GM-1.2).
"""

import base64
import json
import re
import time
from email.message import EmailMessage

from bta.accounts import connected
from bta.config import Agent
from bta.safety.sensitive import find_secrets
from bta.tools import files

BASE = "https://gmail.googleapis.com/gmail/v1/users/me"
MAX_ATTACHMENT = 10 * 1024 * 1024
_EMAIL = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")


def _tool_error(message: str):
    from bta.tools.executor import ToolError
    return ToolError(message)


def _call(session, method: str, url: str, **kw):
    """Reads retry temporary errors twice with backoff (TL-1.6); a write is never retried blindly (TL-1.7)."""
    tries = 3 if method == "GET" else 1
    for attempt in range(1, tries + 1):
        r = session.request(method, url, timeout=30, **kw)
        if r.status_code in (429, 500, 502, 503) and attempt < tries:
            time.sleep(2 * attempt)
            continue
        if r.status_code == 401:
            raise connected.NotConnected("Google rejected the connected account's token; connect it again")
        if r.status_code == 403:
            raise _tool_error("Gmail refused: the connected account may not have granted drafts (gmail.compose); "
                              "connect it again (CA-1.6)")
        if not r.ok:
            raise _tool_error(f"Gmail returned HTTP {r.status_code}")
        return r
    raise _tool_error("Gmail kept returning errors")


def addresses(raw) -> list[str]:
    items = json.loads(raw) if isinstance(raw, str) and raw.strip().startswith("[") else re.split(r"[,;\s]+", str(raw))
    out = [a.strip() for a in items if str(a).strip()]
    bad = [a for a in out if not _EMAIL.match(a)]
    if not out or bad:
        raise _tool_error(f"'to' needs email addresses{': ' + ', '.join(bad) if bad else ''}")
    return out


def message(to: list[str], subject: str, body: str, attachments: list[tuple[str, bytes]]) -> EmailMessage:
    m = EmailMessage()
    m["To"], m["Subject"] = ", ".join(to), subject
    m.set_content(body)
    for name, data in attachments:
        m.add_attachment(data, maintype="application", subtype="pdf", filename=name)
    return m


def _summary(draft: dict) -> dict:
    payload = draft["message"].get("payload", {})
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
    parts, names = [payload], []
    while parts:
        p = parts.pop()
        parts.extend(p.get("parts", []))
        if p.get("filename"):
            names.append(p["filename"])
    return {"draft": draft["id"], "to": [a.strip() for a in headers.get("to", "").split(",") if a.strip()],
            "subject": headers.get("subject", ""), "files": sorted(names)}


def run(agent: Agent, operation: str, args: dict, run_id: str | None) -> dict:
    if operation != "create_draft":  # GM-1.1: there is no send operation
        raise _tool_error(f"'{operation}' is not an operation of Gmail")
    to = addresses(args["to"])
    subject, body = str(args["subject"]).strip(), str(args.get("body") or "")
    if not subject:
        raise _tool_error("a draft needs a subject")
    kinds = find_secrets(subject + "\n" + body)
    if kinds:  # GM-1.4
        raise _tool_error(f"the email looks like it contains a secret ({', '.join(kinds)}); no draft was created")
    attachments = []
    names = args.get("files") or []
    for name in (json.loads(names) if isinstance(names, str) and names.strip().startswith("[")
                 else [n for n in re.split(r"\s*,\s*", str(names)) if n.strip()] if isinstance(names, str) else names):
        f = files.resolve(agent.customer_id, name)  # FS-1.3
        if not f["name"].lower().endswith(".pdf"):  # GM-1.3
            raise _tool_error(f"'{f['name']}' isn't a PDF; only PDF files can be attached for now")
        data = files.read(f)
        if len(data) > MAX_ATTACHMENT:
            raise _tool_error(f"'{f['name']}' is larger than 10 MB")
        attachments.append((f["name"], data))

    session = connected.google_session(agent, run_id)
    q = f'in:drafts subject:"{subject}"'
    for ref in _call(session, "GET", f"{BASE}/drafts", params={"q": q, "maxResults": 10}).json().get("drafts", []):
        d = _summary(_call(session, "GET", f"{BASE}/drafts/{ref['id']}", params={"format": "full"}).json())
        if d["subject"] == subject and sorted(map(str.lower, d["to"])) == sorted(map(str.lower, to)):
            raise _tool_error(f"a draft '{subject}' to {', '.join(to)} already exists; send or delete it in Gmail, "
                              "or use another subject")  # GM-1.2 / TL-1.7
    raw = base64.urlsafe_b64encode(message(to, subject, body, attachments).as_bytes()).decode()
    created = _call(session, "POST", f"{BASE}/drafts", json={"message": {"raw": raw}}).json()
    back = _summary(_call(session, "GET", f"{BASE}/drafts/{created['id']}", params={"format": "full"}).json())
    if back["subject"] != subject or sorted(map(str.lower, back["to"])) != sorted(map(str.lower, to)) \
            or back["files"] != sorted(n for n, _ in attachments):
        raise _tool_error(f"read-back of draft {created['id']} doesn't match what was created")  # GM-1.2
    return {**back, "next": "A person opens Gmail > Drafts in the agent's mailbox, checks it and sends it (GM-1.1)"}
