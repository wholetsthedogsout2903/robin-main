# 11 — Business Knowledge

> **MVP specification.** This document is part of the Browser Task Agent MVP spec. Scope is defined in 00-overview.md, and build rules are in CLAUDE.md.
>
> **Priority key:** **P0** = required for the current milestone; build it. **P1** = not part of it; do not build it. **P1 (interface)** = not built, but config and interfaces may name it, and choosing it stops the run cleanly.

A new employee is handed the company binder: which properties we own, where they are, which units each has, which
utility account covers which building, how shared bills are split. They look things up there instead of asking every
time, and they don't rewrite it on their own; they tell their manager when it's wrong.

Business knowledge is that binder for a customer's agents. It holds **facts about the customer's business** that
tasks refer to again and again, as structured records. The prompt can then say "split this month's DTE bills" and
the agent already knows which properties, units, accounts and split rule that means.

## How it differs from user knowledge and site profiles
| | Site profile (doc 04) | User knowledge (doc 08) | Business knowledge (this doc) |
|---|---|---|---|
| Owner | Platform admin | Each user | The customer: maintained by the agent's manager |
| Describes | How a site works | How one person works (preferences, personal formulas) | What the business is: its properties, units, accounts, rules |
| Shape | Config file | Entries (mostly text, some formulas) | Typed records with fields and links between them |
| Shared by | Every customer using the site | That user's runs | Every agent of the customer whose role allows the collection |
| Changed by | Reviewed config change | The user, any time | The manager, or a run's proposal the manager accepts |

Rule of thumb: if it would still be true after the user who wrote it left the company, it's business knowledge.

## Collections
Records live in typed collections. Each collection has a schema (required fields, types, links), so code can check
records and calculations can bind to fields without a model reading free text.

| Collection | Example fields | Links | Priority |
|---|---|---|---|
| **Property** | name, address, city, type, status (active, sold) | has Units | P0 |
| **Unit** | label ("2B"), property, bedrooms, status (occupied, vacant) | belongs to Property | P0 |
| **Utility account** | provider (DTE), service (electric, gas), account number, meters, service address | covers Property and/or Units | P0 |
| **Rule** | name, description, formula_spec (as doc 08 formulas), effective_from | applies to Properties, Units, Utility accounts | P0 |
| **Note** | title, text: a fact that fits no collection ("the Elm St basement meter is shared with the laundry") | optional links to any record | P0 |
| **Contact** | name, role (vendor, utility, maintenance), channel address | optional links | P1 (interface) |
| **Tenant / lease** | tenant name, unit, start and end dates | belongs to Unit | P1 (interface): decided with step 5 of the utility split |

New collections are a reviewed schema change (like a site profile change), not something a run or user can create.

### External identifiers
The same thing has different names in different systems: "Unit 2B" in the sheet's column header, "2B - 123 Maple"
on Apartments.com, a meter number on the DTE bill. Each record keeps its **external identifiers**, keyed by system
(`apartments`, `dte`, `google_sheets:<sheet id>`). This is how outputs from one subtask are matched to records by
code, not by a model's guess.

## Record structure
| Field | Description |
|---|---|
| id, collection | Stable id; never reused |
| fields | Values, checked against the collection's schema |
| links | Ids of related records (Unit → Property) |
| external_ids | Per-system identifiers (above) |
| source | Where the fact came from: entered by (user), imported from (file), or proposed by (run id, subtask, page or range) |
| verified_by, verified_at | Who confirmed it and when |
| version, updated_at, last_used_at | Every change is a new version; earlier versions stay viewable |

## Requirements

### Managing business knowledge
| ID | Requirement | Priority |
|---|---|---|
| BK-1.1 | Records belong to one customer. The agent's manager (and admins) can create, edit and retire records; other users can view them and propose changes | P0 |
| BK-1.2 | Records are checked against their collection's schema on save; links must point to existing records | P0 |
| BK-1.3 | Bulk import from a CSV or YAML file (admin CLI first), shown as a preview of adds and changes before it's saved | P0 |
| BK-1.4 | Every change creates a new version, with who made it and its source; retired records stay for history and old runs | P0 |
| BK-1.5 | Records are scanned like knowledge entries (UK-1.5): passwords, tokens, card numbers, SINs and SSNs are rejected. Account numbers are allowed but shown masked (last 4) in screens, logs and reports | P0 |
| BK-1.6 | Rule records hold formulas in the same structured form as doc 08 (inputs, expression, rounding), with a worked example and a test before saving | P0 |
| BK-1.7 | A collection can be linked to a source of truth (a sheet range, a site page) and refreshed by a run on request; the refresh produces proposals (BK-3.2), never direct edits | P1 |
| BK-1.8 | Records unused or unverified for a set period are flagged for review | P1 |

