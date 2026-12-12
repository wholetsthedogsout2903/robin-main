"""Execution engine: Browser Use, wrapped. Each subtask is a separate, short agent run with only its own
context (TE-3.1). Every action passes through GuardedTools.act, which enforces the guardrails in doc 05."""

import asyncio
import contextvars
import json
import logging
import re
import tempfile

from browser_use import Agent
from browser_use.agent.views import ActionResult
from browser_use.tools.service import Tools
from pydantic import BaseModel, create_model

from bta.engine import learning, llm
from bta.knowledge import memory
from bta.accounts import verification
from bta.config import SiteProfile, settings
from bta import db
from bta.browser import site_map, steps
from bta.browser.trail import Trail
from bta.safety.guardrails import (ALLOWED_ACTIONS, EXCLUDED_ACTIONS, INJECTION_RULES, NOTE_ACTIONS, Classification,
                                  LoopDetector, classify, domain_allowed)
from bta.engine.run_context import RunContext, StopRun
from bta.safety import policy
from bta.safety.sensitive import SENSITIVE_FIELD_HINT, scrub
from bta.engine.verifier import scan_injections, verify

_READ_ONLY = {"extract", "wait", "done", "screenshot", "dropdown_options"}
EXTRACT_LOG_CHARS = 20000  # an extract's result and the final rows, as logged
_PY_TYPES = {"string": str, "number": float, "boolean": bool}


REFUSALS_BEFORE_STOP = 3  # GA-3.5b: a read-only step is told no this many times before it stops


STUCK_GRACE = 5  # page changes, all back to pages it had been on, between the warning and refusing all but finishing
STUCK_WARN = ("Note from the system: your recent page changes all went back to pages you'd already been on. If "
              "nothing new is left to try, finish now: your findings so far, what's missing and why, and where "
              "you're stuck.")
STUCK_STOP = ("Refused: you've kept going around the same pages, so only finishing is allowed now. Nothing was done. "
              "Finish now with your findings so far, what's missing and why, and where you're stuck.")
LOOP_WARN = (" LOOP DETECTED: you are repeating yourself or the page isn't changing. If you already have what the test "
             "for done needs, finish now with it. Otherwise try one different approach; if that doesn't work, finish "
             "with success=false and your findings so far.")
LOOP_STOP = (" LOOP DETECTED again: only finishing is allowed now. Finish now with your findings so far, what's "
             "missing and why, and where you're stuck.")


