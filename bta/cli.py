"""Command line: the Phase 2 engine as a script, plus credentials, sandbox, evals, and the web UI."""

import argparse
import asyncio
import getpass
import json
import os
import sys
import threading
from pathlib import Path

from bta.config import ROOT, agent_and_role, site_profiles

sys.path.insert(0, str(ROOT))  # sandbox/ and evals/ live next to the package


def _quiet_browser_use() -> None:
    os.environ.setdefault("BROWSER_USE_LOGGING_LEVEL", "result")  # Browser Use's own level: final results and errors


def _print_outcome(run_id: str, rep: dict) -> None:
    from bta.engine import report
    if rep.get("status") == "waiting_for_answer":  # TE-2.3a
        print("The agent has questions before it can start. Nothing has been touched.")
        for i, q in enumerate(rep["questions"]):
            print(f"  {i + 1}. {q['text']}" + (f"  [options: {' | '.join(q['options'])}]" if q["options"] else ""))
        print(f"Answer with: uv run bta answer {run_id}")
        return
    if rep.get("status") == "waiting_for_review":  # TE-2.13
        print(f"{rep['rows']} suggestion(s) wait for your review. Nothing has been written.")
        print(f"  uv run bta review show {run_id}\n  uv run bta review export {run_id} review.csv")
        return
    print(report.as_text(rep))


def cmd_run(args) -> None:
    from bta import db
    from bta.engine import orchestrator
    db.init()
    try:
        run_id = orchestrator.submit(args.prompt, args.user, args.agent)
    except orchestrator.PromptRejected as e:
        sys.exit(f"Rejected: {e}")
    print(f"Run {run_id} started")
    _print_outcome(run_id, asyncio.run(orchestrator.execute(run_id)))


def cmd_browse(args) -> None:
    """One browse subtask written by hand, run as the planner's would be. --show prints the browser agent's task
    text (without the subtask's records and knowledge, which a run adds) and runs nothing."""
    from bta import db
    from bta.config import site_profiles
    from bta.engine import orchestrator
    from bta.engine.planner import SubtaskPlan
    db.init()
    fields = []
    for f in args.field or []:
        name, _, kind = f.partition(":")
        fields.append({"name": name, "type": kind.rstrip("?") or "string", "optional": f.endswith("?")})
    s = SubtaskPlan(kind="browse", site_id=args.site, goal=args.goal, approach=args.approach or "",
                    output_fields=fields, login_account=args.login, action_types=["read"],
                    success_criteria=args.success or f"The goal is done: {args.goal}")
    if args.site not in site_profiles():
        sys.exit(f"There's no site '{args.site}'. Sites: {', '.join(site_profiles())}")
    if args.show:
        print(orchestrator._task_text(s, None, [], [], site_profiles()[args.site]))
        return
    try:
        run_id = orchestrator.submit_subtask(s, args.user, args.agent)
    except orchestrator.PromptRejected as e:
        sys.exit(f"Rejected: {e}")
    print(f"Run {run_id} started")
    _print_outcome(run_id, asyncio.run(orchestrator.execute(run_id)))


def cmd_answer(args) -> None:
    """TE-2.3a / TE-2.3b: answer a waiting run's questions, then it plans again and runs."""
    from bta import db
    from bta.engine import orchestrator
    from bta.engine import questions, review
    db.init()
    q = questions.pending(args.run_id)
    if q is None:
        sys.exit("This run isn't waiting for answers.")
    answers = []
    for i, item in enumerate(q["items"]):
        print(f"{i + 1}. {item['text']}")
        for j, o in enumerate(item["options"]):
            print(f"     {j + 1}) {o}")
        a = input("   Answer: ").strip()
        if item["options"] and a.isdigit() and 1 <= int(a) <= len(item["options"]):
            a = item["options"][int(a) - 1]
        answers.append(a)
    try:
        orchestrator.request_answer(args.run_id, args.user, answers)
    except orchestrator.PromptRejected as e:
        sys.exit(f"Rejected: {e}")
    _print_outcome(args.run_id, asyncio.run(orchestrator.execute(args.run_id)))


def cmd_retry(args) -> None:
    """TE-5.7: rerun one subtask (and those after it) of a stopped run."""
    from bta import db
    from bta.engine import orchestrator
    db.init()
    try:
        orchestrator.request_retry(args.run_id, args.user, args.subtask - 1)
    except orchestrator.PromptRejected as e:
        sys.exit(f"Rejected: {e}")
    _print_outcome(args.run_id, asyncio.run(orchestrator.execute(args.run_id)))


def cmd_replan(args) -> None:
    """TE-5.8: re-plan one failed subtask, then continue the run."""
    from bta import db
    from bta.engine import orchestrator
    db.init()
    try:
        asyncio.run(orchestrator.request_replan(args.run_id, args.user, args.subtask - 1))
    except orchestrator.PromptRejected as e:
        sys.exit(f"Rejected: {e}")
    print(db.events(args.run_id)[-1]["detail"])
    _print_outcome(args.run_id, asyncio.run(orchestrator.execute(args.run_id)))


