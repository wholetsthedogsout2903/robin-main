"""Browser runtime: Chromium with a persistent profile per agent (LG-1.3), plus deterministic page helpers.

Every page read that may reach an LLM goes through these helpers, which leave out password, payment-card
and government-ID values (GA-3.6, CR-2.3).
"""

import asyncio
import base64
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from bta.engine import llm  # noqa: F401  (sets Browser Use telemetry env vars before import)
from browser_use import BrowserProfile, BrowserSession

from bta.config import settings
from bta.safety.sensitive import SENSITIVE_FIELD_HINT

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
// TE-4.1: only what the user can see. Hidden forms (a collapsed help or chat widget) are never the target.
const visible = (el) => !!(el.offsetParent || el.getClientRects().length) && getComputedStyle(el).visibility !== 'hidden';
const formRoot = () => {
  const forms = [...document.querySelectorAll('form')]
    .filter(f => [...f.querySelectorAll('input:not([type=hidden]), select, textarea')].some(visible));
  return {forms, root: forms.length === 1 ? forms[0] : document};
};
const submitButtons = (root) => [...root.querySelectorAll('button, input[type=submit]')]
  .filter(b => (b.type || 'submit') === 'submit' && visible(b));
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

# TE-6.1: the verifier checks a whole list against this text; 12,000 characters cut a long list short.
PAGE_TEXT_CHARS = 60000

PAGE_TEXT_JS = "() => {const PAGE_TEXT_CHARS = " + str(PAGE_TEXT_CHARS) + ";" + _FIELD_HELPERS + """
  const values = [];
  for (const el of document.querySelectorAll('input, textarea, select')) {
    if (el.type === 'hidden' || isSensitive(el)) continue;
    // A checkbox's value is "on" whether or not it's ticked; its state is what matters
    const v = el.tagName === 'SELECT' ? (el.selectedOptions[0]?.text || '')
      : ['checkbox', 'radio'].includes(el.type) ? (el.checked ? 'ticked' : '') : el.value;
    if (v) values.push(`[field "${labelOf(el)}" = ${v}]`);
  }
  return JSON.stringify({url: location.href, title: document.title,
                         text: (document.body?.innerText || '').slice(0, PAGE_TEXT_CHARS), fields: values});
}"""

# TE-4.7 / TE-4.9: the record's own part of the page. The smallest visible elements whose text shows every
# identifying value (any of its forms); then, from the one found, its ancestors while they show no more of those
# values, nor more values shaped like them (another date, amount or number: another record's row). Returns how many
# such elements there are and the widest text.
RECORD_JS = r"""(ids, values) => {
  const norm = (t) => (t || '').replace(/\s+/g, ' ').trim().toLowerCase();
  const count = (t, forms) => Math.max(...forms.map(f => t.split(f).length - 1));
  const esc = (f) => f.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const shapes = ids.map(forms => forms.filter(f => /\d/.test(f)).map(f => new RegExp(esc(f).replace(/\d/g, '\\d'), 'g')));
  const alike = (t, i) => Math.max(0, ...shapes[i].map(r => (t.match(r) || []).length));
  const shows = (t) => ids.every(forms => count(t, forms) > 0);
  const visible = (el) => !!(el.offsetParent || el.getClientRects().length);
  const all = [...document.body.querySelectorAll('*')].filter(el => shows(norm(el.textContent)) && visible(el));
  const smallest = all.filter(el => !all.some(o => o !== el && el.contains(o)));
  if (smallest.length !== 1) return JSON.stringify({blocks: smallest.length, text: ''});
  let el = smallest[0];
  const base = ids.map(forms => count(norm(el.textContent), forms));
  const baseAlike = ids.map((_, i) => alike(norm(el.textContent), i));
  const has = (e) => values.every(v => norm(e.innerText).includes(v));
  while (!has(el) && el.parentElement && el.parentElement !== document.documentElement) {
    const up = el.parentElement, t = norm(up.textContent);
    if (ids.some((forms, i) => count(t, forms) > base[i] || alike(t, i) > baseAlike[i])) break;
    el = up;
  }
  return JSON.stringify({blocks: 1, text: norm(el.innerText)});
}"""

