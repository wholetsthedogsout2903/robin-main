"""Orchestrator: the run's coordinator. It plans (through the planner), validates the plan, pins the knowledge and
records it uses, then runs the plan's steps in order, handing each to its step agent (bta/engine/steps) with only
that step's context, and carries state between them (01-architecture, execution flow steps 1-7). It also asks
questions before execution (TE-2.3a), waits for reviews (TE-2.13), recovers a stopped run one subtask at a time
(TE-5.4 to TE-5.9), and writes the report. What each kind of step does lives in its agent; the checks around every
agent's calls live in the policy hooks (GA-3.9)."""

import io
import json
import re
import traceback

from pydantic import BaseModel

from bta import db
from bta.accounts import credentials
from bta.knowledge import business, memory
from bta.tools import files
from bta.knowledge import user as knowledge
from bta.engine import llm
from bta.browser import login
from bta.tools import pdf
from bta.engine import planner
from bta.engine import questions
from bta.engine import report
from bta.engine import self_answer
from bta.engine import review
from bta.browser.runtime import Runtime
from bta.config import (agent_and_role, industry_pack, service_profiles, settings, site_profile_hash,
                        site_profiles)
from bta.browser.executor import safe_field_name
from bta.safety.guardrails import IRREVERSIBLE_TYPES
from bta.engine.llm import TokenMeter
from bta.engine.planner import Plan, QuestionItem, SubtaskPlan
from bta.engine.run_context import RunContext, StopRun
from bta.safety.sensitive import find_secrets, scrub
from bta.engine.validator import effective_forbidden, resolve_knowledge, subtask_action_types, validate
from bta import prompts
from bta.engine.steps import STEP_AGENTS, StepTask
# Names other modules and tests use from here: the step agents live in bta/engine/steps (GA-3.9 for their calls).
from bta.engine.steps.browse import _save_downloads, _task_text  # noqa: F401
from bta.engine.steps.common import validate_rows  # noqa: F401
from bta.engine.steps.discover import (Turn, _discover, _discover_context, _repeats, _saved_file_read,  # noqa: F401
                                       _view, _write_after)
from bta.engine.steps.proposals import MappedChange  # noqa: F401
from bta.engine.steps.tool import _result_rows, _tool  # noqa: F401
from bta.engine.steps.common import _writes
from bta.engine.steps.discover import FINDING_FIELDS, STAGED_BASIS
from bta.engine.steps.proposals import ChangeMapping, _draft_import, _keep_incomplete, _match_records, _propose_records


class PromptRejected(Exception):
    pass


# --- submit / resume / stop ---------------------------------------------------------------------------------

def submit(prompt: str, user_id: str, agent_id: str | None = None) -> str:
    """TE-1.1: the prompt is the only run input. CR-2.7: a prompt holding a secret is rejected and not stored.
    GA-1.6: the user picks the agent; the first one is the default."""
    agent = screen(prompt, agent_id)
    _ensure_idle(agent.id)
    return db.create_run(agent.id, user_id, prompt)


def screen(prompt: str, agent_id: str | None = None):
    """The refusals a prompt gets before anything is stored or sent to a model; returns the agent."""
    try:
        agent, _ = agent_and_role(agent_id)
    except KeyError:
        raise PromptRejected(f"There's no agent '{agent_id}'.")
    questions.expire()
    review.expire()  # TE-2.13
    if not prompt.strip():
        raise PromptRejected("The prompt is empty.")
    kinds = find_secrets(prompt)
    if kinds:
        raise PromptRejected(
            f"This prompt looks like it contains a secret ({', '.join(kinds)}), so it was rejected and not saved. "
            "Never put credentials in a prompt. Use the Credentials screen instead.")
    if db.is_killed(agent.id):
        raise PromptRejected("An admin has stopped all runs for this agent (kill switch).")
    return agent


def submit_subtask(s: SubtaskPlan, user_id: str, agent_id: str | None = None) -> str:
    """A hand-written browse subtask, run exactly as a planned one (same task text, guards and report) with no
    planner call: for trying a goal and approach on a site step by step, like `bta tool` for services."""
    agent, role = agent_and_role(agent_id)
    plan = _normalize(Plan(status="ok", subtasks=[s]))
    errors = validate(plan, agent, role, site_profiles(), [], [])  # TE-2.4: the same checks as a planned run
    if errors:
        raise PromptRejected("; ".join(errors))
    run_id = submit(f"(hand-written subtask on {s.site_id}) {s.goal}", user_id, agent.id)
    db.update("runs", {"id": run_id}, plan=plan.model_dump(), validation_result={"ok": True, "errors": []},
              flags={"hand_written": True},
              site_versions={s.site_id: {"version": site_profiles()[s.site_id].version,  # SP-1.3
                                         "hash": site_profile_hash(s.site_id)}})
    _insert_subtask(run_id, 0, plan.subtasks[0], [], [])
    return run_id


def _ensure_idle(agent_id: str) -> None:
    """One browser profile runs one task at a time, whichever agent uses it (parallel agents are out of scope). A run waiting
    for answers has touched nothing, so it doesn't hold the agent (TE-2.3a)."""
    from bta.config import agents
    known = agents()
    profile = known[agent_id][0].browser_profile_ref if agent_id in known else None
    sharing = [a.id for a, _ in known.values() if a.browser_profile_ref == profile] or [agent_id]
    busy = db.one(f"SELECT id FROM runs WHERE agent_id IN ({', '.join('?' * len(sharing))}) "
                  "AND status IN ('queued', 'running')", *sharing)
    if busy:
        raise PromptRejected(f"The agent is busy with run {busy['id']}. Try again when it finishes.")


def request_resume(run_id: str, user_id: str) -> None:
    """TE-5.4: re-submit a stopped run from history. It continues from its checkpoint with no new input."""
    run = db.get_run(run_id)
    if not run or run["user_id"] != user_id:
        raise PromptRejected("Run not found.")
    if run["status"] != "stopped" or not run["resumable"]:
        raise PromptRejected("This run can't be resumed.")
    if db.is_killed(run["agent_id"]):
        raise PromptRejected("An admin has stopped all runs for this agent (kill switch).")
    _ensure_idle(run["agent_id"])
    db.update("runs", {"id": run_id}, status="queued", stop_requested=0, token_base=run["tokens"] or 0)  # GA-2.3


def request_answer(run_id: str, user_id: str, answers: list[str]) -> None:
    """TE-2.3a / TE-2.3b: answers queue the run to plan again."""
    run = db.get_run(run_id)
    if run is None:
        raise PromptRejected("Run not found.")
    if db.is_killed(run["agent_id"]):
        raise PromptRejected("An admin has stopped all runs for this agent (kill switch).")
    _ensure_idle(run["agent_id"])
    try:
        questions.answer(run_id, user_id, answers)
    except questions.AnswerRejected as e:
        raise PromptRejected(str(e))


