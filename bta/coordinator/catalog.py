"""The coordinator's configuration: its budgets, its write permissions, the general roles, and the catalog of
subagent types. Read from config/coordinator.yaml on every call, so a test or an edited file takes effect at once."""

from typing import Literal

import yaml
from pydantic import BaseModel, model_validator

from bta import config

MAX_ROLES_PER_TYPE = 3


class CatalogError(Exception):
    pass


class Budgets(BaseModel):
    max_turns: int = 25
    max_subagents: int = 40
    browser_max_steps: int = 40   # warned at three quarters; on the last step it may only finish, with what it found
    service_max_steps: int = 8
    subagent_max_seconds: int = 900  # a backstop: stopped by time, a subagent leaves only its last note
    stuck_after: int = 10   # page changes, all back to pages it had been on, before a browser subagent must finish
    loop_warnings: int = 1  # times a browser subagent repeating the same action is warned before it may only finish
    rows_per_write: int = 10  # rows one site write subagent may make, one per item, of the same kind on the same site
    max_tokens: int = 0     # per run; 0: the agent's role limit
    question_rounds: int = 2   # times a run may stop to ask the requester; after that it goes on with best guesses


class CodingAgent(BaseModel):
    """The program a subagent working on files runs: an open-source coding agent, and a Python of its own (with no
    access to the platform's code) for the code it writes. Paths are relative to the repo unless absolute."""
    command: str
    python: str
    max_seconds: int = 900   # a backstop: stopped by time, it reports its own running notes


class WritePermission(BaseModel):
    name: str
    target: str                 # a site id, a service id, or business_knowledge
    actions: list[str]          # the action types it allows on that target
    applies_to: str
    per_run: int
    # A write that's easily changed back (a label, a draft): a best guess may go out on it, named for the requester
    # to correct, instead of stopping the run to ask
    undoable: bool = False


class SubagentType(BaseModel):
    name: str = ""
    kind: Literal["research", "act", "compute"]
    # source: one site, one service, or files (in the coding agent), as its brief names
    works_on: Literal["web", "site", "service", "records", "code", "files", "source"]
    roles: list[str]
    does: str
    learns: bool = False        # sees the industry's terms, and its findings are kept for later runs
    service_max_steps: int | None = None  # its own operations limit through a service; the budget's when unset

    @model_validator(mode="after")
    def _small(self):
        # A type stays small: work that needs more roles is two types.
        if len(self.roles) > MAX_ROLES_PER_TYPE:
            raise ValueError(f"a subagent type holds at most {MAX_ROLES_PER_TYPE} roles, not {len(self.roles)}")
        return self


class Catalog(BaseModel):
    agent_id: str
    guardrails: bool = False   # off: subagents' page actions are classified and logged, never refused
    thinking: Literal["minimal", "low", "medium", "high"] | None = None  # subagents' model; none: config's
    budgets: Budgets
    coding_agent: CodingAgent | None = None
    write_permissions: list[WritePermission]
    roles: dict[str, list[str]]
    types: dict[str, SubagentType]

    def permission(self, name: str) -> WritePermission | None:
        return next((p for p in self.write_permissions if p.name.lower() == (name or "").strip().lower()), None)

    def works_on(self, type_name: str, site_id: str, files: list[str] | None = None) -> str:
        """Where a subagent of this type works: its type's place; for a type that works on a source, the site its
        brief names, or else its files, or else the service."""
        w = self.types[type_name].works_on
        if w != "source":
            return w
        return "site" if site_id else ("files" if files else "service")

    def granted(self, type_name: str) -> set[str]:
        """The action types a subagent type's roles grant together."""
        t = self.types[type_name]
        return {a for r in t.roles for a in self.roles.get(r, [])}


def load() -> Catalog:
    path = config.CONFIG_DIR / "coordinator.yaml"
    raw = yaml.safe_load(path.read_text())
    try:
        types = {name: SubagentType(name=name, **t) for name, t in (raw.get("types") or {}).items()}
    except ValueError as e:
        raise CatalogError(f"config/coordinator.yaml: {e}")
    roles = raw.get("roles") or {}
    for t in types.values():
        unknown = [r for r in t.roles if r not in roles]
        if unknown:
            raise CatalogError(f"config/coordinator.yaml: type {t.name} names unknown role(s) {', '.join(unknown)}")
    c = raw["coordinator"]
    return Catalog(agent_id=c["id"], guardrails=bool(c.get("guardrails", False)), thinking=c.get("thinking"),
                   budgets=Budgets(**(c.get("budgets") or {})),
                   coding_agent=CodingAgent(**c["coding_agent"]) if c.get("coding_agent") else None,
                   write_permissions=[WritePermission(**p) for p in c.get("write_permissions") or []],
                   roles=roles, types=types)
