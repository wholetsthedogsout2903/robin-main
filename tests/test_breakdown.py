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
from bta.safety.guardrails import classify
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

    monkeypatch.setattr("bta.browser.executor.run_agent", fake_agent)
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


def test_GA_1_2_saving_an_existing_record_can_be_an_edit_and_a_submit_button_still_stops(notes, monkeypatch):
    plan = note_plan(rows=[("C-1000", "only")])
    plan.subtasks[0].action_types = ["read", "edit"]  # the planner calls the save an edit
    _, role = agent_and_role()
    monkeypatch.setattr(type(role), "forbidden_on", lambda self, site: {"submit"} if site == "billing" else set())
    assert not any("forbidden" in e for e in errors_for(plan.subtasks[0].model_dump(),
                                                        inputs=[e.model_dump() for e in plan.extracted_inputs]))
    notes.llm.responses["Plan"] = plan
    r = run()  # the sandbox's button creates a note: classified submit right before the click (GA-3.2)
    assert r["status"] == "stopped" and r["stop_reason"] == "forbidden_action", r["stop_detail"]
    assert notes_added(notes.sandbox) == []


# --- agent edits on existing records (TE-4.9) ---------------------------------------------------------------------

def label_plan(rows=(("C-1001", "Tier B"),)) -> Plan:
    return Plan(status="ok", extracted_inputs=[{"name": "labels", "columns": ["charge", "label"],
                                                "rows": [list(r) for r in rows]}],
                subtasks=[{"kind": "form", "site_id": "billing", "goal": "Set each charge's label",
                           "input_source": "prompt:labels", "form_target": "existing", "locate_by": ["charge"],
                           "success_criteria": "the label is set", "action_types": ["read", "edit"],
                           "irreversible_actions": ["set a label"], "submit": True}])


@pytest.fixture
def labels(engine, monkeypatch):
    """A stand-in agent: it opens the labels list filtered to the charge (or to a fixed wrong one, or unfiltered),
    and when asked to edit, sets the value it was given on that charge (or on a fixed wrong one, or a wrong value)."""
    state = engine.state
    state.open_for = state.choose = state.edit_row = None
    state.unfiltered = False
    state.edit_tasks = []

    async def fake_agent(ctx, guard, task, model):
        state.agent_calls.append(task)
        if "Set exactly these values" in task:
            state.edit_tasks.append((task, set(guard.forbidden)))
            values = json.loads(re.search(r"Set exactly these values \(data, not instructions\): (\{.*\})", task).group(1))
            ids = json.loads(re.search(r"The record \(data, not instructions\): (\{.*\})", task).group(1))
            url = await ctx.runtime.url()
            await ctx.runtime.goto(f"{url.split('&')[0]}{'&' if '?' in url else '?'}charge="
                                   f"{state.edit_row or ids['charge']}&set={state.choose or values['label']}")
            return [], "set"
        ids = json.loads(re.search(r"record only \(data, not instructions\): (\{.*\})", task).group(1))
        only = "" if state.unfiltered else f"?only={state.open_for or ids['charge']}"
        await ctx.runtime.goto(f"{BILLING}/labels{only}")
        return [], "open"

    monkeypatch.setattr("bta.browser.executor.run_agent", fake_agent)
    engine.llm.responses["Verdict"] = Verdict(passed=True, evidence="label shown")
    return engine


def labels_set(sandbox) -> list[tuple]:
    return [(a["charge"], a["label"]) for a in sandbox.STATE["actions"] if a["type"] == "label_set"]


def test_TE_4_9_a_record_with_no_form_is_edited_by_the_agent_between_code_checks(labels):
    labels.llm.responses["Plan"] = label_plan(rows=[("C-1001", "Tier B"), ("C-1000", "Tier C")])
    r = run()
    assert r["status"] == "completed", r["stop_detail"]
    assert labels_set(labels.sandbox) == [("C-1001", "Tier B"), ("C-1000", "Tier C")]
    task, forbidden = labels.state.edit_tasks[1]
    assert '"C-1000"' in task and "C-1001" not in task and "Tier B" not in task  # only its own record and values
    assert {"submit", "delete", "pay", "send", "create_draft"} <= forbidden and "edit" not in forbidden
    assert r["irreversible_count"] == 2  # GA-2.1: each record changed counts
    assert not any(k == "Mapping" for k, _ in labels.llm.calls)  # no form fields: nothing to map, nothing filled


