# Workflows

Every customer workflow tried or planned, and where it stands. One entry each; the details are in
[`progress.md`](progress.md) (by date) and the open work in [`todo.md`](todo.md).

**Status:** **works** (a live run did the whole job) · **partial** (runs, with a known gap) · **blocked** (can't
finish until something outside the code is settled) · **specified** (in the spec, not built) · **idea** (discussed
only). Statuses up to 2026-12-02 are from planner runs (`bta run`). Since 2026-12-05 runs go through the coordinator
(doc 12, `bta co run`), and each workflow's check is a case in `robin-evals` (EV-8): a real job, judged yes or no.
Cases so far: Northville and Marywood water bills, Stessa learning, Stessa categorizing (on the site, and an uploaded
file scored against the true labels), and a maintenance text.

| Workflow | Status | Sites and services | Blocking or next |
|---|---|---|---|
| [List properties under management](#list-properties-under-management) | works | Apartments.com | Properties and units imported and applied (2026-12-02) |
| [Monthly utility split](#monthly-utility-split) | partial | Google Sheets, DTE | Units and split rules for 3311 Burlingame and 2277 Lawrence |
| [Water bill split](#water-bill-split) | partial | BS&A, Apartments.com | Two posted bills need their due dates fixed by hand |
| [Detroit water bills](#detroit-water-bills) | works | DWSD (two logins) | Rotate a breached password |
| [Unbilled water catch-up](#unbilled-water-catch-up) | partial | DWSD, Apartments.com | Comparison done by hand; now covered by the outstanding-bills task below (TE-2.16e compares bills with posted charges) |
| Outstanding utility bills to the portal | in progress | DTE, DWSD, BS&A, Apartments.com | Coordinated: Northville's two bills posted (run `a0ffe6554c8b`) with a memo missing the billing period and a past due date; fixed by following the lease's own past charge (CO-4.7). Next: the robin-evals rerun with writes held |
| [Lease fill](#lease-fill) | works | Google Drive, Apartments.com, PDF | Signing boxes, then DocuSign |
| [Onboarding import](#onboarding-import) | partial | Apartments.com, business knowledge | Leases and tenants imported (2026-12-01); utility accounts found by tasks as needed (TE-2.3d); owners missing for 11 of 12 properties |
| [Rental certificate](#rental-certificate) | works | PDF, business knowledge | ID numbers are written by hand by design; check the St vs Dr address |
| [DocuSign draft for signatures](#docusign-draft-for-signatures) | blocked | DocuSign (developer sandbox) | No signing boxes on the template; going live (OQ-17) |
| [Bookkeeping categories](#bookkeeping-categories) | in progress | Stessa | Reads, suggests labels, writes them back one at a time, moves personal ones to the Trash (74 done live). Coordinated: a learner learns the labeling lessons from the whole export in code (run `e070403a3cd6`, 13 lessons kept); 105 older label rules wait for review |
| [Inspections by email](#inspections-by-email) | built, not run live | Email, PDF, Gmail drafts | Reconnect Google (gmail.compose), register your email, run the listener |
| [Maintenance requests to contractors](#maintenance-requests-to-contractors) | works live, texts written not sent | Apartments.com, texts (Twilio, test mode) | Upgrade Twilio from trial; template as a playbook; who's first per trade, emergencies |
| [Lead follow-up after a showing](#lead-follow-up-after-a-showing) | idea | Tenant Turner | Sending to people outside the team is P1 |

## List properties under management
- **Request:** "list the properties under management" (read only), also the onboarding import's first step.
- **Last good result:** 3 of 3 runs read all 12 properties (2026-11-04), saved as change set `e2be01f216c6`.
- **Gap:** each property's "Edit Listing | N Units" link counts as publish and is blocked, so units aren't read.
  Decide: a site marker that makes it a read, or units entered by hand.
- **Notes:** visible browser only (Akamai blocks headless); sign-in in an iframe; "Verify it's you" by email.

## Monthly utility split
- **Request:** split this month's DTE bills across units the way earlier months were split (history in a Google
  Sheet), and record each unit's amount.
- **Status:** built and tested one step at a time (2026-10-30 to 11-01). The split rule is a rule record.
- **Next:** units, occupancy and split rules for 3311 Burlingame and 2277 Lawrence; review change set
  `8b4b83da4265` (3311 Burlingame's DWSD account).

## Water bill split
- **Request:** split a property's water bill (BS&A, a public site) across its units and post the charges.
- **Status:** ran (2026-10-31, McDougall). Fixes from it: public sites, a person's retry gets its own budget, count
  as a formula input.
- **Next:** fix the due dates of the two posted McDougall bills (11/08/2026) by hand.

## Detroit water bills
- **Request:** read Detroit water bills (DWSD), where accounts are split across two logins.
- **Status:** ran (2026-11-01); led to logins per site and a `login` field on utility accounts.
- **Next:** rotate the DWSD personal login's password (found in a data breach).

## Unbilled water catch-up
- **Request:** find the water bills never posted to the rent portal (1959 Lawrence) and post them.
- **Status:** read both sides; the comparison and sum were done by hand (no platform operation for it).
- **Next:** post the 14 unbilled bills ($1,143.14) once the memo and due dates are decided; general data
  operations (filter, match, sum) are on the todo list.

## Lease fill
- **Request:** fill a lease from the template in Drive with an applicant's details from the applications tab.
- **Status:** ran (2026-11-01).
- **Next:** signing boxes on the template, then a DocuSign draft.

## Onboarding import
- **Request:** fill the business knowledge binder from the rent portal and utility logins, then ask for the rest.
- **Status:** properties and the landlord company contact imported; questions asked through the onboarding view.
- **Next:** run the leases import; owners for 11 of 12 properties; decide how a single-family property is recorded
  (it has no unit label).

## Rental certificate
- **Request:** "fill in rental certificate for 932 Marywood and prepare a DocuSign for signatures" (Royal Oak).
- **Last good result:** run `4c6e33c595ba` (2026-11-09) filled every field except the two driver's license numbers
  (written by hand, BK-1.5a) and fields that don't apply.
- **Lessons:** answers kept field by field, facts on records (BK-1.2b), form fields never left blank for want of a
  value (PDF-1.2a).
- **Next:** check whether the property is "St" or "Dr"; the DocuSign step (below); the run report should list the
  fields left blank.

## DocuSign draft for signatures
- **Request:** a draft envelope for a filled document, with every signer, for a person to send (never sent by the
  agent, DS-1.1).
- **Status:** built against the developer sandbox, which has no past envelopes.
- **Blocking:** the template has no signing boxes (place them in the field editor); going live needs DocuSign's
  review, or an internal integration (OQ-17).
- **Later:** signer-filled text tabs for ID numbers; reading past signed documents for facts.

## Bookkeeping categories
- **Request:** give each uncategorized Stessa transaction a property and a Stessa category.
- **Status:** specified 2026-11-10 (milestone 8h). Read by CSV download, which is also the history; categories from
  rules, records, history and then a model; a review list; the same run then writes the approved rows one at a time by agent edits (TE-4.9), since
  Stessa's list edits in place.
  Never by upload: transactions come by bank feed, so an upload would duplicate them. Mortgage payments are one
  category.
- **Terms (read 2026-11-10):** no clause on automated access; "You agree not to disclose your password to any third
  party". So the agent gets its own login: the owner invites the agent's email as a portfolio collaborator with
  Editor access (Manager isn't needed). Product owner's sign-off still needed before customer use.
- **Done:** starter site profile `config/sites/stessa.yaml` (v1), allowed read only in the role.
- **First run (2026-11-10, `7e3a1e3b9cef`, read only):** the agent signs in with its own login (Auth0 on
  auth.roofstock.com, no code asked) and reads the Transactions page: a Needs Review tab, an Uncategorized category
  filter, columns Date, Description, Category, Property, Amount, Account, and Export CSV. Profile v3.
- **Reading (2026-11-10):** through the browser it hit the token ceiling on page 3 of the Uncategorized list (run
  `2e3923988b0e`). Built: downloads go to the file store, and `csv.read_rows` reads them. Masking of numbers in
  descriptions is relaxed for now (todo).
- **Personal transactions** from linked personal cards are removed (Trash), not categorized.
- **Step 2 (run `e08b23054dbe`):** export and read the 159 uncategorized transactions: 82 s, 185k tokens.
- **Step 3 (run `5dfe34c7b353`):** the agent planned export uncategorized → export all (history) → `classify_rows`
  by itself. Two download bugs fixed on the way (a second same-named download was missed; a large export takes
  seconds to start). It guessed a column name before seeing the file, then fixed it itself by re-planning from the
  error, which now names the file's columns. History: 3,445 transactions, 3,286 categorized (12 categories, 59
  subcategories), 14 properties.
- **Backtest** (newest 150 categorized transactions hidden, classified from older history, counted in code):
  category 129 right, 8 wrong, 13 left for review; property 82 right, 6 wrong, 62 left for review. Helped:
  examples chosen by similarity to each batch, and examples showing amounts (recurring payments).
- **Step 4, writing (run `72843460d91a`, 2026-11-12):** 3 transactions set (category, sub-category, property).
  Stessa edits in place in its list (no form, custom dropdowns), so writing is the general agent edit (TE-4.9), not
  Stessa's bulk edit. Fixed on the way, all general: Save on an existing record is an edit, not a submit; a text
  field's value is data, not a control name ("Online Payment" matched "pay"); the record check finds the record's
  own row, with dates and amounts in the forms sites show (10/23/26); read-back is from that row (other rows show
  the same values); the verifier is given that row. About 220k tokens (~$0.45) per transaction: the agent
  re-searches each one. The sub-category matters (the user's "HOA" is "HOA Dues" in Stessa).
- **Next:** the review list (TE-2.13) between suggesting and writing; suggest the sub-category too; personal
  transactions as their own value; cheaper writing (stay on the filtered list between rows; a learned bulk edit,
  SP-1.7).
- **Last 60 days (2026-11-13):** every uncategorized Amazon transaction in the Trash; 74 transactions changed in
  all. About 21.5M tokens (~$43 at ~$2/M) and 3h40m of agent time, of which ~2h10m successful (~1.5 min and
  ~$0.35 per change); the rest was stops on controls the profile didn't know yet, and planning.
- **Learning:** history's 105 consistent labels are proposed label rules (change set 2c32cb2faac3, waiting for the
  manager). Once applied, the next run labels those rows by rule, in code, before history and the model.

## Inspections by email
- **Request (demo):** email the agent "where are we with inspection schedules"; it finds what's pending, decides what
  to do, fills the rental form, and drafts an email to the city's building department, not sent.
- **Built (2026-11-12, milestone 8e-a):** the email conversation (tasks, numbered questions, threaded answers and
  reports, CV-1); status answers from business knowledge (CV-1.8); Gmail drafts with attachments (GM-1); an
  `inspection` collection in the pack (v9). Inspections aren't recorded anywhere yet, so the agent asks by email and
  the manager's answers become records (BK-6.5). Nothing from the build chat goes in.
- **To run:** reconnect the Google account (gmail.compose); `bta conversation member mgr <your email>`;
  `bta conversation listen`; email the agent's address.

## Maintenance requests to contractors
- **Request:** read the open maintenance requests (Apartments.com's maintenance tab; the emails about them come from
  Apartments.com too) and text each to the contractor for that trade: address, unit, the issue, photos. No
  follow-up.
- **Built (2026-11-17):** the `texts` service writes the text the agent would send, not sent (no SMS provider yet);
  code picks the contractor by trade from contacts marked contractor, and refuses anyone else (SM-1.6, SM-1.7).
  Evals M1 and M2 pass 3 of 3 (requests given in the prompt). Example output:
  "At 12 Elm St unit 2B: the furnace won't turn on. Please let us know when you can look at this."
- **Live run (2026-11-17, f21c969057d9, read only):** stopped at sign-in: Apartments.com asks for the login's
  password to be reset. It was taken for an email-code check; now it stops as a blocker ("credentials expired").
- **Live read (2026-11-18, 175a14bd2d84):** completed: 3 open requests read from the maintenance tab, each opened
  for its details (no unit numbers: single-family; one has photos). ~394k tokens, 3m20s. Fixed on the way: a
  password to reset is a blocker; request cards and "Back to ..." links are navigation; "none" for a detail a
  record doesn't have. The Google connection had expired (reconnected in the web app).
- **Contractors (2026-11-18):** imported from the user's list under Knowledge › Business; the knowledge agent
  drafted the contacts, reviewed item by item.
- **Maintenance agent (2026-11-18):** its own role: Apartments.com read-only, texts allowed, Apartments.com login
  shared from the task agent (`logins_from`). Picks the trade from the request's words; eval M3.
- **Full task live (2026-11-18, 453c107ff3bc):** completed, 6 actions, ~87k tokens, 86s: the latest request (a
  light and fan) went to the electrical contractor, written not sent. The text copied the tenant's words.
- **With a template (2026-11-19, 79f454687d80):** the task gave the format ("Hi <name>, we have a maintenance
  request at <address>. Tenant's description: <condensed>", photos attached): completed, ~102k tokens, 2m; the
  description condensed to two short lines. That request has no photos, so attaching wasn't exercised.
- **Twilio (2026-11-19):** connected in test mode (every text to the user's number). A trial account sends only
  Twilio's predefined templates, so the agent's own text was refused (HTTP 400); one template message went out.
- **Next:** upgrade the Twilio account; save the template as a playbook through the knowledge agent so runs use it
  unasked; a run on a request with photos.
- **To decide:** two contractors for one trade (who first?), and emergencies. A playbook can hold both.
- **Before real recipients:** procurement and carrier registration (A2P 10DLC, OQ-8), then `connect twilio --live`.

## Lead follow-up after a showing
- **Request:** after a showing in Tenant Turner, follow up with the lead (answer their feedback, suggest another
  unit, send the application link).
- **Status:** discussed 2026-11-10. Reading fits (Tenant Turner's REST API, a key per customer); drafting and review
  fit (review before writing, milestone 8h).
- **Blocking:** the agent sending messages to people outside the team is P1. It needs its own spec first: fair
  housing (approved templates, the same offer for the same question), texting consent and opt-out, who may be
  messaged. Also: connected accounts by API key (OQ-9), and runs on a schedule (out of scope today).
- **Decide:** whether Tenant Turner's own feedback follow-up is enough; if not, start with drafts a person sends.
