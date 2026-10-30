"""Browser runtime: Chromium with a persistent profile per agent (LG-1.3), plus deterministic page helpers.

Every page read that may reach an LLM goes through these helpers, which leave out password, payment-card
and government-ID values (GA-3.6, CR-2.3).
"""

import asyncio
import base64
import hashlib
import json
from pathlib import Path

from bta import llm  # noqa: F401  (sets Browser Use telemetry env vars before import)
from browser_use import BrowserProfile, BrowserSession

from bta.config import settings
from bta.sensitive import SENSITIVE_FIELD_HINT

# JS regex mirroring sensitive.SENSITIVE_FIELD_HINT.
_SENSITIVE_JS = SENSITIVE_FIELD_HINT.pattern.replace("\\b", "\\\\b").replace("'", "\\'")

_FIELD_HELPERS = """
const SENS = new RegExp('%s', 'i');
const labelOf = (el) => {
  if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) return l.innerText.trim(); }
  const wrap = el.closest('label'); if (wrap) return wrap.innerText.trim();
  return el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.name || '';
};
const isSensitive = (el) => el.type === 'password' || /^cc-/.test(el.autocomplete || '') ||
  SENS.test([labelOf(el), el.name, el.id, el.autocomplete].join(' '));
const selectorOf = (el) => el.id ? '#' + CSS.escape(el.id) : (el.name ? `${el.tagName.toLowerCase()}[name="${el.name}"]` : null);
""" % _SENSITIVE_JS

# GA-3.6: before the agent reads the page, re-type sensitive inputs as password fields. Browser Use already
# omits password values from the DOM it sends to the LLM, and screenshots then show them masked.
REDACT_JS = "() => {" + _FIELD_HELPERS + """
  let n = 0;
  for (const el of document.querySelectorAll('input:not([type=password]):not([type=hidden])')) {
    if (isSensitive(el)) { el.setAttribute('data-bta-redacted', el.type); el.type = 'password'; n++; }
  }
  return n;
}"""

PAGE_TEXT_JS = "() => {" + _FIELD_HELPERS + """
  const values = [];
  for (const el of document.querySelectorAll('input, textarea, select')) {
    if (el.type === 'hidden' || isSensitive(el)) continue;
    const v = el.tagName === 'SELECT' ? (el.selectedOptions[0]?.text || '') : el.value;
    if (v) values.push(`[field "${labelOf(el)}" = ${v}]`);
  }
  return JSON.stringify({url: location.href, title: document.title,
                         text: (document.body?.innerText || '').slice(0, 12000), fields: values});
}"""

# TE-4.1: every form field's label, name, type, required flag, and options.
FORM_FIELDS_JS = "() => {" + _FIELD_HELPERS + """
  const forms = [...document.querySelectorAll('form')].filter(f => f.querySelector('input:not([type=hidden]), select, textarea'));
  const root = forms.length === 1 ? forms[0] : document;
  const fields = [];
  for (const el of root.querySelectorAll('input, select, textarea')) {
    if (['hidden', 'submit', 'button', 'reset', 'image'].includes(el.type)) continue;
    const sel = selectorOf(el); if (!sel) continue;
    const f = {selector: sel, label: labelOf(el), name: el.name || '', type: el.tagName === 'INPUT' ? el.type : el.tagName.toLowerCase(),
               required: el.required || el.getAttribute('aria-required') === 'true', sensitive: isSensitive(el)};
    if (el.tagName === 'SELECT') f.options = [...el.options].filter(o => o.value !== '').map(o => o.text.trim());
    fields.push(f);
  }
  const buttons = [...root.querySelectorAll('button, input[type=submit]')]
    .filter(b => (b.type || 'submit') === 'submit')
    .map((b, i) => ({index: i, text: (b.innerText || b.value || '').trim(), id: b.id || '', name: b.name || ''}));
  return JSON.stringify({form_count: forms.length, fields, submit_buttons: buttons});
}"""

FILL_JS = """(selector, value) => {
  const el = document.querySelector(selector);
  if (!el) return 'missing';
  if (el.tagName === 'SELECT') {
    const opt = [...el.options].find(o => o.text.trim() === value || o.value === value);
    if (!opt) return 'no-option';
    el.value = opt.value;
  } else if (el.type === 'checkbox' || el.type === 'radio') {
    el.checked = ['true', 'yes', '1', 'on'].includes(String(value).toLowerCase());
  } else {
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, value);
  }
  el.dispatchEvent(new Event('input', {bubbles: true}));
  el.dispatchEvent(new Event('change', {bubbles: true}));
  return 'ok';
}"""

