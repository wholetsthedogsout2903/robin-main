"""Verification service (doc 09). Answers "verify it's you" challenges at sign-in or mid-task. No LLM is involved.

The executor and the model never answer a challenge themselves (VF-1.2). This module picks a channel the agent can
receive on (VF-2.1), selects only that option, reads the code from the channel by code (VF-2.2), types it through
the sensitive typing path (VF-2.3), and confirms the challenge cleared (VF-2.4). The code is never logged.
Challenges are found and answered in the page and in its frames, since sites often serve them from an auth iframe.
"""

import asyncio
import time

from bta import db
from bta.accounts import channels
from bta.config import BUILT_CHANNELS, SiteProfile, settings
from bta.engine.run_context import RunContext, StopRun

FIELD_WAIT_SECONDS = 15
CLEAR_WAIT_SECONDS = 15


async def present(ctx: RunContext, site: SiteProfile) -> bool:
    """VF-1.1: is a challenge showing? Matched in code against the profile's markers, in the page and its frames."""
    markers = site.verification.markers
    if not markers:
        return False
    try:
        text = (await ctx.runtime.frames_text()).lower()
    except Exception:
        return False
    return any(m.lower() in text for m in markers)


async def _wait(check, seconds: float) -> bool:
    for _ in range(int(seconds / 0.5)):
        try:
            if await check():
                return True
        except Exception:
            pass  # mid-navigation
        await asyncio.sleep(0.5)
    return False


def _fail(ctx: RunContext, site: SiteProfile, event_id: int, outcome: str, detail: str) -> StopRun:
    """VF-2.2/2.4: stop, record the outcome, and tell the manager, as for a failed sign-in (LG-1.7)."""
    db.update("verification_events", {"id": event_id}, outcome=outcome, ended_at=db.now())
    message = f"Verification on {site.name} failed: {detail}. Run {ctx.run_id} stopped."
    db.notify(ctx.agent.manager_id, ctx.run_id, "verification_failure", message)
    ctx.emit(None, "challenge_failed", message)
    return StopRun("verification_failed", f"{site.name}: {detail}")


async def handle(ctx: RunContext, site: SiteProfile, idx: int | None, trigger: str, since: float | None = None) -> None:
    """Answer the challenge on screen, or raise StopRun. `trigger` is "sign-in" or "mid-task" (VF-3.1).

    `since` is when the code may have been sent (e.g. the sign-in submit); if the site offers a choice of methods,
    it's the moment the option is clicked instead.
    """
    count = ctx.flags.get("verifications", 0) + 1  # VF-3.2
    ctx.flags["verifications"] = count
    ctx.save_flags()
    if count > settings().verification.max_per_run:
        raise StopRun("verification_limit", f"more than {settings().verification.max_per_run} verification "
                                            f"challenges in one run")

    usable = [ch for ch in site.verification.channels if channels.usable(ctx.agent.id, ch)]
    ch = usable[0] if usable else None
    event_id = db.execute(
        "INSERT INTO verification_events (run_id, site_id, trigger, channel_type, outcome, started_at) "
        "VALUES (?, ?, ?, ?, 'pending', ?)", ctx.run_id, site.id, trigger, ch.type if ch else None, db.now())
    ctx.emit(idx, "challenge", f"{site.name} asked to verify it's the agent ({trigger})")
    if ch is None:  # VF-2.5
        offered = ", ".join(c.type for c in site.verification.channels) or "none configured"
        missing = [c.type for c in site.verification.channels if c.type not in BUILT_CHANNELS]
        detail = (f"channel not supported (the site offers: {offered})" if missing and len(missing) == len(
            site.verification.channels) else f"no connected channel can receive the code (the site offers: {offered})")
        raise _fail(ctx, site, event_id, "channel_not_supported", detail)

    if ch.option_text:  # VF-2.1: select only the chosen channel's option
        since = time.time()
        if not await ctx.runtime.frames_click(text=ch.option_text):
            raise _fail(ctx, site, event_id, "channel_not_supported",
                        f"the page didn't offer the '{ch.option_text}' option; other methods aren't supported")
        ctx.emit(idx, "challenge", f"Chose {ch.type} as the verification method")
    since = since or time.time()
    if not await _wait(lambda: ctx.runtime.frames_exists(ch.code_selector), FIELD_WAIT_SECONDS):
        raise _fail(ctx, site, event_id, "unexpected_page", "the code field didn't appear")

    used: set[str] = set()
    for attempt in (1, 2):  # VF-2.4: one retry with a fresh code
        ctx.emit(idx, "challenge", f"Waiting for the {site.name} code on the agent's {ch.type} channel")
        try:
            code = await channels.wait_for_code(ctx, site, ch, since, used)
        except StopRun:
            raise
        except Exception as e:  # network, auth, or a disconnected channel: never guess
            ctx.emit(idx, "error_trace", f"channel: {type(e).__name__}: {e}")
            if not ch.sandbox_inbox:
                channels.set_status(ctx.agent.id, ch.type, "failing")
            raise _fail(ctx, site, event_id, "channel_unavailable", f"the {ch.type} channel couldn't be read")
        if code is None:
            raise _fail(ctx, site, event_id, "code_not_received", f"no code arrived on the {ch.type} channel")
        if not await ctx.runtime.frames_fill(ch.code_selector, code):  # VF-2.3: sensitive typing path
            raise _fail(ctx, site, event_id, "unexpected_page", "the code field disappeared")
        del code
        await ctx.runtime.frames_click(selector=ch.submit_selector)
        cleared = await _wait(lambda: _cleared(ctx, site, ch), CLEAR_WAIT_SECONDS)
        if cleared:
            db.update("verification_events", {"id": event_id}, outcome="passed", ended_at=db.now())
            ctx.emit(idx, "challenge", f"Verified on {site.name}")
            return
        if attempt == 1:
            ctx.emit(idx, "challenge", "The code wasn't accepted; waiting once for a fresh code")
    raise _fail(ctx, site, event_id, "code_rejected", "the code wasn't accepted")


async def _cleared(ctx: RunContext, site: SiteProfile, ch) -> bool:
    return not await present(ctx, site) and not await ctx.runtime.frames_exists(ch.code_selector)


def any_usable(agent_id: str, site: SiteProfile) -> bool:
    return any(channels.usable(agent_id, ch) for ch in site.verification.channels)

