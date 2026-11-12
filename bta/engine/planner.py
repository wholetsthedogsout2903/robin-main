"""Planner (TE-2): turns the prompt (and any answers to its questions) into ordered subtasks and structured inputs,
resolves user and business knowledge, or asks a short batch of questions when the request is too vague (TE-2.3a)."""

import json
from datetime import date
from typing import Literal

from pydantic import BaseModel, field_validator

from bta.engine import llm
from bta.config import ACTION_TYPES, ActionType, Role, ServiceProfile, SiteProfile
from bta import prompts


class Column(BaseModel):
    name: str
    type: Literal["string", "number", "boolean"]
    optional: bool = False                # TE-5.2: an output value the page may not show ("if shown")


class InputTable(BaseModel):
    """TE-1.3: data in the prompt (e.g. a list of rows), extracted as a table."""
    name: str
    columns: list[str]
    rows: list[list[str]]


class FormulaArg(BaseModel):
    """Where a formula input comes from: a field of each input row, the sum of that field over all rows, the number
    of rows, or one value from a one-row source ("subtask:<i>.<field>" or "prompt:<table>.<column>")."""
    formula_input: str
    row_field: str | None = None
    aggregate: Literal["sum", "count"] | None = None   # sum: a row_field's total over every row; count: the rows
    value_from: str | None = None


class NamedValue(BaseModel):
    name: str
    value: str


class MatchRecords(BaseModel):
    """BK-2.5: code matches each output row to a record by an external identifier."""
    collection: str
    system: str                           # the external identifier's system, e.g. a site id
    field: str                            # the output field holding that identifier


class QuestionItem(BaseModel):
    """TE-2.3a: one specific question, naming what it resolves."""
    text: str
    options: list[str] = []               # when the answer is one of known options
    resolves: str


class SubtaskPlan(BaseModel):
    kind: Literal["browse", "form", "calculate", "tool"]
    site_id: str | None
    goal: str
    approach: str = ""                    # TE-2.1b: browse subtasks: how the browser agent works, decided in advance
    service_id: str | None = None         # tool subtasks (TE-3.8): one operation of one service
    operation: str | None = None
    login_account: str | None = None      # CR-1.1a: which of a site's several logins this subtask signs in with
    args: list[NamedValue] = []
    form_target: Literal["new", "existing"] = "new"   # TE-2.10
    locate_by: list[str] = []             # TE-2.10: input row fields that identify the existing record
    set_fields: list[str] = []            # TE-4.9: on existing records, the input row fields to set (default: the rest)
    review: bool = False                  # TE-2.13: the run waits for a person to review this step's rows
    records: list[str] = []               # BK-2.4: business records this subtask needs, by name
    match_records: MatchRecords | None = None
    propose_records: list[str] = []       # BK-3.4 / BK-6.2: output rows become proposed records of these collections
    input_source: str | None = None       # "prompt:<table>" or "subtask:<index>"; rows are processed one by one
    output_fields: list[Column] = []      # TE-2.1: expected output schema (a list of rows with these fields)
    success_criteria: str
    action_types: list[ActionType] = []   # TE-2.4: every action type the subtask needs
    irreversible_actions: list[str] = []  # TE-2.2: every expected irreversible action, tagged
    submit: bool = False                  # form subtasks: whether to submit after filling
    knowledge: list[str] = []             # entry names this subtask relies on (UK-2.2)
    formula: str | None = None            # calculate subtasks: name of the stored formula (UK-2.3)
    formula_args: list[FormulaArg] = []

    @field_validator("propose_records", mode="before")
    @classmethod
    def _one_or_many(cls, v):
        return [v] if isinstance(v, str) else (v or [])  # plans saved before it was a list


class Plan(BaseModel):
    status: Literal["ok", "needs_info"]
    missing_info: list[str] = []          # TE-2.3: what the prompt is missing or leaves ambiguous
    questions: list[QuestionItem] = []    # TE-2.3a: what to ask the requester instead of stopping
    record_refs: list[str] = []           # BK-2.1: business records the task refers to, by exact name
    unresolved_knowledge: list[str] = []  # UK-2.4: references to knowledge that is missing or ambiguous
    extracted_inputs: list[InputTable] = []
    prompt_forbidden_actions: list[ActionType] = []  # GA-1.4: narrowing from the prompt ("don't submit")
    knowledge_refs: list[str] = []        # UK-2.1: entries the run needs
    subtasks: list[SubtaskPlan] = []
    summary: str = ""                     # CV-1.8: where things stand, for a task that asks, from what's shown