def request_stop(run_id: str, user_id: str) -> None:
    """GA-3.8: only the user who started the run can stop it."""
    run = db.get_run(run_id)
    if not run or run["user_id"] != user_id:
        raise PromptRejected("Only the user who started this run can stop it.")
    if run["status"] == "waiting_for_answer":  # nothing is running to see the flag: stop it now
        from bta.engine import report
        db.update("runs", {"id": run_id}, status="stopped", stop_reason="user_stop", stop_detail="stopped by the user",
                  resumable=0, ended_at=db.now())
        db.update("runs", {"id": run_id}, report=report.build(run_id))
        return
    db.update("runs", {"id": run_id}, stop_requested=1)


def recover_interrupted() -> None:
    """NF-3: runs cut off by a process restart become stopped and resumable from their checkpoint
    (a run that hadn't been planned yet simply plans again when it's resumed)."""
    for r in db.query("SELECT id FROM runs WHERE status IN ('running', 'queued')"):
        db.update("runs", {"id": r["id"]}, status="stopped", stop_reason="interrupted",
                  stop_detail="the service restarted mid-run", resumable=1, ended_at=db.now())


# --- recovery of one subtask (TE-5.7 to TE-5.9) -------------------------------------------------------------------

def _depends_on(s: SubtaskPlan, k: int) -> bool:
    refs = [s.input_source or ""] + [a.value_from or "" for a in s.formula_args]
    return any(re.fullmatch(rf"subtask:{k}(\..*)?", r) for r in refs)


def _irreversible_done(run: dict, idx: int) -> bool:
    return any(a["subtask"] == idx for a in (run["flags"] or {}).get("irreversible", []))


def _recoverable(run_id: str, user_id: str, n: int) -> tuple[dict, Plan]:
    run = db.get_run(run_id)
    if not run or run["user_id"] != user_id:
        raise PromptRejected("Run not found.")
    if run["status"] not in ("stopped", "completed") or not run["plan"]:
        raise PromptRejected("Only a stopped or completed run with a plan can retry or re-plan a subtask.")
    plan = Plan(**run["plan"])
    if not 0 <= n < len(plan.subtasks):
        raise PromptRejected(f"The plan has {len(plan.subtasks)} subtask(s); there's no subtask {n + 1}.")
    if db.is_killed(run["agent_id"]):
        raise PromptRejected("An admin has stopped all runs for this agent (kill switch).")
    _ensure_idle(run["agent_id"])
    return run, plan


def request_retry(run_id: str, user_id: str, n: int) -> None:
    """TE-5.7: rerun subtask n (0-based) and the subtasks after it, after the cause was fixed. Earlier subtasks keep
    their outputs. Rows already submitted stay done. TE-5.9: a completed subtask is rerun only if it took no
    irreversible action, and later subtasks that used its output are reset with it."""
    run, plan = _recoverable(run_id, user_id, n)
    subs = {s["idx"]: s for s in db.subtasks(run_id)}
    reset = {n}
    for k in range(n + 1, len(plan.subtasks)):
        if subs[k]["status"] != "completed" or any(_depends_on(plan.subtasks[k], j) for j in reset):
            reset.add(k)
    for k in sorted(reset):
        if subs[k]["status"] == "completed" and _irreversible_done(run, k):
            raise PromptRejected(f"Subtask {k + 1} completed an irreversible action, so it can't be rerun.")
    for k in sorted(reset):
        if subs[k]["status"] == "completed":  # a read-only rerun starts clean
            db.update("subtasks", {"run_id": run_id, "idx": k}, status="pending", output=None, checkpoint={"rows": {}})
        else:  # TE-5.5 / TE-5.6: keep submitted rows and milestones
            db.update("subtasks", {"run_id": run_id, "idx": k}, status="pending")
    _refresh_versions(run, plan)
    db.add_event(run_id, n, "retry", f"Retrying from subtask {n + 1} (subtasks {', '.join(str(k + 1) for k in sorted(reset))})")
    # GA-2.3: a person's retry or re-plan is a new attempt with its own token budget; the run's total keeps counting
    db.update("runs", {"id": run_id}, status="queued", stop_requested=0, stop_reason=None, stop_detail=None,
              token_base=run["tokens"] or 0)


async def request_replan(run_id: str, user_id: str, n: int, note: str = "") -> None:
    """TE-5.8: the planner rewrites only subtask n into 1 to 3 subtasks. Earlier subtasks are fixed, the whole new
    plan is validated again, and it may not add an irreversible action type."""
    run, plan = _recoverable(run_id, user_id, n)
    sub = next(s for s in db.subtasks(run_id) if s["idx"] == n)
    if sub["status"] == "completed":
        raise PromptRejected(f"Subtask {n + 1} is complete; retry it instead (TE-5.9).")
    started = [r for r in (sub["checkpoint"] or {}).get("rows", {}).values() if r["status"] != "located"]
    if started or _irreversible_done(run, n):
        raise PromptRejected(f"Subtask {n + 1} already did some of its rows; retry it so those aren't repeated.")
    agent, role = agent_and_role(run["agent_id"])
    meter = TokenMeter(role.limits.max_tokens_per_run + (run["tokens"] or 0), run["tokens"] or 0)  # a new attempt
    outputs = {s["idx"]: s["output"] or [] for s in db.subtasks(run_id) if s["idx"] < n}
    stop = f"{report.REASON_TEXT.get(run['stop_reason'], run['stop_reason'])}: {run['stop_detail']}" + note
    new = await planner.replan(run["prompt"], plan, n, outputs, stop, role, site_profiles(),
                                 _usable_services(role, agent.customer_id), meter,
                                 remembered=memory.digest(run_id))  # BK-9.5
    if not 1 <= len(new) <= 3:
        raise PromptRejected("The re-plan didn't return 1 to 3 subtasks.")
    old_types = subtask_action_types(plan.subtasks[n]) & IRREVERSIBLE_TYPES
    added = set().union(*(subtask_action_types(s) for s in new)) & IRREVERSIBLE_TYPES - old_types
    if added:
        raise PromptRejected(f"The re-plan adds irreversible action type(s) {', '.join(sorted(added))}; refused.")
    shift = len(new) - 1

    def remap(ref: str | None) -> str | None:
        m = re.fullmatch(r"subtask:(\d+)(\..*)?", ref or "")
        if not m or int(m.group(1)) < n:
            return ref
        return f"subtask:{int(m.group(1)) + shift}{m.group(2) or ''}"

    later = []
    for s in plan.subtasks[n + 1:]:
        s = s.model_copy(deep=True)
        s.input_source = remap(s.input_source)
        for a in s.formula_args:
            a.value_from = remap(a.value_from)
        later.append(s)
    new_plan = plan.model_copy(update={"subtasks": plan.subtasks[:n] + new + later})
    records = _snapshot_records(run)
    errors = validate(new_plan, agent, role, site_profiles(), _snapshot_entries(run_id), records)
    if errors:
        raise PromptRejected("The re-plan failed validation: " + "; ".join(errors))
    history = (run["plan_history"] or []) + [{"plan": run["plan"], "replaced_subtask": n, "at": db.now()}]
    db.update("runs", {"id": run_id}, plan=new_plan.model_dump(), plan_history=history, tokens=meter.used)
    db.execute("DELETE FROM subtasks WHERE run_id = ? AND idx >= ?", run_id, n)
    snapshot = _snapshot_entries(run_id)
    for i, s in enumerate(new_plan.subtasks[n:], start=n):
        _insert_subtask(run_id, i, s, snapshot, records)
    db.add_event(run_id, n, "replan", f"Subtask {n + 1} re-planned into {len(new)} subtask(s):\n"
                 + _plan_summary(new_plan))
    # GA-2.3: a person's retry or re-plan is a new attempt with its own token budget; the run's total keeps counting
    db.update("runs", {"id": run_id}, status="queued", stop_requested=0, stop_reason=None, stop_detail=None,
              token_base=run["tokens"] or 0)


