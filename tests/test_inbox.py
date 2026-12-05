"""The knowledge inbox (BK-9): any agent looks records up while it works (BK-9.2) and notes what it learns (BK-9.1);
the knowledge agent works through the notes daily (BK-9.3), applying only what fills gaps and leaving the rest for
the manager (BK-9.4). Neutral test pack and opaque values only."""

import asyncio

import pytest

from bta import db
from bta.browser import site_map
from bta.config import agent_and_role
from bta.knowledge import business, inbox

CUSTOMER = "default"


def change(op, collection, record=None, **fields):
    return business.Change(op=op, collection=collection, record=record, fields={k: str(v) for k, v in fields.items()})


def seed(*changes) -> list[str]:
    cs_id, issues = business.draft(CUSTOMER, list(changes), "mgr", None, {"source": "test"})
    assert not issues, issues
    return business.apply(cs_id, "mgr")


def note(fact, about="", kind="business", run="r1", **kw):
    return inbox.push(CUSTOMER, "agent-1", run, 0, kind, fact, about, kw.pop("evidence", "page /x"), **kw)


def test_BK_9_1_a_note_needs_evidence_never_holds_a_secret_and_isnt_kept_twice():
    with pytest.raises(inbox.InboxError, match="where you saw it"):
        note("P has a side gate", evidence="")
    with pytest.raises(inbox.InboxError, match="password"):
        note("the password: hunter2XYZ", about="P")
    with pytest.raises(inbox.InboxError, match="names its site"):
        note("lists open on the second tab", kind="site")
    a = note("P has a side gate", about="P")
    assert note("P has a side  gate", about="p", run="r2") == a  # the same fact from another run
    assert len(inbox.notes(CUSTOMER)) == 1 and inbox.notes(CUSTOMER)[0]["status"] == "new"


def test_BK_9_1_a_run_notes_only_so_many_things(monkeypatch):
    monkeypatch.setattr(inbox, "_cap", lambda: 2)
    note("fact one", "A")
    note("fact two", "B")
    with pytest.raises(inbox.InboxError, match="already noted 2"):
        note("fact three", "C")


def test_BK_9_2_lookups_read_only_the_roles_collections_with_account_numbers_masked():
    seed(change("add", "place", name="Alpha", address="1 Opaque Rd"), change("add", "place", name="Beta"),
         change("add", "account", provider="Prov", reference="R-1", number="000011112222"))
    _, role = agent_and_role()
    found = inbox.look_up(CUSTOMER, role, "alpha address")
    assert found[0]["name"] == "Alpha" and found[0]["fields"]["address"] == "1 Opaque Rd" and found[0]["version"] == 1
    [acct] = inbox.look_up(CUSTOMER, role, "prov", "account")
    assert "2222" in acct["fields"]["number"] and "0000" not in acct["fields"]["number"]
    narrow = role.model_copy(update={"knowledge_collections": ["place"]})
    with pytest.raises(inbox.InboxError, match="can't read"):
        inbox.look_up(CUSTOMER, narrow, "prov", "account")
    assert all(f["collection"] == "place" for f in inbox.look_up(CUSTOMER, narrow, "prov"))


def test_BK_9_4_only_changes_that_fill_gaps_are_automatic():
    seed(change("add", "place", name="Alpha", address="1 Opaque Rd"), change("add", "place", name="Gamma"))
    records = business.latest(CUSTOMER)
    gap = inbox.fills_gaps
    assert gap(change("add", "place", name="New"), records)                       # a new record
    assert gap(change("update", "place", "Gamma", address="2 Opaque Rd"), records)  # an empty field
    assert gap(change("update", "place", "Alpha", address="1 opaque rd"), records)  # the same value
    assert not gap(change("update", "place", "Alpha", address="3 Opaque Rd"), records)  # replaces a value
    assert not gap(change("retire", "place", "Gamma"), records)
    assert not gap(change("add", "account", provider="P", reference="R", number="12345678"), records)
    seed(change("update", "place", "Gamma", facts="color: blue"))
    records = business.latest(CUSTOMER)
    assert gap(change("update", "place", "Gamma", facts="gate: side"), records)      # a new named fact
    assert not gap(change("update", "place", "Gamma", facts="color: red"), records)  # replaces a fact


