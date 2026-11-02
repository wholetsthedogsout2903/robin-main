"""DocuSign operations (doc 10 DS-1): draft envelopes from stored PDFs, envelope status, and signed copies.

The agent prepares; a person sends (DS-1.1): drafts are created with status "created", and there is no send
operation. Envelope contents and statuses are untrusted data (DS-1.6).
"""

import base64
import io
import json
import re
import time
from datetime import datetime, timedelta, timezone

from bta.accounts import connected
from bta.config import Agent
from bta.tools import files, pdf

_TABS = {"signature": "signHereTabs", "initials": "initialHereTabs", "date signed": "dateSignedTabs"}
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_STATUSES = "created,sent,delivered,signed,completed,declined,voided"


def _tool_error(message: str):
    from bta.tools.executor import ToolError
    return ToolError(message)


def _reason(r) -> str:
    try:
        body = r.json()
        return f"{body.get('errorCode', '')}: {body.get('message', '')}".strip(": ")
    except Exception:
        return ""


def _call(session, method: str, url: str, **kw):
    """Reads retry temporary errors twice with backoff (TL-1.6); a write is never retried blindly (TL-1.7)."""
    tries = 3 if method == "GET" else 1
    for attempt in range(1, tries + 1):
        r = session.request(method, url, timeout=30, **kw)
        if r.status_code in (429, 500, 502, 503) and attempt < tries:
            time.sleep(2 * attempt)
            continue
        if r.status_code == 401:
            raise connected.NotConnected("DocuSign rejected the connected account's token; connect it again")
        if not r.ok:
            raise _tool_error(f"DocuSign returned HTTP {r.status_code} {_reason(r)[:200]}".rstrip())
        return r
    raise _tool_error("DocuSign kept returning errors")


def run(agent: Agent, operation: str, args: dict, run_id: str | None) -> dict:
    session, base = connected.docusign_session(agent, run_id)
    if operation == "find_envelopes":
        return {"envelopes": _find(session, base, args["text"])}
    if operation == "create_draft_envelope":
        return _create(agent, session, base, args, run_id)
    if operation == "download_completed":
        return _download(agent, session, base, args["envelope"].strip(), run_id)
    raise _tool_error(f"'{operation}' is not an operation of DocuSign")


def _summary(e: dict) -> dict:
    return {"envelope": e.get("envelopeId"), "subject": e.get("emailSubject"), "status": e.get("status"),
            "created": e.get("createdDateTime"), "sent": e.get("sentDateTime"),
            "completed": e.get("completedDateTime"),
            "signers": [{"role": s.get("roleName"), "name": s.get("name"), "status": s.get("status")}
                        for s in (e.get("recipients") or {}).get("signers", [])]}