def _refresh_versions(run: dict, plan: Plan) -> None:
    """TE-5.7: a retry uses the current site profiles and the latest versions of the same records, and logs them."""
    sites = {s.site_id for s in plan.subtasks if s.site_id}
    versions = {s: {"version": site_profiles()[s].version, "hash": site_profile_hash(s)} for s in sites}
    snap = []
    for r in run["records_snapshot"] or []:
        cur = business.get(r["id"])
        snap.append({**r, "version": cur["version"]} if cur and cur["status"] == "active" else r)
    db.update("runs", {"id": run["id"]}, site_versions=versions, records_snapshot=snap)
    db.add_event(run["id"], None, "versions", "Site profiles: " + ", ".join(f"{k} v{v['version']}" for k, v in versions.items())
                 + ("; records: " + ", ".join(f"{r['name']} v{r['version']}" for r in snap) if snap else ""))


# --- execution --------------------------------------------------------------------------------------------

async def execute(run_id: str) -> dict:
    run = db.get_run(run_id)
    if (run["flags"] or {}).get("engine") == "coordinator":  # a coordinated run is only ever run by its coordinator
        from bta.coordinator import loop
        return await loop.execute(run_id)
    agent, role = agent_and_role(run["agent_id"])
    ctx = RunContext(run_id=run_id, user_id=run["user_id"], agent=agent, role=role, profiles=site_profiles(),
                     meter=TokenMeter(role.limits.max_tokens_per_run + (run["token_base"] or 0), run["tokens"] or 0),
                     flags=run["flags"] or {})
    resuming = run["plan"] is not None
    db.update("runs", {"id": run_id}, status="running", stop_reason=None, stop_detail=None,
              started_at=run["started_at"] or db.now())
    stop: StopRun | None = None
    try:
        ctx.check_controls()
        if run["answers"]:  # BK-6.5: kept once per round, whether the planner or a discover step asked (TE-2.16c)
            await _remember_answers(ctx)
        if resuming:
            plan = Plan(**run["plan"])
            if ctx.flags.get("hand_written") and not run["started_at"]:
                ctx.emit(None, "plan", "A hand-written plan, run without the planner:\n" + _plan_summary(plan))
            else:
                ctx.emit(None, "resume", "Resuming from the last checkpoint. Completed steps won't be repeated.")
        else:
            plan = await _plan(ctx, run["prompt"], run["answers"] or [])
        ctx.forbidden = effective_forbidden(role, plan)
        ctx.allowed_domains = sorted({d for s in plan.subtasks for site in _sites_of(s) for d in ctx.profiles[site].allowed_domains})
        await _execute_plan(ctx, plan)
        await _answer(ctx, plan)
    except questions.AskQuestions as q:
        return _wait_for_answers(ctx, q.items, q.subtask)
    except review.WaitForReview as w:
        return _wait_for_review(ctx, w.idx)
    except StopRun as e:
        stop = e
    except Exception as e:  # never crash without a report
        ctx.emit(None, "error", f"Unexpected error: {scrub(str(e))[:300]}")
        ctx.emit(None, "error_trace", scrub(traceback.format_exc())[-3000:])
        stop = StopRun("unexpected_error", scrub(str(e))[:300], resumable=True)
    finally:
        if ctx.runtime is not None:
            await ctx.runtime.close()
    rep = _finish(ctx, stop)
    if stop is not None and ((stop.reason == "tool_failed" and ("no column" in stop.detail
                                                                 or "no allowed values" in stop.detail))
                             or (stop.reason == "schema_invalid" and "the input rows have no field" in stop.detail)):
        return await _replan_for_columns(run_id) or rep
    return rep


async def _replan_for_columns(run_id: str) -> dict | None:
    """TE-5.8a: a step planned before its file existed may name a column the file (or its rows) don't have (an
    export's header differs from the site's screen). Its error lists the real columns, so the run re-plans that
    one step itself, once, and goes on. Nothing has changed: a tool step only read a file, and a form step stops on
    this before its first row (request_replan refuses a step that did any)."""
    run = db.get_run(run_id)
    failed = next((s for s in db.subtasks(run_id) if s["status"] not in ("completed", "pending")), None)
    done = set((run["flags"] or {}).get("column_replans", []))
    if failed is None or failed["idx"] in done:  # a form step stops on this before its first row (_match_row_fields)
        return None
    flags = {**(run["flags"] or {}), "column_replans": sorted(done | {failed["idx"]})}
    db.update("runs", {"id": run_id}, flags=flags)
    db.add_event(run_id, failed["idx"], "replan", f"Subtask {failed['idx'] + 1} named a column its file doesn't "
                                                  "have; re-planning it with the file's columns (TE-5.8a)")
    note = ""
    for attempt in range(2):  # a re-plan that fails validation gets one more try, told why
        try:
            await request_replan(run_id, run["user_id"], failed["idx"], note)
            return await execute(run_id)
        except PromptRejected as e:
            db.add_event(run_id, failed["idx"], "replan", f"Couldn't re-plan it: {e}")
            note = f"\nYour last re-plan was refused: {e}. Fix that too."
    return None


