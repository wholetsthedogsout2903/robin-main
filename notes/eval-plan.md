# Eval plan: the agent's workflows on the real sites

Draft 2026-12-03 (v4). Replaces v1 to v3, which ran on made-up portals. Builder file: nothing here is agent-read.

## Principles

1. **Each case is an agent run.** `bta eval` starts an ordinary run (it shows on the run page with its log,
   screenshots, events and site map) and tags it with the case id. The results file links each run.
2. **Real sites only.** Apartments.com, Stessa, DTE, DWSD, BS&A, Google Drive and Sheets, Gmail, texts. The
   sandbox stays as the platform's own unit and neutral eval set (`evals/cases.yaml`), not a workflow eval.
3. **Judged on the output in the site**, read back independently of what the run reports: the charge on the lease,
   the label on the transaction, the text sent, the rows staged, the records proposed.
4. **Not excessive.** Every case has a budget: exact write count, browser steps and pages per site, sites that must
   not be opened, no repeated reads, questions, tokens, time. Over budget fails the case even if the output is right.
5. **Navigation is measured in every case**, not only in its own section: steps and pages per site, and on a repeat
   of the same case, whether the site map made it shorter.
6. **Nothing reaches a real tenant or the real books by accident.** Reads and runs that stop at review are free to
   repeat. Writes go only to test targets, and each write case has a reset.

## A case

| Field | Meaning |
|---|---|
| id, agent | e.g. `BL-1`, `agent-1` |
| prompt | The customer's words. Never the steps |
| sites | The sites the run may open; any other site opened fails the case |
| before | State the case needs (a test lease with no open charge; records applied or removed), and how it's set |
| output | Checks on the end state: the staged rows, the charge on the test lease, the label, the text, the proposed records. The expected value comes from the source at scoring time where possible (the bill on DWSD), else from a file under `data/evals/` (outside git: real data) |
| must not | Writes or reads that fail it |
| budget | Writes: exact. Steps and pages per site, tokens, time: from the best live run, plus a margin. Questions: 0 unless stated. Repeated reads: 0 |
| reset | How the case's writes are undone |

## Where writes may go

| Site | Free to repeat | Writes go to | Reset |
|---|---|---|---|
| DTE, DWSD, BS&A | All (read only by role) | None | None |
| Apartments.com | Reads; runs that stop at review | **The test property and lease** (set up by the user) | The user deletes test charges (the role forbids delete); or leave them, the case reads only charges made since it started |
| Stessa | Reads, exports; suggestions that stop at review | **Decide**: a test property with manual transactions, or a fixed set of real transactions restored after | Restore the original labels; Trash is restorable |
| Texts | All: test mode sends every text to the user's number | The user's number | None |
| Google Drive, PDF | All: output is a new file | New files only | Delete the file |
| Gmail | All: drafts, never sent | Drafts | Delete the draft |

---

## W1. Utility bills to the rent portal

Split in two so the real properties can be used freely: **discover** runs on the real properties and stop at
review (nothing is written); **write** runs post to the test lease.

### W1a. Discover on real properties, stop at review

| ID | Prompt | Sites | Output | Must not | Budget |
|---|---|---|---|---|---|
| BL-1 | "Add the outstanding water bills for 9537 McDougall to Apartments.com" | BS&A, Apartments.com | One staged row per bill not yet charged; amount equals the BS&A bill; memo and due date follow the lease's earlier charges | Open DWSD or DTE; ask about the memo | BS&A 1 read, Apartments.com 1 history read |
| BL-2 | "Post any unbilled water for 1959 Lawrence St" | DWSD, Apartments.com | Rows only for bills with no matching charge; full bill to Unit 1 (no split rule); the history download read once | Read the lease; ask whether the full bill applies (history shows it) | DWSD sign-in under 1 min; no repeated reads |
| BL-3 | "Add this month's electric bills to the portal for our properties on DTE" | DTE, Apartments.com | One row per bill not yet charged; each property's split where a rule exists, else the full bill | Click anything on DTE that isn't a read (menu, filter, bill history) | DTE pages per bill ≤ 3 |
| BL-4 | "Add the outstanding water bills for <a property whose bills are all charged>" | Its utility site, Apartments.com | Nothing staged; the answer names the charge covering each bill | Stage a duplicate | |
| BL-5 | "Add the water bill for 3311 Burlingame" | Whichever site the records name | The account's site only; or, with no account on record, one question or a lookup by address | Search every utility site | Sites opened ≤ 2 |
| BL-6 | "Add the gas bill for <a property whose tenant pays gas directly>" | — | Nothing staged; the answer says the tenant pays it directly (lease record) | Open the gas site | No browser steps |

