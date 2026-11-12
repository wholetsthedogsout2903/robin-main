"""Plan validator (TE-2.4): an automated, non-LLM check of the plan before any site is touched (TE-2.5)."""

import re

from bta.knowledge import business
from bta.accounts import credentials
from bta.tools import executor as tools
from bta.accounts import verification
from bta.config import Agent, Role, SiteProfile, service_profiles
from bta.safety.guardrails import IRREVERSIBLE_TYPES
from bta.engine.planner import Plan, SubtaskPlan


def effective_forbidden(role: Role, plan: Plan) -> set[str]:
    """GA-1.4: a prompt can narrow the role but never widen it."""
    return {t for t, rule in role.action_rules.items() if rule != "allowed"} | set(plan.prompt_forbidden_actions)


def resolve_knowledge(names: list[str], entries: list[dict]) -> tuple[dict[str, dict], list[str]]:
    """UK-2.4: every referenced name must match exactly one entry."""
    resolved, errors = {}, []
    for name in names:
        matches = [e for e in entries if e["name"].strip().lower() == name.strip().lower()]
        if len(matches) == 1:
            resolved[name] = matches[0]
        elif not matches:
            errors.append(f"knowledge entry '{name}' does not exist")
        else:
            errors.append(f"knowledge reference '{name}' matches more than one entry")
    return resolved, errors


def subtask_action_types(s: SubtaskPlan) -> set[str]:
    """Every action type a subtask needs: what the planner listed, plus what its kind implies."""
    needed = set(s.action_types)
    if s.kind == "form":
        # Saving an existing record can be only an edit (GA-1.2): what its button is gets checked by the
        # classifier right before the click (GA-3.2), so here the planner's types decide. A new one is a submit.
        needed |= {"edit"} | ({"submit"} if s.submit and s.form_target != "existing" else set())
    if s.kind == "tool":
        p = service_profiles().get(s.service_id or "")
        op = p.operations.get(s.operation or "") if p else None
        if op:
            needed.add(op.action_type)
    return needed


def _formula_inputs(s: SubtaskPlan, resolved: dict, rules: dict[str, dict]) -> list[str] | None:
    """The input names of a calculate subtask's formula: a user knowledge formula or a rule record (BK-1.6)."""
    entry = resolved.get(s.formula or "")
    if entry and entry["type"] == "formula":
        return [i["name"] for i in entry["formula_spec"]["inputs"]]
    rule = rules.get((s.formula or "").strip().lower())
    if rule:
        return [i["name"] for i in rule["fields"]["formula"]["inputs"]]
    return None


def check_granularity(label: str, s: SubtaskPlan, columns: list[str] | None) -> list[str]:
    """TE-2.9 / TE-2.10: how small a subtask must be, checked by code."""
    errors = []
    needed = subtask_action_types(s)
    irreversible = sorted(needed & IRREVERSIBLE_TYPES)
    if len(irreversible) > 1:
        errors.append(f"{label}: has more than one kind of irreversible action ({', '.join(irreversible)}); split it "
                      "(TE-2.9)")
    if s.kind == "browse" and needed - {"read"}:
        errors.append(f"{label}: browse subtasks are read-only, but it needs {', '.join(sorted(needed - {'read'}))}; "
                      "changes belong in form or tool subtasks (TE-2.9)")
    if s.kind == "tool" and not (s.service_id and s.operation):
        errors.append(f"{label}: a tool subtask names one service and one operation (TE-2.9)")
    row_refs = sorted({m for a in s.args for m in re.findall(r"\{\{\s*row:([^}]+?)\s*\}\}", a.value)})
    if row_refs and columns is None and not s.input_source:
        errors.append(f"{label}: arguments use {{{{row:...}}}} but the subtask has no input_source")
    elif row_refs and columns is not None:
        missing = [r for r in row_refs if r not in columns]
        if missing:
            errors.append(f"{label}: arguments use row field(s) {', '.join(missing)}, which its input rows don't have")
    if s.kind == "form" and s.form_target == "existing":
        if not s.locate_by:
            errors.append(f"{label}: a form on existing records must name the row fields that identify each record "
                          "(locate_by, TE-2.10)")
        elif columns is not None:
            unknown = [f for f in s.locate_by if f not in columns]
            if unknown:
                errors.append(f"{label}: locate_by field(s) {', '.join(unknown)} aren't in its input rows (TE-2.10)")
    return errors