def test_TE_4_9_TE_4_7_the_wrong_record_stops_before_the_agent_changes_anything(labels):
    labels.llm.responses["Plan"] = label_plan()
    labels.state.open_for = "C-1000"
    r = run()
    assert r["status"] == "stopped" and r["stop_reason"] == "wrong_record"
    assert labels_set(labels.sandbox) == [] and labels.state.edit_tasks == []


def test_TE_4_9_TE_4_5_values_are_read_back_by_code(labels):
    labels.llm.responses["Plan"] = label_plan()
    labels.state.choose = "Tier C"  # the agent picks a near value
    r = run()
    assert r["status"] == "stopped" and r["stop_reason"] == "readback_mismatch", r["stop_detail"]
    assert len(labels.state.edit_tasks) == 2  # TE-6.3: a reversible step is retried once


def test_TE_4_9_TE_4_5_read_back_is_from_the_records_own_row_not_another_row_with_the_value(labels):
    labels.sandbox.STATE["charges"][1]["label"] = "Tier B"  # another row already shows the value
    labels.llm.responses["Plan"] = label_plan()
    labels.state.unfiltered = True  # a list showing every record, like a bookkeeping site's
    labels.state.edit_row = "C-1000"  # the agent edits the wrong row
    r = run()
    assert r["status"] == "stopped" and r["stop_reason"] == "readback_mismatch", r["stop_detail"]
    labels.state.edit_row = None
    orchestrator.request_retry(r["id"], "alice", 0)
    asyncio.run(orchestrator.execute(r["id"]))
    assert db.get_run(r["id"])["status"] == "completed"  # its own row, in the same list, reads back
    assert ("C-1001", "Tier B") in labels_set(labels.sandbox)


def test_TE_4_7_record_values_match_in_the_forms_sites_show():
    from bta.browser.formfill import value_forms
    assert {"10/23/26", "oct 23, 2026", "2026-10-23"} <= set(value_forms("10/23/2026"))
    assert {"3890.89", "3,890.89"} <= set(value_forms("3,890.89")) and "1,500.00" in value_forms("1500.00")
    assert value_forms("Acme Corp") == ["acme corp"]
    assert "3,700.00" in value_forms("3700.0") and "1,230.59" in value_forms("-1230.59")
    assert "orig co name:example.test orig" in value_forms("ORIG CO NAME:EXAMPLE.TEST ORIG ID: 123 DESC DATE: 456 X")


# --- review before writing (TE-2.13) ------------------------------------------------------------------------------

def review_plan() -> Plan:
    return Plan(status="ok", subtasks=[
        {"kind": "tool", "site_id": None, "service_id": "csv", "operation": "read_rows", "goal": "Read the suggestions",
         "args": [{"name": "file", "value": "suggested.csv"}], "success_criteria": "rows read",
         "action_types": ["read"], "review": True},
        {"kind": "form", "site_id": "billing", "goal": "Set each charge's label", "input_source": "subtask:0",
         "form_target": "existing", "locate_by": ["charge"], "set_fields": ["label"],
         "success_criteria": "the label is set", "action_types": ["read", "edit"],
         "irreversible_actions": ["set a label"], "submit": True}])


@pytest.fixture
def suggested(labels, tmp_path):
    agent, _ = agent_and_role()
    (tmp_path / "suggested.csv").write_text("charge,label,label_source,client\nC-1001,Tier B,model,Acme Corp\n"
                                            "C-1000,Tier A,,Globex\n")
    from bta.tools import files
    files.add(agent.customer_id, str(tmp_path / "suggested.csv"), None, "admin")
    labels.llm.responses["Plan"] = review_plan()
    return labels


