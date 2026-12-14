"""Questions before writing (TE-2.3a to TE-2.3c, TE-2.16c): when a request is too vague, the run asks its requester a
short batch of specific questions, waits, and plans again with the answers. A discover step asks what it found it
can't settle, and resumes from its notebook with the answers. Nothing has been written while it waits."""

from bta import db
from bta.config import agent_and_role, settings
from bta.engine.planner import QuestionItem
from bta.safety.sensitive import find_secrets


class AskQuestions(Exception):
    """Raised during planning when the run should ask instead of stopping."""

    def __init__(self, items: list[QuestionItem], subtask: int | None = None):
        super().__init__("; ".join(q.text for q in items))
        self.items = items
        self.subtask = subtask  # TE-2.16c: a discover step's questions resume it; the planner's re-plan


class AnswerRejected(Exception):
    pass


def rounds(run_id: str) -> list[dict]:
    return db.query("SELECT * FROM questions WHERE run_id = ? ORDER BY round", run_id)


def can_ask(run_id: str, subtask: int | None = None) -> bool:
    """The planner has its rounds, and each discover step its own (TE-2.16c)."""
    return len([r for r in rounds(run_id) if r["subtask_idx"] == subtask]) < settings().questions.max_rounds


def ask(run_id: str, items: list[QuestionItem], subtask: int | None = None) -> list[dict]:
    """Stores one round (at most max_per_round questions) and sets the run waiting. Returns what was asked."""
    asked = [q.model_dump() for q in items[:settings().questions.max_per_round]]
    db.execute("INSERT INTO questions (run_id, round, items, asked_at, subtask_idx) VALUES (?, ?, ?, ?, ?)",
               run_id, len(rounds(run_id)) + 1, asked, db.now(), subtask)
    db.update("runs", {"id": run_id}, status="waiting_for_answer", stop_reason=None, stop_detail=None)
    return asked


def pending(run_id: str) -> dict | None:
    r = db.one("SELECT * FROM questions WHERE run_id = ? AND answered_at IS NULL ORDER BY round DESC", run_id)
    return r


def answer(run_id: str, user_id: str, answers: list[str]) -> None:
    """TE-2.3b: only the requester or the agent's manager answers. Answers are scanned like a prompt (CR-2.7) and
    are data: the planner and validator treat them like the prompt, so they can't grant anything (GA-1.4)."""
    run = db.get_run(run_id)
    if run is None or run["status"] != "waiting_for_answer":
        raise AnswerRejected("This run isn't waiting for answers.")
    agent, _ = agent_and_role(run["agent_id"])
    if user_id not in (run["user_id"], agent.manager_id):
        raise AnswerRejected("Only the person who asked for this task, or the agent's manager, can answer.")
    q = pending(run_id)
    if q is None or len(answers) != len(q["items"]):
        raise AnswerRejected(f"Answer each of the {len(q['items']) if q else 0} question(s).")
    if any(not a.strip() for a in answers):
        raise AnswerRejected("An answer is empty.")
    kinds = find_secrets("\n".join(answers))
    if kinds:
        raise AnswerRejected(f"An answer looks like it contains a secret ({', '.join(kinds)}), so it wasn't saved. "
                             "Never put credentials in an answer.")
    if (run["flags"] or {}).get("engine") == "coordinator":  # it goes on from its last turn, keeping the answers
        from bta.coordinator import loop
        loop.answer(run_id, answers, user_id)
        return
    db.update("questions", {"id": q["id"]}, answers=answers, answered_by=user_id, answered_at=db.now())
    from bta.knowledge import memory
    for item, a in zip(q["items"], answers):  # BK-9.5: what the requester said is the run's to refer back to
        memory.keep(run_id, agent.id, agent.customer_id, q["subtask_idx"], "answer", item["text"], a)
    qa = (run["answers"] or []) + [{"question": item["text"], "answer": a} for item, a in zip(q["items"], answers)]
    if q["subtask_idx"] is not None:  # TE-2.16c: the discover step that asked resumes from its notebook
        db.update("runs", {"id": run_id}, answers=qa, status="queued")
        return
    # The run plans again from the start with the prompt and every answer so far.
    db.update("runs", {"id": run_id}, answers=qa, plan=None, validation_result=None, status="queued")


def expire() -> list[str]:
    """TE-2.3a: a run whose questions go unanswered for the configured wait stops with a report."""
    from bta.engine import report
    cutoff = db.now() - settings().questions.wait_hours * 3600
    expired = []
    for r in db.query("SELECT id FROM runs WHERE status = 'waiting_for_answer'"):
        q = pending(r["id"])
        if q is not None and q["asked_at"] < cutoff:
            db.update("runs", {"id": r["id"]}, status="stopped", stop_reason="no_answer",
                      stop_detail=f"no answer within {settings().questions.wait_hours} hours", resumable=0,
                      ended_at=db.now())
            db.update("runs", {"id": r["id"]}, report=report.build(r["id"]))
            expired.append(r["id"])
    return expired