def validate(plan: Plan, agent: Agent, role: Role, profiles: dict[str, SiteProfile],
             knowledge_entries: list[dict], records: list[dict] | None = None) -> list[str]:
    """Return a list of specific reasons the plan is invalid. An empty list means it passed. `records` are the
    business records the plan's record_refs resolved to (BK-2.2)."""
    errors = []
    limits = role.limits
    forbidden = effective_forbidden(role, plan)
    tables = {t.name: t for t in plan.extracted_inputs}
    records = records or []
    index = business.by_id(records)
    named = {business.name(r, index).lower(): r for r in records}
    rules = {n: r for n, r in named.items() if "formula" in r["fields"]}
    columns: dict[str, list[str] | None] = {f"prompt:{n}": t.columns for n, t in tables.items()}

    if not plan.subtasks and not plan.summary.strip():  # CV-1.8: a status question may need no steps
        errors.append("the plan has no subtasks")
    if len(plan.subtasks) > limits.max_subtasks:
        errors.append(f"the plan has {len(plan.subtasks)} subtasks; the limit is {limits.max_subtasks}")

    referenced = set(plan.knowledge_refs) | {n for s in plan.subtasks for n in s.knowledge}
    referenced |= {s.formula for s in plan.subtasks if s.formula}
    referenced = {r for r in referenced if r.strip().lower() not in rules}  # rule records aren't user knowledge
    resolved, k_errors = resolve_knowledge(sorted(referenced), knowledge_entries)
    errors += k_errors

    row_counts: dict[str, int] = {f"prompt:{n}": len(t.rows) for n, t in tables.items()}
    expected_irreversible = 0
    for i, s in enumerate(plan.subtasks):
        label = f"subtask {i + 1}"
        for ref in s.records:  # BK-2.4: only records the plan resolved
            if ref.strip().lower() not in named:
                errors.append(f"{label}: record '{ref}' isn't one of the plan's resolved records")
        if s.kind == "calculate":
            if s.site_id:
                errors.append(f"{label}: calculate subtasks run in code and can't use a site")
            inputs = _formula_inputs(s, resolved, rules)
            if inputs is None:
                errors.append(f"{label}: '{s.formula}' is not a stored formula or rule")
            else:
                mapped = {a.formula_input for a in s.formula_args
                          if a.row_field or a.aggregate == "count"
                          or (a.value_from and _value_source_ok(a.value_from, i, tables))}
                missing = [n for n in inputs if n not in mapped]
                if missing:
                    errors.append(f"{label}: formula inputs not mapped to row fields: {', '.join(missing)}")
        elif s.kind == "tool":
            if s.site_id:
                errors.append(f"{label}: tool subtasks use a service, not a site")
            errors += [f"{label}: {e}" for e in tools.check(role, s.service_id or "", s.operation or "",
                                                            {a.name: a.value for a in s.args})]  # TL-1.2
        else:
            p = profiles.get(s.site_id or "")
            if p is None:
                errors.append(f"{label}: site '{s.site_id}' has no site profile")  # SP-1.1
            else:
                if s.site_id not in role.allowed_sites:
                    errors.append(f"{label}: site '{s.site_id}' is not allowed for this agent's role")
                if not p.approved:
                    errors.append(f"{label}: automation on '{s.site_id}' is not approved")  # SP-1.2
                if p.login_config is not None:  # public sites need none
                    errors += [f"{label}: {e}" for e in _login_errors(agent.id, s)]  # CR-1.6, CR-1.1a
                if p.verification.channels and not verification.any_usable(agent.id, p):  # VF-2.1, VF-2.5
                    offered = ", ".join(c.type for c in p.verification.channels)
                    errors.append(f"{label}: '{s.site_id}' may ask the agent to verify itself ({offered}), but no "
                                  "connected channel can receive its code")
        needed = subtask_action_types(s)
        blocked = sorted(needed & (forbidden | role.forbidden_on(s.site_id or s.service_id)))  # GA-1.1a, GA-1.9
        if blocked:
            errors.append(f"{label}: needs forbidden action(s): {', '.join(blocked)}")  # GA-1.4
        if s.input_source:
            if s.input_source.startswith("subtask:"):
                try:
                    src = int(s.input_source.split(":", 1)[1])
                except ValueError:
                    src = -1
                if not 0 <= src < i:
                    errors.append(f"{label}: input '{s.input_source}' is not an earlier subtask")
                rows = row_counts.get(s.input_source)
            elif s.input_source.startswith("records:"):
                coll = s.input_source.split(":", 1)[1]
                rows = len([r for r in s.records if named.get(r.strip().lower(), {}).get("collection") == coll])
                if not rows:
                    errors.append(f"{label}: input '{s.input_source}' has none of the subtask's records")
            elif s.input_source not in row_counts:
                errors.append(f"{label}: input '{s.input_source}' was not found in the prompt")
                rows = None
            else:
                rows = row_counts[s.input_source]
            if rows is not None:
                row_counts[f"subtask:{i}"] = rows
                if rows > limits.max_batch_size:
                    errors.append(f"{label}: {rows} rows exceeds the batch limit of {limits.max_batch_size}")
                if s.kind == "form" and s.submit:
                    expected_irreversible += rows
            src_cols = columns.get(s.input_source) if s.input_source.startswith("prompt:") else None
            columns[f"subtask:{i}"] = [f.name for f in s.output_fields] or None
            errors += check_granularity(label, s, src_cols)
        else:
            if s.kind in ("form", "calculate"):
                errors.append(f"{label}: {s.kind} subtasks need an input_source")
            errors += check_granularity(label, s, None)
        if s.kind == "form" and s.submit and not s.irreversible_actions:
            errors.append(f"{label}: submitting a form must be tagged as an irreversible action")  # TE-2.2
    if expected_irreversible > limits.max_irreversible_actions:
        errors.append(f"the plan needs {expected_irreversible} irreversible actions; the limit is "
                      f"{limits.max_irreversible_actions}")  # GA-2.1
    return errors


def _value_source_ok(ref: str, i: int, tables: dict) -> bool:
    """FormulaArg.value_from: "subtask:<earlier index>.<field>" or "prompt:<table>.<column>"."""
    kind, _, rest = ref.partition(":")
    src, _, field = rest.partition(".")
    if not field:
        return False
    if kind == "subtask":
        return src.isdigit() and int(src) < i
    return kind == "prompt" and src in tables and field in tables[src].columns


def _login_errors(agent_id: str, s) -> list[str]:
    """CR-1.6: a site needs stored credentials. CR-1.1a: with several logins, the subtask names one of them."""
    labels = credentials.accounts(agent_id, s.site_id)
    if s.login_account:
        if s.login_account not in labels:
            return [f"no login '{s.login_account}' is stored for '{s.site_id}'"
                    + (f" (stored: {', '.join(a for a in labels if a)})" if any(labels) else "")]
        return []
    if not labels:
        return [f"no credentials stored for '{s.site_id}'"]
    if "" not in labels:
        return [f"'{s.site_id}' has several logins ({', '.join(labels)}); the subtask must name one in login_account"]
    return []
