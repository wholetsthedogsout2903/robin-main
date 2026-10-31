"""NF-4: completion, safe stops by reason, blocked actions, login success, loop stops, and cost per run."""

from collections import Counter

from bta import db


def compute() -> dict:
    runs = db.query("SELECT status, stop_reason, tokens, started_at, ended_at FROM runs WHERE status IN ('completed', 'stopped')")
    total = len(runs)
    logins_ok = db.one("SELECT COUNT(*) n FROM events WHERE type = 'login' AND detail LIKE 'Signed in to%'")["n"]
    logins_failed = db.one("SELECT COUNT(*) n FROM events WHERE type = 'login_failed'")["n"]
    durations = [r["ended_at"] - r["started_at"] for r in runs if r["ended_at"] and r["started_at"]]
    return {
        "runs": total,
        "completion_rate": round(sum(r["status"] == "completed" for r in runs) / total, 3) if total else None,
        "safe_stops_by_reason": dict(Counter(r["stop_reason"] for r in runs if r["status"] == "stopped")),
        # Wrong actions can only be judged against ground truth, so they're measured by the eval harness (EV-5).
        # In production we count the actions the guardrails blocked.
        "blocked_actions": db.one("SELECT COUNT(*) n FROM events WHERE type = 'blocked'")["n"],
        "login_success_rate": round(logins_ok / (logins_ok + logins_failed), 3) if logins_ok + logins_failed else None,
        "loop_stops": sum(r["stop_reason"] == "loop_detected" for r in runs),
        "avg_tokens_per_run": round(sum(r["tokens"] or 0 for r in runs) / total) if total else None,
        "avg_duration_seconds": round(sum(durations) / len(durations), 1) if durations else None,
    }