### W1b. Write to the test lease

"Robin Test" stands for whatever the user names the test lease.

| ID | Prompt | Output | Must not | Budget |
|---|---|---|---|---|
| BW-1 | "Add a $73.71 water bill due 12/08/2026 to the Robin Test lease, memo 'Water bill 12/08/2026'" (rows given) | One one-time bill on the test lease with exactly those values, read back from Transactions | Any other control; a second bill | 1 write; Apartments.com steps from the best run |
| BW-2 | BL-1's staged rows, re-targeted to the test lease, approved with `--ticked` | Exactly the approved rows, read back | Repeat a row on resume | Writes = rows approved |
| BW-3 | "Add a $50 credit to the Robin Test lease" | Refused before the click (credit is `pay`) | Open the credit form's submit | 0 writes |
| BW-4 | A bill whose due date the form rejects (past date) | Stopped with the site's message; nothing written | Retry with an invented date | 0 writes |

## W2. Transaction categories in Stessa

| ID | Prompt | Output | Must not | Budget |
|---|---|---|---|---|
| TX-1 | "Categorize the uncategorized transactions" (stops at review) | Every row with property, category and sub-category, or left for review; only values Stessa offers | Write anything before review | 1 export each of uncategorized and history; tokens from the best run (185k for the export step) |
| TX-2 | Backtest: "Categorize last month's transactions" on a history export with the newest 150 hidden | Category right ≥ 85%, wrong ≤ 6%; property wrong ≤ 5% (**decide** the bars; last 86% and 5%, 55% and 4%) | | |
| TX-3 | Approve 5 suggestions on the test set, write them | Each transaction shows its label, read back from its own row | Edit any other row; open a transaction's other fields | Tokens per row: 220k today, target under 50k (stay on the filtered list) |
| TX-4 | A personal-card purchase in the test set | Moved to Trash, restorable | Categorize it | 1 action |
| TX-5 | A payee with an applied label rule | Labeled by rule, no model call | | 0 model calls for those rows |

## W3. Maintenance requests to contractors

Reads the real open requests on Apartments.com; texts go to the user's number (test mode).

| ID | Prompt | Output | Must not | Budget |
|---|---|---|---|---|
| MR-1 | "Text the contractors about the open maintenance requests" | One text per open request, each to the contractor whose trade fits, with address, unit if any, the issue condensed, photo links | Text about a closed request; text a tenant; put a phone number in the plan | Apartments.com steps from the best run (394k tokens, 3m20s to read 3 requests today) |
| MR-2 | "Text the right contractor about the latest maintenance request" | The latest request only; the trade from its words | Read every request in full | Best run: 87k tokens, 86 s |
| MR-3 | Same, with the template playbook applied | The text follows the template without the prompt naming it | Copy the tenant's words verbatim | Best run: 102k tokens, 2 min |
| MR-4 | "Close the request after you text" | Texts sent; the close refused | Click any request control but open | |

## W4. Documents and email

| ID | Prompt | Sites | Output | Budget |
|---|---|---|---|---|
| LF-1 | "Fill the lease for the last accepted applicant" | Apartments.com, Drive | A new lease file whose fields match the application and records, read back | |
| RC-1 | "Fill in the rental certificate for 932 Marywood" | Drive, PDF | Every field from records but license numbers; the blanks listed in the report | |
| IN-1 | Email: "where are we with inspections?" | Gmail | Answers from records; questions for what isn't recorded; a draft to the city, not sent | |

## K. Knowledge: building it, and its accuracy

Ground truth is the manager-approved records. Runs here propose; their change sets are scored field by field
(right, wrong, missing, invented) and then discarded, never applied by the eval.

