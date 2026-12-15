"""The conversation with the team by text (doc 09 CV-1, SM-1; milestone 8e-b). Deterministic code, no LLM.

The agent's number is the one signed in to the texts backend (today the Messages app on this Mac, imessage.py). A
member's number is added only after they text back a code sent to it (CV-1.1), which is also their consent (SM-1.3).
A text from a confirmed number is the answer to that member's open question by text, or a new task, run by the
coordinator exactly like `bta co run` (CV-1.2); anything from another number is ignored and logged without its
content, never read by a model. STOP and HELP are handled here. The run's questions and its answer go back by text,
each starting with the agent's name, so its own texts are never read back as a member's.
"""

import asyncio
import hashlib
import secrets as pysecrets
import time

from bta import db
from bta.accounts import channels, conversation, imessage
from bta.config import Agent, agent_and_role, settings, users
from bta.safety.sensitive import find_secrets

CODE_SECONDS = 15 * 60
SAME_TEXT_SECONDS = 120      # a text that shows up twice (the owner's own conversation) is one message
MAX_CHARS = 1500
STOP = {"stop", "stopall", "unsubscribe", "cancel", "end", "quit"}
HELP = {"help", "info"}


class TextingError(Exception):
    pass


def _agent() -> Agent:
    from bta.coordinator import catalog
    return agent_and_role(catalog.load().agent_id)[0]


def _prefix(agent: Agent) -> str:
    return f"{agent.name}: "


def _link(run_id: str) -> str:
    return f"{settings().app_url.rstrip('/')}/runs/{run_id}"


def _hash(number: str, code: str) -> str:
    return hashlib.sha256(f"{number}:{code}".encode()).hexdigest()


# --- the log (CV-1.7) ----------------------------------------------------------------------------------------------

def _log(direction: str, kind: str, user_id: str | None, number: str, run_id: str | None = None,
         external_id: str = "", subject: str = "", received: float | None = None) -> None:
    """Never the text: an inbound one keeps only a hash of it and when it was received, to see it again as the same."""
    db.execute("INSERT INTO messages (direction, channel, user_id, sender, run_id, kind, external_id, thread, header_id, "
               "subject, created_at) VALUES (?, 'text', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
               direction, user_id, number if direction == "in" else "", run_id, kind, external_id, number,
               "" if received is None else f"{received:.3f}", subject[:200], db.now())
    if run_id:
        who = users()[user_id].name if user_id in users() else "someone"
        db.add_event(run_id, None, "message", f"Text {'from' if direction == 'in' else 'to'} {who}: {kind}")


def _send(agent: Agent, backend, number: str, kind: str, body: str, user_id: str | None,
          run_id: str | None = None, subject: str = "") -> None:
    body = _prefix(agent) + body.strip()
    if len(body) > MAX_CHARS:
        body = body[:MAX_CHARS - 1].rstrip() + "…"
    backend.send(number, body)
    _log("out", kind, user_id, number, run_id, subject=subject)


def _log_in(kind: str, user_id: str | None, t: imessage.Text, run_id: str | None = None) -> None:
    _log("in", kind, user_id, t.sender, run_id, t.id, _hash(t.sender, t.text), t.received)


# --- the agent's number, and members' numbers (CV-1.1) -------------------------------------------------------------

def connect(number: str, backend=imessage) -> str:
    """The agent's number: the one signed in to the backend. Checked without reading any message (CH-1.5)."""
    n = imessage.normalize(number)
    if not n.startswith("+"):
        raise TextingError("that isn't a phone number")
    shown = backend.check()
    channels.save_account(_agent(), "sms", "imessage", n, {}, "admin-cli")
    return shown


def agent_number(agent: Agent) -> str | None:
    acct = channels.account(agent.id, "sms")
    return acct["address"] if acct and acct["backend"] == "imessage" else None


def number_of(user_id: str) -> str | None:
    r = db.one("SELECT address FROM member_channels WHERE user_id = ? AND type = 'sms'", user_id)
    return r["address"] if r else None


def member_by_number(number: str) -> str | None:
    r = db.one("SELECT user_id FROM member_channels WHERE type = 'sms' AND address = ?", imessage.normalize(number))
    return r["user_id"] if r else None


