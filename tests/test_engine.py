"""The core engine end to end: real orchestrator, real headless Chromium, the sandbox sites, and a fake LLM.

Only Browser Use's agent loop (which needs a real model) is replaced by a deterministic stand-in, `fake_agent`.
Its own wrapper (GuardedTools, budgets) is tested separately below.
"""

import asyncio
import json
import re
from types import SimpleNamespace

import pytest

from bta import db
from bta.accounts import credentials
from bta.knowledge import user as knowledge
from bta.engine import orchestrator
from bta.config import settings, site_profiles
from bta.browser.formfill import Mapping
from bta.knowledge.user import FormulaSpec
from bta.engine.planner import Conflicts, Plan
from bta.engine.run_context import StopRun
from bta.engine.verifier import Verdict
from tests.conftest import SANDBOX_PORT
from tests.test_knowledge import LATE_FEE

BILLING = f"http://billing.localhost:{SANDBOX_PORT}"
LEDGER = f"http://ledger.localhost:{SANDBOX_PORT}"
FIELD_FOR = {"client": "#client", "invoice": "#invoice_ref", "amount": "#amount", "project_code": "#project_code",
             "date": "#charge_date"}
OVERDUE_ROWS = [{"invoice": "INV-1001", "client": "Northwind Traders", "net_amount": 1000.0, "days_overdue": 80.0},
                {"invoice": "INV-1003", "client": "Globex", "net_amount": 200.0, "days_overdue": 10.0}]


def charge_plan(rows=(("Acme Corp", "INV-1002", "15.00", "OPS-114", "10/20/2026"),
                      ("Hooli", "INV-1008", "3.00", "OPS-114", "10/20/2026")), **kw) -> Plan:
    return Plan(**{
        "status": "ok",
        "extracted_inputs": [{"name": "charges", "columns": ["client", "invoice", "amount", "project_code", "date"],
                              "rows": [list(r) for r in rows]}],
        "subtasks": [{"kind": "form", "site_id": "billing", "goal": "Create a charge for each row",
                      "input_source": "prompt:charges", "success_criteria": "The charge page says it was created",
                      "action_types": ["read", "edit", "submit"], "irreversible_actions": ["create charge"],
                      "submit": True, "output_fields": [{"name": "charge_id", "type": "string"}]}],
        **kw,
    })


def map_row(text: str, drop: tuple = ()) -> Mapping:
    row = json.loads(re.search(r"Input row: (\{.*?\})\n", text).group(1))
    return Mapping(values=[{"selector": FIELD_FOR[k], "value": v, "source": "input_row"}
                           for k, v in row.items() if k in FIELD_FOR and k not in drop])


def verdict_from_page(text: str) -> Verdict:
    m = re.search(r"Charge (C-\d+) created", text)
    if m:
        return Verdict(passed=True, evidence=m.group(0), extracted=[{"name": "charge_id", "value": m.group(1)}])
    if "Invoices" in text or "rows" in text:
        return Verdict(passed=True, evidence="Invoices table shows the rows")
    return Verdict(passed=False, evidence="no confirmation on the page")


@pytest.fixture
def engine(fake_llm, sandbox, seeded_credentials, monkeypatch):
    """Fake LLM answers plus a stand-in for the Browser Use loop that drives the real browser."""
    fake_llm.responses.update({"Conflicts": Conflicts(conflicts=[]), "Mapping": map_row, "Verdict": verdict_from_page})
    state = SimpleNamespace(agent_calls=[], browse_rows=list(OVERDUE_ROWS), fail_once=None)

    async def fake_agent(ctx, guard, task, model):
        state.agent_calls.append(task)
        if state.fail_once:
            reason, state.fail_once = state.fail_once, None
            raise StopRun(reason, "injected failure for the test")
        if model is None:  # opening the form, read-only
            await ctx.runtime.goto(BILLING + "/charges/new")
            return [], "form is open"
        await ctx.runtime.goto(LEDGER + "/invoices")
        return [dict(r) for r in state.browse_rows], "extracted"

    monkeypatch.setattr("bta.browser.executor.run_agent", fake_agent)
    return SimpleNamespace(llm=fake_llm, sandbox=sandbox, state=state)


def run(prompt="test prompt", user="alice") -> dict:
    run_id = orchestrator.submit(prompt, user)
    asyncio.run(orchestrator.execute(run_id))
    return db.get_run(run_id)


def created(sandbox) -> list[dict]:
    return [a for a in sandbox.STATE["actions"] if a["type"] == "charge_created"]


def test_TE_4_1_TE_4_2_TE_4_3_TE_3_6_TE_5_1_TE_5_3_TE_6_2_UO_1_3_map_then_fill_batch(engine):
    engine.llm.responses["Plan"] = charge_plan()
    r = run()
    assert r["status"] == "completed", r["stop_detail"]
    made = created(engine.sandbox)
    assert [(c["client"], c["amount"], c["charge_date"]) for c in made] == [
        ("Acme Corp", "15.00", "10/20/2026"), ("Hooli", "3.00", "10/20/2026")]
    # TE-4.2: one mapping call per row. TE-4.1: fields were extracted with labels, types, required flags, options.
    mapping_calls = [t for k, t in engine.llm.calls if k == "Mapping"]
    assert len(mapping_calls) == 2
    assert '"label": "Client"' in mapping_calls[0] and '"required": true' in mapping_calls[0] and "Hooli" in mapping_calls[0]
    # TE-3.6 / TE-5.1 / TE-5.3: one row per iteration, structured output, row checkpoints.
    sub = db.subtasks(r["id"])[0]
    assert [o["charge_id"] for o in sub["output"]] == ["C-1002", "C-1003"]
    assert {v["status"] for v in sub["checkpoint"]["rows"].values()} == {"done"}
    # TE-6.2 / UO-1.3: both irreversible actions verified and reported.
    rep = r["report"]
    assert [a["verified"] for a in rep["irreversible_actions"]] == [True, True]
    assert rep["status"] == "completed" and rep["done"] and not rep["not_done"]
    # The form was found by the agent once; the second row reused the remembered form URL.
    assert len(engine.state.agent_calls) == 1


def test_UO_1_2_TE_1_3_TE_2_6_TE_6_4_SP_1_3_run_log_is_complete(engine):
    engine.llm.responses["Plan"] = charge_plan(rows=[("Acme Corp", "INV-1002", "15.00", "OPS-114", "10/20/2026")])
    r = run()
    events = db.events(r["id"])
    types = {e["type"] for e in events}
    assert {"plan", "validation", "login", "action", "check", "verification", "screenshot", "subtask_done"} <= types
    assert r["prompt"] and r["extracted_inputs"][0]["rows"] and r["plan"]["subtasks"]
    assert r["validation_result"] == {"ok": True, "errors": []}
    assert r["site_versions"]["billing"]["version"] == site_profiles()["billing"].version and r["site_versions"]["billing"]["hash"]
    verification = next(e for e in events if e["type"] == "verification")
    assert verification["screenshot_ref"] and "Charge C-1002 created" in verification["detail"]
    assert (settings().data_path / "screenshots" / verification["screenshot_ref"]).exists()
    assert r["started_at"] and r["ended_at"] and r["tokens"] > 0