def _find(session, base: str, text: str) -> list[dict]:
    since = (datetime.now(timezone.utc) - timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
    r = _call(session, "GET", f"{base}/envelopes", params={
        "from_date": since, "search_text": text, "status": _STATUSES, "include": "recipients", "order": "desc",
        "count": 50})
    return [_summary(e) for e in r.json().get("envelopes") or []]


def signers_arg(raw) -> dict[str, dict]:
    """DS-1.2: signer role -> {name, email}."""
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError as e:
        raise _tool_error(f"signers isn't valid JSON: {e.msg}")
    if not isinstance(value, dict) or not all(isinstance(v, dict) for v in value.values()):
        raise _tool_error('signers must be like {"Tenant 1": {"name": "...", "email": "..."}}')
    for role, s in value.items():
        if not str(s.get("name") or "").strip() or not _EMAIL.match(str(s.get("email") or "").strip()):
            raise _tool_error(f"signer '{role}' needs a name and an email address")
    return value


def envelope_body(subject: str, filename: str, document: bytes, boxes: list[dict], signers: dict[str, dict]) -> dict:
    """DS-1.2 / DS-1.3: every role on the file has a signer and every signer has a role; each box is a tab."""
    roles = sorted({b["signer"] for b in boxes})
    if not roles:
        raise _tool_error(f"'{filename}' has no signing boxes; place them in the field editor (PDF-1.9)")
    missing = [r for r in roles if r not in signers]
    extra = [r for r in signers if r not in roles]
    if missing:
        raise _tool_error(f"no signer for {', '.join(repr(r) for r in missing)}; give each a name and an email")
    if extra:
        raise _tool_error(f"{', '.join(repr(r) for r in extra)} has no signing box in '{filename}' "
                          f"(its signers are {', '.join(roles)})")
    people = []
    for i, role in enumerate(roles, start=1):
        tabs: dict[str, list] = {}
        for b in (b for b in boxes if b["signer"] == role):
            tabs.setdefault(_TABS[b["kind"]], []).append({
                "documentId": "1", "pageNumber": str(b["page"]), "xPosition": str(b["x"]), "yPosition": str(b["y"])})
        people.append({"recipientId": str(i), "routingOrder": "1", "roleName": role,
                       "name": signers[role]["name"].strip(), "email": signers[role]["email"].strip(), "tabs": tabs})
    return {"emailSubject": subject, "status": "created",  # DS-1.1: a draft; a person sends it
            "documents": [{"documentId": "1", "name": filename, "fileExtension": "pdf",
                           "documentBase64": base64.b64encode(document).decode()}],
            "recipients": {"signers": people}}


def _create(agent: Agent, session, base: str, args: dict, run_id: str | None) -> dict:
    subject = args["subject"].strip()
    signers = signers_arg(args["signers"])
    f = files.resolve(agent.customer_id, args["file"])  # FS-1.3
    try:
        document, boxes = pdf.for_signing(pdf.PdfReader(io.BytesIO(files.read(f))))
    except Exception as e:
        raise _tool_error(f"couldn't prepare '{f['name']}' for signing: {str(e)[:200]}")
    body = envelope_body(subject, f["name"], document, boxes, signers)
    drafts = [e for e in _find(session, base, subject) if e["subject"] == subject and e["status"] == "created"]
    if drafts:  # DS-1.4 / TL-1.7: never a second draft of the same thing
        raise _tool_error(f"a draft envelope '{subject}' already exists ({drafts[0]['envelope']}); send or delete it "
                          "in DocuSign, or use another subject")
    created = _call(session, "POST", f"{base}/envelopes", json=body).json()
    back = _summary(_call(session, "GET", f"{base}/envelopes/{created['envelopeId']}",
                          params={"include": "recipients"}).json())
    if back["status"] != "created" or sorted(s["role"] for s in back["signers"]) != sorted(signers):
        raise _tool_error(f"read-back of envelope {created['envelopeId']} doesn't match what was created")  # TL-1.5
    return {**back, "next": "A person opens DocuSign > Agreements > Drafts, checks it and sends it (DS-1.1)"}


def _download(agent: Agent, session, base: str, envelope: str, run_id: str | None) -> dict:
    e = _summary(_call(session, "GET", f"{base}/envelopes/{envelope}", params={"include": "recipients"}).json())
    if e["status"] != "completed":  # DS-1.5
        raise _tool_error(f"envelope {envelope} is {e['status']}, not completed; only signed copies are downloaded")
    data = _call(session, "GET", f"{base}/envelopes/{envelope}/documents/combined").content
    name = re.sub(r'[\\/:*?"<>|]+', " ", e["subject"] or envelope).strip() + " (signed).pdf"
    try:  # DS-1.5 / FS-1.2: a new file, never over an existing one
        out = files.save_output(agent.customer_id, name, data, run_id, None,
                                {"kind": "downloaded", "from": "docusign", "envelope_id": envelope})
    except files.FileError as e2:
        raise _tool_error(str(e2))
    return {"file": out["name"], "envelope": envelope, "completed": e["completed"]}
