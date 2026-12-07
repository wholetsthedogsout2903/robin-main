"""Tool executor (doc 10). Runs one service operation by code: with the customer's connected account, or in-process
for local services (TL-1.3, TL-1.8).

No model is in the call path. Results are structured data and are treated as untrusted (TL-1.4).
"""

import json
import re
import time
import urllib.parse

from bta.knowledge import business
from bta.accounts import connected
from bta.config import Agent, Role, service_profiles

SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
DRIVE = "https://www.googleapis.com/drive/v3/files"
_GOOGLE_DOC = "application/vnd.google-apps.document"


class ToolError(Exception):
    pass


def check(role: Role, service_id: str, operation: str, args: dict) -> list[str]:
    """TL-1.2 / GA-1.9: what the plan validator checks for a tool step. An empty list means it's valid."""
    p = service_profiles().get(service_id)
    if p is None:
        return [f"service '{service_id}' has no service profile"]
    errors = []
    if service_id not in role.allowed_services:
        errors.append(f"service '{service_id}' is not allowed for this agent's role")
    if p.automation_status != "approved":
        errors.append(f"service '{service_id}' is not approved")
    op = p.operations.get(operation)
    if op is None:
        return errors + [f"'{operation}' is not an operation of {p.name}"]
    missing = [a for a, desc in op.args.items() if not str(args.get(a) or "").strip()
               and not str(desc).rstrip().endswith("optional")]  # a profile marks an optional argument so
    extra = [a for a in args if a not in op.args]
    if missing:
        errors.append(f"{p.name} {operation}: missing argument(s) {', '.join(missing)}")
    if extra:
        errors.append(f"{p.name} {operation}: unknown argument(s) {', '.join(extra)}")
    if not role.allows(op.action_type) or op.action_type in role.forbidden_on(service_id):  # GA-1.9
        errors.append(f"{p.name} {operation} is a '{op.action_type}' action, which isn't allowed")
    return errors


def check_operation(role: Role, service_id: str, operation: str) -> list[str]:
    """TE-2.16: what the plan validator checks for an operation an investigation may use: it exists, the role may
    use its service, and it only reads."""
    p = service_profiles().get(service_id)
    if p is None:
        return [f"service '{service_id}' has no service profile"]
    errors = []
    if service_id not in role.allowed_services:
        errors.append(f"service '{service_id}' is not allowed for this agent's role")
    if p.automation_status != "approved":
        errors.append(f"service '{service_id}' is not approved")
    op = p.operations.get(operation)
    if op is None:
        return errors + [f"'{operation}' is not an operation of {p.name}"]
    if op.action_type != "read":
        errors.append(f"{p.name} {operation} is a '{op.action_type}' action; an investigation only reads")
    return errors


def spreadsheet_id(ref: str) -> str:
    m = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", ref)
    if m:
        return m.group(1)
    if re.fullmatch(r"[A-Za-z0-9_-]{20,}", ref.strip()):
        return ref.strip()
    raise ToolError("that doesn't look like a Google Sheets URL or id")


def _google_reason(r) -> str:
    try:
        return r.json().get("error", {}).get("message", "")
    except Exception:
        return ""


def _get(session, url: str, params: dict | None = None, what: str = "Google Sheets", raw: bool = False):
    for attempt in (1, 2, 3):  # TL-1.6: temporary errors on a read are retried twice, with backoff
        r = session.get(url, params=params, timeout=20)
        if r.status_code in (429, 500, 502, 503) and attempt < 3:
            time.sleep(2 * attempt)
            continue
        if r.status_code == 401:
            raise connected.NotConnected("Google rejected the connected account's token")
        if r.status_code in (403, 404):
            reason = _google_reason(r)
            if "insufficient authentication scopes" in reason.lower():
                raise connected.NotConnected("the connected Google account hasn't granted this access yet; connect "
                                             "Google again and approve it (CA-1.6)")
            if "has not been used in project" in reason or "is disabled" in reason:
                raise ToolError(f"the {what} API isn't enabled for autotab-lite's OAuth client project")
            raise ToolError(f"{what} returned HTTP {r.status_code}: the file doesn't exist or isn't shared "
                            "with the connected account")
        if not r.ok:
            raise ToolError(f"{what} returned HTTP {r.status_code}")
        return r.content if raw else r.json()
    raise ToolError(f"{what} kept returning errors")


def _put(session, url: str, params: dict, body: dict) -> dict:
    """A write is never retried blindly (TL-1.7): a repeat could write twice."""
    r = session.put(url, params=params, json=body, timeout=20)
    if r.status_code == 401:
        raise connected.NotConnected("Google rejected the connected account's token")
    if not r.ok:
        reason = _google_reason(r)
        if "insufficient authentication scopes" in reason.lower():
            raise connected.NotConnected("the connected Google account hasn't granted write access to Sheets; "
                                         "connect Google again and approve it (CA-1.6)")
        raise ToolError(f"Google Sheets returned HTTP {r.status_code}: {reason[:200]}")
    return r.json()


