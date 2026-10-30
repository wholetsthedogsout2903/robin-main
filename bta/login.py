"""Login runner (LG-1): deterministic login from the site profile's login config. No LLM is involved.

Credential values travel only from the credential service to Browser Use's sensitive typing path
(Element.fill, which logs "<sensitive>"). They never reach an LLM, a log, or a screenshot (CR-2.1 to CR-2.3).
"""

import asyncio
import re
import time

from bta import credentials, db, mailbox
from bta.config import SiteProfile, settings
from bta.run_context import RunContext, StopRun

# LG-1.6: anything that looks like one of these stops the run. The agent never tries to get past them.
BLOCKER_TEXT = [
    ("captcha", r"captcha|verify you are (a )?human|i'?m not a robot"),
    ("account_locked", r"account (is |has been )?locked|too many (failed )?(login |sign-in )?attempts"),
    ("suspicious_login", r"unusual (sign-in|login|activity)|suspicious"),
    ("credentials_expired", r"password (has )?expired|credentials (have )?expired"),
    ("unsupported_mfa", r"text message|\bsms\b|sent a code to your phone|push notification"
                        r"|security key|approve (this|the) sign-in"),
]
# LG-1.4a: an emailed code is a blocker only on sites whose profile doesn't say `mfa_type: email_code`.
EMAILED_CODE_TEXT = r"sent a code to your email|check your email for (a|the|your) code"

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


async def _open_login_frame(ctx: RunContext, site: SiteProfile) -> None:
    """Some sites embed the sign-in form in an iframe from their auth domain. Open that page directly so the
    runner fills a top-level form. The frame's host must be in the site's allowlist (GA-3.1)."""
    selector = site.login_config.login_frame
    for _ in range(20):
        src = await ctx.runtime.eval("(s) => { const f = document.querySelector(s); return f ? f.src : ''; }", selector)
        if src:
            await ctx.runtime.goto(src)
            return
        await asyncio.sleep(0.5)
    raise StopRun("unexpected_page", f"sign-in frame '{selector}' not found; the site layout doesn't match its profile")


async def _blocker(ctx: RunContext, site: SiteProfile) -> str | None:
    try:
        if await ctx.runtime.exists(BLOCKER_SELECTOR):
            return "captcha"
        text = (await ctx.runtime.page_text())["text"]
    except Exception:
        return None
    for kind, pattern in BLOCKER_TEXT:
        if re.search(pattern, text, re.I):
            return kind
    if site.login_config.mfa_type != "email_code" and re.search(EMAILED_CODE_TEXT, text, re.I):
        return "unsupported_mfa"
    return None


async def _wait_for(ctx: RunContext, site: SiteProfile, want: list[str], seconds: float = 10) -> str:
    """Poll until we see the logged-in indicator, a code field, a login error, or a blocker."""
    lc = site.login_config
    checks = {"ok": lc.logged_in_selector, "totp": lc.totp_selector, "email_code": lc.email_code_selector,
              "invalid": lc.error_selector}
    for _ in range(int(seconds / 0.5)):
        await asyncio.sleep(0.5)
        kind = await _blocker(ctx, site)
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


async def _enter_emailed_code(ctx: RunContext, site: SiteProfile, since: float, used: set[str]) -> str:
    """LG-1.4a: read the code from the agent's own inbox and type it by code. The LLM never sees it."""
    lc = site.login_config
    ctx.emit(None, "login", f"Waiting for the {site.name} sign-in code emailed to the agent")
    try:
        code = await mailbox.wait_for_code(ctx, site, since, used)
    except StopRun:  # the Stop button or kill switch, checked while waiting
        raise
    except Exception as e:  # network, auth, or a missing token: never guess, stop and tell the manager
        ctx.emit(None, "error_trace", f"mailbox: {type(e).__name__}: {e}")
        raise _fail(ctx, site, "mailbox_unavailable", "login_blocked")
    if code is None:
        raise _fail(ctx, site, "email_code_not_received", "login_blocked")
    await _type_secret(ctx, lc.email_code_selector, code)
    await _click(ctx, lc.email_code_submit_selector)
    return await _wait_for(ctx, site, ["ok", "invalid"])


async def ensure_session(ctx: RunContext, site: SiteProfile) -> None:
    """LG-1.2: check for an active session first, and log in only if it is missing or expired."""
    lc = site.login_config
    await ctx.runtime.goto(lc.check_url)
    if await ctx.runtime.exists(lc.logged_in_selector):
        ctx.emit(None, "session", f"Already signed in to {site.name}")
        return
    if lc.mfa_type not in ("none", "totp", "email_code"):
        raise _fail(ctx, site, "unsupported_mfa", "login_blocked")

    max_attempts = settings().thresholds["login_max_attempts"]  # LG-1.5: avoid lockouts
    used_emails: set[str] = set()
    for attempt in range(1, max_attempts + 1):
        ctx.check_controls()
        ctx.emit(None, "login", f"Signing in to {site.name} (attempt {attempt} of {max_attempts})")
        await ctx.runtime.goto(lc.login_url)
        if lc.login_frame:
            await _open_login_frame(ctx, site)
        kind = await _blocker(ctx, site)
        if kind:
            raise _fail(ctx, site, kind, "login_blocked")
        with credentials.fetch(ctx.agent.id, site.id, ctx.run_id) as creds:  # CR-2.4: cleared on exit
            await _type_secret(ctx, lc.username_selector, creds.username)
            await _type_secret(ctx, lc.password_selector, creds.password)
            submitted_at = time.time()
            await _click(ctx, lc.submit_selector)
            outcome = await _wait_for(ctx, site, ["ok", "totp", "email_code", "invalid"])
            if outcome == "totp":
                if lc.mfa_type != "totp" or not creds.totp_secret:
                    raise _fail(ctx, site, "unsupported_mfa", "login_blocked")
                await _type_secret(ctx, lc.totp_selector, credentials.totp_code(creds.totp_secret))  # LG-1.4
                await _click(ctx, lc.totp_submit_selector)
                outcome = await _wait_for(ctx, site, ["ok", "invalid"])
            elif outcome == "email_code":
                if lc.mfa_type != "email_code":
                    raise _fail(ctx, site, "unsupported_mfa", "login_blocked")
                outcome = await _enter_emailed_code(ctx, site, submitted_at, used_emails)
        if outcome == "ok":
            credentials.set_status(ctx.agent.id, site.id, "ok")
            ctx.emit(None, "login", f"Signed in to {site.name}")
            return
        if outcome == "unknown":
            raise _fail(ctx, site, "unknown_security_challenge", "login_blocked")
        if outcome != "invalid":
            raise _fail(ctx, site, outcome, "login_blocked")
    raise _fail(ctx, site, "invalid_credentials", "login_failed")
