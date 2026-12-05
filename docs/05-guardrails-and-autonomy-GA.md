# 05 — Guardrails and Autonomy

> **MVP specification.** This document is part of the Browser Task Agent MVP spec. Scope is defined in 00-overview.md, and build rules are in CLAUDE.md.
>
> **Priority key:** **P0** = required for the MVP; build it. **P1** = not part of the MVP; do not build it.

With no human approvals during a run, these rules are the main safety mechanism.

## Agent roles and action rules
| ID | Requirement | Priority |
|---|---|---|
| GA-1.1 | An agent role defines: name, manager, allowed sites, and a rule per action type, either **allowed** or **forbidden**. (Proposed to be split by GA-1.13 and GA-1.14: the manager and sites move to the agent) | P0 |
| GA-1.1a | A role can narrow its rules per site (e.g. read-only on one site). A site permission can only remove permissions, never add them | P0 |
| GA-1.2 | Action types include at least: read/extract, create draft, edit, submit, send, delete, pay, publish, change settings | P0 |
| GA-1.2a | Further action types: **sign** (an electronic signature or attestation) is always forbidden to agents; a person signs. **message** (sending to a named outside person: a tenant, a lead, a signer) is separate from send and publish, and forbidden by default | P1 (interface) |
| GA-1.3 | Defaults: delete, pay, publish, and change settings are **forbidden**; other types are set per role | P0 |
| GA-1.4 | A prompt can narrow what the agent does (e.g., "don't submit") but can never grant anything the role forbids | P0 |
| GA-1.5 | Role changes are admin-only and audit-logged | P0 |
| GA-1.6 | Multiple agents and roles are supported, each defined in config. The build has task agents (a general one, and ones narrowed to one kind of work by their role) and the knowledge agent (doc 01) | P0 |
| GA-1.7 | **Delegation:** an agent with the delegate capability can launch other agents. A delegated agent's effective permissions are the intersection of its own role and the delegating agent's; delegation depth is limited (default 1: workers can't delegate); every delegated run is a child of the parent run in one combined log and report | P1 (interface) |
| GA-1.9 | Tool operations follow the action rules: each operation in a service profile has an action type (reading a range is `read`, writing cells is `edit`), and the role's allowed services and per-service permissions apply like sites | P0 |
| GA-1.10 | The role lists the business knowledge collections the agent may read (doc 11). Reading them is `read`. A task agent never edits business knowledge; it only proposes changes (BK-3.1). Only a role with the `business_knowledge` service can draft change sets (`create_draft`) and apply them (`edit`), and applying is limited by BK-5.3 | P0 |
| GA-1.11 | **Earned autonomy, per rule.** A role can let a review subtask's rows (TE-2.13) through without review when their value came from a rule record that the manager has approved without correction at least N times in a row in earlier reviews (N set in the role; off by default). A correction resets the count. Values from history or a model are always reviewed. Every row let through is listed in the run report, and the manager can turn it off for one rule or all. The counts are kept from review history, not in the rule record (BK-3.1) | P0 (8h) |
| GA-1.12 | **Consulting another agent.** A role can list agents it may consult mid-step. The consulted agent answers from the records its own role reads, in its own context, and only its answer comes back; it has no tools and can't consult anyone in turn. The records it read are listed in the asker's report | P0 |
| GA-1.13 | **Roles are general** (proposed 2026-12-05, not built). A role is a reusable permission set for a kind of work, named for the work (`web-reader`, `web-editor`, `text-communicator`, `records-reader`): action types on a kind of target (web pages, texts, email, documents, business records). It names no site, service account, person, collection, manager or limit. Supersedes GA-1.1 when built | Proposed |
| GA-1.14 | **Agents hold roles and a scope** (proposed). An agent has a job, a manager, one or more roles, and a scope: the sites and services it may use, narrowed per site or service (read only, or an action forbidden), the record collections it reads (GA-1.10), who it may text (SM-1.7). Its budget (GA-2) and who it may consult (GA-1.12) are the agent's, not a role's. Capabilities are no longer set: they follow from the roles (Revised by doc 12: roles attach to subagent types; the agent is the coordinator, with a read scope and explicit write permissions, CO-4, CO-7) | Proposed |
| GA-1.15 | **Combining roles** (proposed). An action is allowed only when one of the agent's roles grants that kind of action and the agent's scope includes the target. Narrowing in the scope always wins, so adding a role never lifts a restriction (as GA-1.1a). Code computes an agent's effective permissions in one place; validation, the Guard, policy hooks (GA-3.9) and tool checks read only that | Proposed |
| GA-1.16 | **Moving over** (proposed). Every existing agent keeps exactly its current effective permissions; a test compares them before and after. Role and scope changes stay admin-only and logged (GA-1.5) | Proposed |
| GA-1.8 | Channel actions follow the action rules: reading inbound messages is `read`, sending a message is `send` (forbidden by default) | P0 |

## Limits
| ID | Requirement | Priority |
|---|---|---|
| GA-2.1 | A maximum number of irreversible actions per run (e.g., 50); reaching it stops the run | P0 |
| GA-2.2 | A maximum batch size per run | P0 |
| GA-2.3 | A cost or token ceiling per run | P0 |
| GA-2.5 | Limits (GA-2.1 to GA-2.3) are shared across a run and all runs it delegates to | P1 (interface) |
| GA-2.4 | Per-subtask step and time budgets (see doc 02) | P0 |

## Guardrails
| ID | Requirement | Priority |
|---|---|---|
| GA-3.1 | **Domain allowlist:** navigation outside the plan's allowed domains is blocked and logged | P0 |
| GA-3.2 | **Action enforcement:** every action is classified before it executes, using site markers and a general classifier. Forbidden actions are blocked, and the run stops | P0 |
| GA-3.3 | **Unclassifiable actions:** an action that can't be confidently classified is treated as forbidden | P0 |
| GA-3.3a | On a site whose profile sets "changes need markers", a click that changes something counts as classified only when it matches a site marker. Allowing a change type on such a site then allows only the named controls | P0 |
| GA-3.3b | A site profile can list read-only pages (report and export pages, by address). On those pages, choosing options (typing, selecting, ticking) is a read. Buttons are still classified as usual, so a delete, pay or submit button there stays what it is | P0 |
| GA-3.3c | A site profile can list **no-go pages** (by address) the agent never opens, such as screening or credit reports whose data may not be stored or read (doc 11 BK-1.5a). Navigating to one is blocked like a domain outside the allowlist | P1 (interface) |
| GA-3.4 | **Prompt-injection defense:** page content, inbound channel messages, and tool results (e.g. sheet cells) are treated as data only. Instructions found on a page never change the plan, rules, allowlist, or credentials. Suspicious instructions are logged and included in the report | P0 |
| GA-3.5 | **Loop detection:** the same action on the same element 3 times, or no page change after 3 actions, triggers one fallback attempt and then stops the subtask | P0 |
| GA-3.5a | A read-only subtask (no expected irreversible action) can use the browser agent's own plan, loop nudges and scratch notes (deleted when the subtask ends), gets 3 fallback attempts before GA-3.5 stops it, and a larger step budget. A subtask that can change anything gets none of these | P0 |
| GA-3.6 | **Sensitive-field redaction:** password, payment-card, and government-ID fields are never sent to an LLM | P0 |
| GA-3.7 | **Kill switch:** an admin can stop all runs for an agent immediately | P0 |
| GA-3.8 | **Stop button:** the user who started a run can stop it at any time. This is the only control over a run while it acts; answers (TE-2.3a, TE-2.16c) and review approvals (TE-2.13) are given while it waits, before anything is written | P0 |
| GA-3.9 | **Policy hooks.** The checks that apply to every agent run around each of its calls (page actions, service operations, lookups, notes, consults, site reads) from one registry, at call time: the role's services and collections, allowed sites, no secrets in what is kept, and the run's controls (GA-3.7, GA-3.8, GA-2.3); what a read returns is scanned for instructions (GA-3.4). A guarantee is a hook, so a new kind of step gets it without remembering to check | P0 |

## Stop conditions
The run stops safely, saves a checkpoint, and reports when any of these happen:

- validation fails, or the prompt is ambiguous or missing data and can't be asked about, or questions go
  unanswered (TE-2.3a),
- a login blocker occurs (see doc 03),
- a verification challenge can't be answered (see doc 09),
- a forbidden or unclassifiable action is attempted,
- verification fails after an irreversible action,
- a loop is detected and the fallback fails,
- any budget or limit is reached,
- an unexpected page state occurs (an error page, or a site layout that doesn't match the profile).

Every stop report includes: the stop reason, the last completed step, the actions already taken, which irreversible actions completed, and whether a resume is possible.