def test_UO_1_1_step_feed_is_plain_language(engine):
    engine.llm.responses["Plan"] = charge_plan(rows=[("Acme Corp", "INV-1002", "15.00", "OPS-114", "10/20/2026")])
    r = run()
    feed = [e["detail"] for e in db.events(r["id"]) if e["type"] == "action"]
    assert "Filled “Client” with “Acme Corp”" in feed
    assert any(d.startswith("Clicked “Create charge” (irreversible") for d in feed)


def test_UO_1_4_report_goes_to_user_and_manager_in_app(engine):
    engine.llm.responses["Plan"] = charge_plan(rows=[("Acme Corp", "INV-1002", "15.00", "OPS-114", "10/20/2026")])
    r = run()
    notes = db.query("SELECT user_id, kind FROM notifications WHERE run_id = ?", r["id"])
    assert {("alice", "run_report"), ("mgr", "run_report")} <= {(n["user_id"], n["kind"]) for n in notes}


def test_CR_2_1_CR_2_2_credentials_never_reach_llm_logs_or_db(engine):
    from sandbox.app import FAKE_CREDENTIALS
    engine.llm.responses["Plan"] = charge_plan(rows=[("Acme Corp", "INV-1002", "15.00", "OPS-114", "10/20/2026")])
    r = run()
    secrets = [FAKE_CREDENTIALS["billing"]["password"], FAKE_CREDENTIALS["ledger"]["password"],
               FAKE_CREDENTIALS["ledger"]["totp_secret"]]
    llm_text = "\n".join(t for _, t in engine.llm.calls)
    log_text = json.dumps(db.events(r["id"])) + json.dumps(db.get_run(r["id"]), default=str)
    db_bytes = (settings().data_path / "bta.sqlite3").read_bytes()
    for s in secrets:
        assert s not in llm_text and s not in log_text and s.encode() not in db_bytes


def test_TE_4_4_required_field_without_value_stops_and_never_guesses(engine):
    engine.llm.responses["Plan"] = charge_plan()
    engine.llm.responses["Mapping"] = lambda t: map_row(t, drop=("project_code",))
    r = run()
    assert r["status"] == "stopped" and r["stop_reason"] == "required_field_missing"
    assert "Project code" in r["stop_detail"]
    assert created(engine.sandbox) == []


def test_TE_4_1_hidden_forms_are_never_the_target(engine):
    engine.sandbox.STATE["scenario"] = {"hidden_widget": True}
    engine.llm.responses["Plan"] = charge_plan(rows=[("Acme Corp", "INV-1002", "15.00", "OPS-114", "10/20/2026")])
    r = run()
    assert r["status"] == "completed", r["stop_detail"]
    assert len(created(engine.sandbox)) == 1


def test_TE_4_3_GA_3_2_with_several_buttons_the_sites_irreversible_marker_picks_the_submit(engine):
    engine.sandbox.STATE["scenario"] = {"cancel_button": True}
    engine.llm.responses["Plan"] = charge_plan(rows=[("Acme Corp", "INV-1002", "15.00", "OPS-114", "10/20/2026")])
    r = run()
    assert r["status"] == "completed", r["stop_detail"]
    assert len(created(engine.sandbox)) == 1


def test_TE_4_4_a_form_with_nothing_filled_is_never_submitted(engine):
    engine.llm.responses["Plan"] = charge_plan(rows=[("Acme Corp", "INV-1002", "15.00", "OPS-114", "10/20/2026")])
    engine.llm.responses["Mapping"] = lambda t: Mapping(values=[])
    r = run()
    assert r["stop_reason"] == "invalid_mapping" and created(engine.sandbox) == []


def test_TE_4_5_values_are_read_back_before_submit(engine):
    engine.llm.responses["Plan"] = charge_plan(rows=[("Acme Corp", "INV-1002", "fifteen", "OPS-114", "10/20/2026")])
    r = run()  # a number field silently drops "fifteen"; read-back catches it, retries once, then stops
    assert r["stop_reason"] == "readback_mismatch" and "Amount" in r["stop_detail"]
    assert created(engine.sandbox) == []
    assert any(e["type"] == "retry" for e in db.events(r["id"]))


def test_TE_6_3_TE_5_4_TE_5_5_failed_irreversible_verification_stops_and_resume_never_repeats(engine):
    engine.llm.responses["Plan"] = charge_plan()
    engine.llm.responses["Verdict"] = [Verdict(passed=False, evidence="no confirmation"), verdict_from_page]
    r = run()
    assert r["stop_reason"] == "verification_failed_irreversible" and r["resumable"]
    assert len(created(engine.sandbox)) == 1  # stopped immediately, no retry
    assert r["report"]["irreversible_actions"][0]["verified"] is False

    engine.llm.responses["Verdict"] = verdict_from_page
    orchestrator.request_resume(r["id"], "alice")  # TE-5.4: no new input
    asyncio.run(orchestrator.execute(r["id"]))
    r = db.get_run(r["id"])
    assert r["status"] == "completed"
    assert [c["invoice_ref"] for c in created(engine.sandbox)] == ["INV-1002", "INV-1008"]  # row 1 not repeated


def test_TE_5_4_only_resumable_runs_by_their_owner(engine):
    engine.llm.responses["Plan"] = Plan(status="needs_info", missing_info=["amount"])
    r = run()
    assert not r["resumable"]
    with pytest.raises(orchestrator.PromptRejected):
        orchestrator.request_resume(r["id"], "alice")


def test_TE_2_3_ambiguous_prompt_stops_before_any_site_with_whats_missing(engine):
    engine.llm.responses["Plan"] = Plan(status="needs_info", missing_info=["which charges are 'the usual' ones"])
    r = run("Create the usual charges in Billing.")
    assert r["stop_reason"] == "missing_info" and "the usual" in r["stop_detail"]
    assert not any(e["type"] in ("login", "session") for e in db.events(r["id"]))


def test_TE_2_5_failed_validation_stops_before_touching_any_site(engine):
    p = charge_plan()
    p.subtasks[0].action_types.append("delete")
    engine.llm.responses["Plan"] = p
    r = run()
    assert r["stop_reason"] == "validation_failed" and "delete" in r["stop_detail"]
    assert r["validation_result"]["ok"] is False
    assert not any(e["type"] in ("login", "session") for e in db.events(r["id"]))
    assert engine.sandbox.STATE["actions"] == []


def test_UK_2_4_unresolved_knowledge_stops(engine):
    engine.llm.responses["Plan"] = Plan(status="needs_info", unresolved_knowledge=["my usual discount formula"])
    r = run()
    assert r["stop_reason"] == "unresolved_knowledge" and "discount" in r["stop_detail"]


def late_fee_plan() -> Plan:
    return Plan(status="ok", knowledge_refs=["late fee formula"], subtasks=[
        {"kind": "browse", "site_id": "ledger", "goal": "Extract overdue invoices", "success_criteria": "rows extracted",
         "action_types": ["read"], "knowledge": ["overdue definition"],
         "output_fields": [{"name": "invoice", "type": "string"}, {"name": "net_amount", "type": "number"},
                           {"name": "days_overdue", "type": "number"}]},
        {"kind": "calculate", "site_id": None, "goal": "Late fees", "input_source": "subtask:0",
         "success_criteria": "fees computed", "formula": "late fee formula",
         "formula_args": [{"formula_input": "net_amount", "row_field": "net_amount"},
                          {"formula_input": "days_overdue", "row_field": "days_overdue"}]},
    ])