def cmd_records(args) -> None:
    """Doc 11: view business knowledge, and import a CSV or YAML file as a change set to review (BK-1.3)."""
    from bta import db
    from bta.knowledge import business
    db.init()
    agent, _ = agent_and_role()
    if args.action == "onboarding":
        from bta.knowledge import onboarding
        groups = onboarding.completeness(agent.customer_id)
        if not groups:
            print("No onboarding checklist in the industry pack, or no records yet.")
        for g in groups:
            print(f"{g['group']}: {g['summary']}")
            for x in g["gaps"]:
                print(f"  - {x.question}")
        imports = (onboarding.checklist().imports if onboarding.checklist() else [])
        if imports:
            print("\nImports (BK-6.2), run as a task:")
            for imp in imports:
                print(f"  {imp.name}: uv run bta run --user {agent.manager_id} \"{imp.prompt.strip()}\"")
        return
    if args.action == "import":
        changes = business.changes_from_file(agent.customer_id, args.file, args.collection)
        try:
            cs_id, issues = business.draft(agent.customer_id, changes, args.user, None, {"source": f"import {args.file}"})
        except business.BusinessError as e:
            sys.exit(str(e))
        if issues:
            sys.exit("Not imported:\n" + "\n".join(f"  row {i.item + 1}: {i.message}" for i in issues))
        _show_change_set(cs_id)
        print(f"Apply it with: uv run bta changes apply {cs_id} --user <manager>")
        return
    records = business.latest(agent.customer_id, [args.collection] if args.collection else None,
                              include_retired=args.action == "history")
    index = business.by_id(business.latest(agent.customer_id, include_retired=True))
    if args.action == "history":
        for r in business.history(args.record):
            print(f"v{r['version']} {r['status']} by {r['updated_by']}: {json.dumps(business.shown_fields(r, index))}")
        return
    for r in records:
        print(f"{r['id']}  {r['collection']:16} {business.name(r, index)}  v{r['version']}  "
              f"{json.dumps(business.shown_fields(r, index))}" + (f"  ext={r['external_ids']}" if r["external_ids"] else ""))
    for p in business.proposals(agent.customer_id):
        print(f"proposal {p['id']}: {p['collection']} {p['field']} = {p['observed_value']} (seen at {p['seen_at']}, run {p['run_id']})")


def cmd_lessons(args) -> None:
    """What runs learned about how the business works, as every later run sees it."""
    from bta import db
    from bta.knowledge import lessons
    db.init()
    agent, _ = agent_and_role()
    rows = lessons.recall(agent.customer_id, args.words) if args.words else lessons.active(agent.customer_id)
    for r in reversed(rows):
        print(f"{r['id']}  {r['lesson'][:200]}  (run {r['run_id']}; seen: {r['evidence'][:100]})")


def _show_change_set(cs_id: str) -> None:
    from bta.knowledge import business
    cs = business.change_set(cs_id)
    print(f"Change set {cs['id']} ({cs['status'].replace('_', ' ')}), requested by {cs['requested_by']}"
          + (f", run {cs['run_id']}" if cs["run_id"] else "") + f", source: {(cs['origin'] or {}).get('source', '')}")
    for it in cs["items"]:
        print(f"  {it['op']:6} {it['collection']}: {it['name']}" + ("  (left out)" if it.get("dropped") else ""))
        if it["op"] != "retire":
            for k, v in (it["after"] or {}).items():
                before = (it["before"] or {}).get(k)
                if before != v:
                    shown = business.mask(v) if business.collection(it["collection"]).fields[k].type == "account_number" else v
                    was = business.mask(before) if before and business.collection(it["collection"]).fields[k].type == "account_number" else before
                    print(f"         {k}: {shown}" + (f"  (was {was})" if before is not None else ""))


def cmd_files(args) -> None:
    """FS-1.1: files are added to the store as a setup step, never through a prompt."""
    from bta import db
    from bta.tools import files
    db.init()
    agent, _ = agent_and_role()
    try:
        if args.action == "add":
            f = files.add(agent.customer_id, args.path, args.name, args.user)
            print(f"Added {f['name']} ({f['size']} bytes)")
        elif args.action == "get":
            f = files.resolve(agent.customer_id, args.name)
            files.copy_out(f, args.path)
            print(f"Saved {f['name']} to {args.path}")
        else:
            for f in files.listing(agent.customer_id):
                made = f" (run {f['run_id']}, subtask {f['subtask_index'] + 1 if f['subtask_index'] is not None else '?'})" \
                    if f["run_id"] else ""
                print(f"{f['name']}  {f['size']} bytes{made}")
    except files.FileError as e:
        sys.exit(str(e))


