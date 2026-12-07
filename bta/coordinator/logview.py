"""Everything a coordinated run kept, in one place: each coordinator turn (exactly what it was shown, what it decided),
each subagent under the turn that launched it (its brief, the code checks, the exact task it was given, every step,
its report), the plan's versions, the session knowledge with its change log, held sessions and writes. As plain text
or as one HTML page with every part collapsible."""

import html
import json

from bta import db
from bta.config import settings
from bta.coordinator import store


def _j(v) -> str:
    return json.dumps(v, indent=2, ensure_ascii=False, default=str)


def _steps(run_id: str, seq: int) -> list[dict]:
    return [s for s in db.agent_steps(run_id) if s["subtask_index"] == seq]


def _events(run_id: str, seq: int | None) -> list[dict]:
    return [e for e in db.events(run_id) if e["subtask_index"] == seq]


def collect(run_id: str) -> dict:
    run = db.get_run(run_id)
    if run is None:
        raise KeyError(run_id)
    subs = store.subagents(run_id)
    for s in subs:
        s["steps"] = _steps(run_id, s["seq"])
        s["calls"] = store.calls(s["id"])
        s["events"] = _events(run_id, s["seq"])
    return {"run": run, "turns": store.turns(run_id), "subagents": subs, "plan_versions": store.plan_versions(run_id),
            "knowledge": store.facts(run_id), "changes": store.changes(run_id), "sessions": store.sessions(run_id),
            "writes": store.writes(run_id), "events": _events(run_id, None),
            "questions": db.query("SELECT * FROM questions WHERE run_id = ? ORDER BY id", run_id)}


def _step_text(st: dict) -> str:
    d = st["data"] or {}
    out = [f"step {st['step']} · {st['seconds'] or '?'}s · {st['tokens'] or '?'} tokens · {st['title'] or ''} {st['url'] or ''}"]
    out += [f"  Told by the browser library: {t}" for t in d.get("told") or []]
    for k, label in (("thinking", "Thinking"), ("evaluation_previous_goal", "Last step"), ("memory", "Memory"),
                     ("next_goal", "Next")):
        if d.get(k):
            out.append(f"  {label}: {d[k]}")
    for a in d.get("actions") or []:
        out.append(f"  Action: {json.dumps(a, ensure_ascii=False)}")
    for r in d.get("results") or []:
        if r.get("error"):
            out.append(f"  Error: {r['error']}")
        if r.get("extracted_content"):
            out.append(f"  Result: {r['extracted_content']}")
    if st.get("screenshot_ref"):
        out.append(f"  Screenshot: {settings().data_path / 'screenshots' / st['screenshot_ref']}")
    return "\n".join(out)


