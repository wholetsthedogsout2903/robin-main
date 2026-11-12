"""The conversation with the team by email (doc 09 CV-1, milestone 8e-a). Deterministic code, no LLM.

Members email the agent's own address. A message from a registered member that passes the sender check (CV-1.3) is
the answer to an open question in its thread (CV-1.9) or a new task (CV-1.2); anything else is ignored and logged
without its content. Questions, reports and notices go back by email to members who prefer it (CV-1.5), in the
task's thread. These are the platform notifying the team, not the agent's `send` action (CH-3.1).

Backends: gmail (the agent's connected Google account) and sandbox (the sandbox's agent inbox, for tests and evals).
"""

import asyncio
import base64
import json
import re
import time
import urllib.request
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import parseaddr

from bta import db
from bta.accounts import channels, connected
from bta.accounts.mailbox import _gmail_text
from bta.config import Agent, agent_and_role, settings, users
from bta.engine import questions, report, review
from bta.safety.sensitive import find_secrets

GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"


class ConversationError(Exception):
    pass


@dataclass
class Inbound:
    id: str
    thread: str
    sender: str
    verified: bool       # CV-1.3: SPF or DKIM passed for the sender's domain
    received: float
    subject: str
    text: str
    header_id: str = ""  # the Message-ID header, for replying in the thread


# --- members' contact channels (CV-1.1) ---------------------------------------------------------------------------

def set_member_email(user_id: str, address: str, preferred: bool = True) -> None:
    if user_id not in users():
        raise ConversationError(f"there's no user '{user_id}'")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", address.strip()):
        raise ConversationError("that isn't an email address")
    db.execute("INSERT INTO member_channels (user_id, type, address, preferred, added_at) VALUES (?, 'email', ?, ?, ?) "
               "ON CONFLICT(user_id, type) DO UPDATE SET address = excluded.address, preferred = excluded.preferred",
               user_id, address.strip().lower(), int(preferred), db.now())


def member_by_email(address: str) -> str | None:
    r = db.one("SELECT user_id FROM member_channels WHERE type = 'email' AND address = ?", address.strip().lower())
    return r["user_id"] if r else None


def email_of(user_id: str, since: float | None = None) -> str | None:
    """The member's address, if email is their preferred channel (CV-1.5) and was registered by `since`: notices
    from before a member chose email stay in-app."""
    r = db.one("SELECT address, added_at FROM member_channels WHERE user_id = ? AND type = 'email' AND preferred = 1",
               user_id)
    return r["address"] if r and (since is None or since >= r["added_at"]) else None


# --- message checks -----------------------------------------------------------------------------------------------

def sender_verified(auth_results: str, sender: str) -> bool:
    """CV-1.3: the receiving server's Authentication-Results show SPF or DKIM passing for the sender's domain."""
    domain = sender.rpartition("@")[2].lower()
    if not domain:
        return False
    ok = lambda d: d.lower().strip(".>") == domain or domain.endswith("." + d.lower().strip(".>"))  # noqa: E731
    for m in re.finditer(r"dkim=pass[^;]*?header\.(?:i|d)=@?([\w.-]+)", auth_results, re.I):
        if ok(m.group(1)):
            return True
    for m in re.finditer(r"spf=pass[^;]*?smtp\.mailfrom=(?:[^@\s;]*@)?([\w.-]+)", auth_results, re.I):
        if ok(m.group(1)):
            return True
    return False


def strip_quoted(text: str) -> str:
    """CV-1.9: the reply only, without the earlier messages it quotes or a signature."""
    text = text.replace("\r\n", "\n")
    cut = re.search(r"\n[^\n]*\bOn [^\n]*(?:\n[^\n]*)?\bwrote:\s*\n|\n-+\s*Original Message\s*-+|\n_{5,}\s*\n"
                    r"|\nFrom: [^\n]+\n(?:Sent|Date): ", "\n" + text)
    if cut:
        text = ("\n" + text)[:cut.start()]
    lines = [ln for ln in text.split("\n") if not ln.lstrip().startswith(">")]
    text = "\n".join(lines)
    text = re.split(r"\n-- ?\n", text)[0]
    return text.strip()


