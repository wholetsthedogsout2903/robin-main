"""Lessons: what runs learned about how the business works, kept for every later run.

A lesson is what a learner found (how each kind of item is labeled, filled in or handled, with how strong it is and
its evidence), a fact a coordinator kept at its finish, what a step agent noted while working, or the requester's
answer to a run's question (kept when it's given, so the same thing isn't asked again). It's written here
directly when the run ends, whatever the run's outcome: learning that ends with the run isn't learning. Nothing maps
it onto a record's fields first, so nothing learned is dropped for not fitting one.

Later runs see the lessons that match their task, found by words, and the ones that share a distinctive word (a
name, a code) with what the run has found so far, as data, never instructions. The requester's answers come first:
their word outranks a pattern. A lesson that says
nearly all of what an earlier one says replaces it, so the newest wording stands and the old one stays in history.
Text is scrubbed and a secret is never kept. Nothing here names an industry's concepts.
"""

import re
from collections import Counter

from bta import db
from bta.safety.sensitive import find_secrets, scrub

REQUESTER = "the requester's answer"   # the source of a lesson that is the requester's own answer
TEXT_CHARS = 1200
EVIDENCE_CHARS = 600
_STOP = {"the", "a", "an", "of", "for", "to", "in", "on", "at", "and", "or", "is", "are", "who", "what", "which",
         "with", "my", "our", "their", "its", "this", "that", "any", "all", "do", "does", "we", "i", "from", "by",
         "be", "it", "as", "was", "where", "how", "when", "always", "never", "under", "into"}


class LessonError(Exception):
    pass


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9%]+", str(text).lower()) if len(w) > 2 and w not in _STOP}


def restates(new: str, old: str, share: float = 0.8) -> bool:
    """Whether `new` says nearly all of what `old` says (nearly all of old's words are in it)."""
    o = _words(old)
    return bool(o) and len(o & _words(new)) >= share * len(o)


def keep(customer_id: str, run_id: str | None, source: str, lesson: str, evidence: str) -> str:
    """One lesson, or LessonError saying why not. The same lesson kept again returns the earlier one; a lesson that
    restates an earlier one replaces it."""
    if find_secrets(f"{lesson} {evidence}"):
        raise LessonError("a lesson never holds a password, token, card or ID number")
    lesson, evidence, source = (scrub(str(x or "")).strip() for x in (lesson, evidence, source))
    if not lesson:
        raise LessonError("say what was learned")
    if not evidence:
        raise LessonError("say where it was seen (the page, the file, the rows)")
    lesson, evidence = lesson[:TEXT_CHARS], evidence[:EVIDENCE_CHARS]
    current = active(customer_id)
    for r in current:
        if r["lesson"].strip().lower() == lesson.lower():
            return r["id"]
    lid = db.new_id()
    db.execute("INSERT INTO lessons (id, customer_id, run_id, source, lesson, evidence, created_at) "
               "VALUES (?, ?, ?, ?, ?, ?, ?)", lid, customer_id, run_id, source[:200], lesson, evidence, db.now())
    for r in current:
        if restates(lesson, r["lesson"]):
            db.execute("UPDATE lessons SET replaced_by = ?, replaced_at = ? WHERE id = ?", lid, db.now(), r["id"])
    return lid


def active(customer_id: str) -> list[dict]:
    return db.query("SELECT * FROM lessons WHERE customer_id = ? AND replaced_by IS NULL ORDER BY created_at DESC",
                    customer_id)


def of_run(run_id: str) -> list[dict]:
    return db.query("SELECT * FROM lessons WHERE run_id = ? ORDER BY created_at", run_id)


def _first(r: dict) -> bool:
    return r["source"] != REQUESTER


def recall(customer_id: str, text: str, limit: int = 30) -> list[dict]:
    """The lessons that best match `text`, by words in common: the requester's answers first, then the most words in
    common, the newest first among equals."""
    want = _words(text)
    scored = [(len(want & _words(r["lesson"] + " " + r["source"])), i, r) for i, r in enumerate(active(customer_id))]
    return [r for n, _, r in sorted((x for x in scored if x[0]), key=lambda x: (_first(x[2]), -x[0], x[1]))[:limit]]


def recall_found(customer_id: str, text: str, skip: set[str] | None = None, limit: int = 15,
                 rare: float = 0.1) -> list[dict]:
    """The lessons that share a distinctive word with `text` (what a run has found so far): a word at most a tenth of
    the lessons use, such as a name or a code, never a number alone. So a lesson about an item comes up when the item
    does, whatever the task's words were. The requester's answers first."""
    rows = active(customer_id)
    df = Counter(w for r in rows for w in _words(r["lesson"]))
    cap = max(2, int(rare * len(rows)))
    want = {w for w in _words(text) if not w.isdigit() and 0 < df[w] <= cap}
    scored = [(len(want & _words(r["lesson"])), i, r) for i, r in enumerate(rows) if r["id"] not in (skip or set())]
    return [r for n, _, r in sorted((x for x in scored if x[0]), key=lambda x: (_first(x[2]), -x[0], x[1]))[:limit]]


def as_text(found: list[dict]) -> str:
    if not found:
        return "none yet"
    return "\n".join(f"- {r['lesson']} ("
                     + ("the requester's own answer" if r["source"] == REQUESTER else f"seen: {r['evidence'][:200]}")
                     + f"; run {r['run_id'] or 'none'})" for r in found)