def test_BK_9_3_processing_applies_gaps_drafts_the_rest_and_maps_site_notes(fake_llm):
    seed(change("add", "place", name="Alpha", address="1 Opaque Rd"))
    n1 = note("Alpha's address is 9 Opaque Rd", "Alpha")
    n2 = note("there's a place called Delta", "Delta")
    n3 = note("the page was slow today", "site speed")
    n4 = note("the list opens from the second tab", kind="site", site_id="ledger",
              url="http://ledger.localhost:8011/items/123")
    fake_llm.responses["InboxMapping"] = inbox.InboxMapping(
        changes=[inbox.NoteChange(notes=[1], op="update", collection="place", record="Alpha",
                                  fields=[inbox.FieldValue(name="address", value="9 Opaque Rd")]),
                 inbox.NoteChange(notes=[2], op="add", collection="place",
                                  fields=[inbox.FieldValue(name="name", value="Delta")])],
        skipped=[inbox.NoteSkip(notes=[3], reason="about one task only")])
    assert inbox.due(CUSTOMER)
    out = asyncio.run(inbox.process(CUSTOMER))
    assert out["site"] == 1 and out["skipped"] == 1 and out["applied"] and out["waiting"]
    by_id = {n["id"]: n for n in inbox.notes(CUSTOMER)}
    assert by_id[n2]["status"] == "applied" and by_id[n1]["status"] == "drafted" and by_id[n3]["status"] == "skipped"
    assert by_id[n4]["status"] == "applied"
    assert business.change_set(out["applied"])["status"] == "applied"           # BK-9.4: filled a gap
    assert business.change_set(out["waiting"])["status"] == "waiting_for_review"  # would replace a value
    assert [r["fields"]["name"] for r in business.latest(CUSTOMER, ["place"])] == ["Alpha", "Delta"]
    assert any("second tab" in n for n in site_map.notes(CUSTOMER, "ledger"))
    assert site_map.summary(CUSTOMER, "ledger")["pages"][0]["notes"]
    assert not inbox.due(CUSTOMER)  # processed: not again for a day
    note("another fact", "Alpha")
    assert not inbox.due(CUSTOMER) and inbox.due(CUSTOMER, now=db.now() + inbox.DAY + 1)
    business.undo(out["applied"], "mgr")  # BK-5.4: the manager can undo what was applied automatically
    assert [r["fields"]["name"] for r in business.latest(CUSTOMER, ["place"])] == ["Alpha"]


def test_BK_9_4_only_the_inbox_applies_automatically():
    cs_id, _ = business.draft(CUSTOMER, [change("add", "place", name="Z")], "agent-1", None, {"source": "test"})
    with pytest.raises(business.BusinessError, match="only the knowledge inbox"):
        business.apply(cs_id, "knowledge-1", automatic=True)
    with pytest.raises(business.BusinessError, match="manager"):
        business.apply(cs_id, "knowledge-1")


# --- agents use both verbs while they work (BK-9.1, BK-9.2) --------------------------------------------------------

def _discover_ctx():
    from tests.test_discover import _ctx, _new_run
    run_id = _new_run()
    return run_id, _ctx(run_id)


async def test_BK_9_2_BK_9_1_a_discover_step_looks_records_up_and_notes_what_it_learns(fake_llm):
    from bta.engine.orchestrator import Turn, _discover
    from tests.test_discover import _step
    seed(change("add", "place", name="Alpha", address="1 Opaque Rd"))
    run_id, ctx = _discover_ctx()
    fake_llm.responses["Turn"] = [
        Turn(action="look_up", query="alpha", notes="checking the records first",
             remember=[{"fact": "Alpha has a side gate", "about": "Alpha", "evidence": "file row 3"},
                       {"fact": "no evidence given", "about": "Alpha", "evidence": ""}]),
        Turn(action="look_up", query=""),
        Turn(action="finish", answer="done")]
    await _discover(ctx, None, 0, _step(output_fields=[{"name": "finding", "type": "string"},
                                                       {"name": "source", "type": "string", "optional": True}]),
                    [], [], {"rows": {}})
    sent = [t for k, t in fake_llm.calls if k == "Turn"]
    assert "1 Opaque Rd" in sent[1] and "you noted 2 thing(s)" in sent[1] and "Not noted: say where" in sent[1]
    assert "say what to look up" in sent[2]
    assert ctx.flags["lookups"][0]["name"] == "Alpha" and ctx.flags["lookups"][0]["version"] == 1
    [n] = inbox.run_notes(run_id)
    assert n["fact"] == "Alpha has a side gate" and n["status"] == "new" and ctx.flags["notes"] == [n["id"]]
    assert [r["fields"].get("facts") for r in business.latest(CUSTOMER, ["place"])] == [None]  # nothing changed


