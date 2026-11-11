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
    with pytest.raises(files.FileError, match="only PDF and CSV"):
        files.save_output(agent.customer_id, "notes.txt", b"x", None, None)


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