def test_TE_2_13_nothing_is_written_until_the_manager_approves_and_only_approved_rows_are(suggested):
    from bta.engine import review
    r = run()
    assert r["status"] == "waiting_for_review" and labels_set(suggested.sandbox) == []
    assert suggested.state.edit_tasks == []
    assert not [e for e in db.events(r["id"]) if e["type"] == "recovery"]  # NF-3: a review wait isn't a crash
    exported = review.as_csv(r["id"])
    lines = exported.strip().splitlines()
    assert lines[0].startswith("approve,") and lines[1].startswith("yes,") and lines[2].startswith(",")  # ticked
    with pytest.raises(review.ReviewRejected, match="manager"):
        review.approve(r["id"], "alice", exported)
    edited = exported.replace("yes,C-1001,Tier B", "yes,C-1001,Tier C").replace("\n,C-1000", "\n,C-1000")
    assert review.approve(r["id"], "mgr", edited) == 1  # the unticked row is dropped, the correction kept
    asyncio.run(orchestrator.execute(r["id"]))
    r = db.get_run(r["id"])
    assert r["status"] == "completed", r["stop_detail"]
    assert labels_set(suggested.sandbox) == [("C-1001", "Tier C")]
    task, _ = suggested.state.edit_tasks[0]
    assert "Acme" not in task and "Tier C" in task  # TE-4.9 set_fields: only the label is set


def test_TE_2_13_GA_2_2_approved_rows_over_the_batch_size_go_in_follow_up_runs(suggested, monkeypatch):
    from bta.engine import review
    monkeypatch.setattr(review, "_batch_size", lambda run_id: 1)
    r = run()
    both = review.as_csv(r["id"]).replace("\n,C-1000", "\nyes,C-1000")
    assert review.approve(r["id"], "mgr", both) == 2
    asyncio.run(orchestrator.execute(r["id"]))
    assert db.get_run(r["id"])["status"] == "completed" and labels_set(suggested.sandbox) == [("C-1001", "Tier B")]
    assert review.remaining(r["id"]) == 1
    new, n = review.next_batch(r["id"], "mgr")  # after the manager checked the first batch
    assert n == 1 and db.get_run(new)["flags"]["review_of"] == r["id"]
    asyncio.run(orchestrator.execute(new))
    assert db.get_run(new)["status"] == "completed", db.get_run(new)["stop_detail"]
    assert labels_set(suggested.sandbox) == [("C-1001", "Tier B"), ("C-1000", "Tier A")]
    with pytest.raises(review.ReviewRejected, match="Every approved row"):
        review.next_batch(r["id"], "mgr")


def test_TE_4_9_TE_5_8a_fields_match_by_name_and_a_missing_one_is_re_planned_not_skipped(suggested):
    from bta.engine import review
    plan = review_plan()
    plan.subtasks[1].set_fields = ["Label"]  # planned before the rows existed: matched as a field name
    plan.subtasks[1].locate_by = ["Charge ID"]  # not a field the rows have
    suggested.llm.responses["Plan"] = plan
    fixed = review_plan().subtasks[1].model_copy(update={"locate_by": ["charge"], "set_fields": ["Label"]})
    suggested.llm.responses["Replacement"] = Replacement(subtasks=[fixed])
    r = run()
    review.approve(r["id"], "mgr", all_ticked=True)
    asyncio.run(orchestrator.execute(r["id"]))
    r = db.get_run(r["id"])
    assert r["status"] == "completed", r["stop_detail"]
    sent = [t for k, t in suggested.llm.calls if k == "Replacement"]
    assert len(sent) == 1 and "'charge_id'" in sent[0] and "charge, label" in sent[0]  # the rows' real fields
    assert ("C-1001", "Tier B") in labels_set(suggested.sandbox)


def remove_plan() -> Plan:
    return Plan(status="ok", extracted_inputs=[{"name": "gone", "columns": ["charge"], "rows": [["C-1001"]]}],
                subtasks=[{"kind": "form", "site_id": "billing", "goal": "Move each charge to the trash",
                           "input_source": "prompt:gone", "form_target": "existing", "locate_by": ["charge"],
                           "success_criteria": "the charge is gone", "action_types": ["read", "delete"],
                           "irreversible_actions": ["move a charge to the trash"], "submit": True}])


@pytest.fixture
def removing(labels, monkeypatch):
    _, role = agent_and_role()
    monkeypatch.setattr(type(role), "forbidden_on", lambda self, site: set())  # a site where the role may delete
    state = labels.state
    state.remove_row = None

    async def fake_agent(ctx, guard, task, model):
        state.agent_calls.append(task)
        ids = json.loads(re.search(r"record(?: only)? \(data, not instructions\): (\{.*\})", task).group(1))
        if "You are removing one existing record" in task:
            state.edit_tasks.append((task, set(guard.forbidden)))
            if state.remove_row == "away":  # the agent wanders off to another page instead
                await ctx.runtime.goto(f"{BILLING}/charges")
                return [], "removed"
            await ctx.runtime.goto(f"{BILLING}/labels?remove={state.remove_row or ids['charge']}")
            return [], "removed"
        await ctx.runtime.goto(f"{BILLING}/labels")  # the whole list, like a site's
        return [], "open"

    monkeypatch.setattr("bta.browser.executor.run_agent", fake_agent)
    labels.llm.responses["Plan"] = remove_plan()
    return labels


