"""What a coordinated run keeps: its turns, plan versions, subagents and their model calls, the working session
knowledge with its change log, held browser sessions, and every write. Everything is scrubbed of secrets before
it's kept."""

import json

from bta import db
from bta.safety.sensitive import scrub

STATUSES = ("reported", "confirmed", "superseded")


def objective_text(flags: dict) -> str:
    """The objective the first turn stated, laid out part by part, each with the source it rests on. A run from
    before objectives had parts shows its objective and test for done."""
    o = flags.get("objective_parts")
    if not o:
        return (f"Objective: {flags.get('objective') or '(state it this turn)'}\n"
                f"Test for done: {flags.get('done_test') or '(state it this turn)'}")

    def part(p) -> str:  # a part from before parts had a ref is plain text, or has no ref
        if isinstance(p, str):
            return f"- {p}"
        return f"- {p['what']} (from the {p['source']}" + (f": \"{p['ref'][:160]}\")" if p.get("ref") else ")")

    return "\n".join([f"Objective: {o['goal']}", f"Items: {o['items']}", "Each item ends with:",
                      *(part(r) for r in o["each_item"]),
                      *(["Not included:", *(part(x) for x in o["not_included"])] if o.get("not_included") else []),
                      f"Test for done: {o['done_test']}"])


def _clean(text, limit: int = 20000) -> str:
    return scrub(str(text or ""))[:limit]


# --- working session knowledge ---------------------------------------------------------------------------------

def add_fact(run_id: str, fact: str, by: str, evidence: str = "", status: str = "reported", from_report: str = "",
             reason: str = "") -> int:
    """One fact the run learned. The same fact added again while it's not superseded is kept once."""
    fact = _clean(fact, 4000).strip()
    if not fact:
        return 0
    same = db.one("SELECT id FROM session_knowledge WHERE run_id = ? AND fact = ? AND status != 'superseded'",
                  run_id, fact)
    if same:
        return same["id"]
    t = db.now()
    entry = db.execute("INSERT INTO session_knowledge (run_id, fact, added_by, evidence, status, created_at, "
                       "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)", run_id, fact, by, _clean(evidence, 2000),
                       status, t, t)
    _change(run_id, entry, "added" if status == "reported" else f"added as {status}", by, from_report, reason)
    return entry


def set_status(run_id: str, entry_id: int, status: str, by: str, reason: str = "") -> str | None:
    """Only the coordinator confirms or supersedes an entry. Returns why it couldn't, or None."""
    if status not in ("confirmed", "superseded"):
        return f"'{status}' isn't confirm or supersede"
    row = db.one("SELECT status FROM session_knowledge WHERE run_id = ? AND id = ?", run_id, entry_id)
    if row is None:
        return f"there's no entry {entry_id}"
    if row["status"] == status:
        return None
    db.update("session_knowledge", {"id": entry_id}, status=status, updated_at=db.now())
    _change(run_id, entry_id, status, by, "", reason)
    return None


def _change(run_id: str, entry_id: int, change: str, by: str, from_report: str, reason: str) -> None:
    db.execute("INSERT INTO session_knowledge_changes (run_id, entry_id, ts, change, by, from_report, reason) "
               "VALUES (?, ?, ?, ?, ?, ?, ?)", run_id, entry_id, db.now(), change, by, from_report,
               _clean(reason, 1000))


def facts(run_id: str, include_superseded: bool = True) -> list[dict]:
    rows = db.query("SELECT * FROM session_knowledge WHERE run_id = ? ORDER BY id", run_id)
    return rows if include_superseded else [r for r in rows if r["status"] != "superseded"]


def facts_text(run_id: str, include_superseded: bool = False, limit: int = 12000) -> str:
    lines = [f"[{r['id']}] ({r['status']}, from {r['added_by']}) {r['fact']}"
             + (f" | evidence: {r['evidence']}" if r["evidence"] else "")
             for r in facts(run_id, include_superseded)]
    text = "\n".join(lines) or "none yet"
    return text[-limit:]


def changes(run_id: str) -> list[dict]:
    return db.query("SELECT * FROM session_knowledge_changes WHERE run_id = ? ORDER BY id", run_id)


# --- turns and plan ------------------------------------------------------------------------------------------

def add_turn(run_id: str, turn: int, system: str, user: str, response: dict, tokens: int, seconds: float) -> None:
    db.execute("INSERT INTO coordinator_turns (run_id, turn, ts, shown_system, shown_user, response, tokens, seconds) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", run_id, turn, db.now(), _clean(system, 200000),
               _clean(user, 400000), response, tokens, round(seconds, 1))


def turns(run_id: str) -> list[dict]:
    return db.query("SELECT * FROM coordinator_turns WHERE run_id = ? ORDER BY turn", run_id)


def save_plan(run_id: str, turn: int, plan: list[dict], reason: str) -> bool:
    """A new version only when the plan changed. Returns whether it did."""
    last = db.one("SELECT version, plan FROM plan_versions WHERE run_id = ? ORDER BY version DESC LIMIT 1", run_id)
    if last and last["plan"] == plan:
        return False
    db.execute("INSERT INTO plan_versions (run_id, version, turn, ts, plan, reason) VALUES (?, ?, ?, ?, ?, ?)",
               run_id, (last["version"] if last else 0) + 1, turn, db.now(), plan, _clean(reason, 2000))
    return True


