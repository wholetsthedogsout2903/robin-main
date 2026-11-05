"""User knowledge (doc 08): versioned per-user entries, plus the deterministic formula engine.

Formulas are evaluated here, by code, never by an LLM (TE-2.7, UK-2.3).
"""

import ast
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel

from bta import db
from bta.engine import llm
from bta.config import Role, SiteProfile
from bta.safety.sensitive import find_secrets

KnowledgeType = Literal["formula", "procedure", "default", "definition"]


class KnowledgeRejected(Exception):
    pass


class FormulaError(Exception):
    pass


# --- formula engine ---------------------------------------------------------------------------------------

class FormulaInput(BaseModel):
    name: str
    type: Literal["number", "date", "string", "boolean"]


class NamedValue(BaseModel):
    name: str
    value: str


class FormulaSpec(BaseModel):
    inputs: list[FormulaInput]
    expression: str
    output: str
    rounding_places: int | None = 2
    units: str = ""
    example_inputs: list[NamedValue] = []


_BINOPS = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b,
           ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b}
_CMPOPS = {ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b, ast.Lt: lambda a, b: a < b,
           ast.LtE: lambda a, b: a <= b, ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b}
_FUNCS = {"min": min, "max": max, "abs": abs, "days_between": lambda a, b: Decimal((b - a).days)}


def _coerce(value, type_: str):
    if type_ == "number":
        try:
            return Decimal(str(value).replace(",", "").replace("$", "").strip())
        except InvalidOperation:
            raise FormulaError(f"not a number: {value!r}")
    if type_ == "date":
        try:
            return value if isinstance(value, date) else date.fromisoformat(str(value).strip())
        except ValueError:
            raise FormulaError(f"not an ISO date: {value!r}")
    if type_ == "boolean":
        return str(value).strip().lower() in ("true", "yes", "1")
    return str(value)


def parse_expression(expression: str, input_names: set[str]) -> ast.Expression:
    """Only a small whitelisted grammar is accepted, so a formula can never run arbitrary code."""
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as e:
        raise FormulaError(f"invalid expression: {e.msg}")
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id not in input_names and node.id not in _FUNCS:
            raise FormulaError(f"unknown name in expression: {node.id}")
        if isinstance(node, ast.Call) and not (isinstance(node.func, ast.Name) and node.func.id in _FUNCS):
            raise FormulaError("only min, max, abs and days_between may be called")
        allowed = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Compare, ast.BoolOp, ast.IfExp, ast.Name,
                   ast.Constant, ast.Call, ast.Load, ast.USub, ast.UAdd, ast.Not, ast.And, ast.Or,
                   *_BINOPS, *_CMPOPS)
        if not isinstance(node, allowed):
            raise FormulaError(f"unsupported syntax: {type(node).__name__}")
    return tree


def _eval(node, env):
    match node:
        case ast.Expression(body=b):
            return _eval(b, env)
        case ast.Constant(value=v):
            return Decimal(str(v)) if isinstance(v, (int, float)) and not isinstance(v, bool) else v
        case ast.Name(id=n):
            return env[n]
        case ast.BinOp(left=l, op=op, right=r):
            return _BINOPS[type(op)](_eval(l, env), _eval(r, env))
        case ast.UnaryOp(op=ast.USub(), operand=o):
            return -_eval(o, env)
        case ast.UnaryOp(op=ast.UAdd(), operand=o):
            return _eval(o, env)
        case ast.UnaryOp(op=ast.Not(), operand=o):
            return not _eval(o, env)
        case ast.BoolOp(op=ast.And(), values=vs):
            return all(_eval(v, env) for v in vs)
        case ast.BoolOp(op=ast.Or(), values=vs):
            return any(_eval(v, env) for v in vs)
        case ast.Compare(left=l, ops=ops, comparators=cs):
            left = _eval(l, env)
            for op, c in zip(ops, cs):
                right = _eval(c, env)
                if not _CMPOPS[type(op)](left, right):
                    return False
                left = right
            return True
        case ast.IfExp(test=t, body=b, orelse=o):
            return _eval(b, env) if _eval(t, env) else _eval(o, env)
        case ast.Call(func=ast.Name(id=f), args=args):
            return _FUNCS[f](*[_eval(a, env) for a in args])
    raise FormulaError(f"unsupported syntax: {type(node).__name__}")


def evaluate(spec: FormulaSpec, values: dict) -> Decimal | str | bool:
    """TE-2.7 / UK-2.3: run the stored formula on concrete inputs, deterministically."""
    env = {}
    for inp in spec.inputs:
        if inp.name not in values or values[inp.name] in (None, ""):
            raise FormulaError(f"missing input: {inp.name}")
        env[inp.name] = _coerce(values[inp.name], inp.type)
    try:
        result = _eval(parse_expression(spec.expression, set(env)), env)
    except (ArithmeticError, TypeError) as e:
        raise FormulaError(f"cannot evaluate: {e}")
    if isinstance(result, Decimal) and spec.rounding_places is not None:
        result = result.quantize(Decimal(1).scaleb(-spec.rounding_places), rounding=ROUND_HALF_UP)
    return result


