"""UO-1.2b: each browser step's reasoning, actions, results, page, time and tokens are kept in the run log, as the
step ends, scrubbed of secrets, and removed with the run's other logs (NF-2)."""

import asyncio
import logging
from types import SimpleNamespace

import pytest

from bta import db
from bta.browser import executor, steps
from bta.engine.run_context import StopRun


class FakeAction:
    def __init__(self, **kw):
        self.kw = kw

    def model_dump(self, exclude_none=False):
        return self.kw


def history_item(n, memory="kept a note", error=None, url="https://x.example.test/list"):
    return SimpleNamespace(
        model_output=SimpleNamespace(thinking="looking for the list", evaluation_previous_goal="Success",
                                     memory=memory, next_goal=f"goal {n}", current_plan_item=0, plan_update=None,
                                     action=[FakeAction(click={"index": n})]),
        result=[SimpleNamespace(extracted_content=f"read {n}", error=error, long_term_memory=None, is_done=False)],
        state=SimpleNamespace(url=url, title="List"),
        metadata=SimpleNamespace(step_number=n, step_start_time=100.0, step_end_time=101.5),
    )


def test_UO_1_2b_a_step_record_keeps_reasoning_actions_results_page_and_time_and_scrubs_secrets():
    step = steps.record(history_item(3, memory="password: hunter2hunter2"), tokens=1234, screenshot_ref="r/0003.png",
                        plan=[SimpleNamespace(text="open the list", status="current")])
    d = step["data"]
    assert step["step"] == 3 and step["seconds"] == 1.5 and step["tokens"] == 1234
    assert step["url"] == "https://x.example.test/list" and step["screenshot_ref"] == "r/0003.png"
    assert d["thinking"] == "looking for the list" and d["next_goal"] == "goal 3" and d["evaluation_previous_goal"]
    assert d["actions"] == [{"click": {"index": 3}}] and d["results"] == [{"extracted_content": "read 3"}]
    assert d["plan"] == [{"text": "open the list", "status": "current"}]
    assert "hunter2" not in str(step)  # CR-2.2


def test_UO_1_2b_long_text_is_cut_and_a_step_with_no_model_output_still_keeps_its_result():
    item = SimpleNamespace(model_output=None, state=None, metadata=None,
                           result=[SimpleNamespace(extracted_content="x" * 9000, error="boom", long_term_memory=None)])
    step = steps.record(item)
    r = step["data"]["results"][0]
    assert r["error"] == "boom" and len(r["extracted_content"]) < 4100


class FakeAgent:
    """Stands in for Browser Use: calls the step hooks and grows its history the way the real loop does."""
    script: list = []
    told: dict = {}

    def __init__(self, **kw):
        self.history = SimpleNamespace(history=[])
        self.state = SimpleNamespace(plan=None)
        self.meter = None
        self._message_manager = SimpleNamespace(state=SimpleNamespace(history=SimpleNamespace(context_messages=[])))

    async def run(self, max_steps, on_step_start, on_step_end):
        for n, then in enumerate(self.script, start=1):
            await on_step_start(self)
            FakeAgent.ctx.meter.used += 100
            told = FakeAgent.told.get(n, [])  # the library adds these to the step's prompt, cleared each step
            self._message_manager.state.history.context_messages = [SimpleNamespace(text=t) for t in told]
            if told:
                logging.getLogger("browser_use.Agent").warning("repeated an action %d times", n)
            self.history.history.append(history_item(n))
            if then == "stop":
                raise StopRun("user_stop", "stopped mid-step")
            await on_step_end(self)
        return SimpleNamespace(is_done=lambda: True, final_result=lambda: "done", is_successful=lambda: True,
                               structured_output=None)


@pytest.fixture
def fake_browser_use(monkeypatch, make_ctx, fake_llm):
    ctx = make_ctx()

    async def nothing(*a, **k):
        return {"text": ""} if not a else None

    async def snap(idx, caption, login_url=None):
        return f"{ctx.run_id}/shot.png"

    ctx.runtime = SimpleNamespace(session=None, redact=nothing, page_text=nothing)
    ctx.snapshot = snap
    FakeAgent.ctx = ctx
    monkeypatch.setattr(executor, "Agent", FakeAgent)
    monkeypatch.setattr(executor, "GuardedTools", lambda guard: None)

    async def no_stop():
        return False

    guard = SimpleNamespace(read_only=True, idx=0, stop=None, should_stop=no_stop)
    return ctx, guard


def test_UO_1_2b_each_step_is_saved_as_it_ends_with_its_own_tokens(fake_browser_use):
    ctx, guard = fake_browser_use
    FakeAgent.script = ["ok", "ok", "ok"]
    asyncio.run(executor.run_agent(ctx, guard, "read the list", None))
    kept = db.agent_steps(ctx.run_id)
    assert [s["step"] for s in kept] == [1, 2, 3] and all(s["subtask_index"] == 0 for s in kept)
    assert [s["tokens"] for s in kept] == [100, 100, 100]
    assert kept[0]["screenshot_ref"] and kept[0]["data"]["next_goal"] == "goal 1"


def test_UO_1_2b_a_run_that_stops_mid_step_keeps_every_step_including_the_last(fake_browser_use):
    ctx, guard = fake_browser_use
    FakeAgent.script = ["ok", "stop"]
    with pytest.raises(StopRun):
        asyncio.run(executor.run_agent(ctx, guard, "read the list", None))
    assert [s["step"] for s in db.agent_steps(ctx.run_id)] == [1, 2]


def test_UO_1_2b_what_the_browser_library_tells_the_model_is_kept_with_its_step_and_its_warnings_as_events(
        fake_browser_use):
    ctx, guard = fake_browser_use
    FakeAgent.script, FakeAgent.told = ["ok", "ok"], {2: ["Heads up: you have repeated a similar action 5 times"]}
    try:
        asyncio.run(executor.run_agent(ctx, guard, "read the list", None))
    finally:
        FakeAgent.told = {}
    kept = db.agent_steps(ctx.run_id)
    assert "told" not in kept[0]["data"]
    assert kept[1]["data"]["told"] == ["Heads up: you have repeated a similar action 5 times"]
    warned = [e for e in db.events(ctx.run_id) if e["type"] == "browser_library"]
    assert [(e["subtask_index"], e["detail"]) for e in warned] == [(0, "warning: repeated an action 2 times")]
    logging.getLogger("browser_use.Agent").warning("from no agent of this run")  # outside a step: not kept
    assert len([e for e in db.events(ctx.run_id) if e["type"] == "browser_library"]) == 1


def test_UO_1_2b_NF_2_steps_are_removed_with_the_runs_other_logs(make_ctx):
    ctx = make_ctx()
    db.add_agent_step(ctx.run_id, 0, steps.record(history_item(1)))
    db.update("runs", {"id": ctx.run_id}, created_at=0)
    db.purge_expired(30)
    assert db.agent_steps(ctx.run_id) == []
