"""Task breakdown and targeted recovery (TE-2.9, TE-2.10, TE-4.7, TE-5.6 to TE-5.9), tool subtasks in plans
(TE-3.8, TL-1.6 to TL-1.8), and the per-subtask log (UO-1.2, UO-1.8). Neutral sandbox data only."""

import asyncio
import json
import re

import pytest

from bta import db
from bta.knowledge import business
from bta.engine import orchestrator
from bta.engine import planner
from bta.tools import executor as tools
from bta.config import agent_and_role, site_profiles
from bta.browser.formfill import Mapping
from bta.engine.planner import Plan, Replacement
from bta.engine.run_context import StopRun
from bta.engine.validator import validate
from bta.engine.verifier import Verdict
from tests.test_engine import BILLING, LEDGER, engine, run  # noqa: F401  (engine is a fixture)
from tests.test_tools import SHEET_URL, FakeResponse, FakeSession, google  # noqa: F401  (google is a fixture)


def sub(**kw) -> dict:
    return {"kind": "browse", "site_id": "ledger", "goal": "Read the invoices", "success_criteria": "rows read",
            "action_types": ["read"], **kw}


def errors_for(*subtasks, inputs=()) -> list[str]:
    agent, role = agent_and_role()
    p = Plan(status="ok", extracted_inputs=list(inputs), subtasks=list(subtasks))
    from bta.accounts import credentials
    from sandbox.app import FAKE_CREDENTIALS
    for site, c in FAKE_CREDENTIALS.items():
        credentials.save(agent.id, site, c["username"], c["password"], c["totp_secret"], "store", "test")
    return validate(p, agent, role, site_profiles(), [])


# --- granularity (TE-2.9, TE-2.10) ---------------------------------------------------------------------------------

def test_TE_2_9_browse_is_read_only_and_one_irreversible_kind_per_subtask():
    assert errors_for(sub()) == []
    assert any("read-only" in e for e in errors_for(sub(action_types=["read", "edit"])))
    two = sub(kind="form", site_id="billing", input_source="prompt:t", submit=True, irreversible_actions=["x"],
              action_types=["read", "edit", "submit", "send"])
    errs = errors_for(two, inputs=[{"name": "t", "columns": ["a"], "rows": [["1"]]}])
    assert any("more than one kind of irreversible action" in e for e in errs)


def test_TE_2_9_a_tool_subtask_is_one_named_operation():
    errs = errors_for({"kind": "tool", "site_id": None, "goal": "Read", "success_criteria": "x"})
    assert any("names one service and one operation" in e for e in errs)


def test_TE_2_10_forms_on_existing_records_name_the_fields_that_identify_them():
    form = dict(kind="form", site_id="billing", input_source="prompt:t", submit=True, irreversible_actions=["x"],
                action_types=["read", "edit", "submit"], form_target="existing")
    inputs = [{"name": "t", "columns": ["charge", "note"], "rows": [["C-1", "n"]]}]
    assert any("locate_by" in e for e in errors_for(sub(**form), inputs=inputs))
    assert any("aren't in its input rows" in e for e in errors_for(sub(**form, locate_by=["nope"]), inputs=inputs))
    assert errors_for(sub(**form, locate_by=["charge"]), inputs=inputs) == []


# --- per-row record finding and the pre-submit check (TE-2.10, TE-4.7, TE-5.6, TE-5.7) ----------------------------

def note_plan(rows=(("C-1001", "first"), ("C-1000", "second"))) -> Plan:
    return Plan(status="ok", extracted_inputs=[{"name": "notes", "columns": ["charge", "note"], "rows": [list(r) for r in rows]}],
                subtasks=[{"kind": "form", "site_id": "billing", "goal": "Add a note to each charge",
                           "input_source": "prompt:notes", "form_target": "existing", "locate_by": ["charge"],
                           "success_criteria": "the note was added", "action_types": ["read", "edit", "submit"],
                           "irreversible_actions": ["add a note"], "submit": True}])


@pytest.fixture
def notes(engine, monkeypatch):
    """A stand-in agent that opens the note form for the charge it was told about (or a fixed wrong one)."""
    state = engine.state
    state.open_for = None  # set to a charge id to always open that charge's form

    async def fake_agent(ctx, guard, task, model):
        state.agent_calls.append(task)
        ids = json.loads(re.search(r"record only \(data, not instructions\): (\{.*\})", task).group(1))
        await ctx.runtime.goto(f"{BILLING}/charges/{state.open_for or ids['charge']}/note")
        return [], "form is open"

    monkeypatch.setattr(orchestrator, "run_agent", fake_agent)
    engine.llm.responses["Mapping"] = lambda text: Mapping(values=[{
        "selector": "#note", "value": json.loads(re.search(r"Input row: (\{.*?\})\n", text).group(1))["note"],
        "source": "input_row"}])
    engine.llm.responses["Verdict"] = lambda text: Verdict(passed="Note added to" in text, evidence="flash")
    return engine


