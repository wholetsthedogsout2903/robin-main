# 01 — Architecture

> **MVP specification.** This document is part of the Browser Task Agent MVP spec. Scope is defined in 00-overview.md, and build rules are in CLAUDE.md.
>
> **Priority key:** **P0** = required for the MVP; build it. **P1** = not part of the MVP; do not build it.

## Agents and capabilities
An agent is one limited employee: a role, a manager, an identity, and a set of capabilities. Capabilities decide which
executors a subtask can use. Agents are not separate types; the same role, guardrail and logging rules apply to all.

| Capability | Executor | Status |
|---|---|---|
| **browser** | Browser Use, wrapped by the guardrail layer, on the agent's persistent profile | P0 |
| **channels** | Channel service: receive (codes, replies) and send (messages, reports) on the agent's channels (doc 09) | P0: email receive. P1 (interface): send, SMS and others |
| **tools** | Tool executor: operations on allowed services, described by service profiles (doc 04): API calls with the customer's connected account, or local services (doc 10) | P0: Google Sheets and Drive, Gmail drafts, DocuSign, PDF, CSV, classify, texts, business knowledge. P1 (interface): other services |
| **delegate** | Launches another agent for a subtask, under the delegation rules in doc 05 (GA-1.7) | P1 (interface) |

A **coordinator** is an agent with the delegate capability: its planner assigns subtasks to other agents instead of
executing them itself. A browser agent is an agent with the browser capability (and usually channels).

Agents and roles are config (`config/agent.yaml`), never code: adding an agent is a config entry with its own role.
The build has two kinds (GA-1.6):

| Agent | Capabilities | Role in short |
|---|---|---|
| **Task agents** | browser, channels, tools | Do the work on sites, services and files; read business knowledge, propose corrections. One general agent, plus agents narrowed to one kind of work: a role with fewer sites and actions, and only the services that work needs |
| **Knowledge agent** | tools (the `business_knowledge` service, and read-only Sheets, PDF and CSV to read sources) | Turns instructions, uploaded files and proposals into change sets for business knowledge (doc 11, BK-5) |

The user picks the agent when submitting a prompt (the first in config by default). There's no automatic hand-off
between them; a task agent's mismatch reaches the knowledge agent as a proposal (BK-3.2). A narrower agent can use
another agent's site logins (`logins_from`, CR-1.1b), so one site account serves both while each role keeps its own
limits.

### Coordinator, subagent types and roles (designed 2026-12-05, built by 12-08)
The whole design is doc 12 and the platform map (`docs/architecture/index.html`, one page per part). In short:

| | Coordinator (the agent) | Subagent type | Role |
|---|---|---|---|
| Is | The one worker a business sets up; keeps a run's objective and decides, does no work | A small, general kind of work: one kind of research, one kind of write, or one calculation | A general kind of action: `web-reader`, `web-editor`, `web-remover`, `web-searcher`, `text-communicator`, `email-drafter`, `document-handler`, `records-keeper` |
| Holds | Identity, manager, channels, logins, budget, read scope, explicit write permissions | Its kind, at most three roles, its prompt, a default budget | Action types on a kind of target |
| Never holds | Work of its own | A customer, site or industry: those come from the brief, the write permission and the site profile | A site, account, person, collection or limit |

- **Capabilities are dropped as a setting.** What a subagent uses (browser, tools, channels) follows from its roles.
- **A write** is allowed only when the brief names one of the coordinator's write permissions, the type's roles grant
  that kind of action, and the row is within the permission's target and limits. Nothing waits for review.
- **The catalog:** web-finder, site-reader, file-reader, file-processor, learner (research); site-editor,
  site-remover, service-writer, records-keeper (act); calculator (compute). A learner finds out how the business does
  its work from one site or file; its lessons are kept for later runs, so the coordinator never learns by itself.
- **Files are worked on in code.** Site subagents download (an export, a bill) into the file store; a file-processor
  works on a whole CSV or XLSX file through the tables service (shape, counts by column, filtered and labeled copies),
  each result a new file whose name and shape the coordinator sees, never all its rows. A file-reader reads PDFs,
  Google Sheets and email.