def numbered_answers(text: str, n: int) -> list[str] | None:
    """CV-1.9: one question takes the whole reply; several take "1. ... 2. ..." in order. None if they don't fit."""
    if n == 1:
        return [text.strip()] if text.strip() else None
    found: dict[int, list[str]] = {}
    current = None
    for line in text.split("\n"):
        m = re.match(r"\s*(\d+)\s*[.):-]\s*(.*)", line)
        if m and 1 <= int(m.group(1)) <= n and int(m.group(1)) not in found:
            current = int(m.group(1))
            found[current] = [m.group(2)]
        elif current is not None and line.strip():
            found[current].append(line.strip())
    if sorted(found) != list(range(1, n + 1)):
        return None
    answers = [" ".join(found[i]).strip() for i in range(1, n + 1)]
    return answers if all(answers) else None


# --- backends ------------------------------------------------------------------------------------------------------

def _account(agent: Agent) -> dict:
    acc = channels.account(agent.id, "email")
    if acc is None:
        raise ConversationError("the agent has no email channel; connect one with `bta channel connect email`")
    return acc


def _sandbox_url(agent: Agent) -> str:
    from bta.accounts import credentials
    return (credentials.channel_secret(agent.id, "email", None) or {}).get("url", "http://127.0.0.1:8001")


def fetch(agent: Agent, since: float) -> list[Inbound]:
    acc = _account(agent)
    if acc["backend"] == "sandbox":
        with urllib.request.urlopen(f"{_sandbox_url(agent)}/__sandbox/agent_inbox", timeout=5) as r:
            raw = json.load(r)["messages"]
        return [Inbound(m["id"], m["thread"], parseaddr(m["from"])[1].lower(), m.get("auth") == "pass",
                        m["received"], m["subject"], m["body"], m["header_id"]) for m in raw if m["received"] >= since]
    if acc["backend"] != "gmail":
        raise ConversationError(f"the conversation needs the gmail or sandbox backend, not {acc['backend']}")
    session = connected.google_session(agent, None)
    listing = session.get(f"{GMAIL}/messages", params={"q": f"in:inbox -from:me after:{int(since) - 60}",
                                                       "maxResults": 25}, timeout=15)
    if listing.status_code != 200:
        raise ConversationError(f"Gmail returned HTTP {listing.status_code}")
    out = []
    for ref in listing.json().get("messages", []):
        if db.one("SELECT 1 FROM messages WHERE external_id = ?", ref["id"]):
            continue
        m = session.get(f"{GMAIL}/messages/{ref['id']}", params={"format": "full"}, timeout=15).json()
        h = {x["name"].lower(): x["value"] for x in m["payload"].get("headers", [])}
        sender = parseaddr(h.get("from", ""))[1].lower()
        out.append(Inbound(m["id"], m["threadId"], sender, sender_verified(h.get("authentication-results", ""), sender),
                           int(m["internalDate"]) / 1000, h.get("subject", ""), _gmail_text(m["payload"]),
                           h.get("message-id", "")))
    return out


