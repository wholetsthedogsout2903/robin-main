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

from bta import db
from bta.accounts import credentials
from bta.engine import llm
from bta.accounts import verification
from bta.config import SiteProfile, settings
from bta.engine.run_context import RunContext, StopRun
from bta import prompts
from bta.browser import routes
from bta.safety.guardrails import domain_allowed

# LG-1.6: anything that looks like one of these stops the run. The agent never tries to get past them.
BLOCKER_TEXT = [
    # LG-1.6a: a request to solve one, not a mention ("This site is protected by reCAPTCHA" is on many pages)
    ("captcha", r"(complete|solve|enter|type)\s+(the\s+|a\s+)?(re)?captcha|captcha (is )?required|"
                r"verify (that )?you are (a )?human|i'?m not a robot"),
    ("account_locked", r"account (is |has been )?locked|too many (failed )?(login |sign-in )?attempts"),
    ("suspicious_login", r"unusual (sign-in|login|activity)|suspicious"),
    ("credentials_expired", r"password (has )?expired|credentials (have )?expired"
                            r"|(must|need to) (reset|change) your password|password (reset|change) (is )?required"),
    ("unsupported_mfa", r"text message|\bsms\b|sent a code to your phone|push notification"
                        r"|security key|approve (this|the) sign-in"),
]
# An emailed code is a blocker only on sites whose profile has no verification config (doc 09).
EMAILED_CODE_TEXT = r"sent a code to your email|check your email for (a|the|your) code"

# A rejected password, recognised by its wording when the profile's error_selector doesn't match the page.
INVALID_TEXT = r"(incorrect|invalid|wrong) (email|username|user name|password|e-mail)( or password| and password)?"
BLOCKER_SELECTOR = "iframe[src*=captcha], .g-recaptcha, .h-captcha, #captcha, [data-sitekey]"
VISIBLE_JS = """(sel) => [...document.querySelectorAll(sel)].some(e => {
  if (e.getAttribute('data-size') === 'invisible') return false;
  const r = e.getBoundingClientRect(); return r.width > 30 && r.height > 30 && getComputedStyle(e).visibility !== 'hidden';
})"""


async def _type_secret(ctx: RunContext, selector: str, value: str) -> None:
    page = await ctx.runtime.page()
    elements = await page.get_elements_by_css_selector(selector)
    if not elements:
        raise StopRun("unexpected_page", f"login field '{selector}' not found; the site layout doesn't match "
                                         "its profile")
    await elements[0].fill(value)


async def _click(ctx: RunContext, selector: str) -> None:
    await ctx.runtime.eval("(s) => { const b = document.querySelector(s); if (b) b.click(); return !!b; }", selector)


def blocker_in(text: str) -> str | None:
    """LG-1.6: the blocker a page's text (or the sign-in agent's report of it) describes, if any."""
    for kind, pattern in BLOCKER_TEXT:
        if re.search(pattern, text or "", re.I):
            return kind
    return None


async def _blocker(ctx: RunContext, site: SiteProfile) -> str | None:
    try:
        if await ctx.runtime.eval(VISIBLE_JS, BLOCKER_SELECTOR):  # invisible reCAPTCHA isn't a blocker
            return "captcha"
        text = (await ctx.runtime.page_text())["text"]
    except Exception:
        return None
    kind = blocker_in(text)
    if kind:
        return kind
    if not site.verification.channels and re.search(EMAILED_CODE_TEXT, text, re.I):
        return "unsupported_mfa"
    return None


async def _wait_for(ctx: RunContext, site: SiteProfile, want: list[str], seconds: float = 10) -> str:
    """Poll until we see the logged-in indicator, a TOTP field, a verification challenge, a login error, or a
    blocker. A challenge the profile describes is checked first, so its wording ("text message") isn't a blocker."""
    lc = site.login_config
    checks = { "totp": lc.totp_selector, "invalid": lc.error_selector}
    for _ in range(int(seconds / 0.5)):
        await asyncio.sleep(0.5)
        if "challenge" in want and await verification.present(ctx, site):  # VF-1.1
            return "challenge"
        try:  # signed in wins: some sites load an invisible reCAPTCHA on every page, signed in or not
            if "ok" in want and (await ctx.runtime.exists(lc.logged_in_selector) or await _looks_signed_in(ctx, site)):
                return "ok"
        except Exception:
            continue  # page is mid-navigation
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