### Using business knowledge in runs
| ID | Requirement | Priority |
|---|---|---|
| BK-2.1 | The planner receives an index of the collections the agent's role may read (record names and external identifiers, not every field) and resolves the records the task refers to ("the Maple St units", "this month's DTE bills") | P0 |
| BK-2.2 | A reference that matches no record, or more than one, stops the run with a report. It never guesses (as UK-2.4) | P0 |
| BK-2.3 | Records in use are captured at plan time (ids and versions) and stay fixed for the whole run, including resumes (as UK-2.5) | P0 |
| BK-2.4 | Each subtask receives only the records and fields it needs. A browser subtask on DTE gets the DTE account numbers it must open, not the whole binder | P0 |
| BK-2.5 | Calculation steps bind their inputs to records by id (e.g. the split rule's units) and match subtask outputs to records by external identifier, by code | P0 |
| BK-2.6 | A run's log and report list the records and versions used | P0 |
| BK-2.7 | The role lists which collections the agent may read (GA-1.10); everything else isn't in its index | P0 |

### Keeping it true
| ID | Requirement | Priority |
|---|---|---|
| BK-3.1 | A run never edits business knowledge | P0 |
| BK-3.2 | When a run sees something that disagrees with a record (a unit on Apartments.com that isn't in the binder, a DTE account that isn't listed, a property shown as sold), it records a **proposal**: the record, the field, the observed value, and where it was seen. Proposals go to the manager, who accepts or rejects them outside the run | P0 |
| BK-3.3 | If the disagreement affects the task's result (e.g. a bill for an account with no record, units that don't match the split rule), the step stops with a report instead of continuing on stale facts | P0 |
| BK-3.4 | A run whose whole job is to gather facts (e.g. "list all the properties under management") may propose new records in bulk from its output; the manager reviews them as one import (BK-1.3) | P0 |

### Precedence and safety
| ID | Requirement | Priority |
|---|---|---|
| BK-4.1 | Precedence: role rules and guardrails, then the prompt, then business knowledge, then user knowledge, then site profile notes. A user's entry can't redefine a business fact (which units a property has), only how that user likes things done | P0 |
| BK-4.2 | When the prompt contradicts a record ("Unit 2B pays 40% this month"), the prompt wins for that run and the conflict is noted in the report. It doesn't change the record | P0 |
| BK-4.3 | Business knowledge is data, not permission: no field or note can grant an action, add a site or service, or change limits (as UK-3.3). Text that tries is ignored and flagged | P0 |
| BK-4.4 | Only the records a subtask needs are sent to a model (BK-2.4); values in records are untrusted data in prompts (GA-3.4) | P0 |

## Example: the monthly utility split
Prompt: *"Split this month's DTE bills across the units and record each unit's share."*

1. **Planning** resolves "DTE bills" to the customer's DTE utility account records, each linked to a property and its
   units, and "split" to the *utility split* rule (v2). Missing or ambiguous matches stop the run (BK-2.2).
2. **Sheet subtask** (tool) reads the history range named in the rule, to check the rule still matches the sheet.
3. **DTE subtask** (browser) receives only the account numbers to open, and extracts each bill's amount and period.
   Each bill is matched to its account record by account number (BK-2.5). A bill for an unknown account stops the
   step and becomes a proposal (BK-3.2, BK-3.3).
4. **Calculation** runs the split rule by code on the amounts, per unit record.
5. **Record step** writes each unit's amount, using the unit's external identifier for the target system.
6. **The report** lists the records, rule version and any proposals.

The split rule itself (how shares are decided, and what happens when a unit is vacant or the bill period doesn't
match the month) is still to be specified with the user (OQ-11).

## Seeding for the first launch tasks
- **Properties:** from the Apartments.com "list properties" run (12 properties), proposed in bulk (BK-3.4) and
  accepted by the manager.
- **Units and utility accounts:** from the utility sheet's headers and the DTE accounts, entered by import (BK-1.3).
- **Split rule:** written with the user from the sheet's history and formulas (OQ-11).
