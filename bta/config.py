"""Loads the YAML config: settings (NF-7), agents and their roles (GA-1), site and service profiles (SP-1), the
industry pack (doc 11), and app users (NF-1)."""

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Literal, get_args

import yaml
from pydantic import BaseModel, model_validator

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = Path(os.environ.get("BTA_CONFIG_DIR", ROOT / "config"))

# GA-1.2: the action types every role must rule on.
ACTION_TYPES = ("read", "create_draft", "edit", "submit", "send", "delete", "pay", "publish", "change_settings")
ActionType = Literal["read", "create_draft", "edit", "submit", "send", "delete", "pay", "publish", "change_settings"]
# GA-1.3: forbidden unless a role explicitly says otherwise. Unlisted types are forbidden too.
DEFAULT_FORBIDDEN = ("delete", "pay", "publish", "change_settings")


class Models(BaseModel):
    # NF-7: Gemini on Vertex AI (a GCP project's credentials) or through the Gemini API (a key in GEMINI_API_KEY).
    provider: Literal["vertex-gemini", "gemini-api"]
    project: str = ""              # vertex-gemini only
    location: str = "global"       # vertex-gemini only
    planner: str
    executor: str
    form_mapper: str
    verifier: str
    formula_builder: str
    classifier: str                # CL-1.1: the classify service's model stage
    learner: str = ""              # the learner subagents' model, on sites and in code; empty: the executor's
    checker: str = ""              # the independent check before writes and before a finish; empty: the executor's
    # NF-5: thinking per model slot (planner, executor, ...); a slot not listed uses the model's own default
    thinking: dict[str, Literal["minimal", "low", "medium", "high"]] = {}
    max_output_tokens: int = 32768  # per call; thinking counts toward it


# CH-1.2: channel types. Only email is built; the others are P1 (interface) and stop a run that needs them.
CHANNEL_TYPES = ("email", "sms", "slack", "teams")
ChannelType = Literal["email", "sms", "slack", "teams"]
BUILT_CHANNELS = {"email"}


class VerificationSettings(BaseModel):
    wait_seconds: int = 60     # VF-2.2: how long to wait for a code
    poll_seconds: int = 2
    max_per_run: int = 3       # VF-3.2


class QuestionSettings(BaseModel):
    max_per_round: int = 5     # TE-2.3a
    max_rounds: int = 2
    wait_hours: int = 48


class Settings(BaseModel):
    models: Models
    budgets: dict[str, int]
    thresholds: dict[str, int]
    retention_days: int
    browser: dict[str, bool]
    verification: VerificationSettings = VerificationSettings()
    questions: QuestionSettings = QuestionSettings()
    industry: str = "property_management"   # doc 11: the industry pack in config/industries/<industry>/
    max_file_mb: int = 20                   # FS-1.4
    google_oauth: dict[str, str] = {}
    docusign_oauth: dict[str, str] = {}      # CA-1.9
    app_url: str = "http://localhost:8000"
    review_wait_days: int = 7                # TE-2.13: an open review expires after this   # CV-1.5: links in messages to the team open the run after sign-in
    data_dir: str

    @property
    def data_path(self) -> Path:
        p = Path(os.environ.get("BTA_DATA_DIR", self.data_dir))
        return p if p.is_absolute() else ROOT / p


class Limits(BaseModel):
    max_irreversible_actions: int
    max_batch_size: int
    max_tokens_per_run: int
    max_subtasks: int


class TextRecipients(BaseModel):
    """SM-1.7 / CH-3.1: who the texts service may write to: the records of one collection whose `where` fields contain
    the given values. Code picks the one whose `match` field contains what the plan asks for; anyone else is refused."""
    collection: str
    where: dict[str, str] = {}
    match: str
    phone: str = "phone"


