# Browser Task Agent (MVP)

A browser agent that carries out defined tasks on a small set of sites, unsupervised, like a limited employee.
The only input to a run is the task prompt. The spec is in [`docs/`](docs/). Choices made where the spec was
ambiguous are in [`DECISIONS.md`](DECISIONS.md).

Browser Use (pinned to 0.13.11) is the page engine. Around it, this repo adds a planner, a deterministic plan
validator, a deterministic login runner (with TOTP), map-then-fill forms, an independent verifier, guardrails
(action rules, allowlist, loop detection, budgets, injection defence, redaction), checkpoints with resume, user
knowledge with a deterministic formula engine, reports, and a six-screen web UI.

## Run it locally

Prerequisites: [uv](https://docs.astral.sh/uv/), Chromium (`uvx playwright install chromium` if you don't have
it), and Google Cloud application-default credentials with access to Vertex AI in `fb-data-science-dev`.

```bash
gcloud auth application-default login       # once; the models run on Vertex AI (config/settings.yaml)
uv sync                                     # creates .venv with pinned dependencies
uv run bta creds seed-sandbox               # stores the sandbox's FAKE credentials in the local secrets store
uv run bta serve --with-sandbox             # UI on http://127.0.0.1:8000, sandbox sites on :8001
```

Sign in at http://127.0.0.1:8000 as one of the local dev users. Their passwords are fake:

| User | Password | Role |
|---|---|---|
| `alice` | `dev-alice` | user |
| `mgr` | `dev-mgr` | manager (the agent's manager; receives reports and login-failure notices) |
| `admin` | `dev-admin` | admin (Admin screen, kill switch, knowledge audit) |

Try these prompts on the **New task** screen:

- `From Ledger, list all invoices with status Overdue, with invoice number, client and net amount.`
- `In Billing, add a charge for Globex against invoice INV-1003 for 6.00, project code OPS-200, charge date 10/21/2026.`
- Add a formula on the **Knowledge** screen (e.g. *"Late fee = 3% of net amount if more than 30 days overdue,
  otherwise 0"*), then: `Apply my late fee formula to the overdue Ledger invoices and post each fee as a charge in
  Billing against its invoice, project code OPS-114, date 10/20/2026.`

You can open the sandbox sites in your own browser at http://ledger.localhost:8001 and
http://billing.localhost:8001 to see what the agent did. Billing emails a 6-digit sign-in code; read it from the
sandbox's fake inbox at http://127.0.0.1:8001/__sandbox/mailbox.

### Emailed sign-in codes on real sites

A site profile with `mfa_type: email_code` has its sign-in code read from the agent's company Gmail inbox by code,
never by the LLM (LG-1.4a). To use the real inbox instead of the sandbox's:

1. A Google Workspace admin creates an OAuth client (Desktop app type) with the Gmail API enabled.
2. `uv run bta mailbox connect --client-secrets client.json` and sign in as the **agent's** account. The read-only
   token goes into the secrets store.
3. Set `email_code_mailbox: gmail` in the site's profile (or `mailbox.backend: gmail` in `config/settings.yaml` for
   every site without its own setting), then `uv run bta mailbox check`.

### From the command line (no UI)

```bash
uv run bta sandbox &                                       # sandbox sites on :8001
uv run bta run "From Ledger, list the overdue invoices with client and net amount." --user alice
uv run bta report <run_id> --log                           # report and step log
uv run bta resume <run_id> --user alice                    # resume a stopped run from its checkpoint
uv run bta creds list | set <site> | delete <site>         # admin provisioning into the secrets store
uv run bta mailbox connect | check                         # the agent's Gmail, for emailed codes
uv run bta metrics                                         # NF-4 metrics
```

## Evals (Phase 1 baseline and EV-1 to EV-5)

```bash
uv run bta eval --mode baseline     # raw Browser Use on the whole eval set (EV-3)
uv run bta eval --mode engine       # this system on the whole eval set
uv run bta eval --case T3-a         # any single case (repeatable)
```

The cases are in `evals/cases.yaml`: 5 variants per launch task, plus negative and knowledge cases (EV-1, EV-2,
EV-2a). Each run is scored against the sandbox's ground truth, and results are written to `evals/results/`. Re-run
the full set on every change to prompts, models, rules, or site profiles (EV-4).

## Tests

```bash
uv run pytest            # ~100 tests, named by requirement ID; uses a fake LLM, a headless browser, and a private sandbox
```

## Layout

| Path | What |
|---|---|
| `config/` | `settings.yaml` (models, budgets, thresholds), `agent.yaml` (agent, role, limits), `sites/*.yaml` (site profiles), `users.yaml` |
| `bta/orchestrator.py` | Execution flow: plan → validate → session check → execute/verify/checkpoint → report |
| `bta/planner.py`, `bta/validator.py` | LLM planner and the deterministic plan validator |
| `bta/login.py`, `bta/credentials.py` | Deterministic login runner, and the credential service (encrypted store, TOTP, audit) |
| `bta/executor.py`, `bta/guardrails.py` | Browser Use wrapper (`GuardedTools`), action classification, allowlist, loop detection |
| `bta/formfill.py`, `bta/verifier.py` | Map-then-fill, and the independent verifier |
| `bta/knowledge.py` | Per-user versioned knowledge, and the deterministic formula engine |
| `bta/web/` | The six screens (FastAPI + Jinja, server-rendered) |
| `sandbox/` | Local stand-ins for the launch sites (`TODO(OQ-1)`) |
| `evals/` | Eval set and harness |

Change the agent's role, limits, or site profiles through reviewed commits. Git history is the audit log
(GA-1.5, SP-1.3).
