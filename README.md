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
it), and access to Gemini, either way below. Pick it with `models.provider` in `config/settings.yaml`.

- **Gemini API key** (simplest from a fresh clone): create a key at https://aistudio.google.com/apikey, set
  `provider: gemini-api`, and `export GEMINI_API_KEY=...` in your shell. Never put the key in a config file.
- **Vertex AI** (`provider: vertex-gemini`): set `project` to a GCP project with Vertex AI enabled, then run
  `gcloud auth application-default login` once.

```bash
uv sync                                     # creates .venv with pinned dependencies
uv run pytest -q                            # optional: the unit tests need no model access (about 20 minutes)
uv run bta creds seed-sandbox               # stores the sandbox's FAKE credentials in the local secrets store
uv run bta serve --with-sandbox             # UI on http://127.0.0.1:8000, sandbox sites on :8001
```

Sign in at http://127.0.0.1:8000 as one of the local dev users. Their passwords are fake:

| User | Password | Role |
|---|---|---|
| `alice` | `dev-alice` | user |
| `mgr` | `dev-mgr` | manager (the agent's manager; receives reports and login-failure notices) |
| `admin` | `dev-admin` | admin (Admin screen, kill switch, knowledge audit) |

**People.** An admin invites people on the **Admin** screen (name, email, role) and sends them the one-time link
it shows. They set a password or continue with Google. For Google sign-in, create an OAuth client of type *Web
application* in Google Cloud with the redirect URI `http://127.0.0.1:8000/auth/google/callback`, download its JSON,
and save it as `data/google_sign_in_client.json` (on a server, in the data folder). Without that file, sign-in is by
password only. Add `email:` to a user in `config/users.yaml` to let them use Google too.

Try these prompts on the **New task** screen:

- `From Ledger, list all invoices with status Overdue, with invoice number, client and net amount.`
- `In Billing, add a charge for Globex against invoice INV-1003 for 6.00, project code OPS-200, charge date 10/21/2026.`
- Add a list (CSV or PDF) under **Knowledge › Business**: the knowledge agent drafts records from it as a change
  set, which you review item by item (keep, correct, or send back with feedback) before anything is saved.
- Add a formula on the **Knowledge** screen (e.g. *"Late fee = 3% of net amount if more than 30 days overdue,
  otherwise 0"*), then: `Apply my late fee formula to the overdue Ledger invoices and post each fee as a charge in
  Billing against its invoice, project code OPS-114, date 10/20/2026.`

You can open the sandbox sites in your own browser at http://ledger.localhost:8001 and
http://billing.localhost:8001 to see what the agent did. Billing emails a 6-digit sign-in code; read it from the
sandbox's fake inbox at http://127.0.0.1:8001/__sandbox/mailbox.

### Verification codes and the agent's channels (doc 09)

Sites ask the agent to "verify it's you" at sign-in or mid-task. The Verification service chooses a channel the agent
can receive on (email; SMS and others aren't supported yet), reads the code from it by code, and types it. The model
never sees the code. A site profile's `verification:` block lists its challenge markers and channels.

Connect the agent's email (the sandbox needs nothing; its sites use a fake inbox):

```bash
uv run bta channel connect email                 # IMAP: asks for the address and an app password (hidden)
uv run bta channel connect email --backend gmail --client-secrets <oauth-client.json>
uv run bta channel check email                   # confirms access without reading any messages
```

For Gmail with IMAP, turn on 2-Step Verification for the agent's account and create an app password at
myaccount.google.com/apppasswords. TODO(OQ-7): the production email backend isn't chosen yet.

### From the command line (no UI)

Runs go through the coordinator and its subagents (`docs/12-coordinator-and-subagents-CO.md`). The planner's
`bta run` below is the earlier flow and still works.

```bash
uv run bta co run "<the task, in the requester's words>" --user mgr   # a coordinated run
uv run bta co run "<task>" --hold-writes                    # act subagents stop at the final submit
uv run bta co answer <run_id>                              # answer its questions; it resumes
uv run bta co resume <run_id>                              # resume a stopped coordinated run
uv run bta co log <run_id> [--html log.html]               # the coordinator's log, turn by turn
uv run bta sandbox &                                       # sandbox sites on :8001
uv run bta run "From Ledger, list the overdue invoices with client and net amount." --user alice
uv run bta run "<task>" --agent <agent-id>                 # send it to another agent in config/agent.yaml
uv run bta report <run_id> --log                           # report and step log
uv run bta resume <run_id> --user alice                    # resume a stopped run from its checkpoint
uv run bta creds list                                      # admin provisioning into the secrets store
uv run bta creds set <site>                                #   (also: uv run bta creds delete <site>)
uv run bta connect google --client-secrets <file>          # the customer's Google account (OAuth consent)
uv run bta connect check                                   # confirms the Google connection
uv run bta export knowledge.zip                            # all knowledge and files (never logins or runs)
uv run bta import knowledge.zip                            #   into an empty install: restore, or move a customer
uv run bta connect twilio --env-file <file>                # texting: reads the keys from a .env file, never shows
                                                           #   them; every text goes to the file's test number
                                                           #   until you connect again with --live
uv run bta channel connect email --backend gmail           # the agent's email channel, for verification codes
uv run bta channel check email
uv run bta tool run google_sheets read_range spreadsheet=<URL> range=<Tab>!A1:Z50   # one tool step by hand
uv run bta metrics                                         # NF-4 metrics
```

## Deploying to Google Cloud

[`infra/README.md`](infra/README.md): Terraform for one private VM reached through an IAP tunnel, how to test it
without a cloud account, deploy it, and tear it down.

## Evals

Workflow evals are real jobs on the real sites, in the `robin-evals` repo next to this one (EV-8): each case is a
coordinated run in a customer's words, with writes held, and the user says yes or no on its result in a dashboard.

The planner's own eval set (Phase 1 baseline and EV-1 to EV-5) is below; it last ran on 2026-10-31.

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
| `bta/engine/orchestrator.py` | Execution flow: plan → validate → session check → execute/verify/checkpoint → report |
| `bta/engine/planner.py`, `bta/engine/validator.py` | LLM planner and the deterministic plan validator |
| `bta/browser/login.py`, `bta/accounts/credentials.py` | Deterministic login runner, and the credential service (encrypted store, TOTP, audit) |
| `bta/browser/executor.py`, `bta/safety/guardrails.py` | Browser Use wrapper (`GuardedTools`), action classification, allowlist, loop detection |
| `bta/browser/formfill.py`, `bta/engine/verifier.py` | Map-then-fill, and the independent verifier |
| `bta/knowledge/user.py` | Per-user versioned knowledge, and the deterministic formula engine |
| `bta/web/` | The six screens (FastAPI + Jinja, server-rendered) |
| `sandbox/` | Local stand-ins for the launch sites (`TODO(OQ-1)`) |
| `evals/` | Eval set and harness |

Change the agent's role, limits, or site profiles through reviewed commits. Git history is the audit log
(GA-1.5, SP-1.3).
