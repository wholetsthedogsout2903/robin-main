"""Discover, then write (TE-2.16 to TE-2.16d): the read-only loop that works out what a task needs, stages the rows
for the write that follows, and asks only where it must. Neutral pack and opaque values; these use only a stored
file, so no browser starts."""
import asyncio
from types import SimpleNamespace

import pytest

from bta import db
from bta.config import agent_and_role
from bta.engine import orchestrator, questions
from bta.engine.orchestrator import Turn, _discover, _input_rows, _normalize
from bta.engine.planner import Conflicts, Plan, SubtaskPlan
from bta.engine.validator import validate

STAGE_FIELDS = [{"name": "item", "type": "string"}, {"name": "amount", "type": "number"}]


@pytest.fixture
def llm(fake_llm):
    fake_llm.responses["Conflicts"] = Conflicts(conflicts=[])
    return fake_llm


@pytest.fixture
def stored(tmp_path):
    agent, _ = agent_and_role()
    (tmp_path / "amounts.csv").write_text("item,amount\nA-1,12.50\nA-2,7.25\n")
    from bta.tools import files
    files.add(agent.customer_id, str(tmp_path / "amounts.csv"), None, "admin")
    return "amounts.csv"


def _ctx(run_id):
    agent, role = agent_and_role()
    flags = {}
    from bta.engine import llm as llm_mod
    return SimpleNamespace(run_id=run_id, user_id="u1", agent=agent, role=role, flags=flags,
                           meter=llm_mod.TokenMeter(10**6), emit=lambda *a, **k: None, check_controls=lambda: None,
                           add_flag=lambda k, v: flags.setdefault(k, []).append(v),
                           save_flags=lambda: db.update("runs", {"id": run_id}, flags=flags))


def _step(**over) -> SubtaskPlan:
    return SubtaskPlan(**{"kind": "discover", "site_id": None, "goal": "Work out each item's amount",
                          "success_criteria": "every item has a row", "operations": ["csv.read_rows"],
                          "output_fields": STAGE_FIELDS, **over})


def _read(name):
    return {"action": "read", "service_id": "csv", "operation": "read_rows", "args": [{"name": "file", "value": name}],
            "notes": "the file lists two items with amounts"}


def _stage(item, amount, basis="from the file"):
    return {"action": "stage", "rows": [{"values": [{"name": "item", "value": item}, {"name": "amount", "value": amount}],
                                         "basis": basis}]}


def _new_run():
    agent, _ = agent_and_role()
    run_id = db.create_run(agent.id, "u1", "work it out")
    db.execute("INSERT INTO subtasks (run_id, idx, kind, goal, status) VALUES (?, 0, 'discover', 'g', 'running')", run_id)
    return run_id


async def test_TE_2_16b_TE_2_7_rows_are_staged_with_why_and_an_amount_must_be_read_or_calculated(fake_llm, stored):
    run_id = _new_run()
    fake_llm.responses["Turn"] = [Turn(**t) for t in [
        _read(stored), _stage("A-1", "12.50"),
        _stage("A-2", "14.50", "twice A-2"),                      # its own arithmetic: refused
        {"action": "calculate", "calculations": [{"expression": "a * 2", "inputs": [{"name": "a", "value": "7.25"}],
                                                    "label": "twice A-2"}]},
        _stage("A-2", "14.50", "twice A-2, calculated"),
        {"action": "finish", "answer": "Two rows staged."}]]
    rows, verification = await _discover(_ctx(run_id), None, 0, _step(), [], [], {"rows": {}})
    assert rows == [{"item": "A-1", "amount": "12.50", "basis": "from the file"},
                    {"item": "A-2", "amount": "14.50", "basis": "twice A-2, calculated"}]
    sent = [t for k, t in fake_llm.calls if k == "Turn"]
    assert "isn't a value you read or calculated" in sent[3] and "Calculated twice A-2 = 14.50" in sent[4]
    assert "the file lists two items" in sent[1]  # TE-2.16a: its notes carry forward
    saved = db.one("SELECT checkpoint FROM subtasks WHERE run_id = ? AND idx = 0", run_id)["checkpoint"]
    assert saved["discover"]["turn"] == 6 and len(saved["discover"]["staged"]) == 2  # checkpointed every turn