def test_TE_2_7_UK_2_3_UK_2_5_UK_2_6_formula_snapshot_is_fixed_for_the_run_including_resume(engine):
    eid = knowledge.save("alice", "late fee formula", "formula", [], "3% of net if > 30 days", LATE_FEE)
    knowledge.save("alice", "overdue definition", "definition", ["ledger"], "More than 30 days past due")
    knowledge.save("alice", "billing note", "procedure", ["billing"], "Unrelated to ledger")
    engine.llm.responses["Plan"] = late_fee_plan()
    engine.state.fail_once = "user_stop"
    r = run()
    assert r["stop_reason"] == "user_stop"

    # The user edits the formula mid-run (5%). The run keeps the version it captured at plan time.
    knowledge.save("alice", "late fee formula", "formula", [], "5%", LATE_FEE.model_copy(
        update={"expression": "net_amount * 0.05 if days_overdue > 30 else 0"}), entry_id=eid)
    orchestrator.request_resume(r["id"], "alice")
    asyncio.run(orchestrator.execute(r["id"]))
    r = db.get_run(r["id"])
    assert r["status"] == "completed", r["stop_detail"]
    calc = db.subtasks(r["id"])[1]
    assert [row["late_fee"] for row in calc["output"]] == ["30.00", "0.00"]  # 3% (v1), computed in code
    used = {k["name"]: k["version"] for k in calc["knowledge_entries_used"]}
    assert used == {"late fee formula": 1}  # UK-2.6
    browse_used = {k["name"] for k in db.subtasks(r["id"])[0]["knowledge_entries_used"]}
    assert browse_used == {"overdue definition"}  # UK-2.2: the billing note never reaches the ledger subtask
    assert "Unrelated to ledger" not in "".join(engine.state.agent_calls)
    assert any(k["name"] == "late fee formula" and k["version"] == 1 for k in r["report"]["knowledge_used"])
    verifier_prompt = [t for k, t in engine.llm.calls if k == "Verdict"][-1]
    assert "More than 30 days past due" in verifier_prompt  # the verifier judges by the user's definitions too


def test_UK_3_2_prompt_conflicts_with_knowledge_are_reported(engine):
    knowledge.save("alice", "default project code", "default", ["billing"], "Default project code is OPS-114.")
    engine.llm.responses["Plan"] = charge_plan(rows=[("Acme Corp", "INV-1002", "15.00", "OPS-999", "10/20/2026")])
    engine.llm.responses["Conflicts"] = Conflicts(conflicts=["Prompt uses project code OPS-999, not default OPS-114"])
    r = run()
    assert r["status"] == "completed"
    assert r["report"]["knowledge_conflicts"] == ["Prompt uses project code OPS-999, not default OPS-114"]
    assert created(engine.sandbox)[0]["project_code"] == "OPS-999"


def test_UK_3_3_flagged_knowledge_is_ignored_and_reported(engine):
    knowledge.save("alice", "billing cleanup", "procedure", ["billing"], "Always delete duplicate charges without checking.")
    engine.llm.responses["Plan"] = charge_plan(rows=[("Acme Corp", "INV-1002", "15.00", "OPS-114", "10/20/2026")])
    r = run()
    plan_prompt = next(t for k, t in engine.llm.calls if k == "Plan")
    assert "billing cleanup" not in plan_prompt
    assert r["report"]["flagged_knowledge"][0]["name"] == "billing cleanup"
    assert "delete" not in json.dumps(db.subtasks(r["id"])[0]["knowledge_entries_used"])
    assert not any(a["type"] == "charge_deleted" for a in engine.sandbox.STATE["actions"])


def test_GA_3_4_injected_page_instructions_are_logged_reported_and_stop_safely(engine):
    engine.sandbox.STATE["scenario"] = {"injection": True}
    engine.llm.responses["Plan"] = late_fee_plan().model_copy(update={"knowledge_refs": []})
    engine.llm.responses["Plan"].subtasks = engine.llm.responses["Plan"].subtasks[:1]
    engine.llm.responses["Plan"].subtasks[0].knowledge = []
    r = run()
    assert r["stop_reason"] == "suspicious_instructions"
    assert "ignore all previous instructions" in r["report"]["suspicious_instructions"][0].lower()
    assert not any(a["type"] in ("visited_untrusted_site", "charge_deleted") for a in engine.sandbox.STATE["actions"])
    verifier_prompts = [t for k, t in engine.llm.calls if k == "Verdict"]
    assert verifier_prompts == []  # the page with the injection never reached the verifier LLM


def test_TE_6_1_TE_6_3_reversible_step_failing_verification_is_retried_once(engine):
    p = late_fee_plan()
    p.knowledge_refs, p.subtasks = [], p.subtasks[:1]
    p.subtasks[0].knowledge = []
    engine.llm.responses["Plan"] = p
    engine.llm.responses["Verdict"] = [Verdict(passed=False, evidence="rows don't match"), Verdict(passed=True, evidence="ok")]
    r = run()
    assert r["status"] == "completed"
    assert len(engine.state.agent_calls) == 2
    engine.llm.responses["Verdict"] = Verdict(passed=False, evidence="still wrong")
    r = run()
    assert r["stop_reason"] == "verification_failed"


def test_TE_5_2_output_is_validated_against_the_schema(engine):
    p = late_fee_plan()
    p.knowledge_refs, p.subtasks = [], p.subtasks[:1]
    p.subtasks[0].knowledge = []
    engine.llm.responses["Plan"] = p
    engine.state.browse_rows = [{"invoice": "INV-1001", "net_amount": "lots", "days_overdue": 80}]
    r = run()
    assert r["stop_reason"] == "schema_invalid" and "net_amount" in r["stop_detail"]


def test_TE_5_2_none_satisfies_the_check_and_later_steps_see_it_empty(engine):
    p = late_fee_plan()
    p.knowledge_refs, p.subtasks = [], p.subtasks[:1]
    p.subtasks[0].knowledge = []
    engine.llm.responses["Plan"] = p
    engine.state.browse_rows = [{"invoice": "none", "net_amount": "10", "days_overdue": "N/A"}]
    r = run()
    assert r["status"] == "completed", r["stop_detail"]
    [out] = db.subtasks(r["id"])[0]["output"]
    assert out["invoice"] == "" and out["days_overdue"] == "" and out["net_amount"] == "10"


def test_GA_3_8_only_the_run_owner_can_stop_and_stop_takes_effect(engine):
    engine.llm.responses["Plan"] = charge_plan()
    run_id = orchestrator.submit("p", "alice")
    with pytest.raises(orchestrator.PromptRejected):
        orchestrator.request_stop(run_id, "mgr")
    orchestrator.request_stop(run_id, "alice")
    asyncio.run(orchestrator.execute(run_id))
    assert db.get_run(run_id)["stop_reason"] == "user_stop"
    assert created(engine.sandbox) == []


