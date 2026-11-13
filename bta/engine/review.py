"""Review before writing (TE-2.13): a step marked `review` ends with its rows waiting for a person. The run waits,
with nothing written; the agent's manager approves, corrects or drops rows in one place (the CLI first: a CSV file
with an `approve` column), and approving resumes the run with only the approved rows as the later steps' input.
Nothing is approved during a run (GA-3.8 stays the only runtime control); a review not acted on within its wait
expires and nothing is written."""

import csv
import io

from bta import db
from bta.config import agent_and_role, settings

APPROVE = "approve"
YES = {"yes", "y", "x", "1", "true", "ok"}


class WaitForReview(Exception):
    """Raised by the plan loop when a reviewed step's rows wait for a person."""

    def __init__(self, idx: int):
        super().__init__(f"subtask {idx + 1} waits for review")
        self.idx = idx


class ReviewRejected(Exception):
    pass


def get(run_id: str, idx: int | None = None) -> dict | None:
    if idx is None:
        return db.one("SELECT * FROM reviews WHERE run_id = ? ORDER BY subtask_idx DESC", run_id)
    return db.one("SELECT * FROM reviews WHERE run_id = ? AND subtask_idx = ?", run_id, idx)


def approved(run_id: str, idx: int) -> bool:
    """A follow-up run's rows were approved in the review of the run it follows (next_batch)."""
    source = ((db.get_run(run_id) or {}).get("flags") or {}).get("review_of")
    r = get(source or run_id, idx)
    return bool(r and r["status"] == "approved")


def open_review(run_id: str, idx: int, rows: list[dict]) -> None:
    if get(run_id, idx) is None:
        db.execute("INSERT INTO reviews (run_id, subtask_idx, status, review_rows, created_at) VALUES (?, ?, 'open', ?, ?)",
                   run_id, idx, rows, db.now())
    db.update("runs", {"id": run_id}, status="waiting_for_review", stop_reason=None, stop_detail=None)


def label_sources(row: dict) -> list[str]:
    """Classify's `<label>_source` columns: only where the `<label>` column is there too (an export's own
    "data_source" column isn't one)."""
    return [k for k in row if k.endswith("_source") and k[:-7] in row]


def _default_approve(row: dict) -> str:
    """A row is ticked when a label was suggested for it (classify's `<label>_source`: rule, record, history or
    model); a label left blank is simply not written. A row with nothing suggested waits for the reviewer."""
    sources = label_sources(row)
    if not sources:
        return "yes"
    return "yes" if any(str(row[k]).strip() not in ("", "kept") for k in sources) else ""


def as_csv(run_id: str) -> str:
    r = get(run_id)
    if r is None:
        raise ReviewRejected("This run has no review.")
    rows = r["review_rows"] or []
    cols = [APPROVE] + list(dict.fromkeys(k for row in rows for k in row))
    out = io.StringIO()
    w = csv.DictWriter(out, cols)
    w.writeheader()
    for row in rows:
        w.writerow({APPROVE: _default_approve(row), **row})
    return out.getvalue()


def _check(run_id: str, user_id: str) -> dict:
    run = db.get_run(run_id)
    if run is None or run["status"] != "waiting_for_review":
        raise ReviewRejected("This run isn't waiting for a review.")
    agent, _ = agent_and_role(run["agent_id"])
    if user_id != agent.manager_id:  # TE-2.13: the agent's manager reviews
        raise ReviewRejected("Only the agent's manager can review its suggestions.")
    return get(run_id)


def approve(run_id: str, user_id: str, edited_csv: str | None = None, all_ticked: bool = False) -> int:
    """Approves the ticked rows (from an edited export, or the default ticks), with any values corrected in the
    file. Returns how many were approved. The run is then queued to go on with those rows only."""
    r = _check(run_id, user_id)
    original = r["review_rows"] or []
    if edited_csv is not None:
        reader = csv.DictReader(io.StringIO(edited_csv.lstrip("﻿")))
        cols = [c for c in (reader.fieldnames or []) if c != APPROVE]
        if APPROVE not in (reader.fieldnames or []) or set(cols) != set(k for row in original for k in row):
            raise ReviewRejected("The file's columns don't match the review; export it again and edit only values "
                                 f"and the '{APPROVE}' column.")
        rows = list(reader)
        if len(rows) != len(original):
            raise ReviewRejected(f"The file has {len(rows)} rows; the review has {len(original)}. Don't add or "
                                 "delete rows; leave a row's approve column empty to drop it.")
        chosen = [{k: v for k, v in row.items() if k != APPROVE} for row in rows
                  if str(row.get(APPROVE, "")).strip().lower() in YES]
    elif all_ticked:
        chosen = [row for row in original if _default_approve(row)]
    else:
        raise ReviewRejected("Give the edited file, or approve the ticked rows as they are.")
    first = chosen[:_batch_size(run_id)]  # GA-2.2: the rest go in follow-up runs, one batch each (next_batch)
    db.update("reviews", {"run_id": run_id, "subtask_idx": r["subtask_idx"]}, status="approved",
              approved_rows=chosen, decided_by=user_id, decided_at=db.now(), written=len(first), followup_runs=[])
    db.update("subtasks", {"run_id": run_id, "idx": r["subtask_idx"]}, output=first)  # the later steps' input
    db.add_event(run_id, r["subtask_idx"], "review", f"{len(chosen)} of {len(original)} row(s) approved by {user_id}"
                 + (f"; this run writes the first {len(first)}, the rest in follow-up runs" if len(first) < len(chosen)
                    else ""))
    db.update("runs", {"id": run_id}, status="queued")
    return len(chosen)