def test_BK_9_2_BK_9_1_the_browser_agent_has_look_up_and_remember_and_neither_touches_the_page():
    from types import SimpleNamespace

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
    noted = asyncio.run(actions["remember"].function(params=Remember(
        fact="lists open from the second tab", evidence="the items page", kind="site")))
    assert "Noted" in noted.extracted_content
    [n] = inbox.run_notes(run_id)
    assert n["kind"] == "site" and n["site_id"] == "ledger"


def test_BK_9_the_report_names_records_looked_up_and_notes_made():
    from bta.engine import report
    run_id, ctx = _discover_ctx()
    db.update("runs", {"id": run_id}, status="completed",
              flags={"lookups": [{"id": "x", "version": 2, "name": "Alpha", "collection": "place"}]})
    inbox.push(CUSTOMER, "agent-1", run_id, 0, "business", "Alpha has a side gate", "Alpha", "page")
    text = report.as_text(report.build(run_id))
    assert "Records looked up: Alpha v2" in text and "Noted for the knowledge inbox (business): Alpha" in text


def test_BK_9_3_the_manager_files_the_inbox_from_the_page(fake_llm):
    from fastapi.testclient import TestClient

    from bta.web import app as web
    from tests.test_security import login
    note("there's a place called Delta", "Delta")
    fake_llm.responses["InboxMapping"] = inbox.InboxMapping(changes=[inbox.NoteChange(
        notes=[1], op="add", collection="place", fields=[inbox.FieldValue(name="name", value="Delta")])])
    with TestClient(web.app) as c:
        login(c, "alice", "dev-alice")
        assert c.post("/knowledge/business/inbox").status_code == 403
        login(c, "mgr", "dev-mgr")
        assert "there&#39;s a place called Delta" in c.get("/knowledge/business").text
        r = c.post("/knowledge/business/inbox", follow_redirects=False)
        assert r.status_code == 303 and "gaps+filled" in r.headers["location"].replace("%20", "+")
    assert [r["fields"]["name"] for r in business.latest(CUSTOMER, ["place"])] == ["Delta"]


def test_BK_9_3_the_kill_switch_stops_filing_business_notes(fake_llm):
    note("there's a place called Delta", "Delta")
    db.set_killed("knowledge-1", True, "mgr")
    out = asyncio.run(inbox.process(CUSTOMER))
    assert out["applied"] is None and inbox.notes(CUSTOMER)[0]["status"] == "new"


def test_BK_9_the_knowledge_actions_run_through_browser_uses_own_dispatch():
    """Through GuardedTools.act and Browser Use's registry, as an agent step calls them, not the bare functions."""
    from types import SimpleNamespace

    from bta.browser.executor import GuardedTools
    seed(change("add", "place", name="Alpha", address="1 Opaque Rd"))
    run_id, ctx = _discover_ctx()
    ctx.runtime = None
    guard = SimpleNamespace(ctx=ctx, idx=0, site=SimpleNamespace(id="ledger"), read_only=True,
                            should_stop=lambda: asyncio.sleep(0, result=False))
    tools = GuardedTools(guard)
    Action = tools.registry.create_action_model()
    found = asyncio.run(tools.act(Action(look_up={"query": "alpha"}), None))
    assert not found.error and "1 Opaque Rd" in found.extracted_content
    noted = asyncio.run(tools.act(Action(remember={"fact": "Alpha has a side gate", "evidence": "the listing page",
                                                   "about": "Alpha"}), None))
    assert not noted.error and "Noted" in noted.extracted_content
    assert [n["fact"] for n in inbox.run_notes(run_id)] == ["Alpha has a side gate"]
