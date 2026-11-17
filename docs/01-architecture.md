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
| **tools** | Tool executor: operations on allowed services, described by service profiles (doc 04): API calls with the customer's connected account, or local services (doc 10) | P0: Google Sheets, PDF, business knowledge. P1 (interface): other services |
| **delegate** | Launches another agent for a subtask, under the delegation rules in doc 05 (GA-1.7) | P1 (interface) |

A **coordinator** is an agent with the delegate capability: its planner assigns subtasks to other agents instead of
executing them itself. A browser agent is an agent with the browser capability (and usually channels).

The build has two agents (GA-1.6):

| Agent | Capabilities | Role in short |
|---|---|---|
| **Task agent** | browser, channels, tools | Does the work on sites, sheets and PDFs; reads business knowledge, proposes corrections |
| **Knowledge agent** | tools (the `business_knowledge` service, and read-only Sheets and PDF to read sources) | Turns instructions and proposals into change sets for business knowledge (doc 11, BK-5) |

The user picks the agent when submitting a prompt (the task agent by default). There's no automatic hand-off between
them; a task agent's mismatch reaches the knowledge agent as a proposal (BK-3.2).

## Components
| Component | Responsibility |
|---|---|
| **Web UI** | Prompt entry, credential setup, run monitoring, history, admin |
| **Orchestrator** | Runs subtasks in sequence, carries state between them, saves checkpoints, enforces guardrails |
| **Planner (LLM)** | Turns the prompt (and any answers to its questions) into a structured subtask plan, or into a short list of questions when the request is too vague (TE-2.3a). It works in stages (TE-2.12): an outline step, then one detailer per subtask with its kind's own prompt; code validates between them and merges their missing values into one round of questions |
| **Plan validator** | Automated (non-LLM) check of the plan against the agent's role, site and service profiles, and the granularity rules (TE-2.9) |
| **Credential service** | Fetches credentials and channel secrets from the secrets store, generates TOTP codes |
| **Login runner** | Signs in using site profiles: by deterministic code, or (per site) Browser Use with credential placeholders, with the outcome always decided by code (doc 03) |
| **Verification service** | Detects verification challenges at any point in a run, picks an allowed channel, gets the code from it, and enters it by code (doc 09) |
| **Connected accounts** | OAuth grants a customer gives once (Google now): tokens in the secrets store, minimum scopes, used by channels and tools (doc 10) |
| **Tool executor** | Runs a tool subtask's operation by code from its service profile; the model only chose the operation and arguments in planning (doc 10) |
| **Channel service** | The agent's channels (email now; SMS, Slack and others as P1 interfaces). Reads inbound messages by code; sending is the `send` action type (doc 09) |
| **Execution engine** | Runs one subtask at a time through the executor for its capability: Browser Use for browser subtasks, the tool executor for tool subtasks (P0); delegation (P1 interface) |
| **Form filler** | Map-then-fill: one LLM mapping call, then deterministic filling |
| **Verifier (LLM)** | Independently checks whether each subtask's goal was met |
| **Guardrail layer** | Allowlist, action rules, loop detection, budgets, redaction |
| **Knowledge store** | Per-user, versioned knowledge entries (see doc 08) |
| **Business knowledge store** | The customer's typed, versioned records (properties, units, utility accounts, rules), the proposals runs make against them, and change sets (doc 11) |
| **Industry pack** | Config for the assumed industry: collection schemas, glossary, rule templates, and which collection holds label rules (doc 11) |
| **File store** | The customer's files (PDFs) added as a setup step, and files runs produce; never overwritten (doc 10) |
| **Run store** | Run state, checkpoints, logs, screenshots, outputs |
| **Notifier** | Sends run reports and stop notices to the manager |
| **Browser runtime** | Chromium with a persistent profile per agent; visible (headed) where a site profile requires it |

## Execution flow
1. **Submit:** the user submits a prompt. This is the run's only input.
2. **Plan:** the planner produces subtasks; inputs are extracted from the prompt into structured data; the user's relevant knowledge entries and the business records the task refers to are resolved and captured for the run.
   **Questions:** if the request is too vague, the run asks its questions instead, waits for the answers
   (`waiting_for_answer`), and plans again with them (TE-2.3a). No answer in time stops the run.
