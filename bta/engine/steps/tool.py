"""Tool step agent (TE-3.8 / TL-1.3): one service operation, run by code, once per input row if it has rows."""

import json
import re


from bta import db
from bta.knowledge import business
from bta.tools import classify, pdf, texts
from bta.tools import executor as tools
from bta.config import (industry_pack, service_profiles)
from bta.browser.executor import safe_field_name
from bta.engine.planner import Plan, SubtaskPlan
from bta.engine.run_context import RunContext, StopRun
from bta.safety import policy
from bta.engine.steps.common import _found, _record_instruction, _save_checkpoint
from bta.engine.steps.proposals import _changes_from_rows, _decide_change_set, _propose_label_rules


_TEMPLATE = re.compile(r"\{\{\s*(record|row|subtask):([^}]+?)\s*\}\}")


def _fill_args(ctx: RunContext, args: dict, row: dict | None, records: list[dict]) -> dict:
    """Arguments may name a record's field, {{record:<name>.<field>}}, an input row's field, {{row:<field>}}, or a
    field of an earlier subtask's one-row output, {{subtask:<i>.<field>}}. Code fills them in from the run's records
    and outputs; a model never sees record values (BK-2.4)."""
    index = business.by_id(records)
    by_name = {business.name(r, index).lower(): r for r in records}

    def sub(m):
        kind, ref = m.group(1), m.group(2).strip()
        if kind == "subtask":
            src, _, field = ref.partition(".")
            out = db.one("SELECT output FROM subtasks WHERE run_id = ? AND idx = ?", ctx.run_id,
                         int(src) if src.isdigit() else -1)
            rows = (out or {}).get("output") or []
            if len(rows) != 1 or field not in rows[0]:
                raise StopRun("validation_failed", f"the argument names {ref}, but that subtask's output isn't one row "
                              f"with '{field}'")
            return str(rows[0][field])
        if kind == "row":
            if row is None or ref not in row:
                raise StopRun("validation_failed", f"the argument names input field '{ref}', which the row doesn't have")
            return str(row[ref])
        name, _, field = ref.rpartition(".")
        rec = by_name.get(name.lower())
        if rec is None or field not in rec["fields"]:
            raise StopRun("validation_failed", f"the argument names {ref}, which isn't a field of a record in this run")
        v = rec["fields"][field]
        if isinstance(v, dict):  # named facts (BK-1.2b)
            return business.facts_text(v)
        if isinstance(v, list):  # links give the linked records' names
            return "; ".join(business.name(index[x], index) if x in index else str(x) for x in v)
        return business.name(index[v], index) if v in index else str(v)  # a link gives the linked record's name

    return {k: _TEMPLATE.sub(sub, v) for k, v in args.items()}


