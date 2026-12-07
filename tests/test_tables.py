"""The tables service (doc 10: FS-1.4; doc 12: CO-2.14): whole CSV and XLSX files worked on in code, each result a new
file and its shape, never all its rows. Values are opaque."""

import io

import openpyxl
import pytest

from bta.config import agent_and_role
from bta.tools import executor as tools
from bta.tools import files


@pytest.fixture
def agent():
    return agent_and_role()[0]


def _store(agent, name: str, data: bytes) -> str:
    return files.save_output(agent.customer_id, name, data, None, None)["name"]


def _workbook(sheets: dict[str, list[list]]) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for title, rows in sheets.items():
        ws = wb.create_sheet(title)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_FS_1_4_xlsx_files_are_stored_and_a_repeated_name_keeps_its_extension(agent):
    data = _workbook({"S": [["A"], ["1"]]})
    first, second = _store(agent, "book.xlsx", data), _store(agent, "book.xlsx", data)
    assert first == "book.xlsx" and second == "book (2).xlsx"
    assert files.resolve(agent.customer_id, second)["path"].endswith(".xlsx")


def test_CO_2_14_describe_gives_a_files_shape_not_its_rows(agent):
    rows = "".join(f"v{i},{'' if i % 2 else 'w'}\n" for i in range(40))
    name = _store(agent, "big.csv", f"A,B\n{rows}".encode())
    out = tools.run(agent, "tables", "describe", {"file": name}, "run1")
    assert out["columns"] == ["a", "b"] and out["rows"] == 40 and out["blank_per_column"] == {"b": 20}
    assert len(out["example_rows"]) == 5


def test_CO_2_14_count_by_saves_every_group_as_a_new_file(agent):
    name = _store(agent, "done.csv", b"K,L\nk1,x\nk1,x\nk1,y\nk2,y\n")
    out = tools.run(agent, "tables", "count_by", {"file": name, "columns": "K,L"}, "run1")
    assert out["groups"] == 3 and out["top_groups"][0] == {"k": "k1", "l": "x", "count": "2"}
    made = files.read(files.resolve(agent.customer_id, out["file"])).decode()
    assert made.splitlines()[0] == "k,l,count" and len(made.splitlines()) == 4
    assert files.read(files.resolve(agent.customer_id, name)) == b"K,L\nk1,x\nk1,x\nk1,y\nk2,y\n"  # unchanged


def test_CO_2_14_an_xlsx_sheet_is_read_as_csv_once(agent):
    name = _store(agent, "wb.xlsx", _workbook({"One": [["A", "B"], ["p", 1]], "Two": [["C"], ["q"], ["r"]]}))
    first = tools.run(agent, "tables", "describe", {"file": name}, "run1")
    assert first["columns"] == ["a", "b"] and first["rows"] == 1 and first["file"] == "wb (One).csv"
    second = tools.run(agent, "tables", "describe", {"file": name, "sheet": "Two"}, "run1")
    assert second["rows"] == 2
    again = tools.run(agent, "tables", "describe", {"file": name, "sheet": "Two"}, "run1")
    assert again["file"] == second["file"]  # converted once, then reused
    with pytest.raises(tools.ToolError, match="its sheets are One, Two"):
        tools.run(agent, "tables", "describe", {"file": name, "sheet": "Three"}, "run1")


def test_CO_2_14_filter_rows_gives_the_new_files_shape(agent):
    name = _store(agent, "all.csv", b"A,B\n1,\n2,g\n3,\n")
    out = tools.run(agent, "tables", "filter_rows", {"file": name, "empty": "B"}, "run1")
    assert out["rows"] == 2 and out["rows_read"] == 3 and "rows_kept" not in out


def test_CO_2_14_classify_rows_saves_labeled_rows_as_a_file(agent):
    history = _store(agent, "past.csv", b"Name,Label\nalpha,x\nalpha,x\nalpha,x\nbeta,y\nbeta,y\nbeta,y\n")
    todo = _store(agent, "todo.csv", b"Name,Label\nalpha,\nbeta,\n")
    out = tools.run(agent, "tables", "classify_rows",
                    {"file": todo, "labels": '{"Label": ["file:past.csv.Label"]}', "key": "Name",
                     "history": history, "only_missing": "yes"}, "run1")
    assert out["rows"] == 2 and out["labeled_by"] == {"label": {"history": 2}}
    made = files.read(files.resolve(agent.customer_id, out["file"])).decode().splitlines()
    assert made[0].startswith("name,label,label_source") and made[1].startswith("alpha,x,history")