class Guard:
    """Per-subtask guardrail state. `stop` holds the first stop condition hit; the agent is then halted."""

    def __init__(self, ctx: RunContext, idx: int, site: SiteProfile, forbidden: set[str],
                 irreversible_expected: list[str], success_criteria: str, read_only: bool = False,
                 enforce: bool = True, stuck_after: int = 0, loop_warnings: int | None = None):
        self.ctx, self.idx, self.site = ctx, idx, site
        # stuck_after > 0: after that many page changes that all went back to pages it had been on, the agent is told
        # once; if it keeps going around them, every action but finishing is refused, so it finishes with a report.
        self.stuck_after = stuck_after
        self.warned_at: int | None = None
        self.stuck = False
        self.output: dict | None = None  # what the agent finished with, and whether it said it succeeded
        self.succeeded = True
        # enforce=False: no guardrails. Every action runs; its kind is still classified and logged, a change is still
        # verified and recorded, and the browser still stays on the step's site. Only the stop button and budgets stop
        # it, and the loop check: after its warnings, an agent that repeats itself may only finish, with its report.
        self.enforce = enforce
        self.forbidden = forbidden
        self.irreversible_expected = irreversible_expected
        self.success_criteria = success_criteria
        self.read_only = read_only and not irreversible_expected  # GA-3.5a
        t = settings().thresholds
        # loop_warnings: how many times a loop is warned about before it's stopped; unset, the platform's thresholds
        self.loop = LoopDetector(t["loop_same_action"], t["loop_no_change"],
                                 loop_warnings if loop_warnings is not None
                                 else t["loop_fallbacks_read_only"] if self.read_only else 1,
                                 window=t.get("loop_window", 8))
        self.extracted: list[str] = []
        self.trail = Trail()  # the pages reached and the actions that led to each
        self.taken: list[dict] = []  # each action that ran without an error: verb, text, field, page
        self.last_note = ""  # the agent's own running note at its latest step
        self.refused = 0  # GA-3.5b  # UO-1.1: what each extract returned, logged and shown to the verifier
        self.stop: StopRun | None = None
        self.values: set[str] = set()  # TE-4.9: an agent edit's values to set, normalized
        # A writer on a site that saves a value the moment it's picked: code is told each pick as it happens, with
        # the agent's own goal for the step, so the write is on record even if the subagent is cut off before its
        # report. (value, goal) -> None
        self.on_pick = None
        self.agent = None  # the browser agent, for its goal on the current step
        self.deferred_verify = False  # TE-4.10: code checks the result once the agent is done (a removal's confirm)

    async def should_stop(self) -> bool:
        if self.stop is None:
            try:
                self.ctx.check_controls()
            except StopRun as e:
                self.stop = e
        return self.stop is not None

    def circling(self) -> str:
        """"warn" the first time the agent is going around the same pages, "stop" once it has kept on after that,
        else "". Reaching a page it hadn't been on clears the warning."""
        if self.stuck:
            return "stop"
        moves = self.trail.moves
        if self.warned_at is not None:
            since = moves[self.warned_at:]
            if not all(been for _, been in since):
                self.warned_at = None
            elif len(since) >= STUCK_GRACE:
                self.stuck = True
                self.ctx.emit(self.idx, "stuck", "Kept going around the same pages after the warning: only finishing is "
                                                 "allowed now. Pages: " + ", ".join(self.trail.circled(self.stuck_after)))
                return "stop"
            return ""
        if self.trail.circling(self.stuck_after):
            self.warned_at = len(moves)
            self.ctx.emit(self.idx, "stuck", f"Going around the same pages ({self.stuck_after} page changes, nothing "
                                             f"new): told once to finish. Pages: "
                          + ", ".join(self.trail.circled(self.stuck_after)))
            return "warn"
        return ""

    def looped(self, verdict: str) -> str:
        """The loop check fired: "fallback" warns the agent; "stop", with guardrails off, leaves it only finishing, so
        it reports what it found instead of being cut off. Returns what the agent is told."""
        if verdict == "fallback":
            self.ctx.emit(self.idx, "loop", "Loop detected; told to finish with what it has or try one other approach")
            return LOOP_WARN
        self.stuck = True
        self.ctx.emit(self.idx, "stuck", "Kept repeating itself after the loop warning: only finishing is allowed now")
        return LOOP_STOP

    def halt(self, e: StopRun) -> ActionResult:
        self.stop = self.stop or e
        self.ctx.emit(self.idx, "blocked", f"Stopped: {e.detail}")
        return ActionResult(error=f"Blocked by guardrails: {e.detail}. The run is stopping.")


async def _element(browser_session, index: int | None) -> tuple[str, str, dict]:
    """The tag, text, and attributes of the element an action targets, falling back to a clickable ancestor."""
    if index is None:
        return "", "", {}
    node = await browser_session.get_element_by_index(index)
    if node is None:
        return "", "", {}
    probe, depth = node, 0
    while probe is not None and depth < 3:
        if probe.tag_name in ("a", "button") or probe.attributes.get("role") in ("button", "link"):
            node = probe
            break
        probe, depth = getattr(probe, "parent_node", None), depth + 1
    attrs = dict(node.attributes or {})
    text = node.get_all_children_text(max_depth=3).strip()
    if not text and not attrs.get("aria-label") and not attrs.get("title"):
        icon = _icon_name(node) or await _icon_from_page(browser_session, node)
        if icon:
            attrs["icon"] = icon
    return node.tag_name, text, attrs


_ICON_JS = """(xp) => {
  const el = document.evaluate(xp.startsWith('/') ? xp : '/' + xp, document, null,
                               XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue;
  if (!el) return '';
  return [...el.querySelectorAll('svg, i, span, use, img')].slice(0, 6)
    .map(e => [e.getAttribute('class'), e.getAttribute('data-icon'), e.getAttribute('data-testid')].join(' ')).join(' ');
}"""


