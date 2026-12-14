"""The coordinator and its subagents: the type catalog, the checks on a brief, the working session knowledge, the
calculator, and the coordinator's loop with everything it was shown and decided kept. Values are opaque."""

import inspect
import json
import os
from pathlib import Path
import asyncio
from datetime import date

import pytest
import yaml

from bta import config, db
from bta.config import agent_and_role, site_profiles
from bta.coordinator import catalog, logview, loop, store, workers
from bta.coordinator.brief import Brief, Item, Named, WriteRow, check, precedent_errors


@pytest.fixture
def fake(monkeypatch):
    from bta.engine import llm
    from tests.conftest import FakeLLM
    f = FakeLLM()
    monkeypatch.setattr(llm, "_client_factory", lambda model: f)
    return f


def _setup():
    db.init()
    cat = catalog.load()
    agent, role = agent_and_role(cat.agent_id)
    return cat, role, site_profiles()


def _check(b: Brief, run_id="r1", pending=None, held=None, refs=None):
    cat, role, profiles = _setup()
    return check(b, cat, role, profiles, {}, run_id, pending or {}, held or set(), refs or set())


def _site(n=0):
    _, role, profiles = _setup()
    return [s for s in role.allowed_sites if s in profiles][n]


def test_CO_7_4_a_type_with_a_fourth_role_is_refused_when_config_loads():
    path = config.CONFIG_DIR / "coordinator.yaml"
    raw = yaml.safe_load(path.read_text())
    raw["types"]["site-reader"]["roles"] = ["web-reader", "web-searcher", "web-editor", "web-remover"]
    path.write_text(yaml.safe_dump(raw))
    with pytest.raises(catalog.CatalogError, match="at most 3 roles"):
        catalog.load()


def test_CO_7_the_catalog_has_ten_general_types_of_at_most_three_roles():
    cat = catalog.load()
    assert len(cat.types) == 10
    assert all(len(t.roles) <= 3 for t in cat.types.values())
    assert {t.kind for t in cat.types.values()} == {"research", "act", "compute"}


def test_CO_2_7_a_site_subagent_works_on_exactly_one_site():
    base = dict(ref="A", type="site-reader", goal="read x", done_when="x is read")
    assert _check(Brief(**base, site_id=_site())) == []
    assert any("exactly one site" in e for e in _check(Brief(**base, site_id=f"{_site()},{_site(1)}")))
    assert any("exactly one site" in e for e in _check(Brief(**base)))
    assert any("read scope" in e for e in _check(Brief(**base, site_id="nowhere")))


def test_CO_2_8_a_web_finder_names_no_site_and_never_signs_in():
    base = dict(ref="A", type="web-finder", goal="where is x", done_when="found")
    assert _check(Brief(**base)) == []
    assert any("doesn't work on a site" in e for e in _check(Brief(**base, site_id=_site())))
    assert any("never signs in" in e for e in _check(Brief(**base, login="someone")))


def test_CO_4_3_a_write_needs_one_of_the_coordinators_permissions_for_its_target_and_type():
    cat = catalog.load()
    p = next(p for p in cat.write_permissions if p.actions == ["submit"])
    row = [Named(name="k", value="v")]
    ok = Brief(ref="F", type="site-editor", goal="write x", done_when="x shows", site_id=p.target,
               write_permission=p.name, row=row, precedent_level="a record or lesson", precedent_from="record 1")
    assert _check(ok) == []
    assert any("isn't one" in e for e in _check(ok.model_copy(update={"write_permission": "anything"})))
    assert any("roles don't grant" in e for e in _check(ok.model_copy(update={"type": "site-remover"})))
    other = next(s for s in agent_and_role(cat.agent_id)[1].allowed_sites if s != p.target and s in site_profiles())
    assert any(f"is for {p.target}" in e for e in _check(ok.model_copy(update={"site_id": other})))
    assert any("one row" in e for e in _check(ok.model_copy(update={"row": []})))
    assert any("would go past it" in e for e in _check(ok, pending={p.name: p.per_run}))
    assert any("doesn't write" in e for e in _check(Brief(ref="A", type="site-reader", goal="g", done_when="d",
                                                          site_id=p.target, write_permission=p.name)))


def test_CO_4_7_a_write_follows_the_closest_past_item_and_fills_what_changes_from_this_items_facts():
    cat = catalog.load()
    p = next(p for p in cat.write_permissions if p.actions == ["submit"])
    run = db.create_run(agent_and_role(cat.agent_id)[0].id, "u", "t")
    for ref, kind, status in (("site-reader-1", "research", "done"), ("site-editor-1", "act", "done"),
                              ("site-reader-2", "research", "refused")):
        store.new_subagent(run, 1, ref, ref.rsplit("-", 1)[0], kind, {}, [])
        db.execute("UPDATE subagents SET status = ? WHERE run_id = ? AND ref = ?", status, run, ref)
    past = [Named(name="Note", value="K 01/02/26-03/04/26"), Named(name="Amount", value="10.00")]
    w = Brief(ref="F", type="site-editor", goal="write x", done_when="x shows", site_id=p.target,
              write_permission=p.name, row=[Named(name="note", value="K 05/06/26-07/08/26"),
                                            Named(name="amount", value="12.50")],
              precedent_level="same item", precedent=past, precedent_from="site-reader-1")
    assert _check(w, run_id=run) == []
    # where the past item came from is always said, and only a delete needs none
    assert any("precedent_level" in e for e in _check(w.model_copy(update={"precedent_level": ""}), run_id=run))
    assert any("precedent_from" in e for e in _check(w.model_copy(update={"precedent_from": ""}), run_id=run))
    rm = next(q for q in cat.write_permissions if q.actions == ["delete"])
    assert _check(Brief(ref="R", type="site-remover", goal="g", done_when="d", site_id=rm.target,
                        write_permission=rm.name, row=[Named(name="k", value="v")]), run_id=run) == []
    # a farther place only after a subagent of this run ended having looked closer
    far = w.model_copy(update={"precedent_level": "elsewhere"})
    assert any("closer_looked" in e for e in _check(far, run_id=run))
    for ref in ("site-editor-1", "site-reader-2", "nobody"):
        assert any(f"{ref} isn't one" in e for e in precedent_errors(far.model_copy(update={"closer_looked": [ref]}), run))
    assert precedent_errors(far.model_copy(update={"closer_looked": ["site-reader-1"]}), run) == []
    # the parts that change from item to item are filled from this item, never dropped or copied
    dropped = w.model_copy(update={"row": [Named(name="NOTE", value="K"), w.row[1]]})
    assert any("has none" in e for e in precedent_errors(dropped, run))
    copied = w.model_copy(update={"row": [Named(name="note", value=past[0].value), w.row[1]]})
    assert any("copied" in e for e in precedent_errors(copied, run))
    same_amount = w.model_copy(update={"row": [w.row[0], Named(name="amount", value="10.00")]})
    assert precedent_errors(same_amount, run) == []
    # a date before today is written only with a reason; a period inside a text isn't a date to check
    dated = w.model_copy(update={"row": w.row + [Named(name="d", value="2026-01-31")]})
    assert any("before today" in e for e in precedent_errors(dated, run, today=date(2026, 2, 1)))
    assert precedent_errors(dated, run, today=date(2026, 1, 31)) == []
    assert precedent_errors(dated.model_copy(update={"past_date_reason": "r"}), run, today=date(2026, 2, 1)) == []
    either_way = w.model_copy(update={"row": w.row + [Named(name="d", value="03/02/2026")]})
    assert precedent_errors(either_way, run, today=date(2026, 2, 15)) == []   # 2 March read one way round


def test_CO_6_2_a_brief_can_name_a_held_session_only_when_one_is_open():
    b = Brief(ref="A", type="site-reader", goal="g", done_when="d", site_id=_site(), use_held_session=True)
    assert any("no held session" in e for e in _check(b))
    assert _check(b, held={_site()}) == []


def test_CO_3_session_knowledge_keeps_every_change_and_one_copy_of_a_fact():
    db.init()
    a = store.add_fact("r1", "fact one", by="A", evidence="page 1")
    assert store.add_fact("r1", "fact one", by="B") == a
    assert store.set_status("r1", a, "confirmed", "coordinator", "seen twice") is None
    assert store.set_status("r1", a, "added", "coordinator") is not None
    store.set_status("r1", a, "superseded", "coordinator", "replaced")
    assert [c["change"] for c in store.changes("r1")] == ["added", "confirmed", "superseded"]
    assert store.facts("r1", include_superseded=False) == []


def test_CO_2_2_the_calculator_runs_by_code_once_per_item():
    db.init()

    class Co:
        class ctx:
            run_id = "r1"

            @staticmethod
            def emit(*a, **k):
                pass
    b = Brief(ref="E", type="calculator", goal="split", done_when="each share", expression="total / n",
              output_name="share", inputs=[Named(name="total", value="90")],
              items=[Item(label="one", inputs=[Named(name="n", value="3")]),
                     Item(label="two", inputs=[Named(name="n", value="4")])])
    sub = {"id": "s1", "seq": 1}
    db.execute("INSERT INTO subagents (id, run_id, seq) VALUES ('s1', 'r1', 1)")
    rep = workers.calculate(Co, sub, b)
    assert rep["status"] == "done"
    assert [f["fact"] for f in rep["findings"]] == ["one: share = 30.00", "two: share = 22.50"]
    assert [k["fact"] for k in store.facts("r1")] == ["one: share = 30.00", "two: share = 22.50"]


def _decision(**kw):
    base = dict(objective=loop.Objective(goal="obj", items="items", done_test="test",
                                         each_item=[loop.Requirement(what="w", source="industry's terms",
                                                                     ref="portal")]),
                assessment="a", decision="d", plan=[])
    return loop.Decision(**{**base, **kw})


