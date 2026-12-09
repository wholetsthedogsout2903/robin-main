"""Lessons (BK-9.1) and record lookups while working (BK-9.2): what any run learns is kept for every later run,
directly and whatever the run's outcome; agents look up the records their role may read. Neutral test pack and
opaque values only."""

import asyncio

import pytest

from bta import db
from bta.config import agent_and_role
from bta.knowledge import business, lessons

CUSTOMER = "default"


def change(op, collection, record=None, **fields):
    return business.Change(op=op, collection=collection, record=record, fields={k: str(v) for k, v in fields.items()})


def seed(*changes) -> list[str]:
    cs_id, issues = business.draft(CUSTOMER, list(changes), "mgr", None, {"source": "test"})
    assert not issues, issues
    return business.apply(cs_id, "mgr")


def test_BK_9_1_a_lesson_needs_evidence_never_holds_a_secret_isnt_kept_twice_and_a_restatement_replaces():
    db.init()
    with pytest.raises(lessons.LessonError, match="where it was seen"):
        lessons.keep(CUSTOMER, "r1", "a", "P has a side gate", "")
    with pytest.raises(lessons.LessonError, match="password"):
        lessons.keep(CUSTOMER, "r1", "a", "the password: hunter2XYZ", "page")
    a = lessons.keep(CUSTOMER, "r1", "a", "P has a side gate", "page /x")
    assert lessons.keep(CUSTOMER, "r2", "a", "p has a side gate", "page /y") == a  # the same lesson, another run
    b = lessons.keep(CUSTOMER, "r3", "a", "P has a side gate and a back door", "page /z")
    assert [r["id"] for r in lessons.active(CUSTOMER)] == [b]
    assert [r["lesson"] for r in lessons.recall(CUSTOMER, "side gate of P")] == ["P has a side gate and a back door"]
    assert lessons.recall(CUSTOMER, "nothing alike") == []


def test_BK_9_2_lookups_read_only_the_roles_collections_with_account_numbers_masked():
    seed(change("add", "place", name="Alpha", address="1 Opaque Rd"), change("add", "place", name="Beta"),
         change("add", "account", provider="Prov", reference="R-1", number="000011112222"))
    _, role = agent_and_role()
    found = business.look_up(CUSTOMER, role, "alpha address")
    assert found[0]["name"] == "Alpha" and found[0]["fields"]["address"] == "1 Opaque Rd" and found[0]["version"] == 1
    [acct] = business.look_up(CUSTOMER, role, "prov", "account")
    assert "2222" in acct["fields"]["number"] and "0000" not in acct["fields"]["number"]
    narrow = role.model_copy(update={"knowledge_collections": ["place"]})
    with pytest.raises(business.LookupRefused, match="can't read"):
        business.look_up(CUSTOMER, narrow, "prov", "account")
    assert all(f["collection"] == "place" for f in business.look_up(CUSTOMER, narrow, "prov"))


def _discover_ctx():
    from tests.test_discover import _ctx, _new_run
    run_id = _new_run()
    return run_id, _ctx(run_id)


def test_BK_9_2_BK_9_1_the_browser_agent_looks_up_and_remembers_and_neither_touches_the_page():
    from types import SimpleNamespace

    from bta.browser import site_map
    from bta.browser.executor import KNOWLEDGE_ACTIONS, GuardedTools, LookUp, Remember
    seed(change("add", "place", name="Alpha", address="1 Opaque Rd"))
    run_id, ctx = _discover_ctx()
    ctx.runtime = None
    guard = SimpleNamespace(ctx=ctx, idx=0, site=SimpleNamespace(id="ledger"), read_only=False)
    tools = GuardedTools(guard)
    actions = tools.registry.registry.actions
    assert {"look_up", "remember"} <= set(actions) <= set(actions) | KNOWLEDGE_ACTIONS  # consult only when allowed
    found = asyncio.run(actions["look_up"].function(params=LookUp(query="alpha")))
    assert "1 Opaque Rd" in found.extracted_content
    kept = asyncio.run(actions["remember"].function(params=Remember(
        fact="Alpha has a side gate", evidence="the listing page", about="Alpha")))
    assert "Kept for later runs" in kept.extracted_content
    assert [r["lesson"] for r in lessons.of_run(run_id)] == ["Alpha: Alpha has a side gate"]
    site = asyncio.run(actions["remember"].function(params=Remember(
        fact="lists open from the second tab", evidence="the items page", kind="site")))
    assert "Kept for later runs" in site.extracted_content
    assert "lists open from the second tab" in str(site_map.summary(ctx.agent.customer_id, "ledger"))


def test_BK_9_the_report_names_records_looked_up_and_lessons_kept():
    from bta.engine import report
    run_id, ctx = _discover_ctx()
    db.update("runs", {"id": run_id}, status="completed",
              flags={"lookups": [{"id": "x", "version": 2, "name": "Alpha", "collection": "place"}]})
    lessons.keep(CUSTOMER, run_id, "agent-1", "Alpha has a side gate", "page")
    text = report.as_text(report.build(run_id))
    assert "Records looked up: Alpha v2" in text and "Kept for later runs: Alpha has a side gate" in text


def test_BK_9_1_the_knowledge_page_shows_lessons():
    from fastapi.testclient import TestClient

    from bta.web import app as web
    from tests.test_security import login
    db.init()
    lessons.keep(CUSTOMER, None, "agent-1", "there's a place called Delta", "page")
    with TestClient(web.app) as c:
        login(c, "mgr", "dev-mgr")
        page = c.get("/knowledge/business").text
    assert "Lessons from runs" in page and "there&#39;s a place called Delta" in page


def test_BK_9_1_notes_the_old_inbox_never_filed_become_lessons_and_it_is_dropped():
    db.init()
    with db.conn() as c:
        c.execute("CREATE TABLE knowledge_inbox (id TEXT, customer_id TEXT, agent_id TEXT, run_id TEXT, kind TEXT, "
                  "about TEXT, fact TEXT, evidence TEXT, status TEXT, created_at REAL)")
        for i, (kind, status) in enumerate((("business", "skipped"), ("business", "new"), ("business", "applied"),
                                            ("site", "new"))):
            c.execute("INSERT INTO knowledge_inbox VALUES (?, 'default', 'a', 'r', ?, 'X', ?, 'ev', ?, ?)",
                      (str(i), kind, f"fact {i}", status, i))
    db.init()
    assert sorted(r["lesson"] for r in lessons.active(CUSTOMER)) == ["X: fact 0", "X: fact 1"]
    assert not db.query("SELECT name FROM sqlite_master WHERE name = 'knowledge_inbox'")
