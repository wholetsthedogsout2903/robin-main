"""The run's memory (BK-9.5, BK-9.6) and answering its own questions first (TE-2.3e). Opaque values only."""

import pytest

from bta import db
from bta.config import agent_and_role
from bta.engine import learning, questions
from bta.engine.planner import Plan, QuestionItem
from bta.engine.self_answer import SelfAnswer, SelfAnswers
from bta.knowledge import memory


def _keep(run_id, idx, source, about, fact, agent_id=None):
    agent, _ = agent_and_role()
    return memory.keep(run_id, agent_id or agent.id, agent.customer_id, idx, source, about, fact)


def test_BK_9_5_a_run_keeps_what_it_learns_once_and_scrubbed(make_ctx):
    ctx = make_ctx()
    assert _keep(ctx.run_id, 0, "reading", "page P", "value Q7 is 31.40")
    assert _keep(ctx.run_id, 0, "reading", "page P", "value Q7 is 31.40") is None  # kept once
    _keep(ctx.run_id, 1, "note", "R", "the password: hunter2XYZ")
    assert _keep(ctx.run_id, 1, "nonsense", "R", "x") is None
    facts = [e["fact"] for e in memory.entries(ctx.run_id)]
    assert len(facts) == 2 and not any("hunter2XYZ" in f for f in facts)  # CR-2.2


def test_BK_9_6_recall_reads_this_run_then_the_agents_earlier_runs_and_never_another_agent(make_ctx):
    earlier, now = make_ctx(), make_ctx()
    _keep(earlier.run_id, 0, "output", "step 1", "zeta code is K-9")
    _keep(now.run_id, 0, "output", "step 1", "zeta code is K-10")
    _keep(make_ctx().run_id, 0, "output", "step 1", "zeta code is K-11", agent_id="someone-else")
    old = _keep(make_ctx().run_id, 0, "output", "step 1", "zeta code is K-12")
    db.execute("UPDATE run_memory SET created_at = ? WHERE id = ?", db.now() - 400 * 86400, old)
    found = [r["fact"] for r in memory.recall(now.agent.id, now.run_id, "zeta code")]
    assert found == ["zeta code is K-10", "zeta code is K-9"]  # this run first; no other agent; not past the window
    text = memory.text(memory.recall(now.agent.id, now.run_id, "zeta code"), now.run_id)
    assert "this run, step 1, output" in text and "an earlier run" in text


async def test_BK_9_5_every_steps_output_is_kept_and_a_later_discover_step_sees_and_uses_it(make_ctx, fake_llm,
                                                                                         monkeypatch):
    """A later step needn't be wired to an earlier one to know what it found (TE-2.16b still gates the write)."""
    from bta.engine import orchestrator
    from bta.engine.orchestrator import Turn, _discover
    from tests.test_discover import _step
    ctx = make_ctx()
    first = _step(kind="calculate", goal="find the total")
    plan = Plan(status="ok", subtasks=[first, _step()])
    for i in (0, 1):
        db.execute("INSERT INTO subtasks (run_id, idx, kind, goal, status) VALUES (?, ?, 'discover', 'g', 'pending')",
                   ctx.run_id, i)

    async def found_total(t):
        return [{"item": "A-1", "total": "31.40"}], {"passed": True}
    monkeypatch.setitem(orchestrator.STEP_AGENTS, "calculate", found_total)
    await orchestrator._run_subtask(ctx, plan, 0, first, [], [])
    assert [e["source"] for e in memory.entries(ctx.run_id)] == ["output"]

    fake_llm.responses["Turn"] = [Turn(action="stage", rows=[{"values": [{"name": "item", "value": "A-1"},
                                                                         {"name": "amount", "value": "31.40"}],
                                                              "basis": "step 1's total"}]),
                                  Turn(action="finish", answer="done")]
    rows, _ = await _discover(ctx, plan, 1, plan.subtasks[1], [], [], {"rows": {}})
    [(_, sent)] = [c for c in fake_llm.calls if c[0] == "Turn"][:1]
    assert "What this run knows so far" in sent and "31.40" in sent
    assert rows[0]["amount"] == "31.40"  # a value an earlier step read counts as read (TE-2.7)