def _wait_for_answers(ctx: RunContext, items: list[QuestionItem], subtask: int | None = None) -> dict:
    """TE-2.3a: the run waits with nothing written. The requester and the agent's manager are told."""
    asked = questions.ask(ctx.run_id, items, subtask)
    db.update("runs", {"id": ctx.run_id}, tokens=ctx.meter.used, flags=ctx.flags)
    ctx.emit(None, "questions", "Waiting for answers:\n" + "\n".join(f"{i + 1}. {q['text']}" for i, q in enumerate(asked)))
    for uid in dict.fromkeys([ctx.user_id, ctx.agent.manager_id]):
        db.notify(uid, ctx.run_id, "questions", f"The agent has {len(asked)} question(s) before it can go on.")
    return {"status": "waiting_for_answer", "questions": asked}


def _wait_for_review(ctx: RunContext, idx: int) -> dict:
    """TE-2.13: the run waits with nothing written; the agent's manager is told (CV-1.5 emails them if they prefer)."""
    rows = db.one("SELECT output FROM subtasks WHERE run_id = ? AND idx = ?", ctx.run_id, idx)["output"] or []
    review.open_review(ctx.run_id, idx, rows)
    db.update("runs", {"id": ctx.run_id}, tokens=ctx.meter.used, flags=ctx.flags,
              report=report.build(ctx.run_id))
    ctx.emit(idx, "review", f"{len(rows)} row(s) from subtask {idx + 1} wait for review before anything is written")
    db.notify(ctx.agent.manager_id, ctx.run_id, "review",
              f"{len(rows)} suggestion(s) wait for your review before anything is written. Export them with "
              f"`bta review export {ctx.run_id} <file.csv>`, tick or correct rows, then `bta review approve "
              f"{ctx.run_id} <file.csv>`.")
    return {"status": "waiting_for_review", "rows": len(rows)}


REMEMBER_SYSTEM = prompts.load("remember_answers")


async def _remember_answers(ctx: RunContext) -> None:
    """BK-6.5: long-term facts in a round's answers are drafted as a change set, so they aren't asked again. Under
    BK-5.3 an answer from the agent's manager (or an admin) states the facts directly, so it's applied; anyone
    else's waits for the manager's review. A failure here never stops the run."""
    done = set(ctx.flags.get("remembered_rounds", []))
    pack = industry_pack()
    for q in questions.rounds(ctx.run_id):
        if q["answered_at"] is None or q["round"] in done:
            continue
        qa = [{"question": it["text"], "resolves": it["resolves"], "answer": a} for it, a in zip(q["items"], q["answers"])]
        earlier = [{"question": it["text"], "answer": a} for r in questions.rounds(ctx.run_id)
                   if r["round"] < q["round"] and r["answered_at"] for it, a in zip(r["items"], r["answers"])]
        cs_id = None
        try:
            schema = {k: business.field_types(pack.collections[k])
                      for k in ctx.role.knowledge_collections if k in pack.collections}
            body = (f"Collections:\n{json.dumps(schema, indent=1)}\n\nExisting records:\n"
                    f"{json.dumps(business.planner_index(business.latest(ctx.agent.customer_id), ctx.role.knowledge_collections)['records'])}"
                    + (f"\n\nEarlier answers in this run, for context:\n{json.dumps(earlier, indent=1)}" if earlier else "")
                    + f"\n\nQuestions and answers:\n{json.dumps(qa, indent=1)}")
            mapping = await llm.structured("form_mapper", ctx.meter, REMEMBER_SYSTEM, body, ChangeMapping)
            changes = [c for c in mapping.as_changes() if c.collection in ctx.role.knowledge_collections]
            complete = _keep_incomplete(ctx, [c.model_dump() for c in changes])  # BK-6.2f, as for a run's reads
            changes = [c for c in changes if c.model_dump() in complete]
            if changes:
                cs_id, issues = business.draft_valid(ctx.agent.customer_id, changes, q["answered_by"], ctx.run_id,
                                                     {"source": f"answers to questions, round {q['round']}"})
                if issues:
                    ctx.emit(None, "proposal", "Some answers weren't kept as business knowledge: "
                             + "; ".join(i.message for i in issues[:5]))
        except Exception as e:
            ctx.emit(None, "proposal", f"Couldn't keep the answers as business knowledge: {scrub(str(e))[:200]}")
        ctx.flags.setdefault("remembered_rounds", []).append(q["round"])
        ctx.save_flags()
        if cs_id is None:
            continue
        ctx.add_flag("change_sets", cs_id)
        if business.can_decide(q["answered_by"], ctx.agent.customer_id):
            try:
                business.apply(cs_id, q["answered_by"])
            except business.BusinessError as e:
                ctx.emit(None, "proposal", f"Change set {cs_id} from the answers wasn't applied: {e}")
                continue
            ctx.emit(None, "proposal", f"Kept the long-term facts in the answers as change set {cs_id} (applied: "
                     "the manager stated them; undo it on the Business page if it's wrong)")
        else:
            db.notify(ctx.agent.manager_id, ctx.run_id, "change_set",
                      f"Change set {cs_id} keeps facts from a run's answers; it waits for your review.")
            ctx.emit(None, "proposal", f"Drafted the long-term facts in the answers as change set {cs_id}; it waits "
                     "for the manager's review")


def _normalize(plan: Plan) -> Plan:
    """Field names become safe identifiers, so row keys, output schemas, and formula args line up."""
    for t in plan.extracted_inputs:
        t.columns = [safe_field_name(c) for c in t.columns]
    for s in plan.subtasks:
        if s.kind == "investigate":  # TE-2.16: plans from before discover generalized it
            s.kind = "discover"
        if s.kind == "discover" and not s.output_fields:  # TE-2.16: with nothing to stage, its rows are its findings
            s.output_fields = list(FINDING_FIELDS)
        for f in s.output_fields:
            f.name = safe_field_name(f.name)
        for a in s.formula_args:
            a.row_field = safe_field_name(a.row_field) if a.row_field else None
        s.locate_by = [safe_field_name(f) for f in s.locate_by]
        if s.match_records:
            s.match_records.field = safe_field_name(s.match_records.field)
    for s in plan.subtasks:  # TE-2.13: review is of the rows a write takes, so a mark on the write moves to its source
        m = re.fullmatch(r"subtask:(\d+)", s.input_source or "")
        if s.review and m and int(m.group(1)) < len(plan.subtasks) and (s.kind == "form" or (s.kind == "tool" and _writes(s))):
            plan.subtasks[int(m.group(1))].review, s.review = True, False
    for s in plan.subtasks:  # TE-2.13: a model's suggestions, or rows to remove, are reviewed before a step acts on
        m = re.fullmatch(r"subtask:(\d+)", s.input_source or "")  # them; a prompt can't waive that (GA-1.4)
        if m and int(m.group(1)) < len(plan.subtasks) and s.kind == "form":
            src = plan.subtasks[int(m.group(1))]
            if (src.service_id, src.operation) == ("classify", "classify_rows") or "delete" in s.action_types:
                src.review = True
        if m and int(m.group(1)) < len(plan.subtasks) and plan.subtasks[int(m.group(1))].kind == "discover" \
                and (s.kind == "form" or (s.kind == "tool" and _writes(s))):
            src = plan.subtasks[int(m.group(1))]
            src.review = True  # TE-2.16b: staged rows are always reviewed before a write
            if s.site_id and s.site_id not in src.sites:  # TE-2.16e: it reads what the target already has
                src.sites.append(s.site_id)
    return plan