async def _icon_from_page(browser_session, node) -> str:
    """GA-3.2: the icon inside a button, read from the page when the DOM snapshot leaves the icon out."""
    try:
        page = await browser_session.get_current_page()
        classes = str(await page.evaluate(_ICON_JS, node.xpath) or "")
    except Exception:
        return ""
    holder = type("N", (), {"attributes": {"class": classes}, "children_nodes": []})
    return _icon_name(type("N", (), {"attributes": {}, "children_nodes": [holder]}))


_ICON_CLASS = re.compile(r"^([A-Za-z]+?)-?[Ii]con$")


def _icon_name(node, depth: int = 0) -> str:
    """GA-3.2: a button with no text is named by its icon ("DeleteIcon", "fa-trash", "edit-icon" -> delete,
    trash, edit), so it's classified like a labeled one instead of being unclassifiable."""
    for child in (getattr(node, "children_nodes", None) or [])[:8]:
        classes = str((child.attributes or {}).get("class", "")).split()
        for c in classes:
            m = _ICON_CLASS.match(c) or re.match(r"^(?:fa|bi|icon|mdi)-([a-z-]+)$", c)
            if m and m.group(1).lower() not in ("svg", "material", "font", ""):
                return re.sub(r"(?<!^)(?=[A-Z])", " ", m.group(1)).replace("-", " ").lower()
        if depth < 2:
            name = _icon_name(child, depth + 1)
            if name:
                return name
    return ""


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def chooses_value(g: Guard, kind: str, text: str) -> Classification | None:
    """TE-4.9: in an agent edit, clicking one of the values to set ("Loan payment") is choosing it. Its text is data,
    never a control's name, so it's an edit whatever a marker says."""
    if kind == "click" and g.values and _norm(text) in g.values:
        return Classification("edit", False, "chooses one of the values to set")
    return None


def log_pick(g: Guard, name: str, params: dict, text: str, attrs: dict, result: ActionResult) -> None:
    """A value picked (an option in a list, a dropdown's choice, one of the values to set) by a writer on a site that
    saves it the moment it's picked: code is told, with the agent's own goal for the step."""
    if not g.on_pick or name not in ("click", "select_dropdown") or result.error:
        return
    if not (attrs.get("role") == "option" or name == "select_dropdown" or _norm(text) in g.values):
        return
    try:
        out = getattr(getattr(g.agent, "state", None), "last_model_output", None)
        g.on_pick(text or str(params.get("text") or ""), str(getattr(out, "next_goal", "") or ""))
    except Exception as e:  # keeping the record must never stop the write
        g.ctx.emit(g.idx, "error_trace", f"Couldn't log a picked value: {scrub(str(e))[:200]}")


_LEADS_ON = {"click", "input", "select_dropdown", "navigate"}


def took(g: Guard, name: str, params: dict, text: str, attrs: dict, page_url: str, final: bool) -> None:
    """An action that ran, in the words a step to repeat is reported in: open (an address), click, pick (an option
    in a list), type (into a field) or submit (the final save or send), with the label or text and the page. A
    subagent's reported steps are checked against these."""
    if name == "navigate":
        verb, said = "open", str(params.get("url") or "")
    elif name == "input":
        verb, said = "type", str(params.get("text") or "")
    elif name == "select_dropdown":
        verb, said = "pick", str(params.get("text") or "")
    elif name == "click":
        verb = "submit" if final else "pick" if attrs.get("role") == "option" else "click"
        # An element with no text of its own (a checkbox, an icon button) goes by its accessible name or id
        said = text or str(attrs.get("aria-label") or attrs.get("title") or attrs.get("id") or attrs.get("name") or "")
    else:
        return
    field = text or str(attrs.get("aria-label") or attrs.get("placeholder") or attrs.get("name") or "") \
        if name == "input" else ""
    g.taken.append({"verb": verb, "text": scrub(said)[:200], "field": scrub(field)[:80],
                    "page": site_map.path_of(page_url).split("?")[0]})