async def test_BK_9_6_steps_recall_and_the_browser_agent_has_recall(make_ctx, fake_llm):
    from types import SimpleNamespace

    from bta.browser.executor import GuardedTools
    from bta.engine.orchestrator import Turn, _discover
    from tests.test_discover import _step
    earlier, ctx = make_ctx(), make_ctx()
    _keep(earlier.run_id, 0, "reading", "page P", "the omega form lives under Folder 3")
    db.execute("INSERT INTO subtasks (run_id, idx, kind, goal, status) VALUES (?, 0, 'discover', 'g', 'running')",
               ctx.run_id)
    fake_llm.responses["Turn"] = [Turn(action="recall", query="omega form"), Turn(action="finish", answer="done")]
    await _discover(ctx, None, 0, _step(output_fields=[{"name": "finding", "type": "string"}]), [], [], {"rows": {}})
    sent = [t for k, t in fake_llm.calls if k == "Turn"]
    assert "Folder 3" in sent[1] and ctx.flags["recalls"] == 1
    guard = SimpleNamespace(ctx=ctx, idx=0, site=SimpleNamespace(id="ledger"), read_only=True)
    assert "recall" in GuardedTools(guard).registry.registry.actions
    assert "refused" in learning.recall(ctx, 0, "the password: hunter2XYZ")  # GA-3.9


def test_BK_9_5_the_browse_task_carries_the_runs_memory():
    from bta.config import site_profiles
    from bta.engine.steps.browse import _task_text
    from tests.test_discover import _step
    site = site_profiles()["ledger"]
    assert "What this run knows so far" in _task_text(_step(kind="browse"), None, [], [], site, known="- X: 31.40")
    assert "What this run knows so far" not in _task_text(_step(kind="browse"), None, [], [], site)


def test_BK_9_5_answers_to_questions_are_kept(make_ctx):
    ctx = make_ctx()
    questions.ask(ctx.run_id, [QuestionItem(text="Which one is meant?", resolves="it")])
    questions.answer(ctx.run_id, ctx.user_id, ["the second one"])
    [e] = memory.entries(ctx.run_id)
    assert (e["source"], e["about"], e["fact"]) == ("answer", "Which one is meant?", "the second one")


# --- answering its own questions first (TE-2.3e) -------------------------------------------------------------------

def test_TE_2_3e_every_source_is_checked(make_ctx, tmp_path):
    from bta.accounts import credentials
    from bta.knowledge import inbox
    from bta.knowledge import user as knowledge
    from bta.engine import self_answer
    from bta.tools import files
    from tests.test_policy import _seed_place
    ctx = make_ctx()
    _seed_place()                                                          # a record: Alpha, 1 Opaque Rd
    _keep(make_ctx().run_id, 0, "output", "step 1", "Alpha gate code is on the left")
    knowledge.save(ctx.user_id, "Alpha visits", "procedure", [], "Alpha visits start at the side door")
    inbox.push(ctx.agent.customer_id, ctx.agent.id, None, None, "business", "Alpha has a blue door", "Alpha", "page")
    (tmp_path / "alpha-form.pdf").write_bytes(b"%PDF-1.4 opaque")
    files.add(ctx.agent.customer_id, str(tmp_path / "alpha-form.pdf"), None, "admin")
    credentials.save(ctx.agent.id, "ledger@Second", "user-x", "pw-opaque-1", None, "store", "test")
    prior = make_ctx()
    questions.ask(prior.run_id, [QuestionItem(text="Where is Alpha's meter?", resolves="it")])
    questions.answer(prior.run_id, prior.user_id, ["behind Alpha's shed"])
    got = " | ".join(f"{w}: {t}" for w, t in self_answer.gather(ctx, "Alpha ledger", ["ledger"]))
    for expected in ("gate code", "1 Opaque Rd", "side door", "blue door", "alpha-form.pdf", "logins Second",
                     "behind Alpha's shed"):
        assert expected in got, expected
    assert "pw-opaque-1" not in got  # a login's label, never its secret (CR-2.2)


def _asking(question="Which login holds item Z?"):
    return Plan(status="needs_info", questions=[QuestionItem(text=question, resolves="the login")])