def _values_arg(raw) -> list[list]:
    rows = json.loads(raw) if isinstance(raw, str) else raw
    if not (isinstance(rows, list) and rows and all(isinstance(r, list) for r in rows)):
        raise ToolError("values must be a list of rows, e.g. [[\"Total\", 120.5]]")
    return rows


def _matches(rows: list[list], cells: list[list]) -> bool:
    for i, row in enumerate(rows):
        for j, want in enumerate(row):
            got = cells[i][j] if i < len(cells) and j < len(cells[i]) else ""
            if str(want) != "" and not _same(want, got):
                return False
    return True


def _same(written, read_back) -> bool:
    try:
        return float(written) == float(read_back)
    except (TypeError, ValueError):
        return str(written).strip() == str(read_back).strip()


def run(agent: Agent, service_id: str, operation: str, args: dict, run_id: str | None,
        requested_by: str | None = None, origin: dict | None = None) -> dict:
    """Runs one operation and returns its structured result. Raises ToolError or connected.NotConnected."""
    if service_id == "business_knowledge":
        return _business(agent, operation, args, run_id, requested_by, origin or {"source": "request"})
    if service_id == "pdf":
        from bta.tools import pdf
        return pdf.run(agent, operation, args, run_id)
    if service_id == "classify":  # by hand (bta tool run); in a run the orchestrator calls it on the run's meter
        import asyncio
        from bta.engine.llm import TokenMeter
        from bta.tools import classify
        return asyncio.run(classify.run(agent, args, TokenMeter(10 ** 9)))
    if service_id == "tables":  # by hand; in a run the orchestrator calls it on the run's meter
        import asyncio
        from bta.engine.llm import TokenMeter
        from bta.tools import tables
        return asyncio.run(tables.run(agent, operation, args, run_id, TokenMeter(10 ** 9)))
    if service_id == "csv":
        from bta.tools import csv_rows
        return csv_rows.run(agent, operation, args, run_id)
    if service_id == "google_drive":
        return _drive(agent, operation, args, run_id)
    if service_id == "gmail":
        from bta.tools import gmail
        return gmail.run(agent, operation, args, run_id)
    if service_id == "texts":  # by hand; in a run the orchestrator calls it on the run's meter
        import asyncio
        from bta.engine.llm import TokenMeter
        from bta.tools import texts
        return asyncio.run(texts.run(agent, operation, args, run_id, TokenMeter(10 ** 9)))
    if service_id == "docusign":
        from bta.tools import docusign
        return docusign.run(agent, operation, args, run_id)
    if service_id != "google_sheets":
        raise ToolError(f"service '{service_id}' isn't supported")  # P1 (interface)
    session = connected.google_session(agent, run_id)
    sid = spreadsheet_id(args["spreadsheet"])
    if operation == "list_sheets":
        data = _get(session, f"{SHEETS}/{sid}", {"fields": "properties.title,sheets.properties(title,gridProperties)"})
        return {"title": data["properties"]["title"],
                "sheets": [{"sheet": s["properties"]["title"],
                            "rows": s["properties"].get("gridProperties", {}).get("rowCount"),
                            "columns": s["properties"].get("gridProperties", {}).get("columnCount")}
                           for s in data.get("sheets", [])]}
    if operation == "read_range":
        data = _get(session, f"{SHEETS}/{sid}/values/{urllib.parse.quote(args['range'], safe='')}",
                    {"valueRenderOption": "FORMULA" if str(args.get("show") or "").lower() == "formulas"
                     else "FORMATTED_VALUE"})
        return {"range": data.get("range"), "values": data.get("values", [])}
    if operation == "update_range":
        return _update_range(session, sid, args["range"], _values_arg(args["values"]))
    raise ToolError(f"'{operation}' is not an operation of Google Sheets")


def _update_range(session, sid: str, rng: str, rows: list[list]) -> dict:
    """TL-1.5: writes only into empty cells, then reads back what was written. Formulas (text starting "=") are
    entered as the sheet's own formulas, so the sheet computes them; the read-back compares the formula text."""
    url = f"{SHEETS}/{sid}/values/{urllib.parse.quote(rng, safe='')}"
    current = _get(session, url, {"valueRenderOption": "FORMULA"}).get("values", [])
    if any(str(c).strip() for row in current for c in row):
        if _matches(rows, current):  # TL-1.7: an earlier attempt already wrote exactly this
            shown = _get(session, url, {"valueRenderOption": "FORMATTED_VALUE"}).get("values", [])
            return {"range": rng, "cells_written": 0, "already_written": True, "values": shown}
        raise ToolError(f"{rng} isn't empty; writes never overwrite existing cells")
    data = _put(session, url, {"valueInputOption": "USER_ENTERED"}, {"range": rng, "values": rows})
    back = _get(session, url, {"valueRenderOption": "FORMULA"}).get("values", [])
    if not _matches(rows, back):
        raise ToolError(f"read-back of {rng} doesn't match what was written")
    shown = _get(session, url, {"valueRenderOption": "FORMATTED_VALUE"}).get("values", [])
    return {"range": data.get("updatedRange", rng), "cells_written": data.get("updatedCells"), "values": shown}


