"""Tables: work on a whole CSV or XLSX file in code, a local service on the customer's file store.

Every operation reads a stored file and, when it makes something, saves it as a new CSV file; a stored file never
changes. What comes back is small (the new file's name, its columns, how many rows, a few example rows), so a file of
any size can be worked on without its rows going through a model. An XLSX sheet is read as CSV first. File content
is untrusted data.
"""

import csv
import io
import json
from collections import Counter

from bta.config import Agent
from bta.tools import classify, csv_rows, files

SAMPLE = 5       # example rows shown with a file's shape
TOP_GROUPS = 25  # groups shown inline by count_by; all of them are in its file


class TablesError(Exception):
    pass


def xlsx_sheets(data: bytes) -> dict[str, bytes]:
    """Each sheet of a workbook as CSV bytes: a cell's last saved value (a formula's result, never the formula),
    dates as YYYY-MM-DD, empty trailing rows dropped."""
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:  # a damaged or non-workbook file
        raise TablesError(f"the file can't be read as a workbook: {e}")
    out = {}
    for ws in wb.worksheets:
        rows = []
        for r in ws.iter_rows(values_only=True):
            rows.append(["" if v is None else v.date().isoformat() if hasattr(v, "date") and hasattr(v, "hour")
                         and not (v.hour or v.minute or v.second) else str(v) for v in r])
        while rows and not any(str(c).strip() for c in rows[-1]):
            rows.pop()
        buf = io.StringIO()
        csv.writer(buf).writerows(rows)
        out[ws.title] = buf.getvalue().encode("utf-8")
    wb.close()
    return out


def _source(agent: Agent, name: str, sheet: str, run_id: str | None) -> dict:
    """The stored CSV file to work on: the file itself, or for a workbook, one sheet saved once as its own CSV."""
    f = files.resolve(agent.customer_id, name)
    lower = f["name"].lower()
    if lower.endswith(".csv"):
        return f
    if not lower.endswith(".xlsx"):
        raise TablesError(f"'{f['name']}' isn't a CSV or XLSX file")
    sheets = xlsx_sheets(files.read(f))
    if not sheets:
        raise TablesError(f"'{f['name']}' has no sheets")
    title = sheet.strip() or next(iter(sheets))
    if title not in sheets:
        raise TablesError(f"'{f['name']}' has no sheet '{title}'; its sheets are {', '.join(sheets)}")
    copy = f"{f['name'][:-5]} ({title}).csv"
    for c in files.find(agent.customer_id, copy):
        if (c.get("origin") or {}).get("from") == f["name"] and (c.get("origin") or {}).get("sheet") == title:
            return c
    return files.save_output(agent.customer_id, copy, sheets[title], run_id, None,
                             {"kind": "converted", "from": f["name"], "sheet": title})


def _rows(f: dict) -> tuple[list[str], list[dict]]:
    return csv_rows.read_rows(files.read(f), [])


def shape(f: dict) -> dict:
    """A file's columns, row count, how many rows leave each column blank, and a few example rows."""
    columns, rows = _rows(f)
    blank = {c: n for c in columns if (n := sum(1 for r in rows if not str(r[c]).strip()))}
    return {"file": f["name"], "columns": columns, "rows": len(rows), "blank_per_column": blank,
            "example_rows": rows[:SAMPLE]}


def _save(agent: Agent, name: str, columns: list[str], rows: list[dict], run_id: str | None, origin: dict) -> dict:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    return files.save_output(agent.customer_id, name, buf.getvalue().encode("utf-8"), run_id, None, origin)


def _names(arg) -> list[str]:
    return [csv_rows._field_name(c) for c in csv_rows._columns(arg)]


def count_by(f: dict, columns: list[str]) -> tuple[list[str], list[dict]]:
    """How many rows share each combination of values in the columns, most common first."""
    names, rows = _rows(f)
    missing = [c for c in columns if c not in names]
    if missing:
        raise TablesError(f"'{f['name']}' has no column {', '.join(missing)}; its columns are {', '.join(names)}")
    counts = Counter(tuple(str(r[c]).strip() for c in columns) for r in rows)
    return [*columns, "count"], [{**dict(zip(columns, k)), "count": str(n)} for k, n in counts.most_common()]


async def run(agent: Agent, operation: str, args: dict, run_id: str | None, meter) -> dict:
    from bta.tools.executor import ToolError
    try:
        src = _source(agent, str(args.get("file") or ""), str(args.get("sheet") or ""), run_id)
        stem = src["name"][:-4]
        if operation == "describe":
            out = shape(src)
            if src["name"] != str(args.get("file") or "").strip():
                out["read_from"] = str(args.get("file") or "").strip()
            return out
        if operation == "count_by":
            columns = _names(args.get("columns"))
            if not columns:
                raise TablesError("give the column(s) to count by")
            cols, groups = count_by(src, columns)
            made = _save(agent, f"{stem} (counts).csv", cols, groups, run_id,
                         {"kind": "run output", "from": src["name"]})
            return {"file": made["name"], "groups": len(groups), "columns": cols, "top_groups": groups[:TOP_GROUPS]}
        if operation == "filter_rows":
            days = str(args.get("days") or "").strip()
            if days and not days.isdigit():
                raise TablesError("days must be a whole number")
            data, kept, total = csv_rows.filter_rows(
                files.read(src), int(days) if days else None, str(args.get("date_column") or ""),
                csv_rows._columns(args.get("empty")), include=args.get("include") or "",
                exclude=args.get("exclude") or "")
            made = files.save_output(agent.customer_id, f"{stem} (filtered).csv", data, run_id, None,
                                     {"kind": "run output", "from": src["name"]})
            return {**shape(made), "rows_read": total}
        if operation == "classify_rows":
            history = str(args.get("history") or "").strip()
            cargs = {**args, "file": src["name"]}
            if history:
                cargs["history"] = _source(agent, history, str(args.get("history_sheet") or ""), run_id)["name"]
            result = await classify._classify(agent, cargs, meter)
            rows = result["rows"]
            cols = list(rows[0]) if rows else []
            made = _save(agent, f"{stem} (labeled).csv", cols, rows, run_id,
                         {"kind": "run output", "from": src["name"], "operation": "classify_rows"})
            out = {**shape(made), "labeled_by": result["summary"]}
            if result.get("proposed_rules"):
                out["consistent_in_history"] = len(result["proposed_rules"])
            return out
    except (files.FileError, csv_rows.CsvError, classify.ClassifyError, TablesError, ValueError,
            json.JSONDecodeError) as e:
        raise ToolError(str(e))
    raise ToolError(f"'{operation}' is not an operation of Tables")