def cmd_export(args) -> None:
    """BK-8.1: knowledge and files; never logins, secrets or runs."""
    from bta import db
    from bta.knowledge import portable
    db.init()
    agent, _ = agent_and_role()
    blob = portable.export_zip(agent.customer_id)
    Path(args.path).write_bytes(blob)
    print(f"Wrote {args.path} ({len(blob)} bytes). It holds account numbers in full: keep it as safe as the install.")
    changed = portable.manifest(blob)["changed_since_stored"]
    if changed:
        print(f"{len(changed)} file(s) changed on disk after they were stored (exported as they are now): "
              + "; ".join(changed))


def cmd_import(args) -> None:
    """BK-8.2: all or nothing, into an install with no knowledge or files yet."""
    from bta import db
    from bta.knowledge import portable
    db.init()
    agent, _ = agent_and_role()
    try:
        result = portable.import_zip(Path(args.path).read_bytes(), agent.customer_id)
    except (OSError, portable.ImportRefused) as e:
        sys.exit(f"Nothing imported: {e}")
    print("Imported: " + ", ".join(f"{n} {t.replace('_', ' ')}" for t, n in result["counts"].items()))
    if result["unknown_users"]:
        print(f"Knowledge entries of users this install doesn't have: {', '.join(result['unknown_users'])}. "
              "Add them to config/users.yaml to see their entries.")


def cmd_changes(args) -> None:
    """BK-5.3 / BK-5.4: review change sets. Applying, rejecting and undoing are for the manager or an admin."""
    from bta import db
    from bta.knowledge import business
    db.init()
    agent, _ = agent_and_role()
    try:
        if args.action == "list":
            for cs in business.change_sets(agent.customer_id):
                print(f"{cs['id']}  {cs['status']:18} {len(cs['items'])} change(s), requested by {cs['requested_by']}")
        elif args.action == "show":
            _show_change_set(args.id)
        elif args.action == "apply":
            business.apply(args.id, args.user)
            print(f"Applied {args.id}")
        elif args.action == "reject":
            business.reject(args.id, args.user)
            print(f"Rejected {args.id}")
        elif args.action == "undo":
            business.undo(args.id, args.user)
            print(f"Undid {args.id}")
    except business.BusinessError as e:
        sys.exit(f"Refused: {e}")


def cmd_resume(args) -> None:
    from bta import db
    from bta.engine import orchestrator
    from bta.engine import report
    db.init()
    try:
        orchestrator.request_resume(args.run_id, args.user)
    except orchestrator.PromptRejected as e:
        sys.exit(f"Rejected: {e}")
    print(report.as_text(asyncio.run(orchestrator.execute(args.run_id))))


def cmd_report(args) -> None:
    from bta import db
    from bta.engine import questions, review
    from bta.engine import report
    db.init()
    questions.expire()
    review.expire()  # TE-2.13
    run = db.get_run(args.run_id)
    if not run:
        sys.exit("No such run")
    print(report.as_text(run["report"]) if run["report"] else f"Run status: {run['status']}")
    if args.subtasks:  # UO-1.8: per subtask, what it was told and what it did
        for s in db.subtasks(args.run_id):
            print(f"\nSubtask {s['idx'] + 1} ({s['kind']}, {s['site_id'] or s['service_id'] or 'code'}): {s['status']}, "
                  f"attempts {s['attempts'] or 0}\n  Goal: {s['goal']}")
            if s["instruction"]:
                print("  Instruction:\n    " + s["instruction"].replace("\n", "\n    "))
            print(f"  Output: {json.dumps(s['output'])[:1500] if s['output'] is not None else '(none)'}")
            print(f"  Knowledge: {s['knowledge_entries_used'] or []}  Records: {s['records_used'] or []}")
    for e in db.events(args.run_id):
        if args.log and e["type"] != "error_trace":
            print(f"  [{e['type']}] {e['detail']}")


