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
| **tools** | Tool executor: API calls against allowed services, described by service profiles (doc 04), with the customer's connected account (doc 10) | P0: Google Sheets. P1 (interface): other services |
| **delegate** | Launches another agent for a subtask, under the delegation rules in doc 05 (GA-1.7) | P1 (interface) |

A **coordinator** is an agent with the delegate capability: its planner assigns subtasks to other agents instead of
executing them itself. A browser agent is an agent with the browser capability (and usually channels).

## Components
| Component | Responsibility |
|---|---|
| **Web UI** | Prompt entry, credential setup, run monitoring, history, admin |
| **Orchestrator** | Runs subtasks in sequence, carries state between them, saves checkpoints, enforces guardrails |
| **Planner (LLM)** | Turns the prompt into a structured subtask plan |
| **Plan validator** | Automated (non-LLM) check of the plan against the agent's role and site profiles |
| **Credential service** | Fetches credentials and channel secrets from the secrets store, generates TOTP codes |
| **Login runner** | Signs in using site profiles: by deterministic code, or (per site) Browser Use with credential placeholders, with the outcome always decided by code (doc 03) |
| **Verification service** | Detects verification challenges at any point in a run, picks an allowed channel, gets the code from it, and enters it by code (doc 09) |
| **Connected accounts** | OAuth grants a customer gives once (Google now): tokens in the secrets store, minimum scopes, used by channels and tools (doc 10) |
| **Tool executor** | Runs a tool subtask's operation by code from its service profile; the model only chose the operation and arguments in planning (doc 10) |
| **Channel service** | The agent's channels (email now; SMS, Slack and others as P1 interfaces). Reads inbound messages by code; sending is the `send` action type (doc 09) |
| **Execution engine** | Runs one subtask at a time through the executor for its capability: Browser Use for browser subtasks (P0); tool executor and delegation (P1 interface) |
| **Form filler** | Map-then-fill: one LLM mapping call, then deterministic filling |
| **Verifier (LLM)** | Independently checks whether each subtask's goal was met |
| **Guardrail layer** | Allowlist, action rules, loop detection, budgets, redaction |
| **Knowledge store** | Per-user, versioned knowledge entries (see doc 08) |
| **Business knowledge store** | The customer's typed, versioned records (properties, units, utility accounts, rules) and the proposals runs make against them (doc 11) |
| **Run store** | Run state, checkpoints, logs, screenshots, outputs |
| **Notifier** | Sends run reports and stop notices to the manager |
| **Browser runtime** | Chromium with a persistent profile per agent; visible (headed) where a site profile requires it |

## Execution flow
1. **Submit:** the user submits a prompt. This is the run's only input.
2. **Plan:** the planner produces subtasks; inputs are extracted from the prompt into structured data; the user's relevant knowledge entries and the business records the task refers to are resolved and captured for the run.
3. **Validate:** the plan validator checks the plan. If it fails, the run stops before touching any site.
4. **Session check:** each site in the plan is checked for an active session; the login runner logs in where needed.
5. **Execute:** for each subtask, the system executes, verifies, saves a checkpoint, and passes output forward.
   **Verification challenges** (at sign-in or mid-task) are handed to the Verification service; the subtask continues
   once the challenge is answered, or the run stops with a report.
6. **Stop conditions:** any blocker stops the run safely and saves a checkpoint (see doc 05).
7. **Report:** an outcome report goes to the run's user and the agent's manager, with any proposed corrections to business knowledge.

## Model configuration
- Pinned model versions for the planner, executor, form mapper, and verifier.
- Models are set in config, not hardcoded.
- Any model change requires a full eval-set run and a comparison against the baseline before release.

## Data model (minimum)
Every record belongs to one **Customer**. The current build has a single customer; the model must not assume it.

- **Customer:** id, name, created_at (P1 (interface): sign-up and many customers)
- **Agent:** id, customer_id, name, manager_id, role_id, capabilities, browser_profile_ref
- **Role:** id, customer_id, allowed_sites, action_rules (allowed or forbidden per action type), site_permissions (per-site narrowing of action_rules), limits, max_delegation_depth (P1)
- **SiteProfile:** id, version, domains, login_config (incl. mode and headless), verification_config, notes, navigation notes, irreversible_markers, action_markers, manual_entry_allowed, automation_status
- **ServiceProfile:** id, version, base_url, auth_config, allowed operations with action types (P1 (interface), for the tools capability)
- **CredentialRef:** agent_id, site_id, secret_path, source, account_type, updated_at. Stores a reference only, never the secret.
- **ConnectedAccount:** customer_id, provider (google), account (email address), scopes, secret_path, status, updated_at. Reference only, never the token.
- **ChannelAccount:** agent_id, type (email; sms, slack and others are P1 (interface)), address, direction (receive, send), secret_path, status, updated_at. Reference only, never the secret.
- **VerificationEvent:** run_id, site_id, trigger (sign-in or mid-task), channel_type, outcome, timestamps. Never the code.
- **KnowledgeEntry:** id, user_id, name, type, site_tags, content, formula_spec, version, updated_at, last_used_at
- **KnowledgeCollection:** id, schema (fields, types, links), version. Changed only by reviewed config (doc 11)
- **BusinessRecord:** id, customer_id, collection, fields, links, external_ids (per system), source, verified_by, verified_at, version, status (active, retired), updated_at, last_used_at
- **KnowledgeProposal:** id, customer_id, run_id, record_id (or new), field, observed_value, seen_at (page or range), status (open, accepted, rejected), decided_by
- **SavedPrompt:** id, name, prompt_text (P1)
- **Run:** id, agent_id, parent_run_id (P1, delegation), prompt, extracted_inputs, knowledge_snapshot (entry and business record ids and versions), plan, validation_result, status, stop_reason, cost, started_at, ended_at
- **Subtask:** run_id, index, target_kind (site or tool; agent is P1 (interface)), site_id or service_id, goal, status, knowledge_entries_used, records_used, output, verification, checkpoint
- **Event:** run_id, subtask_index, timestamp, type, detail, screenshot_ref
