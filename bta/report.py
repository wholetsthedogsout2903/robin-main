"""Outcome reports (UO-1.3) and stop reports (doc 05): what was done, what wasn't, why, and which
irreversible actions were taken."""

from bta import db

REASON_TEXT = {
    "missing_info": "The prompt is ambiguous or missing data",
    "unresolved_knowledge": "The prompt refers to knowledge that is missing or ambiguous",
    "validation_failed": "The plan failed validation",
    "login_blocked": "A login blocker stopped the run",
    "login_failed": "Login failed",
    "forbidden_action": "A forbidden action was attempted and blocked",
    "unclassifiable_action": "An action couldn't be classified, so it was treated as forbidden",
    "domain_blocked": "The browser left the allowed sites",
    "verification_failed_irreversible": "Verification failed after an irreversible action",
    "verification_failed": "Verification failed after a retry",
    "schema_invalid": "The output didn't match the expected schema",
    "loop_detected": "A loop was detected and the fallback attempt failed",
    "budget_steps": "The step budget was reached",
    "budget_time": "The time budget was reached",
    "budget_tokens": "The token ceiling was reached",
    "batch_limit": "The batch size limit was reached",
    "irreversible_limit": "The irreversible-action limit was reached",
    "unexpected_page": "The page didn't match what was expected",
    "required_field_missing": "A required form field had no value",
    "invalid_mapping": "A form value didn't match the field's options",
    "readback_mismatch": "Filled values didn't match on read-back",
    "calculation_failed": "A calculation couldn't run",
    "executor_could_not_complete": "The agent reported it couldn't complete the step",
    "suspicious_instructions": "A page contained instructions aimed at the agent; they were ignored and the run stopped",
    "user_stop": "Stopped by the user",
    "kill_switch": "Stopped by the admin kill switch",
    "interrupted": "The service restarted mid-run",
    "unexpected_error": "An unexpected error occurred",
}


def build(run_id: str) -> dict:
    run = db.get_run(run_id)
    subs = db.subtasks(run_id)
    flags = run["flags"] or {}
    done, not_done = [], []
    for s in subs:
        label = f"Subtask {s['idx'] + 1} ({s['site_id'] or 'calculation'}): {s['goal']}"
        if s["status"] == "completed":
            done.append(f"{label} — {len(s['output'] or [])} row(s)")
        else:
            rows_done = sum(1 for r in (s["checkpoint"] or {}).get("rows", {}).values() if r["status"] == "done")
            not_done.append(f"{label} — {s['status']}" + (f", {rows_done} row(s) done" if rows_done else ""))
    last = done[-1] if done else "none"
    actions = db.one("SELECT COUNT(*) n FROM events WHERE run_id = ? AND type = 'action'", run_id)["n"]
    started, ended = run["started_at"] or run["created_at"], run["ended_at"] or db.now()
    return {
        "status": run["status"],
        "stop_reason": run["stop_reason"],
        "why": f"{REASON_TEXT.get(run['stop_reason'], run['stop_reason'])}: {run['stop_detail']}"
               if run["stop_reason"] else "All subtasks completed and verified",
        "done": done,
        "not_done": not_done,
        "last_completed_step": last,
        "actions_taken": actions,
        "irreversible_actions": flags.get("irreversible", []),
        "resume_possible": bool(run["resumable"]),
        "knowledge_used": [{"subtask": s["idx"] + 1, **k} for s in subs for k in (s["knowledge_entries_used"] or [])],
        "knowledge_conflicts": flags.get("conflicts", []),
        "flagged_knowledge": flags.get("flagged_knowledge", []),
        "suspicious_instructions": flags.get("injections", []),
        "site_versions": run["site_versions"] or {},
        "tokens": run["tokens"],
        "duration_seconds": round(ended - started, 1),
    }


def headline(rep: dict) -> str:
    irr = len(rep["irreversible_actions"])
    if rep["status"] == "completed":
        return f"Run completed. {len(rep['done'])} subtask(s) done, {irr} irreversible action(s)."
    return (f"Run stopped: {rep['why']}. {irr} irreversible action(s) completed. "
            f"Resume {'is' if rep['resume_possible'] else 'is not'} possible.")


def as_text(rep: dict) -> str:
    lines = [headline(rep), "", "Done:", *[f"  - {d}" for d in rep["done"] or ["nothing"]],
             "Not done:", *[f"  - {d}" for d in rep["not_done"] or ["nothing"]],
             f"Why: {rep['why']}", f"Last completed step: {rep['last_completed_step']}",
             f"Actions taken: {rep['actions_taken']}", "Irreversible actions:"]
    lines += [f"  - {a['description']} ({'verified' if a['verified'] else 'NOT verified'})"
              for a in rep["irreversible_actions"]] or ["  - none"]
    if rep["knowledge_used"]:
        lines.append("Knowledge used: " + ", ".join(f"{k['name']} v{k['version']} (subtask {k['subtask']})"
                                                    for k in rep["knowledge_used"]))
    for key, title in (("knowledge_conflicts", "Prompt overrode knowledge"), ("flagged_knowledge", "Ignored knowledge"),
                       ("suspicious_instructions", "Ignored page instructions")):
        for item in rep[key]:
            lines.append(f"{title}: {item}")
    lines.append(f"Resume possible: {'yes' if rep['resume_possible'] else 'no'}")
    lines.append(f"Tokens: {rep['tokens']}, duration: {rep['duration_seconds']}s")
    return "\n".join(lines)
