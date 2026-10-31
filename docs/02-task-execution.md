# 02 — Task Execution

> **MVP specification.** This document is part of the Browser Task Agent MVP spec. Scope is defined in 00-overview.md, and build rules are in CLAUDE.md.
>
> **Priority key:** **P0** = required for the MVP; build it. **P1** = not part of the MVP; do not build it.

## Prompt input
| ID | Requirement | Priority |
|---|---|---|
| TE-1.1 | A free-text prompt is the only run input. It contains the goal, the sites, any data, constraints, and the expected output | P0 |
| TE-1.2 | A recommended prompt structure is shown as placeholder guidance (goal, sites, data, constraints, expected output), but it isn't enforced | P0 |
| TE-1.3 | Data included in the prompt (e.g., lists of rows) is extracted into structured inputs during planning | P0 |
| TE-1.4 | Users can save prompts and re-run them | P1 |

## Planning
| ID | Requirement | Priority |
|---|---|---|
| TE-2.1 | The planner breaks the prompt into ordered subtasks. Each subtask has one target (a site or a tool service; another agent is P1 (interface)) and a goal, inputs, an expected output schema, and success criteria | P0 |
| TE-2.1a | A subtask's goal names every value from the prompt that identifies what to open or act on (which record, account, unit, item). It never generalizes them ("the unit"), because the browser agent sees only the goal | P0 |
| TE-2.2 | The planner tags every expected irreversible action | P0 |
| TE-2.3 | If the prompt is ambiguous or missing data the task needs, the run stops with a report explaining what's missing. The planner never fills gaps with assumptions | P0 |
| TE-2.4 | The plan validator checks that every site has a profile and is allowed for the agent, that no planned action is forbidden by the role, that subtask count and batch size are within limits, and that the required credentials exist | P0 |
| TE-2.5 | A failed validation stops the run before any site is touched, with a specific reason | P0 |
| TE-2.6 | The final plan is recorded in the run log | P0 |
| TE-2.8 | A coordinator's plan assigns subtasks to other agents by capability; each assignment is validated against the delegation rules (GA-1.7) | P1 (interface) |
| TE-2.7 | Planning resolves user knowledge per doc 08 and business knowledge per doc 11. Calculation steps use stored formulas (the user's, or the customer's rule records), and each subtask receives only its relevant entries and records | P0 |

## Execution
| ID | Requirement | Priority |
|---|---|---|
| TE-3.1 | Each subtask runs as a separate, short run of the executor for its target's capability, with only its own context. Browser subtasks use Browser Use | P0 |
| TE-3.2 | The page is represented primarily by the accessibility tree or simplified DOM, with screenshots as a fallback | P0 |
| TE-3.3 | Available actions are limited to: navigate, click, type, select, scroll, switch tab, extract, wait, finish | P0 |
| TE-3.4 | Site profile notes (including navigation notes: where things are, e.g. "the property list is under Dashboard → Properties"), plus the user's knowledge entries and the business records relevant to that subtask, are added to the prompt for each subtask on that site | P0 |
| TE-3.8 | A tool subtask names one operation from the service's profile and its arguments. The tool executor runs it by code with the customer's connected account, and its result is the subtask's structured output (doc 10) | P0 |
| TE-3.7 | A verification challenge during a subtask (e.g. "Verify it's you" after a click) pauses the executor and goes to the Verification service (doc 09). The executor never answers it itself | P0 |
| TE-3.5 | Each subtask has a step budget (default 25) and a time budget (default 5 minutes) | P0 |
| TE-3.6 | Batch work processes one row per iteration, with per-row status | P0 |

## Form filling (map-then-fill)
| ID | Requirement | Priority |
|---|---|---|
| TE-4.1 | Before filling, extract all form fields: label, name, type, required flag, and options | P0 |
| TE-4.2 | A single LLM call maps inputs to fields and returns structured JSON | P0 |
| TE-4.3 | Fields are filled by deterministic code | P0 |
| TE-4.4 | A required field with no mapped value stops that row or subtask with a report. Values are never guessed | P0 |
| TE-4.5 | Filled values are read back and checked against the mapping before any submit | P0 |
| TE-4.6 | Fields the mapper can't resolve fall back to agent-driven filling, logged for site profile improvement | P1 |

## State and checkpoints
| ID | Requirement | Priority |
|---|---|---|
| TE-5.1 | Subtask outputs are stored as structured JSON by the orchestrator, not in agent memory | P0 |
| TE-5.2 | Outputs are validated against the expected schema before the next subtask starts | P0 |
| TE-5.3 | Completed subtasks and batch rows are checkpointed | P0 |
| TE-5.4 | A stopped run can be resumed from its checkpoint by re-submitting it from run history; no new input is needed | P0 |
| TE-5.5 | A resume never repeats a completed irreversible action | P0 |

## Verification
| ID | Requirement | Priority |
|---|---|---|
| TE-6.1 | After each subtask, the verifier checks page state against the success criteria, independently of the executor's claim | P0 |
| TE-6.2 | After each irreversible action, the verifier confirms the expected result (e.g., a confirmation message, or the new record appearing) | P0 |
| TE-6.3 | A failed verification allows one retry for reversible steps; for irreversible steps, the run stops immediately | P0 |
| TE-6.4 | Verification evidence (screenshot, matched text) is logged | P0 |
