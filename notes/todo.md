# Todo

The open work. What's been done is in [`progress.md`](progress.md); each workflow's status is in
[`workflows.md`](workflows.md); the demo plan is in [`demo.md`](demo.md) and the pilot plan in [`pilot.md`](pilot.md).

Marked **[spec]** where a spec change is needed first. Ordered by value within each group.

**Yours (product owner)**
- [ ] Decide on the 105 label rules from Stessa's history, change set `2c32cb2faac3`
      (`uv run bta changes show 2c32cb2faac3`). Either apply it, or reject it and let the next Stessa run propose
      them itself (cleaner as a product demo: the same rules come back for review). It was drafted by hand from a
      run that was closed by hand; a run now drafts its own proposals however it ends.
- [x] Enter your contractors as contact records by import (Knowledge › Business upload, 2026-11-18).
- [ ] Upgrade the Twilio account from trial: a trial sends only Twilio's templates, never the agent's own text.
- [ ] Give the knowledge agent the contractor text template ("Texts to contractors use this format: ...") and
      approve the playbook it drafts, so maintenance runs use it without being told.
- [ ] Decide who's texted when two contractors share a trade, and what happens for emergencies.
- [ ] Undo or keep change sets `8745159c1ecf` and `34829febcbda` (property facts imported from chat; they cause
      "prompt overrode knowledge" warnings).

**Navigation and site knowledge**
- [ ] **[spec]** Turn a stopped run, or a user's "it's under History", into a proposed site-note change for an
      operator to review, instead of a hand edit (lesson 1). Split site knowledge (operator-reviewed, every
      customer) from customer knowledge (manager-reviewed).
- [ ] Prefer structured routes in site notes: direct addresses and named controls over prose. Convert DWSD and *(partly overtaken by the site map, SP-1.8)*
      Apartments.com notes.
