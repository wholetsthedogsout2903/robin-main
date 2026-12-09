"""Policy hooks (GA-3.9): one registry of checks that run around every tool call of every step agent, so a guarantee
holds by construction instead of each kind of step remembering to check it.

A call is anything an agent asks code to do for it: a page action, a service operation, a record lookup, a note for
a lesson kept for later runs, a read on a site. `check` runs every before-hook and returns the reasons it's refused (empty:
allowed); the run's controls (the kill switch, a stop request, the token ceiling: GA-3.7, GA-3.8, GA-2.3) can stop the run outright. `after`
runs every after-hook on what the call returned and gives the first stop, if any (suspicious instructions, GA-3.4).

Step-specific, stateful guards stay with their step: a page action's classification against the site's markers,
the irreversible budget and the loop detector (browser/executor.py), and repeat-read refusals (a discover step).
"""

import json
from dataclasses import dataclass, field
from typing import Callable, Literal

from bta.config import industry_pack, service_profiles
from bta.engine.run_context import RunContext, StopRun
from bta.safety.guardrails import domain_allowed
from bta.safety.sensitive import find_secrets

Kind = Literal["page", "service", "lookup", "recall", "note", "site_read", "consult"]


@dataclass
class Call:
    ctx: RunContext
    idx: int | None
    agent: str                     # the step agent asking: browser, discover, tool
    kind: Kind
    name: str                      # the page action, the operation, "look_up", "remember"
    args: dict = field(default_factory=dict)
    service_id: str = ""
    site_id: str = ""
    read_only: bool = False        # the step only reads (GA-3.5a, TE-2.16)


Before = Callable[[Call], str | None]
After = Callable[[Call, str], StopRun | None]
BEFORE: list[tuple[str, Before]] = []
AFTER: list[tuple[str, After]] = []


def before(name: str):
    def register(fn: Before) -> Before:
        BEFORE.append((name, fn))
        return fn
    return register


def after_hook(name: str):
    def register(fn: After) -> After:
        AFTER.append((name, fn))
        return fn
    return register


def check(call: Call) -> list[str]:
    """Every before-hook, in order. Raises StopRun when the run's controls say stop (GA-3.7, GA-3.8, GA-2.3)."""
    call.ctx.check_controls()
    return [r for _, h in BEFORE if (r := h(call))]


def after(call: Call, text: str) -> StopRun | None:
    for _, h in AFTER:
        stop = h(call, text)
        if stop:
            return stop
    return None


# --- the hooks ----------------------------------------------------------------------------------------------------

@before("service permission")
def _service_allowed(call: Call) -> str | None:
    """GA-1.9 / TL-1.2: at call time, not only when the plan was validated: the role may use the service, it's
    approved, the operation exists, its action type is allowed (and not forbidden on that service), and a read-only
    step only reads."""
    if call.kind != "service":
        return None
    role, p = call.ctx.role, service_profiles().get(call.service_id)
    if p is None:
        return f"service '{call.service_id}' has no service profile"
    if call.service_id not in role.allowed_services:
        return f"service '{call.service_id}' is not allowed for this agent's role"
    if p.automation_status != "approved":
        return f"service '{call.service_id}' is not approved"
    op = p.operations.get(call.name)
    if op is None:
        return f"'{call.name}' is not an operation of {p.name}"
    if not role.allows(op.action_type) or op.action_type in role.forbidden_on(call.service_id):
        return f"{p.name} {call.name} is a '{op.action_type}' action, which isn't allowed"
    if call.read_only and op.action_type != "read":
        return f"{p.name} {call.name} is a '{op.action_type}' action; this step only reads"
    return None


@before("collections the role reads")
def _collections(call: Call) -> str | None:
    """BK-2.7 / GA-1.10: a lookup names only a collection the role may read."""
    if call.kind != "lookup":
        return None
    want = str(call.args.get("collection") or "").strip()
    if not want:
        return None
    from bta.knowledge import business
    key = want if want in industry_pack().collections else business.collection_named(want)
    if key not in call.ctx.role.knowledge_collections:
        return f"you can't read '{want}'; you may read: {', '.join(call.ctx.role.knowledge_collections) or 'nothing'}"
    return None


@before("no secrets kept")
def _no_secret(call: Call) -> str | None:
    """CR-2.2 / BK-1.5: a note, a lookup or a recall never carries a secret."""
    if call.kind in ("note", "lookup", "recall") and find_secrets(json.dumps(call.args, ensure_ascii=False)):
        return "it holds a password, token, card or ID number"
    return None


@before("allowed sites")
def _domain(call: Call) -> str | None:
    """GA-3.1: navigation stays on the run's allowed sites."""
    if call.kind == "page" and call.name == "navigate" and not domain_allowed(str(call.args.get("url") or ""),
                                                                            call.ctx.allowed_domains):
        return "that site isn't allowed for this task"
    return None


@before("sites the step reads")
def _step_sites(call: Call) -> str | None:
    """TE-2.16: a discover step reads only the sites it was given."""
    if call.kind == "site_read" and call.site_id not in (call.args.get("allowed") or []):
        return "it isn't one of the sites you may read"
    return None


@before("agents it may consult")
def _consults(call: Call) -> str | None:
    """GA-1.12: an agent consults only the agents its role lists, never itself, and a question holds no secret."""
    if call.kind != "consult":
        return None
    from bta.config import agents
    want = str(call.args.get("agent") or "")
    if want not in call.ctx.role.consults or want == call.ctx.agent.id or want not in agents():
        return f"you may consult only: {', '.join(call.ctx.role.consults) or 'no one'}"
    if find_secrets(str(call.args.get("question") or "")):
        return "the question holds a password, token, card or ID number"
    return None


@after_hook("suspicious instructions")
def _injections(call: Call, text: str) -> StopRun | None:
    """GA-3.4: instructions aimed at the agent in what a read returned are logged, reported and never followed."""
    if call.kind not in ("service", "site_read", "page") or not text:
        return None
    from bta.engine.verifier import scan_injections
    return scan_injections(call.ctx, call.idx, text)