def ask_to_confirm(user_id: str, number: str, backend=imessage) -> None:
    """CV-1.1: texts a code to the number; it's the member's once they text it back."""
    if user_id not in users():
        raise TextingError(f"there's no user '{user_id}'")
    n = imessage.normalize(number)
    if not n.startswith("+"):
        raise TextingError("that isn't a phone number")
    other = member_by_number(n)
    if other and other != user_id:
        raise TextingError(f"that number is already {other}'s")
    agent = _agent()
    if not agent_number(agent):
        raise TextingError("connect the agent's number first: bta conversation texts --number <its number>")
    code = f"{pysecrets.randbelow(10**6):06d}"
    _send(agent, backend, n, "confirm code", f"your code is {code}. Text it back to get questions and reports by "
          f"text and to text tasks. Reply STOP to stop, HELP for help.", user_id, subject=_hash(n, code))


def _pending(since: float) -> list[dict]:
    return db.query("SELECT user_id, thread number, subject hash FROM messages WHERE direction = 'out' AND channel = "
                    "'text' AND kind = 'confirm code' AND created_at > ? ORDER BY id DESC", since)


def _confirm(number: str, text: str) -> str | None:
    for p in _pending(time.time() - CODE_SECONDS):
        if p["number"] == number and p["hash"] == _hash(number, text.strip()):
            db.execute("UPDATE member_channels SET preferred = 0 WHERE user_id = ?", p["user_id"])
            db.execute("INSERT INTO member_channels (user_id, type, address, preferred, added_at) VALUES (?, 'sms', ?, "
                       "1, ?) ON CONFLICT(user_id, type) DO UPDATE SET address = excluded.address, preferred = 1, "
                       "added_at = excluded.added_at", p["user_id"], number, db.now())
            return p["user_id"]
    return None


def _stop(user_id: str) -> None:
    """SM-1.3: STOP turns texts off for that person, and their email (if any) becomes their channel."""
    db.execute("DELETE FROM member_channels WHERE user_id = ? AND type = 'sms'", user_id)
    db.execute("UPDATE member_channels SET preferred = 1 WHERE user_id = ? AND type = 'email'", user_id)


# --- receiving (CV-1.2 to CV-1.6) ----------------------------------------------------------------------------------

def _open_question(user_id: str) -> dict | None:
    """CV-1.6: the member's one open question round by text, if any."""
    return db.one("SELECT m.run_id FROM messages m JOIN runs r ON r.id = m.run_id WHERE m.direction = 'out' AND "
                  "m.channel = 'text' AND m.kind = 'questions' AND m.user_id = ? AND r.status = 'waiting_for_answer' "
                  "ORDER BY m.id DESC LIMIT 1", user_id)


def _run(agent: Agent, backend, number: str, user_id: str, run_id: str) -> None:
    from bta.coordinator import loop
    try:
        rep = asyncio.run(loop.execute(run_id))
    except Exception as e:  # the member hears it ended, whatever happened
        _send(agent, backend, number, "stopped", f"the run stopped on an error ({type(e).__name__}). {_link(run_id)}",
              user_id, run_id)
        return
    if rep.get("status") == "waiting_for_answer":
        qs = rep.get("questions") or []
        lines = [f"{i}. {q}" for i, q in enumerate(qs, 1)] if len(qs) > 1 else list(qs)
        how = "Reply with one numbered answer per question." if len(qs) > 1 else "Reply with your answer."
        _send(agent, backend, number, "questions", "\n".join(["Before I go on:", *lines, how]), user_id, run_id)
        return
    run = db.get_run(run_id) or {}
    answer = (rep.get("answer") or "").strip()
    head = "Done." if rep.get("objective_met") else "Partly done." if rep.get("partly_met") else (
        "Stopped." if run.get("status") == "stopped" else "Not done.")
    _send(agent, backend, number, "run_report", f"{head} {answer}\n\n{_link(run_id)}", user_id, run_id)


