"""A subagent's brief, and the checks code runs on it before the subagent is launched: within its type, at most one
site, within the coordinator's read scope, and, for a write, one of the coordinator's write permissions, with one row
or, on a site, a few rows of the same kind, one per item."""

import re
from datetime import date, datetime

from pydantic import BaseModel, Field

from bta import db
from bta.config import Role, SiteProfile, agent_and_role, service_profiles
from bta.coordinator.catalog import Catalog
from bta.tools import files


class Named(BaseModel):
    name: str
    value: str


class Item(BaseModel):
    """One item a calculation runs for, such as one lease, with its own inputs."""
    label: str
    inputs: list[Named] = []


class WriteRow(BaseModel):
    """One of several rows a site write subagent makes: the item it goes to, and its values."""
    item: str = Field(description="The item this row is written to, as the page shows it (e.g. its date, name and "
                                  "amount), so the subagent finds the right one")
    values: list[Named] = Field(description="The row's values, as name and value pairs")


class Brief(BaseModel):
    ref: str = Field(description="This subagent's name, unique in the run: its type and a number, e.g. "
                                 "'site-reader-1' or 'site-editor-2'")
    type: str = Field(description="One of the subagent types")
    goal: str = Field(description="The one question to research, or the one action to take")
    done_when: str = Field(description="What counts as done")
    given_facts: list[str] = Field(default=[], description="The facts it needs, handed over from your knowledge")
    site_id: str = Field(default="", description="Site types, and a learner working on a site: the one site. "
                                                 "Leave empty for every other type")
    login: str = Field(default="", description="The login label to use on the site, when it has several")
    start_url: str = Field(default="", description="Optional: the page to start from")
    goal_kind: str = Field(default="", description=(
        "Site types: the kind of goal in a few words, naming the thing and how it's picked rather than the item "
        "('a utility bill for an address', 'add a bill on a lease'). Use a kind from the site's routes when it's "
        "the same kind of goal, so its route is handed on"))
    use_held_session: bool = Field(default=False, description="Work in the held session open for its site")
    service_id: str = Field(default="", description="Service types: the one service")
    files: list[str] = Field(default=[], description="A learner working on files only: the files it learns from, "
                                                     "by their names in the file store. Other types name a file in "
                                                     "their goal or given facts")
    write_permission: str = Field(default="", description="Act types: the one write permission, by name")
    row: list[Named] = Field(default=[], description="Act types: the one row to write, as name and value pairs")
    rows: list[WriteRow] = Field(default=[], description=(
        "Site write types, in place of row: several rows of the same kind, one per item, under the same permission "
        "and following the same past item, each naming its item"))
    precedent_level: str = Field(default="", description=(
        "Act types, except a delete: where the past item this write follows was found. Look closest first: "
        "'same item' (earlier entries of this kind on the very item the write goes to), then 'what it belongs to' "
        "(other items under the same parent), then 'elsewhere' (any item). 'a record or lesson' when the business's "
        "records or a learned lesson say how it's done; 'none' when there's no past item of this kind"))
    precedent: list[Named] = Field(default=[], description=(
        "Act types, except a delete: that past item's values, by the same names as the row, exactly as the report, "
        "record or lesson shows them. Each part of it that changes from item to item (a date, a period, an amount, "
        "a number) is filled in the row from this item's own facts, never copied and never dropped"))
    precedent_from: str = Field(default="", description=(
        "Act types, except a delete: the subagent whose report, or the record or lesson, that shows the past item"))
    closer_looked: list[str] = Field(default=[], description=(
        "Act types, when the past item isn't on the same item and isn't from a record or lesson: the subagents of "
        "this run that looked closer, on the same item (and its parent, for 'elsewhere' or 'none'), and found none"))
    past_date_reason: str = Field(default="", description=(
        "Act types, when a value in the row is a date before today: why that date is right for this item"))
    expression: str = Field(default="", description="Calculator: an arithmetic expression over input names")
    output_name: str = Field(default="result", description="Calculator: the name of the result")
    inputs: list[Named] = Field(default=[], description="Calculator: inputs shared by every item")
    items: list[Item] = Field(default=[], description="Calculator: one entry per item, each with its own inputs; "
                                                       "empty for a single calculation")

    def row_dict(self) -> dict:
        return {n.name: n.value for n in self.row}

    def all_rows(self) -> list[tuple[str, list[Named]]]:
        """Each row the brief writes, with its item: its one row, or each of its rows."""
        return [(r.item, r.values) for r in self.rows] if self.rows else ([("", self.row)] if self.row else [])

    def rows_written(self) -> int:
        return len(self.all_rows())


