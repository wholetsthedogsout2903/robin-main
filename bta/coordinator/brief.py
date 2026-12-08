"""A subagent's brief, and the checks code runs on it before the subagent is launched: within its type, at most one
site, within the coordinator's read scope, and, for a write, one of the coordinator's write permissions."""

import re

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
    use_held_session: bool = Field(default=False, description="Work in the held session open for its site")
    service_id: str = Field(default="", description="Service types: the one service")
    files: list[str] = Field(default=[], description="A learner working on files only: the files it learns from, "
                                                     "by their names in the file store. Other types name a file in "
                                                     "their goal or given facts")
    write_permission: str = Field(default="", description="Act types: the one write permission, by name")
    row: list[Named] = Field(default=[], description="Act types: the one row to write, as name and value pairs")
    expression: str = Field(default="", description="Calculator: an arithmetic expression over input names")
    output_name: str = Field(default="result", description="Calculator: the name of the result")
    inputs: list[Named] = Field(default=[], description="Calculator: inputs shared by every item")
    items: list[Item] = Field(default=[], description="Calculator: one entry per item, each with its own inputs; "
                                                       "empty for a single calculation")

    def row_dict(self) -> dict:
        return {n.name: n.value for n in self.row}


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
            if used + launched_writes.get(p.name, 0) >= p.per_run:
                errors.append(f"'{p.name}' allows {p.per_run} writes per run, and they're used")
        if not b.row:
            errors.append("an act subagent writes one row; the brief has none")
    elif b.write_permission or b.row:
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


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def repeats(new: Brief, old: Brief) -> bool:
    """A brief that tries nothing new: the same type, place, sign-in, start page, write and goal as an earlier one,
    and no fact the earlier one wasn't handed. Rewording the test for done doesn't make it new."""
    same = ("type", "site_id", "login", "start_url", "use_held_session", "service_id", "files", "write_permission",
            "expression")
    return (all(getattr(new, f) == getattr(old, f) for f in same) and new.row_dict() == old.row_dict()
            and _words(new.goal) == _words(old.goal)
            and _words(" ".join(new.given_facts)) <= _words(" ".join(old.given_facts)))