- **One site per subagent,** given that site's map in its brief; the web-finder alone may open any public page, read
  only and never signed in.

## Components
| Component | Responsibility |
|---|---|
| **Web UI** | Prompt entry, credential setup, run monitoring, history, admin (people and invitations, the kill switch, export and import) |
| **Orchestrator** | The run's coordinator: plans, validates, pins knowledge, then hands each step to its step agent in order with only that step's context; carries state between steps, saves checkpoints, asks questions, waits for reviews, recovers, reports |
| **Step agents** | One per kind of step behind one interface (`bta/engine/steps`): browse, form, tool, discover (many turns in one subtask), calculate. A new kind of step is a new module and a registry entry |
| **Policy hooks** | One registry of checks around every step agent's calls, at call time (GA-3.9) |
| **Lessons** | What any run learns about how the business works, kept directly when it ends, whatever its outcome (BK-9.1); every later run sees the ones matching its task. A note about how a site works goes on the site map. Any agent also looks records up while it works (BK-9.2) |
| **Run memory** | What each run learns, kept by code as it goes: step outputs, readings, files, answers, notes, consults (BK-9.5). Every step agent sees its run's memory and can recall from it and the agent's earlier runs; the planner sees earlier runs' findings (BK-9.6). Before any question goes out, code checks every source the agent has and answers it from cited facts, or finds it out (TE-2.3e) |
| **Task brief (LLM)** | Restates a prompt as a short brief the requester confirms before it runs: goal, sources, what comes back, whether anything changes, assumptions (TE-1.5). It sees what the planner sees about sites, knowledge and records (TE-1.5a) |
| **Planner (LLM)** | Turns the confirmed prompt (and any answers to its questions) into a structured subtask plan, or into a short list of decisions it can't start without (TE-2.3a). It chooses the path (TE-2.16d): discover, then the write steps; or the steps directly when all inputs are known. Built as one call; planning in stages (TE-2.12: an outline step, then one detailer per subtask) is specified for milestone 8g and not built |
| **Discover controller (LLM)** | The read-only loop of a `discover` subtask (TE-2.16): one turn at a time it reads (through the execution engine, with the same guardrails), calculates (by code), notes, proposes records, stages rows for a later write, or asks. It holds no write tool. It sees every read of the step in full (up to a cap), code refuses a repeat read, and it stages only what the write's target doesn't already have (TE-2.16a, TE-2.16e). Its notebook, staged rows and open questions are checkpointed every turn |
| **Question check (LLM)** | A focused call on each question the planner would ask: could an available source show it? Those that could go to a discover step instead of the requester (TE-2.3d) |
| **Plan validator** | Automated (non-LLM) check of the plan against the agent's role, site and service profiles, and the granularity rules (TE-2.9) |
| **Credential service** | Fetches credentials and channel secrets from the secrets store, generates TOTP codes |
| **Login runner** | Signs in using site profiles: by deterministic code, or (per site) Browser Use with credential placeholders, with the outcome always decided by code (doc 03) |
| **Verification service** | Detects verification challenges at any point in a run, picks an allowed channel, gets the code from it, and enters it by code (doc 09) |
| **Connected accounts** | Accounts a customer connects once (Google and DocuSign by OAuth; an SMS provider by API keys read from a file): secrets in the secrets store, minimum scopes, used by channels and tools (doc 10, SM-1.8) |
| **Tool executor** | Runs a tool subtask's operation by code from its service profile; the model only chose the operation and arguments in planning. The planner is offered only the operations the agent can use now: its role allows the action type, and any connection the operation needs is there (TL-1.2) |
| **Channel service** | The agent's channels (email now; SMS, Slack and others as P1 interfaces). Reads inbound messages by code; sending is the `send` action type (doc 09) |
| **Execution engine** | Runs one subtask at a time through the executor for its capability: Browser Use for browser subtasks, the tool executor for tool subtasks (P0); delegation (P1 interface) |
| **Form filler** | Map-then-fill: one LLM mapping call, then deterministic filling |
| **Verifier (LLM)** | Independently checks whether each subtask's goal was met |
| **Guardrail layer** | Allowlist, action rules, loop detection, budgets, redaction |
| **Knowledge store** | Per-user, versioned knowledge entries (see doc 08) |
| **Site map** | A site's layout learned by code while runs work on it: menus, pages opened and how each was reached, what was read there; structure only, never record values (SP-1.8) |
| **Business knowledge store** | The customer's typed, versioned records (properties, units, utility accounts, rules), the proposals runs make against them, and change sets (doc 11) |
| **Industry pack** | Config for the assumed industry: collection schemas, glossary, rule templates, and which collection holds label rules (doc 11) |
| **Export and import** | All of a customer's knowledge and files as one zip, for backup or moving to another install; imported only into an empty install (BK-8) |
| **File store** | The customer's files (PDFs, CSVs): added by the admin CLI or uploaded under Knowledge, which starts a knowledge agent run on the file (FS-1.1); plus files runs produce or download. Never overwritten (doc 10) |
| **Run store** | Run state, checkpoints, logs, screenshots, outputs |
| **Notifier** | Sends run reports and stop notices to the manager |
| **Browser runtime** | Chromium with a persistent profile per agent; visible (headed) where a site profile requires it |

