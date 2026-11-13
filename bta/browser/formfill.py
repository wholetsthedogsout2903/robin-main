"""Form filler (TE-4), map-then-fill: one LLM mapping call, then deterministic filling, read-back, and submit."""

import asyncio
import json
import re
from typing import Literal

from pydantic import BaseModel

from bta.engine import llm
from bta.safety.guardrails import classify
from bta.engine.run_context import RunContext, StopRun
from bta import prompts


class FieldValue(BaseModel):
    selector: str
    value: str
    source: Literal["input_row", "task", "default_knowledge"]


class Mapping(BaseModel):
    values: list[FieldValue]


SYSTEM = prompts.load("form_mapper")


class NoCodeForm(Exception):
    """TE-4.9: the page has no form field for some value to set on an existing record (it edits in place, or its
    controls aren't form fields), so the agent makes the edit instead. Raised before anything is filled."""


def values_to_set(row: dict, locate_by: list[str]) -> dict:
    """TE-4.9: the row's values other than what identifies the record (a subtask with set_fields has its rows cut
    down to those first)."""
    return {k: v for k, v in row.items() if k not in locate_by and str(v or "").strip()}


def _normalize_number(value: str) -> str:
    """Number inputs reject "$21.00" or "1,200". Strip currency symbols and separators in code; the digits are kept
    as given. If anything else is left, the value is unchanged and read-back catches it (TE-4.5)."""
    cleaned = re.sub(r"[\s$€£,]|CAD|USD", "", value)
    return cleaned if re.fullmatch(r"-?\d+(\.\d+)?", cleaned) else value


async def map_fields(ctx: RunContext, fields: list[dict], row: dict, goal: str, knowledge: list[dict],
                     site_notes: str) -> Mapping:
    """TE-4.2: a single LLM call maps the inputs to the fields and returns structured JSON."""
    visible = [{k: f[k] for k in ("selector", "label", "name", "type", "required", "options") if k in f}
               for f in fields if not f["sensitive"]]  # GA-3.6: sensitive fields are never sent
    user = (f"Task goal: {goal}\n\nInput row: {json.dumps(row)}\n\n"
            f"Knowledge entries: {json.dumps([{'name': k['name'], 'type': k['type'], 'content': k['content']} for k in knowledge])}\n\n"
            f"Site notes: {site_notes}\n\nForm fields: {json.dumps(visible, indent=1)}")
    return await llm.structured("form_mapper", ctx.meter, SYSTEM, user, Mapping)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def value_forms(value) -> list[str]:
    """The ways a site may show a value: a date as 10/23/2026, 10/23/26, 2026-10-23 or Oct 23, 2026; an amount
    with or without its thousands separators, sign and cents (3700.0 is shown $3,700.00); a long text by its start,
    since sites cut it short. Matching stays strict: exactly one part of the page must show every value (TE-4.7)."""
    v = _norm(value)
    forms = [v]
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", v)
    if m:
        mo, d, y = int(m[1]), int(m[2]), m[3]
        if 1 <= mo <= 12:
            forms += [f"{mo:02d}/{d:02d}/{y}", f"{mo}/{d}/{y}", f"{mo:02d}/{d:02d}/{y[2:]}", f"{mo}/{d}/{y[2:]}",
                      f"{y}-{mo:02d}-{d:02d}", f"{_MONTHS[mo - 1]} {d}, {y}", f"{_MONTHS[mo - 1]} {d:02d}, {y}"]
    if re.fullmatch(r"-?\$?[\d,]+(\.\d+)?", v):  # an amount: as given, and unsigned with two decimals
        x = abs(float(v.replace(",", "").replace("$", "")))
        forms += [v.replace(",", ""), f"{x:,.2f}", f"{x:.2f}"]
    elif len(v) > 40:  # a long description a site cuts short on screen ("ORIG CO NAME:... ORIG ID: ...")
        forms.append(v[:30])
    return sorted(set(forms), key=forms.index)


async def record_part(ctx: RunContext, row: dict, locate_by: list[str], values: list[str] = ()) -> dict:
    return await ctx.runtime.record_text([value_forms(row.get(k, "")) for k in locate_by],
                                         [_norm(v) for v in values])


async def check_record(ctx: RunContext, row_no: int, row: dict, locate_by: list[str]) -> None:
    """TE-4.7: right before a change, exactly one part of the page must show every value that identifies the row's
    record (in any of their usual forms). Otherwise the row stops before anything is changed."""
    found = await record_part(ctx, row, locate_by)
    if found["blocks"] != 1:
        ids = ", ".join(f"{k} “{row.get(k)}”" for k in locate_by)
        what = "doesn't show" if not found["blocks"] else f"shows {found['blocks']} records with"
        raise StopRun("wrong_record", f"row {row_no + 1}: the page {what} {ids}, so this may be another record; "
                                      "nothing was changed")


