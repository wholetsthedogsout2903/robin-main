"""Step agents (01-architecture): each kind of subtask is its own agent behind one interface, so the orchestrator
only runs the plan. An agent takes a StepTask and returns its output rows and how they were verified. Every agent's
calls go through the policy hooks (GA-3.9), and every agent can look records up and note what it learns (BK-9).

- browse: a browser agent reads a site (TE-3)
- form: fills and submits a site's form, or edits a record with the browser agent (TE-4)
- tool: one service operation, run by code (TE-3.8)
- discover: a read-only loop that works out what a task needs (TE-2.16)
- calculate: a stored formula, run by code (TE-2.7)

A new kind of step is a new module with a `run(task)` and an entry in STEP_AGENTS.
"""

from dataclasses import dataclass

from bta.engine.planner import Plan, SubtaskPlan
from bta.engine.run_context import RunContext


@dataclass
class StepTask:
    """What a step agent gets: the run, the plan and its step, and only this step's context (TE-3.1, BK-2.4)."""
    ctx: RunContext
    plan: Plan
    idx: int
    step: SubtaskPlan
    rows_in: list[dict]               # input rows (prompt table, records, or an earlier step's output)
    entries: list[dict]               # the requester's knowledge this step needs (TE-3.4)
    recs: list[tuple[dict, str]]      # the records this step needs, with their names (BK-2.4)
    records: list[dict]               # the run's pinned records (BK-2.3)
    checkpoint: dict                  # resumable state (TE-5.3)


from bta.engine.steps import browse, calculate, discover, form, tool  # noqa: E402

STEP_AGENTS = {
    "browse": browse.run,
    "form": form.run,
    "tool": tool.run,
    "discover": discover.run,
    "investigate": discover.run,
    "calculate": calculate.run,
}