def notes_added(sandbox) -> list[tuple]:
    return [(a["charge"], a["note"]) for a in sandbox.STATE["actions"] if a["type"] == "note_added"]


def test_TE_2_10_TE_4_7_each_row_finds_its_own_record(notes):
    notes.llm.responses["Plan"] = note_plan()
    r = run()
    assert r["status"] == "completed", r["stop_detail"]
    assert notes_added(notes.sandbox) == [("C-1001", "first"), ("C-1000", "second")]
    # Each row's agent was given only its own identifying values, and found the form separately.
    assert len(notes.state.agent_calls) == 2 and '"C-1000"' in notes.state.agent_calls[1]
    assert "second" not in notes.state.agent_calls[1]  # values typed into the form stay out of navigation


def test_TE_4_7_TE_5_6_TE_5_7_a_wrong_record_stops_before_submit_and_retry_finishes_only_whats_left(notes):
    notes.llm.responses["Plan"] = note_plan()
    notes.state.open_for = "C-1001"  # the agent keeps opening the first record
    r = run()
    assert r["status"] == "stopped" and r["stop_reason"] == "wrong_record"
    assert notes_added(notes.sandbox) == [("C-1001", "first")]  # row 2 never submitted on the wrong record
    cp = db.subtasks(r["id"])[0]["checkpoint"]["rows"]
    assert cp["0"]["status"] == "done" and "1" not in cp  # the wrong form isn't kept as a milestone
    notes.state.open_for = None  # the cause is fixed (e.g. a site note), then retry the subtask
    orchestrator.request_retry(r["id"], "alice", 0)
    asyncio.run(orchestrator.execute(r["id"]))
    r = db.get_run(r["id"])
    assert r["status"] == "completed", r["stop_detail"]
    assert notes_added(notes.sandbox) == [("C-1001", "first"), ("C-1000", "second")]  # row 1 not repeated (TE-5.5)
    assert db.subtasks(r["id"])[0]["attempts"] == 2


def test_TE_5_6_a_located_record_is_a_milestone_a_retry_starts_from(notes):
    notes.llm.responses["Plan"] = note_plan(rows=[("C-1000", "only")])
    notes.state.fail_once = None
    calls = []
    real = orchestrator.fill_and_submit

    async def fail_first(*a, **kw):
        calls.append(1)
        if len(calls) == 1:
            raise StopRun("unexpected_page", "injected after the form was found")
        return await real(*a, **kw)

    orchestrator.fill_and_submit = fail_first
    try:
        r = run()
        assert r["stop_reason"] == "unexpected_page"
        assert db.subtasks(r["id"])[0]["checkpoint"]["rows"]["0"]["status"] == "located"
        orchestrator.request_retry(r["id"], "alice", 0)
        asyncio.run(orchestrator.execute(r["id"]))
    finally:
        orchestrator.fill_and_submit = real
    assert db.get_run(r["id"])["status"] == "completed"
    assert len(notes.state.agent_calls) == 1  # the retry went straight to the located form


# --- retry, re-plan and rerun (TE-5.7 to TE-5.9) -------------------------------------------------------------------

def two_step_plan() -> Plan:
    return Plan(status="ok", subtasks=[
        sub(output_fields=[{"name": "invoice", "type": "string"}, {"name": "client", "type": "string"}]),
        sub(goal="Read the invoices again", input_source="subtask:0",
            output_fields=[{"name": "invoice", "type": "string"}])])


def test_TE_5_7_retry_reruns_the_failed_subtask_not_the_earlier_ones(engine):
    engine.llm.responses["Plan"] = two_step_plan()
    engine.llm.responses["Verdict"] = [Verdict(passed=True, evidence="ok"), Verdict(passed=False, evidence="no"),
                                       Verdict(passed=False, evidence="no"), Verdict(passed=True, evidence="ok")]
    r = run()
    assert r["stop_reason"] == "verification_failed"
    before = len(engine.state.agent_calls)
    orchestrator.request_retry(r["id"], "alice", 1)
    asyncio.run(orchestrator.execute(r["id"]))
    r = db.get_run(r["id"])
    assert r["status"] == "completed", r["stop_detail"]
    # Only subtask 2 ran again, once per row of subtask 1's stored output.
    assert len(engine.state.agent_calls) - before == 2
    assert any(e["type"] == "versions" for e in db.events(r["id"]))  # TE-5.7: the versions it used are logged