class Role(BaseModel):
    id: str
    name: str
    allowed_sites: list[str]
    allowed_services: list[str] = []   # GA-1.9: services the tools capability may call
    # GA-1.1a: per-site narrowing. Only "forbidden" is accepted, so a site permission can never widen the role.
    # Services are narrowed the same way, keyed by service id (GA-1.9).
    site_permissions: dict[str, dict[ActionType, Literal["forbidden"]]] = {}
    knowledge_collections: list[str] = []   # GA-1.10 / BK-2.7: business knowledge collections it may read
    text_recipients: TextRecipients | None = None   # SM-1.7: none means the texts service has no one to write to
    custom_sites: bool = False   # also allowed on every site an admin adds in the UI, read-only there (SP-1.9)
    # GA-1.12: agents this role may consult mid-step. The consulted agent answers from the records its own role reads,
    # in its own context, and returns a summary; it can't consult anyone in turn.
    consults: list[str] = []
    action_rules: dict[str, Literal["allowed", "forbidden"]]
    limits: Limits

    def allows(self, action_type: str) -> bool:
        return self.action_rules.get(action_type, "forbidden") == "allowed"

    def forbidden_on(self, site_id: str | None) -> set[str]:
        """GA-1.1a: action types this role forbids on one site, on top of its general rules."""
        return set(self.site_permissions.get(site_id or "", {}))


class Agent(BaseModel):
    id: str
    customer_id: str = "default"  # doc 01: every record belongs to a customer; the build has one
    name: str
    manager_id: str
    role_id: str
    browser_profile_ref: str
    capabilities: list[Literal["browser", "channels", "tools", "delegate"]] = ["browser", "channels", "tools"]
    logins_from: str | None = None  # CR-1.1b: another agent of the customer whose site logins this one uses


class LoginConfig(BaseModel):
    mode: Literal["code", "agent"] = "code"  # LG-1.1a: "agent" lets Browser Use fill the form (placeholders only)
    login_url: str
    check_url: str
    username_selector: str | None = None     # code mode only
    password_selector: str | None = None
    submit_selector: str | None = None
    mfa_type: str = "none"
    totp_selector: str | None = None
    totp_submit_selector: str | None = None
    logged_in_selector: str
    error_selector: str | None = None
    logout_url: str | None = None            # CR-1.1a: optional; switching logins also clears the site's cookies


class VerificationChannel(BaseModel):
    """VF-2.1/2.2: one way this site can send a verification code, in order of preference."""
    type: ChannelType
    option_text: str | None = None   # when the site offers a choice of methods, the option to click (exact text)
    sender: str | None = None        # CH-2.1: only messages from this address are read
    code_pattern: str = r"\b(\d{6})\b"  # group 1 is the code
    code_selector: str = "input[autocomplete='one-time-code'], input[name*='code' i], input[id*='code' i]"
    submit_selector: str = "button[type=submit], input[type=submit]"
    sandbox_inbox: bool = False      # sandbox sites read the sandbox's fake inbox, not the agent's channel


class VerificationConfig(BaseModel):
    markers: list[str] = []          # VF-1.1: text (in the page or any frame) that means a challenge is showing
    channels: list[VerificationChannel] = []


class Marker(BaseModel):
    text: str | None = None
    url: str | None = None
    link_class: str | None = None  # GA-3.2: an <a> without an address, by a class it carries (a script-driven link)
    button_class: str | None = None  # GA-3.2: a <button> by a class it carries (a list item that opens a record)
    icon: str | None = None        # GA-3.2: an icon-only button, by its icon's name exactly ("edit", "delete")
    role: str | None = None        # GA-3.2: only an element with this role ("tab": a view, never an action)
    action_type: ActionType


class SiteProfile(BaseModel):
    id: str
    name: str
    version: int
    base_url: str
    allowed_domains: list[str]
    automation_status: str
    tos_review: str = ""
    manual_entry_allowed: bool = False
    login_config: LoginConfig | None = None  # SP-1.1: none for a public site; nothing to sign in to
    notes: str = ""
    irreversible_markers: list[Marker] = []
    action_markers: list[Marker] = []
    headless: bool | None = None  # false for sites that block headless Chromium; None uses settings.yaml
    changes_need_markers: bool = False  # GA-3.3a: a changing click must match a site marker
    read_only_pages: list[str] = []     # GA-3.3b: address fragments of pages whose options only shape a read
    verification: VerificationConfig = VerificationConfig()
    custom: bool = False                # added by an admin in the UI and kept in the database, not in config/sites


    @property
    def approved(self) -> bool:
        return self.automation_status == "approved"


class Operation(BaseModel):
    action_type: ActionType          # GA-1.9
    scope: str = ""                  # the connected-account scope it needs (CA-1.2); none for local services
    irreversible: bool = False       # TL-1.5: reserved, checkpointed before the call, verified by reading back
    connection: str = ""             # the connected account it needs (a provider); not offered until it's connected
    args: dict[str, str]             # argument name -> description; required unless it ends "optional" (TL-1.2)
    output: dict[str, str] = {}      # TL-1.9: the fields of each output row; empty when they depend on the data