def test_CO_5_the_coordinator_keeps_each_turn_each_brief_and_each_report(fake):
    db.init()
    calc = Brief(ref="E", type="calculator", goal="add", done_when="sum known", expression="a + b",
                 inputs=[Named(name="a", value="1"), Named(name="b", value="2")])
    bad = Brief(ref="X", type="site-reader", goal="g", done_when="d")
    fake.responses["Decision"] = [
        _decision(plan=[loop.PlanItem(id="1", text="add", status="working", subagent="E")],
                  knowledge=[loop.KnowledgeChange(action="add", fact="known fact", evidence="a record")],
                  launch=[calc, bad]),
        _decision(decision="finish", finish="done", answer="the sum is 3", sources=["E"],
                  plan=[loop.PlanItem(id="1", text="add", status="done", subagent="E")]),
    ]
    run_id = loop.submit("a task in plain words", "alice")
    rep = asyncio.run(loop.execute(run_id))
    assert rep["objective_met"] and rep["answer"] == "the sum is 3"
    turns = store.turns(run_id)
    assert len(turns) == 2 and "a task in plain words" in turns[0]["shown_user"]
    assert "coordinator of one run" in turns[0]["shown_system"]
    assert '"status": "done"' in turns[1]["shown_user"] and "refused" in turns[1]["shown_user"]  # reports shown
    subs = {s["ref"]: s for s in store.subagents(run_id)}  # named for their type, whatever the coordinator called them
    assert subs["calculator-1"]["status"] == "done" and subs["calculator-1"]["brief"]["expression"] == "a + b"
    assert subs["site-reader-1"]["status"] == "refused" and subs["site-reader-1"]["checks"]
    assert subs["calculator-1"]["report"]["called"] == "E"
    assert {k["fact"]: k["status"] for k in store.facts(run_id)} == {"known fact": "confirmed", "result = 3.00": "reported"}
    assert len(store.plan_versions(run_id)) == 2
    log = logview.text(run_id)
    for part in ("COORDINATOR TURN 1", "SHOWN (user message)", "SUBAGENT calculator-1", "BRIEF", "CODE CHECKS", "REPORT"):
        assert part in log
    assert "<details" in logview.page(run_id)


def test_CO_1_the_first_turns_objective_is_kept_with_what_each_item_ends_with_and_shown_to_later_turns_and_checker(fake):
    db.init()
    first = loop.Objective(goal="obj", items="the rows of one period", done_test="every row has both labels",
                           each_item=[loop.Requirement(what="label A", source="request", ref="A Task"),
                                      loop.Requirement(what="label B at its most detailed level",
                                                       source="industry's terms", ref="portal")],
                           not_included=[loop.Exclusion(what="rows of other periods: the request names one",
                                                        source="request", ref="a task")])
    later = first.model_copy(update={"goal": "a narrower objective"})
    fake.responses["Decision"] = [_decision(objective=first),
                                  _decision(objective=later, finish="done", answer="done", sources=["s"])]
    run_id = loop.submit("a task", "alice")
    rep = asyncio.run(loop.execute(run_id))
    assert rep["objective"] == "obj" and rep["done_test"] == "every row has both labels"
    assert rep["objective_parts"]["each_item"][1] == {"what": "label B at its most detailed level",
                                                      "source": "industry's terms", "ref": "portal"}
    shown = ("Objective: obj\nItems: the rows of one period\nEach item ends with:\n- label A (from the request: \"A Task\")\n"
             "- label B at its most detailed level (from the industry's terms: \"portal\")\nNot included:\n"
             "- rows of other periods: the request names one (from the request: \"a task\")\n"
             "Test for done: every row has both labels")
    assert shown in store.turns(run_id)[1]["shown_user"] and "a narrower objective" not in store.turns(run_id)[1]["shown_user"]
    check = next(s for s in store.subagents(run_id) if s["type"] == "checker")
    assert shown in check["brief_text"] and shown in logview.text(run_id)
    assert "Objective: x\nTest for done: y" == store.objective_text({"objective": "x", "done_test": "y"})  # older runs
    old = {"goal": "g", "items": "i", "done_test": "t", "each_item": [{"what": "w", "source": "request"}],
           "not_included": ["n"]}  # parts from before refs
    assert "- w (from the request)\nNot included:\n- n\n" in store.objective_text({"objective_parts": old})


def test_CO_1_each_part_of_the_objective_must_quote_its_source_else_it_is_asked_again_once(fake):
    db.init()
    req = loop.Requirement(what="label A", source="request", ref="label every row")
    made_up = loop.Requirement(what="label C", source="lessons", ref="a lesson nobody wrote")
    first = loop.Objective(goal="obj", items="rows", done_test="t", each_item=[req, made_up],
                           not_included=[loop.Exclusion(what="sending it", source="request", ref="don't send it")])
    again = first.model_copy(update={"not_included": [
        loop.Exclusion(what="sending it", source="request", ref="never send"),  # still not in the request
        loop.Exclusion(what="the old rows", source="request", ref="(not the OLD rows)")]})
    fake.responses["Decision"] = [_decision(objective=first), _decision(objective=again),
                                  _decision(finish="cannot", answer="no")]
    run_id = loop.submit("Label every row, not the old rows", "alice")
    asyncio.run(loop.execute(run_id))
    decisions = [t for k, t in fake.calls if k == "Decision"]
    assert "From code, about the objective" not in decisions[0]
    assert "'label C' names the lessons, but \"a lesson nobody wrote\" isn't in it" in decisions[1]
    assert "'sending it' names the request" in decisions[1] and "'label A'" not in decisions[1]
    parts = db.get_run(run_id)["flags"]["objective_parts"]  # after the one retry
    assert [x["what"] for x in parts["not_included"]] == ["the old rows"]  # leaving out needs a source
    assert parts["each_item"][1]["ref"].startswith("(not found in the lessons)")  # doing more is kept
    assert "From code, about the objective" not in decisions[2]  # asked once, on the first turn only
    assert len(store.turns(run_id)) == 2


def test_CO_1_5_TE_2_3b_the_run_page_answers_a_coordinator_run_and_it_goes_on(fake, monkeypatch):
    from fastapi.testclient import TestClient
    from tests.test_security import login
    from bta.web import app as web
    started = []
    monkeypatch.setattr(web, "_start", started.append)  # the run goes on here, not in the background
    db.init()
    fake.responses["Decision"] = [_decision(ask=[loop.Question(question="which one?", looked_at="the records",
                                                               best_guess="the first")]),
                                  _decision(finish="cannot", answer="not enough")]
    run_id = loop.submit("a task", "alice")
    asyncio.run(loop.execute(run_id))
    with TestClient(web.app) as c:
        login(c, "alice", "dev-alice")
        page = c.get(f"/runs/{run_id}").text
        assert "which one?" in page and "My best guess: the first" in page and 'name="answer_0"' in page
        c.post(f"/runs/{run_id}/answer", data={"answer_0": "the second"})
    assert started == [run_id] and db.get_run(run_id)["status"] == "queued"
    [q] = db.query("SELECT * FROM questions WHERE run_id = ?", run_id)
    assert q["answers"] == ["the second"] and q["answered_by"] == "alice"
    asyncio.run(loop.execute(run_id))
    assert "A: the second" in store.turns(run_id)[1]["shown_user"]


def test_CO_1_5_asking_pauses_the_run_and_the_answer_resumes_the_coordinator(fake):
    db.init()
    fake.responses["Decision"] = [_decision(ask=[loop.Question(question="which one?", looked_at="the records")]),
                                  _decision(finish="cannot", answer="not enough")]
    run_id = loop.submit("a task", "alice")
    out = asyncio.run(loop.execute(run_id))
    assert out["status"] == "waiting_for_answer" and db.get_run(run_id)["status"] == "waiting_for_answer"
    loop.answer(run_id, ["the second"])
    rep = asyncio.run(loop.execute(run_id))
    assert not rep["objective_met"]
    assert "A: the second" in store.turns(run_id)[1]["shown_user"]
    assert db.get_run(run_id)["stop_reason"] == "objective_not_met"


def test_CO_5_3_the_run_page_links_the_coordinator_log_which_shows_turns_and_subagents(fake):
    from fastapi.testclient import TestClient

    from bta.web import app as web
    from tests.test_security import login
    db.init()
    calc = Brief(ref="E", type="calculator", goal="add", done_when="sum known", expression="a + b",
                 inputs=[Named(name="a", value="1"), Named(name="b", value="2")])
    fake.responses["Decision"] = [_decision(launch=[calc]), _decision(finish="done", answer="3")]
    run_id = loop.submit("a task", "alice")
    asyncio.run(loop.execute(run_id))
    with TestClient(web.app) as c:
        login(c, "alice", "dev-alice")
        assert f"/runs/{run_id}/coordinator" in c.get(f"/runs/{run_id}").text
        page = c.get(f"/runs/{run_id}/coordinator").text
        for part in ("Turn 1", "What it was shown", "Brief, as the coordinator issued it", "Session knowledge"):
            assert part in page


def test_CO_guardrails_are_off_for_coordinated_runs_and_on_for_every_other_step():
    from bta.browser.executor import Guard
    assert catalog.load().guardrails is False
    assert inspect.signature(Guard).parameters["enforce"].default is True  # other engines keep the guard


def test_CO_a_subagent_out_of_time_or_steps_is_not_done_not_blocked():
    for reason in ("budget_time", "budget_steps", "executor_could_not_complete"):
        assert workers.stop_status(reason) == "not_done"
    assert workers.stop_status("login_failed") == "blocked"


def test_CO_the_route_is_kept_by_code_and_skips_dead_ends_and_late_pages():
    from bta.browser.trail import Trail
    t = Trail()
    u = "https://s.example.test/"
    t.arrive(u + "a")
    t.acted("Typed into a field")
    t.acted("Clicked “X”", "X")
    assert t.arrive(u + "b") == (True, "X")           # a dead end, opened in a new tab
    assert t.arrive(u + "a") == (True, "")            # back to the first tab
    t.acted("Clicked “T”", "T")                       # ticks a box: same page
    assert t.arrive(u + "a") == (False, "")
    t.acted("Clicked “N”", "N")
    assert t.arrive(u + "a") == (False, "")           # the next page hasn't shown yet
    assert t.arrive(u + "c") == (True, "N")           # it shows at the next action: still led there by N
    t.acted("Clicked “V”", "V")
    assert t.arrive("https://other.example.test/d") == (True, "V")
    route = t.route([f"the document, {'https://other.example.test/d'}"])
    assert route == ("s.example.test/a: Typed into a field; Clicked “T”; Clicked “N” → s.example.test/c: Clicked “V” "
                     "→ other.example.test/d")
    assert "X" not in route


