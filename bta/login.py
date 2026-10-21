"""Login runner (LG-1): deterministic login from the site profile's login config. No LLM is involved.

Credential values travel only from the credential service to Browser Use's sensitive typing path
(Element.fill, which logs "<sensitive>"). They never reach an LLM, a log, or a screenshot (CR-2.1 to CR-2.3).
"""

import asyncio
import re

from bta import credentials, db
from bta.config import SiteProfile, settings
from bta.run_context import RunContext, StopRun

# LG-1.6: anything that looks like one of these stops the run. The agent never tries to get past them.
BLOCKER_TEXT = [
    ("captcha", r"captcha|verify you are (a )?human|i'?m not a robot"),
    ("account_locked", r"account (is |has been )?locked|too many (failed )?(login |sign-in )?attempts"),
    ("suspicious_login", r"unusual (sign-in|login|activity)|suspicious"),
    ("credentials_expired", r"password (has )?expired|credentials (have )?expired"),
    ("unsupported_mfa", r"text message|\bsms\b|sent a code to your (phone|email)|push notification"
                        r"|security key|approve (this|the) sign-in"),
]
BLOCKER_SELECTOR = "iframe[src*=captcha], .g-recaptcha, .h-captcha, #captcha, [data-sitekey]"


async def _type_secret(ctx: RunContext, selector: str, value: str) -> None:
    page = await ctx.runtime.page()
    elements = await page.get_elements_by_css_selector(selector)
    if not elements:
        raise StopRun("unexpected_page", f"login field '{selector}' not found; the site layout doesn't match "
                                         "its profile")
    await elements[0].fill(value)


async def _click(ctx: RunContext, selector: str) -> None:
    await ctx.runtime.eval("(s) => { const b = document.querySelector(s); if (b) b.click(); return !!b; }", selector)


async def _blocker(ctx: RunContext) -> str | None:
    try:
        if await ctx.runtime.exists(BLOCKER_SELECTOR):
            return "captcha"
        text = (await ctx.runtime.page_text())["text"]
    except Exception:
        return None
    for kind, pattern in BLOCKER_TEXT:
        if re.search(pattern, text, re.I):
            return kind
    return None


async def _wait_for(ctx: RunContext, site: SiteProfile, want: list[str], seconds: float = 10) -> str:
    """Poll until we see the logged-in indicator, the TOTP field, a login error, or a blocker."""
    lc = site.login_config
    checks = {"ok": lc.logged_in_selector, "totp": lc.totp_selector, "invalid": lc.error_selector}
    for _ in range(int(seconds / 0.5)):
        await asyncio.sleep(0.5)
        kind = await _blocker(ctx)
        if kind:
            return kind
        try:
            for name in want:
                if checks.get(name) and await ctx.runtime.exists(checks[name]):
                    return name
        except Exception:
            continue  # page is mid-navigation
    return "unknown"


def _fail(ctx: RunContext, site: SiteProfile, kind: str, reason: str) -> StopRun:
    """LG-1.7: a failed login or expired credentials sends a notice to the manager, naming site and failure."""
    credentials.set_status(ctx.agent.id, site.id, "login_failing")
    message = f"Login to {site.name} failed: {kind.replace('_', ' ')}. Run {ctx.run_id} stopped."
    db.notify(ctx.agent.manager_id, ctx.run_id, "login_failure", message)
    ctx.emit(None, "login_failed", message)
    return StopRun(reason, f"{site.name}: {kind.replace('_', ' ')}")


async def ensure_session(ctx: RunContext, site: SiteProfile) -> None:
    """LG-1.2: check for an active session first, and log in only if it is missing or expired."""
    lc = site.login_config
    await ctx.runtime.goto(lc.check_url)
    if await ctx.runtime.exists(lc.logged_in_selector):
        ctx.emit(None, "session", f"Already signed in to {site.name}")
        return
    if lc.mfa_type not in ("none", "totp"):
        raise _fail(ctx, site, "unsupported_mfa", "login_blocked")

    max_attempts = settings().thresholds["login_max_attempts"]  # LG-1.5: avoid lockouts
    for attempt in range(1, max_attempts + 1):
        ctx.check_controls()
        ctx.emit(None, "login", f"Signing in to {site.name} (attempt {attempt} of {max_attempts})")
        await ctx.runtime.goto(lc.login_url)
        kind = await _blocker(ctx)
        if kind:
            raise _fail(ctx, site, kind, "login_blocked")
        with credentials.fetch(ctx.agent.id, site.id, ctx.run_id) as creds:  # CR-2.4: cleared on exit
            await _type_secret(ctx, lc.username_selector, creds.username)
            await _type_secret(ctx, lc.password_selector, creds.password)
            await _click(ctx, lc.submit_selector)
            outcome = await _wait_for(ctx, site, ["ok", "totp", "invalid"])
            if outcome == "totp":
                if lc.mfa_type != "totp" or not creds.totp_secret:
                    raise _fail(ctx, site, "unsupported_mfa", "login_blocked")
                await _type_secret(ctx, lc.totp_selector, credentials.totp_code(creds.totp_secret))  # LG-1.4
                await _click(ctx, lc.totp_submit_selector)
                outcome = await _wait_for(ctx, site, ["ok", "invalid"])
        if outcome == "ok":
            credentials.set_status(ctx.agent.id, site.id, "ok")
            ctx.emit(None, "login", f"Signed in to {site.name}")
            return
        if outcome == "unknown":
            raise _fail(ctx, site, "unknown_security_challenge", "login_blocked")
        if outcome != "invalid":
            raise _fail(ctx, site, outcome, "login_blocked")
    raise _fail(ctx, site, "invalid_credentials", "login_failed")
