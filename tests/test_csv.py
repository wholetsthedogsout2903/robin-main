"""CSV files (doc 10: FS-1.4, FS-1.5, CSV-1.x). Values are opaque; the sandbox's Ledger offers the download."""

import asyncio

import pytest

from bta import db
from bta.config import agent_and_role
from bta.engine import orchestrator
from bta.tools import executor as tools
from bta.tools import files


@pytest.fixture
def agent():
    return agent_and_role()[0]


def _store(agent, name: str, text: str) -> str:
    return files.save_output(agent.customer_id, name, text.encode(), None, None)["name"]


def test_FS_1_4_csv_files_are_stored_and_other_kinds_refused(agent, tmp_path):
    name = _store(agent, "export.csv", "A,B\n1,2\n")
    assert files.read(files.resolve(agent.customer_id, name)) == b"A,B\n1,2\n"
    assert files.resolve(agent.customer_id, name)["path"].endswith(".csv")
    with pytest.raises(files.FileError, match="only PDF, CSV and XLSX"):
        files.save_output(agent.customer_id, "notes.txt", b"x", None, None)


def test_FS_1_1_BK_5_a_manager_adds_a_list_from_a_file_and_the_knowledge_agent_reads_it(agent, monkeypatch):
    from fastapi.testclient import TestClient

    from bta.config import agents
    from bta.web import app as web
    from tests.test_security import login
    monkeypatch.setattr(web, "_start", lambda run_id: None)
    keeper = next(a for a, r in agents().values() if "business_knowledge" in r.allowed_services)
    with TestClient(web.app) as c:
        login(c, "alice", "dev-alice")
        assert c.post("/knowledge/business/file", files={"file": ("list.csv", b"A,B\n1,2\n")},
                      data={"what": "Add these"}).status_code == 403
        assert 'type="file"' not in c.get("/knowledge/business").text
        login(c, "mgr", "dev-mgr")
        r = c.post("/knowledge/business/file", files={"file": ("../list.csv", b"A,B\n1,2\n")},
                   data={"what": "Add these"}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].endswith("/live")
        assert files.read(files.resolve(agent.customer_id, "list.csv")) == b"A,B\n1,2\n"
        run = db.get_run(r.headers["location"].split("/")[2])
        assert run["agent_id"] == keeper.id and run["prompt"] == "Add these (the file list.csv)"
        again = c.post("/knowledge/business/file", files={"file": ("list.csv", b"x")}, data={"what": "Add"})
        assert "already has a file named" in again.text
        assert "only PDF, CSV and XLSX" in c.post("/knowledge/business/file", files={"file": ("notes.txt", b"x")},
                                            data={"what": "Add"}).text
        assert c.get(f"/files/{files.resolve(agent.customer_id, 'list.csv')['id']}").headers["content-type"].startswith("text/csv")


def test_CSV_1_1_the_knowledge_role_reads_csv_files_but_never_makes_one():
    from bta.config import agents
    role = next(r for a, r in agents().values() if "business_knowledge" in r.allowed_services)
    assert "csv" in role.allowed_services and role.site_permissions["csv"]["edit"] == "forbidden"


def test_CSV_1_1_read_rows_copies_values_exactly_as_strings(agent):
    name = _store(agent, "rows.csv", '﻿Col One,Col Two,Col Three\nv-001,"0012.50","a, b"\n,,\nv-002,,c\n')
    result = tools.run(agent, "csv", "read_rows", {"file": name}, None)
    assert result["columns"] == ["col_one", "col_two", "col_three"]
    assert result["rows"] == [{"col_one": "v-001", "col_two": "0012.50", "col_three": "a, b"},  # never reformatted
                              {"col_one": "v-002", "col_two": "", "col_three": "c"}]          # blank lines skipped
    kept = tools.run(agent, "csv", "read_rows", {"file": name, "columns": "Col Three, Col One"}, None)
    assert kept["rows"][0] == {"col_three": "a, b", "col_one": "v-001"}
    assert orchestrator._result_rows("read_rows", kept) == kept["rows"]


def test_CSV_1_1_a_column_the_task_names_that_isnt_in_the_file_stops(agent):
    name = _store(agent, "rows.csv", "A,B\n1,2\n")
    with pytest.raises(tools.ToolError, match="no column 'C'"):
        tools.run(agent, "csv", "read_rows", {"file": name, "columns": "A,C"}, None)
    with pytest.raises(tools.ToolError, match="isn't a CSV"):
        tools.run(agent, "csv", "read_rows", {"file": files.save_output(
            agent.customer_id, "form.pdf", b"%PDF-1.4", None, None)["name"]}, None)


def test_CSV_read_rows_is_a_read_the_role_allows(agent):
    _, role = agent_and_role()
    assert tools.check(role, "csv", "read_rows", {"file": "x.csv"}) == []