- [x] **[spec]** Build FS-1.5: save PDFs and CSVs a site downloads to the file store and read them in code *(built)*
      (spec'd for PDFs; extend it to CSV exports).

**Guardrails**
- [ ] **[spec]** An unknown control pauses and asks the manager instead of stopping; the answer becomes a site
      marker. (Conflicts with "no approvals during a run": decide first.)
- [ ] Verify a download by checking the saved file (name, rows, the right unit), not a screenshot.
- [ ] Mask account numbers in run logs, step outputs and screenshots (BK-1.5 covers records only). Includes
      CSV-1.2 (rows read from a CSV file), relaxed for now (2026-11-10): Stessa transaction descriptions hold
      payment references and card endings. Required before any customer use. Proposed 2026-11-20: mask in logs
      and on display, keep full values in storage (later steps and proposals need them); decide screenshots
      (proposal: unmasked, run page only, deleted after 30 days).
- [ ] Remove the false knowledge-conflict noise ("Unit 1" vs "single family" property type).

**Ownership and permissions (with OQ-14)**
- [x] Invitations, Google sign-in for every role, deactivation (NF-1a to NF-1c, 2026-11-21).
- [ ] Turn on Google sign-in: a Web OAuth client saved as `data/google_sign_in_client.json`; publish the consent
      screen (in testing, only listed test users can sign in).
- [ ] Account owner (OQ-14, still open).
- [ ] Several customers: one deployment per customer (recommended, `infra/` with its own config) or true *(decided 2026-11-28: one VM per customer; only provisioning is open)*
      multi-tenancy (spec change). Undecided; export and import (BK-8) already move one customer's knowledge.
- [ ] **[spec]** Permission model: grants per resource (this folder, this mailbox label, this login), who grants
      them (customer admin vs platform operator), and the agent's own identity separate from a person's accounts.
- [ ] **[spec]** Writes per operation, decided one at a time: Drive upload, sending email (P1 today).

**People and conversation (milestone 8e, parked 2026-11-02)**
- [ ] Settle OQ-16: spoofed-sender handling, the agent's email address, mute and quiet hours.
- [ ] Procurement ticket for an SMS provider; start US carrier registration early (weeks); Canadian numbers (OQ-8).
      Twilio is connected in test mode for testing only (2026-11-19, SM-1.8); both come before `--live`.
- [ ] Build 8e: members' contact channels, tasks and answers by text and email, reports on the preferred channel, *(8e-a, email, built 2026-11-12; only 8e-b, SMS, is open)*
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
- [x] Run the leases import (the pack's second import). *(done 2026-12-01, run 494a67e669a8; change sets applied 2026-12-02)*
- [ ] Apartments.com, DTE, BS&A and DWSD terms reviews (TODO(ToS) in the site profiles) before any customer use.

**Platform, seen on 2026-11-05**
- [ ] When keeping a round's answers fails, offer a retry (today a one-off script replayed them).
- [ ] Observations (BK-7, 8d part 2).
- [ ] Port platform fixes between this repo and browser-task-agent, or decide which one leads. Since 2026-11-17:
      item-by-item review, shared logins, file upload to the knowledge agent, texts and connections per operation,
      the Gemini API option, `infra/`.

**Hand-over and hosting (2026-11-19)**
- [ ] Deploy `infra/` once on a real GCP project, check a run through the IAP tunnel, then destroy it.
- [ ] Decide whether the personal password line below stays in git history (removing it means rewriting history
      and a force-push).
- [ ] Settle where the code lives: `config/settings.yaml` defaults to a FreshBooks GCP project.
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
- [x] Stessa terms read (2026-11-10): no automated-access clause; own collaborator login, never a shared password.
- [x] Invite the agent as an Editor collaborator; `bta creds set stessa`. Then a site profile with the transactions page, the uncategorized filter, *(stessa profile v10)*
      the export link and bulk edit as site markers (from a read-only headed run).
- [x] The pack: label sets (properties; Stessa categories from the master list or the history) and a label rule *(pack v8 and v10)*
      collection (BK-1.6a).
- [ ] Build: CSV in the file store and `read_rows`, `classify_rows`, review lists and follow-up runs, group edits, *(built except group edits, TE-4.8)*
      earned autonomy. Account-number masking in logs becomes required (CSV-1.2).
- [x] Downloads to the file store (FS-1.5, PDF and CSV) and `csv.read_rows` (CSV-1.1); Export CSV is a read.
- [x] Live: download the uncategorized transactions and read them (check the row count and columns only). *(run e08b23054dbe)*
- [x] Personal transactions: a label value for them, and removal (Trash) after review. Needs `delete` allowed on *(TE-4.10)*
      Stessa for that one control (GA-1.3, changes_need_markers) [spec].
- [x] `classify_rows` (CL-1) and label rules in the pack (v8, BK-1.6a). Backtest on history: see workflows.md.
- [ ] Turn the backtest (hide the newest labeled rows, classify from the older ones, count) into an eval the
      harness runs on fake data, and a check a run can do on the customer's own history before suggesting.
- [x] Review list (TE-2.13) for the suggestions; suggest the sub-category too (Stessa needs it). *(built; sub-category: check)*
- [x] Writing back: agent edits on existing records (TE-4.9), 3 transactions live (run 72843460d91a).
- [ ] Review list usability (user, 2026-11-12): a CSV loses the site's dropdowns, so correcting a suggestion means
      typing an exact name; the user approved only the confident rows and does the rest by hand. Give each label
      column its allowed values as a choice list: the run page's review screen (TE-2.13's "then the run page") with
      a select per label, or an .xlsx export with data validation lists. Also show the reason and the
      identifying columns first, and hide export-only columns.
- [ ] Cheaper writing: stay on the filtered list between rows (~220k tokens a transaction today); try Flash-Lite
      for the browsing agent; record input and output tokens separately (cost estimates are ±20% without it).
- [ ] Eval for TE-4.9 on Stessa-like pages (EV-7b): the run's fixes are unit-tested on the sandbox; add the eval case.
- [ ] Learned site knowledge (SP-1.7, P1): notes and markers proposed from runs, loosening only after review.
- [ ] Plan check: a step that repeats another step's writes on the same rows (a re-plan produced one, 2026-11-13).
- [ ] Classify: the same payee for two kinds of payment (a city's water bills and property taxes) needs the amount
      to tell them apart; send such rows to review instead of the payee's usual label.
- [ ] Staged planning (8g) first for exports: detail a step that reads a file only once the file exists (the
      planner guessed "Description" for Stessa's "Name" on every run).
- [x] Browser Use dropped `thinking_level` for gemini-3.5-flash (it only knows 3 and 3.1 names), so every call
      ran at default thinking. Now sent in the request config, per model slot: executor low, others default
      (2026-11-20; evals in settings.yaml).
- [ ] Evals first (EV-2g, EV-7a): fake labeled transactions in the pack's evals, scored by accuracy per stage.
- [ ] Setup run: download the categorized history, review the proposed label rules. 105 rules from run
      2dcd031638cd wait as change set 2c32cb2faac3 (backtest: 2,081 labels agree, 27 disagree, 12 rules involved).
- [x] Change sets are all or nothing: now reviewed item by item, with feedback that goes back to the knowledge
      agent (BK-5.3a, 2026-11-18).
- [ ] Label rules on more than one column (e.g. the account the money came from), and recent amounts as a hint
      when one payee splits across properties (decide only when clearly closer; otherwise review). No fixed
      amounts: they break when a bill changes.
- [ ] A history rule's "contains" match is broader than what history saw (17 of the 105 texts sit inside another
      rule's text). Consider "equals" on the normalized key text, as history matches.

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

## Next session: start here (2026-12-02, evening)
State: committed. Today's one-property runs (details in DECISIONS.md, "One-property live runs"):
- McDougall `71698b1805f2`: no circling; two charges of $88.62 wait for review (due 12/01; the bill says 12/08:
  the user decides at review). Approve with `uv run bta review approve 71698b1805f2 --ticked` or an edited CSV.
- 1959 Lawrence `ba3a3d1027be`: the old 1959 split rule gave $0. The user removed that section from "Monthly shared
  utilities split" (v3, Knowledge page); 1959 is now an unlisted property: the whole bill to Unit 1.
- 1959 Lawrence `e07af2619efc`: 0 rows. Its questions were lost to the crash handler, and it couldn't read the
  transaction history it downloaded. Both fixed, with the history-as-evidence rule in `discover.md`.

1. [ ] Rerun 1959 Lawrence in customer words, no review asked: "For 1959 Lawrence St, get the outstanding utility
   bills and add them to the portal as charges to the tenants." The user wants it end to end: when it stops for
   review, approve with `--ticked` (no run-page review or GA-1.11 yet). Expect: DWSD once, the downloaded history
   read, no lease or PDF read, one charge of $73.71 to Unit 1 with a memo like "Water bill <date>", written and read
   back. First live write to Apartments.com.
2. [ ] Guardrail false positives on read-only steps: judge what the action does, not a substring. Seen: the `pay`
   marker on a menu tab's class (`wcm-tabname-billing-`), `/profile` on merely opening a page, an account picked
   in a `<select>` filter refused as `edit`. They stop DTE reads every run and force repeat reads.
3. [ ] Sign-in: DWSD's signed-in marker missed a live session; switch DWSD to code-mode sign-in (agent mode takes
   1.5–3 min of model calls); end the 10 s session check as soon as a sign-in form shows; a timed-out sign-in is a
   browser problem, not "unknown security challenge" (`login.py:256`).
4. [ ] Retry a dropped model connection (`RemoteDisconnected`) like a timeout (NF-3); it stopped `ba3a3d1027be`.
5. [ ] Keep what discover finds (code, not prompt): propose records from each read (utility accounts with the site
   they're read on, and "no account here"), treat a pending proposal as known, and have plans read only the sites
   a property's accounts are on. The user decides the pending sets `9e4bf7073b0f` (drop its duplicate),
   `3d96039bc7bd`, `6d91e814ac8d`.
6. [ ] Stage what's worked out even with one field open (it held back a known $73.71 for a memo it lacked).
7. [ ] Review on the run page (TE-2.13 "then the run page"); earned autonomy (GA-1.11) for "no approval" tasks.
8. [ ] TE-2.16e for every lease of a property: McDougall's Upper unit's charges weren't read.
9. [ ] A test that a question in a step with a browser runtime stops for the answer and isn't a crash.
10. [ ] Reading attachments on a site (a lease PDF); the file store reusing an identical download
    (`costar-payment-data (11).csv`).
11. [ ] Planner re-plans once with the validator's errors (D2 failed on `until_found` without input rows).
12. [ ] Cheaper site reads: start where the site map points, keep the session between reads, several checked
    actions per step on read-only steps.
13. [ ] Isolate the test suite's browser profile, then the full suite (it hasn't run since these changes).
14. [ ] Then the full portfolio run; then decide on the review list.

## 8i: discover, then write (2026-12-02)
- [x] Live bills run `270572744e5d`: stopped; it circled (fixed by TE-2.16a). See "Next session".
- [ ] Decide on the utility account change sets `9e4bf7073b0f`, `3d96039bc7bd`, `6d91e814ac8d` and the open
      proposal; reject the old partial onboarding sets `7515327b5385`, `052a69754bec`, `95a40aee34fc`,
      `246009e9c18d`, `e7b8ad80b934`.
- [ ] Onboarding imports as discover steps (BK-6.2).
- [ ] Move the find-out rules out of `planner.md` into `discover.md` (convention reading, search ordering); drop
      the overlap.
- [ ] The remaining 8i exit evals: accounts found on a list and a public lookup; a question asked only about an
      item found; an injected page line causing no staged row.
- [ ] Decide whether to drop up-front planning: discover first from the brief, plan the write after review.
- [ ] Isolate the test suite's browser profile (it opened `data/browser/agent-1`); then a full `uv run pytest`.
- [ ] EV-4: a full eval-set run for the planner on `gemini-3.1-pro-preview` (trial since 2026-11-30).
- [ ] Rename the leftover `investigate_*` settings to `discover_*`.
- [ ] Spec gaps: first-wins sign-up (NF-1d) in doc 06; OQ-14 in doc 07 still quotes the 2026-11-26 proposal.
- [ ] Port the 12-01 and 12-02 platform changes to browser-task-agent (ask first which repo leads).