class ServiceProfile(BaseModel):
    """SP-1.6 / TL-1.1: a service the tools capability may call."""
    id: str
    name: str
    version: int
    provider: Literal["google", "docusign", "local"]   # TL-1.8: local services run in-process with no account
    automation_status: str
    notes: str = ""
    operations: dict[str, Operation]


class User(BaseModel):
    id: str
    name: str
    role: Literal["member", "admin"]  # NF-1: the agent's manager is Agent.manager_id, not a role
    password_hash: str = ""           # empty: signs in with Google only (NF-1b)
    email: str = ""                   # NF-1b: Google sign-in matches it
    source: Literal["config", "invited"] = "config"  # NF-1a: invited people live in the database


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


@lru_cache
def settings() -> Settings:
    return Settings(**_load(CONFIG_DIR / "settings.yaml"))


@lru_cache
def _file_agents() -> dict[str, tuple[Agent, Role]]:
    raw = _load(CONFIG_DIR / "agent.yaml")
    roles = {r["id"]: Role(**r) for r in raw["roles"]}
    for role in roles.values():
        for t in DEFAULT_FORBIDDEN:
            role.action_rules.setdefault(t, "forbidden")
    out = {}
    for a in raw["agents"]:
        agent = Agent(**a)
        out[agent.id] = (agent, roles[agent.role_id])
    co = _coordinator_agent()
    if co:
        out[co[0].id] = co
    return out


def _coordinator_agent() -> tuple[Agent, Role] | None:
    """The coordinator's own identity and read scope, from config/coordinator.yaml, as an agent with a role so runs,
    logins and the stop switch treat it like any agent. Listed last, so it's never the planner's default. Its role
    allows reading and the action types its write permissions name; each write is still limited to one permission."""
    path = CONFIG_DIR / "coordinator.yaml"
    if not path.exists():
        return None
    c = (_load(path) or {}).get("coordinator") or {}
    if "id" not in c:
        return None
    reads = c.get("reads") or {}
    perms = c.get("write_permissions") or []
    budgets = c.get("budgets") or {}
    actions = {"read"} | {a for p in perms for a in p.get("actions", [])}
    role = Role(id=c["id"], name=f"{c.get('name', c['id'])}: what it may read", allowed_sites=reads.get("sites", []),
                allowed_services=reads.get("services", []), knowledge_collections=reads.get("records", []),
                custom_sites=bool(reads.get("custom_sites")),
                text_recipients=TextRecipients(**c["text_recipients"]) if c.get("text_recipients") else None,
                action_rules={t: ("allowed" if t in actions else "forbidden") for t in get_args(ActionType)},
                limits=Limits(max_irreversible_actions=sum(p.get("per_run", 0) for p in perms),
                              max_batch_size=max([p.get("per_run", 0) for p in perms] or [0]),
                              max_tokens_per_run=budgets.get("max_tokens", 3000000),
                              max_subtasks=budgets.get("max_subagents", 40)))
    agent = Agent(id=c["id"], customer_id=c.get("customer_id", "default"), name=c.get("name", c["id"]),
                  manager_id=c["manager"], role_id=role.id, browser_profile_ref=c["browser_profile"],
                  logins_from=c.get("logins_from"))
    return agent, role


_CONFIG_SITES: dict[str, list[str]] = {}  # a role's sites as config lists them, before the UI's sites are added


def agents() -> dict[str, tuple[Agent, Role]]:
    """GA-1.6: every agent with its role, in config order. The first is the default for new tasks.

    SP-1.9: the sites an admin removed are dropped from every role, and a role with `custom_sites` also gets the sites
    an admin added in the UI, read-only. They change while the app runs, so they're merged on every call into the
    roles that config loaded once (in place, so a role is the same object each time)."""
    out = _file_agents()
    present = set(site_profiles())
    custom = [i for i in present if i not in _file_site_profiles()]
    for _, role in out.values():
        base = _CONFIG_SITES.setdefault(role.id, list(role.allowed_sites))
        role.allowed_sites = [i for i in base if i in present]
        if not role.custom_sites:
            continue
        for i in [i for i in role.site_permissions if i not in base and i not in custom]:
            del role.site_permissions[i]  # a site that was removed
        role.allowed_sites += [i for i in custom if i not in role.allowed_sites]
        for i in custom:
            role.site_permissions.setdefault(i, {t: "forbidden" for t in CUSTOM_SITE_READ_ONLY})
    return out


