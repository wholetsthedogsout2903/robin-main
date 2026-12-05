"""The two verbs every agent has for knowledge while it works (BK-9): look records up (BK-9.2) and note what it
learned for the knowledge inbox (BK-9.1). Code checks both: a lookup reads only the collections the agent's role may
read, and each record read is kept on the run with its version; a note never changes a record."""

from bta.engine.run_context import RunContext
from bta.knowledge import inbox
from bta.safety import policy
from bta.safety.sensitive import scrub


def look_up(ctx: RunContext, idx: int | None, query: str, collection: str = "") -> str:
    """BK-9.2: the matching records as text for the model, or why the lookup was refused."""
    refused = policy.check(policy.Call(ctx, idx, "", "lookup", "look_up", {"query": query, "collection": collection}))
    if refused:  # GA-3.9
        ctx.emit(idx, "lookup", f"Lookup refused: {'; '.join(refused)}")
        return f"Your lookup was refused: {'; '.join(refused)}"
    try:
        found = inbox.look_up(ctx.agent.customer_id, ctx.role, query, collection)
    except inbox.InboxError as e:
        ctx.emit(idx, "lookup", f"Lookup refused: {e}")
        return f"Your lookup was refused: {e}"
    seen = ctx.flags.setdefault("lookups", [])
    for f in found:  # BK-9.2 / BK-2.6: the records and versions this run read
        if {"id": f["id"], "version": f["version"]} not in [{"id": s["id"], "version": s["version"]} for s in seen]:
            seen.append({"id": f["id"], "version": f["version"], "name": f["name"], "collection": f["collection"]})
    ctx.save_flags()
    ctx.emit(idx, "lookup", scrub(f"Looked up “{query[:120]}”" + (f" in {collection}" if collection else "")
                                  + f": {', '.join(f['name'] for f in found) or 'no match'}"))
    return inbox.lookup_text(found)


def note(ctx: RunContext, idx: int | None, kind: str, fact: str, about: str = "", evidence: str = "",
         site_id: str = "", url: str = "") -> str:
    """BK-9.1: one note in the knowledge inbox, as text for the model."""
    refused = policy.check(policy.Call(ctx, idx, "", "note", "remember",
                                       {"fact": fact, "about": about, "evidence": evidence}, site_id=site_id))
    if refused:  # GA-3.9
        return f"Not noted: {'; '.join(refused)}"
    try:
        nid = inbox.push(ctx.agent.customer_id, ctx.agent.id, ctx.run_id, idx, kind, fact, about, evidence,
                         site_id, url)
    except inbox.InboxError as e:
        return f"Not noted: {e}"
    ctx.add_flag("notes", nid)
    ctx.emit(idx, "note", scrub(f"Noted for the knowledge inbox ({kind}): {fact[:200]}"))
    return "Noted for the knowledge inbox; the knowledge agent will file it."
