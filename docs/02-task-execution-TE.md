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
| TE-2.1b | A browse subtask carries an approach decided by the planner: the pages to open, in order, and how to read each. A list or a set of facts is read from the page's text, not by scrolling through it | P0 |
| TE-2.2 | The planner tags every expected irreversible action | P0 |
| TE-2.3 | If the prompt is ambiguous or missing data the task needs, the planner never fills the gap with an assumption. It asks (TE-2.3a), or the run stops with a report explaining what's missing | P0 |
| TE-2.3a | **Questions before execution.** When the gaps can be answered by a person, the run asks the requester instead of stopping: one batch of at most 5 specific questions (multiple choice where the answer is one of known options), each asking for one value and naming what it resolves. The run waits (`waiting_for_answer`) and plans again with the prompt plus the answers. Questions are asked only before any site, sheet, file or record is touched. At most 2 rounds per run; no answer within the wait (default 48 hours) stops the run with a report | P0 |
| TE-2.3b | Only the requester or the agent's manager can answer, in-app (CLI first). Answers are untrusted data like the prompt: they're scanned for secrets (CR-2.7), and they can't grant actions, add sites or change limits (GA-1.4). Questions and answers are in the run log | P0 |
| TE-2.3c | Questions through the agent's channels (an email the requester replies to) | P1 (interface) |
| TE-2.4 | The plan validator checks that every site has a profile and is allowed for the agent, that no planned action is forbidden by the role, that subtask count and batch size are within limits, and that the required credentials exist | P0 |
| TE-2.5 | A failed validation stops the run before any site is touched, with a specific reason | P0 |
| TE-2.6 | The final plan is recorded in the run log | P0 |
| TE-2.9 | **Granularity**, checked by the validator: a subtask has one target; at most one kind of irreversible action (submit, or send, ...); browse subtasks are read-only (changes happen in form and tool subtasks; on an existing record a form subtask's agent may make the edit, TE-4.9); a tool subtask is one operation. A plan that breaks a rule fails validation with the rule named | P0 |
| TE-2.10 | **Forms on existing records.** A form subtask says whether each row creates something new or acts on an existing record (a lease, an invoice). For an existing record it names the row fields that identify it (`locate_by`, e.g. unit and address). Each row then finds its own record (TE-4.7); a form found once is never reused for another row's record | P0 |
| TE-2.11 | Remembering finished items (a bill already split for an account and period), so a repeated task doesn't redo them | P1 (interface) |
| TE-2.8 | A coordinator's plan assigns subtasks to other agents by capability; each assignment is validated against the delegation rules (GA-1.7) | P1 (interface) |
| TE-2.12 | **Planning in stages** (milestone 8g). An outline step turns the prompt into subtasks: kind, target (a site, or a service and operation), goal, records, input source and order, with no per-kind details. Code validates the outline (TE-2.4, TE-2.9). Then one detailer per subtask, run in parallel with its own short prompt, adds its kind's details: browse (approach, output fields), form (form target, locate_by), calculate (formula args), tool (args, with the service's own rules from its profile). Each detailer sees only its subtask, the subtask's records and the operation's schema. A rule for one kind or service lives only in that detailer's prompt or the service profile, never in the outline prompt | P0 |
| TE-2.12a | Code derives what it can instead of the model: action types and irreversible actions from the subtask's kind and the operation's listed type (TE-2.2), the question cap and rounds (TE-2.3a), granularity (TE-2.9) | P0 |
| TE-2.12b | The outline step and every detailer return the values they're missing. Code merges them, drops duplicates and keeps the 5 the plan depends on most, as one round of questions (TE-2.3a), still before anything is touched. With the answers, only the stages that need them run again: the outline, or one subtask's details | P0 |
| TE-2.13 | **Review before writing** (milestone 8h). A subtask can be marked `review`: when it finishes, the run ends (completed, "waiting for review") with that subtask's output rows as a review list, before any later subtask runs. The manager approves, corrects or drops rows in one place (CLI first, then the run page). Approving starts a follow-up run of the remaining subtasks with the approved rows as their input, recording which review it came from. Code marks the step `review` whenever a form step acts on a model's suggestions (`classify_rows`) or removes the rows it gives; a prompt can't waive it (GA-1.4). Approved rows beyond the role's batch size (GA-2.2) are written in batches: the run writes the first, and each next batch is a follow-up run the manager starts after checking the last one. Nothing is approved during a run (GA-3.8 stays the only runtime control); a review not acted on within its wait (default 7 days) expires and nothing is written. Rows a role lets through without review (GA-1.11) skip the list and go straight to the follow-up | P0 (8h) |
| TE-2.7 | Planning resolves user knowledge per doc 08 and business knowledge per doc 11. Calculation steps use stored formulas (the user's, or the customer's rule records), and each subtask receives only its relevant entries and records | P0 |