3. **Validate:** the plan validator checks the plan. If it fails, the run stops before touching any site.
4. **Session check:** each site in the plan is checked for an active session; the login runner logs in where needed.
5. **Execute:** for each subtask, the system executes, verifies, saves a checkpoint, and passes output forward.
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

## Data model (minimum)
Every record belongs to one **Customer**. The current build has a single customer; the model must not assume it.

- **Customer:** id, name, created_at (P1 (interface): sign-up and many customers)
- **User:** id, customer_id, name, role (member or admin; NF-1), email, mobile (confirmed, with consent time), preferred_channel, texts_stopped (doc 09 CV-1.1, SM-1.3)
- **Message:** id, customer_id, agent_id, channel, direction, from or to user (or unknown sender), run_id, question_id, status (task, answer, ignored, dropped, sent), at. Ignored and dropped messages keep no content (CV-1.2, CV-1.4, CV-1.7)
- **Agent:** id, customer_id, name, manager_id (any member or admin), role_id, capabilities, browser_profile_ref (two agents in the build, above)
- **Role:** id, customer_id, allowed_sites, action_rules (allowed or forbidden per action type), site_permissions (per-site narrowing of action_rules), text_recipients (who the texts service may write to, SM-1.7), limits, max_delegation_depth (P1)
- **SiteProfile:** id, version, domains, login_config (incl. mode and headless), verification_config, notes, navigation notes, irreversible_markers, action_markers, manual_entry_allowed, automation_status
- **ServiceProfile:** id, version, provider (google, or local for services run in-process), auth_config, operations with action types and argument schemas
- **CredentialRef:** agent_id, site_id, secret_path, source, account_type, updated_at. Stores a reference only, never the secret.
- **ConnectedAccount:** customer_id, provider (google, docusign), account (email address), scopes, secret_path, status, updated_at. Reference only, never the token.
- **ChannelAccount:** agent_id, type (email; sms, slack and others are P1 (interface)), address, direction (receive, send), secret_path, status, updated_at. Reference only, never the secret.
- **VerificationEvent:** run_id, site_id, trigger (sign-in or mid-task), channel_type, outcome, timestamps. Never the code.
- **KnowledgeEntry:** id, user_id, name, type, site_tags, content, formula_spec, version, updated_at, last_used_at
- **KnowledgeCollection:** id, schema (fields, types, links), version. Changed only by reviewed config (doc 11)
- **BusinessRecord:** id, customer_id, collection, fields, links, external_ids (per system), source, verified_by, verified_at, version, status (active, retired), updated_at, last_used_at
- **KnowledgeProposal:** id, customer_id, run_id, record_id (or new), field, observed_value, seen_at (page or range), status (open, in change set, rejected), decided_by
- **ChangeSet:** id, customer_id, run_id, requested_by, items (op add/update/retire, collection, record_id, fields before and after, source), proposal_ids, status (waiting_for_review, applied, rejected, undone), decided_by, applied_at
- **Question:** run_id, round, items (text, options, what it resolves), asked_at, answer, answered_by, answered_at
- **File:** id, customer_id, name, sha256, source (added, or run id and subtask), created_at. Never overwritten
- **SavedPrompt:** id, name, prompt_text (P1)
- **Run:** id, agent_id, parent_run_id (P1, delegation), prompt, answers (TE-2.3a), extracted_inputs, knowledge_snapshot (entry and business record ids and versions), plan, plan_history (re-plans, TE-5.8), validation_result, status (adds waiting_for_answer), stop_reason, cost, started_at, ended_at
- **Subtask:** run_id, index, target_kind (site or tool; agent is P1 (interface)), site_id or service_id, goal, instruction (the exact text the executor received), status, attempts, knowledge_entries_used, records_used, output, verification, checkpoint (per row: located URL, form open, submitted)
- **Event:** run_id, subtask_index, timestamp, type, detail, screenshot_ref