READ_BACK_JS = """(selector) => {
  const el = document.querySelector(selector);
  if (!el) return null;
  if (el.tagName === 'SELECT') return el.selectedOptions[0]?.text.trim() || '';
  if (el.type === 'checkbox' || el.type === 'radio') return el.checked ? 'true' : 'false';
  return el.value;
}"""

CLICK_SUBMIT_JS = """(index) => {
  const forms = [...document.querySelectorAll('form')].filter(f => f.querySelector('input:not([type=hidden]), select, textarea'));
  const root = forms.length === 1 ? forms[0] : document;
  const b = [...root.querySelectorAll('button, input[type=submit]')].filter(b => (b.type || 'submit') === 'submit')[index];
  if (!b) return 'missing';
  b.click();
  return 'ok';
}"""

HAS_PASSWORD_FIELD_JS = "() => !!document.querySelector('input[type=password]:not([data-bta-redacted])')"


class BrowserCrashed(Exception):
    pass


class Runtime:
    """One Chromium per run, using the agent's persistent profile so sessions survive between runs (LG-1.3)."""

    def __init__(self, agent_profile_ref: str, allowed_domains: list[str], headless: bool | None = None):
        profile_dir = settings().data_path / "browser" / agent_profile_ref
        profile_dir.mkdir(parents=True, exist_ok=True)
        self.session = BrowserSession(browser_profile=BrowserProfile(
            headless=settings().browser.get("headless", True) if headless is None else headless,
            user_data_dir=str(profile_dir),
            allowed_domains=allowed_domains,  # GA-3.1, enforced by Browser Use as well as by our guard
            keep_alive=True,
        ))

    async def start(self) -> None:
        await self.session.start()

    async def close(self) -> None:
        # LG-1.3: close Chrome gracefully first so it writes session cookies to the persistent profile.
        try:
            await asyncio.wait_for(self.session.cdp_client.send.Browser.close(), timeout=5)
            await asyncio.sleep(0.5)
        except Exception:
            pass
        try:
            await self.session.kill()
        except Exception:
            pass

    async def page(self):
        page = await self.session.get_current_page()
        if page is None:
            page = await self.session.new_page()
        return page

    async def eval(self, js: str, *args):
        try:
            raw = await (await self.page()).evaluate(js, *args)
        except (ConnectionError, asyncio.TimeoutError) as e:
            raise BrowserCrashed(str(e))
        return {"True": True, "False": False}.get(raw, raw)  # Browser Use returns booleans as 'True'/'False'

    async def goto(self, url: str) -> None:
        await (await self.page()).goto(url)
        await asyncio.sleep(0.5)

    async def url(self) -> str:
        return await self.session.get_current_page_url()

    async def exists(self, selector: str) -> bool:
        return await self.eval("(s) => !!document.querySelector(s)", selector) is True

    async def page_text(self) -> dict:
        """Page content for LLM calls, with sensitive values left out (GA-3.6, NF-2: minimal content)."""
        return json.loads(await self.eval(PAGE_TEXT_JS))

    async def form_fields(self) -> dict:
        return json.loads(await self.eval(FORM_FIELDS_JS))

    async def fill(self, selector: str, value: str) -> str:
        return await self.eval(FILL_JS, selector, value)

    async def read_back(self, selector: str) -> str | None:
        return await self.eval(READ_BACK_JS, selector)

    async def click_submit(self, index: int) -> str:
        return await self.eval(CLICK_SUBMIT_JS, index)

    async def redact(self) -> None:
        await self.eval(REDACT_JS)

    async def signature(self) -> str:
        """For loop detection (GA-3.5): changes when the URL, the text, or any field value changes."""
        try:
            t = await self.page_text()
        except Exception:
            return ""
        return hashlib.sha1(json.dumps(t, sort_keys=True).encode()).hexdigest()

    async def screenshot(self, path: Path, login_url: str | None = None) -> bool:
        """CR-2.3: screenshots are skipped on login pages or anywhere a password field is visible."""
        try:
            url = await self.url()
            if login_url and url.startswith(login_url):
                return False
            await self.redact()
            if await self.eval(HAS_PASSWORD_FIELD_JS) is True:
                return False
            data = await (await self.page()).screenshot()
        except Exception:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(data))
        return True
