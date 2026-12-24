"""SQLite run store, knowledge and business knowledge stores, file index, credential references, audit log, and
in-app notifications."""

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from bta.config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY, agent_id TEXT, user_id TEXT, prompt TEXT,
  extracted_inputs TEXT, knowledge_snapshot TEXT, plan TEXT, validation_result TEXT, site_versions TEXT,
  status TEXT, stop_reason TEXT, stop_detail TEXT, resumable INTEGER DEFAULT 0, report TEXT,
  tokens INTEGER DEFAULT 0, irreversible_count INTEGER DEFAULT 0, stop_requested INTEGER DEFAULT 0,
  flags TEXT DEFAULT '{}', started_at REAL, ended_at REAL, created_at REAL
);
CREATE TABLE IF NOT EXISTS subtasks (
  run_id TEXT, idx INTEGER, site_id TEXT, kind TEXT, goal TEXT, status TEXT,
  knowledge_entries_used TEXT, output TEXT, verification TEXT, checkpoint TEXT,
  PRIMARY KEY (run_id, idx)
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, subtask_index INTEGER, ts REAL,
  type TEXT, detail TEXT, screenshot_ref TEXT
);
CREATE INDEX IF NOT EXISTS events_run ON events(run_id, id);
CREATE TABLE IF NOT EXISTS knowledge (
  id TEXT, version INTEGER, user_id TEXT, name TEXT, type TEXT, site_tags TEXT, content TEXT,
  formula_spec TEXT, deleted INTEGER DEFAULT 0, updated_at REAL, last_used_at REAL,
  PRIMARY KEY (id, version)
);
CREATE TABLE IF NOT EXISTS credential_refs (
  agent_id TEXT, site_id TEXT, secret_path TEXT, source TEXT, entered_by TEXT, status TEXT, updated_at REAL,
  PRIMARY KEY (agent_id, site_id)
);
CREATE TABLE IF NOT EXISTS credential_audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, agent_id TEXT, site_id TEXT, run_id TEXT, ts REAL, action TEXT, actor TEXT
);
CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, run_id TEXT, kind TEXT, message TEXT,
  created_at REAL, read INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS reviews (
  run_id TEXT, subtask_idx INTEGER, status TEXT, review_rows TEXT, approved_rows TEXT, decided_by TEXT,
  decided_at REAL, created_at REAL, PRIMARY KEY (run_id, subtask_idx)
);
CREATE TABLE IF NOT EXISTS member_channels (
  user_id TEXT, type TEXT, address TEXT, preferred INTEGER DEFAULT 0, added_at REAL,
  PRIMARY KEY (user_id, type)
);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, direction TEXT, channel TEXT, user_id TEXT, sender TEXT, run_id TEXT,
  kind TEXT, external_id TEXT, thread TEXT, header_id TEXT, subject TEXT, created_at REAL
);
CREATE TABLE IF NOT EXISTS channel_accounts (
  customer_id TEXT, agent_id TEXT, type TEXT, backend TEXT, address TEXT, secret_path TEXT, status TEXT, updated_at REAL,
  PRIMARY KEY (agent_id, type)
);
CREATE TABLE IF NOT EXISTS connected_accounts (
  customer_id TEXT, provider TEXT, account TEXT, scopes TEXT, secret_path TEXT, status TEXT, updated_at REAL,
  PRIMARY KEY (customer_id, provider)
);
CREATE TABLE IF NOT EXISTS verification_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, site_id TEXT, trigger TEXT, channel_type TEXT, outcome TEXT,
  started_at REAL, ended_at REAL
);
CREATE TABLE IF NOT EXISTS agent_state (agent_id TEXT PRIMARY KEY, killed INTEGER, updated_at REAL, updated_by TEXT);
CREATE TABLE IF NOT EXISTS business_records (
  id TEXT, version INTEGER, customer_id TEXT, collection TEXT, fields TEXT, external_ids TEXT, origin TEXT,
  status TEXT, verified_by TEXT, verified_at REAL, updated_by TEXT, updated_at REAL, last_used_at REAL,
  change_set_id TEXT, PRIMARY KEY (id, version)
);
CREATE TABLE IF NOT EXISTS knowledge_proposals (
  id TEXT PRIMARY KEY, customer_id TEXT, run_id TEXT, collection TEXT, record_id TEXT, field TEXT,
  observed_value TEXT, seen_at TEXT, status TEXT, decided_by TEXT, created_at REAL
);
CREATE TABLE IF NOT EXISTS change_sets (
  id TEXT PRIMARY KEY, customer_id TEXT, run_id TEXT, requested_by TEXT, items TEXT, proposal_ids TEXT, origin TEXT,
  status TEXT, decided_by TEXT, decided_at REAL, created_at REAL
);
CREATE TABLE IF NOT EXISTS questions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, round INTEGER, items TEXT, asked_at REAL, answers TEXT,
  answered_by TEXT, answered_at REAL
);
CREATE TABLE IF NOT EXISTS people (
  id TEXT PRIMARY KEY, customer_id TEXT, name TEXT, email TEXT, role TEXT, password_hash TEXT, status TEXT,
  invited_by TEXT, created_at REAL, updated_at REAL
);
CREATE TABLE IF NOT EXISTS invites (
  token_sha256 TEXT PRIMARY KEY, person_id TEXT, created_by TEXT, created_at REAL, expires_at REAL, used_at REAL
);
CREATE TABLE IF NOT EXISTS custom_sites (
  id TEXT PRIMARY KEY, name TEXT, base_url TEXT, login_url TEXT, allowed_domains TEXT, logged_in_selector TEXT,
  mfa_type TEXT, notes TEXT, version INTEGER, created_by TEXT, created_at REAL, updated_by TEXT, updated_at REAL
);
CREATE TABLE IF NOT EXISTS google_sign_in (
  user_id TEXT PRIMARY KEY, google_sub TEXT UNIQUE, email TEXT, linked_at REAL
);
CREATE TABLE IF NOT EXISTS site_map (
  customer_id TEXT, site_id TEXT, path TEXT, data TEXT, first_run TEXT, last_run TEXT, seen_at REAL,
  PRIMARY KEY (customer_id, site_id, path)
);
CREATE TABLE IF NOT EXISTS site_routes (
  id TEXT PRIMARY KEY, customer_id TEXT, site_id TEXT, kind TEXT, steps TEXT, state TEXT, broke_at TEXT,
  runs TEXT, replaced_by TEXT, created_at REAL, updated_at REAL
);
CREATE TABLE IF NOT EXISTS agent_steps (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, subtask_index INTEGER, step INTEGER, ts REAL,
  url TEXT, title TEXT, seconds REAL, tokens INTEGER, screenshot_ref TEXT, data TEXT
);
CREATE INDEX IF NOT EXISTS agent_steps_run ON agent_steps(run_id, id);
CREATE TABLE IF NOT EXISTS lessons (
  id TEXT PRIMARY KEY, customer_id TEXT, run_id TEXT, source TEXT, lesson TEXT, evidence TEXT, created_at REAL,
  replaced_by TEXT, replaced_at REAL
);
CREATE INDEX IF NOT EXISTS lessons_customer ON lessons(customer_id, replaced_by);
CREATE TABLE IF NOT EXISTS run_memory (
  id TEXT PRIMARY KEY, customer_id TEXT, agent_id TEXT, run_id TEXT, subtask_index INTEGER, source TEXT, about TEXT,
  fact TEXT, data TEXT, created_at REAL
);
CREATE INDEX IF NOT EXISTS run_memory_run ON run_memory(run_id, created_at);
CREATE INDEX IF NOT EXISTS run_memory_agent ON run_memory(agent_id, created_at);
CREATE TABLE IF NOT EXISTS files (
  id TEXT PRIMARY KEY, customer_id TEXT, name TEXT, sha256 TEXT, path TEXT, size INTEGER, origin TEXT,
  run_id TEXT, subtask_index INTEGER, created_at REAL
);
-- The coordinator and its subagents. A subagent's browser steps go to agent_steps and its events to events, under
-- its number in the run (subtask_index = seq).
CREATE TABLE IF NOT EXISTS coordinator_turns (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, turn INTEGER, ts REAL, shown_system TEXT, shown_user TEXT,
  response TEXT, tokens INTEGER, seconds REAL
);
CREATE INDEX IF NOT EXISTS coordinator_turns_run ON coordinator_turns(run_id, turn);
CREATE TABLE IF NOT EXISTS plan_versions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, version INTEGER, turn INTEGER, ts REAL, plan TEXT, reason TEXT
);
CREATE TABLE IF NOT EXISTS subagents (
  id TEXT PRIMARY KEY, run_id TEXT, seq INTEGER, ref TEXT, turn INTEGER, type TEXT, kind TEXT, brief TEXT,
  brief_text TEXT, checks TEXT, status TEXT, report TEXT, tokens INTEGER, seconds REAL, started_at REAL,
  ended_at REAL, ended_by TEXT, held_session_id TEXT
);
CREATE INDEX IF NOT EXISTS subagents_run ON subagents(run_id, seq);
CREATE TABLE IF NOT EXISTS subagent_calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, subagent_id TEXT, step INTEGER, ts REAL, shown TEXT,
  response TEXT, result TEXT
);
CREATE TABLE IF NOT EXISTS session_knowledge (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, fact TEXT, added_by TEXT, evidence TEXT, status TEXT,
  created_at REAL, updated_at REAL
);
CREATE TABLE IF NOT EXISTS session_knowledge_changes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, entry_id INTEGER, ts REAL, change TEXT, by TEXT,
  from_report TEXT, reason TEXT
);
CREATE TABLE IF NOT EXISTS held_sessions (
  id TEXT PRIMARY KEY, run_id TEXT, site_id TEXT, login TEXT, opened_at REAL, opened_turn INTEGER, open_reason TEXT,
  closed_at REAL, close_reason TEXT, checks INTEGER DEFAULT 0, used_by TEXT
);
CREATE TABLE IF NOT EXISTS writes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, subagent_id TEXT, permission TEXT, target TEXT, row TEXT,
  description TEXT, verified INTEGER, evidence TEXT, ts REAL
);
-- A task run by the coordinator on a cadence. A run it starts names it in its flags (schedule_id).
CREATE TABLE IF NOT EXISTS schedules (
  id TEXT PRIMARY KEY, user_id TEXT, prompt TEXT, cadence TEXT, at_time TEXT, weekday INTEGER, monthday INTEGER,
  timezone TEXT, hold_writes INTEGER DEFAULT 0, active INTEGER DEFAULT 1, next_at REAL, last_run_id TEXT,
  last_error TEXT, created_at REAL
);
"""

# Columns added after a table was first created. init() adds any that an existing database is missing.
ADDED_COLUMNS = {
    "runs": {"answers": "TEXT", "plan_history": "TEXT", "records_snapshot": "TEXT", "token_base": "INTEGER DEFAULT 0"},
    "notifications": {"delivered_at": "REAL"},
    "questions": {"subtask_idx": "INTEGER"},
    "reviews": {"written": "INTEGER DEFAULT 0", "followup_runs": "TEXT"},
    "custom_sites": {"removed": "INTEGER DEFAULT 0"},
    "writes": {"reported": "INTEGER DEFAULT 0", "broke_hold": "INTEGER DEFAULT 0"},
    "subtasks": {"service_id": "TEXT", "instruction": "TEXT", "attempts": "INTEGER DEFAULT 0", "records_used": "TEXT"},
}

JSON_COLS = {
    "extracted_inputs", "knowledge_snapshot", "plan", "validation_result", "site_versions", "report", "flags",
    "knowledge_entries_used", "output", "verification", "checkpoint", "site_tags", "formula_spec",
    "fields", "external_ids", "origin", "items", "proposal_ids", "answers", "plan_history", "records_snapshot",
    "records_used", "allowed_domains", "review_rows", "approved_rows", "followup_runs",
    "brief", "checks", "response", "row", "used_by",
}


def db_path() -> Path:
    return settings().data_path / "bta.sqlite3"


def init() -> None:
    settings().data_path.mkdir(parents=True, exist_ok=True)
    with conn() as c:
        c.executescript(SCHEMA)
        for table, cols in ADDED_COLUMNS.items():
            have = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
            for name, type_ in cols.items():
                if name not in have:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {type_}")
        c.execute("UPDATE runs SET status = 'waiting_for_answer' WHERE status = 'waiting_for_answers'")  # one name
        _lessons_from_old_inbox(c)


def _lessons_from_old_inbox(c) -> None:
    """The knowledge inbox is gone: notes it never filed into a record or a site map become lessons, then it's
    dropped. Notes it filed are already in the records or the site maps."""
    if not c.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'knowledge_inbox'").fetchone():
        return
    for n in c.execute("SELECT * FROM knowledge_inbox WHERE kind = 'business' AND status IN ('new', 'skipped') "
                       "ORDER BY created_at").fetchall():
        lesson = (f"{n['about']}: {n['fact']}" if n["about"] else n["fact"]).strip()
        if lesson and not c.execute("SELECT 1 FROM lessons WHERE customer_id = ? AND lesson = ?",
                                    (n["customer_id"], lesson)).fetchone():
            c.execute("INSERT INTO lessons (id, customer_id, run_id, source, lesson, evidence, created_at) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?)", (new_id(), n["customer_id"], n["run_id"], n["agent_id"] or "",
                                                     lesson, n["evidence"] or "", n["created_at"]))
    c.execute("DROP TABLE knowledge_inbox")


@contextmanager
def conn():
    c = sqlite3.connect(db_path(), timeout=30, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    try:
        yield c
        c.commit()
    finally:
        c.close()


def _decode(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    for k in JSON_COLS & d.keys():
        # Only text holds JSON: a column of another table with the same name may be a plain number
        if isinstance(d[k], (str, bytes)):
            d[k] = json.loads(d[k])
    return d


def _encode(v):
    return json.dumps(v) if isinstance(v, (dict, list)) else v


def query(sql: str, *args) -> list[dict]:
    with conn() as c:
        return [_decode(r) for r in c.execute(sql, args).fetchall()]


def one(sql: str, *args) -> dict | None:
    rows = query(sql, *args)
    return rows[0] if rows else None


def execute(sql: str, *args) -> int:
    with conn() as c:
        return c.execute(sql, [_encode(a) for a in args]).lastrowid


def update(table: str, where: dict, **values) -> None:
    sets = ", ".join(f"{k} = ?" for k in values)
    conds = " AND ".join(f"{k} = ?" for k in where)
    execute(f"UPDATE {table} SET {sets} WHERE {conds}", *values.values(), *where.values())


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def now() -> float:
    return time.time()


# --- runs -------------------------------------------------------------------------------------------------

def create_run(agent_id: str, user_id: str, prompt: str) -> str:
    run_id = new_id()
    execute(
        "INSERT INTO runs (id, agent_id, user_id, prompt, status, created_at) VALUES (?, ?, ?, ?, 'queued', ?)",
        run_id, agent_id, user_id, prompt, now(),
    )
    return run_id


def get_run(run_id: str) -> dict | None:
    return one("SELECT * FROM runs WHERE id = ?", run_id)


def subtasks(run_id: str) -> list[dict]:
    return query("SELECT * FROM subtasks WHERE run_id = ? ORDER BY idx", run_id)


def events(run_id: str, after_id: int = 0) -> list[dict]:
    return query("SELECT * FROM events WHERE run_id = ? AND id > ? ORDER BY id", run_id, after_id)


def add_event(run_id: str, subtask_index: int | None, type_: str, detail: str, screenshot_ref: str | None = None) -> None:
    execute(
        "INSERT INTO events (run_id, subtask_index, ts, type, detail, screenshot_ref) VALUES (?, ?, ?, ?, ?, ?)",
        run_id, subtask_index, now(), type_, detail, screenshot_ref,
    )


def add_agent_step(run_id: str, subtask_index: int | None, step: dict) -> None:
    """UO-1.2b: one browser step, as bta.browser.steps.record made it (already scrubbed)."""
    execute(
        "INSERT INTO agent_steps (run_id, subtask_index, step, ts, url, title, seconds, tokens, screenshot_ref, data) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        run_id, subtask_index, step.get("step"), now(), step.get("url"), step.get("title"), step.get("seconds"),
        step.get("tokens"), step.get("screenshot_ref"), json.dumps(step.get("data", {})),
    )


def agent_steps(run_id: str) -> list[dict]:
    rows = query("SELECT * FROM agent_steps WHERE run_id = ? ORDER BY id", run_id)
    for r in rows:
        r["data"] = json.loads(r["data"] or "{}")
    return rows


def notify(user_id: str, run_id: str | None, kind: str, message: str) -> None:
    execute(
        "INSERT INTO notifications (user_id, run_id, kind, message, created_at) VALUES (?, ?, ?, ?, ?)",
        user_id, run_id, kind, message, now(),
    )


# --- kill switch (GA-3.7) ---------------------------------------------------------------------------------

def is_killed(agent_id: str) -> bool:
    row = one("SELECT killed FROM agent_state WHERE agent_id = ?", agent_id)
    return bool(row and row["killed"])


def set_killed(agent_id: str, killed: bool, by: str) -> None:
    execute(
        "INSERT INTO agent_state (agent_id, killed, updated_at, updated_by) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(agent_id) DO UPDATE SET killed = excluded.killed, updated_at = excluded.updated_at, "
        "updated_by = excluded.updated_by",
        agent_id, int(killed), now(), by,
    )


def purge_expired(retention_days: int) -> int:
    """NF-2: 30-day default retention for screenshots and logs."""
    cutoff = now() - retention_days * 86400
    old = query("SELECT id FROM runs WHERE created_at < ?", cutoff)
    for r in old:
        execute("DELETE FROM events WHERE run_id = ?", r["id"])
        execute("DELETE FROM agent_steps WHERE run_id = ?", r["id"])  # UO-1.2b: kept as long as screenshots
        shots = settings().data_path / "screenshots" / r["id"]
        if shots.exists():
            for f in shots.iterdir():
                f.unlink()
            shots.rmdir()
    return len(old)
