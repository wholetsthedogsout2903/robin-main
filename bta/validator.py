"""Plan validator (TE-2.4): an automated, non-LLM check of the plan before any site is touched (TE-2.5)."""

from bta import credentials, verification
from bta.config import Agent, Role, SiteProfile
from bta.planner import Plan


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


def validate(plan: Plan, agent: Agent, role: Role, profiles: dict[str, SiteProfile],
             knowledge_entries: list[dict]) -> list[str]:
    """Return a list of specific reasons the plan is invalid. An empty list means it passed."""
    errors = []
    limits = role.limits
    forbidden = effective_forbidden(role, plan)
    tables = {t.name: t for t in plan.extracted_inputs}

    if not plan.subtasks:
        errors.append("the plan has no subtasks")
    if len(plan.subtasks) > limits.max_subtasks:
        errors.append(f"the plan has {len(plan.subtasks)} subtasks; the limit is {limits.max_subtasks}")

    referenced = set(plan.knowledge_refs) | {n for s in plan.subtasks for n in s.knowledge}
    referenced |= {s.formula for s in plan.subtasks if s.formula}
    resolved, k_errors = resolve_knowledge(sorted(referenced), knowledge_entries)
    errors += k_errors

    row_counts: dict[str, int] = {f"prompt:{n}": len(t.rows) for n, t in tables.items()}
    expected_irreversible = 0
    for i, s in enumerate(plan.subtasks):
        label = f"subtask {i + 1}"
        if s.kind == "calculate":
            if s.site_id:
                errors.append(f"{label}: calculate subtasks run in code and can't use a site")
            spec = resolved.get(s.formula or "")
            if not spec or spec["type"] != "formula":
                errors.append(f"{label}: '{s.formula}' is not a stored formula")
            else:
                mapped = {a.formula_input for a in s.formula_args}
                missing = [i["name"] for i in spec["formula_spec"]["inputs"] if i["name"] not in mapped]
                if missing:
                    errors.append(f"{label}: formula inputs not mapped to row fields: {', '.join(missing)}")
        else:
            p = profiles.get(s.site_id or "")
            if p is None:
                errors.append(f"{label}: site '{s.site_id}' has no site profile")  # SP-1.1
            else:
                if s.site_id not in role.allowed_sites:
                    errors.append(f"{label}: site '{s.site_id}' is not allowed for this agent's role")
                if not p.approved:
                    errors.append(f"{label}: automation on '{s.site_id}' is not approved")  # SP-1.2
                if not credentials.exists(agent.id, p.id):
                    errors.append(f"{label}: no credentials stored for '{s.site_id}'")  # CR-1.6
                if p.verification.channels and not verification.any_usable(agent.id, p):  # VF-2.1, VF-2.5
                    offered = ", ".join(c.type for c in p.verification.channels)
                    errors.append(f"{label}: '{s.site_id}' may ask the agent to verify itself ({offered}), but no "
                                  "connected channel can receive its code")
        needed = set(s.action_types)
        if s.kind == "form":
            needed |= {"edit"} | ({"submit"} if s.submit else set())
        blocked = sorted(needed & (forbidden | role.forbidden_on(s.site_id)))  # GA-1.1a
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
        elif s.kind in ("form", "calculate"):
            errors.append(f"{label}: {s.kind} subtasks need an input_source")
        if s.kind == "form" and s.submit and not s.irreversible_actions:
            errors.append(f"{label}: submitting a form must be tagged as an irreversible action")  # TE-2.2
    if expected_irreversible > limits.max_irreversible_actions:
        errors.append(f"the plan needs {expected_irreversible} irreversible actions; the limit is "
                      f"{limits.max_irreversible_actions}")  # GA-2.1
    return errors
