"""Classify operations (doc 10, CL-1.x), a local service: give each row of a stored CSV file a value from a fixed
set for each of a few labels. It writes nothing (CL-1.5); the result is the subtask's output, for review.

Stages, cheapest first, each only for rows still unlabeled (CL-1.1): label rules, records, history (all in code),
then a model in batches. The service knows nothing about what the rows are: the label sets, rules and history come
from the task, business knowledge and the customer's own files.
"""

import json
import re
from collections import Counter

from pydantic import BaseModel

from bta import prompts
from bta.config import Agent, industry_pack
from bta.engine import llm
from bta.knowledge import business
from bta.tools import csv_rows, files

HISTORY_MIN, HISTORY_SHARE = 3, 0.9   # CL-1.1: labeled the same way at least 3 times and at least 90% of the time
BATCH = 50                            # CL-1.1: rows per model call
EXAMPLES = 150                        # history examples shown to the model per batch, the most similar first
UNSURE = "unsure"


class ClassifyError(Exception):
    pass


class _Value(BaseModel):
    label: str
    value: str


class _Row(BaseModel):
    index: int
    values: list[_Value]
    reason: str


class _Batch(BaseModel):
    rows: list[_Row]


def _json(arg, kind, what: str):
    if isinstance(arg, kind):
        return arg
    try:
        v = json.loads(arg)
    except (TypeError, ValueError):
        raise ClassifyError(f"{what} must be JSON")
    if not isinstance(v, kind):
        raise ClassifyError(f"{what} must be a JSON {'object' if kind is dict else 'list'}")
    return v


def _names(arg) -> list[str]:
    if not arg or not str(arg).strip():
        return []
    items = json.loads(arg) if str(arg).strip().startswith("[") else str(arg).split(",")
    return [csv_rows._field_name(str(c)) for c in items if str(c).strip()]


def key_text(row: dict, key: list[str]) -> str:
    """How rows are matched to history: the key columns' text, lower case, without digits and symbols (a reference
    number changes from row to row; the payee doesn't)."""
    text = " ".join(str(row.get(k, "")) for k in key).lower()
    return " ".join(re.sub(r"[^a-z ]+", " ", text).split())


def _read(customer_id: str, name: str) -> list[dict]:
    f = files.resolve(customer_id, name)
    if not f["name"].lower().endswith(".csv"):
        raise ClassifyError(f"'{f['name']}' isn't a CSV file")
    try:
        return csv_rows.read_rows(files.read(f), [])[1]
    except csv_rows.CsvError as e:
        raise ClassifyError(str(e))


def allowed_values(customer_id: str, sources: list[str]) -> list[str]:
    """A label's allowed values: "file:<name>.<column>" (the values seen in that column of a stored file),
    "records:<collection>" (the collection's record names), "records:<collection>.<field>" (the values in that field,
    comma-separated ones split), or a value written out."""
    values: list[str] = []
    for src in sources:
        src = str(src).strip()
        if src.startswith("file:"):
            name, _, column = src[5:].rpartition(".")
            if not name or not column:
                raise ClassifyError(f"'{src}' should be file:<file name>.<column>")
            file_rows = _read(customer_id, name)
            if file_rows and csv_rows._field_name(column) not in file_rows[0]:  # TE-5.8a: named for a re-plan
                raise ClassifyError(f"the file '{name}' has no column '{column}'; its columns are "
                                    f"{', '.join(file_rows[0])}")
            values += [r.get(csv_rows._field_name(column), "") for r in file_rows]
        elif src.startswith("records:"):
            coll, _, field = src[8:].partition(".")
            recs = business.latest(customer_id, [coll])
            index = business.by_id(recs)
            values += [v for r in recs for v in str(r["fields"].get(field) or "").split(",")] if field \
                else [business.name(r, index) for r in recs]
        else:
            values.append(src)
    return sorted({v.strip() for v in values if v and v.strip()})