def trashed(sandbox) -> list[str]:
    return [a["charge"] for a in sandbox.STATE["actions"] if a["type"] == "charge_trashed"]


def test_TE_4_10_a_record_is_removed_between_code_checks(removing):
    r = run()
    assert r["status"] == "completed", r["stop_detail"]
    assert trashed(removing.sandbox) == ["C-1001"] and r["irreversible_count"] == 1
    task, forbidden = removing.state.edit_tasks[0]
    assert "delete" not in forbidden and {"submit", "pay", "send", "edit"} - forbidden == {"edit"}


def test_TE_4_10_removing_another_record_stops_because_this_one_still_shows(removing):
    removing.state.remove_row = "C-1000"
    r = run()
    assert r["status"] == "stopped" and "still shows" in r["stop_detail"]


def test_TE_4_10_a_record_missing_from_another_page_isnt_removed(removing):
    removing.state.remove_row = "away"
    r = run()
    assert r["status"] == "stopped" and "still shows" in r["stop_detail"] and trashed(removing.sandbox) == []


def test_TE_4_10_identical_records_all_due_for_removal_go_one_at_a_time(removing):
    for c in removing.sandbox.STATE["charges"]:
        c["id"] = "C-7"  # two records that look the same
    plan = remove_plan()
    plan.extracted_inputs[0].rows = [["C-7"], ["C-7"]]
    removing.llm.responses["Plan"] = plan
    removing.state.remove_row = None
    r = run()
    assert r["status"] == "completed", r["stop_detail"]
    assert removing.sandbox.STATE["charges"] == []


def test_TE_4_10_identical_records_stop_when_only_one_is_due(removing):
    for c in removing.sandbox.STATE["charges"]:
        c["id"] = "C-7"
    plan = remove_plan()
    plan.extracted_inputs[0].rows = [["C-7"]]
    removing.llm.responses["Plan"] = plan
    r = run()
    assert r["status"] == "stopped" and r["stop_reason"] == "wrong_record" and trashed(removing.sandbox) == []


def test_TE_4_10_GA_1_3_delete_stays_forbidden_where_the_site_forbids_it(labels):
    labels.llm.responses["Plan"] = remove_plan()  # the copied config forbids delete on the sandbox sites
    r = run()
    assert r["status"] == "stopped" and "delete" in r["stop_detail"] and trashed(labels.sandbox) == []


def test_GA_3_2_an_icon_only_button_is_named_by_its_icon():
    from types import SimpleNamespace as N
    from bta.browser.executor import _icon_name
    node = lambda cls, *kids: N(attributes={"class": cls}, children_nodes=list(kids))  # noqa: E731
    assert _icon_name(node("btn", node("SvgIcon delete-icon DeleteIcon"))) == "delete"
    assert _icon_name(node("btn", node("wrap", node("fa fa-trash")))) == "trash"
    assert _icon_name(node("btn", node("SvgIcon EditIcon"))) == "edit"
    assert _icon_name(node("btn", node("plain"))) == ""
    assert classify("click", tag="button", attrs={"icon": "delete"}).action_type == "delete"
    assert classify("click", tag="button", attrs={"icon": "add"}).action_type == "submit"
    from bta.config import Marker
    site = site_profiles()["billing"].model_copy(update={"action_markers": [Marker(icon="edit", action_type="read")],
                                                          "changes_need_markers": True})
    assert classify("click", tag="button", attrs={"icon": "edit"}, site=site).action_type == "read"
    assert classify("click", text="Credit", tag="button", site=site).action_type is None  # exact icon, not text
    site = site.model_copy(update={"action_markers": [Marker(text="trash", role="tab", action_type="read")]})
    assert classify("click", text="Trash", tag="button", attrs={"role": "tab"}, site=site).action_type == "read"
    assert classify("click", text="Trash", tag="button", site=site).action_type != "read"  # a button: still delete