def test_FS_1_5_a_file_a_site_downloads_is_saved_to_the_store(sandbox, seeded_credentials, make_ctx):
    from bta.browser.login import ensure_session
    from bta.browser.runtime import Runtime

    async def go():
        ctx = make_ctx()
        site = ctx.profiles["ledger"]
        ctx.runtime = Runtime(ctx.agent.browser_profile_ref, site.allowed_domains)
        await ctx.runtime.start()
        try:
            await ensure_session(ctx, site)
            await ctx.runtime.goto(site.base_url.rstrip("/") + "/invoices")
            seen = ctx.runtime.downloads()
            await ctx.runtime.eval("() => document.querySelector('#export').click()")
            saved = await orchestrator._save_downloads(ctx, 0, site, seen)
            seen = ctx.runtime.downloads()  # the same export again: the browser reuses the file's name
            await ctx.runtime.eval("() => document.querySelector('#export').click()")
            saved += await orchestrator._save_downloads(ctx, 1, site, seen)
            return ctx, saved, await ctx.runtime.url()
        finally:
            await ctx.runtime.close()

    ctx, saved, url = asyncio.run(go())
    assert saved == ["invoices.csv", "invoices (2).csv"]  # a second download under the same name is a new file
    assert url.endswith("/invoices")                       # downloaded, never opened in the browser
    f = files.resolve(ctx.agent.customer_id, "invoices.csv")
    assert (f["run_id"], f["subtask_index"], f["origin"]) == (ctx.run_id, 0, {"kind": "downloaded", "site": "ledger"})
    rows = tools.run(ctx.agent, "csv", "read_rows", {"file": "invoices.csv"}, ctx.run_id)["rows"]
    from sandbox.app import INVOICES
    assert len(rows) == len(INVOICES) and rows[0]["invoice"] == INVOICES[0][0]
    assert any(e["type"] == "download" for e in db.events(ctx.run_id))


def test_CSV_1_3_filter_rows_keeps_matching_lines_exactly_in_a_new_file():
    from datetime import date
    from bta.tools import csv_rows
    data = ("Date,Name,Group\n11/10/2026,\"A, Inc\",\n09/01/2026,B,\n11/09/2026,C,G-1\n").encode()
    out, kept, total = csv_rows.filter_rows(data, 30, "Date", ["Group"], today=date(2026, 11, 12))
    assert (kept, total) == (1, 3) and out.decode().splitlines() == ["Date,Name,Group", '11/10/2026,"A, Inc",']
    with pytest.raises(csv_rows.CsvError, match="no column"):
        csv_rows.filter_rows(data, 30, "When", [])


def test_CSV_1_3_filter_rows_makes_a_new_stored_file_and_leaves_the_original(tmp_path):
    from bta.config import agent_and_role
    from bta.tools import executor as tools
    agent, _ = agent_and_role()
    files.save_output(agent.customer_id, "all.csv", b"Date,Group\n01/02/2026,\n01/03/2026,G\n", None, None)
    out = tools.run(agent, "csv", "filter_rows", {"file": "all.csv", "empty": "Group"}, "run1")
    assert out["file"] == "all (filtered).csv" and out["rows_kept"] == 1
    assert files.read(files.resolve(agent.customer_id, "all.csv")).count(b"\n") == 3  # unchanged


def test_CSV_1_3_filter_rows_by_text_in_a_column():
    from bta.tools import csv_rows
    data = b"Date,Name\n01/02/2026,AMAZON MKTPL*1\n01/03/2026,Amzn Mktp\n01/04/2026,Hardware Co\n"
    out, kept, _ = csv_rows.filter_rows(data, None, "", [], include="Name:amazon|amzn")
    assert kept == 2
    out, kept, _ = csv_rows.filter_rows(data, None, "", [], exclude="Name:amazon|amzn")
    assert kept == 1 and out.decode().splitlines()[1] == "01/04/2026,Hardware Co"
    with pytest.raises(csv_rows.CsvError, match="column"):
        csv_rows.filter_rows(data, None, "", [], include="amazon")


def test_TE_5_8a_a_step_naming_a_column_the_file_lacks_is_re_planned_by_the_run(fake_llm):
    from bta.engine.planner import Plan, Replacement
    agent, _ = agent_and_role()
    files.save_output(agent.customer_id, "all.csv", b"Date,Name,Group\n01/02/2026,A,\n01/03/2026,B,G\n", None, None)
    step = {"kind": "tool", "site_id": None, "service_id": "csv", "operation": "filter_rows", "goal": "Keep A",
            "success_criteria": "filtered", "action_types": ["edit"],
            "args": [{"name": "file", "value": "all.csv"}, {"name": "include", "value": "Description:a"}]}
    fake_llm.responses["Plan"] = Plan(status="ok", subtasks=[step])
    fixed = {**step, "args": [{"name": "file", "value": "all.csv"}, {"name": "include", "value": "Name:a"}]}
    fake_llm.responses["Replacement"] = Replacement(subtasks=[fixed])
    run_id = orchestrator.submit("filter it", "alice")
    asyncio.run(orchestrator.execute(run_id))
    r = db.get_run(run_id)
    assert r["status"] == "completed", r["stop_detail"]
    replan = [k for k, t in fake_llm.calls if k == "Replacement"]
    assert len(replan) == 1 and "its columns are Date, Name, Group" in [t for k, t in fake_llm.calls if k == "Replacement"][0]
