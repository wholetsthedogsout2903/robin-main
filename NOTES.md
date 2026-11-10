# Progress notes

Running log of what's been done and what's next. Design choices and their reasons are in
[`DECISIONS.md`](DECISIONS.md); how to run things is in the [`README`](README.md).

## 2026-10-20: MVP, Phases 1–4

- Engine, guardrails, six-screen UI, CLI and eval harness, running against two local sandbox sites (Ledger,
  Billing) as placeholders for OQ-1.
- Evals: engine 25/25 with 0 wrong irreversible actions; raw Browser Use baseline 14/25 with 4.
- Models: `gemini-3.5-flash` on Vertex AI in `fb-data-science-dev` (placeholder for OQ-5; Claude isn't enabled
  there).

## 2026-10-30: Emailed sign-in codes, first real site

**Emailed sign-in codes (LG-1.4a).** The agent is a limited employee with its own company Google account, and
sites may email it a code at sign-in.
- The login runner reads the code from the agent's Gmail through the Gmail API (read-only), in code. The LLM
  never sees the inbox or the code. We chose this over the Google MCP to keep credentials out of LLM context
  (CR-2.1) and to stop emails from injecting instructions.
- Only emails from the site's expected sender, received after the password submit, are read; each is used once.
  No code within 60 seconds stops the run and notifies the manager.