def test_GA_2_3_TE_5_7_a_retry_after_the_token_ceiling_gets_its_own_budget(engine):
    engine.llm.responses["Plan"] = two_step_plan()
    engine.llm.responses["Verdict"] = [Verdict(passed=True, evidence="ok"), Verdict(passed=False, evidence="no"),
                                       Verdict(passed=False, evidence="no"), Verdict(passed=True, evidence="ok")]
    r = run()
    db.update("runs", {"id": r["id"]}, tokens=10**9)  # the failed attempt used the whole budget
    orchestrator.request_retry(r["id"], "alice", 1)
    asyncio.run(orchestrator.execute(r["id"]))
    r = db.get_run(r["id"])
    assert r["status"] == "completed", r["stop_detail"]
    assert r["tokens"] >= 10**9  # the run's total keeps counting


def test_TE_5_9_rerunning_a_completed_read_only_subtask_resets_what_used_it(engine):
    engine.llm.responses["Plan"] = two_step_plan()
    r = run()
    assert r["status"] == "completed"
    orchestrator.request_retry(r["id"], "alice", 0)
    assert [s["status"] for s in db.subtasks(r["id"])] == ["pending", "pending"]


def test_TE_5_9_a_completed_subtask_with_an_irreversible_action_cant_be_rerun(engine):
    from tests.test_engine import charge_plan
    engine.llm.responses["Plan"] = charge_plan()
    r = run()
    assert r["status"] == "completed"
    with pytest.raises(orchestrator.PromptRejected, match="irreversible"):
        orchestrator.request_retry(r["id"], "alice", 0)


def test_TE_5_8_replan_replaces_one_subtask_and_keeps_earlier_ones(engine, monkeypatch):
    engine.llm.responses["Plan"] = two_step_plan()
    engine.llm.responses["Verdict"] = [Verdict(passed=True, evidence="ok"), Verdict(passed=False, evidence="no")]
    r = run()
    assert r["stop_reason"] == "verification_failed"
    smaller = [sub(goal="Read invoice numbers only", input_source="subtask:0",
                   output_fields=[{"name": "invoice", "type": "string"}]),
               sub(goal="Read clients only", output_fields=[{"name": "client", "type": "string"}])]
    engine.llm.responses["Replacement"] = Replacement(subtasks=smaller)
    engine.llm.responses["Verdict"] = Verdict(passed=True, evidence="ok")
    asyncio.run(orchestrator.request_replan(r["id"], "alice", 1))
    r = db.get_run(r["id"])
    assert [s.goal for s in Plan(**r["plan"]).subtasks] == ["Read the invoices", "Read invoice numbers only",
                                                            "Read clients only"]
    assert r["plan_history"][0]["replaced_subtask"] == 1
    assert db.subtasks(r["id"])[0]["status"] == "completed"  # untouched
    asyncio.run(orchestrator.execute(r["id"]))
    assert db.get_run(r["id"])["status"] == "completed"


def test_TE_5_8_a_replan_cant_add_an_irreversible_action_type(engine):
    engine.llm.responses["Plan"] = two_step_plan()
    engine.llm.responses["Verdict"] = [Verdict(passed=True, evidence="ok"), Verdict(passed=False, evidence="no")]
    r = run()
    engine.llm.responses["Replacement"] = Replacement(subtasks=[{
        "kind": "form", "site_id": "billing", "goal": "Create charges", "input_source": "subtask:0",
        "success_criteria": "created", "action_types": ["read", "edit", "submit"], "irreversible_actions": ["x"],
        "submit": True}])
    with pytest.raises(orchestrator.PromptRejected, match="adds irreversible"):
        asyncio.run(orchestrator.request_replan(r["id"], "alice", 1))


# --- tool subtasks in plans (TE-3.8, TL-1.6 to TL-1.8) and the per-subtask log (UO-1.2, UO-1.8) -------------------

def sheet_plan(**kw) -> Plan:
    return Plan(status="ok", subtasks=[{"kind": "tool", "site_id": None, "service_id": "google_sheets",
                                        "operation": "read_range", "goal": "Read the sheet", "success_criteria": "read",
                                        "args": [{"name": "spreadsheet", "value": SHEET_URL},
                                                 {"name": "range", "value": "S!A1:B3"}], **kw}])