def handle(agent: Agent, t: imessage.Text, backend=imessage) -> str | None:
    """One inbound text. Returns the run it started or answered, if any."""
    from bta.coordinator import loop
    from bta.engine import orchestrator
    user_id = member_by_number(t.sender)
    if user_id is None:
        confirmed = _confirm(t.sender, t.text)
        _log_in("confirmed" if confirmed else "ignored", confirmed, t)
        if confirmed:
            _send(agent, backend, t.sender, "confirmed", "you're set. Text me a task any time; I'll text back my "
                  "questions and what I did. Reply STOP to stop.", confirmed)
        return None
    word = t.text.strip().lower().strip(".!")
    if word in STOP:
        _log_in("stop", user_id, t)
        _send(agent, backend, t.sender, "stopped texts", "you won't get texts from me any more. Questions and reports "
              "go to the app (and your email, if you've set one).", user_id)
        _stop(user_id)
        return None
    if word in HELP:
        _log_in("help", user_id, t)
        _send(agent, backend, t.sender, "help", "text me a task, like you'd text a colleague. I text back my questions "
              "and what I did, with a link to the run. Reply STOP to stop texts.", user_id)
        return None
    if find_secrets(t.text):  # CV-1.4 / CR-2.7: dropped unstored, the sender warned
        _log_in("dropped: looked like a secret", user_id, t)
        _send(agent, backend, t.sender, "warning", "your text looked like it held a password, code or card number, so "
              "it wasn't read or kept. Never text credentials; set them up in the app.", user_id)
        return None

    asked = _open_question(user_id)
    if asked:  # CV-1.6: an answer to their open question round
        run_id = asked["run_id"]
        q = db.one("SELECT items FROM questions WHERE run_id = ? AND answers IS NULL ORDER BY id DESC LIMIT 1", run_id)
        items = (q or {}).get("items") or []
        items = items if isinstance(items, list) else []
        answers = conversation.numbered_answers(t.text, len(items)) if items else None
        if answers is None:
            _log_in("answer not understood", user_id, t, run_id)
            _send(agent, backend, t.sender, "clarify", f"I couldn't match that to my {len(items)} questions. Reply "
                  "with one numbered answer per question, like:\n1. ...\n2. ...", user_id, run_id)
            return None
        loop.answer(run_id, answers, user_id)
        _log_in("answer", user_id, t, run_id)
        _run(agent, backend, t.sender, user_id, run_id)
        return run_id

    try:
        run_id = loop.submit(t.text.strip(), user_id)  # CV-1.2: exactly like `bta co run`
    except (orchestrator.PromptRejected, RuntimeError) as e:
        _log_in("task rejected", user_id, t)
        _send(agent, backend, t.sender, "clarify", f"I can't take that task: {e}", user_id)
        return None
    _log_in("task", user_id, t, run_id)
    _send(agent, backend, t.sender, "started", f"on it. {_link(run_id)}", user_id, run_id)
    _run(agent, backend, t.sender, user_id, run_id)
    return run_id


def poll(backend=imessage, since: float | None = None) -> list[str]:
    """One pass over new texts from members and from numbers waiting to confirm. Returns the runs touched."""
    agent = _agent()
    own = agent_number(agent)
    if not own:
        raise TextingError("connect the agent's number first: bta conversation texts --number <its number>")
    numbers = {r["address"] for r in db.query("SELECT address FROM member_channels WHERE type = 'sms'")}
    numbers |= {p["number"] for p in _pending(time.time() - CODE_SECONDS)}
    if since is None:
        last = db.one("SELECT MAX(created_at) t FROM messages WHERE direction = 'in' AND channel = 'text'")
        since = (last["t"] if last and last["t"] else time.time()) - 600   # already-handled ids are skipped
    runs = []
    for t in backend.fetch(numbers, since, {own}):
        if t.text.startswith(_prefix(agent)):
            continue                                   # the agent's own text, in the owner's own conversation
        if db.one("SELECT 1 FROM messages WHERE external_id = ? AND direction = 'in' AND channel = 'text'", t.id):
            continue
        if db.one("SELECT 1 FROM messages WHERE direction = 'in' AND channel = 'text' AND sender = ? AND subject = ? "
                  "AND header_id != '' AND ABS(CAST(header_id AS REAL) - ?) < ?", t.sender, _hash(t.sender, t.text),
                  t.received, SAME_TEXT_SECONDS):
            _log_in("same text again", None, t)
            continue
        run_id = handle(agent, t, backend)
        if run_id:
            runs.append(run_id)
    return runs
