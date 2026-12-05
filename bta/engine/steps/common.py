"""What every step agent shares: checkpoints and the instruction log (TE-5.3, UO-1.2), row checks, and how
knowledge and records are shown to a model (TE-3.4, BK-2.4)."""

import json
from decimal import Decimal


from bta import db
from bta.knowledge import business
from bta.engine.planner import SubtaskPlan
from bta.engine.run_context import RunContext
from bta.safety.sensitive import scrub
from bta.engine.validator import subtask_action_types


READ_ONLY_FORBIDDEN = {"edit", "submit", "create_draft", "send", "delete", "pay", "publish", "change_settings"}


def _writes(s: SubtaskPlan) -> bool:
    return bool(set(subtask_action_types(s)) - {"read", "download"})


def _save_checkpoint(ctx: RunContext, idx: int, checkpoint: dict) -> None:
    db.update("subtasks", {"run_id": ctx.run_id, "idx": idx}, checkpoint=checkpoint)  # TE-5.3


def _record_instruction(ctx: RunContext, idx: int, text: str) -> None:
    """UO-1.2 / UO-1.8: the exact instruction the executor received, kept with the subtask."""
    db.update("subtasks", {"run_id": ctx.run_id, "idx": idx}, instruction=scrub(text)[:20000])


def validate_rows(rows: list[dict], fields) -> list[str]:
    """TE-5.2: outputs are checked against the expected schema before the next subtask starts."""
    errors = []
    for i, r in enumerate(rows):
        for f in fields:
            v = r.get(f.name)
            if v is None or v == "":
                if not getattr(f, "optional", False):
                    errors.append(f"row {i + 1}: missing '{f.name}'")
            elif business._PLACEHOLDER.fullmatch(str(v).strip()):
                continue  # "none": the step says the record has none (browse_step), whatever the type
            elif f.type == "number":
                try:
                    Decimal(str(v).replace(",", "").replace("$", ""))
                except Exception:
                    errors.append(f"row {i + 1}: '{f.name}' is not a number")
    return errors


def _knowledge_text(entries: list[dict]) -> str:
    if not entries:
        return "none"
    return "\n".join(f"- {e['name']} ({e['type']}): {e['content'] or json.dumps(e['formula_spec'])}" for e in entries)


def _records_text(recs: list[tuple[dict, str]], records: list[dict] | None = None) -> str:
    """BK-2.4 / BK-4.4: only this subtask's records, as shown fields (account numbers masked)."""
    if not recs:
        return "none"
    index = business.by_id(records or [r for r, _ in recs])
    return "\n".join(f"- {n} ({r['collection']}): {json.dumps(business.shown_fields(r, index), ensure_ascii=False)}" for r, n in recs)


def _found(ctx: RunContext, idx: int, s: SubtaskPlan, rows: list[dict], iterations: list, r_i: int,
           checkpoint: dict) -> bool:
    """TE-3.6c: a search step stops at the first item that gave rows; the items after it aren't needed."""
    if not (s.until_found and rows and r_i < len(iterations) - 1):
        return False
    for k in range(r_i + 1, len(iterations)):
        checkpoint["rows"][str(k)] = {"status": "done", "output": [], "not_needed": True}
    _save_checkpoint(ctx, idx, checkpoint)
    ctx.emit(idx, "found", f"Found it on item {r_i + 1} of {len(iterations)}; the other {len(iterations) - r_i - 1} "
                           "aren't needed")
    return True