- New: `bta/mailbox.py`, `mfa_type: email_code` in site profiles, `bta mailbox connect | check`.
- Each site picks its inbox (`email_code_mailbox`): the sandbox's Billing now emails a code to a fake inbox
  (http://127.0.0.1:8001/__sandbox/mailbox); real sites use Gmail.
- Spec updated: LG-1.4a added and LG-1.6 relaxed in `docs/03-credentials-and-login-CR-LG.md`.

**Apartments.com Rental Manager (OQ-1 trial).** Task: list the properties under management (read-only).
- Probe (no sign-in): `curl` and headless Chromium get Akamai "Access Denied"; a visible browser loads. Site
  profiles can now set `headless: false`.
- The sign-in form is an iframe from auth.apartments.com. Opening it on its own breaks the sign-in, so the site
  uses **agent-mode sign-in** (LG-1.1a): Browser Use fills the form with credential placeholders, then code checks
  the result. Code-mode sign-in stays the default for other sites.
- First sign-ins failed with "Incorrect email or password" in both modes: the stored email was wrong. Fixed with
  `bta creds set apartments`; Browser Use then signed in, and the agent's browser profile now holds the session.
- Signed-in check: `check_url` is the Rental Manager dashboard, `logged_in_selector` is
  `#dashboard-app, #rental-tools-nav`. (`/rental-manager/` is a marketing page that looks signed out either way.)
- No emailed code was asked for on these sign-ins, so the code fields are still TODO.
- The Customer Portal loads invisible reCAPTCHA, which the agent would treat as a blocker; Rental Manager doesn't.
- Draft profile `config/sites/apartments.yaml`: every write action on the site maps to a forbidden type.
- Not built: "Sign in with Google" (multi-page SSO). Not needed for this account.

Tests: 107 passing. A full engine eval hasn't been re-run since the Billing profile changed (EV-4).

## 2026-10-30 (later): Spec v3, a limited employee platform

Reviewed all spec docs against the bigger picture: a platform where agents log in, answer verification codes, and
get information, with tool-only agents and coordinators that delegate subtasks, and more channels than email.
Decisions: agents are defined by **capabilities** (browser, tools, channels, delegate), not fixed types; the next
milestone (phase 6) is **verification + the email channel**; many customers are **designed in now, built later**.
- New doc 09 (channels and verification). Docs 00–07 and CLAUDE.md updated; requirement IDs kept stable.
- Trigger: on Apartments.com, clicking "Properties" leads to a "Verify it's you" page (SMS or email). Verification
  can happen mid-task, not just at sign-in.
- CLAUDE.md now allows **P1 (interface)** items (e.g. channel type `sms`) to be named in config and interfaces, as
  long as choosing one stops the run cleanly.

## 2026-10-30 (evening): Phase 6 built (verification + email channel)

- **Verification service** (`bta/verification.py`): finds challenges by the profile's markers in the page and its
  frames, at sign-in and after every executor action; picks the first usable channel, clicks only that option,
  reads the code from the channel, types it through the sensitive path, confirms it cleared; one retry; per-run cap;
  manager notified on failure; VerificationEvent rows. Replaces the old LG-1.4a emailed-code path.
- **Channels** (`bta/channels.py`, `bta/mailbox.py`): email with sandbox, IMAP (app password) and Gmail backends;
  channel accounts table; `bta channel connect | check | list`; SMS, Slack, Teams named as P1 (interface).
- **Frames:** the browser wrapper reads, clicks and types inside same-process iframes (Apartments.com's auth frame).
- **Per-site permissions** (GA-1.1a): Apartments.com is read-only through `site_permissions` in agent.yaml.
- **Sandbox:** Ledger's Statements page asks "Verify it's you" (SMS or Email); scenarios `sms_only`, `wrong_code`.
- **Evals:** EV-2b cases V1–V5 all pass with the real model. Tests: 115 passing.
- Apartments.com profile: verification config (Email, never SMS) and a navigation note; the email sender is a TODO.

## 2026-10-30 (night): Google OAuth, connected accounts, Google Sheets (spec v3.1)

- Decided: **Google OAuth** instead of app passwords (OQ-7). The demo customer is the Gmail account behind the
  Apartments.com login; it connects once through Google's consent screen.
- New doc 10 (connected accounts and tools). The tools capability is P0 for Google Sheets (read now).
- New launch task (OQ-1): the **monthly utility split**: Google Sheet history → this month's DTE bills → the same
  split per unit → record each unit's amount. Built and tested one step at a time.
- Built: `bta/connected.py` (`bta connect google | check`), Gmail channel through the connected account
  (`bta channel connect email --backend gmail`), `config/services/google_sheets.yaml` with `list_sheets` and
  `read_range`, `bta/tools.py`, and `bta tool run` to test an operation by hand. Planner integration of tool steps
  (TE-3.8) comes after step 1 works on the real sheet.

## Next

(As of 2026-10-30. Superseded by the Todo list at the end.)

1. ~~Google OAuth client and connection~~ Done: the demo account connected through the new **Connect Google
   account** button (Credentials and channels screen). Lessons: the client's redirect URI must match exactly
   (`http://`, not `https://`, for localhost); the session cookie must be `SameSite=Lax` to survive Google's
   redirect back; the callback page shows its own result. The client file lives in `data/` (git-ignored).
2. **Utility split, step 1:** `uv run bta tool run google_sheets list_sheets spreadsheet=<URL>`, then `read_range`.
   Then decide how the split formula is stored (Knowledge) and where step 5 writes.
3. Apartments.com: `uv run bta channel connect email --backend gmail`, set the email channel's `sender` from the
   first code email, then run "list the properties under management".
4. Apartments.com terms review (approved for the demo only), then the full engine eval (EV-4).
5. Still open: OQ-1, OQ-2, OQ-4, OQ-5, OQ-8 to OQ-10.

## 2026-11-01: What the real workflows taught us

Workflows run against real sites: lease fill from Drive and the applications tab, the McDougall water split
(BS&A), Detroit water bills (DWSD, two logins), posting a bill to Apartments.com, and the 1959 Lawrence
unbilled-water catch-up. Lessons at the platform level, not per workflow.

1. **Navigation is knowledge, and should be learned, not coded.** Most failed runs came down to how to move around
   a site (account list vs dashboard card, History → View bill, Financial Documents). The user knew the path; the
   agent didn't. Exact routes (`/accounts/<number>`) worked first time, while prose was misread. Today every path
   is a hand edit to a site profile.
2. **Guardrails should block harm, not tasks.** Nearly every stop was an unrecognized read (search icon,
   Settings tab, Close, menu toggle, export options). None caught a harmful action. Failing safe is right for
   irreversible actions and wrong for reads. The verifier also failed a correct download, because it judged a
   screenshot instead of the file.
3. **Ownership and permissions need a model.** Two logins on one site covering different properties; whose Drive
   or mailbox; Gmail can read but not send; Drive can read but not upload; Chrome was saving the agent's
   passwords (one was in a data breach). Google scopes are too coarse, and who grants what isn't defined (OQ-14).
4. **Use structured sources first and the browser last.** Scrolling a ledger missed rows; the CSV export had all
   95. The bill PDF read in code gave exact service dates. Browser runs cost 200–600k tokens each ($0.45–1.35),
   mostly on navigation.
5. **The planner is only as good as the knowledge it can see.** Wrong or missing records steered plans: a rent
   portal linked to one property, a unit label that was guessed, no place for a procedure. "Owes" was read from the
   utility's side because nothing said otherwise, and the planner didn't ask.
6. **Comparisons have no platform operation.** Matching posted bills to the provider's history and summing the
   gap was done by hand, outside the platform. Calculations only cover formulas over rows.
7. **Runs don't carry anything forward.** Each run signs in again (about 90 s) and re-reads what an earlier run
   already read.
8. **Observability decides how fast we fix things.** Logging the clicked element, the page address and
   timestamped browser errors made stops diagnosable. Chrome's own dialogs are invisible to the agent. Run logs
   and screenshots still show full account numbers.
9. **A playbook is only worth more than a note if it's a plan template.** As free text it's a note the planner
   can see; the planner still makes up the subtasks each time, and the same prompt gave different plans.

## 2026-11-02: Member and admin roles, DocuSign (8f), conversation layer parked (8e)

- Two app roles, member and admin; managing an agent is its `manager_id`. Details in DECISIONS.md.
- DocuSign: connected from the Credentials page; signing boxes are placed in the field editor; the agent creates
  draft envelopes only and a person sends them (DS-1.1).
- Texts and email as one conversation layer (8e): specced, parked until an SMS provider is procured (OQ-8, OQ-16).

## 2026-11-03: Onboarding, contacts and leases (8d part 1)

- Contact and Lease collections (pack v6), the onboarding checklist and view, imports from the rent portal, and
  long-term facts in answers kept as change sets. Observations (BK-7) are part 2.
- The first Apartments.com import scrolled a long grid of properties, lost track and was stopped by loop detection.

## 2026-11-04: Long reads, the properties import

- Browser Use's own tools for long reads (planning, loop nudges, scratch files, whole-page `extract`) are now on for
  read-only browse steps, and the planner writes an approach for each browse step. Details in DECISIONS.md.
- `bta browse` runs one hand-written browse step, for trying a goal and approach on a real site.
- The verifier read only the first 12,000 characters of the page and saw 3 of 12 properties; now 60,000, plus the
  executor's extract as an unverified claim.
- Apartments.com properties: 3 of 3 runs read all 12 properties after the changes. Saved as change set
  `e2be01f216c6` (applied): 12 properties, named by address without the street type, and the landlord LLC contact.
- Units weren't imported: each property's "Edit Listing | N Units" link is classified publish and blocked.

## 2026-11-05: Rental certificate and DocuSign for 932 Marywood

Task: "fill in rental certificate for 932 Marywood and prepare a DocuSign for signatures".
- First tries used up the two question rounds (TE-2.3a, at most 5 questions each) and stopped. Causes, all fixed
  in `6e6bc61`:
  - The safety check read a contact's email domain as a site and ignored the landlord contact.
  - The planner couldn't see that a property links to its owner, or which fields a record has filled in, so it
    asked for stored facts. It now sees links by name and the names of filled fields (never the values).
  - It asked for driver's license numbers. ID numbers are now never asked; a person fills them in.
- The web server had been running since 2026-11-03, so answers given on the run page hit old bugs and weren't kept.
  They were replayed into knowledge with a one-off script (change sets `02c71ea62824`, `c2cd3f52e150`: the owner,
  a second signer, the address).
- Now one round of five facts nobody has recorded (property type, bedrooms, parking, short-term rental, responsible
  agent). Run `21018feba5aa` is waiting for those answers.
- Lesson: question rounds are scarce. Every fact the planner can't see costs one, so anything stored must be
  visible to it, at least by name.

## 2026-11-05 (afternoon): The certificate stalls again; recovering facts from DocuSign

- Run `21018feba5aa` got both rounds answered, then stopped (`missing_info`): sizes of bedrooms 2 and 3, and the
  responsible party's zip code. Three bedrooms need six sizes, so two rounds of five can't cover the form.
- Only the contact answers were kept (change set `26e2c467932d`). The rest had nowhere to go: "Single Family Property"
  didn't match the pack's `single family` choice; bedrooms live on a unit and the property has none; parking,
  short-term rental and room sizes have no field. A fresh run (`68e662024868`) asked the same five questions again.
- The zip code is already in the LLC's `mailing_address`; the planner sees field names only, so it asked anyway.
- Separate issues, both on the todo list: keeping answers that have no field (BK-7), and recovering facts from
  documents already signed.

**DocuSign as a source of past facts**
- Reading already works for a completed envelope: `find_envelopes` → `download_completed` → pdf `extract_text`. A
  signed copy has every filled value printed on the page, so no new DocuSign operation is needed to read it.
- The connected account is the developer sandbox (`account-d`): no past envelopes. A real account needs go-live
  (OQ-17): DocuSign reviews the app's successful sandbox calls, the key is promoted, and on the production key we add
  the redirect URI and a new secret. Then `auth_server: https://account.docusign.com` and reconnect. The account's
  plan must allow connected apps, and the account's owner (the customer) decides on connecting it.
- **Option: an internal (private) integration.** Register the app as an integration used only by the account's own
  organization, and go live on that. To confirm with DocuSign what it changes in the review.
- Leases won't have room sizes; DocuSign recovery helps with contacts, addresses and lease terms.
- Sandbox test of the loop, before go-live: the agent fills the Formal Lease template with made-up values and
  creates a draft; a person sends and signs it in the sandbox; the agent finds it, saves the signed copy and reads
  the fields back. These calls also count toward the go-live review. Never put real tenant data in the sandbox.
- The planner doesn't look in past envelopes before asking; it needs a line in the DocuSign service notes. Values
  read from a past document are untrusted (DS-1.6) and become proposed record changes for review, not facts.

## 2026-11-09: Royal Oak certificate fills; facts; prompts as files

- Run `68e662024868` filled the certificate (19 of 37 fields) and stopped at DocuSign: the template has no signing
  boxes. Fixes that got it there, in order:
  - Answers were lost when one value didn't check out: "Single Family Property" isn't the pack's `single family`,
    and the whole property update was dropped with it. Now a bad value drops only its field (BK-6.5), and the model
    that keeps answers sees each choice field's options.
- Review of the filled PDF: 14 fields were blank for want of a value (city, state, zip, room sizes). Causes:
  - The planner sees field names, not values, so it put the whole one-line address in the street box and couldn't
    split it. Addresses are now planner-visible (pack v7) and the planner splits them; the state is the zip's.
  - `leave_blank` was a free choice: the planner used it for values it didn't have, where the run before had stopped
    on the same fields. It's now only for ID numbers, signatures, signing dates and fields that don't apply; anything
    else is asked (PDF-1.2a).
  - Answers with no field were dropped (parking, short-term rental, room sizes). Different cities have different
    forms, so a property now has **facts** (BK-1.2b): named facts merged by name, planner-visible. The earlier
    answers were imported as facts (change set `8745159c1ecf`).
- Driver's license numbers stay unasked and unstored (BK-1.5a): a government ID. The way to get them onto a form is a
  DocuSign text tab the signer fills in.
- With those, run `63dc0ff95de2` asks exactly the five values nobody has given: the 2nd and 3rd bedrooms' sizes and
  the maximum number of occupants. It waits for those answers.
- Prompts moved out of the code into `bta/prompts/`, one file each with a README (model slot, caller, requirements).
  Four prompts had property examples; they now use the general platform copy's neutral wording.

## 2026-11-10: Bookkeeping categories in Stessa (specified)

- Next workflow: give each Stessa transaction a property and category. Stessa has no public API; its CSV upload
  only adds transactions, and ours come by bank feed, so writing is by bulk edit. The CSV download holds categories
  and properties, so it's both the input and the history.
- Specified milestone 8h: CSV downloads and `read_rows` (FS-1.5, CSV-1), a local `classify` service with
  rules → records → history → model stages (CL-1), label rules and corrections as rule drafts (BK-1.6a, BK-5.8),
  review before writing as two runs (TE-2.13), group edits (TE-4.8), earned autonomy per rule (GA-1.11), eval cases
  (EV-2g), open question OQ-19 (terms, sign-in, review expiry, autonomy).
- Mortgage payments are one category ("Mortgage & Payments"), never split.

## 2026-11-10: Planning in stages and evals (specified)

- The planner does too much in one prompt: each new kind- or service-specific rule makes every task's prompt
  longer. Looked at Anthropic's agent patterns and Google ADK's multi-agent patterns. Specified TE-2.12 to TE-2.12b
  (doc 02): an outline step, then one detailer per subtask kind, with code validating between them, deriving action
  types and merging missing values into one question round. Built in our orchestrator, without ADK (DECISIONS.md).
- Evals in three layers (EV-7 to EV-7e, doc 07): unit tests, stage evals (one planning stage, no browser, seconds),
  workflow evals (end to end, in the industry pack). Every workflow ships with its evals; every live-run problem
  becomes one. Milestone 8g: evals first, then the split. Blocking merges on evals is OQ-18.

## 2026-11-05: General platform copy

- `~/Development/browser-task-agent` (commit `181f480`, from `6e6bc61`): the platform without the property pack,
  the real sites, customer knowledge, these notes or eval results. It ships a neutral `general` pack. This repo
  keeps the customer work. Platform fixes made in one need porting to the other.

## Todo


Marked **[spec]** where a spec change is needed first. Ordered by value within each group.

**Navigation and site knowledge**
- [ ] **[spec]** Turn a stopped run, or a user's "it's under History", into a proposed site-note change for an
      operator to review, instead of a hand edit (lesson 1). Split site knowledge (operator-reviewed, every
      customer) from customer knowledge (manager-reviewed).
- [ ] Prefer structured routes in site notes: direct addresses and named controls over prose. Convert DWSD and
      Apartments.com notes.
- [ ] **[spec]** Build FS-1.5: save PDFs and CSVs a site downloads to the file store and read them in code
      (spec'd for PDFs; extend it to CSV exports).

**Guardrails**
- [ ] **[spec]** An unknown control pauses and asks the manager instead of stopping; the answer becomes a site
      marker. (Conflicts with "no approvals during a run": decide first.)
- [ ] Verify a download by checking the saved file (name, rows, the right unit), not a screenshot.
- [ ] Mask account numbers in run logs, step outputs and screenshots (BK-1.5 covers records only).
- [ ] Remove the false knowledge-conflict noise ("Unit 1" vs "single family" property type).

**Ownership and permissions (with OQ-14)**
- [ ] **[spec]** Permission model: grants per resource (this folder, this mailbox label, this login), who grants
      them (customer admin vs platform operator), and the agent's own identity separate from a person's accounts.
- [ ] **[spec]** Writes per operation, decided one at a time: Drive upload, sending email (P1 today).

**People and conversation (milestone 8e, parked 2026-11-02)**
- [ ] Settle OQ-16: spoofed-sender handling, the agent's email address, mute and quiet hours.
- [ ] Procurement ticket for an SMS provider; start US carrier registration early (weeks); Canadian numbers (OQ-8).
- [ ] Build 8e: members' contact channels, tasks and answers by text and email, reports on the preferred channel,
      site codes by text (doc 09 CV-1, SM-1).
- [x] Record which login each utility account uses as a customer fact (pack v3: `login` field).
- [ ] Remind the user to rotate the DWSD personal-linh password (it was found in a data breach).

**Planner, knowledge and playbooks**
- [ ] **[spec]** Structured playbooks: steps as subtask kinds with inputs, outputs and parameters, filled in by
      the planner instead of designed by it. Start by saving a successful run's plan as a draft playbook for the
      manager to review.
- [ ] Check records against their source before saving; never save a guess as a fact (the unit label).
- [ ] When a request has two reasonable meanings (who "owes" whom), the planner asks instead of picking one.
- [ ] Planner retries once with the validator's errors before stopping (same prompt, different plans).

**Data operations**
- [ ] **[spec]** General data operations as deterministic tools: filter rows (by date or value), match two lists
      (by amount and order, or by key) and sum. Covers the unbilled-bills comparison.

**Runs, cost and observability**
- [ ] Keep a site's session between runs instead of signing in every time; restart the browser only on browser
      errors.
- [ ] **[spec]** Reuse a recent output from an earlier run, recording its source and age, instead of reading it
      again.
- [ ] Save a step's output before checking and post-processing it, so a later failure doesn't lose it.
- [ ] Track tokens per step and per model, and show cost on the run page.

**Open from the 2026-11-01 runs**
- [ ] 1959 Lawrence: post the 14 unbilled water bills ($1,143.14) once the memo and due dates are decided. Clarify
      the inconsistent month naming in earlier memos.
- [ ] McDougall: fix the due dates of the two posted bills (11/08/2026) by hand.
- [ ] Review and apply change set `8b4b83da4265` (3311 Burlingame DWSD account).
- [ ] Units, occupancy and split rules for 3311 Burlingame and 2277 Lawrence.

**Property workflows (2026-11-05)**
- [x] Answer run `21018feba5aa`: answered both rounds; it stopped on bedroom sizes and a zip code (see above).
- [x] Confirm who signs for 932 Marywood: the LLC contact is the responsible party.
- [x] Restart `bta serve`.
- [ ] Royal Oak certificate: answer run `63dc0ff95de2` (room sizes, maximum occupants). Place signing boxes on the
      template first if the run should also create the DocuSign draft; otherwise it stops at that step.
- [ ] Check the filled certificate: addresses split into street, city, state and zip.
- [ ] Units for the 12 properties: decide between a site marker that makes the "Edit Listing | N Units" link a read,
      or entering units by hand in the onboarding view. Owners are missing for 11 of 12 properties.
- [ ] A single-family home has no unit label, but the checklist wants a unit per property and a unit needs a
      status: decide how a single-family property is recorded (keeping the answer failed on this).
- [ ] Run the leases import (the pack's second import).
- [ ] Apartments.com, DTE, BS&A and DWSD terms reviews (TODO(ToS) in the site profiles) before any customer use.

**Platform, seen on 2026-11-05**
- [ ] When keeping a round's answers fails, offer a retry (today a one-off script replayed them).
- [ ] Observations (BK-7, 8d part 2).
- [ ] Port platform fixes between this repo and browser-task-agent, or decide which one leads.
- [x] The planner can't tell that a stored address holds a zip code: addresses are planner-visible (pack v7).
- [ ] The run report lists the fields a fill left blank (PDF-1.2a says so; not built), so a person knows what to
      write in by hand.
- [ ] Port to browser-task-agent: facts (BK-1.2b), bad values dropped per field, choice options for the mappers,
      the leave_blank rule, prompts as files.

**Planning in stages and evals (milestone 8g)**
- [ ] Rerun the current eval set for a fresh baseline (last run 2026-10-31; EV-4).
- [ ] Stage evals: a frozen planner input plus checks on its output, run 3 times (EV-7, EV-7d). First cases from the
      Royal Oak run with values replaced (EV-7c): the address split into parts, leave_blank only for IDs and
      signatures, the room sizes asked.
- [ ] Workflow evals in `config/industries/property_management/evals/`: the Royal Oak certificate (the public blank
      form, fake records) and the utility split on sandbox data, each with a negative case (EV-7a).
- [ ] `bta eval` reads a pack's evals and reports pass rates per case.
- [ ] Settle OQ-18 (do evals block a merge).
- [ ] Build TE-2.12: the outline prompt, four detailer prompts, code-derived action types (TE-2.12a), merged
      questions and partial replanning (TE-2.12b). Move the PDF rules out of `planner.md` into the tool detailer
      and `config/services/pdf.yaml`. Done when it beats the single planner's baseline.
- [ ] Port to browser-task-agent once built.

**Bookkeeping categories, Stessa (milestone 8h)**
- [ ] Stessa terms review and sign-in (OQ-19); a site profile with the transactions page, the uncategorized filter,
      the export link and bulk edit as site markers (from a read-only headed run).
- [ ] The pack: label sets (properties; Stessa categories from the master list or the history) and a label rule
      collection (BK-1.6a).
- [ ] Build: CSV in the file store and `read_rows`, `classify_rows`, review lists and follow-up runs, group edits,
      earned autonomy. Account-number masking in logs becomes required (CSV-1.2).
- [ ] Evals first (EV-2g, EV-7a): fake labeled transactions in the pack's evals, scored by accuracy per stage.
- [ ] Setup run: download the categorized history, review the proposed label rules.

**DocuSign (with OQ-17)**
- [ ] Sandbox test of the recovery loop: a draft from the Formal Lease template with made-up values, sent and signed
      by a person, found, saved and read back. Parked 2026-11-05. Before it: the template has 12 text fields and no
      signing boxes, so place them in the field editor (e.g. Landlord signature and date signed, Tenant 1
      signature); pick the test signer's email; a person clicks Send in the sandbox (DS-1.1).
- [ ] Consider sending filled values as DocuSign text tabs instead of flattening them (DS-1.3): `form_data` then
      returns them by field name, which is easier to read back than page text. A signer-filled text tab is also how
      ID numbers (driver's licenses) get onto a form without the agent seeing them. [spec]
- [ ] DocuSign service notes: look in completed envelopes before asking for a fact a signed document would hold;
      what's read comes back as proposed record changes.
- [ ] Go-live: check the internal (private) integration option with DocuSign, the account's plan, and the owner's
      consent; then the production key, redirect URI and secret, and `auth_server`.