agents.cache_clear = lambda: (_file_agents.cache_clear(), _CONFIG_SITES.clear())  # callers reset config by this name


def agent_and_role(agent_id: str | None = None) -> tuple[Agent, Role]:
    all_ = agents()
    if agent_id is None:
        return next(iter(all_.values()))
    if agent_id not in all_:
        raise KeyError(f"no agent '{agent_id}'")
    return all_[agent_id]


CUSTOM_SITE_READ_ONLY = ("create_draft", "edit", "submit", "send", "delete")  # SP-1.9: a site added in the UI is read-only


def custom_site_rows() -> list[dict]:
    import sqlite3
    from bta import db
    try:
        return db.query("SELECT * FROM custom_sites ORDER BY created_at")
    except sqlite3.OperationalError:  # before db.init()
        return []


def _custom_profile(r: dict) -> SiteProfile:
    """SP-1.9: a site an admin added in the UI. Sign-in is the agent mode (no selectors to hand-write), every change
    needs a site marker and none are defined, so the agent can only read it."""
    lc = None
    if r["login_url"]:
        lc = LoginConfig(mode="agent", login_url=r["login_url"], check_url=r["base_url"],
                         logged_in_selector=r["logged_in_selector"], mfa_type=r["mfa_type"])
    return SiteProfile(id=r["id"], name=r["name"], version=r["version"], base_url=r["base_url"],
                       allowed_domains=r["allowed_domains"], automation_status="approved",
                       tos_review="Added by an admin in the UI. Terms not reviewed (decision 2026-11-29).",
                       manual_entry_allowed=True, login_config=lc, notes=r["notes"] or "",
                       changes_need_markers=True, custom=True)


@lru_cache
def _file_site_profiles() -> dict[str, SiteProfile]:
    profiles = {}
    for f in sorted((CONFIG_DIR / "sites").glob("*.yaml")):
        p = SiteProfile(**_load(f))
        profiles[p.id] = p
    return profiles


def _apply_override(p: SiteProfile, r: dict) -> SiteProfile:
    """SP-1.9: an admin's edit of a site that config defines. Only what the form shows changes (name, addresses,
    allowed domains, signed-in marker, sign-in code type, notes); selectors, markers and rules stay as config has them."""
    lc = p.login_config
    if not r["login_url"]:
        lc = None
    elif lc is None:
        lc = LoginConfig(mode="agent", login_url=r["login_url"], check_url=r["base_url"],
                         logged_in_selector=r["logged_in_selector"], mfa_type=r["mfa_type"])
    else:
        lc = lc.model_copy(update={"login_url": r["login_url"], "logged_in_selector": r["logged_in_selector"],
                                   "mfa_type": r["mfa_type"]})
    return p.model_copy(update={"name": r["name"], "base_url": r["base_url"], "allowed_domains": r["allowed_domains"],
                                "login_config": lc, "notes": r["notes"] or "",
                                "version": p.version + r["version"]})  # SP-1.3: each edit is a new version


def site_profiles() -> dict[str, SiteProfile]:
    """The sites in config/sites, with an admin's edits and removals applied, then the sites an admin added in the UI.
    Read fresh on every call: the database changes while the app runs."""
    profiles = dict(_file_site_profiles())
    for r in custom_site_rows():
        if r["id"] in profiles:
            if r.get("removed"):
                del profiles[r["id"]]
            elif r["base_url"]:  # a row with no address only records a removal that was later undone
                profiles[r["id"]] = _apply_override(profiles[r["id"]], r)
        elif not r.get("removed"):
            profiles[r["id"]] = _custom_profile(r)
    return profiles


site_profiles.cache_clear = _file_site_profiles.cache_clear  # callers reset config by this name


