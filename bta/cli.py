"""Command line: the Phase 2 engine as a script, plus credentials, sandbox, evals, and the web UI."""

import argparse
import asyncio
import getpass
import json
import os
import sys
import threading

from bta.config import ROOT, agent_and_role, site_profiles

sys.path.insert(0, str(ROOT))  # sandbox/ and evals/ live next to the package


def _quiet_browser_use() -> None:
    os.environ.setdefault("BROWSER_USE_LOGGING_LEVEL", "result")  # Browser Use's own level: final results and errors


def cmd_run(args) -> None:
    from bta import db, orchestrator, report
    db.init()
    try:
        run_id = orchestrator.submit(args.prompt, args.user)
    except orchestrator.PromptRejected as e:
        sys.exit(f"Rejected: {e}")
    print(f"Run {run_id} started")
    rep = asyncio.run(orchestrator.execute(run_id))
    print(report.as_text(rep))


def cmd_resume(args) -> None:
    from bta import db, orchestrator, report
    db.init()
    try:
        orchestrator.request_resume(args.run_id, args.user)
    except orchestrator.PromptRejected as e:
        sys.exit(f"Rejected: {e}")
    print(report.as_text(asyncio.run(orchestrator.execute(args.run_id))))


def cmd_report(args) -> None:
    from bta import db, report
    db.init()
    run = db.get_run(args.run_id)
    if not run:
        sys.exit("No such run")
    print(report.as_text(run["report"]) if run["report"] else f"Run status: {run['status']}")
    for e in db.events(args.run_id):
        if args.log and e["type"] != "error_trace":
            print(f"  [{e['type']}] {e['detail']}")


def cmd_creds(args) -> None:
    """Admin provisioning into the secrets store (CR-1.1). Users enter manual credentials in the UI (CR-1.3)."""
    from bta import credentials, db
    db.init()
    agent, _ = agent_and_role()
    if args.action == "list":
        for site in site_profiles():
            ref = credentials.ref(agent.id, site)
            print(f"{site:10} {'missing' if not ref else ref['source'] + ' / ' + ref['status']}")
    elif args.action == "set":
        if args.site not in site_profiles():
            sys.exit(f"Unknown site {args.site}")
        username = input("Username: ")
        password = getpass.getpass("Password: ")
        totp = getpass.getpass("TOTP secret (blank if none): ") or None
        credentials.save(agent.id, args.site, username, password, totp, "store", "admin-cli")
        print(f"Saved credentials for {args.site}")
    elif args.action == "delete":
        credentials.delete(agent.id, args.site, "admin-cli")
        print(f"Deleted credentials for {args.site}")
    elif args.action == "seed-sandbox":
        from sandbox.app import FAKE_CREDENTIALS
        for site, c in FAKE_CREDENTIALS.items():
            credentials.save(agent.id, site, c["username"], c["password"], c["totp_secret"], "store", "sandbox-seed")
        print("Stored the sandbox's fake credentials for: " + ", ".join(FAKE_CREDENTIALS))


def cmd_channel(args) -> None:
    """CH-1.4/1.5: connect and check the agent's channels. Secrets are typed at hidden prompts, never passed as args."""
    from bta import channels, db
    from bta.config import BUILT_CHANNELS
    db.init()
    agent, _ = agent_and_role()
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
        from bta import connected
        acct = connected.account(agent.customer_id, "google")
        if not acct:
            sys.exit("Connect the Google account first: uv run bta connect google --client-secrets <file>")
        channels.save_account(agent, args.type, "gmail", acct["account"], {}, "admin-cli")
    print(f"Saved the agent's {args.type} channel. Checking it...")
    print(f"Connected to {channels.check(agent.id, args.type)}")


def cmd_connect(args) -> None:
    """CA-1.1/1.4: connect or check the customer's Google account. The token never appears on screen."""
    from bta import connected, db
    db.init()
    agent, _ = agent_and_role()
    if args.action == "google":
        if not args.client_secrets or not os.path.isfile(args.client_secrets):
            sys.exit("Pass --client-secrets <file>: the OAuth client JSON (Desktop app type) from the Google Cloud "
                     "console > APIs & Services > Credentials")
        print("A browser will open on Google's consent screen. Sign in as the customer's Google account and allow "
              "read-only Gmail and Sheets access.")
        acct = connected.connect_google(agent, args.client_secrets, "admin-cli")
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
    from bta import db, tools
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
    from bta import db, metrics
    db.init()
    print(json.dumps(metrics.compute(), indent=2))


def cmd_hash_password(args) -> None:
    from bta.auth import hash_password
    print(hash_password(getpass.getpass("New password: ")))


def main() -> None:
    _quiet_browser_use()
    p = argparse.ArgumentParser(prog="bta", description="Browser Task Agent MVP")
    sub = p.add_subparsers(required=True)

    s = sub.add_parser("run", help="run a task prompt end to end")
    s.add_argument("prompt")
    s.add_argument("--user", default="alice")
    s.set_defaults(fn=cmd_run)

    s = sub.add_parser("resume", help="resume a stopped run from its checkpoint (TE-5.4)")
    s.add_argument("run_id")
    s.add_argument("--user", default="alice")
    s.set_defaults(fn=cmd_resume)

    s = sub.add_parser("report", help="print a run's report")
    s.add_argument("run_id")
    s.add_argument("--log", action="store_true", help="also print the step log")
    s.set_defaults(fn=cmd_report)

    s = sub.add_parser("creds", help="manage credentials in the secrets store")
    s.add_argument("action", choices=["list", "set", "delete", "seed-sandbox"])
    s.add_argument("site", nargs="?")
    s.set_defaults(fn=cmd_creds)

    s = sub.add_parser("channel", help="the agent's channels for verification codes (doc 09)")
    s.add_argument("action", choices=["connect", "check", "list"])
    s.add_argument("type", nargs="?", default="email", choices=["email", "sms", "slack", "teams"])
    s.add_argument("--backend", choices=["imap", "gmail"], default="imap")
    s.add_argument("--host", default="imap.gmail.com", help="IMAP host for the imap backend")
    s.set_defaults(fn=cmd_channel)

    s = sub.add_parser("connect", help="connect the customer's Google account by OAuth consent (doc 10)")
    s.add_argument("action", choices=["google", "check"])
    s.add_argument("--client-secrets", help="OAuth client JSON (Desktop app type) for `connect google`")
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