def test_CO_a_brief_that_repeats_one_that_ended_not_done_is_refused(fake):
    from bta.coordinator.brief import repeats
    db.init()
    a = Brief(ref="A", type="site-reader", goal="Find the thing", done_when="it is reported", site_id=_site(),
              given_facts=["Key: v1 v2"])
    reworded = a.model_copy(update={"ref": "B", "done_when": "it is extracted", "given_facts": ["v1 v2"]})
    assert repeats(reworded, a)
    assert not repeats(a.model_copy(update={"given_facts": ["v1 v2", "it is behind w3"]}), a)
    assert not repeats(a.model_copy(update={"start_url": "https://s.example.test/w"}), a)
    run_id = loop.submit("a task", "alice")
    sub = store.new_subagent(run_id, 1, "A", a.type, "research", a.model_dump(), [])
    store.end_subagent(sub["id"], "not_done", {"ref": "A", "status": "not_done"}, 0)
    co = loop.Coordinator(run_id)
    reps = asyncio.run(co._launch(_decision(launch=[reworded]), turn=2))
    assert reps[0]["status"] == "refused" and "repeats A's brief" in reps[0]["reasons"][0]


def test_CO_subagents_think_at_the_coordinators_level_and_other_engines_keep_theirs(monkeypatch):
    from bta.engine import llm
    seen = []
    monkeypatch.setattr(llm, "_client_factory", None)
    monkeypatch.setattr(llm, "_base_client", lambda model, thinking=None: seen.append(thinking) or object())
    llm.chat("executor", llm.TokenMeter(10))
    llm.chat("executor", llm.TokenMeter(10), catalog.load().thinking)
    assert seen[1] == catalog.load().thinking and seen[0] != seen[1]


def test_CO_a_report_is_short_and_the_run_has_the_coordinators_token_budget(fake):
    from bta.coordinator.brief import Brief as B
    rep = workers._report(B(ref="A", type="site-reader", goal="g", done_when="d"), "not_done", [], final="x" * 5000)
    assert len(rep["final"]) == workers.FINAL_CHARS
    db.init()
    run_id = loop.submit("a task", "alice")
    assert loop.Coordinator(run_id).ctx.meter.ceiling == catalog.load().budgets.max_tokens


def test_CO_a_subagent_that_cant_sign_in_ends_blocked_and_the_run_goes_on(fake, monkeypatch):
    from bta.browser import login
    from bta.engine.run_context import StopRun
    db.init()
    cat, role, profiles = _setup()
    site = next(s for s in role.allowed_sites if s in profiles and profiles[s].login_config)

    async def no_browser(self):
        pass

    async def refused(ctx, s, account=None):
        ctx.emit(None, "login", "Browser Use sign-in report: the site is closed for now")
        raise StopRun("login_blocked", "the site: unknown security challenge")
    monkeypatch.setattr(loop.Coordinator, "site_browser", no_browser)
    monkeypatch.setattr(login, "ensure_session", refused)
    reader = Brief(ref="site-reader-1", type="site-reader", goal="g", done_when="d", site_id=site)
    fake.responses["Decision"] = [_decision(launch=[reader]), _decision(finish="cannot", answer="later")]
    run_id = loop.submit("a task", "alice")
    rep = asyncio.run(loop.execute(run_id))
    sub = store.subagents(run_id)[0]
    assert sub["status"] == "blocked" and sub["report"]["notes"] == "the site is closed for now"
    assert len(store.turns(run_id)) == 2 and rep["answer"] == "later"  # the coordinator got its next turn


def test_CO_a_held_session_that_cant_open_is_reported_and_a_made_up_login_means_the_sites_only_one(fake, monkeypatch):
    from bta.accounts import credentials
    from bta.browser import login
    from bta.engine.run_context import StopRun
    db.init()
    cat, role, profiles = _setup()
    site = next(s for s in role.allowed_sites if s in profiles and profiles[s].login_config)
    credentials.save(cat.agent_id, site, "u", "fake-pass", None, "store", "test")  # one login, no label
    asked = []

    async def no_browser(self):
        pass

    async def refused(ctx, s, account=None):
        asked.append(account)
        raise StopRun("login_blocked", "the site: sign out failed")
    monkeypatch.setattr(loop.Coordinator, "site_browser", no_browser)
    monkeypatch.setattr(login, "ensure_session", refused)
    fake.responses["Decision"] = [_decision(open_sessions=[loop.SessionChange(site_id=site, login="made-up",
                                                                              reason="r")]),
                                  _decision(finish="cannot", answer="later")]
    run_id = loop.submit("a task", "alice")
    rep = asyncio.run(loop.execute(run_id))
    assert asked == [None]  # the site's only login, not a label it doesn't have
    turns = store.turns(run_id)
    assert len(turns) == 2 and "couldn't open a held session" in turns[1]["shown_user"]
    assert rep["answer"] == "later" and store.open_sessions(run_id) == []


def test_CO_one_login_is_never_signed_out_to_switch_and_only_a_password_problem_marks_it_failing(monkeypatch):
    from types import SimpleNamespace
    from bta.accounts import credentials
    from bta.browser import login
    db.init()
    cat, role, profiles = _setup()
    site = profiles[next(s for s in role.allowed_sites if s in profiles and profiles[s].login_config)]
    credentials.save(cat.agent_id, credentials.key(site.id, "only"), "u", "fake-pass", None, "store", "test")
    events = []

    async def goto(url):
        pass

    async def signed_in(ctx, selector):
        return True

    async def sign_out(ctx, s):
        events.append("signed out")
    monkeypatch.setattr(login, "_signed_in", signed_in)
    monkeypatch.setattr(login, "_sign_out", sign_out)
    agent, _ = agent_and_role(cat.agent_id)
    ctx = SimpleNamespace(runtime=SimpleNamespace(goto=goto), signed_in={}, agent=agent, run_id="r1",
                          emit=lambda *a: events.append(a[2]))
    asyncio.run(login.ensure_session(ctx, site, "only"))
    assert "signed out" not in events and ctx.signed_in[site.id] == "only"
    monkeypatch.setattr(db, "notify", lambda *a: None)
    login._fail(ctx, site, "sign_out_failed", "login_blocked", "only")
    assert credentials.ref(cat.agent_id, credentials.key(site.id, "only"))["status"] != "login_failing"
    login._fail(ctx, site, "invalid_credentials", "login_failed", "only")
    assert credentials.ref(cat.agent_id, credentials.key(site.id, "only"))["status"] == "login_failing"


def test_CO_a_subagent_going_around_the_same_pages_is_told_once_then_may_only_finish():
    from types import SimpleNamespace
    from bta.browser.executor import STUCK_GRACE, Guard
    from bta.browser.trail import Trail
    u = "https://s.example.test/"
    t = Trail()
    for p in ["list", "item/1", "list", "item/2", "list", "item/3", "list", "item/4", "list"]:  # through a list
        t.arrive(u + p, "the list" if p == "list" else f"item {p}")
    assert not t.circling(4)
    t = Trail()
    for code in "12345":  # the same page each time, at a fresh address
        t.arrive(u + "pay?session=" + code, "pay v1")
        t.arrive(u + "bill", "bill v1")
    assert t.circling(4)
    events = []
    g = Guard(SimpleNamespace(emit=lambda i, kind, d: events.append(kind)), 0, SimpleNamespace(id="s"), set(), [], "",
              stuck_after=4)
    for p in ["a", "b", "a", "b", "a"]:
        g.trail.arrive(u + p)
    assert g.circling() == ""                         # three returns
    g.trail.arrive(u + "b")
    assert g.circling() == "warn" and g.trail.circled(4) == ["s.example.test/a", "s.example.test/b"]
    assert g.circling() == ""                         # told once
    g.trail.arrive(u + "c")                           # a page it hadn't been on: getting somewhere again
    assert g.circling() == "" and g.warned_at is None
    for p in ["a", "c", "a", "c"]:
        g.trail.arrive(u + p)
    assert g.circling() == "warn"
    for p in ["a", "c", "a", "c", "a"][:STUCK_GRACE]:
        g.trail.arrive(u + p)
    assert g.circling() == "stop" and g.stuck and g.circling() == "stop"
    assert events.count("stuck") == 3


@pytest.mark.parametrize("enforce", [False, True])
def test_GA_3_5_a_subagent_repeating_itself_is_warned_once_then_may_only_finish_even_with_guardrails_off(enforce):
    from types import SimpleNamespace
    from bta.browser.executor import LOOP_STOP, LOOP_WARN, Guard, GuardedTools, loop_key
    events = []
    g = Guard(SimpleNamespace(emit=lambda i, kind, d: events.append(kind)), 0, SimpleNamespace(id="s"), set(), [], "",
              read_only=True, enforce=enforce, stuck_after=10, loop_warnings=1)
    a = loop_key("input", {"index": 7, "text": "v1"}, "https://s.example.test/list?q=v2", "input", "Search")
    b = loop_key("input", {"index": 9, "text": "v2"}, "https://s.example.test/list?q=v1", "input", "Search")
    verdicts = [g.loop.record(k, changed=True) for k in [a, b] * 5]  # two searches, back and forth
    assert verdicts == [None] * 4 + ["fallback"] + [None] * 4 + ["stop"]
    if enforce:
        return  # guardrails on, the loop stops the subtask outright, as before
    assert g.looped("fallback") == LOOP_WARN and not g.stuck
    assert g.looped("stop") == LOOP_STOP and g.stuck and events == ["loop", "stuck"]

    class Act:
        def __init__(self, name):
            self.name = name

        def model_dump(self, **kw):
            return {self.name: {}}

    async def ran(*a, **k):
        return "ran"
    tools = SimpleNamespace(guard=g, _act=ran)
    assert "only finishing" in asyncio.run(GuardedTools.act(tools, Act("click"), None)).error
    assert asyncio.run(GuardedTools.act(tools, Act("done"), None)) == "ran"  # it finishes, with its findings