def text(run_id: str) -> str:
    c = collect(run_id)
    run, out = c["run"], []
    flags = run["flags"] or {}
    out += [f"RUN {run_id} · {run['status']}" + (f" ({run['stop_reason']}: {run['stop_detail']})"
                                                 if run["stop_reason"] else ""),
            f"Task: {run['prompt']}", f"Objective: {flags.get('objective')}", f"Test for done: {flags.get('done_test')}",
            f"Tokens: {run['tokens']}" + ("  · writes were held for this run" if flags.get("hold_writes") else ""),
            "", "REPORT", _j(run["report"]), ""]
    first_system = c["turns"][0]["shown_system"] if c["turns"] else ""
    for t in c["turns"]:
        out += ["=" * 100, f"COORDINATOR TURN {t['turn']} · {t['tokens']} tokens · {t['seconds']}s", "-" * 100]
        out += ["SYSTEM PROMPT:", t["shown_system"]] if t["turn"] == 1 or t["shown_system"] != first_system \
            else ["SYSTEM PROMPT: the same as turn 1"]
        out += ["", "SHOWN (user message):", t["shown_user"], "", "DECIDED:", _j(t["response"]), ""]
        for s in [s for s in c["subagents"] if s["turn"] == t["turn"]]:
            out += ["~" * 100, f"SUBAGENT {s['ref']} · {s['type']} ({s['kind']}) · {s['status']} · ended by "
                    f"{s['ended_by']} · {s['tokens']} tokens · {s['seconds']}s", "~" * 100,
                    "BRIEF (as the coordinator issued it):", _j(s["brief"]),
                    "CODE CHECKS: " + ("; ".join(s["checks"]) if s["checks"] else "passed"),
                    "", "TASK GIVEN (exact text):", s["brief_text"] or "(none: refused before launch)", ""]
            if s["steps"]:
                out += ["BROWSER STEPS:"] + [_step_text(st) for st in s["steps"]] + [""]
            for cl in s["calls"]:
                out += [f"MODEL CALL step {cl['step']}:", "shown:", cl["shown"], "response:", _j(cl["response"]),
                        "result:", cl["result"] or "", ""]
            if s["events"]:
                out += ["EVENTS:"] + [f"  {db_time(e['ts'])} {e['type']}: {e['detail']}" for e in s["events"]] + [""]
            out += ["REPORT:", _j(s["report"]), ""]
    out += ["=" * 100, "COORDINATOR EVENTS:"] + [f"  {db_time(e['ts'])} {e['type']}: {e['detail']}"
                                                  for e in c["events"]]
    out += ["", "PLAN VERSIONS:"] + [f"v{p['version']} (turn {p['turn']}): {p['reason']}\n{_j(p['plan'])}"
                                     for p in c["plan_versions"]]
    out += ["", "SESSION KNOWLEDGE:"] + [f"[{k['id']}] {k['status']} · from {k['added_by']} · {k['fact']}"
                                         + (f" | evidence: {k['evidence']}" if k["evidence"] else "")
                                         for k in c["knowledge"]]
    out += ["", "CHANGE LOG:"] + [f"  {db_time(x['ts'])} entry {x['entry_id']} {x['change']} by {x['by']}"
                                  + (f" ({x['reason']})" if x["reason"] else "") for x in c["changes"]]
    out += ["", "HELD SESSIONS:"] + [f"  {h['site_id']} {h['login'] or ''} · opened turn {h['opened_turn']}: "
                                     f"{h['open_reason']} · used by {h['used_by']} · closed: {h['close_reason']}"
                                     for h in c["sessions"]]
    out += ["", "WRITES:"] + [f"  {w['permission']} · {w['description']} · verified {bool(w['verified'])} · "
                              f"{w['row']}" for w in c["writes"]]
    out += ["", "QUESTIONS:"] + [f"  {q['items']} -> {q['answers']}" for q in c["questions"]]
    return "\n".join(out)


def db_time(ts) -> str:
    import datetime
    return datetime.datetime.fromtimestamp(ts).strftime("%H:%M:%S") if ts else ""


def _pre(v) -> str:
    return f"<pre>{html.escape(v if isinstance(v, str) else _j(v))}</pre>"


def _det(summary: str, body: str, open_: bool = False) -> str:
    return f"<details{' open' if open_ else ''}><summary>{summary}</summary><div class='in'>{body}</div></details>"


