"""Outcome reports (UO-1.3) and stop reports (doc 05): what was done, what wasn't, why, and which
irreversible actions were taken."""

from bta import db
from bta.knowledge import inbox, memory

REASON_TEXT = {
    "review_rejected": "The review was rejected",
    "review_expired": "Nobody reviewed the suggestions in time",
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
    "wrong_record": "The page showed a different record than the row's, so nothing was submitted",
    "tool_failed": "A tool operation failed",
    "unknown_record": "A site showed something business knowledge doesn't have, so a proposal was made",
    "no_answer": "The agent's questions weren't answered in time",
    "executor_could_not_complete": "The agent reported it couldn't complete the step",
    "suspicious_instructions": "A page contained instructions aimed at the agent; they were ignored and the run stopped",
    "user_stop": "Stopped by the user",
    "kill_switch": "Stopped by the admin kill switch",
    "interrupted": "The service restarted mid-run",
    "unexpected_error": "An unexpected error occurred",
}


def _summary(run: dict) -> str:
    answer = (run["flags"] or {}).get("answer")
    if answer:
        return answer["text"] + (f"\n\nSources: {'; '.join(answer['sources'])}" if answer["sources"] else "")
    return (run["plan"] or {}).get("summary", "")


def build(run_id: str) -> dict:
    run = db.get_run(run_id)
    subs = db.subtasks(run_id)
    flags = run["flags"] or {}
    done, not_done = [], []
    for s in subs:
        label = f"Subtask {s['idx'] + 1} ({s['site_id'] or s.get('service_id') or ('discover' if s['kind'] in ('discover', 'investigate') else 'calculation')}): {s['goal']}"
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
        "summary": _summary(run),  # CV-1.8 / TE-2.14: the answer drawn from the rows read, else the planner's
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
        "records_used": [{"subtask": s["idx"] + 1, **r} for s in subs for r in (s["records_used"] or [])],  # BK-2.6
        "questions": [{"question": q["text"], "answer": a} for row in db.query(
            "SELECT * FROM questions WHERE run_id = ? ORDER BY round", run_id)
            for q, a in zip(row["items"], row["answers"] or [None] * len(row["items"]))],  # TE-2.3b
        "records_looked_up": flags.get("lookups", []),  # BK-9.2 / BK-2.6
        "consults": flags.get("consults", []),  # GA-1.12
        "memory": memory.counts(run_id),  # BK-9.5: what the run kept, by source
        "recalls": flags.get("recalls", 0),  # BK-9.6
        "self_answered": flags.get("self_answered", []),  # TE-2.3e
        "notes": [{"kind": n["kind"], "about": n["about"], "fact": n["fact"]}
                  for n in inbox.run_notes(run_id)],  # BK-9.1
        "change_sets": flags.get("change_sets", []),
        "proposals": flags.get("proposals", []),
        "texts": flags.get("texts", []),  # SM-1.6
        "proposal_issues": [m for x in flags.get("proposal_issues", []) for m in (x if isinstance(x, list) else [x])],
        "flagged_records": flags.get("flagged_records", []),
        "replanned": [h["replaced_subtask"] + 1 for h in run["plan_history"] or []],  # TE-5.8
        "files": [f["name"] for f in db.query("SELECT name FROM files WHERE run_id = ? ORDER BY created_at", run_id)],
        "knowledge_conflicts": flags.get("conflicts", []),
        "flagged_knowledge": flags.get("flagged_knowledge", []),
        "suspicious_instructions": flags.get("injections", []),
        "site_versions": run["site_versions"] or {},
        "tokens": run["tokens"],
        "duration_seconds": round(ended - started, 1),
    }