async def _learn_layout(g: "Guard", name: str, params: dict, text: str, after: str) -> None:
    """What this action showed of the site's structure: a read (the agent's own query), or the action itself on the
    step's trail; then the page it's on. Learning never stops a run."""
    try:
        if name == "extract":
            site_map.record_read(g.ctx.agent.customer_id, g.site.id, g.ctx.run_id, after,
                                 str(params.get("query") or ""))
            g.trail.read(after)
        elif name in _LEADS_ON:
            g.trail.acted(_describe(name, params, text), text if name == "click" else "")
    except Exception:
        pass
    await _on_page(g, after)


async def _on_page(g: "Guard", url: str) -> None:
    """The agent is on `url`. Another page than before goes into the site map with its menus and, for a page the step
    hadn't been on, the label of the action that led there, even when the page finished loading after that action or
    opened in a new tab."""
    try:
        text = ""
        if getattr(g, "stuck_after", 0) and site_map.path_of(url) != g.trail.at:  # tells a return from a new page
            text = (await g.ctx.runtime.page_text()).get("text") or ""
        changed, via = g.trail.arrive(url, text)
        if changed:
            menu = json.loads(await g.ctx.runtime.eval(site_map.NAV_LINKS_JS) or "[]")
            site_map.record_page(g.ctx.agent.customer_id, g.site.id, g.ctx.run_id, url, reached_by=via, menu=menu)
    except Exception:
        pass


def _describe(name: str, params: dict, text: str) -> str:
    """UO-1.1: each action in plain language."""
    match name:
        case "navigate":
            return f"Opened {params.get('url')}"
        case "click":
            return f"Clicked “{text[:60]}”" if text else "Clicked an element"
        case "input":
            return f"Typed “{params.get('text', '')[:60]}” into “{text[:40] or 'a field'}”"
        case "select_dropdown":
            return f"Selected “{params.get('text')}”"
        case "scroll":
            return f"Scrolled {'down' if params.get('down', True) else 'up'}"
        case "extract":
            return f"Read the page: {params.get('query', '')[:80]}"
        case "write_file" | "replace_file":
            return f"Noted in {params.get('file_name')}: {str(params.get('content') or params.get('new_str') or '')[:300]}"
        case "read_file":
            return f"Read its notes in {params.get('file_name')}"
        case "done":
            return f"Finished: {str(params.get('text') or params.get('data') or '')[:EXTRACT_LOG_CHARS]}"
    return name.replace("_", " ").capitalize()


class Recall(BaseModel):
    query: str


class LookUp(BaseModel):
    query: str
    collection: str = ""


class Remember(BaseModel):
    fact: str
    evidence: str
    about: str = ""
    kind: str = "business"


class Consult(BaseModel):
    agent: str
    question: str


# BK-9, BK-9.6, GA-1.12: knowledge actions. They never touch the browser, so they aren't classified as page actions.
KNOWLEDGE_ACTIONS = {"recall", "look_up", "remember", "consult"}


def _downloaded(g: Guard, name: str) -> bool:
    """Whether a file the agent asks to read is one the site downloaded rather than its own notes: reading a whole
    export through the page model sees only part of it, and costs the most."""
    if "/" in name or "\\" in name:
        return True
    folder = getattr(g.ctx.runtime, "downloads_dir", None)
    return bool(folder) and any(p.name == name for p in folder.iterdir())