# SP-2.6: what a sign-in that code couldn't confirm ran into, from the page or the sign-in agent's report.
SEEN_TEXT = [
    ("site_down_for_maintenance", r"maintenance|temporarily unavailable|be back (online|shortly|soon)"),
    ("sign_in_page_not_found", r"page (was )?not found|\b404\b|page (you requested )?(doesn'?t|does not) exist"),
    ("site_error", r"an error (has )?occurred|something went wrong|service unavailable|\b50[023]\b"),
]


async def _what_was_seen(ctx: RunContext) -> str:
    try:
        text = (await ctx.runtime.page_text())["text"]
    except Exception:
        text = ""
    for source in (text, ctx.flags.get("sign_in_report", "")):
        for kind, pattern in SEEN_TEXT:
            if re.search(pattern, source or "", re.I):
                return kind
    return "sign_in_not_confirmed"


def _fail(ctx: RunContext, site: SiteProfile, kind: str, reason: str, account: str | None = None) -> StopRun:
    """LG-1.7: a failed login or expired credentials sends a notice to the manager, naming site and failure."""
    if kind in ("invalid_credentials", "credentials_expired"):  # only what the password itself caused
        credentials.set_status(ctx.agent.id, credentials.key(site.id, account), "login_failing")
    who = f" ({account})" if account else ""
    message = f"Login to {site.name}{who} failed: {kind.replace('_', ' ')}. Run {ctx.run_id} stopped."
    db.notify(ctx.agent.manager_id, ctx.run_id, "login_failure", message)
    ctx.emit(None, "login_failed", message)
    return StopRun(reason, f"{site.name}{who}: {kind.replace('_', ' ')}")


AGENT_LOGIN_MAX_STEPS = 12
SESSION_CHECK_SECONDS = 10
AGENT_LOGIN_SECONDS = 180


def _domain_pattern(domain: str) -> str:
    """Placeholders apply on the domain and its subdomains, so a form framed from auth.<site> on www.<site> gets them."""
    return f"https://*.{domain.removeprefix('www.')}" if domain.count(".") >= 1 else f"https://{domain}"


async def _answer_challenge(ctx: RunContext, site: SiteProfile, since: float) -> str:
    """VF-1.2: a challenge at sign-in goes to the Verification service; then the sign-in outcome is read again."""
    await verification.handle(ctx, site, None, "sign-in", since=since)
    return await _wait_for(ctx, site, ["ok", "invalid"])


async def _code_attempt(ctx: RunContext, site: SiteProfile, account: str | None = None) -> str:
    lc = site.login_config
    await ctx.runtime.goto(lc.login_url)
    kind = await _blocker(ctx, site)
    if kind:
        raise _fail(ctx, site, kind, "login_blocked", account)
    with credentials.fetch(ctx.agent.id, credentials.key(site.id, account), ctx.run_id) as creds:  # CR-2.4
        await _type_secret(ctx, lc.username_selector, creds.username)
        await _type_secret(ctx, lc.password_selector, creds.password)
        submitted_at = time.time()
        await _click(ctx, lc.submit_selector)
        outcome = await _wait_for(ctx, site, ["ok", "totp", "challenge", "invalid"])
        if outcome == "totp":
            if lc.mfa_type != "totp" or not creds.totp_secret:
                raise _fail(ctx, site, "unsupported_mfa", "login_blocked", account)
            await _type_secret(ctx, lc.totp_selector, credentials.totp_code(creds.totp_secret))  # LG-1.4
            await _click(ctx, lc.totp_submit_selector)
            return await _wait_for(ctx, site, ["ok", "invalid"])
    if outcome == "challenge":
        return await _answer_challenge(ctx, site, submitted_at)
    return outcome