def _batch_size(run_id: str) -> int:
    _, role = agent_and_role(db.get_run(run_id)["agent_id"])
    return role.limits.max_batch_size


def remaining(run_id: str) -> int:
    r = get(run_id)
    return len(r["approved_rows"] or []) - (r["written"] or 0) if r and r["status"] == "approved" else 0


def next_batch(run_id: str, user_id: str) -> tuple[str, int]:
    """TE-2.13 / GA-2.2: the next batch of approved rows, written by a follow-up run of the steps after the review,
    once the manager has checked the last one. Returns the new run's id and its row count."""
    r = get(run_id)
    if r is None or r["status"] != "approved":
        raise ReviewRejected("This run has no approved review.")
    src = db.get_run(run_id)
    agent, _ = agent_and_role(src["agent_id"])
    if user_id != agent.manager_id:
        raise ReviewRejected("Only the agent's manager can start the next batch.")
    followups = r["followup_runs"] or []
    last = db.get_run(followups[-1]) if followups else src
    if last["status"] != "completed":
        raise ReviewRejected(f"Run {last['id']} is {last['status']}; the next batch starts after it completes.")
    rows = (r["approved_rows"] or [])[r["written"] or 0:][:_batch_size(run_id)]
    if not rows:
        raise ReviewRejected("Every approved row has been written.")
    new = db.create_run(src["agent_id"], user_id, src["prompt"])
    db.update("runs", {"id": new}, plan=src["plan"], extracted_inputs=src["extracted_inputs"],
              knowledge_snapshot=src["knowledge_snapshot"], records_snapshot=src["records_snapshot"],
              site_versions=src["site_versions"], answers=src["answers"],
              flags={"review_of": run_id, "batch": len(followups) + 2})
    for s in db.subtasks(run_id):
        done = s["idx"] <= r["subtask_idx"]
        db.execute("INSERT INTO subtasks (run_id, idx, site_id, service_id, kind, goal, status, knowledge_entries_used, "
                   "records_used, output, checkpoint, attempts) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)",
                   new, s["idx"], s["site_id"], s["service_id"], s["kind"], s["goal"],
                   "completed" if done else "pending", s["knowledge_entries_used"], s["records_used"],
                   (rows if s["idx"] == r["subtask_idx"] else s["output"]) if done else None,
                   s["checkpoint"] if done else {"rows": {}})
    db.update("reviews", {"run_id": run_id, "subtask_idx": r["subtask_idx"]}, written=(r["written"] or 0) + len(rows),
              followup_runs=followups + [new])
    db.add_event(run_id, r["subtask_idx"], "review", f"Batch {len(followups) + 2}: {len(rows)} approved row(s) go to "
                                                     f"follow-up run {new}")
    db.add_event(new, None, "review", f"Follow-up of run {run_id}'s review (batch {len(followups) + 2}): "
                                      f"{len(rows)} approved row(s)")
    return new, len(rows)


def reject(run_id: str, user_id: str) -> None:
    r = _check(run_id, user_id)
    db.update("reviews", {"run_id": run_id, "subtask_idx": r["subtask_idx"]}, status="rejected", decided_by=user_id,
              decided_at=db.now())
    _stop(run_id, "review_rejected", f"the review was rejected by {user_id}; nothing was written")


def _stop(run_id: str, reason: str, detail: str) -> None:
    from bta.engine import report
    db.update("runs", {"id": run_id}, status="stopped", stop_reason=reason, stop_detail=detail, resumable=0,
              ended_at=db.now())
    db.update("runs", {"id": run_id}, report=report.build(run_id))


def expire() -> list[str]:
    """TE-2.13: a review not acted on within its wait expires; nothing is written."""
    cutoff = db.now() - settings().review_wait_days * 86400
    expired = []
    for r in db.query("SELECT * FROM reviews WHERE status = 'open' AND created_at < ?", cutoff):
        db.update("reviews", {"run_id": r["run_id"], "subtask_idx": r["subtask_idx"]}, status="expired")
        _stop(r["run_id"], "review_expired", f"no review within {settings().review_wait_days} days; nothing was written")
        expired.append(r["run_id"])
    return expired
