"""CSV operations (doc 10), a local service on the customer's file store: read a stored CSV file's rows in code.

Values are copied exactly as strings (CSV-1.1). CSV content is untrusted data (CSV-1.2).
TODO(CSV-1.2): mask account and card numbers before rows reach a model or a log (relaxed for now; notes/todo.md).
"""

import csv
import io
import json

from bta.config import Agent
from bta.tools import files


class CsvError(Exception):
    pass


def _field_name(name: str) -> str:
    from bta.browser.executor import safe_field_name
    return safe_field_name(name)


def _columns(arg) -> list[str]:
    if not arg or not str(arg).strip():
        return []
    try:
        cols = json.loads(arg) if str(arg).strip().startswith("[") else str(arg).split(",")
    except ValueError:
        raise CsvError("columns must be a list of column names")
    return [str(c).strip() for c in cols if str(c).strip()]


def read_rows(data: bytes, columns: list[str]) -> tuple[list[str], list[dict]]:
    """CSV-1.1: one row per line, keyed by the header's column names (as field names), values as strings."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    lines = list(csv.reader(io.StringIO(text)))
    if not lines:
        return [], []
    header, names = lines[0], []
    for i, h in enumerate(header):
        n = _field_name(h) if h.strip() else f"column_{i + 1}"
        names.append(n if n not in names else f"{n}_{i + 1}")
    wanted = [_field_name(c) for c in columns]
    missing = [c for c, w in zip(columns, wanted) if w not in names]
    if missing:
        raise CsvError(f"the file has no column {', '.join(repr(c) for c in missing)}; its columns are "
                       f"{', '.join(header)}")
    keep = wanted or names
    rows = []
    for line in lines[1:]:
        if not any(c.strip() for c in line):
            continue
        row = dict(zip(names, line + [""] * (len(names) - len(line))))
        rows.append({k: row[k] for k in keep})
    return keep, rows


def run(agent: Agent, operation: str, args: dict, run_id: str | None) -> dict:
    from bta.tools.executor import ToolError
    try:
        f = files.resolve(agent.customer_id, args["file"])  # FS-1.3
        if not f["name"].lower().endswith(".csv"):
            raise CsvError(f"'{f['name']}' isn't a CSV file")
        if operation == "read_rows":
            columns, rows = read_rows(files.read(f), _columns(args.get("columns")))
            return {"file": f["name"], "columns": columns, "rows": rows}
    except (files.FileError, CsvError) as e:
        raise ToolError(str(e))
    raise ToolError(f"'{operation}' is not an operation of CSV")