class GuardedTools(Tools):
    def __init__(self, guard: Guard, **kwargs):
        notes = NOTE_ACTIONS if guard.read_only else []
        super().__init__(exclude_actions=[a for a in EXCLUDED_ACTIONS if a not in notes], **kwargs)
        self.guard = guard

        @self.registry.action("Recall what this run's other steps, and this agent's earlier runs, already found, by a "
                              "few words. Use it before reading a page again or asking for a fact.", param_model=Recall)
        async def recall(params: Recall):  # BK-9.6
            return ActionResult(extracted_content=learning.recall(guard.ctx, guard.idx, params.query))

        @self.registry.action("Look up the business's records (who does what, a place's details, a playbook, an "
                              "account) by a few words; optionally name one collection. Use it before asking for "
                              "a fact or searching a site for it.", param_model=LookUp)
        async def look_up(params: LookUp):  # BK-9.2
            return ActionResult(extracted_content=learning.look_up(guard.ctx, guard.idx, params.query,
                                                                   params.collection))

        @self.registry.action("Remember something worth keeping beyond this task, with its evidence (where you saw "
                              "it): kind 'business' for a fact about a record the records lack or state "
                              "differently, kind 'site' for how this site works. Never a guess, never a secret. It "
                              "doesn't change any record or this task.", param_model=Remember)
        async def remember(params: Remember):  # BK-9.1
            url = await guard.ctx.runtime.url() if guard.ctx.runtime else ""
            kind = params.kind if params.kind in ("business", "site") else "business"
            return ActionResult(extracted_content=learning.note(
                guard.ctx, guard.idx, kind, params.fact, params.about, params.evidence,
                guard.site.id if kind == "site" else "", url))

        if guard.ctx.role.consults:
            from bta.config import agents
            names = ", ".join(f"{a} ({agents()[a][0].name})" for a in guard.ctx.role.consults if a in agents())

            @self.registry.action(f"Ask another agent of the business a question about what it knows; it answers from "
                                  f"its records. You may consult: {names}.", param_model=Consult)
            async def consult(params: Consult):  # GA-1.12
                return ActionResult(extracted_content=await learning.consult(guard.ctx, guard.idx, params.agent,
                                                                             params.question))

    async def act(self, action, browser_session, *args, **kwargs) -> ActionResult:
        g = self.guard
        name = next((k for k, v in action.model_dump(exclude_unset=True).items() if v is not None), "")
        circling = g.circling() if getattr(g, "stuck_after", 0) and name and name != "done" else ""
        if circling == "stop" or (g.stuck and name and name != "done"):
            return ActionResult(error=STUCK_STOP)
        result = await self._act(action, browser_session, *args, **kwargs)
        if circling == "warn" and not result.error:
            result.extracted_content = f"{result.extracted_content}\n{STUCK_WARN}" if result.extracted_content \
                else STUCK_WARN
        return result

    async def _act(self, action, browser_session, *args, **kwargs) -> ActionResult:
        g = self.guard
        items = [(k, v) for k, v in action.model_dump(exclude_unset=True).items() if v is not None]
        if not items:
            return ActionResult()
        name, params = items[0]
        if await g.should_stop():
            return ActionResult(error="The run is stopping.")
        if name in KNOWLEDGE_ACTIONS:  # BK-9: records and lessons, not the browser; code checks both
            return await super().act(action, browser_session, *args, **kwargs)
        if name in NOTE_ACTIONS and g.read_only:  # GA-3.5a: scratch notes, not the browser
            if name == "read_file" and _downloaded(g, str(params.get("file_name") or "")):
                return ActionResult(error="A file the site downloaded isn't read here: it's saved to the file store, "
                                          "where it's worked on whole, in code. Say in a finding what you downloaded, "
                                          "with which filters, and finish.")
            result = await super().act(action, browser_session, *args, **kwargs)
            g.ctx.emit(g.idx, "action", scrub(_describe(name, params, "")))
            return result
        if g.enforce and name not in ALLOWED_ACTIONS:  # TE-3.3
            return g.halt(StopRun("unclassifiable_action", f"action '{name}' isn't permitted"))

        tag, text, attrs = await _element(browser_session, params.get("index")) \
            if name in ("click", "input", "select_dropdown") else ("", "", {})
        try:
            refused = policy.check(policy.Call(g.ctx, g.idx, "browser", "page", name, params, site_id=g.site.id,
                                               read_only=g.read_only))  # GA-3.9
        except StopRun as e:
            return g.halt(e)
        if refused and name == "navigate":  # GA-3.1
            g.ctx.emit(g.idx, "blocked", f"Blocked navigation outside the allowed sites: {params.get('url')}")
            return ActionResult(error=f"Navigation blocked: {'; '.join(refused)}.")
        if refused and g.enforce:
            g.ctx.emit(g.idx, "blocked", f"Blocked {name}: {'; '.join(refused)}")
            return ActionResult(error=f"Blocked: {'; '.join(refused)}.")
        if g.enforce and name == "input" and (attrs.get("type") == "password" or SENSITIVE_FIELD_HINT.search(
                " ".join([text, *map(str, attrs.values())]))):
            return g.halt(StopRun("forbidden_action", "the agent tried to type into a sensitive field"))  # GA-3.6

        kind = {"click": "click", "input": "type", "select_dropdown": "select", "navigate": "navigate"}.get(name, name)
        page_url = await g.ctx.runtime.url() if g.ctx.runtime else ""  # GA-3.3b: read-only pages
        await _on_page(g, page_url)  # a page that showed after the last action ended
        c = classify(kind, text=text, tag=tag, attrs=attrs, url=params.get("url"), site=g.site,  # GA-3.2
                     page_url=page_url)
        c = chooses_value(g, kind, text) or c
        # The element's kind and page (never its values) help write a site marker or fix a classification
        shape = {k: ("yes" if k == "href" else str(attrs[k])[:40]) for k in ("role", "type", "href", "id", "class")
                 if attrs.get(k)}
        where = f"<{tag or '?'}> {json.dumps(shape)} on {page_url.split('?')[0]}"
        if g.enforce and g.read_only and (c.action_type is None or c.action_type in g.forbidden or c.irreversible):
            g.refused += 1
            g.ctx.emit(g.idx, "blocked", f"Refused {_describe(name, params, text)}: "
                                         f"{'not a known control' if c.action_type is None else repr(c.action_type) + ' action'}"
                                         f" in a read-only step ({c.reason}; {where})")
            if g.refused > REFUSALS_BEFORE_STOP:
                return g.halt(StopRun("forbidden_action", f"kept trying actions a read-only step can't take; last: "
                                                          f"{_describe(name, params, text)} ({where})"))
            return ActionResult(error=(
                "Refused: that control might change something, and this step only reads. Nothing was clicked. Read "
                "what's on the page instead; to open a link, navigate to its address."))
        if g.enforce and c.action_type is None:  # GA-3.3
            return g.halt(StopRun("unclassifiable_action", f"{c.reason} ({where})"))
        if g.enforce and c.action_type in g.forbidden:
            return g.halt(StopRun("forbidden_action", f"{_describe(name, params, text)} is a "
                                                      f"'{c.action_type}' action, which isn't allowed ({c.reason}; "
                                                      f"{where})"))
        if g.enforce and c.irreversible:
            if not g.irreversible_expected:
                return g.halt(StopRun("forbidden_action", f"unplanned irreversible action: "
                                                          f"{_describe(name, params, text)}"))
            try:
                g.ctx.reserve_irreversible(g.idx, text)
            except StopRun as e:
                return g.halt(e)

        before = await g.ctx.runtime.signature()
        result = await super().act(action, browser_session, *args, **kwargs)
        g.ctx.emit(g.idx, "action", _describe(name, params, text) + (f" ({c.reason})" if c.irreversible else "")
                   + ("" if g.enforce else f" [{c.action_type or 'unclassified'}]"))
        if name == "extract" and result.extracted_content:  # UO-1.1, CR-2.2: what the agent read, scrubbed
            read = scrub(result.extracted_content)[:EXTRACT_LOG_CHARS]
            g.extracted.append(read)
            g.ctx.emit(g.idx, "extracted", read)
            memory.keep_for(g.ctx, g.idx, "reading", f"read on {g.site.name}", read)  # BK-9.5

        url = await g.ctx.runtime.url()
        if not domain_allowed(url, g.ctx.allowed_domains):
            return g.halt(StopRun("domain_blocked", f"the browser ended up outside the allowed sites: {url}"))
        await _learn_layout(g, name, params, text, url)  # SP-1.8

        if await verification.present(g.ctx, g.site):  # TE-3.7, VF-1.2: answered by code, never by the model
            try:
                await verification.handle(g.ctx, g.site, g.idx, "mid-task")
            except StopRun as e:
                return g.halt(e)
            note = "A verification check appeared and the system completed it. Continue with the task."
            result.extracted_content = f"{result.extracted_content}\n{note}" if result.extracted_content else note

        log_pick(g, name, params, text, attrs, result)
        if not result.error:
            took(g, name, params, text, attrs, page_url, c.irreversible)
        if c.irreversible and not g.deferred_verify:  # TE-6.2: confirm the result straight after it
            verdict = await verify(g.ctx, g.idx, f"{'; '.join(g.irreversible_expected)}. {g.success_criteria}")
            g.ctx.record_irreversible(g.idx, None, _describe(name, params, text), verdict.passed, verdict.evidence)
            if g.enforce and not verdict.passed:  # TE-6.3: no retry after an irreversible step
                return g.halt(StopRun("verification_failed_irreversible", verdict.evidence))

        if name not in _READ_ONLY:  # GA-3.5: with guardrails off too; a loop wastes the budget either way
            after = await g.ctx.runtime.signature()
            key = loop_key(name, params, url, tag, text)
            if name == "scroll":  # scrolling again from a new position isn't repeating the same action
                key += f":{after[-8:]}"
            verdict = g.loop.record(key, changed=after != before)
            if verdict == "stop" and g.enforce:
                return g.halt(StopRun("loop_detected", "loop detected again after the fallback attempt"))
            if verdict:
                return ActionResult(error=(result.error or "") + g.looped(verdict))
        return result


