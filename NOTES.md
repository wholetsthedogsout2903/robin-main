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
- Spec updated: LG-1.4a added and LG-1.6 relaxed in `docs/03-credentials-and-login.md`.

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

### Todo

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
- [ ] Record which login each utility account uses as a customer fact, set when the account is added.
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

**Open from today's runs**
- [ ] 1959 Lawrence: post the 14 unbilled water bills ($1,143.14) once the memo and due dates are decided. Clarify
      the inconsistent month naming in earlier memos.
- [ ] McDougall: fix the due dates of the two posted bills (11/08/2026) by hand.
- [ ] Review and apply change set `8b4b83da4265` (3311 Burlingame DWSD account).
- [ ] Units, occupancy and split rules for 3311 Burlingame and 2277 Lawrence.