async def fill_and_submit(ctx: RunContext, idx: int, row_no: int, subtask, row: dict, knowledge: list[dict],
                          on_before_submit) -> dict:
    """Fill one row's form. Returns the mapping that was filled. Stops the run if a check fails."""
    site = ctx.profiles[subtask.site_id]
    form = await ctx.runtime.form_fields()  # TE-4.1
    fields = form["fields"]
    existing = subtask.form_target == "existing"
    if existing:  # TE-4.9: code fills a real form only; a list edited in place, or a dropdown's own box, is the agent's
        fields = [f for f in fields if f.get("in_form", True)]
    if not fields:
        if existing:
            raise NoCodeForm()
        raise StopRun("unexpected_page", "no form fields found where the form was expected")
    if existing:  # TE-4.7: before anything is filled, since some pages save each change as it's made
        await check_record(ctx, row_no, row, subtask.locate_by)
    mapping = await map_fields(ctx, fields, row, subtask.goal, knowledge, site.notes)
    by_selector = {f["selector"]: f for f in fields}
    if existing:  # TE-4.9: code fills only a form that has a field for every value to set
        placed = {_norm(v.value) for v in mapping.values if v.selector in by_selector}
        if any(_norm(v) not in placed for v in values_to_set(row, subtask.locate_by).values()):
            raise NoCodeForm()

    values = {}
    for v in mapping.values:
        f = by_selector.get(v.selector)
        if f is None or f["sensitive"] or v.value.strip() == "":
            continue  # unknown selectors and sensitive fields are never filled from LLM output
        if f.get("options") is not None and v.value not in f["options"]:
            raise StopRun("invalid_mapping", f"row {row_no + 1}: '{v.value}' is not an option for "
                                                    f"'{f['label']}'")
        values[v.selector] = _normalize_number(v.value) if f["type"] == "number" else v.value

    if not values:  # TE-4.4: a form with nothing filled is never submitted
        raise StopRun("invalid_mapping", f"row {row_no + 1}: none of the row's values matched a field on this form")
    missing = [f["label"] or f["name"] for f in fields if f["required"] and f["selector"] not in values]
    if missing:  # TE-4.4: never guessed
        raise StopRun("required_field_missing", f"row {row_no + 1}: no value for required field(s): "
                                                f"{', '.join(missing)}")

    for selector, value in values.items():  # TE-4.3: filled by code
        result = await ctx.runtime.fill(selector, value)
        if result != "ok":
            raise StopRun("unexpected_page", f"couldn't fill '{by_selector[selector]['label']}' ({result})")
        ctx.emit(idx, "action", f"Filled “{by_selector[selector]['label']}” with “{value}”")

    mismatches = []
    for selector, value in values.items():  # TE-4.5: read back before any submit
        actual = await ctx.runtime.read_back(selector)
        if (actual or "").strip() != value.strip():
            mismatches.append(f"{by_selector[selector]['label']}: expected “{value}”, found “{actual}”")
    if mismatches:
        raise StopRun("readback_mismatch", f"row {row_no + 1}: " + "; ".join(mismatches))
    ctx.emit(idx, "check", f"Row {row_no + 1}: read back {len(values)} field(s), all match the mapping")
    await ctx.snapshot(idx, f"Row {row_no + 1} filled")

    if not subtask.submit:
        return values

    buttons = form["submit_buttons"]
    if len(buttons) > 1:  # e.g. Cancel next to the real one: the site's irreversible marker names it
        marked = [b for b in buttons if any(m.text and m.text.lower() in b["text"].lower()
                                            for m in site.irreversible_markers)]
        buttons = marked if len(marked) == 1 else buttons
    if len(buttons) != 1:
        raise StopRun("unexpected_page", f"expected one submit button, found {len(buttons)}")
    button = buttons[0]
    c = classify("click", text=button["text"], tag="button", attrs={"type": "submit", "id": button["id"]}, site=site)
    if c.action_type is None:  # GA-3.3
        raise StopRun("unclassifiable_action", f"submit button “{button['text']}”: {c.reason}")
    if c.action_type in ctx.forbidden | ctx.role.forbidden_on(site.id):  # GA-3.2, GA-1.1a
        raise StopRun("forbidden_action", f"submit button “{button['text']}” is a '{c.action_type}' action")
    from bta.engine.validator import subtask_action_types
    if c.action_type not in subtask_action_types(subtask) | {"submit", "edit"}:  # TE-2.4: only what was planned
        raise StopRun("forbidden_action", f"submit button “{button['text']}” is a '{c.action_type}' action, which "
                                          "this step didn't plan")
    if subtask.form_target == "existing":
        await check_record(ctx, row_no, row, subtask.locate_by)
    ctx.reserve_irreversible(idx, button["text"])
    on_before_submit()  # TE-5.5: checkpoint before the click, so a resume can never repeat it
    ctx.emit(idx, "action", f"Clicked “{button['text']}” (irreversible, {c.reason})")
    await ctx.runtime.click_submit(button["index"])
    await asyncio.sleep(1.5)
    return values
