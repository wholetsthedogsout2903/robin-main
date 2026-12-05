"""Business knowledge from step outputs (BK-2.5, BK-3.2 to BK-3.4, BK-6.2): matching rows to records, proposals, and
the run's live change set."""

import json
import re
from typing import Literal

from pydantic import BaseModel

from bta import db
from bta.knowledge import business
from bta.engine import llm
from bta.config import (industry_pack, settings)
from bta.engine.planner import NamedValue, Plan, SubtaskPlan
from bta.engine.run_context import RunContext, StopRun
from bta.safety.sensitive import scrub
from bta import prompts


class MappedChange(BaseModel):
    """A change as a model returns it: fields as name/value pairs, since structured output can't fill a free-form
    object (it comes back empty)."""
    op: Literal["add", "update", "retire"]
    collection: str
    record: str | None = None
    fields: list[NamedValue] = []

    def change(self) -> business.Change:
        return business.Change(op=self.op, collection=self.collection, record=self.record,
                               fields={f.name: f.value for f in self.fields})


class ChangeMapping(BaseModel):
    changes: list[MappedChange]

    def as_changes(self) -> list[business.Change]:
        return [c.change() for c in self.changes]


CHANGE_SYSTEM = prompts.load("rows_to_changes")


async def _changes_from_rows(ctx: RunContext, s: SubtaskPlan, rows: list[dict], records: list[dict]) -> str:
    """BK-5.5: a model maps rows from a source to changes; code then checks them, and they wait for review."""
    pack = industry_pack()
    schema = {k: {f: d.type for f, d in c.fields.items()} for k, c in pack.collections.items()
              if k in ctx.role.knowledge_collections}
    body = (f"Goal: {s.goal}\n\nCollections:\n{json.dumps(schema, indent=1)}\n\nExisting records:\n"
            f"{json.dumps(business.planner_index(business.latest(ctx.agent.customer_id), ctx.role.knowledge_collections)['records'])}"
            f"\n\nSource rows:\n{json.dumps(rows, indent=1)[:12000]}")
    mapping = await llm.structured("form_mapper", ctx.meter, CHANGE_SYSTEM, body, ChangeMapping)
    return json.dumps([c.model_dump() for c in mapping.as_changes()])


def _decide_change_set(ctx: RunContext, plan: Plan, idx: int, s: SubtaskPlan, cs_id: str) -> dict:
    """BK-5.3: the manager's own direct facts are applied now. Anything from another user, or read from a source
    (BK-5.5), waits for the manager's review."""
    from_source = bool(s.input_source) or any(
        p.kind == "tool" and p.service_id != "business_knowledge" for p in plan.subtasks[:idx])
    ctx.add_flag("change_sets", cs_id)
    if business.can_decide(ctx.user_id, ctx.agent.customer_id) and not from_source and ctx.role.allows("edit"):
        business.apply(cs_id, ctx.user_id)
        ctx.emit(idx, "action", f"Applied change set {cs_id}: the manager stated these facts directly (BK-5.3)")
        return {"change_set": cs_id, "status": "applied"}
    ctx.emit(idx, "action", f"Drafted change set {cs_id}; it waits for the manager's review")
    db.notify(ctx.agent.manager_id, ctx.run_id, "change_set", f"Change set {cs_id} waits for your review.")
    return {"change_set": cs_id, "status": "waiting_for_review"}


def _match_records(ctx: RunContext, idx: int, s: SubtaskPlan, rows: list[dict], records: list[dict]) -> list[dict]:
    """BK-2.5: code matches each output row to a record by external identifier. BK-3.2 / BK-3.3: an identifier with
    no record becomes a proposal, and the step stops rather than continuing on stale facts."""
    m = s.match_records
    index = business.by_id(records)
    pool = [r for r in records if r["collection"] == m.collection]
    norm = lambda v: re.sub(r"[\s-]", "", str(v)).lower()  # noqa: E731
    out = []
    for i, row in enumerate(rows):
        value = row.get(m.field)
        found = [r for r in pool if norm((r["external_ids"] or {}).get(m.system, "")) == norm(value)]
        if len(found) != 1:
            pid = business.propose(ctx.agent.customer_id, ctx.run_id, m.collection, None, f"external id ({m.system})",
                                   str(value), f"subtask {idx + 1} output, row {i + 1}")
            ctx.add_flag("proposals", pid)
            raise StopRun("unknown_record", f"row {i + 1}: {m.field} “{value}” matches "
                          f"{'no' if not found else 'more than one'} {m.collection} record; proposal {pid} was made")
        out.append({**row, "record": business.name(found[0], index), "record_id": found[0]["id"]})
    return out