def _usable_records(ctx: RunContext) -> list[dict]:
    """BK-2.7: only the collections the role may read. BK-4.3: records whose text tries to grant actions are
    ignored and flagged."""
    usable = []
    for r in business.latest(ctx.agent.customer_id, ctx.role.knowledge_collections):
        reasons = business.unsafe_reasons(r, ctx.role, ctx.profiles)
        if reasons:
            ctx.add_flag("flagged_records", {"id": r["id"], "version": r["version"], "reasons": reasons})
            ctx.emit(None, "knowledge_flagged", f"Ignored business record {r['id']}: {'; '.join(reasons)}")
        else:
            usable.append(r)
    return usable


def _usable_services(role, customer_id: str) -> dict:
    """TE-2.1 / GA-1.9: the planner is offered only the operations this agent can use now: its role allows the
    action type on that service, and the connected account an operation needs is connected."""
    from bta.accounts import connected
    out = {}
    for sid, p in service_profiles().items():
        ops = {n: o for n, o in p.operations.items()
               if role.allows(o.action_type) and o.action_type not in role.forbidden_on(sid)
               and (not o.connection or connected.account(customer_id, o.connection))}
        if ops:
            out[sid] = p.model_copy(update={"operations": ops})
    return out


def _record_questions(refs: list[str], records: list[dict]) -> tuple[list[dict], list[QuestionItem]]:
    """BK-2.2: every reference must match exactly one record. Code words a question for each one that doesn't."""
    index = business.by_id(records)
    resolved, asks = [], []
    pack = industry_pack().collections
    for ref in refs:
        whole = business.collection_named(ref) if not business.resolve(ref, records) else None
        if whole:  # BK-2.4a: naming a collection means every record of it (a record with that name wins)
            resolved += [r for r in records if r["collection"] == whole]
            continue
        coll, _, rest = ref.partition(":")  # the planner sometimes names the collection: "place:P"
        found = business.resolve(rest.strip(), records, coll.strip()) if rest.strip() and coll.strip() in pack \
            else business.resolve(ref, records)
        if len(found) == 1:
            resolved.append(found[0])
        elif found:
            asks.append(QuestionItem(text=f"“{ref}” could mean more than one record. Which one?",
                                     options=[business.name(r, index) for r in found], resolves=f"record {ref}"))
        else:
            asks.append(QuestionItem(text=f"No business record matches “{ref}”. Which record did you mean, or what are "
                                          "its details?", resolves=f"record {ref}"))
    return list({r["id"]: r for r in resolved}.values()), asks


def _change_questions(ctx: RunContext, plan: Plan) -> list[QuestionItem]:
    """BK-5.2: a change the request states directly is checked by code at planning time; what's missing or
    ambiguous becomes a question instead of a guess."""
    asks = []
    for s in plan.subtasks:
        if s.kind != "tool" or s.service_id != "business_knowledge" or s.operation != "draft_change" or s.input_source:
            continue
        raw = next((a.value for a in s.args if a.name == "changes"), "[]")
        try:
            changes = [business.Change(**c) for c in json.loads(raw)]
        except Exception as e:
            raise StopRun("validation_failed", f"the planned changes aren't in the expected form: {str(e)[:200]}")
        _, issues = business.check_changes(ctx.agent.customer_id, changes)
        for i in issues:
            subject = changes[i.item].record or " / ".join(changes[i.item].fields.get(k, "") for k in
                                                           business.collection(changes[i.item].collection).key) \
                if changes[i.item].collection in industry_pack().collections else changes[i.item].collection
            text = {"missing": f"For {subject}: what is its {i.field or 'record'}?",
                    "duplicate": f"{i.message}. Should it be updated instead?"}.get(i.kind, f"For {subject}: {i.message}. "
                                                                                         "What should it be?")
            asks.append(QuestionItem(text=text, options=i.options, resolves=f"{changes[i.item].op} {subject}"
                                     + (f" {i.field}" if i.field else "")))
    return asks


def _form_fields(ref: str, plan: Plan, stored: dict[str, list[str]]) -> list[str] | None:
    """The form field names a file will have when a step uses it: a stored file's, or those an earlier pdf step gives
    the file it makes. None when they can't be known before running."""
    m = re.fullmatch(r"\{\{\s*subtask:(\d+)\.file\s*\}\}", ref.strip())
    if not m:
        return stored.get(ref.strip())
    i = int(m.group(1))
    if i >= len(plan.subtasks) or plan.subtasks[i].service_id != "pdf":
        return None
    s = plan.subtasks[i]
    args = {a.name: a.value for a in s.args}
    if s.operation == "copy_fields":
        return stored.get(args.get("fields_from", ""))
    if s.operation == "fill_fields":
        return _form_fields(args.get("file", ""), plan, stored)
    if s.operation == "add_fields":
        base = _form_fields(args.get("file", ""), plan, stored)
        try:
            added = [f["name"] for f in json.loads(args.get("fields", "[]"))]
        except (ValueError, TypeError, KeyError):
            return None
        return None if base is None else base + added
    return None


def _fill_questions(plan: Plan, file_index: list[dict]) -> list[QuestionItem]:
    """PDF-1.2a / TE-2.3a: a form field the plan gives no value and doesn't leave for a person is a question before
    running, so a fill is never reported done with fields silently empty."""
    stored = {f["name"]: f["form_fields"] for f in file_index if "form_fields" in f}
    asks = []
    for s in plan.subtasks:
        if s.service_id != "pdf" or s.operation != "fill_fields" or s.input_source:
            continue
        args = {a.name: a.value for a in s.args}
        fields = _form_fields(args.get("file", ""), plan, stored)
        try:
            values = {k for k, v in json.loads(args.get("values") or "{}").items() if str(v).strip()}
            leave = set(json.loads(args.get("leave_blank") or "[]"))
        except (ValueError, TypeError, AttributeError):
            continue  # the tool's own check reports a malformed argument
        for name in [f for f in fields or [] if f not in values and f not in leave]:
            asks.append(QuestionItem(text=f"What should the form field '{name}' say? (Or say a person fills it in "
                                          "by hand.)", resolves=f"form field {name}"))
    return asks


