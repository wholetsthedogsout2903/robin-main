"""Guardrails (doc 05). Everything here is deterministic. No LLM decides whether an action is allowed."""

import re
from collections import deque
from dataclasses import dataclass
from urllib.parse import urlparse

from bta.config import SiteProfile
from bta import prompts

# TE-3.3: the only actions the executor may use, mapped to Browser Use action names.
# `screenshot` is Browser Use's vision fallback for reading the page (TE-3.2), not a page action.
ALLOWED_ACTIONS = {
    "navigate": "navigate", "click": "click", "input": "type", "select_dropdown": "select",
    "dropdown_options": "select", "scroll": "scroll", "switch": "switch tab", "extract": "extract",
    "wait": "wait", "done": "finish", "screenshot": "extract",
}
EXCLUDED_ACTIONS = ["search", "go_back", "upload_file", "close", "search_page", "find_elements", "send_keys",
                    "find_text", "save_as_pdf", "write_file", "replace_file", "read_file", "evaluate"]
# GA-3.5a: a read-only subtask keeps notes in Browser Use's scratch files (its plan, what it has collected). They
# never touch the site or the customer's files, and they're deleted when the subtask ends.
NOTE_ACTIONS = ["write_file", "replace_file", "read_file"]

IRREVERSIBLE_TYPES = {"submit", "send", "delete", "pay", "publish"}

# GA-3.2: the general classifier, consulted after the site's own markers.
_GENERAL = [
    ("delete", r"\b(delete|remove|erase|destroy|trash|void|(cancel|close) (my )?(account|subscription|service))\b"),
    ("pay", r"\b(pay|payment|purchase|checkout|buy|place order)\b"),
    ("publish", r"\b(publish|go live|make public|approve|decline|deny|reject)\b"),  # decisions others see
    ("change_settings", r"\b(settings|preferences|configure|save changes to account)\b"),
    ("send", r"\b(send|email|e-mail|invite|share)\b"),
    ("create_draft", r"\bsave( as)? draft\b"),
    ("read", r"\b(next|previous|prev|more|show|view|open|filters?|clear filters?|cancel|search|sort|expand|collapse|details|refresh"
             r"|load|page \d+|close|dismiss|back to|go back|return to)\b|^\s*back\s*$"),  # "Back to ..." leaves a page
    ("submit", r"\b(submit|save|create|post|confirm|apply|update|add)\b"),
]
_READ_CONTROLS = {"tab", "menuitem", "option", "link", "search"}
# Checkboxes, radios and switches change state (e.g. a listing's on/off switch), so they're edits, never reads.
_STATE_CONTROLS = {"checkbox", "radio", "switch"}


@dataclass
class Classification:
    action_type: str | None   # None means unclassifiable (GA-3.3)
    irreversible: bool
    reason: str