def cmd_creds(args) -> None:
    """Admin provisioning into the secrets store (CR-1.1). Users enter manual credentials in the UI (CR-1.3)."""
    from bta import db
    from bta.accounts import credentials
    db.init()
    agent, _ = agent_and_role(args.agent)
    if args.action == "list":
        for site, p in site_profiles().items():
            if p.login_config is None:
                continue
            for label in credentials.accounts(agent.id, site) or [""]:  # CR-1.1a: one line per login
                ref = credentials.ref(agent.id, credentials.key(site, label))
                name = f"{site} ({label})" if label else site
                print(f"{name:24} {'missing' if not ref else ref['source'] + ' / ' + ref['status']}")
    elif args.action == "set":
        if args.site not in site_profiles():
            import difflib
            close = difflib.get_close_matches(args.site or "", list(site_profiles()), n=1, cutoff=0.5)
            sys.exit(f"Unknown site {args.site}" + (f"; did you mean {close[0]}?" if close else
                                                    f". Sites: {', '.join(site_profiles())}"))
        key = credentials.key(args.site, args.account)
        username = input("Username: ")
        password = getpass.getpass("Password: ")
        totp = getpass.getpass("TOTP secret (blank if none): ") or None
        credentials.save(agent.id, key, username, password, totp, "store", "admin-cli")
        print(f"Saved credentials for {args.site}" + (f" (login '{args.account}')" if args.account else ""))
    elif args.action == "delete":
        credentials.delete(agent.id, credentials.key(args.site, args.account), "admin-cli")
        print(f"Deleted credentials for {args.site}" + (f" (login '{args.account}')" if args.account else ""))
    elif args.action == "seed-sandbox":
        from sandbox.app import FAKE_CREDENTIALS
        for site, c in FAKE_CREDENTIALS.items():
            credentials.save(agent.id, site, c["username"], c["password"], c["totp_secret"], "store", "sandbox-seed")
        print("Stored the sandbox's fake credentials for: " + ", ".join(FAKE_CREDENTIALS))


def cmd_channel(args) -> None:
    """CH-1.4/1.5: connect and check the agent's channels. Secrets are typed at hidden prompts, never passed as args."""
    from bta import db
    from bta.accounts import channels
    from bta.config import BUILT_CHANNELS
    db.init()
    agent, _ = agent_and_role(args.agent)
    if args.action == "list":
        for a in channels.accounts(agent.id):
            print(f"{a['type']:6} {a['backend']:6} {a['address']}  ({a['status']})")
        return
    if args.type not in BUILT_CHANNELS:
        sys.exit(f"The {args.type} channel isn't supported yet (CH-1.2)")
    if args.action == "check":
        try:
            print(f"Connected to {channels.check(agent.id, args.type)}")
            channels.set_status(agent.id, args.type, "ok")
        except Exception as e:
            channels.set_status(agent.id, args.type, "failing")
            sys.exit(f"Check failed: {type(e).__name__}: {e}")
        return
    if args.backend == "imap":  # TODO(OQ-7): the production email backend isn't chosen yet
        print("Sign-in details for the AGENT's mailbox, not your own. For Gmail, use an app password.")
        address = input("Email address: ").strip()
        password = getpass.getpass("App password: ").replace(" ", "")
        channels.save_account(agent, args.type, "imap", address, {"host": args.host, "password": password},
                              "admin-cli")
    else:  # CH-2.4: Gmail through the customer's connected Google account (doc 10)
        from bta.accounts import connected
        acct = connected.account(agent.customer_id, "google")
        if not acct:
            sys.exit("Connect the Google account first: uv run bta connect google --client-secrets <file>")
        channels.save_account(agent, args.type, "gmail", acct["account"], {}, "admin-cli")
    print(f"Saved the agent's {args.type} channel. Checking it...")
    print(f"Connected to {channels.check(agent.id, args.type)}")


def cmd_review(args) -> None:
    """TE-2.13: export the suggestions to a CSV, tick or correct rows in it, and approve; the run then goes on with
    the approved rows only."""
    import asyncio
    from collections import Counter
    from bta import db
    from bta.engine import orchestrator, report, review
    db.init()
    review.expire()
    r = review.get(args.run_id)
    if r is None:
        sys.exit("This run has no review.")
    try:
        if args.action == "show":
            rows = r["review_rows"] or []
            ticked = sum(1 for row in rows if review._default_approve(row))
            print(f"Review of run {args.run_id}, subtask {r['subtask_idx'] + 1}: {r['status']}, {len(rows)} row(s), "
                  f"{ticked} ticked (every label has a source).")
            for col in sorted({k for row in rows for k in review.label_sources(row)}):
                print(f"  {col[:-7]}: " + ", ".join(f"{k or 'unlabeled'} {n}" for k, n in
                                                     Counter(row[col] for row in rows).most_common()))
            print(f"Export: uv run bta review export {args.run_id} review.csv")
        elif args.action == "export":
            if not args.file:
                sys.exit("Give a file name: bta review export <run> review.csv")
            Path(args.file).write_text(review.as_csv(args.run_id), encoding="utf-8")
            print(f"Wrote {args.file}. In the '{review.APPROVE}' column, 'yes' approves a row; correct any value in "
                  f"place; leave it empty to drop the row. Then: uv run bta review approve {args.run_id} {args.file}")
        elif args.action == "approve":
            if args.file and not Path(args.file).is_file():
                sys.exit(f"No file at {args.file}. Export it first: uv run bta review export {args.run_id} {args.file}")
            text = Path(args.file).read_text(encoding="utf-8") if args.file else None
            n = review.approve(args.run_id, args.user, text, all_ticked=args.ticked)
            print(f"Approved {n} row(s). Going on with them...")
            print(report.as_text(asyncio.run(orchestrator.execute(args.run_id))))
            if review.remaining(args.run_id):
                print(f"{review.remaining(args.run_id)} approved row(s) are left for follow-up runs. Check this batch, "
                      f"then: uv run bta review next {args.run_id}")
        elif args.action == "next":
            new, n = review.next_batch(args.run_id, args.user)
            print(f"Run {new} writes the next {n} approved row(s)...")
            print(report.as_text(asyncio.run(orchestrator.execute(new))))
            left = review.remaining(args.run_id)
            print(f"{left} approved row(s) left. Check this batch, then: uv run bta review next {args.run_id}" if left
                  else "Every approved row has been written.")
        else:
            review.reject(args.run_id, args.user)
            print("Rejected; nothing was written.")
    except review.ReviewRejected as e:
        sys.exit(str(e))


