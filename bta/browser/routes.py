"""SP-2.2 to SP-2.5: the routes a site's map keeps, each for one kind of goal ("a utility bill for an address"):
the steps that last reached a checked result, the runs that did, and whether it still works. A route is a hint for
the next subagent with that kind of goal, never an instruction and never a guardrail. The map changes only when a
run ends (CO-2.9): code files each browser subagent's route from how it ended."""

import json
import re
import time

from bta import db
from bta.safety.sensitive import scrub

MAX_STEPS = 25
MAX_SHOWN = 12
SIGNED_IN_PAGE = "signed-in page"  # SP-2.6: where a session was last confirmed; kept by the sign-in code, never a brief's


def kind_of(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())[:120]


def _step_text(step: dict) -> str:
    """One step, as structure: a control's label, the page it was on, and for typing only the field, never a value.
    A label with digits or an @ is a record's value, so it reads as "the item"."""
    verb, text = step.get("verb", ""), str(step.get("text") or "")
    if verb == "type":
        return f"type into {step.get('field') or 'a field'}"
    if verb == "open":
        return f"open {text.split('?')[0]}"
    label = "the item" if re.search(r"[0-9@]", text) else f'"{scrub(text)[:60]}"'
    page = str(step.get("page") or "").split("?")[0]
    return f"{verb} {label}" + (f" (on {page})" if page else "")


def steps_of(report: dict) -> str:
    """The route a subagent's report gives: its checked actions, or else the way code saw it go."""
    if report.get("actions"):
        return " → ".join(_step_text(s) for s in report["actions"][:MAX_STEPS])
    return scrub(str(report.get("route") or ""))[:1500]


def current(customer_id: str, site_id: str, kind: str) -> dict | None:
    return db.one("SELECT * FROM site_routes WHERE customer_id = ? AND site_id = ? AND kind = ? AND state = 'current' "
                  "ORDER BY updated_at DESC", customer_id, site_id, kind_of(kind))


def listing(customer_id: str, site_id: str) -> list[dict]:
    """What the coordinator and a subagent see: each kind of goal's current route, and routes that stopped working
    with where they broke, most recent first."""
    rows = db.query("SELECT * FROM site_routes WHERE customer_id = ? AND site_id = ? AND state IN ('current', 'stale') "
                    "AND kind != ? ORDER BY updated_at DESC LIMIT ?", customer_id, site_id, SIGNED_IN_PAGE, MAX_SHOWN)
    out = []
    for r in rows:
        runs = json.loads(r["runs"] or "[]")
        item = {"kind": r["kind"], "state": r["state"], "steps": r["steps"],
                "last_worked": time.strftime("%Y-%m-%d", time.localtime(runs[-1]["at"])) if runs else None}
        if r["state"] == "stale":
            item["broke_at"] = r["broke_at"]
        out.append(item)
    return out


def file(customer_id: str, site_id: str, kind: str, run_id: str, steps: str, worked: bool,
         handed: str | None = None, broke_at: str = "") -> None:
    """SP-2.3: after the run. A route handed to a subagent that no longer matched is marked stale where it broke;
    a route that reached a checked result becomes the kind's current one (the same steps again just add the run)."""
    kind, now = kind_of(kind), db.now()
    if not kind:
        return
    if handed and broke_at:
        db.update("site_routes", {"id": handed}, state="stale", broke_at=f"{scrub(broke_at)[:300]} (run {run_id})",
                  updated_at=now)
    if not (worked and steps):
        return
    cur = current(customer_id, site_id, kind)
    if cur and cur["steps"] == steps:
        runs = (json.loads(cur["runs"] or "[]") + [{"run": run_id, "at": now}])[-10:]
        db.update("site_routes", {"id": cur["id"]}, runs=json.dumps(runs), updated_at=now)
        return
    rid = db.new_id()
    db.execute("INSERT INTO site_routes (id, customer_id, site_id, kind, steps, state, broke_at, runs, replaced_by, "
               "created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'current', '', ?, '', ?, ?)", rid, customer_id, site_id,
               kind, steps, json.dumps([{"run": run_id, "at": now}]), now, now)
    if cur:
        db.update("site_routes", {"id": cur["id"]}, state="replaced", replaced_by=rid, updated_at=now)
    for old in db.query("SELECT id FROM site_routes WHERE customer_id = ? AND site_id = ? AND kind = ? AND "
                        "state = 'stale'", customer_id, site_id, kind):
        db.update("site_routes", {"id": old["id"]}, state="replaced", replaced_by=rid, updated_at=now)


def file_run(customer_id: str, run_id: str, subagents: list[dict]) -> int:
    """Files every browser subagent's route of a run that ended; returns how many it filed."""
    n = 0
    for s in subagents:
        brief, report = s.get("brief") or {}, s.get("report") or {}
        if not brief.get("site_id") or kind_of(brief.get("goal_kind")) in ("", SIGNED_IN_PAGE):
            continue
        worked = s.get("status") == "done"
        steps = steps_of(report) if worked else ""
        handed = report.get("route_handed") or None
        broke = str(report.get("route_broke") or "")
        if not (steps or (handed and broke)):
            continue
        file(customer_id, brief["site_id"], brief["goal_kind"], run_id, steps, worked, handed, broke)
        n += 1
    return n