def headline(rep: dict) -> str:
    irr = len(rep["irreversible_actions"])
    if rep["status"] == "waiting_for_answer":
        return "Waiting for answers to the agent's questions. Nothing has been touched."
    if rep["status"] == "waiting_for_review":
        return "Waiting for your review of the agent's suggestions. Nothing has been written."
    if rep["status"] == "completed":
        return f"Run completed. {len(rep['done'])} subtask(s) done, {irr} irreversible action(s)."
    return (f"Run stopped: {rep['why']}. {irr} irreversible action(s) completed. "
            f"Resume {'is' if rep['resume_possible'] else 'is not'} possible.")


def as_text(rep: dict) -> str:
    lines = [headline(rep), *(["", rep["summary"]] if rep.get("summary") else []), "", "Done:", *[f"  - {d}" for d in rep["done"] or ["nothing"]],
             "Not done:", *[f"  - {d}" for d in rep["not_done"] or ["nothing"]],
             f"Why: {rep['why']}", f"Last completed step: {rep['last_completed_step']}",
             f"Actions taken: {rep['actions_taken']}", "Irreversible actions:"]
    lines += [f"  - {a['description']} ({'verified' if a['verified'] else 'NOT verified'})"
              for a in rep["irreversible_actions"]] or ["  - none"]
    if rep["knowledge_used"]:
        lines.append("Knowledge used: " + ", ".join(f"{k['name']} v{k['version']} (subtask {k['subtask']})"
                                                    for k in rep["knowledge_used"]))
    if rep.get("records_used"):
        lines.append("Records used: " + ", ".join(f"{r['name']} v{r['version']} (subtask {r['subtask']})"
                                                  for r in rep["records_used"]))
    for a in rep.get("self_answered", []):
        lines.append(f"Answered its own question “{a['question']}” from {a['source']}: {a['answer']}")
    if rep.get("memory"):
        lines.append("Kept in the run's memory: " + ", ".join(f"{n} {k}" for k, n in sorted(rep["memory"].items()))
                     + (f"; recalled {rep['recalls']} time(s)" if rep.get("recalls") else ""))
    if rep.get("records_looked_up"):
        lines.append("Records looked up: " + ", ".join(f"{r['name']} v{r['version']}" for r in rep["records_looked_up"]))
    for c in rep.get("consults", []):
        lines.append(f"Consulted {c['agent']}: {c['question']} — {c['answer']}")
    for n in rep.get("notes", []):
        lines.append(f"Noted for the knowledge inbox ({n['kind']}): {n['about']}: {n['fact']}")
    for q in rep.get("questions", []):
        lines.append(f"Asked: {q['question']} — answer: {q['answer'] if q['answer'] is not None else '(none yet)'}")
    for cs in rep.get("change_sets", []):
        lines.append(f"Change set: {cs}")
    for t in rep.get("texts", []):  # SM-1.6
        sent = ("sent to the test number" if t.get("test") else "sent") if t["sent"] else "not sent"
        lines.append(f"Text for {t['to']} ({t['phone']}), {sent}:")
        lines += [f"    {x}" for x in t["message"].splitlines()]
    for p in rep.get("proposals", []):
        lines.append(f"Proposal for the manager: {p}")
    for m in rep.get("proposal_issues", []):  # BK-6.2: what an import left out, and why
        lines.append(f"Left out of the proposed records: {m}")
    if rep.get("replanned"):
        lines.append("Re-planned subtask(s): " + ", ".join(str(n) for n in rep["replanned"]))
    for f in rep.get("files", []):
        lines.append(f"Output file: {f}")
    for key, title in (("knowledge_conflicts", "Prompt overrode knowledge"), ("flagged_knowledge", "Ignored knowledge"),
                       ("flagged_records", "Ignored business record"),
                       ("suspicious_instructions", "Ignored page instructions")):
        for item in rep[key]:
            lines.append(f"{title}: {item}")
    lines.append(f"Resume possible: {'yes' if rep['resume_possible'] else 'no'}")
    lines.append(f"Tokens: {rep['tokens']}, duration: {rep['duration_seconds']}s")
    return "\n".join(lines)
