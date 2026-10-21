# 01 — Architecture

> **MVP specification.** This document is part of the Browser Task Agent MVP spec. Scope is defined in 00-overview.md, and build rules are in CLAUDE.md.
>
> **Priority key:** **P0** = required for the MVP; build it. **P1** = not part of the MVP; do not build it.

## Components
| Component | Responsibility |
|---|---|
| **Web UI** | Prompt entry, credential setup, run monitoring, history, admin |
| **Orchestrator** | Runs subtasks in sequence, carries state between them, saves checkpoints, enforces guardrails |
| **Planner (LLM)** | Turns the prompt into a structured subtask plan |
| **Plan validator** | Automated (non-LLM) check of the plan against the agent's role and site profiles |
| **Credential service** | Fetches credentials from the secrets store, generates TOTP codes |
| **Login runner** | Deterministic login using site profiles; no LLM involved |
| **Execution engine** | Browser Use, wrapped, running one subtask at a time |
| **Form filler** | Map-then-fill: one LLM mapping call, then deterministic filling |
| **Verifier (LLM)** | Independently checks whether each subtask's goal was met |
| **Guardrail layer** | Allowlist, action rules, loop detection, budgets, redaction |
| **Knowledge store** | Per-user, versioned knowledge entries (see doc 08) |
| **Run store** | Run state, checkpoints, logs, screenshots, outputs |
| **Notifier** | Sends run reports and stop notices to the manager |
| **Browser runtime** | Chromium with a persistent profile per agent |

## Execution flow
1. **Submit:** the user submits a prompt. This is the run's only input.
2. **Plan:** the planner produces subtasks; inputs are extracted from the prompt into structured data; the user's relevant knowledge entries are resolved and captured for the run.
3. **Validate:** the plan validator checks the plan. If it fails, the run stops before touching any site.
4. **Session check:** each site in the plan is checked for an active session; the login runner logs in where needed.
5. **Execute:** for each subtask, the system executes, verifies, saves a checkpoint, and passes output forward.
6. **Stop conditions:** any blocker stops the run safely and saves a checkpoint (see doc 05).
7. **Report:** an outcome report goes to the run's user and the agent's manager.

## Model configuration
- Pinned model versions for the planner, executor, form mapper, and verifier.
- Models are set in config, not hardcoded.
- Any model change requires a full eval-set run and a comparison against the baseline before release.

## Data model (minimum)
- **Agent:** id, name, manager_id, role_id, browser_profile_ref
- **Role:** id, allowed_sites, action_rules (allowed or forbidden per action type), limits
- **SiteProfile:** id, version, domains, login_config, notes, irreversible_markers, manual_entry_allowed, automation_status
- **CredentialRef:** agent_id, site_id, secret_path, source, account_type, updated_at. Stores a reference only, never the secret.
- **KnowledgeEntry:** id, user_id, name, type, site_tags, content, formula_spec, version, updated_at, last_used_at
- **SavedPrompt:** id, name, prompt_text (P1)
- **Run:** id, agent_id, prompt, extracted_inputs, knowledge_snapshot (entry ids and versions), plan, validation_result, status, stop_reason, cost, started_at, ended_at
- **Subtask:** run_id, index, site_id, goal, status, knowledge_entries_used, output, verification, checkpoint
- **Event:** run_id, subtask_index, timestamp, type, detail, screenshot_ref