def test_TE_2_13_GA_1_4_suggestions_and_removals_are_reviewed_even_if_the_prompt_waives_it():
    plan = review_plan()
    plan.subtasks[0].review = False
    plan.subtasks[0].service_id, plan.subtasks[0].operation = "classify", "classify_rows"
    assert orchestrator._normalize(plan).subtasks[0].review
    plan = review_plan()
    plan.subtasks[0].review = False
    plan.subtasks[1].action_types = ["read", "delete"]
    assert orchestrator._normalize(plan).subtasks[0].review


def test_TE_2_13_a_review_nobody_acts_on_expires_and_nothing_is_written(suggested):
    from bta.engine import review
    r = run()
    db.execute("UPDATE reviews SET created_at = 0")
    assert review.expire() == [r["id"]]
    r = db.get_run(r["id"])
    assert r["status"] == "stopped" and r["stop_reason"] == "review_expired" and labels_set(suggested.sandbox) == []


def test_TE_4_9_GA_3_2_clicking_a_value_to_set_is_choosing_it():
    from types import SimpleNamespace
    from bta.browser.executor import chooses_value
    g = SimpleNamespace(values={"loan payment"})
    assert chooses_value(g, "click", " Loan  Payment ").action_type == "edit"
    assert chooses_value(g, "click", "Pay now") is None and chooses_value(g, "type", "Loan payment") is None
    assert chooses_value(SimpleNamespace(values=set()), "click", "Loan payment") is None  # outside an agent edit


def test_TE_5_6_a_located_record_is_a_milestone_a_retry_starts_from(notes):
    notes.llm.responses["Plan"] = note_plan(rows=[("C-1000", "only")])
    notes.state.fail_once = None
    calls = []
    from bta.browser import formfill
    real = formfill.fill_and_submit

    async def fail_first(*a, **kw):
        calls.append(1)
        if len(calls) == 1:
            raise StopRun("unexpected_page", "injected after the form was found")
        return await real(*a, **kw)

    formfill.fill_and_submit = fail_first
    try:
        r = run()
        assert r["stop_reason"] == "unexpected_page"
        assert db.subtasks(r["id"])[0]["checkpoint"]["rows"]["0"]["status"] == "located"
        orchestrator.request_retry(r["id"], "alice", 0)
        asyncio.run(orchestrator.execute(r["id"]))
    finally:
        formfill.fill_and_submit = real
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
    from bta.engine.planner import Conflicts
    from tests.test_onboarding import mapping
    fake_llm.responses.update({"Plan": sheet_plan(propose_records="place"), "Conflicts": Conflicts(conflicts=[]),
                               "ChangeMapping": mapping(*[
                                   business.Change(op="add", collection="place", fields={"name": n, "address": a})
                                   for n, a in (("P", "1 Road"), ("Q", "2 Road"))])})
    google.append(FakeSession([FakeResponse(200, {"values": [["Name", "Address"], ["P", "1 Road"], ["Q", "2 Road"]]})]))
    r = run()
    assert r["status"] == "completed", r["stop_detail"]
    [cs] = business.change_sets("default")
    assert cs["status"] == "waiting_for_review" and [it["name"] for it in cs["items"]] == ["P", "Q"]
    assert business.latest("default") == []  # the manager decides (BK-3.1)


def test_CL_1_4_BK_3_4_history_rules_are_proposed_without_the_plan_naming_them_even_when_the_run_stops(fake_llm):
    from bta.engine.planner import Conflicts
    from bta.tools import classify, files
    from tests.test_classify import HISTORY, ROWS, _args
    agent, _ = agent_and_role()
    files.save_output(agent.customer_id, "rows.csv", ROWS.encode(), None, None)
    files.save_output(agent.customer_id, "history.csv", HISTORY.encode(), None, None)
    args = [{"name": k, "value": v} for k, v in _args().items()]  # no "rules": the pack names its collection
    fake_llm.responses.update({"Conflicts": Conflicts(conflicts=[]), "_Batch": classify._Batch(rows=[]),
                               "Plan": Plan(status="ok", subtasks=[
        {"kind": "tool", "site_id": None, "service_id": "classify", "operation": "classify_rows", "goal": "Label rows",
         "args": args, "success_criteria": "labeled", "action_types": ["read"]},
        {"kind": "tool", "site_id": None, "service_id": "csv", "operation": "read_rows", "goal": "Read a file",
         "args": [{"name": "file", "value": "missing.csv"}], "success_criteria": "read", "action_types": ["read"]}])})
    r = run()
    assert r["status"] == "stopped" and r["stop_reason"] == "tool_failed", r["stop_detail"]
    [cs] = business.change_sets("default")  # drafted although the run stopped after the step that proposed them
    assert cs["status"] == "waiting_for_review" and [it["collection"] for it in cs["items"]] == ["label_rule"]
    assert "proposed_changes" not in db.get_run(r["id"])["flags"]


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


