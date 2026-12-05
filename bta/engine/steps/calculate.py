"""Calculate step agent (TE-2.7): a stored formula over named inputs, run by code, never by a model."""

from decimal import Decimal


from bta import db
from bta.knowledge import user as knowledge
from bta.knowledge.user import FormulaError, FormulaSpec
from bta.engine.planner import Plan, SubtaskPlan
from bta.engine.run_context import RunContext, StopRun


def _arg_value(ref: str, plan: Plan, ctx: RunContext) -> str:
    """FormulaArg.value_from: one value from a one-row source."""
    kind, _, rest = ref.partition(":")
    src, _, field = rest.partition(".")
    if kind == "subtask":
        rows = db.one("SELECT output FROM subtasks WHERE run_id = ? AND idx = ?", ctx.run_id, int(src))["output"] or []
    else:
        t = next(t for t in plan.extracted_inputs if t.name == src)
        rows = [dict(zip(t.columns, r)) for r in t.rows]
    if len(rows) != 1:
        raise StopRun("calculation_failed", f"{ref} needs exactly one row, found {len(rows)}")
    return rows[0].get(field)


def _calculate(ctx: RunContext, idx: int, s: SubtaskPlan, rows: list[dict], entries: list[dict],
               recs: list[tuple[dict, str]]) -> list[dict]:
    """TE-2.7 / UK-2.3: the stored structured formula (a user's, or a rule record's, BK-2.5), applied in code to each
    row. Inputs come from the row, the sum of a row field over all rows, the number of rows, or one value from a
    one-row source."""
    entry = next((e for e in entries if e["name"].lower() == (s.formula or "").lower()), None)
    if entry:
        spec, label = FormulaSpec(**entry["formula_spec"]), f"{entry['name']} v{entry['version']}"
    else:
        rule, rule_name = next((r, n) for r, n in recs if n.lower() == (s.formula or "").lower())
        spec, label = FormulaSpec(**rule["fields"]["formula"]), f"{rule_name} v{rule['version']}"
    plan = Plan(**db.get_run(ctx.run_id)["plan"])
    fixed = {}
    for a in s.formula_args:
        if a.value_from:
            fixed[a.formula_input] = _arg_value(a.value_from, plan, ctx)
        elif a.aggregate == "count":
            fixed[a.formula_input] = Decimal(len(rows))
        elif a.aggregate == "sum":
            try:
                fixed[a.formula_input] = sum(Decimal(str(r.get(a.row_field)).replace(",", "").replace("$", ""))
                                             for r in rows)
            except Exception:
                raise StopRun("calculation_failed", f"'{a.row_field}' isn't a number in every row")
    # Arguments that aren't formula inputs (a due date, a period) are carried into every output row for later subtasks
    carried = {a.formula_input: fixed[a.formula_input] for a in s.formula_args
               if a.formula_input not in {x.name for x in spec.inputs} and a.formula_input in fixed}
    out = []
    for i, r in enumerate(rows):
        values = {a.formula_input: fixed.get(a.formula_input, r.get(a.row_field)) for a in s.formula_args}
        try:
            value = knowledge.evaluate(spec, values)
        except FormulaError as e:
            raise StopRun("calculation_failed", f"row {i + 1}: {e}")
        out.append({**r, **{k: str(v) for k, v in carried.items()},
                    spec.output: str(value) if isinstance(value, Decimal) else value})
        ctx.emit(idx, "calculation", f"Row {i + 1}: {label} → {spec.output} = {value}")
    return out


async def run(t):
    return _calculate(t.ctx, t.idx, t.step, t.rows_in, t.entries, t.recs), {"method": "deterministic formula"}
