"""Onboarding (doc 11 BK-6): the industry pack's checklist of what every record needs, what the customer's records
still lack, shown per group record (BK-6.4), and a manager's answers turned into one change set (BK-6.3).

The checklist, the grouping collection and the imports come from the pack, so nothing here names an industry's
concepts.
"""

from pydantic import BaseModel

from bta.config import Onboarding, OnboardingImport, industry_pack
from bta.knowledge import business


class Gap(BaseModel):
    """One fact the checklist needs that no record holds yet. Each gap asks for one value (or one missing record)."""
    key: str                     # "field:<record id>:<field>" or "child:<record id>:<collection>"
    group: str                   # the name of the group record it belongs to
    collection: str              # the record's collection
    record_id: str
    record: str                  # the record's name
    field: str | None = None     # a field the record lacks
    child: str | None = None     # or a collection the record has no linked record of
    question: str
    options: list[str] = []


def checklist() -> Onboarding | None:
    return industry_pack().onboarding


def import_prompt(imp: OnboardingImport) -> str:
    """BK-6.2a: an import's goal plus what to look for, built from the fields of the records it fills, so what an
    import reads follows the pack's schema instead of each prompt's wording."""
    fields = import_fields(imp)
    return imp.prompt.strip() + (f"\n\n{fields}" if fields else "")


def import_fields(imp: OnboardingImport) -> str:
    lines = []
    for name in imp.collections:
        c = business.collection(name)
        parts = []
        for f, d in c.fields.items():
            if d.type == "login" or f == "status" and d.default:
                continue
            what = f.replace("_", " ")
            if d.hint:
                what += f" ({d.hint})"
            elif d.options:
                what += f" (one of: {', '.join(d.options)})"
            parts.append(what)
        lines.append(f"- {c.label}: " + "; ".join(parts))
    if not lines:
        return ""
    return ("What to look for, for each record (leave out what the system doesn't show; never guess a value):\n"
            + "\n".join(lines))


def _blank(v) -> bool:
    return v in (None, "", [])


def _matches(record: dict, cond: dict[str, str]) -> bool:
    return all(business._norm(record["fields"].get(k) or "") == business._norm(v) for k, v in cond.items())


def _links_to(child: dict, link: str, record_id: str) -> bool:
    v = child["fields"].get(link)
    return v == record_id or (isinstance(v, list) and record_id in v)


def group_of(record: dict, index: dict[str, dict]) -> dict | None:
    """The group record a record belongs to, by following its links (a task's project, a subtask's task's project)."""
    ob = checklist()
    pack = industry_pack().collections
    r, hops = record, 0
    while r is not None and r["collection"] != ob.group_by and hops < 5:
        c = pack.get(r["collection"])
        r = next((index[r["fields"][k]] for k, fd in (c.fields.items() if c else [])
                  if fd.type == "link" and r["fields"].get(k) in index), None)
        hops += 1
    return r if r is not None and r["collection"] == ob.group_by else None


def child_fields(collection: str, link: str) -> list[str]:
    """The fields asked for a missing linked record: its checklist fields and required fields, not the link."""
    c = business.collection(collection)
    listed = [f for item in checklist().checklist if item.collection == collection for f in item.fields]
    required = [f for f, fd in c.fields.items() if fd.required and fd.default is None]
    return [f for f in dict.fromkeys(required + listed) if f != link]


def gaps(records: list[dict]) -> list[Gap]:
    """BK-6.3: what the checklist still lacks, record by record, one value per gap."""
    ob = checklist()
    if ob is None:
        return []
    index = business.by_id(records)
    group_label = business.collection(ob.group_by).label.lower()
    out = []
    for item in ob.checklist:
        c = business.collection(item.collection)
        for r in [r for r in records if r["collection"] == item.collection and _matches(r, item.when)]:
            g = group_of(r, index)
            common = {"group": business.name(g, index) if g else f"(no {group_label})", "collection": item.collection,
                      "record_id": r["id"], "record": business.name(r, index)}
            for f in item.fields:
                if _blank(r["fields"].get(f)):
                    fd = c.fields[f]
                    options = fd.options or ([business.name(x, index) for x in records if x["collection"] == fd.to]
                                             if fd.to else [])
                    out.append(Gap(key=f"field:{r['id']}:{f}", field=f, options=options,
                                   question=f"{c.label} {common['record']}: what is its {f.replace('_', ' ')}?", **common))
            for ch in item.children:
                if not _matches(r, ch.when):
                    continue
                if not any(x["collection"] == ch.collection and _links_to(x, ch.link, r["id"]) and _matches(x, ch.match)
                           for x in records):
                    label = business.collection(ch.collection).label.lower()
                    out.append(Gap(key=f"child:{r['id']}:{ch.collection}", child=ch.collection,
                                   question=f"{c.label} {common['record']} has no {label}. What are its details?",
                                   **common))
    return out