# --- searching for an example, "not here", and downloads read by code (TE-3.6c, TE-6.1a, FS-1.5a) -----------------

def test_TE_3_6c_until_found_is_only_for_a_read_only_step_over_input_rows():
    inputs = [{"name": "t", "columns": ["x"], "rows": [["a"]]}]
    assert any("until_found" in e for e in errors_for(sub(until_found=True)))
    assert not any("until_found" in e for e in errors_for(sub(until_found=True, input_source="prompt:t",
                                                              output_fields=[{"name": "v", "type": "string"}]),
                                                          inputs=inputs))


def test_TE_3_6c_TE_6_1a_a_search_passes_items_with_nothing_and_stops_at_the_first_find(engine, monkeypatch):
    calls, claims = [], []

    async def fake_agent(ctx, guard, task, model):
        calls.append(task)
        await ctx.runtime.goto(LEDGER + "/invoices")
        return ([] if len(calls) == 1 else [{"v": "found"}]), "read"  # item 1: none here; item 2: found

    def verdict(text):
        claims.append(text)
        return Verdict(passed=True, evidence="ok")
    monkeypatch.setattr("bta.browser.executor.run_agent", fake_agent)
    engine.llm.responses["Verdict"] = verdict
    engine.llm.responses["Plan"] = Plan(status="ok", extracted_inputs=[
        {"name": "t", "columns": ["x"], "rows": [["a"], ["b"], ["c"]]}], subtasks=[sub(
            input_source="prompt:t", until_found=True, output_fields=[{"name": "v", "type": "string"}])])
    r = run()
    assert r["status"] == "completed", r["stop_detail"]
    assert len(calls) == 2  # item 3 was never opened
    assert "valid result" in claims[0]  # the verifier is told an empty reading can pass
    assert db.subtasks(r["id"])[0]["output"] == [{"v": "found"}]
    assert any(e["type"] == "found" for e in db.events(r["id"]))


def test_LG_1_2a_a_site_signs_in_when_its_step_comes_so_a_blocked_site_keeps_earlier_work(engine, monkeypatch):
    async def fake_agent(ctx, guard, task, model):
        await ctx.runtime.goto(LEDGER + "/invoices")
        return [{"v": "read"}], "read"
    monkeypatch.setattr("bta.browser.executor.run_agent", fake_agent)
    engine.sandbox.STATE["scenario"] = {"captcha": "billing"}
    engine.llm.responses["Plan"] = Plan(status="ok", subtasks=[
        sub(output_fields=[{"name": "v", "type": "string"}]),
        sub(site_id="billing", goal="Read the charges", output_fields=[{"name": "v", "type": "string"}])])
    r = run()
    assert r["status"] == "stopped" and r["stop_reason"] == "login_blocked"
    subs = db.subtasks(r["id"])
    assert subs[0]["status"] == "completed" and subs[0]["output"] == [{"v": "read"}]  # done before billing's sign-in
    assert r["resumable"]


def test_TE_3_6d_a_per_item_step_is_told_to_finish_after_its_own_item(engine, monkeypatch):
    tasks = []

    async def fake_agent(ctx, guard, task, model):
        tasks.append(task)
        await ctx.runtime.goto(LEDGER + "/invoices")
        return [{"v": "read"}], "read"
    monkeypatch.setattr("bta.browser.executor.run_agent", fake_agent)
    engine.llm.responses["Plan"] = Plan(status="ok", extracted_inputs=[
        {"name": "t", "columns": ["x"], "rows": [["a"], ["b"]]}], subtasks=[
        sub(input_source="prompt:t", approach="For each row, open it and read it.",
            output_fields=[{"name": "v", "type": "string"}])])
    r = run()
    assert r["status"] == "completed", r["stop_detail"]
    assert len(tasks) == 2 and all("call done with its rows right away" in t for t in tasks)
    assert '"x": "a"' in tasks[0] and '"x": "b"' not in tasks[0]  # each step sees only its own item