# --- Google Drive (doc 10): find a file and copy it into the file store. Read-only on Drive ------------------------

def _drive_query(name: str, exact: bool) -> str:
    escaped = name.replace("\\", "\\\\").replace("'", "\\'")
    return (f"name {'=' if exact else 'contains'} '{escaped}' and trashed = false and "
            f"(mimeType = 'application/pdf' or mimeType = '{_GOOGLE_DOC}')")  # FS-1.4: PDFs (Docs export as PDF)


def _drive_find(session, name: str, exact: bool) -> list[dict]:
    data = _get(session, DRIVE, {"q": _drive_query(name, exact), "fields": "files(id,name,mimeType,modifiedTime)",
                                 "orderBy": "modifiedTime desc", "pageSize": 20}, "Google Drive")
    return data.get("files", [])


def _drive_file(session, ref: str) -> dict:
    """DR-1.2: a Drive URL or id, or a name that matches exactly one file (as FS-1.3)."""
    m = re.search(r"/d/([A-Za-z0-9_-]{20,})", ref) or re.search(r"[?&]id=([A-Za-z0-9_-]{20,})", ref)
    if m or re.fullmatch(r"[A-Za-z0-9_-]{25,}", ref.strip()):
        fid = m.group(1) if m else ref.strip()
        return _get(session, f"{DRIVE}/{fid}", {"fields": "id,name,mimeType,modifiedTime"}, "Google Drive")
    found = _drive_find(session, ref.strip(), exact=True)
    if len(found) != 1:
        raise ToolError(f"no PDF or Google Doc named '{ref}' in Google Drive" if not found
                        else f"{len(found)} files in Google Drive are named '{ref}'; give its link instead")
    return found[0]


def _drive(agent: Agent, operation: str, args: dict, run_id: str | None) -> dict:
    from bta.tools import files
    session = connected.google_session(agent, run_id)
    if operation == "find_files":
        return {"files": _drive_find(session, args["name"], exact=False)}
    if operation == "download":
        f = _drive_file(session, args["file"])
        if f.get("mimeType") == _GOOGLE_DOC:  # a Google Doc is exported as a PDF
            data = _get(session, f"{DRIVE}/{f['id']}/export", {"mimeType": "application/pdf"}, "Google Drive", raw=True)
            name = f["name"] + ".pdf"
        elif f.get("mimeType") == "application/pdf":
            data = _get(session, f"{DRIVE}/{f['id']}", {"alt": "media"}, "Google Drive", raw=True)
            name = f["name"] if f["name"].lower().endswith(".pdf") else f["name"] + ".pdf"
        else:
            raise ToolError(f"'{f['name']}' isn't a PDF or a Google Doc (FS-1.4)")
        try:  # DR-1.3: a new file in the store, never over an existing one (FS-1.2)
            out = files.save_output(agent.customer_id, name, data, run_id, None,
                                    {"kind": "downloaded", "from": "google_drive", "drive_id": f["id"]})
        except files.FileError as e:
            raise ToolError(str(e))
        return {"file": out["name"], "from": f"Google Drive: {f['name']}", "modified": f.get("modifiedTime")}
    raise ToolError(f"'{operation}' is not an operation of Google Drive")


# --- business knowledge (doc 11), a local service -----------------------------------------------------------------

def _business(agent: Agent, operation: str, args: dict, run_id: str | None, requested_by: str | None,
              origin: dict) -> dict:
    if operation == "find_records":
        records = business.latest(agent.customer_id, [args["collection"]])
        index = business.by_id(business.latest(agent.customer_id))
        found = records if args["query"].strip() == "*" else business.resolve(args["query"], records, args["collection"])
        return {"records": business.rows(found, index)}
    if operation == "draft_change":
        try:
            raw = json.loads(args["changes"]) if isinstance(args["changes"], str) else args["changes"]
            changes = [business.Change(**c) for c in raw]
        except Exception as e:
            raise ToolError(f"the changes aren't in the expected form: {str(e)[:200]}")
        try:
            cs_id, issues = business.draft(agent.customer_id, changes, requested_by or "unknown", run_id, origin)
        except business.BusinessError as e:
            raise ToolError(str(e))
        if issues:
            raise ToolError("; ".join(i.message for i in issues))
        return {"change_set": cs_id, "items": [{k: it[k] for k in ("op", "collection", "name")}
                                               for it in business.change_set(cs_id)["items"]]}
    raise ToolError(f"'{operation}' is not an operation of Business knowledge")