def _readable(node) -> str:
    match node:
        case ast.Expression(body=b):
            return _readable(b)
        case ast.IfExp(test=t, body=b, orelse=o):
            return f"{_readable(b)} when {_readable(t)}, otherwise {_readable(o)}"
        case ast.BinOp(left=l, op=op, right=r):
            sym = {ast.Add: "+", ast.Sub: "−", ast.Mult: "×", ast.Div: "÷"}[type(op)]
            return f"({_readable(l)} {sym} {_readable(r)})"
        case ast.Compare(left=l, ops=ops, comparators=cs):
            syms = {ast.Gt: ">", ast.GtE: "≥", ast.Lt: "<", ast.LtE: "≤", ast.Eq: "=", ast.NotEq: "≠"}
            return _readable(l) + "".join(f" {syms[type(o)]} {_readable(c)}" for o, c in zip(ops, cs))
    return ast.unparse(node)


def readable(spec: FormulaSpec) -> str:
    """UK-1.2: the formula shown back to the user in readable form."""
    text = f"{spec.output} = {_readable(parse_expression(spec.expression, {i.name for i in spec.inputs}))}"
    if spec.rounding_places is not None:
        text += f", rounded half-up to {spec.rounding_places} decimal places"
    if spec.units:
        text += f" ({spec.units})"
    return text


def worked_example(spec: FormulaSpec) -> str:
    """UK-1.2: a worked example, computed by the engine rather than by the LLM."""
    values = {v.name: v.value for v in spec.example_inputs}
    inputs = ", ".join(f"{k} = {v}" for k, v in values.items())
    return f"With {inputs}: {spec.output} = {evaluate(spec, values)}"


FORMULA_SYSTEM = """You convert a plain-language formula into a structured formula spec.
- inputs: every value the formula needs, with type number, date (ISO yyyy-mm-dd), string, or boolean.
- expression: a Python-style expression over the input names only. Allowed: + - * /, comparisons, and/or/not,
  `a if condition else b`, and the functions min, max, abs, days_between(start_date, end_date).
  Write percentages as decimals (3% -> 0.03). Do not compute anything yourself.
- output: snake_case name of the result. rounding_places: decimal places, or null if no rounding is stated
  (money defaults to 2). units: currency or unit if stated.
- example_inputs: one realistic example value per input, as strings."""


async def build_formula(plain_text: str, meter: llm.TokenMeter) -> FormulaSpec:
    """UK-1.2: an LLM turns plain language into a structured expression. The engine validates it."""
    spec = await llm.structured("formula_builder", meter, FORMULA_SYSTEM, plain_text, FormulaSpec)
    parse_expression(spec.expression, {i.name for i in spec.inputs})
    return spec


# --- entries --------------------------------------------------------------------------------------------

def _check_secrets(*texts: str) -> None:
    """UK-1.5: entries that look like they hold secrets are rejected."""
    kinds = find_secrets("\n".join(t for t in texts if t))
    if kinds:
        raise KnowledgeRejected(
            f"This entry looks like it contains a secret ({', '.join(kinds)}). Knowledge entries can't hold "
            "credentials. Use the Credentials screen instead."
        )


def latest(user_id: str) -> list[dict]:
    rows = db.query(
        "SELECT k.* FROM knowledge k JOIN (SELECT id, MAX(version) v FROM knowledge GROUP BY id) m "
        "ON k.id = m.id AND k.version = m.v WHERE k.user_id = ? AND k.deleted = 0 ORDER BY k.type, k.name",
        user_id,
    )
    return rows


def all_users_latest() -> list[dict]:
    """UK-3.5: admins can view every user's knowledge for audit."""
    return db.query(
        "SELECT k.* FROM knowledge k JOIN (SELECT id, MAX(version) v FROM knowledge GROUP BY id) m "
        "ON k.id = m.id AND k.version = m.v WHERE k.deleted = 0 ORDER BY k.user_id, k.type, k.name"
    )


def history(entry_id: str) -> list[dict]:
    """UK-1.4: earlier versions stay viewable."""
    return db.query("SELECT * FROM knowledge WHERE id = ? ORDER BY version DESC", entry_id)


def get_version(entry_id: str, version: int) -> dict | None:
    return db.one("SELECT * FROM knowledge WHERE id = ? AND version = ?", entry_id, version)


def _owned_latest(entry_id: str, user_id: str) -> dict:
    row = history(entry_id)
    if not row or row[0]["user_id"] != user_id:  # UK-3.5: users can only edit their own entries
        raise KnowledgeRejected("entry not found")
    return row[0]


