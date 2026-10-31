"""Tool executor (doc 10). Runs one service operation by code with the customer's connected account (TL-1.3).

No model is in the call path. Results are structured data and are treated as untrusted (TL-1.4).
"""

import re
import time
import urllib.parse

from bta import connected
from bta.config import Agent, Role, service_profiles

SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"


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
    missing = [a for a in op.args if not str(args.get(a) or "").strip()]
    extra = [a for a in args if a not in op.args]
    if missing:
        errors.append(f"{p.name} {operation}: missing argument(s) {', '.join(missing)}")
    if extra:
        errors.append(f"{p.name} {operation}: unknown argument(s) {', '.join(extra)}")
    if not role.allows(op.action_type):
        errors.append(f"{p.name} {operation} is a '{op.action_type}' action, which isn't allowed")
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


def _get(session, url: str, params: dict | None = None) -> dict:
    for attempt in (1, 2):  # TL-1.6: a read may be retried once
        r = session.get(url, params=params, timeout=20)
        if r.status_code in (429, 500, 502, 503) and attempt == 1:
            time.sleep(2)
            continue
        if r.status_code == 401:
            raise connected.NotConnected("Google rejected the connected account's token")
        if r.status_code in (403, 404):
            reason = _google_reason(r)
            if "has not been used in project" in reason or "is disabled" in reason:
                raise ToolError("the Google Sheets API isn't enabled for autotab-lite's OAuth client project")
            raise ToolError(f"Google Sheets returned HTTP {r.status_code}: the sheet doesn't exist or isn't shared "
                            "with the connected account")
        if not r.ok:
            raise ToolError(f"Google Sheets returned HTTP {r.status_code}")
        return r.json()
    raise ToolError("Google Sheets kept returning errors")


def run(agent: Agent, service_id: str, operation: str, args: dict, run_id: str | None) -> dict:
    """Runs one operation and returns its structured result. Raises ToolError or connected.NotConnected."""
    if service_id != "google_sheets":
        raise ToolError(f"service '{service_id}' isn't supported")  # P1 (interface)
    session = connected.google_session(agent, run_id)
    sid = spreadsheet_id(args["spreadsheet"])
    if operation == "list_sheets":
        data = _get(session, f"{SHEETS}/{sid}", {"fields": "properties.title,sheets.properties(title,gridProperties)"})
        return {"title": data["properties"]["title"],
                "sheets": [{"title": s["properties"]["title"],
                            "rows": s["properties"].get("gridProperties", {}).get("rowCount"),
                            "columns": s["properties"].get("gridProperties", {}).get("columnCount")}
                           for s in data.get("sheets", [])]}
    if operation == "read_range":
        data = _get(session, f"{SHEETS}/{sid}/values/{urllib.parse.quote(args['range'], safe='')}",
                    {"valueRenderOption": "FORMATTED_VALUE"})
        return {"range": data.get("range"), "values": data.get("values", [])}
    raise ToolError(f"'{operation}' is not an operation of Google Sheets")
