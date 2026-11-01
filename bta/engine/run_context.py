"""Per-run state shared by the orchestrator, login runner, executor, form filler, and verifier."""

from dataclasses import dataclass, field

from bta import db
from bta.config import Agent, Role, SiteProfile, settings
from bta.engine.llm import TokenMeter
from bta.safety.sensitive import scrub

# Stop reasons that a resume can't fix: the prompt has to change. Everything else is resumable (TE-5.4).
NOT_RESUMABLE = {"missing_info", "unresolved_knowledge", "validation_failed", "suspicious_instructions"}


class StopRun(Exception):
    """Any stop condition in doc 05. The run stops safely, saves a checkpoint, and reports."""

    def __init__(self, reason: str, detail: str = "", resumable: bool | None = None):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail
        self.resumable = reason not in NOT_RESUMABLE if resumable is None else resumable


@dataclass
class RunContext:
    run_id: str
    user_id: str
    agent: Agent
    role: Role
    profiles: dict[str, SiteProfile]
    meter: TokenMeter
    forbidden: set[str] = field(default_factory=set)
    allowed_domains: list[str] = field(default_factory=list)
    runtime: object = None  # browser.Runtime
    flags: dict = field(default_factory=dict)
    shot_count: int = 0
    signed_in: dict = field(default_factory=dict)  # CR-1.1a: site id -> the login label this run signed in with

    def emit(self, subtask_index: int | None, type_: str, detail: str, screenshot_ref: str | None = None) -> None:
        """UO-1.1 / UO-1.2: every action is logged in plain language. Secrets are scrubbed (CR-2.2)."""
        db.add_event(self.run_id, subtask_index, type_, scrub(detail)[:4000], screenshot_ref)

    def check_controls(self) -> None:
        """GA-3.8 stop button, GA-3.7 kill switch, GA-2.3 token ceiling. Checked before every action."""
        run = db.get_run(self.run_id)
        if run and run["stop_requested"]:
            raise StopRun("user_stop", "stopped by the user")
        if db.is_killed(self.agent.id):
            raise StopRun("kill_switch", "an admin stopped all runs for this agent")
        if self.meter.exceeded:
            raise StopRun("budget_tokens", f"token ceiling of {self.meter.ceiling} reached")

    def save_flags(self) -> None:
        db.update("runs", {"id": self.run_id}, flags=self.flags, tokens=self.meter.used)

    def add_flag(self, key: str, value) -> None:
        items = self.flags.setdefault(key, [])
        if value not in items:
            items.append(value)
            self.save_flags()

    def reserve_irreversible(self, subtask_index: int, description: str) -> None:
        """GA-2.1: reaching the per-run limit of irreversible actions stops the run."""
        done = len(self.flags.get("irreversible", []))
        if done >= self.role.limits.max_irreversible_actions:
            raise StopRun("irreversible_limit",
                          f"limit of {self.role.limits.max_irreversible_actions} irreversible actions reached")

    def record_irreversible(self, subtask_index: int, row: int | None, description: str, verified: bool,
                            evidence: str = "") -> None:
        self.flags.setdefault("irreversible", []).append(
            {"subtask": subtask_index, "row": row, "description": scrub(description), "verified": verified,
             "evidence": scrub(evidence)[:500]})
        self.save_flags()
        db.update("runs", {"id": self.run_id}, irreversible_count=len(self.flags["irreversible"]))

    async def snapshot(self, subtask_index: int | None, caption: str, login_url: str | None = None) -> str | None:
        """Saves a screenshot for the live view and the run log. Login pages are skipped (CR-2.3)."""
        if self.runtime is None:
            return None
        self.shot_count += 1
        rel = f"{self.run_id}/{self.shot_count:04d}.png"
        if await self.runtime.screenshot(settings().data_path / "screenshots" / rel, login_url):
            self.emit(subtask_index, "screenshot", caption, rel)
            return rel
        return None