def send(agent: Agent, to: str, subject: str, body: str, thread: str = "", in_reply_to: str = "") -> tuple[str, str]:
    """Returns the sent message's id and thread."""
    acc = _account(agent)
    if acc["backend"] == "sandbox":
        req = urllib.request.Request(f"{_sandbox_url(agent)}/__sandbox/agent_outbox", method="POST",
                                     data=json.dumps({"to": to, "subject": subject, "body": body, "thread": thread,
                                                      "in_reply_to": in_reply_to}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            sent = json.load(r)
        return sent["id"], sent["thread"]
    m = EmailMessage()
    m["To"], m["Subject"] = to, subject
    if in_reply_to:
        m["In-Reply-To"] = m["References"] = in_reply_to
    m.set_content(body)
    payload = {"raw": base64.urlsafe_b64encode(m.as_bytes()).decode(), **({"threadId": thread} if thread else {})}
    r = connected.google_session(agent, None).post(f"{GMAIL}/messages/send", json=payload, timeout=30)
    if not r.ok:
        raise ConversationError(f"Gmail returned HTTP {r.status_code} sending to the team"
                                + (" (connect the Google account again to grant gmail.compose)" if r.status_code == 403
                                   else ""))
    sent = r.json()
    return sent["id"], sent["threadId"]


# --- the log (CV-1.7) ----------------------------------------------------------------------------------------------

def _log(direction: str, kind: str, user_id: str | None, sender: str, run_id: str | None, external_id: str,
         thread: str, header_id: str, subject: str) -> None:
    db.execute("INSERT INTO messages (direction, channel, user_id, sender, run_id, kind, external_id, thread, header_id, "
               "subject, created_at) VALUES (?, 'email', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
               direction, user_id, sender, run_id, kind, external_id, thread, header_id, subject[:200], db.now())
    if run_id:
        who = users()[user_id].name if user_id in users() else sender
        db.add_event(run_id, None, "message", f"Email {'from' if direction == 'in' else 'to'} {who}: {kind}")


def _task_message(run_id: str) -> dict | None:
    return db.one("SELECT * FROM messages WHERE run_id = ? AND direction = 'in' AND kind = 'task'", run_id)


# --- receiving (CV-1.2 to CV-1.4, CV-1.9) --------------------------------------------------------------------------

def _reply(agent: Agent, msg: Inbound, user_id: str, kind: str, body: str, run_id: str | None = None) -> None:
    subject = msg.subject if msg.subject.lower().startswith("re:") else f"Re: {msg.subject or 'your message'}"
    ext, thread = send(agent, msg.sender, subject, body, msg.thread, msg.header_id)
    _log("out", kind, user_id, "", run_id, ext, thread, "", subject)


def handle(agent: Agent, msg: Inbound) -> str | None:
    """Handles one inbound message. Returns the run id it started or answered, if any."""
    from bta.engine import orchestrator
    user_id = member_by_email(msg.sender)
    if user_id is None or not msg.verified:  # CV-1.2 / CV-1.3: logged, never read
        _log("in", "ignored" if user_id is None else "ignored: sender check failed", user_id, msg.sender, None,
             msg.id, msg.thread, "", "")
        return None
    text = strip_quoted(msg.text)
    if find_secrets(msg.subject + "\n" + text):  # CV-1.4 / CR-2.7: dropped unstored, the sender warned
        _log("in", "dropped: looked like a secret", user_id, msg.sender, None, msg.id, msg.thread, "", "")
        _reply(agent, msg, user_id, "warning", "Your message looked like it held a password, code or card number, so "
               "it wasn't read or kept. Never send credentials to the agent; set them up in the app instead.")
        return None

    asked = db.one("SELECT m.run_id FROM messages m JOIN runs r ON r.id = m.run_id WHERE m.direction = 'out' AND "
                   "m.kind = 'questions' AND m.thread = ? AND r.status = 'waiting_for_answer' ORDER BY m.id DESC LIMIT 1",
                   msg.thread)
    if asked:  # CV-1.9: an answer to the open question round in this thread
        run_id = asked["run_id"]
        q = questions.pending(run_id)
        answers = numbered_answers(text, len(q["items"])) if q else None
        if answers is None:
            _log("in", "answer not understood", user_id, msg.sender, run_id, msg.id, msg.thread, msg.header_id,
                 msg.subject)
            _reply(agent, msg, user_id, "clarify", f"I couldn't match your reply to my {len(q['items'])} questions. "
                   f"Please reply with one numbered answer per question, like:\n1. ...\n2. ...", run_id)
            return None
        try:
            questions.answer(run_id, user_id, answers)
        except questions.AnswerRejected as e:
            _log("in", "answer rejected", user_id, msg.sender, run_id, msg.id, msg.thread, msg.header_id, msg.subject)
            _reply(agent, msg, user_id, "clarify", str(e), run_id)
            return None
        _log("in", "answer", user_id, msg.sender, run_id, msg.id, msg.thread, msg.header_id, msg.subject)
        asyncio.run(orchestrator.execute(run_id))
        return run_id

    subject = re.sub(r"^(re|fwd?):\s*", "", msg.subject.strip(), flags=re.I)
    prompt = "\n\n".join(p for p in (subject, text) if p)
    try:
        run_id = orchestrator.submit(prompt, user_id, agent.id)  # CV-1.2: exactly like the New task screen
    except orchestrator.PromptRejected as e:
        _log("in", "task rejected", user_id, msg.sender, None, msg.id, msg.thread, msg.header_id, msg.subject)
        _reply(agent, msg, user_id, "clarify", f"I can't take that task: {e}")
        return None
    _log("in", "task", user_id, msg.sender, run_id, msg.id, msg.thread, msg.header_id, msg.subject)
    asyncio.run(orchestrator.execute(run_id))
    return run_id


# --- sending to the team (CV-1.5) ----------------------------------------------------------------------------------

def _body(n: dict) -> str:
    link = f"{settings().app_url.rstrip('/')}/runs/{n['run_id']}" if n["run_id"] else settings().app_url
    if n["kind"] == "questions" and n["run_id"]:
        q = questions.pending(n["run_id"])
        if q:
            items = q["items"]
            lines = [f"I have {len(items)} question{'s' if len(items) > 1 else ''} before I can go on:", ""]
            for i, item in enumerate(items, 1):
                lines.append(f"{i}. {item['text']}" + (f" ({' / '.join(item['options'])})" if item.get("options") else ""))
            lines += ["", "Reply to this email with your answer" + (", numbered like the questions." if len(items) > 1
                                                                   else "."),
                      "", f"The run: {link} (sign in to see it)"]
            return "\n".join(lines)
    if n["kind"] == "run_report" and n["run_id"]:
        rep = (db.get_run(n["run_id"]) or {}).get("report") or {}
        lines = [rep.get("summary") or "", "", report.headline(rep) if rep else n["message"]]
        drafts = [a["description"] for a in rep.get("irreversible_actions", [])]
        if rep.get("done"):
            lines += ["", "Done:", *[f"- {d}" for d in rep["done"]]]
        if drafts:
            lines += ["", "Changes made (drafts wait for a person to send them):", *[f"- {d}" for d in drafts]]
        if rep.get("files"):
            lines += ["", "Files: " + ", ".join(rep["files"])]
        if rep.get("change_sets"):
            lines += ["", "Waiting for your review: proposed business knowledge changes in the app."]
        lines += ["", f"The run: {link} (sign in to see it)"]
        return "\n".join(ln for ln in lines).strip()
    return f"{n['message']}\n\n{link} (sign in to see it)"


def deliver(agent: Agent) -> int:
    """CV-1.5: in-app notifications not yet emailed, to members whose preferred channel is email."""
    sent = 0
    for n in db.query("SELECT * FROM notifications WHERE delivered_at IS NULL ORDER BY id"):
        to = email_of(n["user_id"], n["created_at"])
        if to is None:
            db.update("notifications", {"id": n["id"]}, delivered_at=-1)  # in-app only
            continue
        task = _task_message(n["run_id"]) if n["run_id"] else None
        if task and task["user_id"] == n["user_id"]:  # in the task's thread
            subject = task["subject"] if task["subject"].lower().startswith("re:") else f"Re: {task['subject']}"
            thread, reply_to = task["thread"], task["header_id"]
        else:
            run = db.get_run(n["run_id"]) if n["run_id"] else None
            subject = f"Agent: {(run['prompt'][:60] if run else n['kind'].replace('_', ' '))}"
            thread = reply_to = ""
        ext, thread = send(agent, to, subject, _body(n), thread, reply_to)
        _log("out", n["kind"], n["user_id"], "", n["run_id"], ext, thread, "", subject)
        db.update("notifications", {"id": n["id"]}, delivered_at=db.now())
        sent += 1
    return sent


def poll(agent_id: str | None = None, since: float | None = None) -> list[str]:
    """One pass: deliver what's waiting, handle new messages, deliver again. Returns the runs touched."""
    agent, _ = agent_and_role(agent_id)
    questions.expire()
    review.expire()  # TE-2.13
    deliver(agent)
    if since is None:
        last = db.one("SELECT MAX(created_at) t FROM messages WHERE direction = 'in'")
        since = (last["t"] if last and last["t"] else time.time()) - 3600  # already-handled ids are skipped
    runs = []
    for msg in sorted(fetch(agent, since), key=lambda m: m.received):
        if db.one("SELECT 1 FROM messages WHERE external_id = ? AND direction = 'in'", msg.id):
            continue
        run_id = handle(agent, msg)
        if run_id:
            runs.append(run_id)
        deliver(agent)
    return runs