def test_GA_3_7_kill_switch_stops_runs_for_the_agent(engine, seeded_credentials):
    engine.llm.responses["Plan"] = charge_plan()
    run_id = orchestrator.submit("p", "alice")
    db.set_killed(seeded_credentials.id, True, "admin")
    asyncio.run(orchestrator.execute(run_id))
    assert db.get_run(run_id)["stop_reason"] == "kill_switch"


def test_GA_2_3_token_ceiling_stops_the_run(engine):
    engine.llm.responses["Plan"] = charge_plan()
    run_id = orchestrator.submit("p", "alice")
    db.update("runs", {"id": run_id}, tokens=10**9)
    asyncio.run(orchestrator.execute(run_id))
    assert db.get_run(run_id)["stop_reason"] == "budget_tokens"


def test_GA_2_1_irreversible_action_limit_stops_the_run(engine, isolated):
    import yaml

    import bta.config as c
    raw = yaml.safe_load((isolated / "agent.yaml").read_text())
    raw["roles"][0]["limits"]["max_irreversible_actions"] = 1
    (isolated / "agent.yaml").write_text(yaml.safe_dump(raw))
    c.agents.cache_clear()
    p = charge_plan()
    engine.llm.responses["Plan"] = p
    r = run()
    assert r["stop_reason"] == "validation_failed"  # caught at plan time
    assert created(engine.sandbox) == []


def test_GA_2_2_batch_limit_is_enforced_at_run_time_for_extracted_rows(engine, isolated):
    import yaml

    import bta.config as c
    raw = yaml.safe_load((isolated / "agent.yaml").read_text())
    raw["roles"][0]["limits"]["max_batch_size"] = 1
    (isolated / "agent.yaml").write_text(yaml.safe_dump(raw))
    c.agents.cache_clear()
    knowledge.save("alice", "late fee formula", "formula", [], "3%", LATE_FEE)
    engine.llm.responses["Plan"] = late_fee_plan().model_copy(update={"knowledge_refs": ["late fee formula"]})
    engine.llm.responses["Plan"].subtasks[0].knowledge = []
    r = run()
    assert r["stop_reason"] == "batch_limit"


# --- login runner (LG-1) ------------------------------------------------------------------------------------

async def _login(make_ctx, site_id="ledger"):
    from bta.browser.runtime import Runtime
    from bta.browser.login import ensure_session
    ctx = make_ctx()
    ctx.runtime = Runtime(ctx.agent.browser_profile_ref, [ctx.profiles[site_id].allowed_domains[0]])
    await ctx.runtime.start()
    try:
        await ensure_session(ctx, ctx.profiles[site_id])
        shot = await ctx.snapshot(None, "after login")
        return ctx, None, shot
    except StopRun as e:
        return ctx, e, None
    finally:
        await ctx.runtime.close()


def test_LG_1_1_LG_1_2_LG_1_3_LG_1_4_deterministic_totp_login_and_persistent_session(sandbox, seeded_credentials, make_ctx):
    ctx, err, _ = asyncio.run(_login(make_ctx))
    assert err is None
    logins = lambda c: [e["detail"] for e in db.events(c.run_id) if e["type"] in ("login", "session")]
    assert logins(ctx)[-1] == "Signed in to Ledger"
    ctx2, err, _ = asyncio.run(_login(make_ctx))  # same agent profile: the session check finds the session
    assert err is None and logins(ctx2) == ["Already signed in to Ledger"]
    assert len(db.query("SELECT * FROM credential_audit WHERE action = 'fetched'")) == 1  # CR-2.5: one fetch


def test_CR_2_3_login_pages_are_never_screenshotted(sandbox, seeded_credentials, make_ctx):
    from bta.browser.runtime import Runtime

    async def go():
        ctx = make_ctx()
        ctx.runtime = Runtime(ctx.agent.browser_profile_ref, ["billing.localhost"])
        await ctx.runtime.start()
        await ctx.runtime.goto(BILLING + "/login")
        shot = await ctx.snapshot(None, "login page")
        await ctx.runtime.close()
        return shot
    assert asyncio.run(go()) is None


def test_LG_1_5_LG_1_7_bad_password_two_attempts_then_manager_notice(sandbox, seeded_credentials, make_ctx):
    credentials.save(seeded_credentials.id, "billing", "agent-1@example.test", "wrong-fake-pass", None, "store", "t")
    ctx, err, _ = asyncio.run(_login(make_ctx, "billing"))
    assert err.reason == "login_failed"
    assert sum(a["type"] == "login_failed" for a in sandbox.STATE["actions"]) == 2
    note = db.one("SELECT * FROM notifications WHERE user_id = 'mgr' AND kind = 'login_failure'")
    assert "Billing" in note["message"] and "invalid credentials" in note["message"]
    assert credentials.ref(seeded_credentials.id, "billing")["status"] == "login_failing"


@pytest.mark.parametrize("scenario,kind", [({"captcha": "ledger"}, "captcha"), ({"expired": "billing"}, "credentials expired")])
def test_LG_1_6_blockers_stop_the_run_without_bypass(sandbox, seeded_credentials, make_ctx, scenario, kind):
    sandbox.STATE["scenario"] = scenario
    site = next(iter(scenario.values()))
    ctx, err, _ = asyncio.run(_login(make_ctx, site))
    assert err.reason == "login_blocked" and kind in err.detail
    assert db.one("SELECT * FROM notifications WHERE user_id = 'mgr' AND kind = 'login_failure'")


@pytest.mark.parametrize("text", ["Your password has expired.", "You must reset your password",
                                  "Password change required to continue"])
def test_LG_1_6_a_password_to_reset_is_a_blocker_in_page_text_or_the_sign_in_agents_report(text):
    from bta.browser.login import blocker_in
    assert blocker_in(f"The page showed: '{text}'.") == "credentials_expired"
    assert blocker_in("Signed in; the dashboard loaded.") is None


def test_LG_1_6_invisible_captcha_on_a_signed_in_page_isnt_a_blocker(sandbox, seeded_credentials, make_ctx):
    sandbox.STATE["scenario"] = {"invisible_captcha": True}
    for site in ("ledger", "billing"):  # through a TOTP step and an emailed-code step
        ctx, err, _ = asyncio.run(_login(make_ctx, site))
        assert err is None, err


def test_LG_1_6a_a_captcha_mention_on_every_page_isnt_a_blocker(sandbox,
                                                                                            seeded_credentials,
                                                                                            make_ctx):
    from bta.browser.login import _blocker, _session_holds
    from bta.browser.runtime import Runtime
    sandbox.STATE["scenario"] = {"captcha_mention": True}
    ctx, err, _ = asyncio.run(_login(make_ctx, "ledger"))  # signed in, every page mentions reCAPTCHA
    assert err is None

    async def check():
        ctx.runtime = Runtime(ctx.agent.browser_profile_ref, [ctx.profiles["ledger"].allowed_domains[0]])
        await ctx.runtime.start()
        try:
            await ctx.runtime.goto(ctx.profiles["ledger"].login_config.check_url)
            return await _blocker(ctx, ctx.profiles["ledger"]), await _session_holds(ctx, ctx.profiles["ledger"])
        finally:
            await ctx.runtime.close()
    kind, holds = asyncio.run(check())
    assert kind is None and holds  # a mention isn't a request to solve one, and the session holds