def test_CO_a_subagent_that_ends_short_reports_what_it_found_whats_missing_and_the_same_dead_end(fake, monkeypatch):
    from types import SimpleNamespace
    from bta.browser import executor
    from bta.engine.run_context import StopRun
    db.init()
    cat, role, profiles = _setup()
    site = next(s for s in role.allowed_sites if s in profiles and not profiles[s].login_config)
    u = "https://s.example.test/"

    async def nothing(*a, **k):
        return None

    async def no_files(*a, **k):
        return []

    async def fake_browser(self):
        self.ctx.runtime = SimpleNamespace(goto=nothing, downloads=set, new_downloads=no_files)

    async def short(ctx, guard, task, out_model, **kw):
        for p in ["bill", "record", "bill", "record", "bill"]:
            guard.trail.arrive(u + p)
        guard.stuck = True
        guard.output = {"rows": [{"fact": "Total due: v1", "evidence": f"Bill {u}bill"}],
                        "missing": [{"what": "the period", "why": "not shown; the record charges a fee"}]}
        guard.succeeded = False
        raise StopRun("executor_could_not_complete", "{}")
    monkeypatch.setattr(loop.Coordinator, "site_browser", fake_browser)
    monkeypatch.setattr(executor, "run_agent", short)
    first = Brief(ref="site-reader-1", type="site-reader", goal="Find the bill", done_when="d", site_id=site)
    second = first.model_copy(update={"ref": "site-reader-2", "goal": "Find the bill's period",
                                      "given_facts": ["Total due: v1"]})
    fake.responses["Decision"] = [_decision(launch=[first]), _decision(launch=[second]),
                                  _decision(finish="partial", answer="did what could be done",
                                            left_for_later=["the period: not shown"])]
    run_id = loop.submit("a task", "alice")
    rep = asyncio.run(loop.execute(run_id))
    a, b = (s["report"] for s in store.subagents(run_id) if s["type"] != "checker")
    assert a["status"] == "stuck" and a["findings"][0]["fact"] == "Total due: v1" and a["final"] == ""
    assert a["missing"] == [{"what": "the period", "why": "not shown; the record charges a fee"}]
    assert a["dead_end"] == {"where": ["s.example.test/record", "s.example.test/bill"], "same_as": []}
    assert b["dead_end"]["same_as"] == ["site-reader-1"]
    assert rep["partly_met"] and not rep["objective_met"] and rep["left_for_later"] == ["the period: not shown"]
    assert db.get_run(run_id)["stop_reason"] == "objective_partly_met"