def cmd_conversation(args) -> None:
    """CV-1: register a member's email or number (CV-1.1), connect the agent's number (SM-1.1), or read the agent's
    mailbox or texts and answer the team (CV-1.2 to CV-1.9)."""
    import time
    from bta import db
    from bta.accounts import conversation, imessage, texting
    db.init()
    if args.action == "texts":
        if not args.number:
            sys.exit("Usage: bta conversation texts --number <the number signed in to Messages on this Mac>")
        try:
            print(f"Connected {texting.connect(args.number)} as the agent's number. Next: "
                  "bta conversation member <user> --phone <their number>")
        except (texting.TextingError, imessage.MessagesError) as e:
            sys.exit(str(e))
        return
    if args.action == "member":
        if args.user and args.phone:
            try:
                texting.ask_to_confirm(args.user, args.phone)
            except (texting.TextingError, imessage.MessagesError) as e:
                sys.exit(str(e))
            print(f"Texted a code to {args.phone}. It's {args.user}'s number once they text the code back within 15 "
                  "minutes, while `bta conversation listen --texts` runs.")
            return
        if not (args.user and args.email):
            sys.exit("Usage: bta conversation member <user> <email>, or bta conversation member <user> --phone <number>")
        conversation.set_member_email(args.user, args.email)
        print(f"{args.user} gets the agent's questions and reports by email, and can email it tasks.")
        return
    while True:
        try:
            touched = texting.poll() if args.texts else conversation.poll()
        except (texting.TextingError, imessage.MessagesError) as e:
            sys.exit(str(e))
        for run_id in touched:
            print(f"Handled a message for run {run_id}")
        if args.once:
            return
        time.sleep(args.interval)


def cmd_connect(args) -> None:
    """CA-1.1/1.4: connect or check the customer's Google account. The token never appears on screen."""
    from bta import db
    from bta.accounts import connected
    db.init()
    agent, _ = agent_and_role()
    if args.action == "twilio":  # SM-1.1: read from the owner's file, straight to the secrets store; never shown
        if not args.env_file or not os.path.isfile(args.env_file):
            sys.exit("Pass --env-file <file>: the .env file holding the Twilio values")
        values, source = connected.env_values(args.env_file)
        if args.live:
            values["test_to"], source["test_to"] = "", "--live"
        labels = {"account_sid": "account SID (starts AC)", "auth_token": "auth token",
                  "api_key": "API key SID (starts SK)", "api_secret": "API key secret",
                  "from": "sending number (your Twilio number)",
                  "test_to": "test number (your own mobile; every text goes there while testing)"}
        for k, label in labels.items():
            kind = f", starts {values[k][:2]}" if k in ("account_sid", "api_key") and values.get(k) else ""
            print(f"  {label}: " + (f"from {source[k]}{kind}" if source.get(k) else "not found"))
        missing = [k for k in connected.twilio_missing(values) if not (k == "test_to" and args.live)]
        if values.get("account_sid", "").startswith("SK"):  # an API key's SID where the account SID belongs
            values["api_key"], values["account_sid"] = values["account_sid"], ""
            missing = ["account_sid"] + [k for k in missing if k != "account_sid"]
        if missing:
            names = ", ".join(sorted(connected.env_file(args.env_file)))
            hints = {"account_sid": "AC...", "auth_token": "...", "api_key": "SK...", "api_secret": "...",
                     "from": "+1 and ten digits", "test_to": "+1 and ten digits"}
            sys.exit(f"Variables in the file: {names or 'none'}.\nAdd to the file: "
                     + ", ".join(f"{connected.TWILIO_NAMES[k][0]}={hints[k]}" for k in missing)
                     + ", then run this again.")
        try:
            acct = connected.connect_twilio(agent, values, "admin-cli")
        except connected.NotConnected as e:
            sys.exit(f"Not connected: {e}")
        print(f"Connected Twilio, sending from {acct['account']}"
              + (". Every text goes to your test number." if values.get("test_to") else ". Texts go to their recipients."))
        return
    if args.action == "google":
        if not args.client_secrets or not os.path.isfile(args.client_secrets):
            sys.exit("Pass --client-secrets <file>: the OAuth client JSON (Desktop app type) from the Google Cloud "
                     "console > APIs & Services > Credentials")
        print("A browser will open on Google's consent screen. Sign in as the customer's Google account and allow "
              "read-only Gmail and Sheets access.")
        try:
            acct = connected.connect_google(agent, args.client_secrets, "admin-cli")
        except connected.NotConnected as e:
            sys.exit(str(e))
        print(f"Connected {acct['account']} ({acct['scopes']})")
        return
    acct = connected.account(agent.customer_id, "google")
    if not acct:
        sys.exit("No Google account connected")
    try:
        print(f"Connected to {connected.check_google(agent)} ({acct['scopes']})")
    except Exception as e:
        sys.exit(f"Check failed: {type(e).__name__}: {e}")