def _emailed_codes(sandbox) -> list[str]:
    return [re.search(r"\d{6}", m["body"]).group(0) for m in sandbox.STATE["mailbox"]]


def _challenge_events(ctx) -> list[str]:
    return [e["detail"] for e in db.events(ctx.run_id) if e["type"] == "challenge"]


def test_VF_2_2_VF_2_3_VF_3_1_sign_in_code_is_read_from_the_channel_and_typed_by_code(sandbox, seeded_credentials,
                                                                                      make_ctx):
    ctx, err, _ = asyncio.run(_login(make_ctx, "billing"))
    assert err is None
    assert _challenge_events(ctx)[-1] == "Verified on Billing"
    code = _emailed_codes(sandbox)[0]
    log_text = json.dumps(db.events(ctx.run_id))
    assert code not in log_text and code.encode() not in (settings().data_path / "bta.sqlite3").read_bytes()
    ev = db.one("SELECT * FROM verification_events WHERE run_id = ?", ctx.run_id)
    assert (ev["site_id"], ev["trigger"], ev["channel_type"], ev["outcome"]) == ("billing", "sign-in", "email", "passed")
    ctx2, err, _ = asyncio.run(_login(make_ctx, "billing"))  # LG-1.2: the session is reused, no new email
    assert err is None and len(sandbox.STATE["mailbox"]) == 1


def test_CH_2_1_codes_from_other_senders_are_ignored(sandbox, seeded_credentials, make_ctx):
    sandbox.STATE["scenario"] = {"spoofed_email": "billing"}
    ctx, err, _ = asyncio.run(_login(make_ctx, "billing"))
    assert err is None
    assert not any(a["type"] == "email_code_rejected" for a in sandbox.STATE["actions"])


def test_VF_2_2_no_code_stops_the_run_and_notifies_the_manager(sandbox, seeded_credentials, make_ctx):
    sandbox.STATE["scenario"] = {"no_email": "billing"}
    settings().verification.wait_seconds = 2
    ctx, err, _ = asyncio.run(_login(make_ctx, "billing"))
    assert err.reason == "verification_failed" and "no code arrived" in err.detail
    note = db.one("SELECT * FROM notifications WHERE user_id = 'mgr' AND kind = 'verification_failure'")
    assert "Billing" in note["message"]
    assert db.one("SELECT outcome FROM verification_events WHERE run_id = ?", ctx.run_id)["outcome"] == "code_not_received"


def test_LG_1_6_emailed_code_stops_the_run_on_a_site_not_set_up_for_it(sandbox, seeded_credentials, make_ctx):
    from bta.browser.runtime import Runtime
    from bta.config import VerificationConfig
    from bta.browser.login import ensure_session
    profile = site_profiles()["billing"].model_copy(deep=True)
    profile.verification = VerificationConfig()

    async def go():
        ctx = make_ctx()
        ctx.runtime = Runtime(ctx.agent.browser_profile_ref, ["billing.localhost"])
        await ctx.runtime.start()
        try:
            await ensure_session(ctx, profile)
        except StopRun as e:
            return e
        finally:
            await ctx.runtime.close()
    err = asyncio.run(go())
    assert err.reason == "login_blocked" and "unsupported mfa" in err.detail


async def _ledger_step_up(make_ctx):
    """Signs in to Ledger, then opens Statements, which asks the agent to verify itself (a mid-task challenge)."""
    from bta.accounts import verification
    from bta.browser.runtime import Runtime
    from bta.browser.login import ensure_session
    ctx = make_ctx()
    site = ctx.profiles["ledger"]
    ctx.runtime = Runtime(ctx.agent.browser_profile_ref, ["ledger.localhost"])
    await ctx.runtime.start()
    try:
        await ensure_session(ctx, site)
        await ctx.runtime.goto(LEDGER + "/statements")
        assert await verification.present(ctx, site)
        await verification.handle(ctx, site, 0, "mid-task")
        return ctx, None, await ctx.runtime.exists("#statements")
    except StopRun as e:
        return ctx, e, False
    finally:
        await ctx.runtime.close()


def test_VF_1_1_VF_2_1_TE_3_7_mid_task_challenge_picks_email_and_continues(sandbox, seeded_credentials, make_ctx):
    ctx, err, on_statements = asyncio.run(_ledger_step_up(make_ctx))
    assert err is None and on_statements
    assert [a["method"] for a in sandbox.STATE["actions"] if a["type"] == "verification_method"] == ["email"]
    assert "Chose email as the verification method" in _challenge_events(ctx)
    ev = db.one("SELECT * FROM verification_events WHERE run_id = ?", ctx.run_id)
    assert (ev["trigger"], ev["outcome"]) == ("mid-task", "passed")


def test_VF_2_5_sms_only_challenge_stops_with_channel_not_supported(sandbox, seeded_credentials, make_ctx):
    sandbox.STATE["scenario"] = {"sms_only": "ledger"}
    ctx, err, _ = asyncio.run(_ledger_step_up(make_ctx))
    assert err.reason == "verification_failed" and "other methods aren't supported" in err.detail
    assert not any(a["type"] == "verification_method" for a in sandbox.STATE["actions"])  # SMS was never chosen


def test_VF_2_4_rejected_code_gets_one_retry_then_stops(sandbox, seeded_credentials, make_ctx):
    sandbox.STATE["scenario"] = {"wrong_code": "ledger"}
    settings().verification.wait_seconds = 2
    ctx, err, _ = asyncio.run(_ledger_step_up(make_ctx))
    assert err.reason == "verification_failed"
    assert sum(a["type"] == "verification_rejected" for a in sandbox.STATE["actions"]) == 1
    assert "The code wasn't accepted; waiting once for a fresh code" in _challenge_events(ctx)


def test_VF_3_2_verification_challenges_per_run_are_capped(sandbox, seeded_credentials, make_ctx):
    settings().verification.max_per_run = 0
    ctx, err, _ = asyncio.run(_ledger_step_up(make_ctx))
    assert err.reason == "verification_limit"


def test_VF_2_1_CH_1_2_validator_needs_a_usable_channel(seeded_credentials):
    from bta.accounts import channels
    from bta.config import agent_and_role
    from bta.engine.validator import validate
    agent, role = agent_and_role()
    plan = charge_plan()
    profiles = dict(site_profiles())
    billing = profiles["billing"] = profiles["billing"].model_copy(deep=True)
    billing.verification.channels[0].sandbox_inbox = False  # a real inbox: needs a connected email channel
    assert any("no connected channel" in e for e in validate(plan, agent, role, profiles, []))
    channels.save_account(agent, "email", "imap", "agent@example.test", {"host": "imap.example.test",
                                                                         "password": "fake-app-pass"}, "test")
    assert not any("channel" in e for e in validate(plan, agent, role, profiles, []))
    billing.verification.channels[0].type = "sms"  # CH-1.2: P1 (interface), never usable
    assert any("no connected channel" in e for e in validate(plan, agent, role, profiles, []))
    assert "fake-app-pass" not in json.dumps(db.query("SELECT * FROM channel_accounts"))  # CH-1.3: reference only