def check(b: Brief, cat: Catalog, role: Role, profiles: dict[str, SiteProfile], logins: dict[str, list[str]],
          run_id: str, launched_writes: dict[str, int], held_sites: set[str], refs: set[str]) -> list[str]:
    """Every reason the brief can't be launched. Empty means it can."""
    errors = []
    if b.ref in refs:
        errors.append(f"the label {b.ref} is already used in this run")
    t = cat.types.get(b.type)
    if t is None:
        return errors + [f"there's no subagent type '{b.type}'"]
    if not b.goal.strip() or not b.done_when.strip():
        errors.append("a brief needs a goal and what counts as done")

    on = cat.works_on(b.type, b.site_id, b.files)
    if t.works_on == "source" and sum(map(bool, (b.site_id, b.service_id, b.files))) != 1:
        errors.append(f"a {b.type} works on one site, one service or its files, named in its brief: give exactly one")
    if on == "site":
        if not b.site_id or "," in b.site_id or " " in b.site_id.strip():
            errors.append(f"a {b.type} works on exactly one site, named in its brief")
        elif b.site_id not in role.allowed_sites or b.site_id not in profiles:
            errors.append(f"site '{b.site_id}' isn't in the coordinator's read scope")
        else:
            site = profiles[b.site_id]
            if b.login and b.login not in logins.get(b.site_id, []):
                errors.append(f"there's no login '{b.login}' for {site.name}")
            if b.use_held_session and b.site_id not in held_sites:
                errors.append(f"no held session is open for {site.name}")
    elif b.site_id:
        errors.append(f"a {b.type} doesn't work on a site; leave site_id empty")
    if on == "web" and (b.login or b.use_held_session):
        errors.append("a web-finder never signs in")

    if on == "service":
        if not b.service_id:
            errors.append(f"a {b.type} needs the one service it works through")
        elif b.service_id not in role.allowed_services or b.service_id not in service_profiles():
            errors.append(f"service '{b.service_id}' isn't in the coordinator's read scope")

    if t.kind == "act":
        p = cat.permission(b.write_permission)
        if p is None:
            errors.append(f"an act subagent writes under one of the coordinator's write permissions; "
                          f"'{b.write_permission}' isn't one")
        else:
            target = {"site": b.site_id, "service": b.service_id, "records": "business_knowledge"}.get(on)
            if p.target != target:
                errors.append(f"'{p.name}' is for {p.target}, not {target or 'this type'}")
            if not set(p.actions) & cat.granted(b.type):
                errors.append(f"a {b.type}'s roles don't grant {', '.join(p.actions)}")
            used = len(db.query("SELECT id FROM writes WHERE run_id = ? AND permission = ?", run_id, p.name))
            if used + launched_writes.get(p.name, 0) + b.rows_written() > p.per_run:
                errors.append(f"'{p.name}' allows {p.per_run} writes per run, and {used + launched_writes.get(p.name, 0)}"
                              f" are used or under way: this brief's {b.rows_written()} row(s) would go past it")
        if b.row and b.rows:
            errors.append("a write brief gives its one row (row) or several rows (rows), not both")
        elif not b.all_rows():
            errors.append("an act subagent writes one row, or several on a site; the brief has none")
        if b.rows:
            if on != "site":
                errors.append(f"several rows are for a write on a site; a {b.type} writes one row")
            if len(b.rows) > cat.budgets.rows_per_write:
                errors.append(f"one subagent writes at most {cat.budgets.rows_per_write} rows; split the "
                              f"{len(b.rows)} into several subagents")
            if any(not r.item.strip() or not r.values for r in b.rows):
                errors.append("each of several rows names its item and has its values")
            items = [r.item.strip().lower() for r in b.rows]
            if len(set(items)) != len(items):
                errors.append("each of several rows goes to a different item")
        if p is not None and set(p.actions) != {"delete"}:
            errors += precedent_errors(b, run_id)
    elif b.write_permission or b.row or b.rows:
        errors.append(f"a {b.type} doesn't write; leave write_permission and row empty")

    if on == "files":
        if t.kind != "research":
            errors.append(f"a {b.type} can't write: work on files in code only reads")
        if not b.files:
            errors.append(f"a {b.type} needs the files it works on, by their names in the file store")
        customer_id = agent_and_role(cat.agent_id)[0].customer_id
        for name in b.files:
            try:
                files.resolve(customer_id, name)
            except files.FileError as e:
                errors.append(str(e))
    elif b.files:
        errors.append(f"a {b.type} doesn't work on files; leave files empty")

    if t.kind == "compute" and not b.expression.strip():
        errors.append("a calculator needs an expression")
    return errors


