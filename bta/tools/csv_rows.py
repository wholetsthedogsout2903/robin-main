"""CSV operations (doc 10), a local service on the customer's file store: read a stored CSV file's rows in code.

Values are copied exactly as strings (CSV-1.1). CSV content is untrusted data (CSV-1.2).
TODO(CSV-1.2): mask account and card numbers before rows reach a model or a log (relaxed for now; notes/todo.md).
"""

import csv
import io
import json
from datetime import date, datetime, timedelta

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


_DATE_FORMATS = ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y", "%d/%m/%Y", "%b %d, %Y")


def _date(value: str) -> date | None:
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            continue
    return None


def _text_terms(arg) -> list[tuple[str, list[str]]]:
    """ "name:amazon|amzn, memo:refund" -> [(name, [amazon, amzn]), (memo, [refund])]"""
    out = []
    for part in [p for p in str(arg or "").split(",") if p.strip()]:
        col, sep, words = part.partition(":")
        if not sep or not words.strip():
            raise CsvError(f"'{part.strip()}' should be <column>:<text>, with | between alternatives")
        out.append((col.strip(), [w.strip().lower() for w in words.split("|") if w.strip()]))
    return out


def filter_rows(data: bytes, days: int | None, date_column: str, empty: list[str],
                today: date | None = None, include: str = "", exclude: str = "") -> tuple[bytes, int, int]:
    """CSV-1.3: the lines whose date is within the last `days` days, whose `empty` columns are blank, that contain
    every `include` text and no `exclude` text (case ignored), kept exactly as they are in the file (header
    included). Returns the new file's bytes, rows kept and rows read."""
    names, rows = read_rows(data, [])
    inc, exc = _text_terms(include), _text_terms(exclude)
    by = {_field_name(c): c for c in [date_column, *empty, *(c for c, _ in inc + exc)] if c}
    missing = [c for k, c in by.items() if k not in names]
    if missing:  # TE-5.8a: the file's columns, so the step can be re-planned with them
        header = next(csv.reader(io.StringIO(data.decode("utf-8-sig", errors="replace"))), [])
        raise CsvError(f"the file has no column {', '.join(repr(c) for c in missing)}; its columns are "
                       f"{', '.join(header)}")
    cutoff = (today or date.today()) - timedelta(days=days) if days else None
    text = data.decode("utf-8-sig", errors="replace")
    lines = list(csv.reader(io.StringIO(text)))
    body = [ln for ln in lines[1:] if any(c.strip() for c in ln)]
    keep = []
    for line, row in zip(body, rows):
        if cutoff is not None:
            d = _date(row[_field_name(date_column)])
            if d is None:
                raise CsvError(f"'{row[_field_name(date_column)]}' in {date_column} isn't a date")
            if d < cutoff:
                continue
        if any(str(row[_field_name(c)]).strip() for c in empty):
            continue
        if not all(any(w in row[_field_name(c)].lower() for w in ws) for c, ws in inc):
            continue
        if any(any(w in row[_field_name(c)].lower() for w in ws) for c, ws in exc):
            continue
        keep.append(line)
    out = io.StringIO()
    csv.writer(out).writerows([lines[0], *keep])
    return out.getvalue().encode("utf-8"), len(keep), len(body)


def run(agent: Agent, operation: str, args: dict, run_id: str | None) -> dict:
    from bta.tools.executor import ToolError
    try:
        f = files.resolve(agent.customer_id, args["file"])  # FS-1.3
        if not f["name"].lower().endswith(".csv"):
            raise CsvError(f"'{f['name']}' isn't a CSV file")
        if operation == "read_rows":
            columns, rows = read_rows(files.read(f), _columns(args.get("columns")))
            return {"file": f["name"], "columns": columns, "rows": rows}
        if operation == "filter_rows":  # CSV-1.3: a new file in the store; the original is untouched
            days = str(args.get("days") or "").strip()
            if days and not days.isdigit():
                raise CsvError("days must be a whole number")
            if days and not str(args.get("date_column") or "").strip():
                raise CsvError("give the date_column that days counts on")
            data, kept, total = filter_rows(files.read(f), int(days) if days else None,
                                            str(args.get("date_column") or ""), _columns(args.get("empty")),
                                            include=args.get("include") or "", exclude=args.get("exclude") or "")
            stem = f["name"][:-4]
            out = files.save_output(agent.customer_id, f"{stem} (filtered).csv", data, run_id, None,
                                    {"kind": "run output", "from": f["name"]})
            return {"file": out["name"], "rows_kept": kept, "rows_read": total}
    except (files.FileError, CsvError) as e:
        raise ToolError(str(e))
    raise ToolError(f"'{operation}' is not an operation of CSV")
