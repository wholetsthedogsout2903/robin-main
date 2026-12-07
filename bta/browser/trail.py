"""The way one browser step went: each page it reached, the page it came from, and the actions there that led on.
Kept by code from the actions themselves, so a step's route doesn't depend on what the model says it did."""

import hashlib
import re

from bta.browser import site_map
from bta.safety.sensitive import scrub

ROUTE_CHARS = 1500


class Trail:
    def __init__(self):
        self.at = ""                                    # the page the agent is on (its address's shape)
        self.first = ""
        self.actions: dict[str, list[list[str]]] = {}   # page -> [[description, label, page it led to or ""]]
        self.came_from: dict[str, tuple[str, int]] = {}  # page -> (page before, index of the action that led here)
        self.pending: tuple[str, int] | None = None     # the last action, while the page it leads to hasn't shown
        self.last_read = ""
        self.moves: list[tuple[str, bool]] = []         # each page change: the page, and whether it had seen it
        self.seen: set[str] = set()                     # what each page showed (or its full address), as seen

    def acted(self, description: str, label: str = "") -> None:
        """An action that may lead to another page (a click, typing, a choice, opening an address)."""
        if not self.at:
            return
        acts = self.actions.setdefault(self.at, [])
        acts.append([scrub(description), label, ""])
        self.pending = (self.at, len(acts) - 1)

    def read(self, url: str) -> None:
        self.last_read = site_map.path_of(url) or self.last_read

    def arrive(self, url: str, text: str = "") -> tuple[bool, str]:
        """The agent is on `url`, showing `text`. Returns whether that's another page than before, and, for a page it
        hadn't been on, the label of the action that led there. A page that finished loading after its action, or
        opened in a new tab, still gets that action: it's the last one taken before the page showed."""
        page = site_map.path_of(url)
        if not page or page == self.at:
            return False, ""
        before, self.at = self.at, page
        pending, self.pending = self.pending, None
        # Seen before means the same content again: another item of a list is new even at the same kind of address,
        # and the same page at a fresh address (a new session code) isn't. Without its text, the full address.
        key = hashlib.sha1(" ".join(text.split()).encode()).hexdigest() if text.strip() else url.split("#")[0]
        if before:
            self.moves.append((page, key in self.seen))
        self.seen.add(key)
        if not before:
            self.first = page
            return True, ""
        if page == self.first or page in self.came_from:  # back on a page it had been on, such as another tab
            return True, ""
        if pending is None:
            self.came_from[page] = (before, -1)
            return True, ""
        parent, i = pending
        self.actions[parent][i][2] = page
        self.came_from[page] = (parent, i)
        return True, self.actions[parent][i][1]

    def circling(self, n: int) -> bool:
        """Whether the last n page changes all showed pages it had already seen: going around the same pages without
        reaching anything new. Working through a list (back to the list, on to a new item) isn't."""
        return n > 0 and len(self.moves) >= n and all(been for _, been in self.moves[-n:])

    def circled(self, n: int) -> list[str]:
        """The pages of the last n page changes, each once."""
        return list(dict.fromkeys(_short(p) for p, _ in self.moves[-n:]))

    def route(self, evidence: list[str] | None = None) -> str:
        """The actions that led from the first page to the page the findings cite (or the last page read), leaving
        out actions that led somewhere else."""
        target = ""
        for e in evidence or []:
            for url in re.findall(r"https?://\S+", e):
                page = site_map.path_of(url.rstrip(").,;"))
                if page == self.first or page in self.came_from:
                    target = page
                    break
            if target:
                break
        target = target or self.last_read or self.at
        hops, page, seen = [], target, set()
        while page in self.came_from and page not in seen:
            seen.add(page)
            parent, i = self.came_from[page]
            acts = self.actions.get(parent, [])[: i + 1] if i >= 0 else []
            hops.append((parent, [a[0] for a in acts if a[2] in ("", page)]))
            page = parent
        hops.reverse()
        text = " → ".join(f"{_short(p)}: {'; '.join(a) or 'went on'}" for p, a in hops)
        text = f"{text} → {_short(target)}" if hops else _short(target)
        return text[:ROUTE_CHARS]


def _short(page: str) -> str:
    return page.split("?")[0]