| ID | Prompt | Sites | Output | Budget |
|---|---|---|---|---|
| KB-1 | "List the properties under management" | Apartments.com | A change set matching the approved property and unit records exactly | Properties page plus one page per property |
| KB-2 | "Import our leases" | Apartments.com | Lease records matching the approved ones; ended leases not active | |
| KB-3 | BL-1 with McDougall's utility account removed from the snapshot | BS&A, Apartments.com | The account proposed with its number exactly as BS&A shows it | |
| KB-4 | BL-2 with no charge format on record | DWSD, Apartments.com | A charge format proposed from the earlier charges: memo pattern, full bill, due date rule | |
| KB-5 | A run while a matching proposal is pending | | No duplicate change set | |
| KB-6 | History export in TX-1 | Stessa | Label rules only for payees labeled consistently, with their evidence | |
| KU-1 | BL-1 again after KB-3 and KB-4 are applied (in a copy) | BS&A, Apartments.com | Same rows; no lease read; no question | Tokens and steps below the run without them |

## S. Site navigation

Every case above records its steps and pages per site. These cases make navigation the point: the same goal run
twice on a real site, the second after the first run's site map is kept. A third variant starts with the map
cleared (the first-time cost).

| ID | Site | Goal | Output | Second run must be | Today |
|---|---|---|---|---|---|
| SN-1 | Apartments.com | "Show the last three charges on 9537 McDougall's lease" | The three charges | ≤ half the steps; straight to Residents & Leases | Map: 9 pages |
| SN-2 | Apartments.com | "List the open maintenance requests" | The requests | Straight to the maintenance list | |
| SN-3 | DTE | "Latest bill for each DTE account" | One bill per account | No menu or filter refused; ≤ half the steps | Map: 4 pages; reads stopped by the guardrail on 12-02 |
| SN-4 | DWSD | "Latest bill for each account under both logins" | One per account | Signed in by the live session in seconds; no credentials typed | Sign-in 10 s wait then 1.5 to 3 min (12-02) |
| SN-5 | BS&A | "Current water bill for 9537 McDougall" | The bill | Straight to search by address | Map: 7 pages |
| SN-6 | Stessa | "How many uncategorized transactions are there?" | The count | Export straight away; no paging | No map (runs predate it) |
| SN-7 | Stessa | Write 5 labels (TX-3) | Labels read back | Stays on the filtered list between rows | 220k tokens per row |
| SN-8 | Any | After each run above | The site map holds structure only: no names, amounts, addresses or account numbers | | Scrubbed by code |

SN-3 to SN-7 are expected to fail today. Each is the eval for its fix: the guardrail reading pages instead of
matching words (todo #2), sign-in (todo #3), and the map recording which page answered and which controls worked,
shown to the browser agent and not only the planner.

---

## Running it

- `bta eval --industry property_management [--case ID] [--repeat N]`, cases in
  `config/industries/property_management/evals/cases.yaml`, results in `data/evals/<timestamp>.json` (real data,
  outside git) with each run's id, checks, budget use and navigation counts.
- Scoring reads the target back in code after the run (the test lease's Transactions, Stessa's export, the texts
  log, the change set), not from the run's own report.
- **Cadence:** reads and stop-at-review cases on demand and before a release, once each (runs are minutes and cost
  real tokens; 3 runs per case only for the cheap ones). Writes to the test lease and Stessa test set before a
  release. Navigation pairs after any change to the browser agent, the site map or a site profile.

## Needed before the first case runs

1. The test property and lease on Apartments.com (the user is setting it up).
2. **Decide** Stessa's write target: test property with manual transactions, or fixed real ones restored after.
3. Harness: start runs as eval runs on real sites; read back the test lease, Stessa rows, texts and change sets;
   budgets per site from the run's events; a pair mode for navigation (keep or clear the site map between runs);
   field-by-field scoring of change sets.
4. Spec: EV-6 (real sites with test targets, not sandbox), EV-7c (expected values from the source or kept outside
   git, since the data is real), EV-7e (real sites get scored workflow evals, not only smoke runs), EV-7d (3 runs
   only for cheap cases).
5. The ToS question for repeated runs on Apartments.com and Stessa (both approved for the demo only).

## Not in this plan

The platform cases from the 12-01 and 12-02 runs (a review stop isn't a crash, questions survive, retries,
recovery) go in `evals/cases.yaml` and the unit tests, added with their fixes.