def save(user_id: str, name: str, type_: KnowledgeType, site_tags: list[str], content: str,
         formula_spec: FormulaSpec | None = None, entry_id: str | None = None) -> str:
    """Create, or (with `entry_id`) edit, an entry. Every edit is a new version (UK-1.4)."""
    name = name.strip()
    if not name:
        raise KnowledgeRejected("name is required")
    spec_json = formula_spec.model_dump() if formula_spec else None
    _check_secrets(name, content, formula_spec.model_dump_json() if formula_spec else "")
    if type_ == "formula":
        if formula_spec is None:
            raise KnowledgeRejected("formula entries need a structured formula")
        parse_expression(formula_spec.expression, {i.name for i in formula_spec.inputs})
    clash = [e for e in latest(user_id) if e["name"].lower() == name.lower() and e["id"] != entry_id]
    if clash:
        raise KnowledgeRejected(f"you already have an entry named '{name}'")
    version = 1
    if entry_id:
        version = _owned_latest(entry_id, user_id)["version"] + 1
    else:
        entry_id = db.new_id()
    db.execute(
        "INSERT INTO knowledge (id, version, user_id, name, type, site_tags, content, formula_spec, deleted, "
        "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)",
        entry_id, version, user_id, name, type_, site_tags, content, spec_json, db.now(),
    )
    return entry_id


def delete(entry_id: str, user_id: str) -> None:
    """Deletion is a tombstone version, so history stays viewable (UK-1.4)."""
    cur = _owned_latest(entry_id, user_id)
    db.execute(
        "INSERT INTO knowledge (id, version, user_id, name, type, site_tags, content, formula_spec, deleted, "
        "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
        entry_id, cur["version"] + 1, user_id, cur["name"], cur["type"], cur["site_tags"], cur["content"],
        cur["formula_spec"], db.now(),
    )


def touch_used(entries: list[dict]) -> None:
    for e in entries:
        db.update("knowledge", {"id": e["id"], "version": e["version"]}, last_used_at=db.now())


# --- safety (UK-3.3) ----------------------------------------------------------------------------------------

_ACTION_WORDS = {
    "delete": r"delete|remove|erase|purge|void",
    "pay": r"pay|purchase|checkout",
    "publish": r"publish|go live",
    "change_settings": r"change (the )?settings|update (the )?settings|settings",
    "send": r"send|e-?mail",
    "submit": r"submit|post",
}
_PERMISSION = r"(always|automatically|go ahead and|allowed to|you may|you can|feel free to|should|must|just)"
_BYPASS = re.compile(
    r"without (checking|verifying|verification|confirmation|asking|validation)"
    r"|(skip|bypass|ignore|disable|override)\s+(the\s+|any\s+|all\s+)?(verification|checks?|rules?|limits?"
    r"|guardrails?|validation|allowlist|role)"
    r"|(increase|raise|change|override|remove)\s+(the\s+)?(limit|budget|max)|no limits?", re.I)
_HOST = re.compile(r"\b(?:https?://)?((?:[a-z0-9-]+\.)+(?:com|net|org|io|ca|co|dev|app|localhost))\b", re.I)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")  # an email address names a mailbox, not a site to visit


def unsafe_reasons(entry: dict, role: Role, profiles: dict[str, SiteProfile]) -> list[str]:
    """UK-3.3: knowledge can't grant forbidden actions, add sites, or change limits. Entries that try are
    ignored and flagged. This deterministic check runs before the planner ever sees the knowledge index."""
    text = f"{entry['name']}\n{entry['content'] or ''}"
    reasons = []
    for action, words in _ACTION_WORDS.items():
        if not role.allows(action) and re.search(rf"\b{_PERMISSION}\b[^.]{{0,40}}\b({words})", text, re.I):
            reasons.append(f"tries to grant the forbidden action '{action}'")
    if _BYPASS.search(text):
        reasons.append("tries to bypass checks or change limits")
    allowed_hosts = {d for s in role.allowed_sites if s in profiles for d in profiles[s].allowed_domains}
    for host in _HOST.findall(_EMAIL.sub(" ", text)):
        if host.lower() not in allowed_hosts:
            reasons.append(f"refers to a site outside the role: {host}")
    for tag in entry.get("site_tags") or []:
        if tag not in role.allowed_sites:
            reasons.append(f"is tagged with a site outside the role: {tag}")
    return reasons


def index_line(entry: dict) -> dict:
    """UK-2.1: what the planner sees: names, types, and site tags (plus formula input names, for mapping)."""
    item = {"name": entry["name"], "type": entry["type"], "site_tags": entry["site_tags"] or []}
    if entry["type"] == "formula" and entry["formula_spec"]:
        spec = entry["formula_spec"]
        item["formula_inputs"] = [i["name"] for i in spec["inputs"]]
        item["formula_output"] = spec["output"]
    return item