def _header_index(values: list[list]) -> int:
    """TL-1.10: where a range's column names are when the plan doesn't say: the first of its top rows that is
    nearly as wide as the widest, so a title or a blank row above the table is skipped."""
    top = [sum(1 for c in r if str(c).strip()) for r in values[:10]]
    widest = max(top, default=0)
    need = max(1, -(-widest * 6 // 10)) if widest > 1 else 1
    return next((i for i, n in enumerate(top) if n >= need and n > 0), 0)


def _result_rows(operation: str, result: dict, args: dict | None = None) -> list[dict]:
    """A tool's structured result as output rows: a sheet range keyed by its first row, record lists, a new file's
    name, or one row."""
    if result.get("file") and result.get("from"):  # a new file (PDF-1.1)
        return [{"file": result["file"], "from": result["from"]}]
    if operation == "read_range":
        values = result.get("values") or []
        given = str((args or {}).get("header_row") or "").strip()  # TL-1.10
        header = max(int(given) - 1, 0) if given else _header_index(values)
        values = values[header:]
        if not values:
            return []
        headers = [safe_field_name(str(h)) or f"column_{i + 1}" for i, h in enumerate(values[0])]
        return [dict(zip(headers, [str(c) for c in r] + [""] * (len(headers) - len(r)))) for r in values[1:]]
    for key in ("records", "fields", "pages", "rows", "sheets"):
        if isinstance(result.get(key), list):
            return result[key]
    return [result]


async def _tool(ctx: RunContext, plan: Plan, idx: int, s: SubtaskPlan, rows_in: list[dict], records: list[dict],
                checkpoint: dict):
    """TE-3.8 / TL-1.3: one operation, run by code. With input rows, once per row. An irreversible operation is
    reserved and checkpointed before the call (TL-1.5), and a retried write checks before writing (TL-1.7)."""
    op = service_profiles()[s.service_id].operations[s.operation]
    args = {a.name: a.value for a in s.args}
    from_rows = s.service_id == "business_knowledge" and s.operation == "draft_change" and bool(s.input_source)
    iterations = [None] if (not s.input_source or from_rows) else rows_in
    outputs = []
    for r_i, row in enumerate(iterations):
        cp = checkpoint["rows"].get(str(r_i))
        if cp and cp["status"] == "done":
            outputs.extend(cp["output"])
            continue
        ctx.check_controls()
        call = dict(args)
        if from_rows:
            call["changes"] = await _changes_from_rows(ctx, s, rows_in, records)
        call = _fill_args(ctx, call, row, records)
        if s.service_id == "classify" and not str(call.get("rules") or "").strip():
            # BK-1.6a / CL-1.4: the customer's label rules apply, and what history labels consistently is proposed
            # into them, whether or not the plan named them: learning doesn't depend on the planner remembering.
            coll = industry_pack().label_rules
            if coll and coll in ctx.role.knowledge_collections:
                call["rules"] = coll
        shown = dict(call)
        if s.service_id == "pdf" and "values" in call:  # PDF-1.5: sensitive fields' values never reach the log
            try:
                shown["values"] = json.dumps(pdf.masked(json.loads(call["values"])))
            except Exception:
                pass
        _record_instruction(ctx, idx, f"{s.service_id}.{s.operation}({json.dumps(shown)[:4000]})")
        refused = policy.check(policy.Call(ctx, idx, "tool", "service", s.operation, call, service_id=s.service_id))
        if refused:  # GA-3.9: checked again at call time, not only when the plan was validated
            raise StopRun("forbidden_action", f"{s.service_id}.{s.operation}: {'; '.join(refused)}")
        if op.irreversible:
            ctx.reserve_irreversible(idx, f"{s.service_id}.{s.operation}")
            checkpoint["rows"][str(r_i)] = {"status": "submitting"}
            _save_checkpoint(ctx, idx, checkpoint)
        origin = {"source": "rows from subtask input" if s.input_source else "request", "subtask": idx + 1}
        try:
            if s.service_id == "classify":  # CL-1.1: its model stage runs on the run's token meter
                result = await classify.run(ctx.agent, call, ctx.meter)
                _propose_label_rules(ctx, idx, call, result)
            elif s.service_id == "texts":  # SM-1.7: picking the recipient may use the classifier, on the run's meter
                result = await texts.run(ctx.agent, s.operation, call, ctx.run_id, ctx.meter,
                                         attempted=bool(cp and cp["status"] == "submitting"))
            else:
                result = tools.run(ctx.agent, s.service_id, s.operation, call, ctx.run_id, ctx.user_id, origin)
        except tools.ToolError as e:
            raise StopRun("tool_failed", f"{s.service_id}.{s.operation}: {e}")
        except Exception as e:  # e.g. connected.NotConnected (CA-1.5)
            raise StopRun("tool_failed", f"{s.service_id}.{s.operation}: {type(e).__name__}: {e}")
        ctx.emit(idx, "action", f"Ran {s.service_id}.{s.operation}" + (" (already done earlier)" if result.get("already_written") else "")
                 + (f": wrote {result['file']}" if result.get("from") else ""))
        if result.get("from"):  # FS-1.2: the file records the subtask that made it
            db.execute("UPDATE files SET subtask_index = ? WHERE run_id = ? AND name = ?", idx, ctx.run_id, result["file"])
        if op.irreversible:
            ctx.record_irreversible(idx, r_i, f"{s.goal}" + (f" — row {r_i + 1}" if row else ""), True,
                                    "read back after writing" if not result.get("already_written") else "already written")
        rows = _result_rows(s.operation, result, call)
        if s.service_id == "texts":  # SM-1.6: the report shows every text written, and that it wasn't sent
            ctx.add_flag("texts", {k: result[k] for k in ("to", "phone", "message", "sent", "test") if k in result})
        if result.get("change_set"):
            rows = [_decide_change_set(ctx, plan, idx, s, result["change_set"])]
        checkpoint["rows"][str(r_i)] = {"status": "done", "output": rows}
        _save_checkpoint(ctx, idx, checkpoint)
        outputs.extend(rows)
        if _found(ctx, idx, s, rows, iterations, r_i, checkpoint):
            break
    return outputs, {"passed": True, "method": "by code" + ("; read back" if op.irreversible else "")}


async def run(t):
    return await _tool(t.ctx, t.plan, t.idx, t.step, t.rows_in, t.records, t.checkpoint)
