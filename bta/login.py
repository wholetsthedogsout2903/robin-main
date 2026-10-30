"""Login runner (LG-1). Two modes, set per site in `login_config.mode`:

- code (default): deterministic login from the profile's selectors. No LLM is involved.
- agent (LG-1.1a): Browser Use fills the site's sign-in form, for sites whose form the selectors can't reach (for
  example inside an embedded frame). Credentials go in as sensitive_data placeholders, so the model only ever sees
  the names site_username / site_password. Code then decides the outcome, as in code mode.

Either way, credential values travel only from the credential service to Browser Use's sensitive typing path. They
never reach an LLM, a log, or a screenshot (CR-2.1 to CR-2.3). Attempts, blockers, emailed codes and manager
notices are handled the same in both modes.
"""

import asyncio
import re
import time

from browser_use import Agent

from bta import credentials, db, llm, mailbox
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

# A rejected password, recognised by its wording when the profile's error_selector doesn't match the page.
INVALID_TEXT = r"(incorrect|invalid|wrong) (email|username|user name|password|e-mail)( or password| and password)?"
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
            if "invalid" in want and re.search(INVALID_TEXT, (await ctx.runtime.page_text())["text"], re.I):
                return "invalid"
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


AGENT_LOGIN_TASK = """Sign in to {name}.
Go to {login_url} and sign in with the email or username site_username and the password site_password, typed into
the site's own sign-in form (it may be inside an embedded frame). Never use "Continue with Google", "Continue with
Apple", other single sign-on buttons, "Forgot password" or "create an account". Click the sign-in button exactly
once and never retry. Never try to solve a CAPTCHA or other security check. After clicking, wait until the page
shows a signed-in page, an error message, or a request for a verification code, then stop with done and say which.
Never type a verification code yourself."""
AGENT_LOGIN_MAX_STEPS = 12
AGENT_LOGIN_SECONDS = 180


def _domain_pattern(domain: str) -> str:
    """Placeholders apply on the domain and its subdomains, so a form framed from auth.<site> on www.<site> gets them."""
    return f"https://*.{domain.removeprefix('www.')}" if domain.count(".") >= 1 else f"https://{domain}"


async def _code_attempt(ctx: RunContext, site: SiteProfile, used_emails: set[str]) -> str:
    lc = site.login_config
    await ctx.runtime.goto(lc.login_url)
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
            return await _wait_for(ctx, site, ["ok", "invalid"])
    if outcome == "email_code":
        if lc.mfa_type != "email_code":
            raise _fail(ctx, site, "unsupported_mfa", "login_blocked")
        return await _enter_emailed_code(ctx, site, submitted_at, used_emails)
    return outcome


async def _agent_attempt(ctx: RunContext, site: SiteProfile, used_emails: set[str]) -> str:
    """LG-1.1a: Browser Use fills the form with placeholders; code reads the result."""
    lc = site.login_config
    with credentials.fetch(ctx.agent.id, site.id, ctx.run_id) as creds:  # CR-2.4
        values = {"site_username": creds.username, "site_password": creds.password}
    model = llm.chat("executor", ctx.meter)
    agent = Agent(task=AGENT_LOGIN_TASK.format(name=site.name, login_url=lc.login_url), llm=model,
                  page_extraction_llm=model, browser_session=ctx.runtime.session,
                  sensitive_data={_domain_pattern(d): values for d in site.allowed_domains},
                  # LG-1.1a: needed to see an embedded form load. Password fields render masked; the username can
                  # be visible to the model on the sign-in page (CR-2.3 exception for agent mode).
                  use_vision=True,
                  use_judge=False, calculate_cost=False, generate_gif=False, enable_signal_handler=False)
    submitted_at = time.time()
    try:
        history = await asyncio.wait_for(agent.run(max_steps=AGENT_LOGIN_MAX_STEPS), timeout=AGENT_LOGIN_SECONDS)
        report = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "<email>", history.final_result() or "no report")
        ctx.emit(None, "login", f"Browser Use sign-in report: {report[:300]}")  # UO-1.2; scrubbed by emit too
    except asyncio.TimeoutError:
        ctx.emit(None, "error_trace", "agent sign-in: timed out")
    finally:
        values.clear()
    outcome = await _wait_for(ctx, site, ["ok", "email_code", "invalid"], seconds=15)
    if outcome == "email_code":
        if lc.mfa_type != "email_code":
            raise _fail(ctx, site, "unsupported_mfa", "login_blocked")
        return await _enter_emailed_code(ctx, site, submitted_at, used_emails)
    if outcome == "unknown":  # the form may live in a frame; the session check on check_url is the source of truth
        await ctx.runtime.goto(lc.check_url)
        outcome = await _wait_for(ctx, site, ["ok"], seconds=8)
    return outcome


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
    attempt_fn = _agent_attempt if lc.mode == "agent" else _code_attempt
    for attempt in range(1, max_attempts + 1):
        ctx.check_controls()
        ctx.emit(None, "login", f"Signing in to {site.name} (attempt {attempt} of {max_attempts})")
        outcome = await attempt_fn(ctx, site, used_emails)
        if outcome == "ok":
            credentials.set_status(ctx.agent.id, site.id, "ok")
            ctx.emit(None, "login", f"Signed in to {site.name}")
            return
        if outcome == "unknown":
            raise _fail(ctx, site, "unknown_security_challenge", "login_blocked")
        if outcome != "invalid":
            raise _fail(ctx, site, outcome, "login_blocked")
    raise _fail(ctx, site, "invalid_credentials", "login_failed")