def cmd_tool(args) -> None:
    """TL-1.3: run one operation by hand, outside a run, to test it. Checked like a planned step (TL-1.2)."""
    from bta import db
    from bta.tools import executor as tools
    from bta.config import service_profiles
    db.init()
    agent, role = agent_and_role()
    if args.action == "list":
        for p in service_profiles().values():
            for name, op in p.operations.items():
                print(f"{p.id} {name} ({op.action_type}): {', '.join(op.args)}")
        return
    kwargs = dict(a.split("=", 1) for a in args.args)
    errors = tools.check(role, args.service, args.operation, kwargs)
    if errors:
        sys.exit("Rejected: " + "; ".join(errors))
    try:
        print(json.dumps(tools.run(agent, args.service, args.operation, kwargs, None), indent=1))
    except Exception as e:
        sys.exit(f"{type(e).__name__}: {e}")


def start_sandbox_thread(port: int = 8001) -> None:
    import uvicorn
    from sandbox.app import app
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()


def cmd_sandbox(args) -> None:
    import uvicorn
    from sandbox.app import app
    print(f"Sandbox sites: http://ledger.localhost:{args.port}  http://billing.localhost:{args.port}")
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


def cmd_serve(args) -> None:
    import uvicorn
    from bta.web.app import app
    if args.with_sandbox:
        start_sandbox_thread()
        print("Sandbox sites: http://ledger.localhost:8001  http://billing.localhost:8001")
    print(f"Browser Task Agent UI: http://127.0.0.1:{args.port}")
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


def cmd_eval(args) -> None:
    from evals.harness import main as eval_main
    eval_main(mode=args.mode, case_ids=args.case, start_sandbox=not args.external_sandbox)


def cmd_metrics(args) -> None:
    from bta import db
    from bta.engine import metrics
    db.init()
    print(json.dumps(metrics.compute(), indent=2))


def cmd_hash_password(args) -> None:
    from bta.web.auth import hash_password
    print(hash_password(getpass.getpass("New password: ")))


def _co_outcome(run_id: str, rep: dict) -> None:
    if rep.get("status") == "waiting_for_answer":
        print("The coordinator has questions:")
        for i, q in enumerate(rep["questions"]):
            print(f"  {i + 1}. {q}")
        print(f"Answer with: uv run bta co answer {run_id}")
    else:
        print(json.dumps(rep, indent=2, ensure_ascii=False, default=str))
    print(f"Full log: uv run bta co log {run_id} [--html FILE]")


def cmd_co(args) -> None:
    """The coordinator and its subagents: run a task, answer its questions, or print everything a run kept."""
    from bta import db
    from bta.coordinator import logview, loop
    from bta.engine import orchestrator
    db.init()
    if args.action == "run":
        try:
            run_id = loop.submit(args.text, args.user, hold_writes=args.hold_writes)
        except orchestrator.PromptRejected as e:
            sys.exit(f"Rejected: {e}")
        print(f"Run {run_id} started (coordinator)")
        _co_outcome(run_id, asyncio.run(loop.execute(run_id)))
    elif args.action == "answer":
        q = db.one("SELECT * FROM questions WHERE run_id = ? AND answers IS NULL ORDER BY id DESC LIMIT 1", args.text)
        if q is None:
            sys.exit("This run isn't waiting for answers.")
        answers = []
        for i, item in enumerate(q["items"]):
            print(f"{i + 1}. {item['text']}")
            answers.append(input("   Answer: ").strip())
        loop.answer(args.text, answers)
        _co_outcome(args.text, asyncio.run(loop.execute(args.text)))
    elif args.action == "resume":
        try:
            loop.resume(args.text)
        except ValueError as e:
            sys.exit(str(e))
        _co_outcome(args.text, asyncio.run(loop.execute(args.text)))
    elif args.action == "log":
        if args.html:
            Path(args.html).write_text(logview.page(args.text))
            print(f"Wrote {args.html}")
        else:
            print(logview.text(args.text))