async def _agent_attempt(ctx: RunContext, site: SiteProfile, account: str | None = None) -> str:
    """LG-1.1a: Browser Use fills the form with placeholders; code reads the result."""
    lc = site.login_config
    with credentials.fetch(ctx.agent.id, credentials.key(site.id, account), ctx.run_id) as creds:  # CR-2.4
        values = {"site_username": creds.username, "site_password": creds.password}
    model = llm.chat("executor", ctx.meter)
    agent = Agent(task=prompts.load("agent_login", name=site.name, login_url=lc.login_url, base_url=site.base_url),
                  llm=model,
                  page_extraction_llm=model, browser_session=ctx.runtime.session,
                  sensitive_data={_domain_pattern(d): values for d in site.allowed_domains},
                  # LG-1.1a: needed to see an embedded form load. Password fields render masked; the username can
                  # be visible to the model on the sign-in page (CR-2.3 exception for agent mode).
                  use_vision=True,
                  use_judge=False, calculate_cost=False, generate_gif=False, enable_signal_handler=False)
    submitted_at = time.time()
    report = ""
    try:
        history = await asyncio.wait_for(agent.run(max_steps=AGENT_LOGIN_MAX_STEPS), timeout=AGENT_LOGIN_SECONDS)
        report = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "<email>", history.final_result() or "no report")
        ctx.emit(None, "login", f"Browser Use sign-in report: {report[:300]}")  # UO-1.2; scrubbed by emit too
        ctx.flags["sign_in_report"] = report
    except asyncio.TimeoutError:
        ctx.emit(None, "error_trace", "agent sign-in: timed out")
    finally:
        values.clear()
    # LG-1.6: a blocker the agent saw (a form in a frame may hide it from the page's text) stops before anything is
    # taken for a verification challenge.
    kind = await _blocker(ctx, site) or blocker_in(report)
    if kind and not await _session_holds(ctx, site):  # LG-1.6a: signed in wins over a captcha mention or widget
        raise _fail(ctx, site, kind, "login_blocked", account)
    if kind:
        ctx.emit(None, "login", f"{site.name} mentions a {kind.replace('_', ' ')}, but the session is signed in")
        return "ok"
    outcome = await _wait_for(ctx, site, ["ok", "challenge", "invalid"], seconds=15)
    if outcome == "challenge":
        return await _answer_challenge(ctx, site, submitted_at)
    if outcome == "unknown":  # the form may live in a frame; the session check on check_url is the source of truth
        await ctx.runtime.goto(lc.check_url)
        outcome = await _wait_for(ctx, site, ["ok"], seconds=8)
    return outcome


async def _session_holds(ctx: RunContext, site: SiteProfile) -> bool:
    """LG-1.6a: whether the site counts this browser as signed in: its signed-in marker here, or on its check page."""
    try:
        if await _signed_in(ctx, site, seconds=3):
            return True
        return await _signed_in_at_known_pages(ctx, site)
    except Exception:
        return False


SIGNED_IN_PAGE = routes.SIGNED_IN_PAGE


def _known_pages(ctx: RunContext, site: SiteProfile) -> list[str]:
    """Where to check a session, in order: the page this run confirmed it on, the one a past run did (the site
    map's route), the profile's session check page, and the site's main address. A site may move any of them."""
    pages = [(getattr(ctx, "flags", None) or {}).get("signed_in_pages", {}).get(site.id)]
    try:
        kept = routes.current(ctx.agent.customer_id, site.id, SIGNED_IN_PAGE)
        pages.append(kept["steps"].removeprefix("open ") if kept else None)
    except Exception:
        pass
    pages += [site.login_config.check_url, site.base_url]
    return list(dict.fromkeys(p for p in pages if p))


async def _signed_in_here(ctx: RunContext, site: SiteProfile) -> bool:
    """A browser already on the site (a held session, where the last subagent left it) is checked where it is first:
    opening a page again can land elsewhere on a site that sends old addresses to an error page."""
    try:
        return domain_allowed(await ctx.runtime.url(), site.allowed_domains) and await _signed_in(ctx, site, seconds=3)
    except Exception:
        return False


async def _signed_in_at_known_pages(ctx: RunContext, site: SiteProfile) -> bool:
    for i, page in enumerate(_known_pages(ctx, site)):
        await ctx.runtime.goto(page)
        if await _signed_in(ctx, site) if i == 0 else await _signed_in(ctx, site, seconds=5):
            return True
    return False


