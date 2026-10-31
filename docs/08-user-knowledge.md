# 08 — User Knowledge

> **MVP specification.** This document is part of the Browser Task Agent MVP spec. Scope is defined in 00-overview.md, and build rules are in CLAUDE.md.
>
> **Priority key:** **P0** = required for the MVP; build it. **P1** = not part of the MVP; do not build it.

User knowledge is what the agent knows about how a specific user works: their formulas, preferences, defaults, and terminology. Like credentials, it's set up ahead of time and isn't a run input. The prompt remains the only run input; knowledge fills in the "how this person usually does it" details so the prompt can stay short.

Facts about the business itself (its properties, units, accounts, shared rules) are not user knowledge: they belong
to the customer and live in business knowledge (doc 11).

## How it differs from site profiles
| | Site profile (doc 04) | User knowledge |
|---|---|---|
| Owner | Admin | Each user |
| Describes | How the site works (locators, quirks, markers) | How this user works (formulas, preferences, defaults) |
| Applies to | Every run on that site | Only this user's runs |

## Knowledge types
| Type | Example | How it's used |
|---|---|---|
| **Formula** | "Late fee = 3% of amount if more than 30 days overdue, rounded to cents" | Stored as a structured, named formula. Run by the deterministic calculation step, never computed by an LLM |
| **Site procedure** | "On site A, filter by Region = West and use the Net column, not Gross" | Added to the context of subtasks on that site |
| **Default value** | "Default project code is OPS-114" | Fills a value when the prompt doesn't specify one |
| **Definition** | "'Overdue' means more than 30 days past due date" | Resolves terms used in prompts |

## Knowledge entry structure
| Field | Description |
|---|---|
| Name | Short reference name, e.g., "late fee formula" |
| Type | Formula, site procedure, default value, or definition |
| Site tag | Site(s) the entry applies to, or none for global |
| Content | Free text for procedures and definitions; structured fields for formulas and defaults |
| Formula fields | Inputs (with types), expression, output, rounding rule, units/currency |
| Version, updated_at, last_used_at | For audit and staleness |

## Requirements

### Managing knowledge
| ID | Requirement | Priority |
|---|---|---|
| UK-1.1 | Users can create, edit, and delete their own knowledge entries in a Knowledge screen | P0 |
| UK-1.2 | Formulas are entered in plain language, converted by an LLM into a structured expression, and shown back to the user in readable form with a worked example before saving | P0 |
| UK-1.3 | Users can test a formula with sample inputs before saving | P0 |
| UK-1.4 | Every edit creates a new version; earlier versions stay viewable | P0 |
| UK-1.5 | Entries are scanned for passwords, tokens, and other secrets; matches are rejected with a pointer to the Credentials screen | P0 |
| UK-1.6 | Entries unused for 90+ days are flagged as possibly stale | P1 |
| UK-1.7 | After a run, the agent may *suggest* new or updated entries (e.g., "you used Net instead of Gross again"). Suggestions are saved only when the user accepts them, outside the run | P1 |
| UK-1.8 | Team-shared knowledge entries, managed by the agent's manager | Superseded by doc 11 (business knowledge) |

### Using knowledge in runs
| ID | Requirement | Priority |
|---|---|---|
| UK-2.1 | During planning, the planner receives the user's knowledge index (names, types, site tags) and resolves which entries the run needs | P0 |
| UK-2.2 | Each subtask receives only the entries relevant to it: entries tagged with that subtask's site, plus any entries the plan references. Unrelated knowledge is never added | P0 |
| UK-2.3 | Calculation subtasks use the stored structured formula directly. The LLM doesn't reinterpret it | P0 |
| UK-2.4 | If the prompt refers to knowledge that doesn't exist ("use my usual formula") or matches more than one entry, the run stops with a report. It never guesses | P0 |
| UK-2.5 | Knowledge entries in use are captured at plan time and stay fixed for the whole run, including resumes, so edits mid-run can't change a run already in progress | P0 |
| UK-2.6 | Each run log records which entries and versions were used in which subtasks | P0 |

### Precedence and safety
| ID | Requirement | Priority |
|---|---|---|
| UK-3.1 | Precedence order: role rules and guardrails, then the prompt, then business knowledge (doc 11), then user knowledge, then site profile notes | P0 |
| UK-3.2 | When the prompt contradicts a knowledge entry, the prompt wins, and the conflict is noted in the outcome report | P0 |
| UK-3.3 | Knowledge can never grant a forbidden action, add a site outside the role, or change limits. Entries that try (e.g., "always submit without checking") are ignored and flagged | P0 |
| UK-3.4 | Knowledge is treated as the user's instructions, not as trusted system configuration; the plan validator still checks everything derived from it | P0 |
| UK-3.5 | Users can only read and edit their own knowledge; admins can view it for audit | P0 |

## Example: site A → calculation → site B
Prompt: *"Apply my late fees to this month's overdue invoices from site A and post them in site B."*

1. **Planning** resolves "my late fees" to the user's *late fee formula* (v3) and "overdue" to their *overdue definition*. It also picks up a site A procedure entry ("use the Net column").
2. **Site A subtask** receives the overdue definition and the site A procedure, then extracts the invoices with net amounts.
3. **Calculation** runs late fee formula v3 deterministically on the extracted values.
4. **Site B subtask** receives only the calculated values plus any site B entries.
5. **The report** lists the knowledge entries and versions used.