def _signer_questions(plan: Plan, file_index: list[dict]) -> list[QuestionItem]:
    """DS-1.2 / TE-2.3a: a signer role on the file that the plan gives no name and email is a question before
    running."""
    stored = {f["name"]: f["signing_boxes"] for f in file_index if "signing_boxes" in f}
    asks = []
    for s in plan.subtasks:
        if s.service_id != "docusign" or s.operation != "create_draft_envelope" or s.input_source:
            continue
        args = {a.name: a.value for a in s.args}
        boxes = _form_fields(args.get("file", ""), plan, stored) or []
        roles = sorted({b[0] for b in map(pdf.signing_box, boxes) if b})
        try:
            given = json.loads(args.get("signers") or "{}")
        except (ValueError, TypeError):
            continue  # the tool's own check reports a malformed argument
        given = given if isinstance(given, dict) else {}
        for role in roles:
            who = given.get(role) if isinstance(given.get(role), dict) else {}
            if not str(who.get("name") or "").strip() or not str(who.get("email") or "").strip():
                asks.append(QuestionItem(text=f"Who signs as '{role}'? Their name and email address.",
                                         resolves=f"signer {role}"))
    return asks


async def _plan(ctx: RunContext, prompt: str, answers: list[dict], checked: bool = False,
                find_out: list[QuestionItem] | None = None) -> Plan:
    """Execution flow step 2 (plan) and step 3 (validate). Nothing here touches a site (TE-2.5)."""
    entries = knowledge.latest(ctx.user_id)
    usable = []
    for e in entries:
        reasons = knowledge.unsafe_reasons(e, ctx.role, ctx.profiles)  # UK-3.3: ignored and flagged
        if reasons:
            ctx.add_flag("flagged_knowledge", {"name": e["name"], "version": e["version"], "reasons": reasons})
            ctx.emit(None, "knowledge_flagged", f"Ignored knowledge entry “{e['name']}”: {'; '.join(reasons)}")
        else:
            usable.append(e)
    records = _usable_records(ctx)
    pack = industry_pack()
    file_index = _file_index(ctx)
    context = {
        "services": _usable_services(ctx.role, ctx.agent.customer_id),
        "business_index": business.planner_index(records, ctx.role.knowledge_collections)
        if ctx.role.knowledge_collections else None,
        "pack": {"industry": pack.name, "glossary": pack.glossary,
                 "rule_templates": [t.model_dump() for t in pack.rule_templates]},
        "answers": answers,
        "agent_brief": f"{ctx.agent.name}, with capabilities {', '.join(ctx.agent.capabilities)}",
        "files": file_index,  # FS-1.1: the prompt names files
        "remembered": memory.text(found, ctx.run_id, 800)
        if (found := memory.recall(ctx.agent.id, ctx.run_id, prompt, limit=10)) else "",  # BK-9.6
        **planner.site_access(ctx.agent.id, ctx.agent.customer_id, ctx.role),  # CR-1.1a, CR-1.6, SP-1.8: as the brief sees it
    }

    ctx.emit(None, "planning", "Planning the task" + (" with the answers to its questions" if answers else ""))
    plan = _normalize(await planner.plan(prompt, ctx.role, ctx.profiles,
                                         [knowledge.index_line(e) for e in usable], ctx.meter, find_out=find_out,
                                         **context))
    db.update("runs", {"id": ctx.run_id}, plan=plan.model_dump(), tokens=ctx.meter.used,
              extracted_inputs=[t.model_dump() for t in plan.extracted_inputs])  # TE-1.3, TE-2.6
    ctx.emit(None, "plan", _plan_summary(plan))

    resolved_records, record_asks = _record_questions(plan.record_refs, records)
    if plan.unresolved_knowledge:  # UK-2.4
        raise StopRun("unresolved_knowledge", "the prompt refers to knowledge that is missing or ambiguous: "
                      + "; ".join(plan.unresolved_knowledge))
    asks = list(plan.questions) + record_asks
    if (plan.status == "needs_info" or record_asks) and asks and not checked:  # TE-2.3e: its own sources first
        found, findable, _ = await self_answer.answer(ctx, asks, list(ctx.role.allowed_sites))
        if found or findable:
            answers = answers + found
            db.update("runs", {"id": ctx.run_id}, answers=answers)
            return await _plan(ctx, prompt, answers, checked=True, find_out=findable or None)
    if plan.status == "needs_info" or record_asks:  # TE-2.3, TE-2.3a, BK-2.2
        missing = plan.missing_info + [q.text for q in record_asks]
        if asks and questions.can_ask(ctx.run_id):
            raise questions.AskQuestions(asks)
        raise StopRun("missing_info", "the prompt is ambiguous or missing data: " + "; ".join(missing or [q.text for q in asks]))

    errors = validate(plan, ctx.agent, ctx.role, ctx.profiles, usable, resolved_records)  # TE-2.4
    db.update("runs", {"id": ctx.run_id}, validation_result={"ok": not errors, "errors": errors})
    if errors:
        raise StopRun("validation_failed", "; ".join(errors))  # TE-2.5
    change_asks = (_change_questions(ctx, plan) + _fill_questions(plan, file_index)
                   + _signer_questions(plan, file_index))
    if change_asks:  # BK-5.2, PDF-1.2a
        if questions.can_ask(ctx.run_id):
            raise questions.AskQuestions(change_asks)
        raise StopRun("missing_info", "the requested change is incomplete: " + "; ".join(q.text for q in change_asks))
    ctx.emit(None, "validation", "The plan passed validation")

    # UK-2.5 / BK-2.3: capture the knowledge in use now. Versions are immutable, so the run (and any resume) is fixed.
    referenced = set(plan.knowledge_refs) | {n for s in plan.subtasks for n in s.knowledge} | \
        {s.formula for s in plan.subtasks if s.formula}
    resolved, _ = resolve_knowledge(sorted(r for r in referenced if r.lower() not in _record_names(resolved_records)), usable)
    sites = {s.site_id for s in plan.subtasks if s.site_id}
    snapshot = {e["id"]: e for e in resolved.values()}
    snapshot.update({e["id"]: e for e in usable if set(e["site_tags"] or []) & sites})
    index = business.by_id(records)
    db.update("runs", {"id": ctx.run_id},
              knowledge_snapshot=[{"id": e["id"], "version": e["version"], "name": e["name"]} for e in snapshot.values()],
              records_snapshot=[{"id": r["id"], "version": r["version"], "collection": r["collection"],
                                 "name": business.name(r, index)} for r in resolved_records],
              site_versions={s: {"version": ctx.profiles[s].version, "hash": site_profile_hash(s)} for s in sites})  # SP-1.3
    knowledge.touch_used(list(snapshot.values()))
    business.touch_used(resolved_records)

    conflict_sources = list(snapshot.values()) + [  # UK-3.2 / BK-4.2: the prompt wins; conflicts are noted
        {"name": business.name(r, index), "type": "business record", "content": json.dumps(business.shown_fields(r, index)),
         "formula_spec": None} for r in resolved_records]
    for c in await planner.find_conflicts(prompt, conflict_sources, ctx.meter):
        ctx.add_flag("conflicts", c)
        ctx.emit(None, "knowledge_conflict", f"The prompt overrides stored knowledge: {c}")

    for i, s in enumerate(plan.subtasks):
        _insert_subtask(ctx.run_id, i, s, list(snapshot.values()), resolved_records)
    return plan