def levels(customer_id: str, spec: dict) -> dict[str, tuple[str, dict[str, str]]]:
    """Labels that are a more detailed level of another: both take their values from columns of one file, and in
    that file each value of one always sits under a single value of the other, which has fewer values (a
    sub-category under its category). Returns each detailed label -> (its parent label, value -> parent value)."""
    cols = {}
    for k, v in spec.items():
        found = [str(s)[5:].rpartition(".") for s in (v if isinstance(v, list) else [v]) if str(s).startswith("file:")]
        if len(found) == 1 and found[0][0]:
            cols[csv_rows._field_name(k)] = (found[0][0], csv_rows._field_name(found[0][2]))
    out: dict[str, tuple[str, dict[str, str]]] = {}
    for child, (name, cc) in cols.items():
        for parent, (pname, pc) in cols.items():
            if parent == child or pname != name:
                continue
            under: dict[str, set] = {}
            for r in _read(customer_id, name):
                c, p = str(r.get(cc, "")).strip(), str(r.get(pc, "")).strip()
                if c and p:
                    under.setdefault(c, set()).add(p)
            up = {c: next(iter(ps)) for c, ps in under.items() if len(ps) == 1}
            if under and len(up) == len(under) and len(set(up.values())) < len(up) \
                    and len(set(up.values())) > len(set(out.get(child, ("", {}))[1].values())):
                out[child] = (parent, up)  # the nearest level up: the parent with the most values
    return out


def _rules(customer_id: str, collection: str) -> list[dict]:
    """BK-1.6a: label rules: a column, the text it equals or contains, and the value per label."""
    out = []
    for r in business.latest(customer_id, [collection]):
        f = r["fields"]
        labels = business._facts(f.get("labels") or {})
        if f.get("column") and f.get("text") and labels:
            out.append({"name": f.get("name", ""), "column": csv_rows._field_name(f["column"]),
                        "match": f.get("match") or "contains", "text": str(f["text"]).lower(), "labels": labels})
    return out


def _rule_matches(rule: dict, row: dict) -> bool:
    v = str(row.get(rule["column"], "")).lower()
    return v == rule["text"] if rule["match"] == "equals" else rule["text"] in v


def _history(rows: list[dict], key: list[str], labels: list[str], allowed: dict[str, set]) -> dict:
    """CL-1.1 (3): per key text and label, the value it was given, when consistent enough."""
    seen: dict[tuple[str, str], Counter] = {}
    for r in rows:
        k = key_text(r, key)
        for label in labels:
            v = str(r.get(label, "")).strip()
            if k and v:
                seen.setdefault((k, label), Counter())[v] += 1
    learned = {}
    for (k, label), c in seen.items():
        value, n = c.most_common(1)[0]
        if n >= HISTORY_MIN and n / sum(c.values()) >= HISTORY_SHARE and value in allowed[label]:
            learned[(k, label)] = value
    return learned


def learned_rules(rows: list[dict], key: list[str], labels: list[str], allowed: dict[str, set]) -> list[dict]:
    """CL-1.4: the key texts history labels consistently, as label rules for the manager to review."""
    by_key: dict[str, dict] = {}
    for (k, label), v in _history(rows, key, labels, allowed).items():
        by_key.setdefault(k, {})[label] = v
    return [{"name": f"{k} ({', '.join(by_key[k].values())})", "column": key[0], "match": "contains", "text": k,
             "labels": json.dumps(by_key[k])} for k in sorted(by_key) if len(key) == 1]


def similar_examples(examples: Counter, keys: list[str], limit: int = EXAMPLES) -> list[tuple]:
    """The history examples most like a batch's rows: those sharing the most words with a row's key text (more
    common first), taken in turn for each row so every row gets some."""
    words = [set(k.split()) for k in keys]
    ranked = [sorted(((len(w & set(e[0].split())), n, e) for e, n in examples.items() if w & set(e[0].split())),
                     key=lambda x: (-x[0], -x[1])) for w in words]
    chosen: list[tuple] = []
    for depth in range(limit):
        for r in ranked:
            if depth < len(r) and r[depth][2] not in chosen:
                chosen.append(r[depth][2])
                if len(chosen) == limit:
                    return chosen
        if all(depth >= len(r) for r in ranked):
            break
    return chosen + [e for e, _ in examples.most_common(limit) if e not in chosen][:limit - len(chosen)]


async def run(agent: Agent, args: dict, meter: llm.TokenMeter) -> dict:
    """classify_rows. The model stage needs the run's token meter, so the orchestrator calls this directly."""
    try:
        return await _classify(agent, args, meter)
    except (ClassifyError, files.FileError, csv_rows.CsvError, ValueError) as e:
        from bta.tools.executor import ToolError
        raise ToolError(str(e))


