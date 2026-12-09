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

## Records and observations
Business knowledge holds two kinds of facts, kept apart by how often they change:

| | Records (long-term) | Observations (short-term) |
|---|---|---|
| Examples | Owners, properties, units, leases and tenants, utility accounts and their logins, charge formats, playbooks | This month's bill for an account, a lease's balance, a statement's rows, an application's status |
| Changes when | Something happens: a new lease, a sale, a move-out | Every billing cycle, or any time |
| Comes from | Onboarding (BK-6), the manager, accepted proposals | Runs that read a site, a file or a service |
| Edited by | The knowledge agent, through change sets (BK-5) | Nobody: each new reading is a new observation |
| Lifetime | Until retired | Until its "valid until" date |

What happens inside one run (intermediate rows, a page's contents) is neither, and isn't kept.

## The industry pack
The product assumes the customer is in **property management**: a landlord or small property manager. What any
property manager would know on day one ships as an **industry pack** in config (`config/industries/<industry>/`),
reviewed like a site profile. Platform code (`bta/`) stays industry-neutral and reads the pack.

| Part | Contents |
|---|---|
| **Collections** | The schemas below |
| **Glossary** | Terms the planner should understand without explanation: rent portal, bill-back, RUBS (ratio utility billing), vacant, owner-absorbed, one-time charge, recurring rent, lease, unit, square footage, utility account, billing period |
| **Rule templates** | Standard calculations a customer's rule records choose from, each a formula with settings (BK-1.6): split by square footage, split equally, split by occupants; settings: units included, vacant units (the owner absorbs their share, or it's spread over occupied units), rounding and where the remainder goes |

The glossary is planning context only; it never grants actions or adds sites (BK-4.3).

## Collections
Records live in typed collections. Each collection has a schema (required fields, types, links), so code can check
records and calculations can bind to fields without a model reading free text.

