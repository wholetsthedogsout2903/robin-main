"""bta: the Browser Task Agent, the first agent of the Limited Employee Platform (docs/00-overview.md).

Layout, by component (docs/01-architecture.md):
  cli.py, config.py, db.py   the CLI, config files (YAML), and SQLite storage, shared by everything
  engine/     plan, validate, execute, verify (doc 02): orchestrator, planner, validator, verifier, report, questions
  browser/    the browser capability (docs 02, 03): Browser Use runtime, guarded executor, form filling, sign-in
  safety/     guardrails and secret handling (doc 05)
  accounts/   credentials, connected accounts, channels and verification codes (docs 03, 09, 10)
  tools/      the tools capability (doc 10): tool executor, PDF operations, the file store
  knowledge/  user knowledge (doc 08) and business knowledge (doc 11)
  web/        the web UI and app access (doc 06)
"""
