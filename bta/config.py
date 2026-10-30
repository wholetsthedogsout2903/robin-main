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


class Mailbox(BaseModel):
    backend: Literal["sandbox", "gmail"] = "sandbox"
    wait_seconds: int = 60
    poll_seconds: int = 2


class Settings(BaseModel):
    models: Models
    budgets: dict[str, int]
    thresholds: dict[str, int]
    retention_days: int
    browser: dict[str, bool]
    mailbox: Mailbox = Mailbox()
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
    action_rules: dict[str, Literal["allowed", "forbidden"]]
    limits: Limits

    def allows(self, action_type: str) -> bool:
        return self.action_rules.get(action_type, "forbidden") == "allowed"


class Agent(BaseModel):
    id: str
    name: str
    manager_id: str
    role_id: str
    browser_profile_ref: str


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
    email_code_selector: str | None = None         # mfa_type email_code: the code arrives in the agent's inbox
    email_code_submit_selector: str | None = None
    email_code_sender: str | None = None           # only messages from this address are read
    email_code_pattern: str = r"\b(\d{6})\b"       # group 1 is the code
    email_code_mailbox: Literal["sandbox", "gmail"] | None = None  # None uses settings.yaml `mailbox.backend`

    @property
    def mailbox_backend(self) -> str:
        return self.email_code_mailbox or settings().mailbox.backend
    logged_in_selector: str
    error_selector: str | None = None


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


    @property
    def approved(self) -> bool:
        return self.automation_status == "approved"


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
def users() -> dict[str, User]:
    return {u["id"]: User(**u) for u in _load(CONFIG_DIR / "users.yaml")["users"]}


def config_file_text(name: str) -> str:
    return (CONFIG_DIR / name).read_text()