def _remember_page(ctx: RunContext, site: SiteProfile, url: str) -> None:
    """The page a session was confirmed on, for the next check in this run, and filed in the site map after it."""
    flags = getattr(ctx, "flags", None)
    if isinstance(flags, dict) and url and domain_allowed(url, site.allowed_domains):
        flags.setdefault("signed_in_pages", {})[site.id] = url.split("#")[0]


async def _looks_signed_in(ctx: RunContext, site: SiteProfile) -> bool:
    """SP-2.6: signed in in general terms, on any site: on one of its allowed domains, a sign-out control in some
    frame, and no password field showing. Pages and their ids change; these signs don't."""
    try:
        if not domain_allowed(await ctx.runtime.url(), site.allowed_domains):
            return False
        state = await ctx.runtime.sign_in_state()
    except Exception:
        return False
    return state["signout"] and not state["password"]


async def _signed_in(ctx: RunContext, site: SiteProfile, seconds: float = SESSION_CHECK_SECONDS) -> bool:
    """LG-1.2: pages built by JavaScript show the signed-in marker a moment after loading, so wait for it. The
    profile's marker is a quick check; the general signs (SP-2.6) count too."""
    selector = site.login_config.logged_in_selector
    for _ in range(int(seconds / 0.5)):
        try:
            if (selector and await ctx.runtime.frames_exists(selector)) or await _looks_signed_in(ctx, site):
                _remember_page(ctx, site, await ctx.runtime.url())
                return True
        except Exception:
            pass  # mid-navigation
        await asyncio.sleep(0.5)
    return False


async def ensure_session(ctx: RunContext, site: SiteProfile, account: str | None = None) -> None:
    """LG-1.2: check for an active session first, and log in only if it is missing or expired. CR-1.1a: with a
    named login, a session this run didn't open with that login is signed out first."""
    lc = site.login_config
    if lc is None:  # SP-1.1: a public site
        ctx.emit(None, "session", f"{site.name} is public; no sign-in needed")
        return
    who = f" as {account}" if account else ""
    if await _signed_in_here(ctx, site) or await _signed_in_at_known_pages(ctx, site):
        # A site with one login: whatever session the profile holds is that login, so there's nothing to switch.
        if not account or ctx.signed_in.get(site.id) == account \
                or credentials.accounts(ctx.agent.id, site.id) == [account]:
            ctx.signed_in[site.id] = account
            ctx.emit(None, "session", f"Already signed in to {site.name}{who}")
            return
        await _sign_out(ctx, site)
    if lc.mfa_type not in ("none", "totp"):
        raise _fail(ctx, site, "unsupported_mfa", "login_blocked", account)

    max_attempts = settings().thresholds["login_max_attempts"]  # LG-1.5: avoid lockouts
    attempt_fn = _agent_attempt if lc.mode == "agent" else _code_attempt
    for attempt in range(1, max_attempts + 1):
        ctx.check_controls()
        ctx.emit(None, "login", f"Signing in to {site.name}{who} (attempt {attempt} of {max_attempts})")
        outcome = await attempt_fn(ctx, site, account)
        if outcome == "ok":
            credentials.set_status(ctx.agent.id, credentials.key(site.id, account), "ok")
            ctx.signed_in[site.id] = account
            ctx.emit(None, "login", f"Signed in to {site.name}{who}")
            return
        if outcome == "unknown":
            raise _fail(ctx, site, await _what_was_seen(ctx), "login_blocked", account)
        if outcome != "invalid":
            raise _fail(ctx, site, outcome, "login_blocked", account)
    raise _fail(ctx, site, "invalid_credentials", "login_failed", account)


async def _sign_out(ctx: RunContext, site: SiteProfile) -> None:
    """CR-1.1a: the profile's sign-out address if it has one, then the site's cookies (and only that site's)."""
    lc = site.login_config
    if lc.logout_url:
        await ctx.runtime.goto(lc.logout_url)
    await ctx.runtime.clear_site_cookies(site.allowed_domains)
    ctx.signed_in.pop(site.id, None)
    ctx.emit(None, "session", f"Signed out of {site.name} to switch logins")
    await ctx.runtime.goto(lc.check_url)
    if await _signed_in(ctx, site):
        raise _fail(ctx, site, "sign_out_failed", "login_blocked")
