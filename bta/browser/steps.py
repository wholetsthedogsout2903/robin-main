"""UO-1.2b: what a browser agent thought and did at each step, kept in the run log.

Built from the step's history item as the step ends, so a run that stops keeps every step before the stop. Every
string is scrubbed of secrets (CR-2.2) and cut to a length; the page's own content appears only as far as the agent's
memory and read results quote it, and is kept as long as screenshots (NF-2).
"""

from pathlib import Path

from bta.safety.sensitive import scrub

MAX_TEXT = 2000      # one reasoning field, one action's arguments
MAX_RESULT = 4000    # what one action returned (a read can be long)
MAX_NOTES = 4000     # a subtask's scratch notes (the run log keeps 4000 characters per entry)


def _text(value, limit: int = MAX_TEXT) -> str | None:
    if value is None:
        return None
    s = scrub(str(value))
    return s if len(s) <= limit else s[:limit] + " …"


def _clean(value, limit: int = MAX_TEXT):
    """Scrub and cut every string in an action's arguments, keeping their shape."""
    if isinstance(value, dict):
        return {k: _clean(v, limit) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v, limit) for v in value]
    if isinstance(value, str):
        return _text(value, limit)
    return value


def _action(action) -> dict:
    dump = action.model_dump(exclude_none=True) if hasattr(action, "model_dump") else dict(action)
    return _clean({name: params for name, params in dump.items() if params is not None})


def record(item, tokens: int | None = None, screenshot_ref: str | None = None, plan=None,
           told: list[str] | None = None) -> dict:
    """One step: the agent's reasoning, its actions and their results, the page, time and tokens. `told` is what the
    browser library added to the step's prompt on its own (a nudge about repeating itself, a warning that steps are
    running out, an order to finish), as the model saw it."""
    out = getattr(item, "model_output", None)
    meta = getattr(item, "metadata", None)
    state = getattr(item, "state", None)
    data = {}
    if told:
        data["told"] = [_text(t) for t in told]
    if out is not None:
        for key in ("thinking", "evaluation_previous_goal", "memory", "next_goal"):
            if getattr(out, key, None):
                data[key] = _text(getattr(out, key))
        if getattr(out, "current_plan_item", None) is not None:
            data["current_plan_item"] = out.current_plan_item
        if getattr(out, "plan_update", None):
            data["plan_update"] = [_text(p) for p in out.plan_update]
        data["actions"] = [_action(a) for a in (getattr(out, "action", None) or [])]
    if plan:
        data["plan"] = [{"text": _text(p.text), "status": p.status} for p in plan]
    results = []
    for r in getattr(item, "result", None) or []:
        res = {k: _text(getattr(r, k, None), MAX_RESULT) for k in ("extracted_content", "error", "long_term_memory")}
        res = {k: v for k, v in res.items() if v}
        if getattr(r, "is_done", False):
            res["done"] = True
            res["success"] = getattr(r, "success", None)
        results.append(res)
    data["results"] = results
    seconds = None
    if meta is not None and getattr(meta, "step_end_time", None) and getattr(meta, "step_start_time", None):
        seconds = round(meta.step_end_time - meta.step_start_time, 2)
    return {
        "step": getattr(meta, "step_number", None),
        "url": _text(getattr(state, "url", None), 500),
        "title": _text(getattr(state, "title", None), 200),
        "seconds": seconds,
        "tokens": tokens,
        "screenshot_ref": screenshot_ref,
        "data": data,
    }


def read_notes(folder: str | Path) -> str:
    """The scratch notes a read-only subtask's agent kept (GA-3.5a), before their folder is removed."""
    parts = []
    for f in sorted(Path(folder).rglob("*")):
        if f.is_file() and f.suffix.lower() in (".md", ".txt", ".csv", ".json"):
            try:
                body = f.read_text(errors="replace").strip()
            except OSError:
                continue
            if body:
                parts.append(f"## {f.name}\n{body}")
    return _text("\n\n".join(parts), MAX_NOTES) or ""