def _propose_label_rules(ctx: RunContext, idx: int, call: dict, result: dict) -> None:
    """CL-1.4: what history labels consistently comes back as proposed label rules, drafted with the run's other
    proposals as one import for the manager (BK-3.4). Only into a rules collection the role reads."""
    coll = str(call.get("rules") or "").strip()
    proposed = result.get("proposed_rules") or []
    if proposed and coll in ctx.role.knowledge_collections:
        ctx.flags.setdefault("proposed_changes", []).extend(
            business.Change(op="add", collection=coll, fields=r).model_dump() for r in proposed)
        ctx.save_flags()
        ctx.emit(idx, "proposal", f"History labels {len(proposed)} key(s) consistently; proposed as label rules in "
                                  f"{coll}, drafted as one import when the run ends")
    summary = "; ".join(f"{lb}: " + ", ".join(f"{n} by {src}" for src, n in counts.items())
                        for lb, counts in (result.get("summary") or {}).items())
    if summary:
        ctx.emit(idx, "classified", f"Labeled {len(result.get('rows') or [])} row(s). {summary}")


async def _propose_records(ctx: RunContext, idx: int, s: SubtaskPlan, rows: list[dict], records: list[dict],
                           item: dict | None = None) -> None:
    """BK-3.4 / BK-6.2: a fact-gathering subtask's rows are mapped to changes (a model drafts, matching existing
    records; code checks them later) and kept on the run, so the whole run is reviewed as one import."""
    collections = [c for c in s.propose_records if c in ctx.role.knowledge_collections]
    if not rows or not collections:
        ctx.emit(idx, "proposal", "No records proposed: " + ("no rows" if not rows else "no collection this role reads"))
        return
    pack = industry_pack()
    schema = {k: business.field_types(pack.collections[k]) for k in collections}
    body = (f"Goal: {s.goal}\n\nCollections:\n{json.dumps(schema, indent=1)}\n\nExisting records:\n"
            f"{json.dumps(business.planner_index(business.latest(ctx.agent.customer_id), ctx.role.knowledge_collections)['records'])}"
            + (f"\n\nThe item these rows were read from (rows about it belong to it):\n{json.dumps(item)}" if item else "")
            + f"\n\nSource rows:\n{json.dumps(rows, indent=1)[:12000]}")
    mapping = await llm.structured("form_mapper", ctx.meter, CHANGE_SYSTEM + IMPORT_RULES, body, ChangeMapping)
    changes = [c.model_dump() for c in mapping.as_changes() if c.collection in collections]
    ctx.flags.setdefault("proposed_changes", []).extend(changes)
    ctx.save_flags()
    cs_id = _draft_live(ctx)  # BK-6.2e: in the change set as soon as it's read, not when the run ends
    ctx.emit(idx, "proposal", f"Mapped {len(rows)} row(s) to {len(changes)} proposed change(s) for "
             f"{', '.join(collections)}" + (f"; change set {cs_id} now has "
                                             f"{len(business.change_set(cs_id)['items'])} for review" if cs_id else ""))


async def _propose_readings(ctx: RunContext, idx: int, s: SubtaskPlan, readings: list[str], stop: StopRun,
                            item: dict | None = None) -> None:
    """BK-6.2b: a fact-gathering step that stopped part way proposes what its reads returned. They weren't checked
    by the verifier, so they're marked as such; the manager reviews them like any import (BK-5)."""
    seen = list(dict.fromkeys(readings))[-settings().thresholds.get("salvage_readings", 3):]
    if not seen:
        return
    ctx.emit(idx, "proposal", f"Stopped part way ({stop.reason}); proposing what was read so far, unverified")
    try:
        await _propose_records(ctx, idx, s, [{"page_reading_unverified": t[:6000]} for t in seen], [], item=item)
    except Exception as e:  # a ceiling already reached can stop this too; the stop itself still stands
        ctx.emit(idx, "proposal", f"Couldn't propose what was read: {scrub(str(e))[:200]}")