def page(run_id: str, shot_url=None) -> str:
    """shot_url maps a screenshot's stored name to its address; by default, the file on this computer."""
    c = collect(run_id)
    run = c["run"]
    flags = run["flags"] or {}
    e = html.escape
    shots = settings().data_path / "screenshots"
    parts = [(f"<p><a href='/runs/{e(run_id)}'>Back to the run page</a></p>" if shot_url else "")
             + f"<h1>Run {e(run_id)} · coordinator log</h1><p class='m'>{e(run['status'])}"
             + (f" · {e(run['stop_reason'] or '')}: {e(run['stop_detail'] or '')}" if run["stop_reason"] else "")
             + f" · {run['tokens']} tokens" + (" · writes held for this run" if flags.get("hold_writes") else "")
             + "</p>",
             f"<table><tr><th>Task</th><td>{e(run['prompt'])}</td></tr><tr><th>Objective</th><td>"
             f"{e(str(flags.get('objective')))}</td></tr><tr><th>Test for done</th><td>"
             f"{e(str(flags.get('done_test')))}</td></tr></table>",
             _det("Report", _pre(run["report"]), True)]
    first_system = c["turns"][0]["shown_system"] if c["turns"] else ""
    timeline = []
    for t in c["turns"]:
        d = t["response"] or {}
        subs = [s for s in c["subagents"] if s["turn"] == t["turn"]]
        body = (_det("System prompt", _pre(t["shown_system"])) if t["turn"] == 1 or t["shown_system"] != first_system
                else "<p class='m'>System prompt: the same as turn 1</p>")
        body += _det("What it was shown (user message)", _pre(t["shown_user"]))
        body += _det("What it decided (full response)", _pre(d))
        for s in subs:
            sb = _det("Brief, as the coordinator issued it", _pre(s["brief"]), True)
            sb += f"<p><b>Code checks:</b> {e('; '.join(s['checks'])) if s['checks'] else 'passed'}</p>"
            sb += _det("Task given (exact text)", _pre(s["brief_text"] or "(none: refused before launch)"))
            if s["steps"]:
                rows = []
                for st in s["steps"]:
                    url = (shot_url(st["screenshot_ref"]) if shot_url else f"file://{shots / st['screenshot_ref']}") \
                        if st.get("screenshot_ref") else ""
                    img = f"<a href='{url}'><img src='{url}'></a>" if url else ""
                    rows.append(f"<tr><td>{_pre(_step_text(st))}</td><td>{img}</td></tr>")
                sb += _det(f"Browser steps ({len(s['steps'])})", "<table class='steps'>" + "".join(rows) + "</table>")
            if s["calls"]:
                sb += _det(f"Model calls ({len(s['calls'])})", "".join(
                    _det(f"Step {cl['step']}", "<b>Shown</b>" + _pre(cl["shown"]) + "<b>Response</b>"
                         + _pre(cl["response"]) + "<b>Result</b>" + _pre(cl["result"] or "")) for cl in s["calls"]))
            if s["events"]:
                sb += _det(f"Events ({len(s['events'])})", _pre("\n".join(
                    f"{db_time(x['ts'])} {x['type']}: {x['detail']}" for x in s["events"])))
            sb += _det("Report", _pre(s["report"]), True)
            body += _det(f"<b>{e(s['ref'])}</b> · {e(s['type'])} · <span class='st {e(s['status'] or '')}'>"
                         f"{e(s['status'] or '')}</span> · {s['tokens'] or 0} tokens · {s['seconds'] or 0}s · "
                         f"{e((s['brief'] or {}).get('goal', ''))}", sb)
        timeline.append(_det(f"<b>Turn {t['turn']}</b> · {e(d.get('decision', ''))}", body))
    parts.append("<h2>Coordinator timeline</h2>" + "".join(timeline))
    parts.append(_det("Coordinator events", _pre("\n".join(f"{db_time(x['ts'])} {x['type']}: {x['detail']}"
                                                            for x in c["events"]))))
    parts.append(_det(f"Plan versions ({len(c['plan_versions'])})", "".join(
        f"<p><b>v{p['version']}</b> (turn {p['turn']}): {e(p['reason'] or '')}</p>{_pre(p['plan'])}"
        for p in c["plan_versions"])))
    krows = "".join(f"<tr><td>{k['id']}</td><td>{e(k['fact'])}</td><td>{e(k['added_by'])}</td>"
                    f"<td>{e(k['evidence'] or '')}</td><td>{e(k['status'])}</td></tr>" for k in c["knowledge"])
    parts.append(_det("Session knowledge", "<table><tr><th>#</th><th>Fact</th><th>Added by</th><th>Evidence</th>"
                                           f"<th>Status</th></tr>{krows}</table>"
                      + _det("Change log", _pre("\n".join(
                          f"{db_time(x['ts'])} entry {x['entry_id']} {x['change']} by {x['by']}"
                          + (f" ({x['reason']})" if x["reason"] else "") for x in c["changes"]))), True))
    parts.append(_det("Held sessions", _pre(c["sessions"])))
    parts.append(_det("Writes", _pre(c["writes"])))
    if c["questions"]:
        parts.append(_det("Questions", _pre(c["questions"])))
    css = ("body{font:14px/1.5 system-ui,sans-serif;max-width:1100px;margin:24px auto;padding:0 16px;color:#222;"
           "background:#fff}h1{margin:0}.m{color:#666}pre{white-space:pre-wrap;word-break:break-word;background:#f6f6f4;"
           "padding:10px;border-radius:6px;font-size:12px;max-height:70vh;overflow:auto}details{border:1px solid #ddd;"
           "border-radius:6px;margin:6px 0}summary{cursor:pointer;padding:6px 10px}.in{padding:4px 12px 10px}"
           "table{border-collapse:collapse;width:100%}td,th{border-top:1px solid #eee;padding:4px 6px;vertical-align:top;"
           "text-align:left}.steps img{max-width:260px}.st.done{color:#2a7}.st.refused,.st.blocked,.st.unsure"
           "{color:#b44}.st.held{color:#b80}@media(prefers-color-scheme:dark){body{background:#151515;color:#ddd}"
           "pre{background:#222}details{border-color:#333}td,th{border-color:#2a2a2a}}")
    return (f"<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,"
            f"initial-scale=1'><title>Run {e(run_id)} log</title><style>{css}</style></head><body>"
            + "".join(parts) + "</body></html>")