LEVELS = ("same item", "what it belongs to", "elsewhere", "a record or lesson", "none")
CLOSER = {"what it belongs to": "the same item", "elsewhere": "the same item and what it belongs to",
          "none": "the same item and what it belongs to"}
LOOKED = ("done", "partial", "not_done", "stuck")   # a subagent that ended having looked
DIGITS = re.compile(r"\d")
IN_TEXT_DATE = re.compile(r"\d{1,4}[/.-]\d{1,2}[/.-]\d{2,4}")
DATE = re.compile(r"^\s*(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4})\s*$")


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _dates(value: str) -> list[date]:
    """Every reading of a value that's only a date: day and month either way round, when both make a date."""
    m = DATE.match(value)
    if not m:
        return []
    text = m.group(1) if re.match(r"\d{4}-", m.group(1)) else re.sub(r"[.-]", "/", m.group(1))
    out = []
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%m/%d/%y", "%d/%m/%y"):
        try:
            out.append(datetime.strptime(text, fmt).date())
        except ValueError:
            pass
    return out


def precedent_errors(b: Brief, run_id: str, today: date | None = None) -> list[str]:
    """A write follows the closest past item of its kind, and fills each part that changes from item to item from
    this item's own facts. Every reason the brief doesn't."""
    errors = []
    level = b.precedent_level.strip().lower()
    if level not in LEVELS:
        return [f"a write says where the past item it follows was found (precedent_level): one of "
                f"{', '.join(repr(x) for x in LEVELS)}, looking on the same item first"]
    if level != "none" and not (b.precedent_from.strip() and (b.precedent or level == "a record or lesson")):
        errors.append("a write that follows a past item gives that item's values (precedent) and where they were "
                      "seen (precedent_from)")
    if level in CLOSER:
        ended = {s["ref"] for s in db.query("SELECT ref, kind, status FROM subagents WHERE run_id = ?", run_id)
                 if s["kind"] == "research" and s["status"] in LOOKED}
        unknown = [r for r in b.closer_looked if r not in ended]
        if not b.closer_looked or unknown:
            errors.append(f"a write that follows a past item from {level} names the subagents of this run that "
                          f"looked on {CLOSER[level]} first and found none (closer_looked)"
                          + (f"; {', '.join(unknown)} isn't one that ended having looked" if unknown else ""))
    today = today or date.today()
    for item, values in b.all_rows():
        on = f" (row for {item})" if item else ""
        row = {_key(n.name): n for n in values}
        for past in b.precedent:
            new = row.get(_key(past.name))
            if new is None or not DIGITS.search(past.value):
                continue
            if not DIGITS.search(new.value):
                errors.append(f"the past item's {past.name} ('{past.value}') has dates or numbers that change from "
                              f"item to item, and this row's ('{new.value}') has none{on}: fill them from this item's "
                              f"own facts")
            elif new.value.strip() == past.value.strip() and IN_TEXT_DATE.search(past.value):
                errors.append(f"this row's {new.name} is the past item's, copied ('{past.value}'){on}: fill the parts "
                              f"that change from item to item from this item's own facts")
        past_dates = [n for n in values if (ds := _dates(n.value)) and all(d < today for d in ds)]
        if past_dates and not b.past_date_reason.strip():
            errors.append(f"{', '.join(f'{n.name} ({n.value})' for n in past_dates)}{on} is before today: check it's "
                          f"right for this item, and say why in past_date_reason, or use the right date")
    return errors


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def repeats(new: Brief, old: Brief) -> bool:
    """A brief that tries nothing new: the same type, place, sign-in, start page, write and goal as an earlier one,
    and no fact the earlier one wasn't handed. Rewording the test for done doesn't make it new."""
    same = ("type", "site_id", "login", "start_url", "use_held_session", "service_id", "files", "write_permission",
            "expression", "precedent_level", "precedent_from")
    rows = lambda b: [(i, {n.name: n.value for n in v}) for i, v in b.all_rows()]
    return (all(getattr(new, f) == getattr(old, f) for f in same) and rows(new) == rows(old)
            and _words(new.goal) == _words(old.goal)
            and _words(" ".join(new.given_facts)) <= _words(" ".join(old.given_facts)))