def main() -> None:
    _quiet_browser_use()
    p = argparse.ArgumentParser(prog="bta", description="Browser Task Agent MVP")
    sub = p.add_subparsers(required=True)

    s = sub.add_parser("run", help="run a task prompt end to end")
    s.add_argument("prompt")
    s.add_argument("--user", default="alice")
    s.add_argument("--agent", help="the agent to send it to (default: the first in config/agent.yaml)")
    s.set_defaults(fn=cmd_run)

    s = sub.add_parser("co", help="the coordinator and its subagents: run a task, answer, resume, or print its log")
    s.add_argument("action", choices=["run", "answer", "resume", "log"])
    s.add_argument("text", help="run: the task in the requester's words; answer, resume, log: the run id")
    s.add_argument("--user", default="alice")
    s.add_argument("--hold-writes", action="store_true",
                   help="run: act subagents go as far as the final submit and stop there; nothing is written")
    s.add_argument("--html", help="log: write the log as an HTML page to this file")
    s.set_defaults(fn=cmd_co)

    s = sub.add_parser("browse", help="run one browse subtask written by hand, as the planner would hand it to the "
                                      "browser agent (read only)")
    s.add_argument("site")
    s.add_argument("goal")
    s.add_argument("--approach", help="how the browser agent works: pages in order, how to read each (TE-2.1b)")
    s.add_argument("--field", action="append", help="an output field: name, name:number or name? (optional); repeatable")
    s.add_argument("--success", help="success criteria (default: the goal is done)")
    s.add_argument("--login", help="the site login to use, for a site with several")
    s.add_argument("--show", action="store_true", help="print the task text the browser agent gets, and stop")
    s.add_argument("--user", default="alice")
    s.add_argument("--agent", help="the agent to send it to (default: the first in config/agent.yaml)")
    s.set_defaults(fn=cmd_browse)

    s = sub.add_parser("answer", help="answer a waiting run's questions (TE-2.3a)")
    s.add_argument("run_id")
    s.add_argument("--user", default="alice")
    s.set_defaults(fn=cmd_answer)

    s = sub.add_parser("retry", help="rerun one subtask of a stopped run, and those after it (TE-5.7)")
    s.add_argument("run_id")
    s.add_argument("subtask", type=int, help="the subtask's number, from 1")
    s.add_argument("--user", default="alice")
    s.set_defaults(fn=cmd_retry)

    s = sub.add_parser("replan", help="re-plan one failed subtask of a stopped run (TE-5.8)")
    s.add_argument("run_id")
    s.add_argument("subtask", type=int, help="the subtask's number, from 1")
    s.add_argument("--user", default="alice")
    s.set_defaults(fn=cmd_replan)

    s = sub.add_parser("records", help="business knowledge records and proposals (doc 11)")
    s.add_argument("action", choices=["list", "history", "import", "onboarding"],
                   help="onboarding: what the checklist still lacks, per group record (BK-6.3, BK-6.4)")
    s.add_argument("--collection")
    s.add_argument("--record", help="record id, for history")
    s.add_argument("--file", help="CSV or YAML file, for import (BK-1.3)")
    s.add_argument("--user", default="mgr")
    s.set_defaults(fn=cmd_records)

    s = sub.add_parser("files", help="the customer's file store: add, list, get (FS-1)")
    s.add_argument("action", choices=["add", "list", "get"])
    s.add_argument("path", nargs="?", help="add: the file to add; get: where to save it")
    s.add_argument("--name", help="its name in the store (add: defaults to the file's name; get: required)")
    s.add_argument("--user", default="admin")
    s.set_defaults(fn=cmd_files)

    s = sub.add_parser("export", help="download all knowledge and files as one zip (BK-8.1)")
    s.add_argument("path", help="the zip to write")
    s.set_defaults(fn=cmd_export)

    s = sub.add_parser("import", help="import a knowledge export into an empty install (BK-8.2)")
    s.add_argument("path", help="the zip made by `bta export` or the Admin screen")
    s.set_defaults(fn=cmd_import)

    s = sub.add_parser("lessons", help="what runs learned about how the business works, kept for later runs")
    s.add_argument("words", nargs="?", default="", help="only the lessons matching these words")
    s.set_defaults(fn=cmd_lessons)

    s = sub.add_parser("changes", help="business knowledge change sets: review, apply, reject, undo (BK-5)")
    s.add_argument("action", choices=["list", "show", "apply", "reject", "undo"])
    s.add_argument("id", nargs="?")
    s.add_argument("--user", default="mgr")
    s.set_defaults(fn=cmd_changes)

    s = sub.add_parser("resume", help="resume a stopped run from its checkpoint (TE-5.4)")
    s.add_argument("run_id")
    s.add_argument("--user", default="alice")
    s.set_defaults(fn=cmd_resume)

    s = sub.add_parser("report", help="print a run's report")
    s.add_argument("run_id")
    s.add_argument("--log", action="store_true", help="also print the step log")
    s.add_argument("--subtasks", action="store_true", help="also print each subtask's instruction and output (UO-1.8)")
    s.set_defaults(fn=cmd_report)

    s = sub.add_parser("creds", help="manage credentials in the secrets store")
    s.add_argument("action", choices=["list", "set", "delete", "seed-sandbox"])
    s.add_argument("site", nargs="?")
    s.add_argument("--account", help="a label for one of the site's several logins, e.g. 'Owner A' (CR-1.1a)")
    s.add_argument("--agent", help="the agent whose login it is (default: the first in config/agent.yaml)")
    s.set_defaults(fn=cmd_creds)

    s = sub.add_parser("channel", help="the agent's channels for verification codes (doc 09)")
    s.add_argument("action", choices=["connect", "check", "list"])
    s.add_argument("type", nargs="?", default="email", choices=["email", "sms", "slack", "teams"])
    s.add_argument("--backend", choices=["imap", "gmail"], default="imap")
    s.add_argument("--host", default="imap.gmail.com", help="IMAP host for the imap backend")
    s.add_argument("--agent", help="the agent whose channel it is (default: the first in config/agent.yaml)")
    s.set_defaults(fn=cmd_channel)

    s = sub.add_parser("review", help="review a run's suggestions before anything is written (TE-2.13)")
    s.add_argument("action", choices=["show", "export", "approve", "next", "reject"])
    s.add_argument("run_id")
    s.add_argument("file", nargs="?", help="export: where to write the CSV; approve: the edited CSV")
    s.add_argument("--ticked", action="store_true", help="approve: the ticked rows as they are, without a file")
    s.add_argument("--user", default="mgr")
    s.set_defaults(fn=cmd_review)

    s = sub.add_parser("conversation", help="the team's conversation with the agent by email or text (doc 09 CV-1)")
    s.add_argument("action", choices=["member", "listen", "texts"])
    s.add_argument("user", nargs="?", help="member: the user id")
    s.add_argument("email", nargs="?", help="member: their email address (the preferred channel)")
    s.add_argument("--phone", help="member: their mobile number; a code is texted to it to confirm (CV-1.1)")
    s.add_argument("--number", help="texts: the number signed in to Messages on this Mac, the agent's number")
    s.add_argument("--texts", action="store_true", help="listen: texts through Messages on this Mac, not email")
    s.add_argument("--once", action="store_true", help="listen: one pass, then stop")
    s.add_argument("--interval", type=int, default=20, help="listen: seconds between passes")
    s.set_defaults(fn=cmd_conversation)

    s = sub.add_parser("connect", help="connect the customer's Google account by OAuth consent (doc 10), or Twilio "
                                       "for texts (SM-1.1)")
    s.add_argument("action", choices=["google", "twilio", "check"])
    s.add_argument("--client-secrets", help="OAuth client JSON (Desktop app type) for `connect google`")
    s.add_argument("--env-file", help="for `connect twilio`: a .env file holding the Twilio values (read, never shown)")
    s.add_argument("--live", action="store_true", help="for `connect twilio`: texts go to their real recipients; "
                                                       "without it a test number gets every text")
    s.set_defaults(fn=cmd_connect)

    s = sub.add_parser("tool", help="run one tool operation by hand, to test a service step by step (doc 10)")
    s.add_argument("action", choices=["run", "list"])
    s.add_argument("service", nargs="?")
    s.add_argument("operation", nargs="?")
    s.add_argument("args", nargs="*", help="name=value arguments")
    s.set_defaults(fn=cmd_tool)

    s = sub.add_parser("sandbox", help="serve the sandbox sites")
    s.add_argument("--port", type=int, default=8001)
    s.set_defaults(fn=cmd_sandbox)

    s = sub.add_parser("serve", help="serve the web UI")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--with-sandbox", action="store_true", help="also serve the sandbox sites on :8001")
    s.set_defaults(fn=cmd_serve)

    s = sub.add_parser("eval", help="run the eval set (EV-1 to EV-5)")
    s.add_argument("--mode", choices=["engine", "baseline"], default="engine")
    s.add_argument("--case", action="append", help="run only this case id (repeatable)")
    s.add_argument("--external-sandbox", action="store_true", help="use a sandbox that's already running")
    s.set_defaults(fn=cmd_eval)

    s = sub.add_parser("metrics", help="print run metrics (NF-4)")
    s.set_defaults(fn=cmd_metrics)

    s = sub.add_parser("hash-password", help="hash a password for config/users.yaml")
    s.set_defaults(fn=cmd_hash_password)

    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
