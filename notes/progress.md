# Progress notes

Running log of what's been done, by date. The open work is in [`todo.md`](todo.md), each workflow's status in
[`workflows.md`](workflows.md), design choices and their reasons in [`DECISIONS.md`](../DECISIONS.md), and how to
run things in the [`README`](../README.md).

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

## 2026-11-12: Stessa write-back, the conversation by email

- **Stessa step 4:** three transactions written back (category, sub-category, property), by the general agent edit
  on existing records (TE-4.9), with row-level checks before and after. Commit `51591bb`.
- **8e-a, the conversation by email:** members email the agent's own Gmail; tasks, numbered questions, threaded
  answers and reports (CV-1.1 to CV-1.9); status questions answered from business knowledge (CV-1.8); Gmail drafts
  (GM-1, `gmail.compose`, no send operation); `inspection` collection (pack v9). SMS waits for procurement (8e-b).

## 2026-11-12 (later): Properties for the last 60 days, review before writing

- **Task:** every transaction from the last 60 days with no property gets a specific one; a shared cost stays at the
  portfolio. 143 found; 59 suggested with a source (7 history, 52 model), 84 left blank.
- **Built:** review before writing (TE-2.13, CLI first: export a CSV with an `approve` column, approve, the same run
  goes on), batches over the role's batch size as follow-up runs (`bta review next`), `csv.filter_rows`
  (CSV-1.3: one export, filtered in code, instead of the site's filter whose Apply can't be told from a save),
  `classify only_missing` (CL-1.6), `set_fields` (TE-4.9: only the named fields change).
- **Fixed on the way (general):** a field the rows don't have stops the step instead of every row being skipped;
  search and filter boxes, and fields outside a real form, are never filled by code on an existing record; the
  record check runs before filling; amounts match with cents and long texts by their start; a resumed row is
  found again when its saved page doesn't show it.
- **User feedback:** the CSV review loses the site's choice lists, so the user approved only the confident rows and
  does the rest by hand (todo).
- **Batch 1:** 10 of 20 written by the time of this note; ~200k tokens a transaction (re-finding each one).

## 2026-11-13: Finishing the last 60 days on Stessa, as real tasks

- **Tasks (as a user would send them, the manager's part played by a driver that approves the agent's ticked rows):**
  (1) move every uncategorized Amazon transaction of the last 60 days to the Trash, refunds included; (2) fill in
  whatever is missing of category, sub-category and property, never changing what's set, shared costs staying at
  the portfolio.