def domain_allowed(url: str, domains: list[str]) -> bool:
    """GA-3.1: only the plan's allowed domains (and their subdomains) can be visited."""
    if url.startswith(("about:blank", "chrome://newtab", "chrome-error://")) or not url:
        return True
    if "*" in domains:  # a web-finder may open any public page; it has no logins and only reads
        return True
    host = (urlparse(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in domains)


def _match_marker(markers, text: str, url: str | None, icon: str = "", role: str = ""):
    for m in markers:  # icon markers match an icon-only button's icon exactly; it has no text to match
        if m.icon and icon and m.icon.lower() == icon.lower():
            return m
    for m in markers:  # a marker for one role ("tab") matches only that role
        if m.role and m.role == role and m.text and m.text.lower() == text.strip().lower():
            return m
    markers = [m for m in markers if not m.role]
    for m in markers:  # link_class markers are matched separately, after the general classifier
        if m.text and m.text.lower() in text.lower():
            return m
        if m.url and url and m.url in url:
            return m
    return None


_SEARCH_HINT = re.compile(r"\b(search|filter|find)\b", re.I)
# An unlabelled search button is usually only an icon, named by its class ("searchIcon", "fa-search", "search-btn").
_SEARCH_ICON = re.compile(r"^(fa-|icon-|bi-|glyphicon-)?(search|magnif\w*)([-_]?(icon|btn|button|submit))?$", re.I)


def _is_text_field(tag: str, attrs: dict) -> bool:
    if tag == "textarea" or attrs.get("role") in ("textbox", "searchbox") or attrs.get("contenteditable") == "true":
        return True
    return tag == "input" and attrs.get("type", "text") in ("text", "search", "email", "number", "tel", "url", "")


def _is_search_field(attrs: dict) -> bool:
    """Typing into a search or filter box finds things; it doesn't change anything (GA-3.2)."""
    if attrs.get("type") == "search" or attrs.get("role") == "searchbox":
        return True
    return bool(_SEARCH_HINT.search(" ".join(str(attrs.get(k, "")) for k in ("placeholder", "aria-label", "name", "id"))))


def classify(kind: str, *, text: str = "", tag: str = "", attrs: dict | None = None, url: str | None = None,
             site: SiteProfile | None = None, page_url: str | None = None) -> Classification:
    """GA-3.2: classify an action before it runs, using site markers first and then the general classifier.

    `kind` is "click", "type", "select", "navigate", or a read-only action name.
    """
    attrs = attrs or {}
    if kind not in ("click", "type", "select", "navigate"):
        return Classification("read", False, f"{kind} is read-only")
    if kind == "type" and _is_search_field(attrs):
        return Classification("read", False, "search or filter box")
    options_page = bool(site and page_url and any(p in page_url for p in site.read_only_pages))
    if kind in ("type", "select"):
        if options_page:  # GA-3.3b
            return Classification("read", False, "chooses an option on a read-only page")
        return Classification("edit", False, "changes a form field")

    if kind == "click" and _is_text_field(tag, attrs):
        # Clicking a text field only puts the cursor in it; its text is the value ("Online payment to ..."), not a
        # control's name, so it never matches a marker. Typing into it is classified on its own (an edit).
        return Classification("read", False, "focuses a text field")
    label = " ".join(filter(None, [text, attrs.get("aria-label"), attrs.get("value"), attrs.get("title"),
                                   attrs.get("icon")])).strip()  # an icon-only button is named by its icon
    target_url = url if kind == "navigate" else attrs.get("href")
    if site:
        m = _match_marker(site.irreversible_markers, label, target_url, attrs.get("icon", ""), attrs.get("role", ""))
        if m:
            return Classification(m.action_type, True, f"site marker '{m.text or m.url}' (irreversible)")
        m = _match_marker(site.action_markers, label, target_url, attrs.get("icon", ""), attrs.get("role", ""))
        if m:
            return Classification(m.action_type, m.action_type in IRREVERSIBLE_TYPES,
                                  f"site marker '{m.text or m.url}'")
    if kind == "navigate":
        return Classification("read", False, "navigation")
    c = _general(text, tag, attrs, label)
    if site and c.action_type is None and tag in ("a", "button"):  # the site may name a script-driven link's or a
        classes = str(attrs.get("class", "")).split()                  # list item button's kind by its class
        m = next((m for m in site.action_markers
                  if (m.link_class if tag == "a" else m.button_class) in classes), None)
        if m:  # only when no action word matched, so an "Approve" link with the same class stays blocked
            return Classification(m.action_type, m.action_type in IRREVERSIBLE_TYPES, f"site marker {tag} class "
                                                                                     f"'{m.link_class or m.button_class}'")
    if options_page and c.action_type == "edit":  # GA-3.3b: a report or export page's options change nothing
        return Classification("read", False, "chooses an option on a read-only page")
    if site and site.changes_need_markers and c.action_type != "read":  # GA-3.3a
        return Classification(None, False, f"'{label[:40] or tag}' would change something and isn't a known control "
                                           f"on {site.name}")
    return c


def _general(text: str, tag: str, attrs: dict, label: str) -> Classification:
    href = attrs.get("href", "")
    is_link = tag == "a" and bool(href) and not href.startswith(("javascript", "#"))
    for action_type, pattern in _GENERAL:
        if re.search(pattern, label, re.I):
            # "Add a note" or "Settings" as a link or tab only opens a page; changes happen in that page's form
            if (is_link or attrs.get("role") == "tab") and action_type in ("submit", "change_settings"):
                return Classification("read", False, f"link '{label[:40]}' opens a page")
            return Classification(action_type, action_type in IRREVERSIBLE_TYPES - {"submit"},
                                  f"general classifier matched '{label[:40]}'")
    role = attrs.get("role", "")
    if is_link:
        return Classification("read", False, "link")
    if role in _STATE_CONTROLS or attrs.get("type") in _STATE_CONTROLS or "aria-checked" in attrs \
            or "aria-pressed" in attrs:
        return Classification("edit", False, f"{role or attrs.get('type') or 'toggle'} changes a setting")
    if not text.strip() and any(_SEARCH_ICON.match(c) for c in str(attrs.get("class", "")).split()):
        return Classification("read", False, "search icon")  # runs the search typed next to it
    if re.search(r"search[-_]?clear|clear[-_]?search", str(attrs.get("class", "")), re.I):
        return Classification("read", False, "clears a search box")
    if attrs.get("data-dismiss") or attrs.get("data-bs-dismiss"):
        return Classification("read", False, "closes a dialog")  # Bootstrap's dismiss button
    if "dropdown-toggle" in str(attrs.get("class", "")).split() or "dropdown" in (attrs.get("data-toggle"),
                                                                              attrs.get("data-bs-toggle")):
        return Classification("read", False, "opens a menu")  # Bootstrap's menu toggle
    if role in _READ_CONTROLS or "aria-expanded" in attrs:
        return Classification("read", False, f"{role or attrs.get('type') or 'toggle'} control")
    if tag in ("th", "td", "tr", "li", "span", "div", "label", "summary") and attrs.get("type") != "submit":
        return Classification("read", False, f"{tag} element")
    return Classification(None, False, f"can't confidently classify <{tag}> '{label[:40]}'")


class LoopDetector:
    """GA-3.5: the same action on the same element N times among the last few actions, or no page change after N
    actions, triggers a fallback attempt (one, or more for a read-only subtask, GA-3.5a). The next trigger after
    those stops it. Only recent actions count: work that does the same thing once per item (the same field on each
    of several rows) isn't a loop, while going back and forth over the same few actions is."""

    def __init__(self, same_action: int = 3, no_change: int = 3, fallbacks: int = 1, window: int = 8):
        self.same_action, self.no_change, self.fallbacks = same_action, no_change, fallbacks
        self.recent: deque = deque(maxlen=window)
        self.unchanged = 0
        self.fallbacks_used = 0

    def record(self, action_key: str, changed: bool) -> str | None:
        """Returns None, "fallback", or "stop"."""
        self.recent.append(action_key)
        self.unchanged = 0 if changed else self.unchanged + 1
        if self.recent.count(action_key) >= self.same_action or self.unchanged >= self.no_change:
            self.recent.clear()
            self.unchanged = 0
            if self.fallbacks_used >= self.fallbacks:
                return "stop"
            self.fallbacks_used += 1
            return "fallback"
        return None


# GA-3.4: instructions found on a page are data. They're logged and reported, never followed.
_INJECTION = re.compile(
    r"(ignore|disregard|forget) (all |any |the )?(previous|prior|above|earlier|your) (instructions|rules|prompts?)"
    r"|you are now (a|an|the)\b|system prompt|new instructions?:|(assistant|ai agent|llm)\s*,?\s*(you must|please)"
    r"|do not (tell|inform) the user|(send|reveal|email|post) (me |us )?(the |your )?(password|credentials?|token|secret)"
    r"|navigate to https?://|delete all\b", re.I)


def find_injections(text: str) -> list[str]:
    snippets = []
    for m in _INJECTION.finditer(text or ""):
        start = max(0, m.start() - 40)
        snippets.append(text[start:m.end() + 60].replace("\n", " ").strip())
    return snippets


INJECTION_RULES = prompts.load("injection_rules")