async def test_TE_2_3e_the_planner_doesnt_ask_what_its_sources_answer(make_ctx, fake_llm):
    from bta.engine.orchestrator import _plan
    ctx = make_ctx(prompt="do the task for item Z")
    _keep(make_ctx().run_id, 0, "output", "step 1", "item Z is under the login Second")
    fake_llm.responses["Plan"] = [_asking(), _asking("Is it fine to go ahead today?")]
    fake_llm.responses["SelfAnswers"] = SelfAnswers(items=[SelfAnswer(question=1, answer="Second", facts=["F1"])])
    with pytest.raises(questions.AskQuestions) as asked:
        await _plan(ctx, "do the task for item Z", [])
    assert [q.text for q in asked.value.items] == ["Is it fine to go ahead today?"]  # only what no source holds
    [found] = db.get_run(ctx.run_id)["answers"]
    assert found["answer"] == "Second" and "earlier run" in found["source"]
    replanned = [t for k, t in fake_llm.calls if k == "Plan"][1]
    assert "found by the agent itself" in replanned and "Second" in replanned
    assert len([k for k, _ in fake_llm.calls if k == "SelfAnswers"]) == 1  # checked once per planning


async def test_TE_2_3e_an_answer_that_cites_no_given_fact_is_never_used(make_ctx, fake_llm):
    from bta.engine.orchestrator import _plan
    ctx = make_ctx()
    fake_llm.responses["Plan"] = _asking()
    fake_llm.responses["SelfAnswers"] = SelfAnswers(items=[SelfAnswer(question=1, answer="Second", facts=["F99"])])
    with pytest.raises(questions.AskQuestions) as asked:
        await _plan(ctx, "do the task", [])
    assert [q.text for q in asked.value.items] == ["Which login holds item Z?"]
    assert not db.get_run(ctx.run_id)["answers"]


async def test_TE_2_3e_a_question_a_site_could_show_is_found_out_not_asked(make_ctx, fake_llm):
    from bta.engine.orchestrator import _plan
    ctx = make_ctx()
    fake_llm.responses["Plan"] = [_asking(), _asking()]
    fake_llm.responses["SelfAnswers"] = SelfAnswers(items=[SelfAnswer(question=1, site="ledger")])
    with pytest.raises(Exception):
        await _plan(ctx, "do the task", [])
    replanned = [t for k, t in fake_llm.calls if k == "Plan"][1]
    assert "You were about to ask these" in replanned and "Which login holds item Z? (from ledger)" in replanned


async def test_TE_2_3e_a_discover_step_doesnt_ask_what_its_sources_answer(make_ctx, fake_llm):
    from bta.engine.orchestrator import Turn, _discover
    from tests.test_discover import _step
    ctx = make_ctx()
    db.execute("INSERT INTO subtasks (run_id, idx, kind, goal, status) VALUES (?, 0, 'discover', 'g', 'running')",
               ctx.run_id)
    fake_llm.responses["Turn"] = [Turn(action="ask", questions=[QuestionItem(text="What is item Z's code?", resolves="it")]),
                                  Turn(action="finish", answer="done")]
    fake_llm.responses["SelfAnswers"] = SelfAnswers(items=[SelfAnswer(question=1, answer="K-9", facts=["F1"])])
    _keep(make_ctx().run_id, 0, "output", "step 1", "item Z code is K-9")
    await _discover(ctx, None, 0, _step(output_fields=[{"name": "finding", "type": "string"}]), [], [], {"rows": {}})
    assert questions.pending(ctx.run_id) is None
    sent = [t for k, t in fake_llm.calls if k == "Turn"]
    assert "code found these answers in your sources" in sent[1] and "K-9" in sent[1]


def test_BK_9_5_the_report_says_what_the_run_kept(make_ctx):
    from bta.engine import report
    ctx = make_ctx()
    _keep(ctx.run_id, 0, "output", "step 1", "no rows")
    ctx.flags.update({"recalls": 2, "self_answered": [{"question": "Q?", "answer": "A", "source": "S"}]})
    ctx.save_flags()
    rep = report.build(ctx.run_id)
    assert rep["memory"] == {"output": 1} and rep["recalls"] == 2
    assert "Answered its own question “Q?” from S: A" in report.as_text(rep)
    assert "Kept in the run's memory: 1 output; recalled 2 time(s)" in report.as_text(rep)