IMPORT_RULES = prompts.load("import_rules")


def _keep_incomplete(ctx: RunContext, proposed: list[dict]) -> list[dict]:
    """BK-6.2f: a new record the source didn't show a required field for isn't dropped: it's kept as an open
    proposal naming what's missing, for the manager to complete. The rest go on to the change set."""
    pack, rest = industry_pack().collections, []
    kept = ctx.flags.setdefault("kept_incomplete", [])
    for c in proposed:
        coll = pack.get(c.get("collection"))
        missing = [k for k, f in coll.fields.items() if f.required and k not in (c.get("fields") or {})] \
            if coll and c.get("op") == "add" else []
        if not missing:
            rest.append(c)
            continue
        key = json.dumps([c["collection"], c["fields"]], sort_keys=True)
        if key not in kept:
            seen = {k: business.mask(v) if coll.fields[k].type == "account_number" else v  # BK-1.5: masked
                    for k, v in c["fields"].items() if coll.fields.get(k)}
            business.propose(ctx.agent.customer_id, ctx.run_id, c["collection"], None, ", ".join(missing),
                             f"not shown by the source; seen: {json.dumps(seen)[:400]}", f"run {ctx.run_id}")
            kept.append(key)
            ctx.emit(None, "proposal", f"Kept a {coll.label.lower()} the source didn't show {', '.join(missing)} for, "
                                       "as an open proposal to complete")
    ctx.save_flags()
    return rest


def _draft_live(ctx: RunContext) -> str | None:
    """BK-6.2e: the run's proposals so far, as one change set that grows while the run reads (same id, so the
    manager can open it any time). Once the manager decides it, later proposals start a new one."""
    live = ctx.flags.get("live_change_set")
    if live:
        cs = business.change_set(live)
        if not cs or cs["status"] != "waiting_for_review":  # decided: what it held is done with
            ctx.flags["proposed_changes"] = ctx.flags.get("proposed_changes", [])[ctx.flags.get("live_upto", 0):]
            live = None
    proposed = _keep_incomplete(ctx, ctx.flags.get("proposed_changes") or [])
    if not proposed:
        return live
    cs_id, issues = business.draft_valid(ctx.agent.customer_id, [business.Change(**c) for c in proposed], ctx.user_id,
                                         ctx.run_id, {"source": "import from this run's subtasks"})
    if live and cs_id:  # keep the id the manager may have open: move the redrafted items into it
        items = business.change_set(cs_id)["items"]
        db.execute("DELETE FROM change_sets WHERE id = ?", cs_id)
        db.update("change_sets", {"id": live}, items=items)
        cs_id = live
    elif live:  # nothing checks out any more (every proposal is already in the records): drop the empty draft
        db.execute("DELETE FROM change_sets WHERE id = ?", live)
    ctx.flags["live_change_set"], ctx.flags["live_upto"] = cs_id, len(proposed)
    ctx.flags["proposal_issues"] = [i.message for i in issues][:20]
    ctx.save_flags()
    return cs_id


def _draft_import(ctx: RunContext) -> None:
    """BK-3.4 / BK-6.2: the run's proposed changes become one change set for the manager. What doesn't check out is
    listed in the report, not guessed."""
    if not ctx.flags.get("proposed_changes") and not ctx.flags.get("live_change_set"):
        return
    cs_id = _draft_live(ctx)
    issues = ctx.flags.get("proposal_issues") or []
    ctx.flags.pop("proposed_changes", None)
    ctx.flags.pop("live_change_set", None)
    ctx.flags.pop("live_upto", None)
    if issues:
        ctx.emit(None, "proposal", f"{len(issues)} proposed change(s) left out: " + "; ".join(issues[:5]))
    if cs_id is None:
        ctx.save_flags()
        ctx.emit(None, "proposal", "No records proposed: nothing new or nothing that checks out")
        return
    if cs_id not in (ctx.flags.get("change_sets") or []):
        ctx.add_flag("change_sets", cs_id)
    n = len(business.change_set(cs_id)["items"])
    db.notify(ctx.agent.manager_id, ctx.run_id, "change_set", f"Change set {cs_id} proposes {n} record change(s).")
    ctx.emit(None, "proposal", f"Proposed {n} record change(s) as change set {cs_id} for review")