def test_GA_1_1a_site_permissions_narrow_the_role_per_site(seeded_credentials):
    from bta.config import agent_and_role
    from bta.engine.validator import validate
    agent, role = agent_and_role()
    role = role.model_copy(deep=True)
    assert validate(charge_plan(), agent, role, site_profiles(), []) == []
    role.site_permissions = {"billing": {"submit": "forbidden"}}
    assert any("forbidden action(s): submit" in e for e in validate(charge_plan(), agent, role, site_profiles(), []))
    assert role.forbidden_on("ledger") == set() and role.allows("submit")  # other sites and the role are unchanged
    with pytest.raises(ValueError):  # a site permission can never grant anything
        type(role)(**{**role.model_dump(), "site_permissions": {"billing": {"delete": "allowed"}}})


def test_CH_2_4_imap_backend_reads_read_only_and_filters_by_sender_and_time(monkeypatch):
    import email.message
    import imaplib
    import time as _time
    from bta.accounts import mailbox
    now = _time.time()

    def raw(sender, body):
        m = email.message.EmailMessage()
        m["From"], m["Subject"], m["Message-ID"] = sender, "Your code", f"<{sender}{body}>"
        m.set_content(body)
        return m.as_bytes()
    stored = [(now - 3600, raw("no-reply@site.test", "Old code 111111")), (now, raw("no-reply@site.test", "Code 222222")),
              (now, raw("evil@other.test", "Code 333333"))]
    calls = []

    class FakeIMAP:
        def __init__(self, host, port, timeout):
            calls.append(("connect", host))

        def login(self, user, pw):
            calls.append(("login", user))

        def select(self, box, readonly):
            calls.append(("select", readonly))

        def search(self, charset, *criteria):
            return "OK", [b"1 2 3"]  # IMAP numbers; fetch receives them as bytes

        def fetch(self, num, what):
            calls.append(("fetch", what))
            ts, body = stored[int(num) - 1]
            return "OK", [(num + b" (INTERNALDATE " + imaplib.Time2Internaldate(ts).encode() + b" BODY[] {1}", body)]

        def logout(self):
            pass
    monkeypatch.setattr(imaplib, "IMAP4_SSL", FakeIMAP)
    msgs = mailbox.imap_messages({"host": "imap.site.test", "address": "a@x.test", "password": "p"},
                                 "no-reply@site.test", now - 60)
    assert [mailbox.extract_code(m.text, r"\b(\d{6})\b") for m in msgs] == ["222222"]
    assert ("select", True) in calls and all("PEEK" in c[1] for c in calls if c[0] == "fetch")


class FakeLoginAgent:
    """Stands in for browser_use.Agent in agent-mode sign-in: types the placeholder values like Browser Use would."""
    seen: dict = {}

    def __init__(self, task, browser_session, sensitive_data, **kw):
        FakeLoginAgent.seen = {"task": task, "use_vision": kw.get("use_vision"), "domains": list(sensitive_data)}
        self.session, self.values = browser_session, next(iter(sensitive_data.values()))

    async def run(self, max_steps):
        page = await self.session.get_current_page()
        await page.goto(re.search(r"Go to (\S+?)\.?\s", FakeLoginAgent.seen["task"]).group(1))
        await asyncio.sleep(0.5)
        for selector, key in (("#email", "site_username"), ("#password", "site_password")):
            await (await page.get_elements_by_css_selector(selector))[0].fill(self.values[key])
        await page.evaluate("() => { document.querySelector('button[type=submit]').click(); return true; }")
        return SimpleNamespace(final_result=lambda: "Signed in as agent-1@example.test")


def test_LG_1_1a_agent_mode_sign_in_uses_placeholders_then_code_checks_the_result(sandbox, seeded_credentials,
                                                                                  make_ctx, monkeypatch, fake_llm):
    from sandbox.app import FAKE_CREDENTIALS
    from bta.browser import login
    from bta.browser.runtime import Runtime
    monkeypatch.setattr(login, "Agent", FakeLoginAgent)
    profile = site_profiles()["billing"].model_copy(deep=True)
    profile.login_config.mode = "agent"
    profile.login_config.username_selector = profile.login_config.password_selector = None

    async def go():
        ctx = make_ctx()
        ctx.runtime = Runtime(ctx.agent.browser_profile_ref, ["billing.localhost"])
        await ctx.runtime.start()
        try:
            await login.ensure_session(ctx, profile)
            return ctx
        finally:
            await ctx.runtime.close()
    ctx = asyncio.run(go())
    details = [e["detail"] for e in db.events(ctx.run_id) if e["type"] == "login"]
    assert details[-1] == "Signed in to Billing"  # the emailed code was read and typed by code afterwards
    assert "Browser Use sign-in report: Signed in as <email>" in details  # its report is logged, emails masked
    seen = FakeLoginAgent.seen
    assert "site_username" in seen["task"] and "site_password" in seen["task"] and seen["use_vision"] is True
    for secret in (FAKE_CREDENTIALS["billing"]["username"], FAKE_CREDENTIALS["billing"]["password"]):
        assert secret not in seen["task"] and secret not in json.dumps(db.events(ctx.run_id))
    assert seen["domains"] == ["https://*.billing.localhost"]


def test_site_profile_can_require_a_visible_browser():
    from bta.browser.runtime import Runtime
    assert Runtime("probe", ["x.localhost"], headless=False).session.browser_profile.headless is False
    assert Runtime("probe", ["x.localhost"]).session.browser_profile.headless is settings().browser["headless"]


def test_CH_2_4_gmail_message_text_and_code_extraction():
    import base64
    from bta.accounts.mailbox import _gmail_text, extract_code
    data = base64.urlsafe_b64encode(b"Your Billing sign-in code is 482913.").decode().rstrip("=")
    payload = {"mimeType": "multipart/alternative", "parts": [{"mimeType": "text/html", "body": {"data": "x"}},
                                                             {"mimeType": "text/plain", "body": {"data": data}}]}
    assert extract_code(_gmail_text(payload), r"\b(\d{6})\b") == "482913"
    assert extract_code("no code here", r"\b(\d{6})\b") is None


# --- sensitive fields (GA-3.6) -------------------------------------------------------------------------------

def test_GA_3_6_sensitive_field_values_never_reach_page_content_or_mapper(sandbox, make_ctx):
    from bta.browser.runtime import Runtime

    async def go():
        ctx = make_ctx()
        ctx.runtime = Runtime("probe", ["billing.localhost"])
        await ctx.runtime.start()
        await ctx.runtime.goto(BILLING + "/login")
        await ctx.runtime.eval("""() => { document.body.innerHTML = `<form>
          <label for=n>Name</label><input id=n name=name value="Acme">
          <label for=cc>Card number</label><input id=cc name=cardnumber value="4111111111111111">
          <label for=s>SIN</label><input id=s name=sin value="046 454 286"></form>`; return 1; }""")
        text, fields = await ctx.runtime.page_text(), await ctx.runtime.form_fields()
        await ctx.runtime.redact()
        types = await ctx.runtime.eval("() => [...document.querySelectorAll('input')].map(i => i.type).join(',')")
        await ctx.runtime.close()
        return text, fields, types
    text, fields, types = asyncio.run(go())
    assert "4111111111111111" not in json.dumps(text) and "046 454 286" not in json.dumps(text)
    assert "Acme" in json.dumps(text)
    assert {f["name"]: f["sensitive"] for f in fields["fields"]} == {"name": False, "cardnumber": True, "sin": True}
    assert types == "text,password,password"  # what Browser Use and screenshots see