def completeness(customer_id: str) -> list[dict]:
    """BK-6.4: per group record, a one-line summary ("owner missing; Tasks 2 of 2; Contracts 1 of 2") and its gaps."""
    ob = checklist()
    if ob is None:
        return []
    records = business.latest(customer_id)
    index = business.by_id(records)
    found = gaps(records)
    checked = {item.collection for item in ob.checklist} | {ch.collection for item in ob.checklist for ch in item.children}
    groups = [r for r in records if r["collection"] == ob.group_by]
    out = []
    for g in groups + [None]:
        gname = business.name(g, index) if g else f"(no {business.collection(ob.group_by).label.lower()})"
        mine = [x for x in found if x.group == gname]
        members = [r for r in records if r["collection"] in checked and r["collection"] != ob.group_by
                   and (group_of(r, index) or {}).get("id") == (g or {}).get("id")]
        if g is None and not members and not mine:
            continue
        parts = [f"{x.field.replace('_', ' ')} missing" for x in mine if x.record_id == (g or {}).get("id") and x.field]
        for coll in sorted({r["collection"] for r in members} | {x.child for x in mine if x.child},
                           key=lambda k: [i.collection for i in ob.checklist].index(k)
                           if k in [i.collection for i in ob.checklist] else 99):
            have = [r for r in members if r["collection"] == coll]
            lacking = {x.record_id for x in mine if x.collection == coll}
            wanted = len(have) + len([x for x in mine if x.child == coll])
            label = business.collection(coll).label + "s"
            parts.append(f"{label} {len([r for r in have if r['id'] not in lacking])} of {wanted} complete")
        out.append({"group": gname, "group_id": (g or {}).get("id"), "summary": "; ".join(parts) or "complete",
                    "complete": not mine, "gaps": mine})
    return out


def missing(records: list[dict]) -> dict[str, list[str]]:
    """BK-6.4: per record id, the checklist facts it lacks, so the planner asks instead of planning around them."""
    out: dict[str, list[str]] = {}
    for x in gaps(records):
        what = x.field or f"a {business.collection(x.child).label.lower()}"
        out.setdefault(x.record_id, []).append(what)
    return out


def answers_to_changes(answers: dict[str, str], records: list[dict]) -> list[business.Change]:
    """BK-6.3: the onboarding view's answers as changes. "field:<record>:<field>" sets a field;
    "child:<record>:<collection>:<field>" gives a field of a new linked record. Blank answers are skipped."""
    index = business.by_id(records)
    updates: dict[str, dict[str, str]] = {}
    adds: dict[tuple[str, str], dict[str, str]] = {}
    for key, value in answers.items():
        value = (value or "").strip()
        parts = key.split(":")
        if not value or parts[1] not in index:
            continue
        if parts[0] == "field" and len(parts) == 3:
            updates.setdefault(parts[1], {})[parts[2]] = value
        elif parts[0] == "child" and len(parts) == 4:
            adds.setdefault((parts[1], parts[2]), {})[parts[3]] = value
    changes = [business.Change(op="update", collection=index[rid]["collection"], record=business.name(index[rid], index),
                               fields=fields) for rid, fields in updates.items()]
    links = {(item.collection, ch.collection): ch.link for item in checklist().checklist for ch in item.children}
    for (rid, coll), fields in adds.items():
        link = links.get((index[rid]["collection"], coll))
        if link:
            changes.append(business.Change(op="add", collection=coll,
                                           fields={link: business.name(index[rid], index), **fields}))
    return changes
