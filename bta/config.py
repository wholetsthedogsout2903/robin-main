"""Loads the YAML config: settings (NF-7), the agent and its role (GA-1), site profiles (SP-1), and app users (NF-1)."""

import hashlib
import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = Path(os.environ.get("BTA_CONFIG_DIR", ROOT / "config"))

# GA-1.2: the action types every role must rule on.
ACTION_TYPES = ("read", "create_draft", "edit", "submit", "send", "delete", "pay", "publish", "change_settings")
ActionType = Literal["read", "create_draft", "edit", "submit", "send", "delete", "pay", "publish", "change_settings"]
# GA-1.3: forbidden unless a role explicitly says otherwise. Unlisted types are forbidden too.
DEFAULT_FORBIDDEN = ("delete", "pay", "publish", "change_settings")


class Models(BaseModel):
    provider: str
    project: str
    location: str
    planner: str
    executor: str
    form_mapper: str
    verifier: str
    formula_builder: str
    thinking_level: Literal["minimal", "low", "medium", "high"] | None = None


# CH-1.2: channel types. Only email is built; the others are P1 (interface) and stop a run that needs them.
CHANNEL_TYPES = ("email", "sms", "slack", "teams")
ChannelType = Literal["email", "sms", "slack", "teams"]
BUILT_CHANNELS = {"email"}


class VerificationSettings(BaseModel):
    wait_seconds: int = 60     # VF-2.2: how long to wait for a code
    poll_seconds: int = 2
    max_per_run: int = 3       # VF-3.2


class Settings(BaseModel):
    models: Models
    budgets: dict[str, int]
    thresholds: dict[str, int]
    retention_days: int
    browser: dict[str, bool]
    verification: VerificationSettings = VerificationSettings()
    google_oauth: dict[str, str] = {}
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


class Role(BaseModel):
    id: str
    name: str
    allowed_sites: list[str]
    allowed_services: list[str] = []   # GA-1.9: services the tools capability may call
    # GA-1.1a: per-site narrowing. Only "forbidden" is accepted, so a site permission can never widen the role.
    site_permissions: dict[str, dict[ActionType, Literal["forbidden"]]] = {}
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
    login_config: LoginConfig
    notes: str = ""
    irreversible_markers: list[Marker] = []
    action_markers: list[Marker] = []
    headless: bool | None = None  # false for sites that block headless Chromium; None uses settings.yaml
    changes_need_markers: bool = False  # GA-3.3a: a changing click must match a site marker
    verification: VerificationConfig = VerificationConfig()


    @property
    def approved(self) -> bool:
        return self.automation_status == "approved"


class Operation(BaseModel):
    action_type: ActionType          # GA-1.9
    scope: str                       # the connected-account scope it needs (CA-1.2)
    args: dict[str, str]             # argument name -> description; all required (TL-1.2)


class ServiceProfile(BaseModel):
    """SP-1.6 / TL-1.1: a service the tools capability may call."""
    id: str
    name: str
    version: int
    provider: Literal["google"]
    automation_status: str
    notes: str = ""
    operations: dict[str, Operation]


class User(BaseModel):
    id: str
    name: str
    role: Literal["user", "manager", "admin"]
    password_hash: str


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


@lru_cache
def settings() -> Settings:
    return Settings(**_load(CONFIG_DIR / "settings.yaml"))


@lru_cache
def agent_and_role() -> tuple[Agent, Role]:
    raw = _load(CONFIG_DIR / "agent.yaml")
    role = Role(**raw["role"])
    for t in DEFAULT_FORBIDDEN:
        role.action_rules.setdefault(t, "forbidden")
    return Agent(**raw["agent"]), role


@lru_cache
def site_profiles() -> dict[str, SiteProfile]:
    profiles = {}
    for f in sorted((CONFIG_DIR / "sites").glob("*.yaml")):
        p = SiteProfile(**_load(f))
        profiles[p.id] = p
    return profiles


def site_profile_hash(site_id: str) -> str:
    """SP-1.3: content hash recorded with the version, so a run log pins exactly what it used."""
    return hashlib.sha256((CONFIG_DIR / "sites" / f"{site_id}.yaml").read_bytes()).hexdigest()[:12]


@lru_cache
def service_profiles() -> dict[str, ServiceProfile]:
    profiles = {}
    for f in sorted((CONFIG_DIR / "services").glob("*.yaml")):
        p = ServiceProfile(**_load(f))
        profiles[p.id] = p
    return profiles


@lru_cache
def users() -> dict[str, User]:
    return {u["id"]: User(**u) for u in _load(CONFIG_DIR / "users.yaml")["users"]}


def config_file_text(name: str) -> str:
    return (CONFIG_DIR / name).read_text()