## Execution
| ID | Requirement | Priority |
|---|---|---|
| TE-3.1 | Each subtask runs as a separate, short run of the executor for its target's capability, with only its own context. Browser subtasks use Browser Use | P0 |
| TE-3.2 | The page is represented primarily by the accessibility tree or simplified DOM, with screenshots as a fallback | P0 |
| TE-3.3 | Available actions are limited to: navigate, click, type, select, scroll, switch tab, extract, wait, finish | P0 |
| TE-3.3a | **upload**: put a file the plan names from the file store into a site's file input, attached by code (the native file picker is browser UI the agent can't see). No other file can be uploaded | P1 (interface) |
| TE-3.4 | Site profile notes (including navigation notes: where things are, e.g. "the property list is under Dashboard → Properties"), plus the user's knowledge entries and the business records relevant to that subtask, are added to the prompt for each subtask on that site | P0 |
| TE-3.8 | A tool subtask names one operation from the service's profile and its arguments. The tool executor runs it by code with the customer's connected account, and its result is the subtask's structured output (doc 10) | P0 |
| TE-3.7 | A verification challenge during a subtask (e.g. "Verify it's you" after a click) pauses the executor and goes to the Verification service (doc 09). The executor never answers it itself | P0 |
| TE-3.5 | Each subtask has a step budget (default 25) and a time budget (default 5 minutes) | P0 |
| TE-3.6 | Batch work processes one row per iteration, with per-row status | P0 |