async def _classify(agent: Agent, args: dict, meter: llm.TokenMeter) -> dict:
    cid = agent.customer_id
    f = files.resolve(cid, args["file"])
    rows = _read(cid, f["name"])
    spec = _json(args["labels"], dict, "labels")
    labels = [csv_rows._field_name(k) for k in spec]
    # TE-5.8a: every reference to a file or column is checked at once, so one re-plan can fix them all
    problems, allowed = [], {}
    for k, v in spec.items():
        try:
            allowed[csv_rows._field_name(k)] = set(allowed_values(cid, v if isinstance(v, list) else [v]))
        except (ClassifyError, files.FileError) as e:
            problems.append(f"{k}: {e}")
            allowed[csv_rows._field_name(k)] = set()
    problems += [f"no allowed values for {k} (its sources gave none)" for k, v in allowed.items()
                 if not v and not any(p.startswith(f"{k}:") for p in problems)]
    key_ = _names(args["key"])
    shown_ = _names(args.get("columns")) or key_
    missing_ = sorted({c for c in key_ + shown_ if rows and c not in rows[0]})
    if missing_:
        problems.append(f"'{f['name']}' has no column {', '.join(missing_)}")
    if problems:
        cols = f"'{f['name']}' has the columns {', '.join(rows[0]) if rows else 'none'}"
        hist = str(args.get("history") or "").strip()
        if hist:
            try:
                h = _read(cid, files.resolve(cid, hist)["name"])
                cols += f"; '{hist}' has the columns {', '.join(h[0]) if h else 'none'}"
            except (ClassifyError, files.FileError) as e:
                problems.append(f"history: {e}")
        raise ClassifyError("the step doesn't fit its files (no column or no values): " + "; ".join(problems)
                            + f". {cols}")
    only_missing = str(args.get("only_missing") or "").strip().lower() in ("yes", "true", "1")
    if only_missing:  # CL-1.6
        rows = [r for r in rows if any(not str(r.get(lb, "")).strip() for lb in labels)]
    key = _names(args["key"])
    shown = _names(args.get("columns")) or key  # CL-1.3: only the columns the model needs
    missing = sorted({c for c in key + shown if rows and c not in rows[0]})
    if missing:  # the step was planned before the file existed: name the columns it has, for a re-plan (TE-5.8)
        raise ClassifyError(f"the file has no column {', '.join(missing)}; its columns are "
                            f"{', '.join(rows[0]) if rows else 'none'}")

    values = [{} for _ in rows]
    sources = [{} for _ in rows]
    reasons = [""] * len(rows)
    if only_missing:  # CL-1.6: a label a row already has is kept: not suggested, and empty so nothing rewrites it
        for i, r in enumerate(rows):
            for label in labels:
                if str(r.get(label, "")).strip():
                    values[i][label], sources[i][label] = None, "kept"

    def give(i: int, label: str, value: str, source: str) -> None:
        if label not in values[i] and value in allowed[label]:  # CL-1.2: only allowed values
            values[i][label], sources[i][label] = value, source

    nested = {c: v for c, v in levels(cid, spec).items() if c in labels and v[0] in labels}

    def settle_levels() -> None:
        """A detailed value brings its parent's value; a detailed value under another parent than the row's is
        dropped, so the two never disagree."""
        for i in range(len(rows)):
            for child, (parent, up) in nested.items():
                v = values[i].get(child)
                if not v or v not in up:
                    continue
                if parent not in values[i]:
                    give(i, parent, up[v], sources[i][child])
                    continue
                have = str(rows[i].get(parent, "")).strip() if sources[i].get(parent) == "kept" \
                    else values[i][parent]
                if have != up[v]:
                    del values[i][child]
                    sources[i].pop(child, None)
                    why = f"its {child} doesn't sit under its {parent}"
                    reasons[i] = f"{why}; {reasons[i]}" if reasons[i] else why

    if str(args.get("rules") or "").strip():  # (1) label rules
        rules = _rules(cid, args["rules"].strip())
        for i, r in enumerate(rows):
            matched = [x for x in rules if _rule_matches(x, r)]
            for label in labels:
                found = {str(x["labels"][lb]) for x in matched for lb in x["labels"]
                         if csv_rows._field_name(lb) == label}
                if len(found) == 1:
                    give(i, label, found.pop(), "rule")
                elif len(found) > 1:  # CL-1.1: conflicting rules leave the row for review
                    reasons[i] = f"label rules disagree on {label}"
                    values[i].setdefault(label, None)

    for label, src in spec.items():  # (2) records: an external identifier in the row names one record
        for s in (src if isinstance(src, list) else [src]):
            if not str(s).startswith("records:"):
                continue
            recs = business.latest(cid, [str(s)[8:]])
            index = business.by_id(recs)
            ids = [(str(v).lower(), business.name(r, index)) for r in recs
                   for v in (r.get("external_ids") or {}).values() if len(str(v)) >= 4]
            for i, r in enumerate(rows):
                text = " ".join(str(r.get(c, "")) for c in shown).lower()
                hits = {n for v, n in ids if v in text}
                if len(hits) == 1:
                    give(i, csv_rows._field_name(label), hits.pop(), "record")

    history_rows = _read(cid, args["history"]) if str(args.get("history") or "").strip() else []
    if history_rows:  # (3) history
        learned = _history(history_rows, key, labels, allowed)
        for i, r in enumerate(rows):
            k = key_text(r, key)
            for label in labels:
                if (k, label) in learned:
                    give(i, label, learned[(k, label)], "history")

    settle_levels()
    todo = [i for i in range(len(rows)) if any(lb not in values[i] for lb in labels)]  # a conflict stays unlabeled
    if todo:  # (4) the model, in batches, for what's left
        extra = [c for c in shown if c not in key]  # examples show what the rows show (an amount that recurs)
        examples = Counter(tuple([key_text(r, key)] + [str(r.get(c, "")) for c in extra]
                                 + [str(r.get(lb, "")).strip() for lb in labels])
                           for r in history_rows if any(str(r.get(lb, "")).strip() for lb in labels))
        system = prompts.load("classify")
        pack = industry_pack()
        detail = {c: {"under": p, "values_by_parent": {
            pv: sorted(v for v, x in up.items() if x == pv and v in allowed[c]) for pv in sorted(set(up.values()))}}
            for c, (p, up) in nested.items()}
        pending = [todo[b:b + BATCH] for b in range(0, len(todo), BATCH)]
        while pending:
            batch = pending.pop(0)
            body = json.dumps({
                "goal": args.get("goal", ""),
                "labels": {lb: sorted(allowed[lb]) for lb in labels},
                **({"levels": detail} if detail else {}),
                **({"industry": pack.glossary} if pack and pack.glossary else {}),
                "examples": [dict(zip(["key"] + extra + labels, e))
                             for e in similar_examples(examples, [key_text(rows[i], key) for i in batch])],
                "rows": [{"index": i, **{c: rows[i].get(c, "") for c in shown}} for i in batch],
            }, ensure_ascii=False)
            try:
                result = await llm.structured("classifier", meter, system, body, _Batch)
            except Exception as e:  # CL-1.1: an answer cut off at the output limit: the batch is split and retried
                if "truncat" not in str(e).lower() or len(batch) == 1:
                    raise
                half = len(batch) // 2
                pending[:0] = [batch[:half], batch[half:]]
                continue
            for out in result.rows:
                if out.index not in batch:
                    continue
                for v in out.values:
                    label = csv_rows._field_name(v.label)
                    if label in labels and v.value.strip().lower() != UNSURE:
                        give(out.index, label, v.value.strip(), "model")
                reasons[out.index] = reasons[out.index] or out.reason[:300]
        settle_levels()

    out_rows, summary = [], {lb: Counter() for lb in labels}
    for i, r in enumerate(rows):
        row = dict(r)
        for label in labels:
            row[label] = values[i].get(label) or ""
            row[f"{label}_source"] = sources[i].get(label, "")
            summary[label][sources[i].get(label) or "unlabeled"] += 1
        row["reason"] = reasons[i]
        out_rows.append(row)
    result = {"file": f["name"], "rows": out_rows, "summary": {k: dict(v) for k, v in summary.items()}}
    if history_rows and len(key) == 1:
        result["proposed_rules"] = learned_rules(history_rows, key, labels, allowed)
    return result