def test_TE_3_8_UO_1_2_a_tool_subtask_runs_by_code_and_its_instruction_is_logged(fake_llm, google):
    from bta.engine.planner import Conflicts
    fake_llm.responses.update({"Plan": sheet_plan(), "Conflicts": Conflicts(conflicts=[])})
    google.append(FakeSession([FakeResponse(200, {"values": [["Name", "Size"], ["a", "1"], ["b"]]})]))
    r = run()
    assert r["status"] == "completed", r["stop_detail"]
    s = db.subtasks(r["id"])[0]
    assert s["output"] == [{"name": "a", "size": "1"}, {"name": "b", "size": ""}]  # rows keyed by the header row
    assert s["instruction"].startswith("google_sheets.read_range(") and "S!A1:B3" in s["instruction"]


def test_TL_1_6_reads_retry_twice_on_temporary_errors(google):
    agent, _ = agent_and_role()
    google.append(FakeSession([FakeResponse(503, {}), FakeResponse(429, {}), FakeResponse(200, {"values": []})]))
    assert tools.run(agent, "google_sheets", "read_range", {"spreadsheet": SHEET_URL, "range": "A1"}, None)
    google[0] = FakeSession([FakeResponse(503, {})] * 3)
    with pytest.raises(tools.ToolError):
        tools.run(agent, "google_sheets", "read_range", {"spreadsheet": SHEET_URL, "range": "A1"}, None)


def test_TL_1_7_a_retried_write_that_already_happened_counts_as_done(google):
    agent, _ = agent_and_role()
    args = {"spreadsheet": SHEET_URL, "range": "S!A1", "values": '[["x"]]'}
    google.append(FakeSession([FakeResponse(200, {"values": [["x"]]}), FakeResponse(200, {"values": [["x"]]})]))
    out = tools.run(agent, "google_sheets", "update_range", args, None)
    assert out["already_written"] and len([c for c in google[0].calls if len(c) == 3]) == 0  # no write was sent


def test_TL_1_8_GA_1_9_local_services_and_per_service_narrowing():
    from bta.config import service_profiles
    assert service_profiles()["business_knowledge"].provider == "local"
    _, keeper = agent_and_role("knowledge-1")
    errs = tools.check(keeper, "google_sheets", "update_range", {"spreadsheet": "x", "range": "A1", "values": "[]"})
    assert any("isn't allowed" in e for e in errs)  # the keeper reads sheets but never writes them


def test_BK_3_4_a_fact_gathering_run_proposes_its_rows_as_records(fake_llm, google):
    from bta.engine.orchestrator import ChangeMapping
    from bta.engine.planner import Conflicts
    fake_llm.responses.update({"Plan": sheet_plan(propose_records="place"), "Conflicts": Conflicts(conflicts=[]),
                               "ChangeMapping": ChangeMapping(changes=[
                                   business.Change(op="add", collection="place", fields={"name": n, "address": a})
                                   for n, a in (("P", "1 Road"), ("Q", "2 Road"))])})
    google.append(FakeSession([FakeResponse(200, {"values": [["Name", "Address"], ["P", "1 Road"], ["Q", "2 Road"]]})]))
    r = run()
    assert r["status"] == "completed", r["stop_detail"]
    [cs] = business.change_sets("default")
    assert cs["status"] == "waiting_for_review" and [it["name"] for it in cs["items"]] == ["P", "Q"]
    assert business.latest("default") == []  # the manager decides (BK-3.1)


def test_UO_1_8_the_report_shows_each_subtasks_instruction(fake_llm, google, capsys):
    from types import SimpleNamespace

    from bta.cli import cmd_report
    from bta.engine.planner import Conflicts
    fake_llm.responses.update({"Plan": sheet_plan(), "Conflicts": Conflicts(conflicts=[])})
    google.append(FakeSession([FakeResponse(200, {"values": [["Name"], ["a"]]})]))
    r = run()
    cmd_report(SimpleNamespace(run_id=r["id"], log=False, subtasks=True))
    out = capsys.readouterr().out
    assert "Subtask 1 (tool, google_sheets)" in out and "Instruction:" in out and "attempts 1" in out


def test_TE_2_9_row_references_in_tool_arguments_need_input_rows():
    tool = {"kind": "tool", "site_id": None, "service_id": "pdf", "operation": "fill_fields", "goal": "Fill",
            "success_criteria": "x", "args": [{"name": "file", "value": "f.pdf"},
                                              {"name": "values", "value": '{"A": "{{row:a}}"}'}]}
    assert any("no input_source" in e for e in errors_for(tool))
    inputs = [{"name": "t", "columns": ["b"], "rows": [["1"]]}]
    assert any("don't have" in e for e in errors_for({**tool, "input_source": "prompt:t"}, inputs=inputs))
    ok = {**tool, "input_source": "prompt:t", "args": [{"name": "file", "value": "f.pdf"},
                                                        {"name": "values", "value": '{"A": "{{row:b}}"}'}]}
    assert errors_for(ok, inputs=inputs) == []
