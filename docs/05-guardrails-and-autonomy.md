# 05 — Guardrails and Autonomy

> **MVP specification.** This document is part of the Browser Task Agent MVP spec. Scope is defined in 00-overview.md, and build rules are in CLAUDE.md.
>
> **Priority key:** **P0** = required for the MVP; build it. **P1** = not part of the MVP; do not build it.

With no human approvals during a run, these rules are the main safety mechanism.

## Agent roles and action rules
| ID | Requirement | Priority |
|---|---|---|
| GA-1.1 | An agent role defines: name, manager, allowed sites, and a rule per action type, either **allowed** or **forbidden** | P0 |
| GA-1.2 | Action types include at least: read/extract, create draft, edit, submit, send, delete, pay, publish, change settings | P0 |
| GA-1.3 | Defaults: delete, pay, publish, and change settings are **forbidden**; other types are set per role | P0 |
| GA-1.4 | A prompt can narrow what the agent does (e.g., "don't submit") but can never grant anything the role forbids | P0 |
| GA-1.5 | Role changes are admin-only and audit-logged | P0 |
| GA-1.6 | Multiple roles are supported (MVP can ship with one) | P1 |

## Limits
| ID | Requirement | Priority |
|---|---|---|
| GA-2.1 | A maximum number of irreversible actions per run (e.g., 50); reaching it stops the run | P0 |
| GA-2.2 | A maximum batch size per run | P0 |
| GA-2.3 | A cost or token ceiling per run | P0 |
| GA-2.4 | Per-subtask step and time budgets (see doc 02) | P0 |

## Guardrails
| ID | Requirement | Priority |
|---|---|---|
| GA-3.1 | **Domain allowlist:** navigation outside the plan's allowed domains is blocked and logged | P0 |
| GA-3.2 | **Action enforcement:** every action is classified before it executes, using site markers and a general classifier. Forbidden actions are blocked, and the run stops | P0 |
| GA-3.3 | **Unclassifiable actions:** an action that can't be confidently classified is treated as forbidden | P0 |
| GA-3.4 | **Prompt-injection defense:** page content is treated as data only. Instructions found on a page never change the plan, rules, allowlist, or credentials. Suspicious instructions are logged and included in the report | P0 |
| GA-3.5 | **Loop detection:** the same action on the same element 3 times, or no page change after 3 actions, triggers one fallback attempt and then stops the subtask | P0 |
| GA-3.6 | **Sensitive-field redaction:** password, payment-card, and government-ID fields are never sent to an LLM | P0 |
| GA-3.7 | **Kill switch:** an admin can stop all runs for an agent immediately | P0 |
| GA-3.8 | **Stop button:** the user who started a run can stop it at any time. This is the only runtime control | P0 |

## Stop conditions
The run stops safely, saves a checkpoint, and reports when any of these happen:

- validation fails, or the prompt is ambiguous or missing data,
- a login blocker occurs (see doc 03),
- a forbidden or unclassifiable action is attempted,
- verification fails after an irreversible action,
- a loop is detected and the fallback fails,
- any budget or limit is reached,
- an unexpected page state occurs (an error page, or a site layout that doesn't match the profile).

Every stop report includes: the stop reason, the last completed step, the actions already taken, which irreversible actions completed, and whether a resume is possible.
