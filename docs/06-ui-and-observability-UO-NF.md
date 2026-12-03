# 06 — UI and Observability

> **MVP specification.** This document is part of the Browser Task Agent MVP spec. Scope is defined in 00-overview.md, and build rules are in CLAUDE.md.
>
> **Priority key:** **P0** = required for the MVP; build it. **P1** = not part of the MVP; do not build it.

## MVP screens
1. **New task:** a prompt box with structure guidance, the agent to send it to (task agent by default), and a Run button. This is the only run input.
2. **Credentials and channels:** per-site credential status (from secrets, entered manually, missing, or login failing), the masked manual-entry form for permitted sites, and the agent's channels with their status (connected, missing, failing). Values are never displayed.
3. **Live run:** a read-only view of the browser viewport, a plain-language step feed, subtask progress, and a Stop button.
4. **Run history:** runs with status and stop reason; a detail view with the plan (and earlier plans), log, screenshots, outputs, output files, and report. Questions waiting for an answer, with an answer form. For a stopped run: Resume, and per subtask Retry or Re-plan (TE-5.7, TE-5.8).
5. **Knowledge:** two tabs. *Mine:* the user's entries grouped by type and site, a formula builder with plain-language preview and a test option, version history, and accepted suggestions (P1). *Business:* the customer's records by collection with their links and versions, the import preview, and open proposals from runs, and change sets waiting for review with each record's before and after, to apply or reject, and applied ones to undo (BK-5). Only the manager and admins can edit.
6. **Admin:** agents and their capabilities, roles, action rules and site permissions, site profiles, manual-entry permissions, limits, and the kill switch.

## Logging and reports
| ID | Requirement | Priority |
|---|---|---|
| UO-1.1 | The live step feed describes each action in plain language | P0 |
| UO-1.2 | Each run log has the prompt, questions and answers, extracted inputs, knowledge entries, business records and versions used, plan and plan history, validation result, the exact instruction each executor received, every action, verification results, screenshots, outputs, output files, retries, and timings | P0 |
| UO-1.2b | **Each browser step's reasoning is kept.** For every step a browser agent takes on a task, the run log keeps what it thought, how it judged the previous step, its working memory, its next goal and plan, each action with its arguments and result, the page (address and title), the step's screenshot, its time and its tokens. Saved as each step ends, so a run that stops or crashes keeps the steps before it. Its scratch notes are kept when the subtask ends. Secrets are scrubbed (CR-2.2); kept as long as screenshots (NF-2). Sign-in steps aren't kept (CR-2.3) | P0 |
| UO-1.3 | Each run ends with an outcome report: what was done, what wasn't, why, and which irreversible actions were taken | P0 |
| UO-1.4 | Reports and stop notices go to the user and the agent's manager in-app | P0 |
| UO-1.5 | Reports and notices are also sent on each person's preferred channel, email or text (doc 09 CV-1.5); Slack and others are P1 (interface) | P0 (8e) |
| UO-1.6 | Extracted outputs can be downloaded as CSV or JSON | P0 |
| UO-1.8 | Per subtask, the run detail shows its instruction, inputs, outputs, attempts, step log and the profile and knowledge versions used, so a failure can be traced to one subtask and retried there | P0 |
| UO-1.7 | Activity history is viewable per agent and per site | P1 |

## Non-functional requirements
| ID | Requirement |
|---|---|
| NF-1 | **Security:** encryption at rest for secrets and run data; TLS in transit; role-based app access with two roles, **member** and **admin**. Managing an agent isn't a role: each agent names its manager, any member or admin (doc 01 Agent.manager_id), who sees the agent's runs, answers its questions, decides its business knowledge changes and receives its notices |
| NF-1a | **Inviting people.** Only admins invite, by name, email and role (member or admin). An invite is a one-time link that expires after 72 hours, shown once to the admin, who sends it themselves; only its hash is stored. A new link replaces the old. The person sets a password (12 characters or more) or continues with Google. An email has one account or open invite. Making someone an agent's manager stays in config (Agent.manager_id) | P0 |
| NF-1b | **Sign in with Google**, for every role, alongside passwords. Google must have verified the email: on an invite it must be the invited email; after that the person is found by their linked Google account, or (first time) by the email on their account. A Google-only account has no password. Turned on by a Web OAuth client saved in the data folder | P0 |
| NF-1c | **Deactivating.** An admin deactivates an invited person, which ends their sessions at once and unlinks Google; they can't deactivate themselves. People in config are removed in config | P0 |
| NF-2 | **Privacy:** minimal page content is sent to LLMs; redaction per GA-3.6; prompts are scanned for secrets (CR-2.7); 30-day default retention for screenshots and logs |
| NF-3 | **Reliability:** the orchestrator survives browser crashes and resumes from its checkpoint |
| NF-4 | **Observability:** metrics for completion, safe stops by reason, wrong actions, login success, loop stops, and cost per run |
| NF-5 | **Performance:** step latency of 10 seconds or less (p90), excluding page-load waits |
| NF-6 | **Compliance:** terms-of-service review recorded per site; security review of data handling before pilot |
| NF-7 | **Configurability:** models, budgets, limits, and thresholds live in config |