# TE-4.1: every form field's label, name, type, required flag, and options.
FORM_FIELDS_JS = "() => {" + _FIELD_HELPERS + """
  const {forms, root} = formRoot();
  const fields = [];
  // A search or filter box (a list's search, a dropdown's "type to filter") finds things; it's never a record's field.
  const isSearch = (el) => el.type === 'search' || el.getAttribute('role') === 'searchbox' ||
    /\b(search|filter)/i.test([el.placeholder, el.getAttribute('aria-label'), el.name, el.id].join(' '));
  for (const el of root.querySelectorAll('input, select, textarea')) {
    if (['hidden', 'submit', 'button', 'reset', 'image'].includes(el.type) || !visible(el) || isSearch(el)) continue;
    const sel = selectorOf(el); if (!sel) continue;
    const f = {selector: sel, label: labelOf(el), name: el.name || '', type: el.tagName === 'INPUT' ? el.type : el.tagName.toLowerCase(),
               required: el.required || el.getAttribute('aria-required') === 'true', sensitive: isSensitive(el),
               in_form: !!el.closest('form')};
    if (el.tagName === 'SELECT') f.options = [...el.options].filter(o => o.value !== '').map(o => o.text.trim());
    fields.push(f);
  }
  const buttons = submitButtons(root)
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

CLICK_SUBMIT_JS = "(index) => {" + _FIELD_HELPERS + """
  const b = submitButtons(formRoot().root)[index];
  if (!b) return 'missing';
  b.click();
  return 'ok';
}"""

# Searches the document and its open shadow roots (web components such as navigation bars hide their links there).
DEEP_JS = """
  const deep = (sel) => { const out = []; const walk = (r) => { out.push(...r.querySelectorAll(sel));
    for (const e of r.querySelectorAll('*')) if (e.shadowRoot) walk(e.shadowRoot); }; walk(document); return out; };
  const visible = e => !!(e.offsetParent || e.getClientRects().length);"""

CLICK_IN_FRAME_JS = """(selector, text) => {""" + DEEP_JS + """
  let el = selector ? deep(selector).find(visible) : null;
  if (!el && text) {
    const want = text.trim().toLowerCase();
    const cands = deep('a, button, [role=button], [role=option], [role=radio], li, label, [tabindex], div, span')
      .filter(e => visible(e) && (e.innerText || '').trim().split('\\n')[0].trim().toLowerCase() === want);
    // Prefer real controls (links, buttons, options), then the shortest text; a matching wrapper such as an <li>
    // is clicked through its own link when it has one.
    const rank = e => /^(A|BUTTON)$/.test(e.tagName) || /^(button|option|radio|link)$/.test(e.getAttribute('role') || '') ? 0 : 1;
    el = cands.sort((a, b) => rank(a) - rank(b) || (a.innerText || '').length - (b.innerText || '').length)[0];
    if (el && rank(el) === 1) el = el.querySelector('a, button, [role=button]') || el;
  }
  if (!el) return false;
  el.scrollIntoView({block: 'center'});
  el.click();
  return true;
}"""

FRAME_TEXT_JS = """() => {""" + DEEP_JS + """
  const parts = [document.body ? document.body.innerText : ''];
  const walk = (r) => { for (const e of r.querySelectorAll('*')) if (e.shadowRoot) {
    parts.push(e.shadowRoot.textContent || ''); walk(e.shadowRoot); } };
  walk(document);
  return parts.join('\\n');
}"""

FRAME_EXISTS_JS = """(s) => {""" + DEEP_JS + """
  return deep(s).some(visible);
}"""

# SP-2.6: the general signs of a signed-in page, on any site: a sign-out control (shown, or kept in a menu) and no
# password field showing. Read in every frame, so a sign-in form in an embedded frame counts.
SIGN_IN_STATE_JS = """() => {""" + DEEP_JS + """
  const out = /^(sign|log)[\\s-]*(out|off)$/i;
  const signout = deep('a, button, [role=button], [role=menuitem], [role=link]').some(e =>
    out.test((e.innerText || e.textContent || e.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim()));
  const password = deep('input[type=password]').some(visible);
  return {signout, password};
}"""

HAS_PASSWORD_FIELD_JS = "() => !!document.querySelector('input[type=password]:not([data-bta-redacted])')"


class BrowserCrashed(Exception):
    pass


def _disable_password_manager(profile_dir: Path) -> None:
    """CR-2.3: Chrome never saves the agent's passwords in its profile, and its own dialogs (save password, breach
    warning) never cover a page. They are browser UI, outside the page, so the agent can neither see nor close them."""
    path = profile_dir / "Default" / "Preferences"
    try:
        prefs = json.loads(path.read_text()) if path.exists() else {}
    except ValueError:
        prefs = {}
    prefs["credentials_enable_service"] = False
    prefs.setdefault("profile", {}).update(password_manager_enabled=False, password_manager_leak_detection=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(prefs))


class Runtime:
    """One Chromium per run, using the agent's persistent profile so sessions survive between runs (LG-1.3)."""

    def __init__(self, agent_profile_ref: str, allowed_domains: list[str], headless: bool | None = None):
        profile_dir = settings().data_path / "browser" / agent_profile_ref
        profile_dir.mkdir(parents=True, exist_ok=True)
        _disable_password_manager(profile_dir)
        # FS-1.5: files a site downloads land here, then go to the file store; a PDF is downloaded, never opened
        self.downloads_dir = Path(tempfile.mkdtemp(prefix="downloads-", dir=settings().data_path / "browser"))
        self.session = BrowserSession(browser_profile=BrowserProfile(
            headless=settings().browser.get("headless", True) if headless is None else headless,
            user_data_dir=str(profile_dir),
            allowed_domains=allowed_domains,  # GA-3.1, enforced by Browser Use as well as by our guard
            keep_alive=True,
            accept_downloads=True,
            downloads_path=str(self.downloads_dir),
            auto_download_pdfs=True,
            args=["--disable-features=PasswordLeakDetection,PasswordManagerOnboarding"],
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
        shutil.rmtree(self.downloads_dir, ignore_errors=True)

    def downloads(self) -> set[tuple[str, int, int]]:
        """Each file in the downloads folder with its size and time: a second download under the same name is new."""
        return {(p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in self.downloads_dir.iterdir() if p.is_file()}

    async def new_downloads(self, before: set, wait_seconds: float = 60, expected: bool = False) -> list[Path]:
        """FS-1.5: files downloaded since `before`, once Chromium has finished writing them. When a file is expected,
        wait for it to appear too: a site may take a while to prepare a large export."""
        partial = (".crdownload", ".tmp")
        await asyncio.sleep(1)
        for _ in range(int(wait_seconds * 2)):
            new = self.downloads() - before
            if (new or not expected) and not any(n.endswith(partial) for n, _, _ in new):
                break
            await asyncio.sleep(0.5)
        return sorted({self.downloads_dir / n for n, _, _ in self.downloads() - before if not n.endswith(partial)})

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

    async def record_text(self, ids: list[list[str]], values: list[str]) -> dict:
        return json.loads(await self.eval(RECORD_JS, ids, values))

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
        """For loop detection (GA-3.5): changes when the URL, the text, any field value, or the scroll position
        changes (scrolling through content that's already loaded is progress, not a loop)."""
        try:
            t = await self.page_text()
            t["scroll"] = await self.eval("() => Math.round(window.scrollY)")
        except Exception:
            return ""
        return hashlib.sha1(json.dumps(t, sort_keys=True).encode()).hexdigest()

    # --- frames (VF-1.1, VF-2.1, VF-2.3) -----------------------------------------------------------------------
    # Some sites put sign-in and verification pages in an iframe from their auth domain. Page JavaScript can't
    # reach across origins, so these helpers use CDP: an isolated world per frame for reading and clicking, and
    # the pierced DOM tree for typing through Browser Use's sensitive typing path.

    async def clear_site_cookies(self, domains: list[str]) -> int:
        """CR-1.1a: signs the browser out of one site by deleting the cookies sent to its domains, and no others."""
        send, sid = await self._cdp()
        urls = [f"https://{d}/" for d in domains]
        cookies = (await send.Network.getCookies(params={"urls": urls}, session_id=sid)).get("cookies", [])
        for c in cookies:
            await send.Network.deleteCookies(params={"name": c["name"], "domain": c["domain"], "path": c["path"]},
                                             session_id=sid)
        return len(cookies)

    async def _cdp(self):
        page = await self.page()
        return self.session.cdp_client.send, await page.session_id

    async def frames_eval(self, js: str, *args) -> list:
        """Run `js` in every frame of the page (main frame first). Frames that can't be reached are skipped."""
        send, sid = await self._cdp()
        tree = await send.Page.getFrameTree(session_id=sid)
        queue, results = [tree["frameTree"]], []
        while queue:
            f = queue.pop(0)
            queue.extend(f.get("childFrames", []))
            try:
                world = await send.Page.createIsolatedWorld(params={"frameId": f["frame"]["id"], "worldName": "bta"},
                                                            session_id=sid)
                r = await send.Runtime.evaluate(params={"expression": f"({js})(...{json.dumps(list(args))})",
                                                        "contextId": world["executionContextId"],
                                                        "returnByValue": True, "awaitPromise": True}, session_id=sid)
                results.append(r.get("result", {}).get("value"))
            except Exception:
                continue  # a frame from another process (ads, trackers), or mid-navigation
        return results

    async def frames_text(self) -> str:
        """Visible text of the page and its frames. For matching markers in code, never sent to an LLM as-is."""
        return "\n".join(t for t in await self.frames_eval(FRAME_TEXT_JS) if isinstance(t, str))

    async def frames_exists(self, selector: str) -> bool:
        return any(r is True for r in await self.frames_eval(FRAME_EXISTS_JS, selector))

    async def sign_in_state(self) -> dict:
        """SP-2.6: whether any frame shows a sign-out control, and whether any shows a password field."""
        states = [r for r in await self.frames_eval(SIGN_IN_STATE_JS) if isinstance(r, dict)]
        return {"signout": any(r.get("signout") for r in states), "password": any(r.get("password") for r in states)}

    async def frames_click(self, selector: str = "", text: str = "") -> bool:
        """Click the first visible element matching `selector`, or whose first line of text is `text`."""
        for r in await self.frames_eval(CLICK_IN_FRAME_JS, selector, text):
            if r is True:
                return True
        return False

    async def frames_fill(self, selector: str, value: str) -> bool:
        """Type into the first matching field in any same-process frame, through Browser Use's sensitive path."""
        from browser_use.actor.element import Element
        send, sid = await self._cdp()
        root = (await send.DOM.getDocument(params={"depth": -1, "pierce": True}, session_id=sid))["root"]
        docs, stack = [], [root]
        while stack:
            n = stack.pop(0)
            if n.get("nodeName") == "#document":
                docs.append(n["nodeId"])
            stack.extend(n.get("children", []))
            if "contentDocument" in n:
                stack.append(n["contentDocument"])
        for doc_id in docs:
            try:
                node_id = (await send.DOM.querySelector(params={"nodeId": doc_id, "selector": selector},
                                                        session_id=sid))["nodeId"]
            except Exception:
                continue
            if node_id:
                backend = (await send.DOM.describeNode(params={"nodeId": node_id}, session_id=sid))["node"]
                await Element(self.session, backend["backendNodeId"], sid).fill(value)
                return True
        return False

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
