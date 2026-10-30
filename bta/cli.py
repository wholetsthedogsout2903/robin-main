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


def cmd_mailbox(args) -> None:
    """LG-1.4a: connect the agent's company Gmail account (read-only) for emailed sign-in codes."""
    from bta import credentials, db
    from bta.mailbox import GMAIL_SCOPES
    db.init()
    agent, _ = agent_and_role()
    if args.action == "connect":
        if not args.client_secrets:
            sys.exit("Pass --client-secrets <OAuth client JSON> from the Google Cloud console (Desktop app type)")
        if not os.path.isfile(args.client_secrets):
            sys.exit(f"{args.client_secrets} not found. Download the OAuth client JSON (Desktop app type) from the "
                     "Google Cloud console > APIs & Services > Credentials, then pass its path.")
        from google_auth_oauthlib.flow import InstalledAppFlow
        print("A browser will open. Sign in as the AGENT's Google account, not your own.")
        creds = InstalledAppFlow.from_client_secrets_file(args.client_secrets, GMAIL_SCOPES).run_local_server(port=0)
        credentials.save_mailbox_token(agent.id, json.loads(creds.to_json()), "admin-cli")
        print("Saved the agent's mailbox token")
    elif args.action == "check":
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2.credentials import Credentials
        token = credentials.mailbox_token(agent.id, None)
        if not token:
            sys.exit("No mailbox token stored; run `bta mailbox connect`")
        r = AuthorizedSession(Credentials.from_authorized_user_info(token, GMAIL_SCOPES)).get(
            "https://gmail.googleapis.com/gmail/v1/users/me/profile", timeout=10)
        print(f"Connected to {r.json()['emailAddress']}" if r.ok else f"Gmail returned HTTP {r.status_code}")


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

    s = sub.add_parser("mailbox", help="connect the agent's Gmail for emailed sign-in codes (LG-1.4a)")
    s.add_argument("action", choices=["connect", "check"])
    s.add_argument("--client-secrets", help="OAuth client JSON (Desktop app) for `connect`")
    s.set_defaults(fn=cmd_mailbox)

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
