# 00 — Overview and Scope

> **MVP specification.** This document is part of the Browser Task Agent MVP spec. Scope is defined in 00-overview.md, and build rules are in CLAUDE.md.
>
> **Priority key:** **P0** = required for the MVP; build it. **P1** = not part of the MVP; do not build it.

**Product:** Browser Task Agent ("Limited Employee") MVP
**Status:** Draft v2.0, October 20, 2026

## Document set
| Doc | Contents |
|---|---|
| 00-overview.md | Product summary, scope, success criteria, launch task selection |
| 01-architecture.md | Components, execution flow, model configuration, data model |
| 02-task-execution.md | Prompt input, planning, execution, form filling, state, verification |
| 03-credentials-and-login.md | Credential sources, handling rules, login runner |
| 04-site-profiles.md | Per-site configuration |
| 05-guardrails-and-autonomy.md | Agent roles, autonomy rules, guardrails, stop conditions |
| 06-ui-and-observability.md | Screens, logging, non-functional requirements |
| 07-evaluation-and-rollout.md | Eval set, milestones, open questions |
| 08-user-knowledge.md | Per-user formulas, procedures, defaults, and definitions |

## Product summary
A browser-based AI agent that carries out defined tasks across a small set of websites without supervision, like a limited employee. **The only input to a run is the task prompt.** The agent plans, logs in with stored credentials, executes, verifies its own work, and reports the outcome. No human approves plans or actions during a run.

## Positioning
The agent is a **limited employee** with:

- a defined role (allowed sites, allowed actions),
- its own credentials,
- a fixed set of actions it may take independently and actions it may never take,
- a named manager who receives reports and failure notices,
- a full activity log.

## Differentiation
Browser Use is unreliable on multi-site, multi-turn tasks that need logins. It gets stuck on login, fails to find form fields, loops, and loses context across sites. This product uses Browser Use as its page engine and adds an orchestration layer that targets those failures directly.

## Design principle: safety without runtime approvals
With no human in the loop, safety comes from three places:

1. **Role limits decided in advance.** Every action is either *allowed* or *forbidden* for the agent, with nothing in between.
2. **Automated checks.** Validation runs before execution, verification after each step, and hard limits throughout.
3. **Stop, don't guess.** When something is uncertain, the run stops safely and reports. It never improvises.

## In scope
- 3 launch tasks across 2–3 supported sites
- Tasks of up to roughly 5 subtasks; data may be included inline in the prompt (e.g., a list of rows)
- Credentials from a secrets store, or entered manually by users ahead of time for permitted sites
- Automated login, including TOTP-based MFA
- User knowledge (formulas, site procedures, defaults, definitions) maintained by each user and applied to their runs
- Autonomous execution with stop-and-report on blockers
- Run logs and outcome reports

## Out of scope (MVP)
- Teaching by demonstration
- Human approval of plans or actions during a run
- Mid-run human input or manual takeover
- File uploads or structured inputs other than the prompt
- Unsupported sites or open-ended web tasks
- Scheduled runs, parallel agents, public API, mobile
- Bypassing CAPTCHAs or bot detection
- SMS, push, or hardware-key MFA

## Success criteria
| Metric | Target |
|---|---|
| Completion rate on the eval set | ≥ 85% |
| Wrong-action rate | 0 on irreversible actions; < 2% overall |
| Safe-stop rate (blockers handled by stopping cleanly rather than guessing) | 100% |
| Login success rate (with valid credentials) | ≥ 95% |
| Improvement over raw Browser Use | Clear, measurable improvement in completion rate |

## Launch task selection
Score each candidate 1–5 per criterion. Pick the top 3, including at least one task raw Browser Use has already failed on.

| Criterion | What good looks like |
|---|---|
| Frequency | Weekly or more, by more than one person |
| Pain | 10+ minutes of manual work per run |
| Site count | 1–2 sites per task |
| Reversibility | Mistakes are recoverable. **This weighs more heavily now that there are no runtime approvals.** |
| Verifiability | Success can be confirmed on the page |
| Prompt-describable | The full task and its data fit in one prompt |
| Login feasibility | Credentials can be stored; MFA is TOTP-based or absent |
| Automation permitted | Site terms allow automated access |

**Per selected task, deliver:** a reference prompt, checkable success criteria, a site profile for each site involved, and 5+ eval variants.