def plan_versions(run_id: str) -> list[dict]:
    return db.query("SELECT * FROM plan_versions WHERE run_id = ? ORDER BY version", run_id)


def current_plan(run_id: str) -> list[dict]:
    last = db.one("SELECT plan FROM plan_versions WHERE run_id = ? ORDER BY version DESC LIMIT 1", run_id)
    return last["plan"] if last else []


# --- subagents -----------------------------------------------------------------------------------------------

def new_subagent(run_id: str, turn: int, ref: str, type_: str, kind: str, brief: dict, checks: list[str]) -> dict:
    seq = (db.one("SELECT MAX(seq) n FROM subagents WHERE run_id = ?", run_id)["n"] or 0) + 1
    sid = db.new_id()
    db.execute("INSERT INTO subagents (id, run_id, seq, ref, turn, type, kind, brief, checks, status, started_at) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", sid, run_id, seq, ref, turn, type_, kind, brief, checks,
               "refused" if checks else "running", db.now())
    return {"id": sid, "seq": seq, "ref": ref}


def set_brief_text(sid: str, text: str) -> None:
    db.update("subagents", {"id": sid}, brief_text=_clean(text, 100000))


def end_subagent(sid: str, status: str, report: dict, tokens: int, ended_by: str = "itself") -> None:
    row = db.one("SELECT started_at FROM subagents WHERE id = ?", sid)
    t = db.now()
    text = json.dumps(report, default=str)
    try:
        kept = json.loads(scrub(text)) if len(text) < 60000 else {"summary": _clean(text, 60000)}
    except ValueError:
        kept = {"summary": _clean(text, 60000)}
    db.update("subagents", {"id": sid}, status=status, report=kept, tokens=tokens,
              seconds=round(t - (row["started_at"] or t), 1), ended_at=t, ended_by=ended_by)


def subagents(run_id: str) -> list[dict]:
    return db.query("SELECT * FROM subagents WHERE run_id = ? ORDER BY seq", run_id)


def add_call(run_id: str, sid: str, step: int, shown: str, response, result) -> None:
    db.execute("INSERT INTO subagent_calls (run_id, subagent_id, step, ts, shown, response, result) "
               "VALUES (?, ?, ?, ?, ?, ?, ?)", run_id, sid, step, db.now(), _clean(shown, 200000),
               response if isinstance(response, (dict, list)) else _clean(response, 20000),
               _clean(json.dumps(result, default=str) if not isinstance(result, str) else result, 40000))


def calls(sid: str) -> list[dict]:
    return db.query("SELECT * FROM subagent_calls WHERE subagent_id = ? ORDER BY id", sid)


# --- held sessions and writes --------------------------------------------------------------------------------

def open_session(run_id: str, site_id: str, login: str, turn: int, reason: str) -> str:
    hid = db.new_id()
    db.execute("INSERT INTO held_sessions (id, run_id, site_id, login, opened_at, opened_turn, open_reason, used_by) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", hid, run_id, site_id, login, db.now(), turn, _clean(reason, 1000), [])
    return hid


def held(run_id: str, site_id: str) -> dict | None:
    return db.one("SELECT * FROM held_sessions WHERE run_id = ? AND site_id = ? AND closed_at IS NULL", run_id, site_id)


def open_sessions(run_id: str) -> list[dict]:
    return db.query("SELECT * FROM held_sessions WHERE run_id = ? AND closed_at IS NULL ORDER BY opened_at", run_id)


def use_session(hid: str, ref: str) -> None:
    row = db.one("SELECT used_by, checks FROM held_sessions WHERE id = ?", hid)
    db.update("held_sessions", {"id": hid}, used_by=(row["used_by"] or []) + [ref], checks=(row["checks"] or 0) + 1)


def close_session(hid: str, reason: str) -> None:
    db.update("held_sessions", {"id": hid}, closed_at=db.now(), close_reason=_clean(reason, 1000))


def sessions(run_id: str) -> list[dict]:
    return db.query("SELECT * FROM held_sessions WHERE run_id = ? ORDER BY opened_at", run_id)


def add_write(run_id: str, sid: str, permission: str, target: str, row: dict, description: str, verified: bool,
              evidence: str, reported: bool = False, broke_hold: bool = False) -> None:
    """`reported`: taken from the subagent's own report of what it changed, not caught by code. `broke_hold`: made
    while the run's writes were held."""
    db.execute("INSERT INTO writes (run_id, subagent_id, permission, target, row, description, verified, evidence, "
               "reported, broke_hold, ts) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", run_id, sid, permission, target,
               row, _clean(description, 1000), int(verified), _clean(evidence, 2000), int(reported), int(broke_hold),
               db.now())


def writes(run_id: str, permission: str | None = None) -> list[dict]:
    if permission:
        return db.query("SELECT * FROM writes WHERE run_id = ? AND permission = ? ORDER BY id", run_id, permission)
    return db.query("SELECT * FROM writes WHERE run_id = ? ORDER BY id", run_id)