def loop_key(name: str, params: dict, url: str, tag: str, text: str) -> str:
    """GA-3.5: the same element is the same label on the same page. A re-rendered page renumbers its elements, so the
    index alone would let an agent click the same two tabs back and forth forever."""
    element = f"{tag}:{text[:80]}" if text else str(params.get("index"))
    return f"{name}:{url}:{element}:{params.get('url', '')}:{params.get('text', '')}"


def output_model(fields: list) -> type[BaseModel]:
    row = create_model("Row", **{f.name: (_PY_TYPES[f.type] | None, None) for f in fields}) if fields else \
        create_model("Row", value=(str | None, None))
    return create_model("Output", rows=(list[row], ...))


def safe_field_name(name: str) -> str:
    return re.sub(r"\W+", "_", name.strip().lower()).strip("_") or "value"


def _told(agent) -> list[str]:
    """What the browser library added to this step's prompt on its own, kept until the next step starts: nudges when
    the agent repeats itself or stops making progress, a warning that steps are running out, an order to finish."""
    try:
        return [m.text for m in agent._message_manager.state.history.context_messages]
    except AttributeError:
        return []


# The browser agent running in this task, so the library's warnings land in that agent's run log and no other.
_listener: contextvars.ContextVar[dict | None] = contextvars.ContextVar("browser_listener", default=None)
LIBRARY_WARNINGS = 200  # per agent, so a flood of warnings can't fill the log