| Collection | Example fields | Links | Priority |
|---|---|---|---|
| **Property** | name, address, city, type, status (active, sold), owner, responsible party | has Units; owner and responsible party are Contacts | P0 |
| **Unit** | label ("2B"), property, bedrooms, square_feet, status (occupied, vacant) | belongs to Property | P0 |
| **Utility account** | provider (DTE), service (electric, gas), account number, meters, service address | covers Property and/or Units | P0 |
| **Rule** | name, description, formula_spec (as doc 08 formulas), effective_from | applies to Properties, Units, Utility accounts | P0 |
| **Note** | title, text: a fact that fits no collection ("the Elm St basement meter is shared with the laundry") | optional links to any record | P0 |
| **System** | purpose (rent portal, utility, bookkeeping sheet, documents), site or service id, location (a sheet URL, a file name): which system plays which part, so "add them to the portal" resolves | optional links to Properties | P0 |
| **Charge format** | name, service, amount, due date, memo: how the customer posts a bill-back to the rent portal ("due date = the bill's due date; memo = Water {period}") | optional link to a Property (empty: every property) | P0 |
| **Playbook** | name, when (the situation it applies to), steps: how the customer does a recurring job ("catching up on unposted water bills: compare the rent portal's last posted water bill with the provider's bill history") | optional link to a Property (empty: every property) | P0 |
| **Contact** | name, kind (person, company, LLC, trust), roles (owner, responsible party, tenant, vendor, contractor), trades (a contractor's kinds of work, for picking who to text, SM-1.7), service area (where a contractor works), mailing address, phone, email, notes | linked from Properties (owner, responsible party) and Leases (tenants) | P0 |
| **Lease** | unit, tenants, start date, end date (empty: month to month), monthly rent, rent due day, security deposit, deposit held at (bank name and address), utilities arrangement, fees (cleaning, key replacement, late), status (active, ended) | belongs to Unit; tenants are Contacts | P0 |

New collections are a reviewed schema change (like a site profile change), not something a run or user can create.

**Facts about people (OQ-12).** Contacts and leases hold only what property management needs: names, roles, contact
details (mailing address, phone, email) and lease terms. Government ID numbers (SSN, SIN, driver's licence,
passport), bank and card account numbers, dates of birth, income, and credit or background results are never stored
(BK-1.5a). A form that asks for one leaves that field for the person to fill in by hand.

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
| BK-1.2b | **Facts.** A collection may have a facts field: named facts no other field holds (a form's question the schema didn't foresee, which differs by city and form). A change adds or replaces facts by name and never drops the others; a null value removes one. Facts never hold an ID number or a secret (BK-1.5, BK-1.5a). Answers kept under BK-6.5 use it when no field fits | P0 |
| BK-1.3 | Bulk import from a CSV or YAML file (admin CLI first), shown as a preview of adds and changes before it's saved | P0 |
| BK-1.4 | Every change creates a new version, with who made it and its source; retired records stay for history and old runs | P0 |
| BK-1.5 | Records are scanned like knowledge entries (UK-1.5): passwords, tokens, card numbers, SINs and SSNs are rejected. Account numbers are allowed but shown masked (last 4) in screens, logs and reports | P0 |
| BK-1.5a | Facts about people are limited to names, roles, contact details and lease terms (OQ-12). A value that looks like a government ID, a bank or card account number, or a date of birth is rejected in any field of a Contact or Lease, and in Notes | P0 |
| BK-1.6 | Rule records hold formulas in the same structured form as doc 08 (inputs, expression, rounding), with a worked example and a test before saving | P0 |
| BK-1.6a | **Label rules.** A collection can hold label rules for `classify_rows` (CL-1.1): a match (a column, and the text it equals or contains, ignoring case) and the value it assigns per label (e.g. a record's name and a choice). Values are checked against the label sets on save (BK-1.2). Label rules come from the manager, from history (CL-1.4) and from review corrections (BK-5.8). The industry pack names the collection label rules are kept in (`label_rules`); every `classify_rows` call uses it, and history's rules are proposed into it, whether or not the plan names it, so learning never depends on the planner | P0 (8h) |
| BK-1.7 | A collection can be linked to a source of truth (a sheet range, a site page) and refreshed by a run on request; the refresh produces proposals (BK-3.2), never direct edits | P1 |
| BK-1.8 | Records unused or unverified for a set period are flagged for review | P1 |

### Using business knowledge in runs
| ID | Requirement | Priority |
|---|---|---|
| BK-2.1 | The planner receives an index of the collections the agent's role may read (record names and external identifiers, not every field) and resolves the records the task refers to ("the Maple St units", "this month's DTE bills") | P0 |
| BK-2.1a | A collection's schema can mark descriptive fields planner-visible (a charge format's memo, a playbook's steps). The planner reads those fields' values for the records in its index, so the customer's conventions shape the plan. Account numbers are never planner-visible. Planner-visible text is planning context only (BK-4.3) | P0 |
| BK-2.1b | When a playbook's "when" matches the task, the planner follows its steps, splitting them into subtasks under the usual rules (TE-2.4, TE-2.10). The prompt overrides a playbook where they conflict, and the conflict is reported (as BK-4.1) | P0 |
| BK-2.2 | A reference that matches no record, or more than one, stops the run with a report. It never guesses (as UK-2.4) | P0 |
| BK-2.3 | Records in use are captured at plan time (ids and versions) and stay fixed for the whole run, including resumes (as UK-2.5) | P0 |
| BK-2.4 | Each subtask receives only the records and fields it needs. A browser subtask on DTE gets the DTE account numbers it must open, not the whole binder | P0 |
| BK-2.5 | Calculation steps bind their inputs to records by id (e.g. the split rule's units) and match subtask outputs to records by external identifier, by code | P0 |
| BK-2.6 | A run's log and report list the records and versions used | P0 |
| BK-2.7 | The role lists which collections the agent may read (GA-1.10); everything else isn't in its index | P0 |

### Keeping it true
| ID | Requirement | Priority |
|---|---|---|
| BK-3.1 | A task agent's run never edits business knowledge. Only the knowledge agent changes records, through change sets (BK-5); what a task agent learns reaches it as notes (BK-9.1) | P0 |
| BK-3.2 | When a run sees something that disagrees with a record (a unit on Apartments.com that isn't in the binder, a DTE account that isn't listed, a property shown as sold), it records a **proposal**: the record, the field, the observed value, and where it was seen. Proposals go to the manager, who accepts or rejects them outside the run | P0 |
| BK-3.3 | If the disagreement affects the task's result (e.g. a bill for an account with no record, units that don't match the split rule), the step stops with a report instead of continuing on stale facts | P0 |
| BK-3.4 | A run whose whole job is to gather facts (e.g. "list all the properties under management") may propose new records in bulk from its output; the manager reviews them as one import (BK-1.3). A run's proposals are drafted when it ends, however it ends (completed or stopped), so a stop after the step that proposed them loses nothing | P0 |

### Precedence and safety
| ID | Requirement | Priority |
|---|---|---|
| BK-4.1 | Precedence: role rules and guardrails, then the prompt, then business knowledge, then user knowledge, then site profile notes. A user's entry can't redefine a business fact (which units a property has), only how that user likes things done | P0 |
| BK-4.2 | When the prompt contradicts a record ("Unit 2B pays 40% this month"), the prompt wins for that run and the conflict is noted in the report. It doesn't change the record | P0 |
| BK-4.3 | Business knowledge is data, not permission: no field or note can grant an action, add a site or service, or change limits (as UK-3.3). Text that tries is ignored and flagged | P0 |
| BK-4.4 | Only the records a subtask needs are sent to a model (BK-2.4); values in records are untrusted data in prompts (GA-3.4) | P0 |

### The knowledge agent
| ID | Requirement | Priority |
|---|---|---|
| BK-5.1 | The knowledge agent takes requests as prompts ("2R is rented from Nov 1", "add 4410 Oak St with units A and B, 650 sq ft each", "load the units from this sheet range") and open proposals, and turns each into a **change set**: records to add, update or retire, with fields before and after and the source of each change | P0 |
| BK-5.2 | Code checks a change set against the collection schemas and links (BK-1.2) and matches each change to records by name or external identifier. Missing required fields, and references that match no record or several, become questions to the requester (TE-2.3a), never guesses | P0 |
| BK-5.3 | **Who decides.** When the requester is the agent's manager (or an admin) and the request states the facts directly, the request is the approval: the change set is applied in the run. Otherwise (another user, a proposal, facts read from a sheet or file) it waits for the manager, who applies or rejects it as a whole | P0 |
| BK-5.3a | **Review item by item.** Before applying, the manager can leave items out, give an item feedback in their own words ("no longer applies"), or correct values (text, numbers, choices, named facts). Items with feedback aren't applied: they go back to the knowledge agent, with what was drafted, as a new request whose change set is reviewed in turn; a change set left with nothing to apply is "returned". Corrections are checked like any change (BK-5.2), a kept item can't link to one left out, and the change set keeps what was left out and corrected. Links and formulas aren't corrected in place: the item is left out and drafted again | P0 |
| BK-5.4 | Applying creates a new version of each record (BK-1.4). An applied change set can be undone by the manager, which restores the previous versions as new versions | P0 |
| BK-5.5 | The knowledge agent can read sources (a sheet range, a PDF's text) to draft changes. Facts from a source always wait for the manager's review, even when the manager asked | P0 |
| BK-5.6 | The knowledge agent never touches sites, and never acts on what a record says; it only maintains records. Text in a source or request that tries to grant actions is ignored and flagged (BK-4.3) | P0 |
| BK-5.8 | **Corrections become rules.** When the manager corrects a row in a review (TE-2.13), the knowledge agent drafts a label rule change (a new rule, or an edit of the rule that gave the wrong value) for the manager to apply or drop. The corrected row itself is written as corrected either way | P0 (8h) |
| BK-5.7 | A task agent hands a change to the knowledge agent directly (delegation) | P1 (interface) |

### Onboarding
A new customer's binder is filled once, up front, mostly from systems the customer already uses, so later tasks
don't stop to ask for facts that never change.

| ID | Requirement | Priority |
|---|---|---|
| BK-6.1 | The industry pack declares an **onboarding checklist**: the collections and fields its common tasks need (for property management: each property's owner and units, each occupied unit's lease, each utility account and its login) | P0 |
| BK-6.2 | **Import from connected systems first.** Runs that read the rent portal (properties, units, leases, tenants, rent) and each utility login (accounts, service addresses) propose records in bulk (BK-3.4); the manager reviews them as one import. Each import is a discover step (TE-2.16) whose goal is the import's (BK-6.2a): it proposes as it reads (BK-6.2b, BK-6.2e) and notes what it learns about the source for the rest of the run (TE-2.16a). Records a task needs aren't all imported up front: a task's own discover step finds the ones it needs and proposes them (TE-2.3d) | P0 |
| BK-6.2a | **Imports follow the schema and state goals.** Each import names the collections it fills and says what should be known ("every property, its units, which are occupied, each current lease"), never where to look: the brief and the planner choose the source from the site notes and site map (TE-1.5a, SP-1.8). Its prompt lists what to look for from those collections' fields and hints, so adding a field to the pack makes onboarding look for it. A long list is read in two steps: the list once, then each item | P0 |
| BK-6.2b | **An import keeps what it read as it goes.** A fact-gathering browse step proposes each item's records as soon as that item is read and checked, so a stop later in the run keeps them; the run drafts its proposals however it ends. A step that stops part way also proposes what its reads had returned, marked unverified, for the manager's review | P0 |
| BK-6.2c | **A fact-gathering step skips what it can't read.** In a step that reads one item per input row to propose records (a read that feeds a write still stops, so nothing is half done), an item that fails its checks after its retry is skipped, listed in the report with the reason, and the step goes on to the next; it stops only if no item could be read. Fields the item already has are filled in by code (TE-3.6a), and in a fact-gathering step a row missing a field still goes to the record checks (BK-5), which leave out what doesn't check out | P0 |
| BK-6.2d | **A new name brings its record.** A proposed change that links to a record nobody has yet (an owner by name) also proposes adding it, when its collection needs nothing but a name; facts may be written as "name: value" lines | P0 |
| BK-6.2e | **The import's change set fills in as it reads.** A run's proposals go into one change set as soon as each item is read and checked, so the manager can open it while the run goes on; the set keeps its id as it grows. Once the manager decides it, later proposals start a new set. The manager is notified when the run ends | P0 |
| BK-6.2f | **Incomplete isn't dropped.** A new record a source doesn't show a required field for (an account's service, when the list doesn't say) is kept as an open proposal naming the missing field and what was seen (account numbers masked), for the manager to complete, instead of being left out of the import | P0 |
| BK-6.3 | **Ask for the rest.** The onboarding view lists what the checklist still lacks, per record, as questions the manager answers in one place (or a CSV, BK-1.3). Answers become change sets (BK-5) | P0 |
| BK-6.4 | Completeness is shown per property (for example "owner missing; 2 of 3 leases"). A missing checklist fact a task needs is missing knowledge, never guessed (changed 2026-12-02): a playbook or default that covers it settles it; otherwise a discover step reads it where a source could show it (TE-2.3d), and it's asked only when none could, when the task reaches an item that needs it (TE-2.16c) | P0 |
| BK-6.5 | When a run's question is answered with a long-term fact ("the deposit is held at First Bank, 100 Main St"), the answer is also drafted as a change set, applied under BK-5.3, so it isn't asked again | P0 |

### Observations
| ID | Requirement | Priority |
|---|---|---|
| BK-7.1 | A subtask's output that states facts about the world at a point in time (a bill's amount and due date, a balance, a statement's rows) is saved as **observations**: the values, the record they're about (matched by code, BK-2.5), the source (site and page, file, or service), the run, when it was read, and a **valid-until** date | P0 |
| BK-7.2 | The pack sets how long each kind of observation stays valid (for example a utility bill until its next billing date, a balance for one day) | P0 |
| BK-7.3 | The planner sees which valid observations exist (what, about which record, how old) and may use one instead of reading the source again. A prompt asking for current values ("check again", "as of today") reads the source | P0 |
| BK-7.4 | Observations never change records. One that disagrees with a record becomes a proposal (BK-3.2) | P0 |
| BK-7.5 | A run's report names every observation it used and its age (as BK-2.6). Expired observations are kept for history but never used | P0 |

### Export and import
| ID | Requirement | Priority |
|---|---|---|
| BK-8.1 | An admin can download everything the agents know as one zip: users' knowledge entries (doc 08), business records with every version, proposals and change sets, and every stored file (doc 10 FS) with its checksum. Logins, secrets, connected accounts, channels and runs are never included (CR-1.4). A file changed on disk after it was stored is exported as it is now and named in the export | P0 |
| BK-8.2 | An admin can import an export into an install with no knowledge or files yet, to restore one or move a customer to another install. It's all or nothing: the format, the industry pack (same pack, same or older version), the collections and every file's checksum are checked before anything is written. Ids, versions and history are kept, so undo still works; records take the importing install's customer. Merging into existing knowledge isn't supported | P0 |

### Knowledge while agents work
Agents don't only see knowledge at plan time: any agent can look records up while it works, and what any run learns
is kept as lessons every later run sees (added 2026-12-04; the knowledge inbox that filed notes daily was removed on
2026-12-09: notes it couldn't map onto a record's fields were skipped, and no later run saw them).

| ID | Requirement | Priority |
|---|---|---|
| BK-9.1 | **Lessons.** What a run learns about how the business works is kept as a **lesson**, written directly when the run ends, whatever its outcome: a learner's findings (CO-2.15), the facts the coordinator keeps at its finish, and what a step agent notes while working. Each lesson has what was learned, its evidence and the run. Nothing maps it onto a record's fields first, so nothing learned is dropped for not fitting one. Every later run sees the lessons that match its task (as data, never instructions); a lesson that restates an earlier one replaces it, and the old one stays in history. A note about how a site works goes on that site's map (SP-1.8). A lesson holding a secret is refused (BK-1.5); the same lesson kept again isn't kept twice. Lessons never change a record: records change only by a write permission (CO-4.5) or a change set the manager decides (BK-5). Shown on the Business knowledge page | P0 |
| BK-9.2 | **Lookups.** Any agent can look up records mid-step, in the collections its role may read (BK-2.7), shown like every prompt shows them (links by name, account numbers masked). Each record looked up is kept on the run with its version and listed in the report (BK-2.6). Records pinned at plan time (BK-2.3) don't change | P0 |
| BK-9.3 | *Removed 2026-12-09, with the knowledge inbox: lessons are kept directly (BK-9.1).* | — |
| BK-9.4 | *Removed 2026-12-09, with the knowledge inbox. A records-keeper's change under a write permission is applied by code and can be undone by the manager (CO-4.5).* | — |
| BK-9.5 | **The run's memory.** What every agent of a run learns is kept on the run as it goes, by code: each step's output, every page and service read, saved files, answers to questions, notes and consults. Every step agent sees what its run knows so far (as data, never instructions), so a step can use what an earlier one found without the planner wiring them together. Writes still take their rows only from the step named as their input (TE-2.16b), and a value an earlier step read counts as read (TE-2.7). Text is scrubbed (CR-2.2) | P0 |
| BK-9.6 | **Recall.** Any agent can recall from its run's memory, and from the same agent's earlier runs within the retention window, by a few words; the planner sees what earlier runs found that bears on the task. Another agent's runs are never read (GA-1.10) | P0 |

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

The split rule itself is a rule record built from a template (the industry pack): which template, which units, and
the settings for vacant units, rounding and partial months are still confirmed with the user per property (OQ-11).
Not billing the same bill twice next month needs TE-2.11 (P1 (interface)).

## Seeding for the first launch tasks
Superseded for new customers by onboarding (BK-6); kept as the record of how the first customer was seeded.
- **Properties:** the Apartments.com "list properties" run read 12 properties, but they were never proposed as
  records. Only the properties a task needed were entered, one request at a time (2 of 12 by 2026-11-03). Onboarding's
  import (BK-6.2) replaces this.
- **Units and utility accounts:** from the utility sheet's headers and the DTE accounts, entered by import (BK-1.3).
- **Split rule:** written with the user from the sheet's history and formulas (OQ-11).