def _login_labels(ctx: RunContext) -> dict[str, list[str]]:
    out = {}
    for site_id in ctx.role.allowed_sites:
        labels = [a for a in credentials.accounts(ctx.agent.id, site_id) if a]
        if labels:
            out[site_id] = labels
    return out


def _file_index(ctx: RunContext) -> list[dict]:
    """The stored files the planner can name, with each PDF's form field names (read by code, PDF-1.4: data)."""
    out = []
    for f in files.listing(ctx.agent.customer_id):
        item = {"name": f["name"]}
        try:
            fields = pdf.list_fields(pdf.PdfReader(io.BytesIO(files.read(f))))
            item["form_fields"] = [x["name"] for x in fields if x["type"] != "signature"]
            boxes = [x["name"] for x in fields if x["type"] == "signature"]
            if boxes:  # PDF-1.9: signed in DocuSign, never filled
                item["signing_boxes"] = boxes
        except Exception:
            pass
        out.append(item)
    return out


def _record_names(records: list[dict]) -> set[str]:
    index = business.by_id(records)
    return {business.name(r, index).lower() for r in records}


def _insert_subtask(run_id: str, i: int, s: SubtaskPlan, snapshot: list[dict], records: list[dict]) -> None:
    used = [{"id": e["id"], "name": e["name"], "version": e["version"]} for e in _subtask_knowledge(s, snapshot)]
    recs = [{"id": r["id"], "name": n, "version": r["version"]} for r, n in _subtask_records(s, records)]
    db.execute("INSERT OR REPLACE INTO subtasks (run_id, idx, site_id, service_id, kind, goal, status, "
               "knowledge_entries_used, records_used, checkpoint, attempts) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, 0)",
               run_id, i, s.site_id, s.service_id, s.kind, s.goal, used, recs, {"rows": {}})  # UK-2.6, BK-2.6


def _plan_summary(plan: Plan) -> str:
    lines = [f"Plan: {len(plan.subtasks)} subtask(s)"]
    for i, s in enumerate(plan.subtasks):
        tags = f" [irreversible: {'; '.join(s.irreversible_actions)}]" if s.irreversible_actions else ""
        target = s.site_id or (f"{s.service_id}.{s.operation}" if s.kind == "tool" else None)
        lines.append(f"{i + 1}. ({s.kind}{', ' + target if target else ''}) {s.goal}{tags}")
    return "\n".join(lines)


def _subtask_knowledge(s: SubtaskPlan, snapshot) -> list[dict]:
    """UK-2.2: entries tagged with the subtask's site, plus entries the plan references for it. Nothing else."""
    names = {n.lower() for n in s.knowledge} | ({s.formula.lower()} if s.formula else set())
    return [e for e in snapshot if (s.site_id and s.site_id in (e["site_tags"] or [])) or e["name"].lower() in names]


def _subtask_records(s: SubtaskPlan, records: list[dict]) -> list[tuple[dict, str]]:
    """BK-2.4: the records the subtask names (and a calculate subtask's rule), nothing else."""
    index = business.by_id(records)
    wanted = {n.strip().lower() for n in s.records} | ({s.formula.strip().lower()} if s.formula else set())
    whole = {c for c in map(business.collection_named, s.records) if c}  # BK-2.4a: every record of a named collection
    return [(r, business.name(r, index)) for r in records
            if business.name(r, index).lower() in wanted or r["collection"] in whole]


def _snapshot_entries(run_id: str) -> list[dict]:
    snap = db.get_run(run_id)["knowledge_snapshot"] or []
    return [knowledge.get_version(e["id"], e["version"]) for e in snap]


def _snapshot_records(run: dict) -> list[dict]:
    """BK-2.3: the record versions captured at plan time (or refreshed by a retry, TE-5.7)."""
    return [business.get(r["id"], r["version"]) for r in run["records_snapshot"] or []]


def _sites_of(s: SubtaskPlan) -> list[str]:
    """The sites a subtask may use: its one site, or the sites a discover step may read (TE-2.16)."""
    return ([s.site_id] if s.site_id else []) + [x for x in s.sites if x != s.site_id]


async def _start_browser(ctx: RunContext, plan: Plan) -> None:
    """Execution flow step 4: a session check for each site; the login runner logs in where needed."""
    site_ids = list(dict.fromkeys(x for s in plan.subtasks for x in _sites_of(s)))
    headless = False if any(ctx.profiles[i].headless is False for i in site_ids) else None
    ctx.runtime = Runtime(ctx.agent.browser_profile_ref, ctx.allowed_domains, headless)
    await ctx.runtime.start()
    ctx.signed_in.clear()  # LG-1.2a: each site signs in just before its first step, so work on other sites is kept


async def _execute_plan(ctx: RunContext, plan: Plan) -> None:
    run = db.get_run(ctx.run_id)
    entries = _snapshot_entries(ctx.run_id)
    records = _snapshot_records(run)
    pending = [i for i, s in enumerate(plan.subtasks)
               if db.one("SELECT status FROM subtasks WHERE run_id = ? AND idx = ?", ctx.run_id, i)["status"] != "completed"]
    if any(_sites_of(plan.subtasks[i]) for i in pending):
        await _start_browser(ctx, plan)
    restarted = False
    while True:
        try:
            for idx, s in enumerate(plan.subtasks):
                if db.one("SELECT status FROM subtasks WHERE run_id = ? AND idx = ?", ctx.run_id, idx)["status"] != "completed":
                    if s.site_id:  # LG-1.2a: signed in when its step comes; CR-1.1a: with the step's login
                        await login.ensure_session(ctx, ctx.profiles[s.site_id], s.login_account)
                    await _run_subtask(ctx, plan, idx, s, entries, records)
                rows = db.one("SELECT output FROM subtasks WHERE run_id = ? AND idx = ?", ctx.run_id, idx)["output"]
                if s.review and idx < len(plan.subtasks) - 1 and rows and not review.approved(ctx.run_id, idx):
                    raise review.WaitForReview(idx)  # TE-2.13: nothing later runs until a person approves
            return
        except (StopRun, review.WaitForReview, questions.AskQuestions, llm.BudgetExceeded):
            raise  # planned stops (a review, a question, the token ceiling), not browser crashes
        except Exception as e:
            # NF-3: survive one browser crash by restarting and continuing from the checkpoint.
            if restarted or ctx.runtime is None:
                raise
            restarted = True
            ctx.emit(None, "recovery", f"Browser problem ({scrub(str(e))[:120]}); restarting from the last checkpoint")
            await ctx.runtime.close()
            await _start_browser(ctx, plan)