- **Result (export 2026-11-13, last 60 days):** every uncategorized Amazon transaction is in the Trash (37 + 10
  over two passes, plus the run after the user's go-ahead); 18 others got their labels; 171 left: 85 complete,
  1 without a category, 46 without a sub-category, 55 without a property (11 of them transfers).
- **General fixes found on the way:** icon-only buttons named by their icon, read from the page when the DOM
  snapshot leaves it out; markers by exact icon and by role (a "Trash" tab is a view); "Clear filters", "Cancel"
  and a search box's clear button are reads; removing records (TE-4.10) with code checks before and after and
  the verifier told what code checked; identical records all due for removal go one at a time; a checkbox's
  state, not its value, in page text; reviews enforced in code for classify suggestions and removals (a prompt
  can't waive them); steps planned before their file existed re-planned by the run itself (TE-5.8a), with one
  more try when the re-plan fails validation; classify checks every file and column at once, splits a batch
  whose answer is cut off, keeps labels already set; filter_rows by text.
- **Cost and speed:** the agent re-finds each transaction (100-200k tokens each); most stops were the guard
  blocking an unknown control or a check refusing to guess, never a wrong change.
- **Open:** a re-plan once produced a step repeating the next one's writes (removed by hand; the plan check should
  catch it); the planner keeps guessing export column names before the file exists (staged planning, 8g).

## 2026-11-13 (later): The agent keeps what it learns from history

- **Why nothing was learned:** the property run's plan left out classify's `rules`, so nothing was proposed; the
  finish run proposed 105 label rules, but proposals were drafted only at the end of a run's normal path, and that
  run was closed by hand (a duplicate step from a re-plan), so they were never drafted.
- **Fixes (general):** the pack names its label rule collection (`label_rules`, pack v10) and classify always uses
  it; a run's proposals are drafted when it finishes, whatever the outcome, and stay on the run until drafted.
- **Rules:** the 105 are change set 2c32cb2faac3, waiting for the manager. Backtest on 3,413 labeled transactions:
  2,081 labels agree, 27 disagree, 7 conflicts left for review.

## 2026-11-17 to 11-18: Texting contractors, the maintenance agent, item-by-item review

- **Texts:** a `texts` service writes texts to the role's recipients (SM-1.6, SM-1.7); code picks the contractor by
  trade, using the classifier only to choose among known trades. Live read of Apartments.com maintenance requests,
  then the full task (453c107ff3bc): right contractor, text written not sent.
- **Agents:** a maintenance agent with its own narrow role (GA-1.6), using the task agent's site logins
  (`logins_from`, CR-1.1b).
- **Knowledge:** a list uploaded under Knowledge › Business starts a knowledge agent run (FS-1.1); change sets are
  reviewed item by item: keep, correct, or send back with feedback, which becomes a new request (BK-5.3a).
- **Fixes:** a password to reset is a sign-in blocker; "none" passes a read step's check and later steps see it
  empty; a text's body is tidied. Evals M1 to M3 pass.

## 2026-11-18 to 11-19: Sending, hand-over, hosting

- **Twilio (SM-1.8):** `send_text` sends through Twilio, every text to a test number while testing; the planner is
  offered only operations the agent can use now (TL-1.2). `bta connect twilio --env-file` reads the keys without
  prompting (API key pairs, restricted keys). A trial account refuses custom text, so only a template went out.
- **Template run (79f454687d80):** the text in the user's format with a condensed description.
- **Hand-over:** pushed to private GitHub repos (robin-main, robin-site). Models through Vertex AI or a Gemini API
  key, so a fresh clone runs (tested from a clone with no Google credentials).
- **Hosting:** `infra/`: Terraform for one private VM reached through an IAP tunnel; mock tests (`terraform test`)
  and a Debian container test of the install. Not yet applied to a real project.
- **Docs reconciled (2026-11-20):** architecture (agents in config, channels or tools, connections per operation,
  deployment), GA-1.6, TL-1.2, TL-1.8, the build table in `docs/CLAUDE.md`, the README.

## 2026-11-20 to 11-21: Cheaper browsing, export and import, people

- **Thinking per model slot (NF-5):** Browser Use dropped our thinking setting for an unrecognized model name, so
  every call ran at default thinking. Now sent in the request config: browser steps low, the rest default. Evals
  T1-a, T2-a, T3-a ×3: 9/9, ~19% fewer tokens. Low on every slot failed the calculated write (T3-a 0/4).
- **Export and import (BK-8):** all knowledge (every version) and files as one zip from the Admin screen or CLI,
  never logins or runs; import only into an empty install, all or nothing. A real export found one run output PDF
  edited outside the app after it was stored; such files are exported as they are and named.
- **People (NF-1a to NF-1c, OQ-14):** admins invite by a one-time link; people set a password or continue with
  Google (verified, invited email); deactivating ends their sessions. Managers stay in config.
- **Docs:** reconciled through 11-21. Full suite 384 passed.


## 2026-11-26 to 11-29: Customers draft, admin-added sites

- **Customers, agents and the mailbox (DRAFT, DECISIONS):** one VM per customer; the paying customer is the admin;
  first-wins sign-up built (cited as NF-1d in code, not yet in doc 06).
- **Sites an admin adds in the UI (SP-1.9, renumbered from SP-1.7 on 12-02):** stored in the database, read-only for
  the agent, allowed by a role's `custom_sites`.

## 2026-11-30 to 12-01: Onboarding the real portfolio, reading like a person

- **Models:** planner on `gemini-3.1-pro-preview` (high thinking), as a trial; executor back on Flash after Pro's
  quota errors. Token ceiling per run raised to 1M. No EV-4 eval-set run yet.
- **Onboarding (BK-6.2a to f):** imports state goals, not routes; the brief sees the site notes, logins and site map
  (TE-1.5a); proposals fill one live change set as items are read (BK-6.2e); a fact-gathering step skips an item it
  can't read (BK-6.2c); incomplete records become open proposals (BK-6.2f). Properties, units, leases and tenants
  imported from the rent portal and applied (run 494a67e669a8).
- **The site map (SP-1.8):** code records menus, pages and reads on every run.
- **Reading like a person (TE-3.6c, TE-6.1a, FS-1.5a):** searches stop at the first example; "not here" passes;
  downloads are read by code. Charge formats left onboarding (pack v18).
- **Sign-in (LG-1.2a, LG-1.6a):** each site signs in just before its first step; a captcha mention isn't a blocker
  when the session holds. Read-only steps refuse unknown clicks instead of stopping (GA-3.5b).

## 2026-12-02: Discover, then write (8i)

- **Why:** the utility-bill task never started. Planner-then-execute had to settle everything before reading, so
  every re-plan asked something new (which properties, accounts, providers, memo, due date, leases' arrangements).
- **Built:** the question check (TE-2.3d); the discover step (TE-2.16 to TE-2.16e) replacing investigate: one
  thing a turn, notebook checkpointed per turn, amounts only from reads or code calculations, questions where they
  arise and resuming the step, staged rows always reviewed before the write, and only what the target doesn't
  already have. Review marks on a write move to its source; model calls time out after 300 s and retry.
- **Brief:** a requested review before writing stays a write that waits for review (TE-2.13).
- **Pack v21:** charge-format glossary says to read one earlier charge when no record exists; the user's industry
  default ("a bill no split rule covers is charged to the whole unit") added by their decision.
- **Docs consolidated:** DECISIONS index, architecture as built (doc 01), milestone statuses (doc 07), TE-2.13,
  GA-3.8 and TE-2.3a wording, SP-1.9, CLAUDE.md build order, todo.
- **Evals:** Q1 (every record of a kind) and D1 (discover, stage for review) pass. The full suite was stopped at
  31%: its browser used the real agent profile (todo).

## 2026-12-02 (later): Debugging the bills run, one property at a time

- **Live:** the full portfolio run hit 1M tokens after four reads (a BS&A search is 17–21 browser steps, about
  270k tokens). The one-property run (McDougall) planned with no questions, read the portal first, found the bill
  ($177.24, due 12/08) and calculated the split ($88.62) in code, but then went back and forth between BS&A and
  Apartments.com: it only saw its latest read and its notes hadn't kept the other's facts.
- **Fixed in the platform:** findable questions are dropped in code even when the re-plan asks them again; the
  discover step reads the write's target and stages only what's missing (TE-2.16e); every read stays in view up to
  40k characters and code refuses a repeat read (TE-2.16a). Unit tests pass; D1 passes; the new D2 (two sources,
  each read once) failed earlier, at plan validation (`until_found` misused).
- **Lessons:** DECISIONS.md, "Lessons from debugging the bills run". **Next:** notes/todo.md, "Next session".

## 2026-12-05 to 12-08: The coordinator and its subagents; evals as real jobs

- **Why:** planner-then-execute settled everything before reading, so the bills run re-planned and circled. Now one
  coordinator keeps the objective and launches small subagents of eight general types, one question or one write
  each (doc 12, `bta co run`). Nothing waits for review: a write happens only under one of the coordinator's write
  permissions. Guardrails beyond those are left to be designed.
- **Built:** the turn loop, brief checks, write permissions, held browser sessions, working session knowledge,
  the coordinator log page; partial and stuck reports with dead ends; downloads kept and worked on in code
  (file-processor); a learner that finds how the business works, on files through a sandboxed coding agent
  (opencode); a write follows the closest past item of its kind, checked in code (CO-4.7).
- **Principles:** `docs/principles.md`, among them learn by precedent (principle 4).
- **Evals:** `robin-evals` rebuilt around coordinated runs (EV-8): six real jobs in customer words, writes held,
  a holdout upload for the Stessa backtest, and a dashboard where the user says yes or no on each result.
- **Docs:** doc 12 rows marked built; `notes/todo.md` pruned of planner-only items; `notes/demo.md` and
  `notes/eval-plan.md` removed (in git history). Details and reasons: DECISIONS.md, from "Coordinator and
  subagents".

## 2026-12-09: Robin's own agent, lessons, the independent check

- **Robin** is the coordinator's own agent (`config/coordinator.yaml`); the old "Ops Agent" is the planner flow's.
- **Lessons** replace the knowledge inbox: kept at a run's end whatever its outcome, the matching ones shown to the
  coordinator every turn, listed on the Knowledge page and on each run page (`bta lessons`).
- **Learning pass with four learner models** (3.5 and 3.8 Flash, Gemini 4 Hydrogen and Neon): each learned which
  property an expense belongs to; Neon tested every lesson on rows it wasn't learned from, at the fewest tokens.
  The learner now has its own model setting, on Neon.
- **The independent check (CO-1.7)**: code holds a turn's writes and a finish for a checker that sees the request,
  today's date and the run's record, never the coordinator's reasoning. Why: the management-fee rerun wrote
  December's fees from lessons without looking whether they were booked.
- **Asking like a good employee (CO-1.5)**: each question says what was checked and the best guess, all asked in one
  round, at most two rounds a run; undoable writes (labels, drafts) go ahead on a named best guess the requester
  sees at the finish; each answer is kept as a lesson at once and comes first; lessons also match what a run has
  found, not only the task's words. The checker now sees the answers. Why: the December categorizing run
  (c01ae2bcd107) asked three times and its checker held writes for answers it couldn't see, until the 3M token cap.
- **UI and docs**: robin-site's look across the app, the evals dashboard and the architecture map (now seven
  pages); change sets fold away on the Knowledge page.

## 2026-12-10 to 12-12: multi-row writes, schedules, steps to use, evals scored by code

- **Multi-row writes**: one site-editor can write several rows; the checker before writing holds back only the writes
  or rows its gaps name; editors report rows already done; picks are logged as they happen; a subagent cut off by a
  stop passes on its last running note. The loop check counts repeats among the last 8 actions.
- **What the site saved**: a browser writer's report says what the site saved; code logs each change as a write,
  and with writes held marks it a broken hold the checker sees and the answer states.
- **Resume**: a stopped coordinator run resumes with its token budget again (`bta co resume`).
- **Scheduled tasks**: a task in the requester's words runs every day, week or month at a time in their time zone,
  from the new Scheduled page; a due schedule waits while the agent is busy, and missed slots run once.
- **Steps to use**: site-readers and site-editors end with the steps a later run should take; code keeps each only
  when it finds it among the actions they took, with its page. A subagent without them reports its route.
- **Evals**: 1748 Wordsworth is the test property, so the workflow cases write live to it. Code scores each case's
  `check` (finish, answer, writes, questions, labels, lessons), so a verdict only overrides it; the harness answers a
  run's questions from the case. Paths name each subagent's own steps and are scored twice: against the run's log
  and against the steps to use it reports. A basics master and suite. The workflows baseline (suite run
  `e1296530`): 1 of 7 passing, about 4.1M tokens.

## 2026-12-13: fixes 1 to 3 from the workflows baseline
- A click code calls irreversible is a write only when a writer made it and the check after it found it saved; any
  other is an attempt in the run's log, and a writer's unconfirmed submit is listed in its report for the
  coordinator to check (`25b1459af190` logged a reader's three payment-flow clicks as writes).
- Wording no source fixes (a memo, a note) is a best guess on any write, named for the requester at the finish;
  amounts and other choices on writes that aren't undoable still need evidence or an answer (`b8941d48ca66` asked).
- Pack v25: a bill-back charges the bill's own charges, not the account's balance due; readers report each value
  that could answer the goal with its label instead of choosing one (`5a3095c90904` read $0.00 due and posted
  nothing).
- A reviewer can leave out an update to a record and keep items that link to it; the 8 change sets are decided.
- One status for a run waiting on answers (`waiting_for_answer`, older runs migrated): the run page answers a
  coordinator run too, and it goes on from its last turn, its answers kept for later runs; a waiting coordinator run
  can be stopped from the page and expires like any other after 48 hours.
- Read the primary source (principle 7, pack v26): a bill from the invoice or the provider's own account, not from
  bookkeeping that syncs it; the checker counts a value read from a copy, when the primary could be read, as
  unbacked. The eval case is now water-bill-apartments, its truth the city's bill ($277.99, 06/01 to 09/01/2026).