def test_CO_a_file_a_site_subagent_downloads_is_kept_and_reported(fake, monkeypatch, tmp_path):
    from types import SimpleNamespace
    from bta.browser import executor
    from bta.tools import files
    db.init()
    cat, role, profiles = _setup()
    site = next(s for s in role.allowed_sites if s in profiles and not profiles[s].login_config)
    folder = tmp_path / "downloads"
    folder.mkdir()
    (folder / "before.csv").write_text("a,b\n1,2\n")  # an earlier subagent's file isn't this one's

    async def nothing(*a, **k):
        return None

    def downloads():
        return {(p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in folder.iterdir()}

    async def new_downloads(before, **kw):
        return sorted(folder / n for n, _, _ in downloads() - before)

    async def fake_browser(self):
        self.ctx.runtime = SimpleNamespace(goto=nothing, downloads=downloads, new_downloads=new_downloads)

    async def exports(ctx, guard, task, out_model, **kw):
        (folder / "list.csv").write_text("x,y\nv1,v2\nv3,v4\nv5,v6\n")
        (folder / "page.html").write_text("<p>not a kept kind</p>")
        return [{"fact": "Exported the list", "evidence": "a page"}], ""
    monkeypatch.setattr(loop.Coordinator, "site_browser", fake_browser)
    monkeypatch.setattr(executor, "run_agent", exports)
    reader = Brief(ref="site-reader-1", type="site-reader", goal="Export the list", done_when="d", site_id=site)
    fake.responses["Decision"] = [_decision(launch=[reader]), _decision(finish="done", answer="a")]
    run_id = loop.submit("a task", "alice")
    asyncio.run(loop.execute(run_id))
    [sub] = [s for s in store.subagents(run_id) if s["type"] != "checker"]
    [kept] = sub["report"]["files"]
    assert kept["rows"] == 3
    [f] = db.query("SELECT * FROM files WHERE run_id = ?", run_id)  # only the CSV: other kinds are left out
    assert f["name"] == kept["file"] and files.read(f).startswith(b"x,y")
    assert any(kept["file"] in x["fact"] for x in store.facts(run_id))


def test_CO_2_14_a_file_processor_reports_the_files_it_made_and_never_their_rows(fake):
    from bta.tools import files
    db.init()
    agent, _ = agent_and_role(catalog.load().agent_id)
    files.save_output(agent.customer_id, "rows.csv", b"K,L\n" + b"k,l\n" * 50, None, None)
    proc = Brief(ref="P", type="file-processor", goal="count by K", done_when="counts are in a file",
                 service_id="tables")
    fake.responses["ServiceStep"] = [
        workers.ServiceStep(thinking="t", operation="count_by",
                            args=[Named(name="file", value="rows.csv"), Named(name="columns", value="K")]),
        workers.ServiceStep(thinking="t", done=True, findings=[workers.Finding(fact="one group", evidence="count_by")]),
    ]
    fake.responses["Decision"] = [_decision(launch=[proc]),
                                  _decision(decision="finish", finish="done", answer="a", sources=["P"])]
    run_id = loop.submit("count the rows", "alice")
    asyncio.run(loop.execute(run_id))
    rep = next(s for s in store.subagents(run_id) if s["ref"] == "file-processor-1")["report"]
    assert rep["status"] == "done" and rep["files"] == [{"file": "rows (counts).csv"}]
    assert any("rows (counts).csv" in k["fact"] for k in store.facts(run_id))


def test_CO_6_a_held_session_opened_in_a_run_can_be_read_back():
    db.init()
    store.open_session("r-held", _site(), "", 1, "several items on one site")
    [h] = store.open_sessions("r-held")
    assert h["checks"] == 0 and h["used_by"] == [] and store.held("r-held", _site())["id"] == h["id"]


def test_CO_the_coordinator_sees_the_industrys_terms(fake):
    from bta.config import industry_pack
    db.init()
    co = loop.Coordinator(loop.submit("a task", "alice"))
    text = co._knowledge_text()
    assert all(f"- {k}: {v}" in text for k, v in industry_pack().glossary.items())


def test_CO_2_15_a_learner_works_on_one_site_or_one_service_named_in_its_brief():
    base = dict(ref="A", type="learner", goal="learn how x is done", done_when="lessons are reported")
    assert _check(Brief(**base, site_id=_site())) == []
    assert _check(Brief(**base, service_id="tables")) == []
    assert any("exactly one" in e for e in _check(Brief(**base)))
    assert any("exactly one" in e for e in _check(Brief(**base, site_id=_site(), service_id="tables")))
    cat = catalog.load()
    assert cat.works_on("learner", _site()) == "site" and cat.works_on("learner", "") == "service"


def test_CO_2_15_a_learner_sees_the_industrys_terms_and_other_types_dont():
    from bta.config import industry_pack
    cat = catalog.load()
    term = next(iter(industry_pack().glossary))
    assert term in workers._given(Brief(ref="A", type="learner", goal="g", done_when="d"), cat)
    assert term not in workers._given(Brief(ref="B", type="file-processor", goal="g", done_when="d"), cat)


def test_CO_2_15_a_learners_lessons_are_kept_for_later_runs_whatever_the_coordinator_keeps(fake):
    from bta.knowledge import lessons
    db.init()
    run_id = loop.submit("a task", "alice")
    for ref, type_, status in (("L", "learner", "done"), ("P", "file-processor", "done"), ("M", "learner", "not_done")):
        sub = store.new_subagent(run_id, 1, ref, type_, "research", {}, [])
        store.end_subagent(sub["id"], status, {"ref": ref, "status": status, "findings": [
            {"fact": f"lesson from {ref}: x goes with y in 9 of 10 rows", "evidence": "f.csv, columns x and y"}]}, 0)
    co = loop.Coordinator(run_id)
    kept = co._keep_lessons()
    assert kept == ["lesson from L: x goes with y in 9 of 10 rows"]
    notes = lessons.of_run(run_id)
    assert [n["lesson"] for n in notes] == kept and "learned by L" in notes[0]["evidence"]


def test_CO_2_15_a_fact_that_restates_a_learners_lesson_isnt_kept_twice_and_lessons_go_first(fake):
    from bta.knowledge import lessons
    lesson = "Rows from payee alpha are always labeled K-a and belong to place P-1 (9 of 9 rows)"
    assert loop.restates("Payee alpha rows are labeled K-a and belong to place P-1", [lesson])
    assert not loop.restates("Payee alpha rows are labeled K-a, and the manager signs off on each month", [lesson])
    db.init()
    run_id = loop.submit("a task", "alice")
    sub = store.new_subagent(run_id, 1, "L", "learner", "research", {}, [])
    store.end_subagent(sub["id"], "done", {"ref": "L", "status": "done", "findings": [
        {"fact": lesson, "evidence": "f.csv, columns payee and kind"}]}, 0)
    co = loop.Coordinator(run_id)
    rep = co._finish(_decision(finish="done", answer="a", keep=[
        "Payee alpha rows are labeled K-a and belong to place P-1", "Exports of f are found under its reports page"]),
        None)
    assert rep["kept_for_later"] == [lesson, "Exports of f are found under its reports page"]
    assert [n["lesson"] for n in lessons.of_run(run_id)] == rep["kept_for_later"]


def test_CO_a_browser_subagent_never_reads_a_downloaded_file_only_its_own_notes(tmp_path):
    from types import SimpleNamespace

    from bta.browser.executor import _downloaded
    (tmp_path / "export.csv").write_text("a,b\n")
    g = SimpleNamespace(ctx=SimpleNamespace(runtime=SimpleNamespace(downloads_dir=tmp_path)))
    assert _downloaded(g, "export.csv") and _downloaded(g, str(tmp_path / "export.csv"))
    assert not _downloaded(g, "todo.md")


FAKE_CODER = '''#!{python}
"""A stand-in for the coding agent: it says what it saw, as events, and writes its report or only its notes."""
import json, os, sys, time
print(json.dumps({{"type": "tool_use", "part": {{"tool": "shell", "state": {{"input": {{"command": "describe"}}}}}}}}),
      flush=True)
print(json.dumps({{"type": "step_finish", "part": {{"tokens": {{"input": 50, "output": 5}}}}}}), flush=True)
print(json.dumps({{"type": "tool_use", "part": {{"tool": "shell", "state": {{"input": {{"command": "show"}},
                                                                            "output": "x" * 300000}}}}}}), flush=True)
open("seen.json", "w").write(json.dumps({{"files": sorted(os.listdir(".")), "env": dict(os.environ),
                                          "task": sys.argv[-1]}}))
open("notes.md", "w").write("so far: column K goes with L")
if "{mode}" == "slow":
    time.sleep(30)
else:
    open("report.json", "w").write(json.dumps({{"done": True, "findings": [
        {{"fact": "K decides L in 50 of 50 rows", "evidence": "rows.csv, columns K and L"}}], "left": ""}}))
'''


def _fake_coder(tmp_path, mode="done", max_seconds=60):
    import sys
    script = tmp_path / "fake_coder"
    script.write_text(FAKE_CODER.format(python=sys.executable, mode=mode))
    script.chmod(0o755)
    path = config.CONFIG_DIR / "coordinator.yaml"
    raw = yaml.safe_load(path.read_text())
    raw["coordinator"]["coding_agent"] = {"command": str(script), "python": sys.executable, "max_seconds": max_seconds}
    path.write_text(yaml.safe_dump(raw, sort_keys=False))


def _learn_from_file(fake, name="rows.csv"):
    from bta.tools import files
    db.init()
    agent, _ = agent_and_role(catalog.load().agent_id)
    files.save_output(agent.customer_id, "rows.csv", b"K,L\n" + b"k,l\n" * 50, None, None)
    learner = Brief(ref="L", type="learner", goal="learn what decides L", done_when="lessons are tested",
                    files=[name])
    fake.responses["Decision"] = [_decision(launch=[learner]), _decision(finish="done", answer="a")]
    run_id = loop.submit("learn from the rows", "alice")
    asyncio.run(loop.execute(run_id))
    return run_id, next(s for s in store.subagents(run_id) if s["ref"] == "learner-1")


def test_CO_2_16_a_learner_on_files_works_in_the_coding_agent_on_copies_and_its_lessons_are_kept(fake, tmp_path,
                                                                                                   monkeypatch):
    from bta.coordinator import coder
    from bta.knowledge import lessons
    _fake_coder(tmp_path)
    monkeypatch.setenv("SOME_SECRET_TOKEN", "opaque-value-1")
    run_id, sub = _learn_from_file(fake)
    rep = sub["report"]
    assert rep["status"] == "done" and rep["findings"][0]["fact"] == "K decides L in 50 of 50 rows"
    assert any(f["fact"] == "K decides L in 50 of 50 rows" for f in store.facts(run_id))
    assert [n["lesson"] for n in lessons.of_run(run_id)] == ["K decides L in 50 of 50 rows"]  # a lesson, kept
    ws = coder.workspace(run_id, "learner-1")
    seen = json.loads((ws / "seen.json").read_text())
    assert "rows.csv" in seen["files"] and not (ws / "rows.csv").exists()  # it had a copy; the copy isn't kept
    assert "SOME_SECRET_TOKEN" not in seen["env"] and seen["env"]["HOME"] == str(coder.own_dir(ws))
    settings = json.loads((coder.own_dir(ws) / "config" / "opencode" / "opencode.json").read_text())
    assert settings["shell"] == str(coder.own_dir(ws) / "shell") and not (ws / "opencode.json").exists()
    assert "learn what decides L" in seen["task"] and "rows.csv" in seen["task"]
    assert workers.LEARN_EVERY_LABEL.strip() in seen["task"]  # a learner covers every label the terms name
    assert rep["tokens"] >= 55
    assert len(store.calls(sub["id"])) == 2  # a 300 KB event is read too


def test_CO_2_16_a_coding_agent_stopped_by_time_reports_its_own_notes(fake, tmp_path):
    _fake_coder(tmp_path, mode="slow", max_seconds=3)
    _, sub = _learn_from_file(fake)
    rep = sub["report"]
    assert rep["status"] == "not_done" and "time" in rep["final"] and "K goes with L" in rep["notes"]


def test_CO_2_16_a_brief_on_files_names_files_in_the_store_and_only_a_reader_works_on_them(fake):
    from bta.tools import files
    db.init()
    agent, _ = agent_and_role(catalog.load().agent_id)
    files.save_output(agent.customer_id, "rows.csv", b"K\nk\n", None, None)
    base = dict(goal="learn", done_when="d")
    assert _check(Brief(ref="A", type="learner", files=["rows.csv"], **base)) == []
    assert any("no file named" in e for e in _check(Brief(ref="A", type="learner", files=["other.csv"], **base)))
    assert any("exactly one" in e for e in _check(Brief(ref="A", type="learner", files=["rows.csv"],
                                                        site_id=_site(), **base)))
    assert any("doesn't work on files" in e for e in _check(Brief(ref="A", type="file-reader", service_id="tables",
                                                                  files=["rows.csv"], **base)))
    assert catalog.load().works_on("learner", "", ["rows.csv"]) == "files"


def test_CO_2_16_a_learner_uses_its_own_model_when_set_and_the_executors_otherwise(monkeypatch):
    from bta.coordinator import coder
    m = config.settings().models
    monkeypatch.setattr(m, "executor", "model-e")
    monkeypatch.setattr(m, "learner", "")
    assert coder._model("learner")[0].endswith("/model-e")
    monkeypatch.setattr(m, "learner", "model-l")
    assert coder._model("learner")[0].endswith("/model-l") and coder._model()[0].endswith("/model-e")


def test_CO_2_16_without_the_coding_agent_set_up_a_learner_on_files_ends_blocked(fake):
    path = config.CONFIG_DIR / "coordinator.yaml"
    raw = yaml.safe_load(path.read_text())
    raw["coordinator"]["coding_agent"] = {"command": "missing/program", "python": "missing/python"}
    path.write_text(yaml.safe_dump(raw, sort_keys=False))
    _, sub = _learn_from_file(fake)
    assert sub["report"]["status"] == "blocked" and "isn't set up" in sub["report"]["final"]


@pytest.mark.skipif(not os.path.exists("/usr/bin/sandbox-exec"), reason="the sandbox this machine has")
def test_CO_2_16_the_coding_agents_shell_has_no_network_and_reads_only_its_workspace_and_python(tmp_path):
    import subprocess
    import sys
    from bta.coordinator import coder
    data = config.settings().data_path
    data.mkdir(parents=True, exist_ok=True)
    (data / "kept.txt").write_text("opaque-value-2")   # the platform's data: never readable
    ws = coder.workspace("r1", "learner-1")
    own = coder.own_dir(ws)
    ws.mkdir(parents=True)
    own.mkdir(parents=True)
    (ws / "rows.csv").write_text("K\nk\n")
    shell = str(coder.sandbox(ws, own, Path(sys.executable)))

    def ok(cmd):
        return subprocess.run([shell, "-c", cmd], cwd=ws, capture_output=True).returncode == 0
    assert ok("cat rows.csv") and ok("echo x > made.txt")
    assert ok(f"{sys.executable} -c 'print(1)'")
    assert not ok(f"cat {data / 'kept.txt'}") and not ok(f"cat {config.ROOT / 'pyproject.toml'}")
    assert not ok("echo x > opencode.json") and not ok(f"echo x > {own / 'shell'}")
    assert not ok(f"{sys.executable} -c 'import socket; socket.create_connection((\"1.1.1.1\", 443), 3)'")


def test_CO_2_15_a_learners_test_for_done_covers_every_label_the_industrys_terms_name_and_other_types_dont():
    cat = catalog.load()
    learner = workers.for_type(Brief(ref="A", type="learner", goal="learn what decides K", done_when="K is learned."),
                               cat)
    assert learner.done_when.startswith("K is learned.") and learner.done_when.endswith(workers.LEARN_EVERY_LABEL)
    assert workers.for_type(learner, cat).done_when == learner.done_when  # added once
    reader = Brief(ref="B", type="site-reader", goal="read K", done_when="K is read.", site_id=_site())
    assert workers.for_type(reader, cat).done_when == "K is read."


def test_CO_1_0_the_coordinator_is_its_own_agent_from_its_config_sharing_the_busy_check_by_browser_profile():
    from bta.config import agents
    from bta.engine import orchestrator
    db.init()
    cat = catalog.load()
    agent, role = agent_and_role(cat.agent_id)
    assert agent.id != agent_and_role()[0].id            # never the planner's default agent
    assert list(agents())[-1] == agent.id
    granted = {t for t, v in role.action_rules.items() if v == "allowed"}
    assert granted == {"read"} | {a for p in cat.write_permissions for a in p.actions}
    assert all(not role.forbidden_on(s) for s in role.allowed_sites if s in site_profiles()
               and s in {p.target for p in cat.write_permissions})
    sharer = next(a for a, _ in agents().values() if a.id != agent.id and a.browser_profile_ref == agent.browser_profile_ref)
    db.create_run(sharer.id, "u", "t")                    # queued on the same browser profile
    with pytest.raises(orchestrator.PromptRejected, match="busy"):
        orchestrator._ensure_idle(agent.id)


def test_CO_3_4_lessons_from_earlier_runs_are_shown_to_later_runs_matching_the_task_and_a_restatement_replaces(fake):
    from bta.knowledge import lessons
    db.init()
    first = loop.submit("label the rows of file f", "alice")
    lessons.keep("default", first, "learner-1", "Rows from payee alpha are labeled K-a (9 of 9 rows)", "f.csv")
    lessons.keep("default", first, "learner-1", "Exports of site s are under its reports page", "page /reports")
    newer = lessons.keep("default", first, "learner-2", "Rows from payee alpha are labeled K-a and P-1 (12 of 12 rows)",
                         "g.csv")
    assert [r["id"] for r in lessons.active("default") if "alpha" in r["lesson"]] == [newer]  # the older one replaced
    db.update("runs", {"id": first}, status="completed")
    later = loop.submit("label the rows from payee alpha", "alice")
    shown = loop.Coordinator(later)._knowledge_text()
    assert "12 of 12 rows" in shown and "9 of 9 rows" not in shown


def _gap(what="items left out"):
    from bta.coordinator.checker import CheckVerdict, Gap
    return CheckVerdict(checked="checked", gaps=[Gap(what=what, kind="not_asked", why="the records list more")])


def test_CO_1_7_a_finish_with_gaps_goes_back_to_the_coordinator_and_its_second_finish_is_final(fake):
    from bta.coordinator.checker import CheckVerdict
    db.init()
    fake.responses["Decision"] = [_decision(finish="done", answer="first answer"),
                                  _decision(finish="done", answer="second answer")]
    fake.responses["CheckVerdict"] = [_gap(), CheckVerdict(checked="checked")]
    run_id = loop.submit("a task", "alice")
    rep = asyncio.run(loop.execute(run_id))
    assert rep["objective_met"] and rep["answer"] == "second answer"
    assert "items left out" in store.turns(run_id)[1]["shown_user"]  # the gaps came back as a report
    assert [s["ref"] for s in store.subagents(run_id)] == ["checker-1", "checker-2"]
    assert store.subagents(run_id)[0]["ended_by"] == "code"


def test_CO_1_7_a_second_finish_with_gaps_is_partly_met_with_the_gaps_left_for_later(fake):
    db.init()
    fake.responses["Decision"] = [_decision(finish="done", answer="a"), _decision(finish="done", answer="b")]
    fake.responses["CheckVerdict"] = [_gap("still left out")]
    run_id = loop.submit("a task", "alice")
    rep = asyncio.run(loop.execute(run_id))
    assert not rep["objective_met"] and rep["partly_met"]
    assert any("still left out" in x and "checker-2" in x for x in rep["left_for_later"])


def test_CO_1_7_cannot_isnt_checked(fake):
    db.init()
    fake.responses["Decision"] = [_decision(finish="cannot", answer="no permission")]
    run_id = loop.submit("a task", "alice")
    asyncio.run(loop.execute(run_id))
    assert store.subagents(run_id) == []


def test_CO_1_7_writes_with_gaps_are_held_back_while_the_turns_other_subagents_go(fake):
    from bta.coordinator.checker import CheckVerdict
    db.init()
    p = next(p for p in catalog.load().write_permissions if p.actions == ["submit"])
    w = Brief(ref="site-editor-1", type="site-editor", goal="write x", done_when="x shows", site_id=p.target,
              write_permission=p.name, row=[Named(name="k", value="v")], precedent_level="a record or lesson",
              precedent_from="record 1")
    calc = Brief(ref="calculator-1", type="calculator", goal="add", done_when="sum known", expression="a + b",
                 inputs=[Named(name="a", value="1"), Named(name="b", value="2")])
    fake.responses["Decision"] = [
        _decision(assessment="MY OWN REASONING", done_test="MY OWN TEST", launch=[w, calc]),
        _decision(finish="cannot", answer="stopped")]
    fake.responses["CheckVerdict"] = [_gap("this period's is already there"), CheckVerdict(checked="checked")]
    run_id = loop.submit("a task", "alice")
    asyncio.run(loop.execute(run_id))
    subs = {s["ref"]: s for s in store.subagents(run_id)}
    assert set(subs) == {"checker-1", "calculator-1"}  # the write never started; the calculator did
    assert subs["checker-1"]["report"]["held_back"] == ["site-editor-1"]
    shown = store.turns(run_id)[1]["shown_user"]
    assert "already there" in shown and "held_back" in shown
    brief = subs["checker-1"]["brief_text"]  # built by code: the request and the writes, never the reasoning
    assert "a task" in brief and "write x" in brief
    assert "MY OWN REASONING" not in brief and "MY OWN TEST" not in brief


def _batch(n=3, ref="site-editor-1"):
    p = next(p for p in catalog.load().write_permissions if p.target == "stessa" and p.actions == ["edit"])
    return Brief(ref=ref, type="site-editor", goal="label rows", done_when="each row shows its labels",
                 site_id=p.target, write_permission=p.name, precedent_level="a record or lesson",
                 precedent_from="record 1", rows=[WriteRow(item=f"item {i}", values=[Named(name="k", value=f"v{i}")])
                                                  for i in range(n)]), p


def test_CO_4_3_a_site_writer_takes_a_few_rows_of_the_same_kind_one_per_item_counted_against_the_limit():
    b, p = _batch(3)
    assert _check(b) == []
    cat = catalog.load()
    assert any(f"at most {cat.budgets.rows_per_write} rows" in e for e in _check(_batch(cat.budgets.rows_per_write + 1)[0]))
    assert any("not both" in e for e in _check(b.model_copy(update={"row": [Named(name="k", value="v")]})))
    assert any("different item" in e for e in _check(b.model_copy(update={"rows": [b.rows[0], b.rows[0]]})))
    assert any("names its item" in e for e in _check(b.model_copy(update={"rows": [WriteRow(item=" ", values=b.rows[0].values)]})))
    assert any("would go past it" in e for e in _check(b, pending={p.name: p.per_run - 2}))   # 3 rows count as 3
    assert _check(b, pending={p.name: p.per_run - 3}) == []
    service = next(x for x in cat.write_permissions if x.target in ("gmail", "texts", "pdf"))
    svc = Brief(ref="S", type="service-writer", goal="g", done_when="d", service_id=service.target,
                write_permission=service.name, precedent_level="a record or lesson", precedent_from="record 1",
                rows=b.rows)
    assert any("several rows are for a write on a site" in e for e in _check(svc))
    stale = b.model_copy(update={"rows": [WriteRow(item="item 0", values=[Named(name="date", value="01/02/2020")])]})
    assert any("(row for item 0) is before today" in e for e in _check(stale))   # each row checked


def test_CO_1_7_a_gap_holds_back_only_the_writes_and_rows_it_names_and_items_not_in_this_batch_are_no_gap():
    from bta.coordinator.checker import split
    one, _ = _batch(3, "site-editor-1")
    two, _ = _batch(2, "site-editor-2")
    go, held, rows = split([one, two], [{"writes": ["site-editor-1: item 1"]}])
    assert held == [] and rows == {"site-editor-1": ["item 1"]}
    assert [r.item for r in go[0].rows] == ["item 0", "item 2"] and go[1] == two
    go, held, _ = split([one, two], [{"writes": ["site-editor-2"]}])
    assert go == [one] and held == ["site-editor-2"]
    go, held, _ = split([one, two], [{"writes": []}])   # a gap that names no write holds them all
    assert go == [] and held == ["site-editor-1", "site-editor-2"]
    go, held, _ = split([one], [{"writes": ["site-editor-1: an item it doesn't have"]}])
    assert go == [] and held == ["site-editor-1"]
    text = (Path(__file__).parents[1] / "bta" / "prompts" / "checker.md").read_text()
    assert "items these writes don't cover aren't a gap here" in text


def test_CO_1_7_a_writes_gap_holds_back_only_its_rows_and_the_rest_go(fake):
    from bta.coordinator.checker import CheckVerdict, Gap
    db.init()
    b, _ = _batch(3)
    fake.responses["CheckVerdict"] = CheckVerdict(checked="c", gaps=[
        Gap(what="item 1's value has no evidence", kind="no_evidence", why="no finding", writes=["site-editor-1: item 1"])])
    co = loop.Coordinator(loop.submit("a task", "alice"))
    launch, reports = asyncio.run(co._check_writes(_decision(launch=[b]), 1))
    assert [r.item for r in launch[0].rows] == ["item 0", "item 2"]
    assert reports[0]["rows_held_back"] == {"site-editor-1": ["item 1"]} and "held_back" not in reports[0]
    assert "item 1:" in fake.calls[-1][1] and "rows, one per item" in fake.calls[-1][1]   # the checker saw each row


def test_CO_4_a_writer_with_several_rows_is_told_each_item_and_each_saved_change_is_kept_with_its_row():
    b, p = _batch(3)
    text = workers._write_text(b, p, hold=False)
    assert "3 rows" in text and "for each, find that item" in text and "name each row's item" in text
    assert '"item": "item 2"' in workers._row_text(b)
    assert workers._row_of(b, "Saved item 2: k = v2", 0, 1) == {"item": "item 2", "k": "v2"}   # named
    assert workers._row_of(b, "saved", 1, 3) == {"item": "item 1", "k": "v1"}                  # one per row
    assert len(workers._row_of(b, "saved", 0, 2)["rows"]) == 3                                  # can't tell: all
    one = b.model_copy(update={"rows": [], "row": [Named(name="k", value="v")]})
    assert workers._row_of(one, "saved", 0, 1) == {"k": "v"}


def test_CO_4_a_value_picked_on_a_site_that_saves_on_pick_is_logged_as_it_happens_with_its_row(fake):
    from types import SimpleNamespace
    from browser_use.agent.views import ActionResult
    from bta.browser.executor import Guard, log_pick
    picked = []
    g = Guard(SimpleNamespace(emit=lambda *a, **k: None), 1, SimpleNamespace(name="s", id="s"), set(), [], "d")
    g.agent = SimpleNamespace(state=SimpleNamespace(last_model_output=SimpleNamespace(next_goal="the goal")))
    log_pick(g, "click", {}, "Value A", {"role": "option"}, ActionResult())
    assert picked == []                                       # nothing listens: not a writer that saves on pick
    g.on_pick = lambda value, goal: picked.append((value, goal))
    log_pick(g, "click", {}, "Value A", {"role": "option"}, ActionResult())
    log_pick(g, "click", {}, "Open", {"role": "button"}, ActionResult())          # not a pick
    log_pick(g, "click", {}, "Value B", {"role": "option"}, ActionResult(error="no such element"))   # didn't happen
    log_pick(g, "select_dropdown", {"text": "Value C"}, "", {}, ActionResult())
    assert picked == [("Value A", "the goal"), ("Value C", "the goal")]
    b, _ = _batch(3)
    assert workers._row_named(b, "Select v1 for the item 1 row")["item"] == "item 1"
    assert "rows" in workers._row_named(b, "Select v1 for the row")              # can't tell which: all rows


def test_CO_4_a_writer_cut_off_before_its_report_has_what_code_logged_in_its_report(fake):
    db.init()
    run_id = loop.submit("a task", "alice")
    co = loop.Coordinator(run_id)
    sub = store.new_subagent(run_id, 1, "site-editor-1", "site-editor", "act", {}, [])
    other = store.new_subagent(run_id, 1, "site-editor-2", "site-editor", "act", {}, [])
    store.add_write(run_id, sub["id"], "P", "site", {"k": "v"}, "picked 'v'", False, "from the action, unverified")
    store.add_write(run_id, other["id"], "P", "site", {"k": "w"}, "picked 'w'", False, "from the action, unverified")
    assert co._wrote(sub) == {"wrote": [{"description": "picked 'v'", "verified": False}]}
    assert co._wrote(store.new_subagent(run_id, 1, "site-editor-3", "site-editor", "act", {}, [])) == {}


def test_CO_4_a_subagent_the_runs_stop_cuts_off_passes_on_its_last_note_also_when_the_run_is_resumed(fake):
    db.init()
    run_id = loop.submit("a task", "alice")
    co = loop.Coordinator(run_id)
    sub = store.new_subagent(run_id, 1, "site-editor-1", "site-editor", "act", {}, [])
    for i, note in enumerate(["first look", "items 1 and 2 already show their values"], 1):
        db.add_agent_step(run_id, sub["seq"], {"step": i, "data": {"memory": note}})
    assert co._cut_off(sub) == {"notes": "items 1 and 2 already show their values"}
    # cut off by code that didn't keep the note yet: a resume adds it
    store.end_subagent(sub["id"], "stopped", {"ref": "site-editor-1", "status": "stopped", "final": "budget"}, 0)
    db.update("runs", {"id": run_id}, status="stopped")
    loop.resume(run_id)
    [after] = store.subagents(run_id)
    assert after["report"]["notes"] == "items 1 and 2 already show their values"
    assert after["report"]["final"] == "budget"


def test_GA_3_5_a_writer_with_several_rows_may_do_the_same_actions_once_per_row_but_not_go_back_and_forth():
    from bta.safety.guardrails import LoopDetector
    per_row = ["click:field", "click:option-{}", "click:other", "pick:{}", "check:{}"]
    loop = LoopDetector(same_action=3, no_change=99, window=8)
    assert all(loop.record(a.format(row), True) is None for row in range(10) for a in per_row)
    loop = LoopDetector(same_action=3, no_change=99, window=8)  # search, scroll, clear, again: within a few actions
    cycle = ["type:search a", "scroll", "click:clear", "type:search b", "scroll", "click:clear"]
    assert "fallback" in [loop.record(a, True) for a in cycle * 2]


def test_CO_1_7_writes_with_no_gap_go_out(fake):
    db.init()
    p = next(p for p in catalog.load().write_permissions if p.actions == ["submit"])
    w = Brief(ref="site-editor-1", type="site-editor", goal="write x", done_when="x shows", site_id=p.target,
              write_permission=p.name, row=[Named(name="k", value="v")], precedent_level="a record or lesson",
              precedent_from="record 1")
    co = loop.Coordinator(loop.submit("a task", "alice"))
    launch, reports = asyncio.run(co._check_writes(_decision(launch=[w]), 1))
    assert launch == [w] and reports[0]["gaps"] == [] and "held_back" not in reports[0]


@pytest.mark.parametrize("held", [True, False])
def test_CO_4_a_writer_reports_what_the_site_saved_and_code_logs_it_and_flags_a_broken_hold(fake, monkeypatch, held):
    from types import SimpleNamespace
    from pydantic import ValidationError
    from bta.browser import executor, login
    db.init()
    with pytest.raises(ValidationError):  # a writer must say what it changed, even if nothing
        workers.WriteOutput(rows=[])
    p = next(p for p in catalog.load().write_permissions if p.actions == ["submit"])
    w = Brief(ref="site-editor-1", type="site-editor", goal="write x", done_when="x shows", site_id=p.target,
              write_permission=p.name, row=[Named(name="k", value="v")], precedent_level="a record or lesson",
              precedent_from="record 1")

    async def nothing(*a, **k):
        return None

    async def no_files(*a, **k):
        return []

    async def fake_browser(self):
        self.ctx.runtime = SimpleNamespace(goto=nothing, downloads=set, new_downloads=no_files)

    async def saves_on_pick(ctx, guard, task, out_model, **kw):  # no control code watches saved the value
        assert "changed" in out_model.model_fields
        guard.output = {"rows": [], "missing": [], "changed": [{"what": "label set to v", "evidence": "item page"}]}
        return [], ""
    monkeypatch.setattr(loop.Coordinator, "site_browser", fake_browser)
    monkeypatch.setattr(login, "ensure_session", nothing)
    monkeypatch.setattr(executor, "run_agent", saves_on_pick)
    fake.responses["Decision"] = [_decision(launch=[w]), _decision(finish="done", answer="prepared x")]
    run_id = loop.submit("a task", "alice", hold_writes=held)
    rep = asyncio.run(loop.execute(run_id))
    [write] = store.writes(run_id)
    assert write["description"] == "label set to v" and write["reported"] and not write["verified"]
    assert bool(write["broke_hold"]) == held
    report = next(s["report"] for s in store.subagents(run_id) if s["ref"] == "site-editor-1")
    assert report["changed"] == [{"what": "label set to v", "evidence": "item page"}]
    assert ("broke_hold" in report) == held
    finish_check = next(s for s in store.subagents(run_id) if s["ref"] == "checker-2")
    assert "label set to v" in finish_check["brief_text"]
    assert ("SAVED ALTHOUGH WRITES WERE HELD" in finish_check["brief_text"]) == held
    assert ("although writes were held" in rep["answer"] and "label set to v" in rep["answer"]) == held


@pytest.mark.parametrize("who, saved, written", [("reader", True, 0), ("writer", False, 0), ("writer", True, 1)])
def test_CO_4_an_irreversible_click_is_a_write_only_when_a_writer_saved_it(fake, monkeypatch, who, saved, written):
    from types import SimpleNamespace
    from bta.browser import executor, login
    db.init()
    p = next(p for p in catalog.load().write_permissions if p.actions == ["submit"])
    if who == "writer":
        b = Brief(ref="site-editor-1", type="site-editor", goal="write x", done_when="x shows", site_id=p.target,
                  write_permission=p.name, row=[Named(name="k", value="v")], precedent_level="a record or lesson",
                  precedent_from="record 1")
    else:
        b = Brief(ref="site-reader-1", type="site-reader", goal="read x", done_when="x is known", site_id=p.target)

    async def nothing(*a, **k):
        return None

    async def no_files(*a, **k):
        return []

    async def fake_browser(self):
        self.ctx.runtime = SimpleNamespace(goto=nothing, downloads=set, new_downloads=no_files)

    async def clicks_final_button(ctx, guard, task, out_model, **kw):
        ctx.record_irreversible(guard.idx, None, "Clicked the final button", saved, "the page after it")
        guard.output = {"rows": [], "missing": [], **({"changed": []} if who == "writer" else {})}
        return [], ""
    monkeypatch.setattr(loop.Coordinator, "site_browser", fake_browser)
    monkeypatch.setattr(login, "ensure_session", nothing)
    monkeypatch.setattr(executor, "run_agent", clicks_final_button)
    fake.responses["Decision"] = [_decision(launch=[b]), _decision(finish="done", answer="x")]
    run_id = loop.submit("a task", "alice")
    asyncio.run(loop.execute(run_id))
    assert len(store.writes(run_id)) == written
    attempts = [e for e in db.query("SELECT * FROM events WHERE run_id = ?", run_id) if e["type"] == "attempt"]
    assert len(attempts) == 1 - written
    report = next(s["report"] for s in store.subagents(run_id) if s["ref"] == b.ref)
    assert ("unconfirmed" in report) == (who == "writer" and not saved)


def test_CO_4_a_writer_reports_rows_it_found_already_done_and_the_coordinator_sees_them(fake, monkeypatch):
    from types import SimpleNamespace
    from bta.browser import executor, login
    db.init()
    p = next(p for p in catalog.load().write_permissions if p.actions == ["submit"])
    w = Brief(ref="site-editor-1", type="site-editor", goal="write x", done_when="x shows", site_id=p.target,
              write_permission=p.name, row=[Named(name="k", value="v")], precedent_level="a record or lesson",
              precedent_from="record 1")

    async def nothing(*a, **k):
        return None

    async def no_files(*a, **k):
        return []

    async def fake_browser(self):
        self.ctx.runtime = SimpleNamespace(goto=nothing, downloads=set, new_downloads=no_files)

    async def found_done(ctx, guard, task, out_model, **kw):
        assert "already_done" in out_model.model_fields
        guard.output = {"rows": [], "missing": [], "changed": [],
                        "already_done": [{"what": "item x shows k: v", "evidence": "item page"}]}
        return [], ""
    monkeypatch.setattr(loop.Coordinator, "site_browser", fake_browser)
    monkeypatch.setattr(login, "ensure_session", nothing)
    monkeypatch.setattr(executor, "run_agent", found_done)
    fake.responses["Decision"] = [_decision(launch=[w]), _decision(finish="done", answer="x was already done")]
    run_id = loop.submit("a task", "alice")
    asyncio.run(loop.execute(run_id))
    assert store.writes(run_id) == []  # nothing was written
    report = next(s["report"] for s in store.subagents(run_id) if s["ref"] == "site-editor-1")
    assert report["already_done"] == [{"what": "item x shows k: v", "evidence": "item page"}]
    finish_check = next(s for s in store.subagents(run_id) if s["ref"] == "checker-2")
    assert "item x shows k: v" in finish_check["brief_text"]


def _q(text="which label for x?", guess="label k"):
    return loop.Question(question=text, looked_at="the records and the lessons", best_guess=guess)


def test_CO_1_5_a_question_says_what_was_checked_and_the_best_guess_and_must_say_what_was_checked(fake):
    db.init()
    with pytest.raises(ValueError):
        loop.Question(question="which?", looked_at="")
    fake.responses["Decision"] = [_decision(ask=[_q(), _q("which date for y?", "")])]
    run_id = loop.submit("a task", "alice")
    out = asyncio.run(loop.execute(run_id))
    q = db.one("SELECT * FROM questions WHERE run_id = ?", run_id)
    assert len(q["items"]) == 2  # asked together, in one round
    first = q["items"][0]["text"]
    assert "which label for x?" in first and "best guess: label k" in first and "the records and the lessons" in first
    assert out["questions"][0] == first


def test_CO_1_5_an_answer_is_kept_as_a_lesson_at_once_and_a_later_run_sees_it_first(fake):
    from bta.knowledge import lessons
    db.init()
    first = loop.submit("label the rows of payee alpha", "alice")
    lessons.keep("default", first, "learner-1", "Rows of payee alpha are mostly labeled K-b (6 of 9 rows)", "f.csv")
    fake.responses["Decision"] = [_decision(ask=[_q("which label for payee alpha?", "K-b")])]
    asyncio.run(loop.execute(first))
    loop.answer(first, ["K-a, always"])
    kept = [r for r in lessons.active("default") if r["source"] == lessons.REQUESTER]
    assert len(kept) == 1 and "payee alpha" in kept[0]["lesson"] and "K-a, always" in kept[0]["lesson"]
    assert "best guess offered: K-b" in kept[0]["lesson"]
    db.update("runs", {"id": first}, status="completed")
    shown = loop.Coordinator(loop.submit("label the rows of payee alpha", "alice"))._knowledge_text()
    assert shown.index("K-a, always") < shown.index("6 of 9 rows")  # the requester's word before a pattern
    assert "the requester's own answer" in shown


def test_CO_1_5_once_the_question_rounds_are_used_the_run_goes_on_without_asking(fake):
    db.init()
    rounds = catalog.load().budgets.question_rounds
    fake.responses["Decision"] = [_decision(ask=[_q()]) for _ in range(rounds + 1)] + [
        _decision(finish="cannot", answer="stopped")]
    run_id = loop.submit("a task", "alice")
    for _ in range(rounds):
        assert asyncio.run(loop.execute(run_id))["status"] == "waiting_for_answer"
        loop.answer(run_id, ["yes"])
    rep = asyncio.run(loop.execute(run_id))
    assert rep["engine"] == "coordinator"  # it finished: no third stop
    assert db.one("SELECT COUNT(*) n FROM questions WHERE run_id = ?", run_id)["n"] == rounds
    assert "question rounds are used" in store.turns(run_id)[-1]["shown_user"]


def test_CO_1_5_best_guesses_are_shown_to_the_checker_and_always_to_the_requester_at_the_finish(fake):
    db.init()
    fake.responses["Decision"] = [
        _decision(assumed=["item x labeled K-a: its payee's other rows are"]),
        _decision(finish="done", answer="all labeled", assumed=["item x labeled K-a: its payee's other rows are"])]
    run_id = loop.submit("a task", "alice")
    rep = asyncio.run(loop.execute(run_id))
    assert rep["assumed"] == ["item x labeled K-a: its payee's other rows are"]  # once, however often it's named
    assert rep["answer"].startswith("all labeled") and "Best guesses to check" in rep["answer"]
    checker_brief = next(s for s in store.subagents(run_id) if s["type"] == "checker")["brief_text"]
    assert "item x labeled K-a" in checker_brief


def test_CO_1_7_the_checker_sees_the_requesters_answers_and_which_writes_are_undoable(fake):
    db.init()
    undo = next(p for p in catalog.load().write_permissions if p.undoable)
    w = Brief(ref="site-editor-1", type="site-editor", goal="label x", done_when="x shows", site_id=undo.target,
              write_permission=undo.name, row=[Named(name="k", value="v")], precedent_level="a record or lesson",
              precedent_from="the requester's answer")
    fake.responses["Decision"] = [_decision(ask=[_q()])]
    run_id = loop.submit("a task", "alice")
    asyncio.run(loop.execute(run_id))
    loop.answer(run_id, ["K-z for every one"])
    co = loop.Coordinator(run_id)
    asyncio.run(co._check_writes(_decision(launch=[w]), 2))
    brief = next(s for s in store.subagents(run_id) if s["type"] == "checker")["brief_text"]
    assert "A: K-z for every one" in brief and f"'{undo.name}' (undoable)" in brief


def test_CO_3_4_lessons_sharing_a_distinctive_word_with_what_the_run_found_are_shown_whatever_the_task_says(fake):
    from bta.knowledge import lessons
    db.init()
    old = loop.submit("an earlier task", "alice")
    lessons.keep("default", old, "learner-1", "Payments to zeta-corp get K-q (5 of 5 seen)", "f.csv")
    for i in range(12):  # common words, in every lesson, don't count
        lessons.keep("default", old, "learner-1", f"Rows of kind {i} carry label number {i}", "f.csv")
    db.update("runs", {"id": old}, status="completed")
    run_id = loop.submit("label this month's rows", "alice")
    co = loop.Coordinator(run_id)
    assert "zeta-corp" not in co._knowledge_text()
    store.add_fact(run_id, "row 4 is a payment to zeta-corp of 12.00", by="site-reader-1", evidence="page /rows",
                   status="reported")
    assert "zeta-corp get K-q" in co._knowledge_text()


def test_CO_a_run_stopped_by_its_token_budget_resumes_with_its_budget_again(fake):
    db.init()
    run_id = loop.submit("a task", "alice")
    ceiling = loop.Coordinator(run_id).ctx.meter.ceiling
    db.update("runs", {"id": run_id}, status="stopped", stop_reason="budget_tokens", tokens=ceiling + 5)
    assert loop.Coordinator(run_id).ctx.meter.exceeded
    loop.resume(run_id)
    meter = loop.Coordinator(run_id).ctx.meter
    assert not meter.exceeded and meter.ceiling - meter.used == ceiling
    with pytest.raises(ValueError):
        loop.resume(run_id)  # only a stopped run


def test_CO_2_5_steps_to_use_are_kept_only_when_taken_and_each_gets_its_page():
    from types import SimpleNamespace
    from bta.browser import executor
    g = SimpleNamespace(taken=[])
    executor.took(g, "navigate", {"url": "https://s.example/list"}, "", {}, "https://s.example/", False)
    executor.took(g, "click", {}, "Open the item form for row...", {}, "https://s.example/list?q=1", False)
    executor.took(g, "input", {"text": "value a"}, "", {"aria-label": "Field one"}, "https://s.example/form", False)
    executor.took(g, "click", {}, "choice b", {"role": "option"}, "https://s.example/form", False)
    executor.took(g, "click", {}, "Save it", {}, "https://s.example/form", True)
    executor.took(g, "click", {}, "", {"type": "checkbox", "id": "TickThisBox"}, "https://s.example/form", False)
    executor.took(g, "scroll", {}, "", {}, "https://s.example/form", False)  # not a step
    assert [t["verb"] for t in g.taken] == ["open", "click", "type", "pick", "submit", "click"]
    assert g.taken[5]["text"] == "TickThisBox"   # no text of its own: its id
    assert g.taken[2]["field"] == "Field one" and g.taken[1]["page"] == "s.example/list"
    reported = [{"verb": "open", "text": "https://s.example/list"},
                {"verb": "click", "text": "Open the item form for row 12"},  # its log cut the label short
                {"verb": "type", "text": "value a"},
                {"verb": "pick", "text": "choice b"},
                {"verb": "click", "text": "a control it never pressed"},     # not taken: left out
                {"verb": "type", "text": "a value it never typed"},           # not taken: left out
                {"verb": "submit", "text": "Save it"},
                {"verb": "click", "text": "Tick this box?"}]                  # its label as the page shows it
    kept, left_out = workers.checked_actions(reported, g.taken)
    assert [(s["verb"], s["text"]) for s in kept] == [
        ("open", "https://s.example/list"), ("click", "Open the item form for row 12"), ("type", "value a"),
        ("pick", "choice b"), ("submit", "Save it"), ("click", "Tick this box?")]
    assert kept[2] == {"verb": "type", "text": "value a", "page": "s.example/form", "field": "Field one"}
    assert left_out == 2


def test_CO_2_5_a_report_has_the_checked_steps_to_use_and_one_without_them_has_its_route(fake, monkeypatch):
    from types import SimpleNamespace
    from bta.browser import executor, login
    db.init()
    r1 = Brief(ref="site-reader-1", type="site-reader", goal="read x", done_when="x is read", site_id=_site())
    r2 = Brief(ref="site-reader-2", type="site-reader", goal="read y", done_when="y is read", site_id=_site())

    async def nothing(*a, **k):
        return None

    async def no_files(*a, **k):
        return []

    async def fake_browser(self):
        self.ctx.runtime = SimpleNamespace(goto=nothing, downloads=set, new_downloads=no_files)

    async def read(ctx, guard, task, out_model, **kw):
        assert "actions" in out_model.model_fields
        guard.taken = [{"verb": "click", "text": "Records", "field": "", "page": "s.example/home"}]
        steps = [{"verb": "click", "text": "Records"}, {"verb": "click", "text": "Never pressed"}]
        guard.output = {"rows": [{"fact": "x is 1", "evidence": "records page"}], "missing": [],
                        "actions": steps if "read x" in task else []}
        return guard.output["rows"], ""
    monkeypatch.setattr(loop.Coordinator, "site_browser", fake_browser)
    monkeypatch.setattr(login, "ensure_session", nothing)
    monkeypatch.setattr(executor, "run_agent", read)
    fake.responses["Decision"] = [_decision(launch=[r1, r2]), _decision(finish="done", answer="x is 1")]
    run_id = loop.submit("a task", "alice")
    asyncio.run(loop.execute(run_id))
    reports = {s["ref"]: s["report"] for s in store.subagents(run_id)}
    assert reports["site-reader-1"]["actions"] == [{"verb": "click", "text": "Records", "page": "s.example/home"}]
    assert reports["site-reader-1"]["actions_left_out"] == 1 and "route" not in reports["site-reader-1"]
    assert "actions" not in reports["site-reader-2"] and "route" in reports["site-reader-2"]