def _input_rows(ctx: RunContext, plan: Plan, s: SubtaskPlan, records: list[dict]) -> list[dict]:
    if not s.input_source:
        return []
    kind, _, ref = s.input_source.partition(":")
    if kind == "prompt":
        t = next(t for t in plan.extracted_inputs if t.name == ref)
        return [dict(zip(t.columns, r)) for r in t.rows]
    if kind == "records":  # BK-2.5: one row per record, carrying its id
        mine = [r for r, _ in _subtask_records(s, records) if r["collection"] == ref]
        return business.rows(mine, business.by_id(records))
    rows = db.one("SELECT output FROM subtasks WHERE run_id = ? AND idx = ?", ctx.run_id, int(ref))["output"] or []
    if int(ref) < len(plan.subtasks) and plan.subtasks[int(ref)].kind == "discover":  # TE-2.16b: the reviewer's
        rows = [{k: v for k, v in r.items() if k != STAGED_BASIS} for r in rows]       # "why", not a value to write
    return rows


async def _run_subtask(ctx: RunContext, plan: Plan, idx: int, s: SubtaskPlan, snapshot: list[dict],
                       records: list[dict]) -> None:
    ctx.check_controls()
    row = db.one("SELECT * FROM subtasks WHERE run_id = ? AND idx = ?", ctx.run_id, idx)
    checkpoint = row["checkpoint"] or {"rows": {}}
    db.update("subtasks", {"run_id": ctx.run_id, "idx": idx}, status="running", attempts=(row["attempts"] or 0) + 1)
    ctx.emit(idx, "subtask", f"Starting subtask {idx + 1}: {s.goal}")
    entries = _subtask_knowledge(s, snapshot)
    recs = _subtask_records(s, records)
    rows_in = _input_rows(ctx, plan, s, records)
    if len(rows_in) > ctx.role.limits.max_batch_size:  # GA-2.2
        raise StopRun("batch_limit", f"{len(rows_in)} rows exceeds the batch limit of {ctx.role.limits.max_batch_size}")

    agent = STEP_AGENTS.get(s.kind, STEP_AGENTS["form"])
    output, verification = await agent(StepTask(ctx, plan, idx, s, rows_in, entries, recs, records, checkpoint))
    if s.match_records:
        output = _match_records(ctx, idx, s, output, records)
    if s.propose_records and not (s.kind == "browse" and not s.match_records):  # a browse proposed as it went
        await _propose_records(ctx, idx, s, output, records)

    db.update("subtasks", {"run_id": ctx.run_id, "idx": idx}, status="completed", output=output,
              verification=verification, checkpoint=checkpoint)  # TE-5.1, TE-5.3
    ctx.emit(idx, "subtask_done", f"Subtask {idx + 1} complete ({len(output)} row(s) of output)")
    memory.keep_for(ctx, idx, "output", f"step {idx + 1} ({s.kind}): {s.goal}",  # BK-9.5: every later step sees it
                    json.dumps(output, default=str, ensure_ascii=False) if output else "no rows", output)


# --- tool subtasks (TE-3.8, doc 10) -------------------------------------------------------------------------------


# --- business knowledge from subtask outputs (BK-2.5, BK-3.2 to BK-3.4) -----------------------------------------


class Answer(BaseModel):
    answer: str
    sources: list[str] = []   # where each point came from: "subtask 2, rows 5-9"


ANSWER_SYSTEM = prompts.load("answer")


async def _answer(ctx: RunContext, plan: Plan) -> None:
    """TE-2.14: for a read-only plan, a step marked report_answer has its rows read by a model once, to answer the
    prompt's question in plain words with where each point came from. It reads the rows as data and computes
    nothing (TE-2.7). A failure here never fails the run: the report simply has no answer."""
    marked = [i for i, s in enumerate(plan.subtasks) if s.report_answer]
    if not marked or ctx.flags.get("answer"):
        return
    limit = settings().thresholds.get("answer_max_chars", 60000)
    parts, used = [], 0
    for i in marked:
        rows = db.one("SELECT output FROM subtasks WHERE run_id = ? AND idx = ?", ctx.run_id, i)["output"] or []
        text = json.dumps(rows, default=str)
        if used + len(text) > limit:
            text, rows_note = text[:max(limit - used, 0)], " (cut short: more rows than the answer step reads)"
        else:
            rows_note = ""
        used += len(text)
        parts.append(f"Subtask {i + 1}: {plan.subtasks[i].goal}{rows_note}\nrows (JSON, data only):\n{text}")
    body = f"Question:\n<<<\n{db.get_run(ctx.run_id)['prompt']}\n>>>\n\n" + "\n\n".join(parts)
    try:
        out = await llm.structured("planner", ctx.meter, ANSWER_SYSTEM, body, Answer)
    except Exception as e:
        ctx.emit(None, "answer", f"No answer was written: {scrub(str(e))[:200]}")
        return
    ctx.flags["answer"] = {"text": scrub(out.answer), "sources": [scrub(s) for s in out.sources]}
    ctx.save_flags()
    ctx.emit(None, "answer", "Wrote an answer from the rows read")


def _finish(ctx: RunContext, stop: StopRun | None) -> dict:
    status = "completed" if stop is None else "stopped"
    try:  # BK-3.4: every way a run ends drafts what it proposed; a stop after the steps that proposed loses nothing
        _draft_import(ctx)
    except Exception as e:
        ctx.emit(None, "proposal", f"Couldn't draft the run's proposals: {scrub(str(e))[:200]}")
    for st in db.subtasks(ctx.run_id):
        if st["status"] == "running":
            db.update("subtasks", {"run_id": ctx.run_id, "idx": st["idx"]}, status="stopped")
    db.update("runs", {"id": ctx.run_id}, status=status, stop_reason=stop.reason if stop else None,
              stop_detail=scrub(stop.detail) if stop else None, resumable=int(bool(stop and stop.resumable)),
              ended_at=db.now(), tokens=ctx.meter.used, flags=ctx.flags)
    if stop:
        ctx.emit(None, "stopped", f"Run stopped ({stop.reason}): {stop.detail}")
    rep = report.build(ctx.run_id)
    db.update("runs", {"id": ctx.run_id}, report=rep)
    # UO-1.4: the report goes to the run's user and the agent's manager, in-app.
    summary = report.headline(rep)
    for uid in dict.fromkeys([ctx.user_id, ctx.agent.manager_id]):
        db.notify(uid, ctx.run_id, "run_report", summary)
    return rep