## Form filling (map-then-fill)
| ID | Requirement | Priority |
|---|---|---|
| TE-4.1 | Before filling, extract all form fields: label, name, type, required flag, and options. A search or filter box (a list's search, a dropdown's "type to filter") is never a form field | P0 |
| TE-4.2 | A single LLM call maps inputs to fields and returns structured JSON | P0 |
| TE-4.3 | Fields are filled by deterministic code | P0 |
| TE-4.4 | A required field with no mapped value stops that row or subtask with a report. Values are never guessed | P0 |
| TE-4.5 | Filled values are read back and checked against the mapping before any submit | P0 |
| TE-4.7 | For a row acting on an existing record, the agent is given only that row's `locate_by` values to find the record and open the form. Before anything is filled (some pages save each change as it's made), and again right before an irreversible submit, code checks that the page shows every `locate_by` value; if any is missing, the row stops before submitting | P0 |
| TE-4.8 | **Group edits.** A form subtask on existing records can set the same values on many records at once where the site has a bulk edit (a site marker names it: added by an admin, or proposed from runs and reviewed, SP-1.7). Code groups the input rows by the values to set; each group is one iteration: select exactly the group's records (by their `locate_by` values), check before the irreversible click that the selection holds those records and no others (as TE-4.7), set the values, and read back every record. Each record changed counts toward GA-2.1. A site with no bulk edit falls back to one row per iteration (TE-3.6), each by the form or by the agent (TE-4.9) | P0 (8h) |
| TE-4.9 | **Agent edits on existing records.** When a form subtask's existing record has no form field for some value to set (the site edits in place, or its controls aren't form fields), the agent makes the edit, between code checks. Code decides before anything is filled: the form is used when it's a real form (its fields are inside a `<form>`) and the mapping places every value to set. The agent is given only the record's `locate_by` values and the values to set. Before it starts, code checks the page shows the record (as TE-4.7). It may only edit: creating, submitting, deleting, sending and paying stay forbidden, and clicking a value to set counts as choosing it (its text is data, never a control's name). A value that isn't offered stops the row; no near match. After, code reads back every value from the page and checks the record is still the one shown; a mismatch retries once (TE-6.3), then stops. When the input rows carry more than the change (a whole exported row), the subtask's `set_fields` names the fields to set and the rest of the row is dropped before anything else sees it; a row with nothing to set is skipped. One record per iteration; each counts toward GA-2.1. A subtask that doesn't save (`submit` false) stops, since such a page saves as it goes | P0 (8h) |
| TE-4.10 | **Removing existing records.** A form subtask on existing records whose action types include `delete` (and whose role allows it on that site) removes each row's record instead of setting values: code checks the record (TE-4.7), the agent may use only that record's own delete control and its confirmation (planned irreversible actions, reserved), and afterwards code checks the record no longer shows on the page it was found on, then the verifier confirms (TE-6.2: checked once the agent is done, since a removal may take a click and a confirmation). One record per iteration; each counts toward GA-2.1. An icon-only control is named by its icon (GA-3.2), so a trash icon is classified as delete, never guessed | P0 (8h) |
| TE-4.6 | Fields the mapper can't resolve fall back to agent-driven filling, logged for site profile improvement. The existing-record case is TE-4.9 (P0); new records stay P1 | P1 |

## State and checkpoints
| ID | Requirement | Priority |
|---|---|---|
| TE-5.1 | Subtask outputs are stored as structured JSON by the orchestrator, not in agent memory | P0 |
| TE-5.2 | Outputs are validated against the expected schema before the next subtask starts | P0 |
| TE-5.3 | Completed subtasks and batch rows are checkpointed | P0 |
| TE-5.4 | A stopped run can be resumed from its checkpoint by re-submitting it from run history; no new input is needed | P0 |
| TE-5.5 | A resume never repeats a completed irreversible action | P0 |
| TE-5.6 | Rows are checkpointed at milestones (record located with its URL, form open, submit started, submitted), and a retry starts from the last milestone instead of from the site's start page | P0 |
| TE-5.7 | **Retry subtask N:** a stopped run can rerun subtask N and the subtasks after it, after the cause is fixed (a site profile, a credential, a record). Earlier subtasks aren't rerun; their stored outputs are N's inputs. Rows already submitted stay done. The run log records the attempt and the profile and knowledge versions it used | P0 |
| TE-5.8 | **Re-plan subtask N:** the planner rewrites only subtask N into 1 to 3 subtasks, given the prompt, the plan, earlier outputs and the stop report. Earlier subtasks are fixed; the whole new plan is validated again, and it may not add an irreversible action type that subtask N didn't have. The previous plan stays in the run's plan history | P0 |
| TE-5.8a | A tool step that fails only because it names a column its file doesn't have, or a form step whose locate_by or set_fields name a field its input rows don't have (it stops before its first row), (planned before the file existed: an export's header can differ from the site's screen) is re-planned by the run itself, once per step, from the error that lists the file's columns, and the run goes on. Nothing has changed at that point: it's a read of a stored file | P0 (8h) |
| TE-5.9 | A completed subtask can be rerun only if it took no irreversible action. Subtasks after it that used its output are reset and rerun too | P0 |

## Verification
| ID | Requirement | Priority |
|---|---|---|
| TE-6.1 | After each subtask, the verifier checks page state against the success criteria, independently of the executor's claim | P0 |
| TE-6.2 | After each irreversible action, the verifier confirms the expected result (e.g., a confirmation message, or the new record appearing) | P0 |
| TE-6.3 | A failed verification allows one retry for reversible steps; for irreversible steps, the run stops immediately | P0 |
| TE-6.4 | Verification evidence (screenshot, matched text) is logged | P0 |