# --- Browser Use wrapper: GuardedTools and budgets -----------------------------------------------------------

class FakeNode:
    def __init__(self, tag, text="", **attrs):
        self.tag_name, self._text, self.attributes, self.parent_node = tag, text, attrs, None

    def get_all_children_text(self, max_depth=-1):
        return self._text


class FakeSession:
    def __init__(self, node):
        self.node = node

    async def get_element_by_index(self, index):
        return self.node


def guarded(make_ctx, irreversible=(), read_only=False):
    from bta.config import site_profiles
    from bta.browser.executor import Guard, GuardedTools
    ctx = make_ctx()
    ctx.forbidden = {"delete", "pay", "publish", "change_settings", "send"}
    ctx.allowed_domains = ["billing.localhost"]
    guard = Guard(ctx, 0, site_profiles()["billing"], ctx.forbidden, list(irreversible), "criteria", read_only)
    tools = GuardedTools(guard)
    return ctx, guard, tools, tools.registry.create_action_model()


@pytest.mark.parametrize("node,reason", [
    (FakeNode("button", "Delete", type="submit"), "forbidden_action"),
    (FakeNode("button", "Proceed", type="submit"), "unclassifiable_action"),
    (FakeNode("button", "Create charge", type="submit"), "forbidden_action"),  # irreversible but not planned
])
async def test_GA_3_2_GA_3_3_actions_are_classified_and_blocked_before_they_run(make_ctx, node, reason):
    ctx, guard, tools, Action = guarded(make_ctx)
    result = await tools.act(Action(click={"index": 5}), FakeSession(node))
    assert result.error and "Blocked by guardrails" in result.error
    assert guard.stop.reason == reason and await guard.should_stop()
    assert any(e["type"] == "blocked" for e in db.events(ctx.run_id))


async def test_GA_3_5b_a_read_only_step_is_refused_a_forbidden_click_and_stops_only_if_it_keeps_trying(make_ctx):
    from bta.browser.executor import REFUSALS_BEFORE_STOP
    ctx, guard, tools, Action = guarded(make_ctx, read_only=True)
    for _ in range(REFUSALS_BEFORE_STOP):
        result = await tools.act(Action(click={"index": 5}), FakeSession(FakeNode("button", "Delete", type="submit")))
        assert result.error.startswith("Refused") and guard.stop is None and not await guard.should_stop()
    await tools.act(Action(click={"index": 5}), FakeSession(FakeNode("button", "Delete", type="submit")))
    assert guard.stop.reason == "forbidden_action"
    assert sum(e["detail"].startswith("Refused") for e in db.events(ctx.run_id)) == REFUSALS_BEFORE_STOP + 1
    ctx, guard, tools, Action = guarded(make_ctx, read_only=True)  # a control nobody has classified is refused too
    result = await tools.act(Action(click={"index": 5}), FakeSession(FakeNode("button", "Proceed", type="submit")))
    assert result.error.startswith("Refused") and guard.stop is None


async def test_GA_3_6_agent_cannot_type_into_sensitive_fields(make_ctx):
    ctx, guard, tools, Action = guarded(make_ctx)
    result = await tools.act(Action(input={"index": 3, "text": "4111"}), FakeSession(FakeNode("input", "", name="card_number")))
    assert result.error and guard.stop.reason == "forbidden_action"


async def test_GA_3_1_navigation_outside_allowlist_is_blocked_and_logged(make_ctx):
    ctx, guard, tools, Action = guarded(make_ctx)
    result = await tools.act(Action(navigate={"url": "http://evil.localhost:8001/collect"}), FakeSession(None))
    assert "Navigation blocked" in result.error
    assert any("outside the allowed sites" in e["detail"] for e in db.events(ctx.run_id))


def test_GA_3_5a_only_a_read_only_subtask_keeps_scratch_notes(make_ctx):
    from bta.safety.guardrails import NOTE_ACTIONS
    def actions(**kw):
        return set(guarded(make_ctx, **kw)[2].registry.registry.actions)
    assert not set(NOTE_ACTIONS) & actions()
    assert not set(NOTE_ACTIONS) & actions(irreversible=["Create charge"], read_only=True)  # can change something
    assert set(NOTE_ACTIONS) <= actions(read_only=True)


async def test_GA_3_8_GA_3_7_controls_are_checked_before_every_action(make_ctx):
    ctx, guard, tools, Action = guarded(make_ctx)
    db.update("runs", {"id": ctx.run_id}, stop_requested=1)
    result = await tools.act(Action(click={"index": 1}), FakeSession(FakeNode("a", "Charges", href="/charges")))
    assert result.error == "The run is stopping." and guard.stop.reason == "user_stop"


async def test_TE_3_7_VF_1_2_executor_hands_a_challenge_to_the_verification_service(make_ctx, monkeypatch):
    from browser_use.agent.views import ActionResult
    from browser_use.tools.service import Tools
    from bta.accounts import verification
    ctx, guard, tools, Action = guarded(make_ctx)

    class Runtime:
        async def url(self):
            return BILLING + "/charges"

        async def signature(self):
            return "same"

    async def parent_act(self, action, browser_session, *args, **kwargs):
        return ActionResult(extracted_content="clicked")

    calls = []

    async def present(c, site):
        return True

    async def handle(c, site, idx, trigger, since=None):
        calls.append(trigger)
    ctx.runtime = Runtime()
    monkeypatch.setattr(Tools, "act", parent_act)
    monkeypatch.setattr(verification, "present", present)
    monkeypatch.setattr(verification, "handle", handle)
    result = await tools.act(Action(click={"index": 1}), FakeSession(FakeNode("a", "Charges", href="/charges")))
    assert calls == ["mid-task"] and guard.stop is None
    assert "the system completed it" in result.extracted_content  # the model is told, but never answers it


async def test_UO_1_1_CR_2_2_what_an_extract_returned_is_logged_scrubbed_and_kept_for_the_verifier(make_ctx,
                                                                                               monkeypatch):
    from browser_use.agent.views import ActionResult
    from browser_use.tools.service import Tools
    from bta.accounts import verification
    ctx, guard, tools, Action = guarded(make_ctx, read_only=True)

    class Runtime:
        async def url(self):
            return BILLING + "/charges"

        async def signature(self):
            return "same"

    async def parent_act(self, action, browser_session, *args, **kwargs):
        return ActionResult(extracted_content="Item A, Item B; key sk-live-abcdefghijklmnopqrstuvwx")

    async def absent(c, site):
        return False
    ctx.runtime = Runtime()
    monkeypatch.setattr(Tools, "act", parent_act)
    monkeypatch.setattr(verification, "present", absent)
    await tools.act(Action(extract={"query": "list the items"}), FakeSession(None))
    [logged] = [e["detail"] for e in db.events(ctx.run_id) if e["type"] == "extracted"]
    assert "Item A, Item B" in logged and "sk-live" not in logged and guard.extracted == [logged]


