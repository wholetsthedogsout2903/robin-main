# Build Instructions: Browser Task Agent MVP

This repo implements the MVP described in the `0*.md` spec documents. **Build the absolute minimal product that satisfies every P0 requirement, and nothing more.**

## Read order
Start with principles.md (how the agents decide; every doc follows it), then 00-overview, then 01-architecture. Then read 02 and 03, 05, 08, 09, 10 and 11, and finally 04, 06, and 07.

## Scope rules
1. **Build P0 only.** Don't build P1 items or anything listed as out of scope, including stubs, placeholder UI, feature flags, or "future-ready" abstractions for them.
   **Exception: P1 (interface) items.** Their names may appear in config values, enums, and the one interface they
   plug into (e.g. a channel type `sms`, a subtask target kind `agent`). Choosing one must stop the run cleanly with a
   "not supported" report. Don't build anything behind them.
2. **Don't add anything the spec doesn't require.** No extra features, settings, screens, endpoints, or integrations.
3. **When a requirement is ambiguous, choose the simplest reading that satisfies it,** and record the choice in `DECISIONS.md`.
4. **Don't guess answers to the open questions in 07-evaluation-and-rollout-EV-OQ.** Where one blocks work, add a `TODO(OQ-n)` referencing the question number and continue with the simplest placeholder.

## Simplest acceptable implementations
These meet the P0 requirements with the least build effort. Use them unless a requirement explicitly rules them out.

| Area | Minimal approach |
|---|---|
| Deployment | A single service and a single process. No microservices, queues, or workers unless a requirement can't be met without them. Hosted on one VM reached through a private tunnel (`infra/`, doc 01) |
| Storage | SQLite for runs, subtasks, events, knowledge entries, business records and proposals; local disk for screenshots |
| Business knowledge | Collection schemas as YAML in the repo (the industry pack, `config/industries/<industry>/`); records in SQLite; import from CSV or YAML through the admin CLI; the Business tab can come after the CLI |
| Knowledge agent | A second entry in `config/agent.yaml` with its own role; its work runs through the same planner and tool executor as a local `business_knowledge` service. Change sets in SQLite; review and undo from the CLI first |
| Questions | Stored on the run; answered with `bta answer` first, then on the run page. Re-planning with the answers is a fresh planner call; a discover step's answers resume that step (TE-2.16c) |
| Files and PDFs | Files on local disk under `data/files/<customer>/`, indexed in SQLite; PDFs with pypdf |
| Roles, site profiles, limits | YAML files in the repo. Git history provides the audit log and versioning (GA-1.5, SP-1.3). The Admin screen can be read-only views of these files, plus the kill switch |
| Agent count | Agents and roles in config (GA-1.6): task agents (a general one, and narrower ones for one kind of work) and the knowledge agent. A new agent is a config entry, never code. The data model carries customer_id and capabilities (doc 01) |
| Customers | One customer. Records carry customer_id; there's no sign-up or customer switching |
| Channels | Email receive only, behind the channel interface, with the sandbox inbox for tests |
| Connected accounts and tools | Providers connected from the CLI: Google and DocuSign by OAuth, an SMS provider by API keys read from a file. Services as YAML profiles with a few operations each; local services run in-process |
| Secrets | One small interface with a single backend for the chosen secrets store (see open question 2) |
| App access | The simplest role check that separates member and admin, plus "is this agent's manager" (NF-1). Admins invite by a one-time link; password or Google sign-in (NF-1a to NF-1c) |
| UI | Server-rendered pages or one minimal single-page app. robin-site's look (its colors, Fraunces and Inter, the robin-orange dot) in one stylesheet in `base.html`; no framework or component library (user, 2026-12-09) |
| Notifications | In-app only. Email and Slack are P1 |
| Browser | Browser Use, with a pinned version, on a persistent Chromium profile |
| Models | Set in a single config file (NF-7), including the provider: Vertex AI or a Gemini API key from the environment |

## Build order
Follow the phases in 07-evaluation-and-rollout-EV-OQ:

1. Phase 1: the baseline eval harness.
2. Phase 2: the core engine as a CLI script with no UI.
3. Phase 3: guardrails.
4. Phase 4: the UI.
5. Phase 6: verification and the email channel (doc 09).
6. Phase 7: the connected Google account and Google Sheets (doc 10).
7. Phase 8: business knowledge (doc 11), before the utility split's later steps.
8. Phases 8a to 8f: the knowledge agent and industry pack, breakdown and recovery, PDF tools, onboarding (part 1),
   the conversation layer by email (8e-a; SMS, 8e-b, waits for the provider's procurement), DocuSign. Built.
9. Phase 8h: labeling rows (CSV, classify, review before writing, group edits); first workflow Stessa categories.
   Mostly built (doc 07 lists what's left).
10. Phase 8i: discover, then write (doc 02 TE-2.16 to TE-2.16e). Core built.
11. Phase 8j: the coordinator and its subagents (doc 12, `bta co run`). Built 2026-12-05 to 12-08; current. Its
    workflow evals are real jobs in the `robin-evals` repo, judged by the user (EV-8).
12. Phase 8g: planning in stages, for the planner only; likely superseded by 8j.

Don't start UI work until the Phase 2 eval results beat the baseline.

## Engineering rules
- **This is a general platform, not one customer's workflow.** Code, tests and comments in `bta/`, `sandbox/` and
  `tests/` never depend on a specific customer, real site or task (Apartments.com, DTE, a utility split). Those live
  only in config: site and service profiles, roles, and business knowledge (doc 11).
  - When a real site reveals a problem, fix the general behavior (e.g. "an invisible captcha isn't a blocker"), and
    test it on the sandbox sites with neutral fake data.
  - Real sites and customer workflows are checked by live runs and eval cases, not by unit tests.
  - Unit tests check platform guarantees (a write never overwrites, a secret never reaches a prompt), with opaque
    values. They don't model a customer's data: no fake units, bills or formulas.
  - The assumed industry (property management) lives in its industry pack (`config/industries/`): collection
    schemas, glossary, rule templates. `bta/` reads whatever pack is configured and never names an industry's
    concepts. Tests use a neutral test pack.
- Every model prompt is a file in `bta/prompts/` (one per prompt, listed in its README), never a string in the code.
  Examples in a prompt are neutral, like the code.
- **Prompts and comments are self-contained** (2026-12-05): no requirement IDs or other references a reader would
  have to look up (`BK-9.5`, `TE-2.3e`, "see doc 11"). Say what the rule is in plain words instead. This covers
  every prompt in `bta/prompts/` and every code comment and docstring.
- Requirement IDs (e.g., `TE-4.3`) go in test names only, for traceability; never in comments or prompts (above).
- Each P0 requirement gets at least one test. Each eval case in EV-1 and EV-2 to EV-2f is runnable from the CLI.
- A new workflow ships with its evals (EV-7a), and a problem found in a live run gets an eval with its fix (EV-7b).
  A rule for one subtask kind or service goes in that kind's detailer prompt or the service profile, never in the
  outline planner's prompt (TE-2.12).
- Credentials and secrets must never reach logs, prompts, screenshots, or test fixtures (CR-2.1 to CR-2.3). Use fake test credentials only.
- Calculations always run in deterministic code (TE-2.7, UK-2.3), never in an LLM.
- Keep dependencies to a minimum. Don't add new paid third-party services; they require procurement approval.
- A customer's conventions (how they post a charge, which bill they use, memo wording) are that customer's business
  knowledge, reviewed by their manager. Site profiles hold only how a site works, for every customer; code holds
  neither. When a run reveals a convention, propose it as a business record, not a site-note edit.

## Building through chat
The build chat only drives the real agent. The agent must build its knowledge and do its work on its own.
- Nothing said in the build chat (customer facts, how a site works, workflow choices) goes into anything the agents
  read: business records, user knowledge, site or service profile notes, the industry pack's glossary. Those are
  filled by the agents' own runs, their questions and answers (`bta answer`, the run page), and proposals and change
  sets the manager reviews.
- Chat-derived decisions go to builder files only: `DECISIONS.md`, `notes/`, the spec docs, code and tests.
- Site profile notes hold only what a run saw (cite the run id), plus config the guardrails need (domains, sign-in
  config, action markers). Never "told by the user".
- Never import customer facts from a file written in chat. If a run asks, the user answers through its questions.
- No lesson comes directly from the build chat (user, 2026-12-09): never write, seed or backfill lessons (or any
  other knowledge the agents read) by script or SQL, not even from answers a requester really gave in a run before
  the code that keeps them existed. When a new knowledge path is built, the next real run fills it.
- Run tasks in the words a customer would use, never a hand-tuned prompt that spells out the steps. When a run misses
  something, fix the platform so the agent works it out, and add an eval (EV-7b).
- Prefer the product's own path for user actions (import tasks, run pages) over builder-only shortcuts.

## Working with the user
- Spell out requirement IDs: lead with what it means, ID in parentheses, e.g. "questions before writing
  (TE-2.3a)". A new ID prefix goes in its doc's file name and the table in `00-overview.md`.
- When a run's output looks wrong, walk through each issue and its real cause first (what the planner saw and
  wrote, the records, the code), then propose fixes and wait for the user's call. Run data can be personal: inspect
  shapes and field names, not values.
- Every proposed fix says whether it scales at the platform level (2026-12-07): would it still be right for every
  site, service, kind of task and customer, or does it only fix the run that showed the problem? Say so for each fix,
  with what could break elsewhere (prompt size, cost per turn, a rule that refuses good work). A fix that only helps
  one run isn't proposed as is: find the general behavior behind it, or say plainly that it's narrow.
- Propose the three most valuable fixes, not a long list (2026-12-07; three since 2026-12-11): rank by what each saves
  or unblocks across runs, give those three with why they're first, and name the rest in one line at most. The three
  don't overlap: each fixes a different cause, and none is a variant, part or fallback of another.
- Look up public facts (a site's URL or sign-in page, which provider serves a city) yourself before asking. Ask
  only for private facts and decisions: which accounts, approvals, secrets. Never ask for a password in chat.
- Pick sensible defaults for trivial details (wording, due dates, categories, layout) and state the choice in one
  line. Still confirm consequential things: an outward-facing action going live the first time, permission or role
  changes, unsettled money amounts.
- Ask before committing, and before restarting the user's running `bta serve`.
- Commit messages are at most two sentences (2026-12-07): the user reads them all.
- One repo (2026-12-04): this repo is the platform. `~/Development/browser-task-agent` is no longer kept in step.
  The platform rules above still hold: customer, site and industry specifics live only in config.

## Dev gotchas
- `uv run pytest` drives real Chrome against the sandbox and takes about 20 minutes: run it in the background.
- Evals use the user's running `bta serve --with-sandbox` (sandbox on :8001), so sandbox changes need a restart.
- `~/Development/pyproject.toml` is a uv workspace root: run uv only from this repo's root, and never `uv init` in
  a `~/Development` subfolder without checking.
- Any model change needs a full eval-set run against the baseline (EV-4). Claude isn't enabled on Vertex in the dev
  GCP project; don't assume it is without probing again.