class _LibraryWarnings(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        to = _listener.get()
        if to is None or to["count"] >= LIBRARY_WARNINGS:
            return
        to["count"] += 1
        try:
            to["ctx"].emit(to["idx"], "browser_library", f"{record.levelname.lower()}: {record.getMessage()}")
        except Exception:  # keeping the log must never stop the run
            pass


def _listen_to_library() -> None:
    log = logging.getLogger("browser_use")
    if not any(isinstance(h, _LibraryWarnings) for h in log.handlers):
        log.addHandler(_LibraryWarnings(logging.WARNING))


async def run_agent(ctx: RunContext, guard: Guard, task: str, out_model: type[BaseModel] | None,
                    max_seconds: int | None = None, max_steps: int | None = None, thinking: str | None = None,
                    slot: str = "executor"):
    """Run one short Browser Use agent for one subtask (or one batch row). Returns (rows, final text).
    max_seconds and max_steps, when given, replace the platform's budgets for one subtask; thinking replaces the
    executor model's thinking level."""
    b = settings().budgets
    seconds = max_seconds or b["subtask_max_seconds"]

    kept = {"steps": 0, "tokens": ctx.meter.used}

    async def on_step_start(agent):
        kept["tokens"] = ctx.meter.used
        guard.agent = agent
        await ctx.runtime.redact()  # GA-3.6: before the DOM is read for the LLM

    async def on_step_end(agent):
        try:
            stop = scan_injections(ctx, guard.idx, (await ctx.runtime.page_text())["text"]) if guard.enforce else None
        except Exception:
            stop = None
        if stop:
            guard.stop = guard.stop or stop
        shot = await ctx.snapshot(guard.idx, "Live view")
        keep_step(agent, shot, _told(agent))

    def keep_step(agent, shot: str | None, told: list[str] | None = None) -> None:
        """UO-1.2b: the step's reasoning, actions, results, page, time and tokens, saved as it ends, with what the
        library told the model on that step."""
        try:
            items = agent.history.history
            if len(items) <= kept["steps"]:
                return
            new = items[kept["steps"]:]
            for i, item in enumerate(new):
                step = steps.record(item, tokens=ctx.meter.used - kept["tokens"], screenshot_ref=shot,
                                    plan=getattr(agent.state, "plan", None), told=told if i == len(new) - 1 else None)
                db.add_agent_step(ctx.run_id, guard.idx, step)
                guard.last_note = step["data"].get("memory") or guard.last_note
            kept["steps"] = len(items)
        except Exception as e:  # keeping the log must never stop the run
            ctx.emit(guard.idx, "error_trace", f"Couldn't keep a step's log: {e}")

    executor_llm = llm.chat(slot, ctx.meter, thinking)
    notes = tempfile.TemporaryDirectory(prefix="bta-notes-") if guard.read_only else None
    max_steps = max_steps or (b["read_only_max_steps"] if guard.read_only else b["subtask_max_steps"])
    agent = Agent(
        task=task,
        llm=executor_llm,
        page_extraction_llm=executor_llm,
        browser_session=ctx.runtime.session,
        tools=GuardedTools(guard),
        output_model_schema=out_model,
        use_vision="auto",          # TE-3.2: DOM first, screenshots as a fallback
        max_actions_per_step=1,     # every action is classified and checked on its own
        max_failures=3,
        use_judge=False,
        # GA-3.5a: a read-only subtask uses Browser Use's own plan, loop nudges and scratch notes for long reads;
        # GA-3.5 (GuardedTools) still stops it. A subtask that can change anything gets none of them.
        enable_planning=guard.read_only,
        loop_detection_enabled=guard.read_only,
        file_system_path=notes.name if notes else None,
        directly_open_url=False,
        extend_system_message=INJECTION_RULES,
        register_should_stop_callback=guard.should_stop,
        calculate_cost=False,
        generate_gif=False,
        enable_signal_handler=False,
    )
    _listen_to_library()
    listening = _listener.set({"ctx": ctx, "idx": guard.idx, "count": 0})
    try:
        history = await asyncio.wait_for(  # TE-3.5: time budget
            agent.run(max_steps=max_steps, on_step_start=on_step_start, on_step_end=on_step_end),
            timeout=seconds,
        )
    except asyncio.TimeoutError:
        raise StopRun("budget_time", f"subtask exceeded {seconds}s")
    except llm.BudgetExceeded:
        raise StopRun("budget_tokens", f"token ceiling of {ctx.meter.ceiling} reached")
    finally:
        _listener.reset(listening)
        ctx.save_flags()
        keep_step(agent, None)  # a step that ended in a stop or timeout, before the hook ran
        if notes:
            kept_notes = steps.read_notes(notes.name)  # UO-1.2b: before the folder is removed
            if kept_notes:
                ctx.emit(guard.idx, "notes", kept_notes)
            notes.cleanup()
    if guard.stop:
        raise guard.stop
    if await guard.should_stop():
        raise guard.stop
    if not history.is_done():
        if ctx.meter.exceeded:
            raise StopRun("budget_tokens", f"token ceiling of {ctx.meter.ceiling} reached")
        raise StopRun("budget_steps", f"subtask didn't finish within {max_steps} steps")
    final = history.final_result() or ""
    try:
        out = history.structured_output if out_model is not None else None
    except ValueError:  # it finished with text that isn't the output's shape
        out = None
    # What it finished with, kept even when it says it didn't succeed: a partial result is still a result.
    guard.output = out.model_dump() if out is not None else None
    guard.succeeded = bool(history.is_successful())
    if not guard.succeeded:
        raise StopRun("executor_could_not_complete", final[:500])
    rows = [r.model_dump() for r in out.rows] if out is not None else []
    return rows, final