async def test_TE_2_16_code_refuses_a_site_the_step_may_not_read(fake_llm):
    run_id = _new_run()
    fake_llm.responses["Turn"] = [Turn(action="read_site", site_id="billing", look_for="every charge"),
                                  Turn(action="finish", answer="none")]
    await _discover(_ctx(run_id), None, 0, _step(), [], [], {"rows": {}})
    assert "isn't one of the sites you may read" in [t for k, t in fake_llm.calls if k == "Turn"][1]


def test_TE_2_16b_staged_rows_are_reviewed_before_a_write_and_the_why_never_reaches_it():
    plan = _normalize(Plan(status="ok", subtasks=[
        _step(), {"kind": "form", "site_id": "billing", "goal": "Add each charge", "input_source": "subtask:0",
                  "success_criteria": "added", "action_types": ["submit"], "submit": True}]))
    assert plan.subtasks[0].review  # code, not the planner, makes the run wait (TE-2.13)
    run_id = _new_run()
    db.update("subtasks", {"run_id": run_id, "idx": 0}, output=[{"item": "A-1", "amount": "1", "basis": "why"}])
    ctx = _ctx(run_id)
    assert _input_rows(ctx, plan, plan.subtasks[1], []) == [{"item": "A-1", "amount": "1"}]


def test_TE_2_16_a_discover_step_only_reads_sites_its_role_allows():
    agent, role = agent_and_role()
    plan = Plan(status="ok", subtasks=[_step(sites=["nowhere"], action_types=["read", "submit"])])
    errors = validate(plan, agent, role, orchestrator.site_profiles(), [], [])
    assert any("only reads; it can't submit" in e for e in errors)
    assert any("'nowhere' has no site profile" in e for e in errors)


def test_TE_2_16c_a_question_waits_then_the_step_resumes_from_its_notebook_without_planning_again(llm, stored):
    llm.responses["Plan"] = Plan(status="ok", subtasks=[_step(output_fields=[])])
    llm.responses["Turn"] = [Turn(**_read(stored)),
                             Turn(action="ask", notes="A-2 needs a decision",
                                  questions=[{"text": "Is A-2 included?", "resolves": "A-2"}]),
                             Turn(action="finish", answer="A-1 and A-2 read; A-2 included as answered",
                                  findings=[{"finding": "A-2 is included", "source": "the requester"}])]
    run_id = orchestrator.submit("work it out", "alice")
    asyncio.run(orchestrator.execute(run_id))
    r = db.get_run(run_id)
    assert r["status"] == "waiting_for_answer" and questions.rounds(run_id)[0]["subtask_idx"] == 0
    orchestrator.request_answer(run_id, "alice", ["yes"])
    assert db.get_run(run_id)["plan"] is not None  # an answer to a discover step doesn't re-plan
    asyncio.run(orchestrator.execute(run_id))
    r = db.get_run(run_id)
    assert r["status"] == "completed", r["stop_detail"]
    assert [k for k, _ in llm.calls].count("Plan") == 1
    last = [t for k, t in llm.calls if k == "Turn"][-1]
    assert "Q: Is A-2 included?\nA: yes" in last and "A-2 needs a decision" in last
    assert db.one("SELECT output FROM subtasks WHERE run_id = ? AND idx = 0", run_id)["output"] == [
        {"finding": "A-2 is included", "source": "the requester"}]


def test_TE_2_13_a_review_mark_on_a_write_moves_to_the_rows_it_takes():
    plan = _normalize(Plan(status="ok", subtasks=[
        {"kind": "browse", "site_id": "ledger", "goal": "Read", "success_criteria": "read", "action_types": ["read"]},
        {"kind": "form", "site_id": "billing", "goal": "Add each", "input_source": "subtask:0", "review": True,
         "success_criteria": "added", "action_types": ["submit"], "submit": True}]))
    assert plan.subtasks[0].review and not plan.subtasks[1].review