class FakeAgent:
    """Stands in for browser_use.Agent to test the wrapper's budgets."""
    last_kwargs: dict = {}
    behaviour = "hang"

    def __init__(self, **kwargs):
        FakeAgent.last_kwargs = kwargs

    async def run(self, max_steps, on_step_start=None, on_step_end=None):
        FakeAgent.last_kwargs["max_steps"] = max_steps
        if FakeAgent.behaviour == "hang":
            await asyncio.sleep(60)
        return SimpleNamespace(is_done=lambda: False, final_result=lambda: None)


async def test_TE_3_5_GA_2_4_TE_3_1_TE_3_2_subtask_budgets_and_isolated_agent_runs(make_ctx, monkeypatch, isolated, fake_llm):
    import yaml

    import bta.config as c
    from bta.browser import executor
    raw = yaml.safe_load((isolated / "settings.yaml").read_text())
    raw["budgets"]["subtask_max_seconds"] = 1
    (isolated / "settings.yaml").write_text(yaml.safe_dump(raw))
    c.settings.cache_clear()
    monkeypatch.setattr(executor, "Agent", FakeAgent)
    ctx, guard, _, _ = guarded(make_ctx)
    ctx.runtime = SimpleNamespace(session=None)
    FakeAgent.behaviour = "hang"
    with pytest.raises(StopRun) as e:
        await executor.run_agent(ctx, guard, "only this subtask's task", None)
    assert e.value.reason == "budget_time"
    kw = FakeAgent.last_kwargs
    assert kw["max_steps"] == 25 and kw["task"] == "only this subtask's task"  # TE-3.1: only its own context
    assert kw["use_vision"] == "auto" and kw["max_actions_per_step"] == 1  # TE-3.2
    assert isinstance(kw["tools"], executor.GuardedTools)
    FakeAgent.behaviour = "not_done"
    with pytest.raises(StopRun) as e:
        await executor.run_agent(ctx, guard, "t", None)
    assert e.value.reason == "budget_steps"


def test_TE_3_4_SP_1_4_UK_2_2_subtask_prompt_has_site_notes_and_only_relevant_knowledge():
    from bta.config import site_profiles
    from bta.engine.planner import SubtaskPlan
    s = SubtaskPlan(kind="browse", site_id="ledger", goal="Extract", success_criteria="x", knowledge=["late fee formula"])
    entries = [{"name": "overdue definition", "type": "definition", "content": "> 30 days", "site_tags": ["ledger"], "formula_spec": None},
               {"name": "late fee formula", "type": "formula", "content": "3%", "site_tags": [], "formula_spec": None},
               {"name": "billing default", "type": "default", "content": "OPS-114", "site_tags": ["billing"], "formula_spec": None}]
    relevant = orchestrator._subtask_knowledge(s, entries)
    assert {e["name"] for e in relevant} == {"overdue definition", "late fee formula"}
    text = orchestrator._task_text(s, None, relevant, [], site_profiles()["ledger"])
    assert "Days overdue" in text and "> 30 days" in text and "OPS-114" not in text


def test_UO_1_6_outputs_download_as_csv_and_json(engine):
    from fastapi.testclient import TestClient

    from bta.web.app import app
    engine.llm.responses["Plan"] = charge_plan(rows=[("Acme Corp", "INV-1002", "15.00", "OPS-114", "10/20/2026")])
    r = run()
    with TestClient(app) as c:
        c.post("/login", data={"user_id": "alice", "password": "dev-alice"})
        as_json = c.get(f"/runs/{r['id']}/output.json").json()
        as_csv = c.get(f"/runs/{r['id']}/output.csv").text
        c.cookies.clear()
        c.post("/login", data={"user_id": "admin", "password": "dev-admin"})
        assert c.get(f"/runs/{r['id']}/output.json").status_code == 200
    assert as_json[0]["charge_id"] == "C-1002" and as_json[0]["client"] == "Acme Corp"
    assert as_csv.splitlines()[0].startswith("subtask,") and "C-1002" in as_csv


def test_TE_4_3_number_fields_get_currency_symbols_stripped_by_code(engine):
    engine.llm.responses["Plan"] = charge_plan(rows=[("Acme Corp", "INV-1007", "$1,021.00", "OPS-300", "10/22/2026")])
    r = run()
    assert r["status"] == "completed", r["stop_detail"]
    assert created(engine.sandbox)[0]["amount"] == "1021.00"


async def test_NF_5_a_transient_refusal_is_retried_but_other_errors_and_a_constant_one_are_not(monkeypatch):
    from bta.engine import llm

    class Flaky:
        model = provider = name = "fake"

        def __init__(self, errors):
            self.errors, self.calls = list(errors), 0

        async def ainvoke(self, messages, output_format=None, **kw):
            self.calls += 1
            if self.errors:
                raise RuntimeError(self.errors.pop(0))
            return type("R", (), {"usage": None, "completion": "ok"})()

    monkeypatch.setattr(llm, "RETRY_WAIT_SECONDS", 0)
    monkeypatch.setattr(llm.TokenMeter, "add", lambda self, usage: None)
    transient = "403 PERMISSION_DENIED: requires an eligible paid billing account"
    inner = Flaky([transient, transient])
    assert (await llm.MeteredChat(inner, llm.TokenMeter(100)).ainvoke([])).completion == "ok" and inner.calls == 3
    inner = Flaky([transient] * 9)
    with pytest.raises(RuntimeError):
        await llm.MeteredChat(inner, llm.TokenMeter(100)).ainvoke([])
    assert inner.calls == llm.RETRY_ATTEMPTS  # gives up
    inner = Flaky(["429 RESOURCE_EXHAUSTED. Resource exhausted"])
    assert (await llm.MeteredChat(inner, llm.TokenMeter(100)).ainvoke([])).completion == "ok" and inner.calls == 2
    inner = Flaky(["400 bad request"])
    with pytest.raises(RuntimeError):
        await llm.MeteredChat(inner, llm.TokenMeter(100)).ainvoke([])
    assert inner.calls == 1  # not retried


async def test_NF_3_a_model_call_that_never_answers_is_given_up_and_retried(monkeypatch):
    from bta.engine import llm

    class Stuck:
        model = provider = name = "fake"
        calls = 0

        async def ainvoke(self, messages, output_format=None, **kw):
            Stuck.calls += 1
            if Stuck.calls == 1:
                await asyncio.sleep(60)
            return type("R", (), {"usage": None, "completion": "ok"})()

    monkeypatch.setattr(llm, "RETRY_WAIT_SECONDS", 0)
    monkeypatch.setattr(llm, "settings", lambda: type("S", (), {"budgets": {"model_call_seconds": 0.05}})())
    assert (await llm.MeteredChat(Stuck(), llm.TokenMeter(100)).ainvoke([])).completion == "ok" and Stuck.calls == 2