def site_profile_hash(site_id: str) -> str:
    """SP-1.3: content hash recorded with the version, so a run log pins exactly what it used."""
    f = CONFIG_DIR / "sites" / f"{site_id}.yaml"
    row = next((r for r in custom_site_rows() if r["id"] == site_id), None)  # an edit, or a site added in the UI
    content = f.read_bytes() if f.exists() else b""
    if row:
        content += json.dumps(row, sort_keys=True).encode()
    return hashlib.sha256(content).hexdigest()[:12]


@lru_cache
def service_profiles() -> dict[str, ServiceProfile]:
    profiles = {}
    for f in sorted((CONFIG_DIR / "services").glob("*.yaml")):
        p = ServiceProfile(**_load(f))
        profiles[p.id] = p
    return profiles


class FieldDef(BaseModel):
    """BK-1.2: one field of a business knowledge collection."""
    type: Literal["string", "text", "number", "choice", "link", "links", "formula", "account_number", "login",
                  "facts"] = "string"   # facts: named facts with no field of their own, merged by name (BK-1.2b)
    required: bool = False
    options: list[str] = []          # choice fields
    to: str | None = None            # link and links fields: the collection linked to
    default: str | None = None
    planner_visible: bool = False    # BK-2.1a: a descriptive field the planner may read (never an account number)
    hint: str = ""                   # BK-6.2a: what to look for, for an import that fills this field


class Collection(BaseModel):
    label: str
    fields: dict[str, FieldDef]
    key: list[str]                   # fields that name a record ("2L" of "12 Elm St"); links use the target's name
    people_facts: bool = False       # BK-1.5a: holds facts about people, so ID, bank and birth-date values are rejected


class ChecklistChild(BaseModel):
    """BK-6.1: a record needs at least one linked record of another collection (a project's tasks)."""
    collection: str
    link: str                        # the child's link field that points to the record
    when: dict[str, str] = {}        # only when the record's fields have these values (an active project)
    match: dict[str, str] = {}       # only children with these values count (an open task)


class ChecklistItem(BaseModel):
    """BK-6.1: what every record of a collection needs before tasks can rely on it."""
    collection: str
    when: dict[str, str] = {}        # only records with these values
    fields: list[str] = []
    children: list[ChecklistChild] = []


class OnboardingImport(BaseModel):
    """BK-6.2: a run that reads a connected system and proposes records in bulk."""
    name: str
    prompt: str
    collections: list[str] = []      # BK-6.2a: the records it fills; their fields are listed in its prompt


class Onboarding(BaseModel):
    """BK-6: the pack's onboarding checklist and the imports that fill it first."""
    group_by: str                    # completeness is shown per record of this collection (BK-6.4)
    checklist: list[ChecklistItem]
    imports: list[OnboardingImport] = []


class RuleTemplate(BaseModel):
    name: str
    description: str
    formula: dict                    # a FormulaSpec (doc 08)


class IndustryPack(BaseModel):
    """Doc 11: what anyone in the industry would know on day one. Config only; code stays industry-neutral."""
    id: str
    name: str
    version: int
    collections: dict[str, Collection]
    glossary: dict[str, str] = {}
    rule_templates: list[RuleTemplate] = []
    onboarding: Onboarding | None = None
    label_rules: str = ""  # BK-1.6a / CL-1.4: the collection label rules are kept in: classify always uses it

    @model_validator(mode="after")
    def _label_rules_is_a_collection(self):
        if self.label_rules and self.label_rules not in self.collections:
            raise ValueError(f"label_rules names no collection: {self.label_rules}")
        return self


@lru_cache
def industry_pack() -> IndustryPack:
    return IndustryPack(**_load(CONFIG_DIR / "industries" / settings().industry / "pack.yaml"))


@lru_cache
def config_users() -> dict[str, User]:
    return {u["id"]: User(**u) for u in _load(CONFIG_DIR / "users.yaml")["users"]}


def users() -> dict[str, User]:
    """NF-1: the people who can sign in: config's users, plus active people an admin invited (NF-1a)."""
    import sqlite3
    from bta import db
    out = dict(config_users())
    try:
        rows = db.query("SELECT * FROM people WHERE status = 'active'")
    except sqlite3.OperationalError:  # before db.init()
        rows = []
    for r in rows:
        out[r["id"]] = User(id=r["id"], name=r["name"], role=r["role"], password_hash=r["password_hash"] or "",
                            email=r["email"], source="invited")
    return out


def config_file_text(name: str) -> str:
    return (CONFIG_DIR / name).read_text()