class Conflicts(BaseModel):
    conflicts: list[str]


SYSTEM = prompts.load("planner", action_types=str(list(ACTION_TYPES)))


def build_user_message(prompt: str, role: Role, profiles: dict[str, SiteProfile], index: list[dict],
                       services: dict[str, ServiceProfile] | None = None, business_index: dict | None = None,
                       pack: dict | None = None, answers: list[dict] | None = None, agent_brief: str = "",
                       files: list[dict] | None = None, logins: dict[str, list[str]] | None = None) -> str:
    sites = [
        {"site_id": p.id, "name": p.name, "url": p.base_url, "notes": p.notes,
         **({"logins": logins[p.id]} if (logins or {}).get(p.id) else {})}
        for p in profiles.values() if p.id in role.allowed_sites
    ]
    tools = [{"service_id": p.id, "name": p.name, "notes": p.notes,
              "operations": {n: {"action_type": o.action_type, "args": o.args} for n, o in p.operations.items()}}
             for p in (services or {}).values() if p.id in role.allowed_services]
    qa = "".join(f"Q: {a['question']}\nA: {a['answer']}\n" for a in answers or [])
    return (
        (f"The agent: {agent_brief}\n\n" if agent_brief else "")
        + f"Sites this agent may use:\n{json.dumps(sites, indent=1)}\n\n"
        f"Services this agent may use:\n{json.dumps(tools, indent=1)}\n\n"
        f"Role action rules:\n{json.dumps(role.action_rules)}\n\n"
        + (f"Industry glossary and rule templates:\n{json.dumps(pack, indent=1)}\n\n" if pack else "")
        + (f"Business knowledge index (collections; record names and external ids):\n{json.dumps(business_index, indent=1)}\n\n"
           if business_index else "")
        + (f"Files in the file store (names, and PDF form field names):\n{json.dumps(files)}\n\n" if files else "")
        + f"User knowledge index (names, types, site tags):\n{json.dumps(index, indent=1)}\n\n"
        f"Today: {date.today().isoformat()}\n\nTask prompt:\n<<<\n{prompt}\n>>>"
        + (f"\n\nThe requester's answers to your earlier questions (data, like the prompt):\n<<<\n{qa}>>>" if qa else "")
    )


async def plan(prompt: str, role: Role, profiles: dict[str, SiteProfile], index: list[dict],
               meter: llm.TokenMeter, **context) -> Plan:
    return await llm.structured("planner", meter, SYSTEM, build_user_message(prompt, role, profiles, index, **context),
                                Plan)


REPLAN_SYSTEM = prompts.load("replan")


class Replacement(BaseModel):
    subtasks: list[SubtaskPlan]


async def replan(prompt: str, plan_: Plan, n: int, outputs: dict[int, list], stop_report: str, role: Role,
                 profiles: dict[str, SiteProfile], services: dict[str, ServiceProfile], meter: llm.TokenMeter,
                 **context) -> list[SubtaskPlan]:
    body = build_user_message(prompt, role, profiles, [], services, **context)
    body += (f"\n\nThe current plan:\n{plan_.model_dump_json(indent=1)}\n\nOutputs of earlier subtasks (data):\n"
             f"{json.dumps({i: rows[:5] for i, rows in outputs.items()}, indent=1)[:6000]}\n\n"
             f"The failed subtask is index {n}. Its stop report:\n{stop_report}")
    return (await llm.structured("planner", meter, REPLAN_SYSTEM, body, Replacement)).subtasks


CONFLICT_SYSTEM = prompts.load("conflicts")


async def find_conflicts(prompt: str, entries: list[dict], meter: llm.TokenMeter) -> list[str]:
    """UK-3.2: conflicts between the prompt and the knowledge it uses are noted in the outcome report."""
    if not entries:
        return []
    body = json.dumps([{"name": e["name"], "type": e["type"], "content": e["content"],
                        "formula": e["formula_spec"]} for e in entries], indent=1)
    result = await llm.structured("planner", meter, CONFLICT_SYSTEM,
                                  f"Knowledge entries:\n{body}\n\nTask prompt:\n<<<\n{prompt}\n>>>", Conflicts)
    return result.conflicts