def test_TE_2_16e_the_discover_step_may_read_the_writes_target_and_is_told_to_stage_only_whats_missing():
    plan = _normalize(Plan(status="ok", subtasks=[
        _step(), {"kind": "form", "site_id": "billing", "goal": "Add each charge", "input_source": "subtask:0",
                  "success_criteria": "added", "action_types": ["submit"], "submit": True}]))
    assert "billing" in plan.subtasks[0].sites
    from bta.engine.orchestrator import _discover_context, _write_after
    ctx = _ctx(_new_run())
    ctx.profiles = orchestrator.site_profiles()
    text = _discover_context(ctx, plan.subtasks[0], [], [], _write_after(plan, 0))
    assert "Add each charge" in text and "stage only what's missing" in text


def test_TE_2_16a_a_read_for_the_same_item_repeats_one_for_another_item_doesnt():
    from bta.engine.orchestrator import _repeats
    earlier = [{"site": "lookup", "look_for": "The bill for 12 Elm St in Town A: amount due, period and due date",
                "turn": 1}]
    assert _repeats("lookup", "Bill details for 12 Elm St in Town A: amount due, billing period, due date", earlier)
    assert not _repeats("lookup", "The bill for 40 Oak Ave in Town B: amount due, period and due date", earlier)
    assert not _repeats("other", "The bill for 12 Elm St in Town A: amount due, period and due date", earlier)


def test_TE_2_16a_every_read_stays_in_view_until_the_cap():
    from bta.engine.orchestrator import _view
    log = ["Turn 1: read_site — first\n" + "a" * 50, "Turn 2: read_site — second\n" + "b" * 50]
    assert _view(log, 1000) == log
    assert _view(log, 80) == ["Turn 1: read_site — first (cut: past the size you're shown; see your notes)", log[1]]


async def test_TE_2_16a_a_repeated_read_is_refused_and_the_earlier_result_stays_in_view(fake_llm, stored):
    run_id = _new_run()
    fake_llm.responses["Turn"] = [Turn(**_read(stored)), Turn(**_read(stored)),
                                  Turn(action="finish", answer="done")]
    await _discover(_ctx(run_id), None, 0, _step(output_fields=[]), [], [], {"rows": {}})
    sent = [t for k, t in fake_llm.calls if k == "Turn"]
    assert "it repeats an earlier read" in sent[2] and "A-1" in sent[2]  # refused, and the first result still shown


async def test_TE_2_16_a_file_the_step_downloaded_is_readable_by_its_type_and_no_other_file_is(fake_llm, stored, tmp_path):
    from bta.engine.orchestrator import _saved_file_read
    from bta.tools import files
    agent, _ = agent_and_role()
    (tmp_path / "other.csv").write_text("item,amount\nB-1,1.00\n")
    files.add(agent.customer_id, str(tmp_path / "other.csv"), None, "admin")
    run_id = _new_run()
    fake_llm.responses["Turn"] = [Turn(**_read(stored)), Turn(**_read("other.csv")), Turn(action="finish", answer="done")]
    checkpoint = {"rows": {}, "discover": {"turn": 0, "notebook": [], "staged": [], "log": [], "used": 0, "sources": "",
                                           "saved_files": [stored]}}  # as a site read that downloaded it leaves it
    await _discover(_ctx(run_id), None, 0, _step(operations=[], output_fields=[]), [], [], checkpoint)
    sent = [t for k, t in fake_llm.calls if k == "Turn"]
    assert "A-1" in sent[1] and "was refused" not in sent[1]                       # its own download: read
    assert "isn't one of the reads you may make" in sent[2]                         # any other file: refused
    assert '"file": "amounts.csv"' in _saved_file_read(stored) and "operation read_rows" in _saved_file_read(stored)