**Channels or tools.** A channel is the agent's own line to the people it works for: verification codes, and (8e)
tasks, questions, answers and reports (doc 09). A message to anyone else, such as a vendor, is a tool operation (the
`texts` service, SM-1.6 to SM-1.8): planned, checked against the role's `text_recipients` and action rules, written
as a draft (`create_draft`) or sent (`send`, irreversible: reserved, never resent, its status read back), like any
write. Both may use the same provider; the rules that apply come from which one it is.

## Two modes: reading reasons freely, writing follows a plan
Every run is built from the same pieces, in two modes split by whether anything can change (DECISIONS.md, "One
architecture: discover, then write"):

| | Discover (read-only) | Write pipeline |
|---|---|---|
| Who decides each step | The discover controller, turn by turn, from what it has found | The planner, before anything runs; the validator checks it |
| Tools | Read a site (GA-3.5a), read operations, files, records and knowledge; calculate by code | Form steps, write operations, sends, by the form filler and tool executor |
| Output | Findings, proposed records, staged rows, questions | Changes made, each verified (TE-6.2) |
| Questions | Where they arise, tied to items; the rest of the work goes on (TE-2.16c) | Only decisions it can't start without (TE-2.3a) |
| Between them | Staged rows go to the requester's review (TE-2.13); the write steps get only approved rows | |

The rule: the agent that reads untrusted text never holds a write tool, and nothing is written that a person didn't
approve or the plan didn't fix in advance. A task whose inputs are all known skips discover (TE-2.16d).

Knowledge has the same split. Reviewed knowledge (business records, doc 11; user knowledge, doc 08; site profiles,
doc 04) is what tasks rely on and only people change. What the agent sees for itself is recorded without review but
never relied on as fact: the site map (SP-1.8), observations with valid-until dates (BK-7), and the run's notebook
(TE-2.16a), which lasts one run. Anything worth keeping beyond that becomes a proposal the manager reviews (BK-5).

## Knowledge stores and who reads them
| Store | Reviewed? | Written by | Read by |
|---|---|---|---|
| Business records (doc 11) | Yes: change sets the manager decides (BK-5); a records-keeper's change under a write permission is applied and undoable (CO-4.5) | The knowledge agent; runs' proposals, kept answers and notes (BK-3.4, BK-6.5, BK-9.1) | Brief, planner (index), discover and browse steps (the step's records, and lookups mid-step, BK-9.2), consulted agents (GA-1.12), validator, conflicts check |
| Lessons (BK-9.1) | No; shown as data, a newer lesson replaces one it restates | Every run, when it ends | The coordinator of every later run; the planner's self-answer |
| User knowledge (doc 08) | By its owner | The user | Brief, planner (index), each step's relevant entries, calculations |
| Site profiles (doc 04) | Yes: config, or an admin's edit (SP-1.9) | Builders and admins; notes cite the run that saw them | Brief, planner, discover, browse steps, login runner, guardrails |
| Industry pack (doc 11) | Yes: config | Builders | Coordinator, classify, brief, planner, discover (glossary), record checks, onboarding |
| Site map (SP-1.8) | No; never relied on as fact | Code, during every run; notes on how a site works (BK-9.1) | Brief, planner, discover, browse steps (the notes) |
| Observations (BK-7) | No | Not built | |
| Run notebook (TE-2.16a) | No; lasts one run | The discover controller | The discover controller |
| File store (doc 10) | Files never change | Uploads, downloads, tool outputs | Planner (file index), tool and discover reads |

## Execution flow
1. **Submit:** the user submits a prompt. This is the run's only input.
2. **Plan:** the planner produces subtasks; inputs are extracted from the prompt into structured data; the user's relevant knowledge entries and the business records the task refers to are resolved and captured for the run. A task that depends on what's found starts with a `discover` subtask and ends with the write steps for its staged rows (TE-2.16d).
   **Questions:** the question check sends what a source could show to the discover step (TE-2.3d). If decisions
   the task can't start without remain, the run asks them, waits (`waiting_for_answer`), and plans again with the
   answers (TE-2.3a). No answer in time stops the run.
3. **Validate:** the plan validator checks the plan. If it fails, the run stops before touching any site.
4. **Session check:** each site in the plan is checked for an active session; the login runner logs in where needed.
5. **Execute:** for each subtask, the system executes, verifies, saves a checkpoint, and passes output forward.
   A discover subtask loops: each turn is one read, calculation, note, proposal, staged row or question, and is
   checkpointed. Its questions wait for answers mid-step and it resumes from its notebook (TE-2.16c). When it
   finishes, the run waits for review of its staged rows (TE-2.13), and the approved rows feed the write steps.
   **Verification challenges** (at sign-in or mid-task) are handed to the Verification service; the subtask continues
   once the challenge is answered, or the run stops with a report.
6. **Stop conditions:** any blocker stops the run safely and saves a checkpoint (see doc 05).
   **Recovery:** a stopped run can be resumed, or one subtask retried or re-planned, without repeating completed
   work or any irreversible action (TE-5.4 to TE-5.9).
7. **Report:** an outcome report goes to the run's user and the agent's manager, with any proposed corrections to business knowledge.

## Model configuration
- Pinned model versions for the planner, executor, form mapper, and verifier.
- Models are set in config, not hardcoded.
- Prompts are files, not code: one per prompt in `bta/prompts/`, listed with their model slot and caller in its
  README. Code only fills a prompt's placeholders. Prompts are part of the platform and never name a customer, site
  or industry concept; those reach a model in the user message, from config.
- Any model change requires a full eval-set run and a comparison against the baseline before release.
- The provider is config too (`models.provider`): Gemini on Vertex AI, with a cloud project's credentials, or through
  the Gemini API, with a key from the environment. A key never sits in config (CR-2.1, NF-7).

## Data model (minimum)
Every record belongs to one **Customer**. The current build has a single customer; the model must not assume it.

- **Customer:** id, name, created_at (P1 (interface): sign-up and many customers)
- **User:** id, customer_id, name, role (member or admin; NF-1), status (invited, active, deactivated; NF-1a, NF-1c), sign-in (password hash and/or a linked Google account; NF-1b), email, mobile (confirmed, with consent time), preferred_channel, texts_stopped (doc 09 CV-1.1, SM-1.3)
- **Message:** id, customer_id, agent_id, channel, direction, from or to user (or unknown sender), run_id, question_id, status (task, answer, ignored, dropped, sent), at. Ignored and dropped messages keep no content (CV-1.2, CV-1.4, CV-1.7)
- **Agent:** id, customer_id, name, manager_id (any member or admin), role_id, capabilities, browser_profile_ref, logins_from (another agent whose site logins it uses, CR-1.1b)
- **Role:** id, customer_id, allowed_sites, action_rules (allowed or forbidden per action type), site_permissions (per-site narrowing of action_rules), text_recipients (who the texts service may write to, SM-1.7), limits, max_delegation_depth (P1)
- *Proposed (GA-1.13 to GA-1.16, not built):* **Agent:** id, customer_id, name, job, manager_id, roles, scope (sites and services with per-target narrowing, collections, text recipients), budget (the limits), consults, browser_profile_ref, logins_from. **Role:** id, name, grants (action types per kind of target: web, texts, email, documents, records). No capabilities field
- **SiteProfile:** id, version, domains, login_config (incl. mode and headless), verification_config, notes, navigation notes, irreversible_markers, action_markers, manual_entry_allowed, automation_status
- **ServiceProfile:** id, version, provider (google, docusign, or local for services run in-process), auth_config, operations with action types, argument schemas, irreversible, and the connection an operation needs (offered only once it's connected)
- **CredentialRef:** agent_id, site_id, secret_path, source, account_type, updated_at. Stores a reference only, never the secret.
- **ConnectedAccount:** customer_id, provider (google, docusign, twilio), account (email address, or a masked phone number), scopes (for texts: `sms`, plus `test` while a test number receives every message), secret_path, status, updated_at. Reference only, never the token or key.
- **ChannelAccount:** agent_id, type (email; sms, slack and others are P1 (interface)), address, direction (receive, send), secret_path, status, updated_at. Reference only, never the secret.
- **VerificationEvent:** run_id, site_id, trigger (sign-in or mid-task), channel_type, outcome, timestamps. Never the code.
- **KnowledgeEntry:** id, user_id, name, type, site_tags, content, formula_spec, version, updated_at, last_used_at
- **KnowledgeCollection:** id, schema (fields, types, links), version. Changed only by reviewed config (doc 11)
- **BusinessRecord:** id, customer_id, collection, fields, links, external_ids (per system), source, verified_by, verified_at, version, status (active, retired), updated_at, last_used_at
- **KnowledgeProposal:** id, customer_id, run_id, record_id (or new), field, observed_value, seen_at (page or range), status (open, in change set, rejected), decided_by
- **ChangeSet:** id, customer_id, run_id, requested_by, items (op add/update/retire, collection, record_id, fields before and after, source; after review: left out, corrected fields, feedback, BK-5.3a), proposal_ids, status (waiting_for_review, applied, returned, rejected, undone), decided_by, applied_at
- **Review:** run_id, subtask_idx, status (open, approved, expired), review_rows, approved_rows, written, followup_runs (TE-2.13)
- **SiteMapEntry:** customer_id, site_id, path (record ids replaced), data (title, reached_by, menu, read_there), first_run, last_run, seen_at (SP-1.8)
- **Question:** run_id, round, subtask_index (a discover step's, or none for the planner's), items (text, options, what it resolves, the items it blocks), asked_at, answer, answered_by, answered_at
- **File:** id, customer_id, name, sha256, source (added, or run id and subtask), created_at. Never overwritten
- **SavedPrompt:** id, name, prompt_text (P1)
- **Run:** id, agent_id, parent_run_id (P1, delegation), prompt, answers (TE-2.3a), extracted_inputs, knowledge_snapshot (entry and business record ids and versions), plan, plan_history (re-plans, TE-5.8), validation_result, status (adds waiting_for_answer and waiting_for_review), stop_reason, cost, started_at, ended_at
- **Subtask:** run_id, index, target_kind (site or tool; agent is P1 (interface)), site_id or service_id, goal, instruction (the exact text the executor received), status, attempts, knowledge_entries_used, records_used, output, verification, checkpoint (per row: located URL, form open, submitted; for a discover step: its turns, notebook, staged rows and open questions)
- **Event:** run_id, subtask_index, timestamp, type, detail, screenshot_ref

## Deployment
One process on one host, as the build instructions require: the web UI, orchestrator and browser together, with
SQLite and files on local disk. The UI listens on the host itself and is reached through a private tunnel, never the
public internet. Run data sits on its own disk, kept when the host is replaced. Secrets reach the host from a
secrets manager at start, never from the deployment's config or state (CR-2.1). The code is shipped as an archive of
a commit, so the host needs no source-control credentials. `infra/` holds one implementation (Terraform on Google
Cloud, with tests that need no cloud account); `infra/README.md` describes it.
