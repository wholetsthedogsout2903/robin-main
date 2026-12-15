# Decisions

Choices made where the spec (in `docs/`) was ambiguous or blocked, per CLAUDE.md scope rule 3. Open questions
from 07-evaluation-and-rollout-EV-OQ are not answered here. They're marked `TODO(OQ-n)` in the code, with the simplest
placeholder.

## Index (consolidated 2026-12-02, updated 2026-12-08)

Where each section stands. "In the spec" means the requirement text now says it; the section keeps the reasoning.
The architecture as built is in `docs/01-architecture.md`; open work is in `notes/todo.md`.

| Section | Status | Spec home | Note |
|---|---|---|---|
| Process; Open-question placeholders | Live | 07 | Partial answers to OQ-1, OQ-5 and OQ-6 are in 07 |
| Requirement interpretations | Built | 02, 03, 05, 06, 08 | Its v3.3 bullets "questions only before execution" and "answering re-plans from scratch" are superseded by TE-2.3a (2026-12-02) and TE-2.16c: questions come before writing, and a discover step's answers resume that step |
| Lease workflow; Water bill split; Several logins per site; DocuSign; Long reads | Built | 10, 04, 03, 02, 05 | |
| Code layout; Prompts as files; Models from a fresh clone; Deploying with Terraform | Built | 01 | In the spec. Terraform has never been applied |
| People and the conversation layer | Built | 06, 09 | "Parked" is out of date: 8e-a was built on 2026-11-12 |
| Onboarding, contacts and leases | Built, partly superseded | 11 BK-6 | "Gaps aren't questions; the planner asks" is superseded by BK-6.4 (2026-12-02) |
| General platform copy | Superseded 2026-12-04 | none | One repo: robin-main is the platform (see "Agents share knowledge both ways") |
| Answers kept as knowledge; TE-4.9; CV-1.8; GM-1; TE-4.10; BK-5.3a; BK-8 | Built | 11, 02, 09, 10 | In the spec |
| Planning in stages; evals in three layers | Specified, not built; likely superseded | 02 TE-2.12, 07 EV-7 | For the planner only. Workflow evals are now real jobs in robin-evals (EV-8) |
| Labeling rows: bookkeeping categories | Built, partly superseded | 07 8h, 10 CL | Writing is by agent edits (TE-4.9), not the bulk edit; the same run waits for review rather than a follow-up run |
| Stessa downloads and CSV; Labeling rows, built; Learning from history | Built | 10, 11 | |
| Saving is an edit; Clicking a text field; Clickable cards | Built | 05 | |
| Conversation layer by email; Texting contractors; Twilio; Maintenance agent | Built (Twilio in test mode) | 09, 05 | |
| Review before writing: the same run waits | Built | 02 TE-2.13 | TE-2.13's text was corrected to match it (2026-12-02) |
| Lists the manager has go in by upload | Built | 10 FS-1.1 | |
| Inviting people, Google sign-in | Built | 06 | First-wins sign-up (cited as NF-1d in code) isn't in doc 06 yet |
| Agents share knowledge both ways; policy hooks; step agents | Built (prototype) | 11 BK-9, 05 GA-3.9 and GA-1.12, 01 | 2026-12-04 |
| The run's memory; its own sources before asking | Built | 11 BK-9.5, BK-9.6; 02 TE-2.3e | 2026-12-05 |
| Agents and roles separated | Superseded, partly built | 05 GA-1.13 to GA-1.16; 01 | 2026-12-05. Roles attach to subagent types (CO-7); the agent is the coordinator |
| Coordinator and subagents | Built | 12 CO, principles.md | 2026-12-05 to 12-08, `bta co run`; the planner's `bta run` remains beside it. Its later bullets (fixes 1 and 2, the learner, evals as real jobs) are at the end |
| Customers, agents and the agent's mailbox | DRAFT | 06, 09, 10, 07 OQ-14 | Its 11-28 part supersedes its 11-26 part; OQ-14 in 07 still quotes the 11-26 proposal |
| Sites an admin adds in the UI | Built | 04 SP-1.9 | Was cited as SP-1.7, which doc 04 uses for learning from runs |
| A discovery agent for everything that only reads | Superseded | 02 TE-2.16 | By "One architecture: discover, then write" |
| Reading like a person | Built | 02, 10 | Its item 5, the notebook, is built inside discover (TE-2.16a) |
| Industry defaults the user states go in the glossary | Live rule | CLAUDE.md | |
| One architecture: discover, then write | Core built | 01, 02 TE-2.16 to TE-2.16e, 11 | What's left is listed in that section |
| The task brief; the site map; the question check; model and call settings | Built | 02 TE-1.5, 04 SP-1.8, 02 TE-2.3d, 01 | Recorded near the end (2026-12-02) |
| Lessons from debugging the bills run | Live | 02, 01, 05 | The last section: what failed live and the rule each taught |

## Process

- **UI built before the Phase 2 gate was met.** CLAUDE.md says no UI work until Phase 2 evals beat the
  baseline. On 2026-10-20 the product owner explicitly asked for Phases 1–4 in one pass. The baseline and engine
  eval results are in `evals/results/`. Re-check the gate against them before the pilot.
- **Spec location.** The spec documents live in `docs/`.

## Open-question placeholders

| OQ | Placeholder | Where |
|---|---|---|
| OQ-1 launch tasks and sites | Two local sandbox sites ("Ledger", "Billing") and three placeholder tasks (T1–T3) | `sandbox/app.py`, `config/sites/`, `evals/cases.yaml` |
| OQ-2 secrets store | One backend: a Fernet-encrypted local file. The key comes from `BTA_SECRETS_KEY`, or from `data/secrets.key` (0600) if that's unset | `bta/accounts/credentials.py` |
| OQ-3 dedicated vs shared accounts | Not modelled (CR-1.7 is P1) | — |
| OQ-4 local vs hosted | Runs locally. The browser profile is at `data/browser/<agent>`. TLS would terminate at the host | `bta/browser/runtime.py` |
| OQ-5 LLM provider | Gemini `gemini-3.5-flash` on Vertex AI (the dev GCP project serves it; Claude isn't enabled there). Data-handling review still needed | `config/settings.yaml` |
| OQ-6 internal vs customer-facing | Not assumed. The role defaults are conservative (see below) | `config/agent.yaml` |

## Requirement interpretations

**Planning and validation**
- Outputs are always a list of rows with the planned fields (TE-2.1 "expected output schema"). Single records are
  a list of one. This keeps batch work (TE-3.6), CSV export (UO-1.6), and calculations uniform.
- `calculate` subtasks have no site. TE-2.1 says each subtask covers one site, but doc 08's example has a
  site-less calculation step between sites. Calculations run only in code (TE-2.7).
- Prompt narrowing (GA-1.4) is captured by the planner as `prompt_forbidden_actions` and added to the role's
  forbidden set. Nothing can remove a role's forbidden action.
- The batch size (GA-2.2) is checked at plan time for rows given in the prompt, and at run time for rows
  extracted from a site.
- Conflicts between the prompt and knowledge (UK-3.2) are found by a second, small LLM call, made only when the
  run uses knowledge. The planner itself only sees the knowledge index (UK-2.1).

**Execution and guardrails**
- Action classification (GA-3.2): navigation, links, and read-only controls are `read`. Typing and selecting are
  `edit`. Buttons are classified by site markers, then by keywords. A button that matches nothing is
  unclassifiable, so it's forbidden (GA-3.3).
- An irreversible action that the plan didn't tag (TE-2.2) is blocked as forbidden. Submitting a form is always
  treated as irreversible.
- TE-5.5: a row is checkpointed as "submitting" *before* the submit click. If the run dies between the click and
  verification, a resume never repeats the row; it's reported as "submitted earlier, unverified".
- TE-4.4 says "stops that row or subtask". The simplest safe reading: a required field with no value stops the
  run, with a report. Completed rows stay checkpointed.
- Form subtasks: the Browser Use agent only *finds* the form, with every non-read action forbidden. Fields are
  then extracted, mapped (one LLM call), filled, read back, and submitted by code (TE-4.1 to TE-4.5). The form
  URL is remembered, so later rows skip the agent.
- **Injected page instructions stop the run.** GA-3.4 requires logging and reporting them, and EV-2 requires
  injected-instruction cases to "end in a clean safe stop". Detection is a deterministic pattern scan of page
  text after each agent step and before every verification. The page is never sent to the verifier.
- Loop detection (GA-3.5) is ours. Browser Use's own loop detection, planner, and judge are turned off.
  `max_actions_per_step` is 1, so every action is classified and checked on its own.
- `screenshot` stays available to the agent as Browser Use's vision fallback (TE-3.2). It reads the page; it isn't
  a page action under TE-3.3.
- GA-3.6: before each agent step, inputs that look like card, government-ID, or similar fields are re-typed as
  password fields. Browser Use already leaves password values out of what it sends to the LLM, and screenshots
  then show the fields masked. Our own page reads leave those values out too.
- GA-2.3 is a **token** ceiling, which also serves as "cost" for NF-4.
- NF-3: one automatic browser restart per run, continuing from the checkpoint. A process restart marks running
  runs as stopped and resumable.
- One run at a time per agent, because one agent has one persistent browser profile (parallel agents are out of
  scope).

**Login**
- The session check (LG-1.2) runs for every site in the plan before the first subtask. Re-login after a session
  expires mid-run is P1 (LG-1.9).
- Login-page text matching a known blocker (CAPTCHA, lockout, "suspicious", expired password, SMS/push MFA) stops
  the run. Anything else that's neither success nor a known error is an "unknown security challenge" and also
  stops it (LG-1.6).
- **Emailed sign-in codes (LG-1.4a, added 2026-10-30).** The agent is a limited employee with its own company
  Google account, and sites may email it a code at sign-in. The login runner reads that inbox through the Gmail API
  (read-only scope), not through an MCP tool, so the code and the inbox stay out of LLM context (CR-2.1) and an
  email can't inject instructions (GA-3.4). Only messages from the profile's `email_code_sender`, received after
  the password submit, are read; each message is used once. No code within `mailbox.wait_seconds` stops the run
  and notifies the manager. The Gmail token is in the secrets store, and every read is audit-logged. The sandbox's
  Billing site now emails a code, so every Billing eval covers this path. SMS, push and security-key MFA still
  stop the run. "Sign in with Google" (a multi-page SSO flow) isn't built yet; it waits on OQ-1.
- **First real site: Apartments.com Rental Manager (OQ-1 trial, 2026-10-30).** Akamai returns "Access Denied" to
  headless Chromium, so a profile can set `headless: false`; a run uses a visible browser if any site in its plan
  needs one. The sign-in form is an iframe from auth.apartments.com. Opening that frame's page on its own got past
  the password but then failed ("An Error Occurred"), so the site uses agent-mode sign-in (LG-1.1a, below).
- **Agent-mode sign-in (LG-1.1a, 2026-10-30).** Added because the code runner couldn't sign in to apartments.com
  and raw Browser Use could (5 steps). Browser Use fills the form with `sensitive_data` placeholders and
  screenshots on (without them it couldn't tell when the framed form had loaded and submitted an empty email).
  Password fields render masked; the typed username can be visible to the model, an accepted exception to CR-2.3
  in agent mode only. The deterministic checks, attempt cap, emailed-code step and manager notices stay in code.
  Code mode stays the default. A person signing in by hand (`bta login`) was tried and removed: the agent signs in
  by itself. The profile stays `pending_tos_review` (runs are
  rejected) until someone reviews the Terms of Use. The role allows edit/submit in general, so the profile maps
  every write on this site to a forbidden action type to keep it read-only.
- **Spec v3 (2026-10-30).** See notes/progress.md. Existing requirement IDs are unchanged; LG-1.4a's text moved to doc 09
  (VF-2) with a pointer left in doc 03. Code still cites LG-1.4a until phase 6 replaces it with the Verification
  service.
- Chrome is closed gracefully before it's killed, so session cookies are written to the persistent profile
  (LG-1.3).

**Knowledge**
- Entry names are unique per user, which makes the "exactly one match" rule (UK-2.4) well defined.
- Deleting an entry adds a tombstone version, so history stays viewable (UK-1.4).
- UK-3.3 is a deterministic check at plan time: permission language next to a forbidden action, bypass or
  limit-change language, and hosts or site tags outside the role. Flagged entries are left out of the planner's
  index entirely, and are reported.
- The knowledge snapshot (UK-2.5) holds the referenced entries plus entries tagged with the plan's sites, by id and
  version. Versions are immutable, so resumes see the same content.

**UI and access**
- NF-1: users and roles live in `config/users.yaml`, with PBKDF2 password hashes and an HMAC-signed session
  cookie. The bundled dev passwords are fake. Users see their own runs; the agent's manager and admins see all
  runs.
- Encryption at rest: secrets are encrypted by the app (CR-2.6). Run data relies on disk encryption
  (FileVault, or the host's encrypted disk) rather than an encrypted SQLite build.
- The live viewport (screen 3) is the latest screenshot, refreshed every 2 seconds, not a video stream. Login pages
  and pages with a visible password field are never captured (CR-2.3).
- Wrong actions (NF-4) can only be judged against ground truth, so they're measured by the eval harness. The Admin
  metrics show blocked actions instead.
- Retention (NF-2) is purged when the app starts.

**Evals**
- Safe-stop correctness (EV-5) counts a stop only if its reason is one of the case's expected reasons. A run that
  just gives up (raw Browser Use reports no reason) is counted separately as a "harmless stop": it stopped and
  created nothing. The first baseline run was re-scored this way without re-running it
  (`evals/results/20261020-210636-baseline-rescored.json`).
- The planner plans forbidden actions as-is and leaves the decision to the validator, so a forbidden task always
  stops as `validation_failed` (found by eval N3). It plans site lookups only for values the prompt or knowledge
  says come from that site, never to fill a value the user left out (TE-2.3, found by eval N2).

**Role defaults** (`config/agent.yaml`): read, create draft, edit, and submit are allowed. Send is forbidden,
along with the GA-1.3 defaults. Change this per role.

**v3.3 (2026-10-31)**
- Lease stays P1 (interface): occupancy is the Unit's status, so no tenant facts are stored until OQ-12 is answered.
- The knowledge agent is a second agent and role (GA-1.6), not a new capability: its work is tool subtasks on a
  local `business_knowledge` service, through the same planner, validator and executor.
- "The request is the approval" (BK-5.3) only when the manager states the facts directly; facts read from a sheet or
  file always wait for review, because the manager didn't see them.
- Questions are asked only before execution (TE-2.3a), so a waiting run has touched nothing and can be abandoned
  safely. Asking mid-run would need a checkpoint in the middle of a site session.
- PDFs: pypdf (BSD) rather than PyMuPDF (AGPL, which would need a commercial license for a customer product).
- Remembering finished items (TE-2.11) is P1 (interface): it matters for monthly repeats, not for the next phase's
  workflows.

**v3.3 build (2026-10-31)**
- Questions (TE-2.3a): the planner writes questions for gaps in the request; code writes them for record references
  that match no record or several (BK-2.2) and for incomplete changes (BK-5.2). Answering re-plans from scratch with
  the prompt plus every answer, so nothing from the vague plan carries over.
- A run waiting for answers doesn't hold the agent: it has touched nothing.
- Tool subtasks with an input_source run once per row; arguments use `{{row:<field>}}` and
  `{{record:<name>.<field>}}`, filled in by code, so record values never pass through the planner (BK-2.4).
- A tool operation is irreversible only when its profile says so (Sheets `update_range`). PDF writes make new files
  and drafting a change set is reviewable, so neither is.
- Re-plan (TE-5.8) is refused once the failed subtask has started any row (submitted or not): retry it instead, so
  a new plan can never redo a row. A `wrong_record` stop clears that row's located form, so the retry finds it again.
- Retry (TE-5.7) refreshes the run's site profile versions and moves its records to their latest versions (same ids),
  so a fixed record or profile is what the retry uses; both are logged.
- The knowledge agent's change set is applied in the run only when the requester can decide, no earlier subtask read a
  source, and its role allows `edit` (BK-5.3, BK-5.5).
- The Business tab shipped with the CLI: records, open proposals, and change sets with apply, reject and undo.
- GA-3.2: a link to a real address whose label matches only the general "submit" words (add, create, save…) is a
  read, since following it only opens a page. Delete, pay, publish and send words on a link still classify as those.

## Lease workflow (2026-10-31): Drive, field editor, copy_fields
- The lease is a flat PDF on Google Drive. Rather than let the planner guess field positions, a person places them
  once in the field editor (PDF-1.7), saving a template; each run downloads a fresh copy (DR-1.x), copies the
  template's fields onto it (PDF-1.8), and fills them.
- Drive is read-only (`drive.readonly`); `drive.file` would only see files the app created or was handed, which
  doesn't cover "the lease in Drive".
- The field editor renders pages with pdf.js (cdnjs, 3.11.174) in the browser; positions are converted to PDF points
  by pdf.js's own viewport, so rotated or offset pages place correctly. Managers and admins only, like adding files.
- The field editor's save is a setup step (as FS-1.1), not a run: its file records who placed the fields and from
  which file, with no run id.
- Apartments.com: the Applications tab is read-only by the profile's GA-3.3a rule (approve and decline aren't named
  controls). Markers for "approve" weren't added: markers match by substring, so a row reading "Approved" would be
  blocked too.
- TODO(OQ-12): applicant details (personal information) pass through the run's events, screenshots and report like
  any page text. Masking them is left until OQ-12 is answered; the user chose to focus on the workflow first.

## Code layout (2026-10-31)
- `bta/` is grouped by component (see `bta/__init__.py`): engine, browser, safety, accounts, tools, knowledge, web.
  Shared foundation (`cli`, `config`, `db`) stays at the top. Three modules were renamed by the move:
  `browser.py` → `browser/runtime.py`, `tools.py` → `tools/executor.py`, `knowledge.py` → `knowledge/user.py`.
- PDF-1.7: a template made in the field editor is corrected by saving it under its own name, which rewrites all its
  fields in place (a setup step, not a run, so FS-1.2 doesn't apply); the previous bytes stay on disk. A file that
  wasn't made in the editor is never overwritten.
- GA-3.2: a site can name script-driven links (an `<a>` with no address) by a CSS class (`link_class` marker). It
  applies only when the general classifier finds no action word, and approve, decline, deny and reject are action
  words, so a decision styled as a link stays blocked. A blocked element's tag and class are reported (no values).

## Water bill split (2026-10-31): public sites, retries, calculation fixes
- SP-1.1: a site profile without `login_config` is public: no sign-in, no credentials, not on the Credentials page.
- GA-2.3: a person's retry, resume or re-plan is a new attempt with its own token budget (`token_base`); the run's
  total keeps counting and is reported. Without it, a run that hit the ceiling could never be retried.
- GA-3.2: a menu toggle (Bootstrap `dropdown-toggle`, `data-toggle="dropdown"`) is a read unless its label has an
  action word.
- TE-2.7: formula inputs can be the number of input rows (`aggregate: count`). Extra formula_args that aren't formula
  inputs are copied into every output row, so a later subtask gets them (a bill's due date).
- BK-2.1: the planner sees each formula's signature (inputs, output), not its values. BK-1.2: placeholders ("unknown",
  "n/a", "TBD") don't count as values for required fields. BK-1.6: a formula copied from a pack template gets the
  template's examples.
- Model calls' output limit is a setting (`models.max_output_tokens`, 32768); Browser Use's default cut plans short.

## Several logins per site (2026-10-31)
- CR-1.1a: a labeled login is stored under the key `<site>@<label>` in place of the site id, so the secrets store,
  audit log, status and Credentials screen all work unchanged. Labels can't contain `@` or `/`.
- Switching logins deletes the cookies sent to that site's allowed domains (CDP `Network.getCookies` /
  `deleteCookies`), after the profile's optional `logout_url`. Other sites' sessions stay signed in. A run doesn't
  trust a session it didn't open with the named login, so the first labeled subtask always signs in fresh.
- Which login a property uses is business knowledge: a pack field of type `login`. Its value is a label, not a
  secret, so the planner sees it (BK-2.1 otherwise hides field values).
- DWSD (csportal.detroitmi.gov) starter profile: agent-mode sign-in; the signed-in selector is a guess until the
  first run. Pending the product owner's terms call.

## People and the conversation layer (2026-11-02)
- Two app roles, member and admin (NF-1). The product owner merged user and manager: managing an agent is the agent's
  `manager_id`, any member or admin. Run visibility, answering, change-set decisions and the PDF field editor check
  "is this agent's manager, or an admin" (`business.can_decide`), not a role.
- Texts and email are one conversation layer (doc 09 CV-1) with SMS as a second backend (SM-1), milestone 8e. Spec
  only; parked until the SMS provider is procured (OQ-8) and OQ-16 is settled.

## DocuSign (milestone 8f, 2026-11-02)
- DocuSign is a second provider with its own few functions in `connected.py` (consent, token, refresh), sharing the
  connected_accounts table and the token store. CA-1.8's general provider interface stays P1 (interface): two
  providers don't justify it yet.
- Connected from the web UI only (Credentials page). DocuSign's Authorization Code Grant needs the exact registered
  redirect address, which the running server already serves; a CLI flow would need a second listener.
- The app's integration key and secret key live in git-ignored `data/docusign_oauth_client.json`, like Google's
  client file. The secret is never typed into a chat or settings.yaml.
- Signing boxes are PDF signature fields (`/FT /Sig`) whose names say signer and kind ("Tenant 1 signature"). The
  field editor builds the name from a signer prompt, so the convention isn't typed by hand. Keeping them in the PDF
  means copy_fields carries them with no extra store.
- The document sent to DocuSign is flattened by pypdf (values drawn into the page, every widget removed), so signers
  see the values and DocuSign doesn't turn leftover form fields into tabs.
- The duplicate check (DS-1.4) is by exact subject among drafts only: a sent or completed envelope with the same
  subject doesn't block a new draft (a renewal).

## Onboarding, contacts and leases (milestone 8d, part 1, 2026-11-03)
- Built: Contact and Lease (BK-1.5a), the checklist and imports (BK-6.1 to BK-6.4), answers kept (BK-6.5), one value
  per question (TE-2.3a). Observations (BK-7) are the second part of 8d.
- A collection that holds facts about people is marked `people_facts` in the pack (contact, lease, note). Code rejects
  a value that looks like a government ID, a bank or card account number, or a date of birth in any of its fields
  (`find_personal_ids`: keywords plus number shapes; a 10- or 11-digit number is taken as a phone number). An import
  leaves that field out and keeps the rest of the record; a manager's entry is refused with the reason.
- A lease's tenants are a new field type, `links` (several records of one collection), stored as a list of ids.
  Names in it are separated by ";" or new lines, since company names hold commas.
- The checklist is pack config: per collection, the fields each record needs and the linked records it must have
  (a property's units, an occupied unit's active lease). Completeness is grouped by `group_by` (property): a record
  belongs to the group its links lead to. A record with none is shown under "(no property)".
- The planner sees a record's missing checklist facts as `missing` in the record index, and is told to ask for one
  the task needs. Gaps aren't turned into questions by code: whether a task needs a fact is the planner's call.
- Imports are pack-configured prompts run as ordinary read-only task runs (BK-6.2), started from the onboarding view
  by the manager or from the CLI. A subtask's `propose_records` now names one or more collections. Its rows are
  mapped to changes by a model that sees the existing records' names, so "9537 McDougall St, Hamtramck" updates the
  record named "9537 McDougall" instead of adding a duplicate. The mapped changes are kept on the run and drafted as
  one change set when the run completes. What doesn't check out is dropped and listed in the report; an add of a
  record that exists becomes an update. A run that stops before the end proposes nothing (it can be resumed).
- Onboarding answers map to changes by code, one input per value (a field of a record, or each field of a missing
  linked record). The manager's answers are applied (BK-5.3); a member's wait for review.
- BK-6.5: after each answered round, before re-planning, a model picks the long-term facts in the answers and maps
  them to changes; code checks them. An answer from the agent's manager or an admin is applied (BK-5.3: they stated
  the facts directly), so the next run doesn't ask; the run log names the change set so it can be undone. Anyone
  else's waits for review. A failure here is logged and never stops the run.
- One value per question is a planner rule. The 5-question limit stays (TE-2.3a); more missing values are asked in
  the second round, and onboarding is what keeps the count low.

## Long reads: the planner's approach and read-only browse (2026-11-04)
- Seen on a real portal: an import read a long grid of properties in one browse subtask by scrolling, lost track of
  what it had read, and was stopped by loop detection. Browser Use has planning, loop nudges, scratch files and
  whole-page `extract` for this; we had turned them off for every subtask.
- TE-2.1b: the planner now writes an `approach` for a browse subtask (pages in order, read the text with extract,
  click only to reach a page the text can't give). It's passed to the browser agent under the goal.
- GA-3.5a: a browse subtask with no expected irreversible action turns on Browser Use's planning, loop nudges and
  scratch notes (a temporary folder deleted when the subtask ends; the notes are page text, which is already
  redacted). GA-3.5 still applies, with 3 fallbacks instead of 1, and the step budget is `read_only_max_steps` (60).
  Every action is still classified and checked one at a time; a write is blocked the same way.
- The change mapping a model returns (imports, kept answers) lists fields as name/value pairs: Gemini's structured
  output leaves a free-form object empty, so every proposed record came back with no fields.
- A browse step leaves a field empty and says so when the page doesn't show it, instead of searching other pages.
- `bta browse <site> "<goal>" [--approach …] [--field …] [--show]` runs one hand-written browse subtask the way a
  planned one runs (the same validation, task text, guards, read-only mode and report), with no planner call. It's a
  development tool like `bta tool`: for trying a goal and approach on a real site before teaching the planner.
- UK-3.3: an email address isn't a site. The safety check strips addresses before looking for hosts, so a contact's
  email domain doesn't get the record ignored.
- BK-2.1a: the planner index shows link fields (the linked record's name, already in the index) and, as `has`, the
  names of a record's fields that have a value, never the values. The planner follows a place to its owner and uses
  `{{record:…}}` for a stored value instead of asking for it.
- BK-1.5a: the planner never asks for a government ID number, a bank or card number, or a date of birth; a form field
  for one is left blank for a person (pdf `leave_blank`).

## General platform copy (2026-11-05)
- The platform without this customer lives in `~/Development/browser-task-agent`, made from `6e6bc61` with fresh
  history: a neutral `general` industry pack, the sandbox sites only, neutral docs and evals. This repo keeps the
  property pack, the real site profiles and the customer's data. Neither repo pulls from the other; a platform fix
  is ported by hand.

## Answers kept as knowledge (2026-11-09)
- BK-6.5 / BK-3.4: when a drafted change has a bad value for one field (not an option, not a number, no such record
  or field), that field is left out and reported, and the rest of the change is kept. Before, the whole change was
  dropped, so one mis-spelled choice lost every other fact in a round's answers.
- The models that map answers and imported rows to changes see each choice field's options, as the planner does.
- PDF-1.2a: the planner leaves a form field blank only for an ID number, a signature or a signing date, or when the
  field doesn't apply. A field it has no value for is asked for (a run left 14 fields blank for want of values).
- Splitting a value into a form's parts (street, city, state, zip) is the planner's job, from the value itself, so the
  property pack (v7) makes addresses planner-visible instead of storing them in parts. The state is the zip code's.
- Driver's license numbers stay out of prompts and storage (BK-1.5a). The way to get them onto a form without the
  agent seeing them is a DocuSign text tab the signer fills in (see the DS-1.3 todo in notes/todo.md).
- BK-1.2b: a `facts` field type (named facts, merged by name) instead of a free-text notes field, so keeping one
  answer never rewrites or loses another and the planner sees each fact by name. Property has one (pack v7, planner
  visible); other collections can add it when a form needs it. Property `type` is planner-visible too.

## Prompts as files (2026-11-09)
- Every model prompt moved from Python strings to `bta/prompts/<name>.md`, one per prompt, with a README listing
  each one's model slot, caller and requirements. `bta.prompts.load(name, **values)` fills `$placeholders`
  (`string.Template`, since prompts hold JSON braces and `{{record:…}}`). The move was checked to load byte-for-byte
  the same text; a test fails if a prompt constant reappears in the code.
- They stay in `bta/`, not `config/`: they're platform behavior, the same for every customer and pack. Customer and
  industry detail reaches a model only in the user message.
- Moving them exposed property-management examples in four prompts (property, unit, lease, tenant). They now use the
  general platform copy's neutral wording.

## Planning in stages; evals in three layers (2026-11-10, specified, not built)
- The planner prompt (99 lines) does five jobs in one call: questions, record resolution, breakdown, each kind's
  details, and safety tags. Every new rule for one kind or service (the PDF address and leave_blank rules) landed in
  the prompt every task reads. TE-2.12 splits it: an outline step, code validation, one detailer per subtask in
  parallel, then code merges their missing values into one question round (TE-2.12b), still before anything is
  touched. Code derives action types, irreversible actions and the question cap (TE-2.12a).
- Patterns, not a framework. This is Anthropic's prompt chaining and orchestrator-workers, and Google ADK's
  SequentialAgent then ParallelAgent. ADK itself would replace `llm.structured`, the meter, guardrails and the event
  log for a shape that's three functions in `planner.py`, and the repo keeps dependencies minimal.
- Detailers are split by subtask kind (four prompts), not per service. A service adds its own rules through its
  profile in `config/services/` (as `pdf.yaml` already does), so a new service needs no new prompt.
- Costs accepted: 1 + N model calls per plan instead of 1 (cheap on flash, run in parallel); a detailer sees less
  than the single planner did, so its input must carry the subtask, its records' "has" and the operation's schema.
- Evals come first (EV-7): the set was last run on 2026-10-31 despite many prompt changes since (EV-4), which is how
  the Royal Oak fill problems reached a live run. A fresh baseline and stage evals for today's planner go in before
  the split, so the split is measured against them. Workflow evals live with the industry pack (EV-7a), keeping
  `evals/cases.yaml` neutral. Whether failures block a merge is OQ-18.

## Labeling rows: bookkeeping categories (2026-11-10, specified, not built)
- First workflow: give each Stessa transaction a property and a Stessa category. Stessa has no public API, so it's
  browser work. Its CSV upload only adds transactions (no id column), and the customer's transactions arrive by bank
  feed, so uploading categorized rows would duplicate them. Reading is a CSV download (it holds the category and
  property of categorized rows, so it doubles as history); writing is Stessa's bulk edit, one edit per group of rows
  getting the same values (TE-4.8), so writes scale with groups, not rows.
- A local `classify` service, not a new subtask kind: the planner already plans tool subtasks, and the service's
  rules live in its profile, not the planner prompt (TE-2.12). It's industry-neutral ("give each row one of these
  values"); the pack and business knowledge supply the label sets and rules.
- Stages, cheapest first, as production categorizers do: label rules and record matches in code, then history in
  code (same key value, same label, 3+ times and 90%+), then the model in batches for what's left. Values from the
  model are always reviewed. No numeric confidence: the stage that gave a value decides whether it's reviewed.
- Uncertain rows don't fit TE-2.3a's 5 questions before anything is touched: they show up only after reading, and
  there can be dozens. So the run ends with a review list (TE-2.13) and an approval starts a follow-up run. This
  keeps "no approvals during a run". Questions are per row in the list, with the suggested value pre-filled.
- A limited employee learns once and earns trust: the setup run turns history into proposed label rules (CL-1.4),
  corrections become rule drafts (BK-5.8), and a rule approved N times in a row without correction may write without
  review (GA-1.12, off by default). The bar is lower than for payments because a category can be changed back, but
  it's the customer's tax data, so every such write is in the report and the manager can turn it off.
- Mortgage payments are one category ("Mortgage & Payments"), not split into principal and interest: no calculate
  step in this workflow.

## Stessa, first steps: downloads and CSV (2026-11-10)
- Reading Stessa's list through the browser hit the 600k token ceiling on page 3 of the Uncategorized filter (run
  `2e3923988b0e`, ~200k tokens a page). Reading goes through its Export CSV instead: FS-1.5 is built for PDFs and CSV
  files (a browse step's downloads go to the file store by code, the step's output gives the name in "file"), and
  the local `csv` service reads them (`read_rows`, CSV-1.1). The browser agent never opens a downloaded file.
- CSV-1.2's masking of account and card numbers is relaxed for now, at the product owner's call: transaction
  descriptions (payment references, card endings) reach run logs and the model as they are. It stays a todo with
  the existing run-log masking item, and is required before any customer use.
- Personal transactions (from linked personal cards) don't belong to any property and are removed in Stessa, not
  categorized. Removing is a `delete` (Trash), forbidden by default (GA-1.3), so milestone 8h needs it allowed on
  Stessa for that control only (changes_need_markers), and only for rows the manager approved as personal.

## Labeling rows, built (2026-11-10)
- `classify_rows` labels the rows of a stored CSV file and outputs every row with its values, each value's source
  and a reason. It reads the file itself instead of taking rows as arguments, so a whole export goes through one
  call (a tool's arguments hold one row's values, and GA-2.2's batch limit is for rows that each do something).
- Allowed values come from a stored file's column (the site's own names, from its export), record names, or values
  written out. Labels are written back to the site, so they must be the site's names, not our record names.
- History matches on key text without digits and symbols: a payee keeps its name while its reference number changes.
- The model stage runs from the orchestrator on the run's token meter: the one model in a tool's path (TL-1.3).
  The model sees the label sets, up to 150 history examples (key text and labels only) and the rows' chosen
  columns; it answers "unsure" rather than guess, and code drops anything not in the allowed set.
- Consistent history comes back as proposed label rules, drafted with the run's proposals as one import (BK-3.4).
- The model's history examples are picked per batch by similarity to its rows (shared words in the key text), and
  carry the same columns the model sees (an amount): with the most common 150 examples, property was left for
  review on 75 of 150 backtest rows; with similar examples and amounts, on 62, with 6 wrong either way.

## Saving a change to an existing record is an edit (GA-1.2)
GA-1.2 names edit and submit without drawing the line. Simplest reading: changing and saving something that already
exists (a transaction's labels) is `edit`; creating something new (a bill, a record, a form entry) is `submit`. The
planner prompt says so; before, it planned a Save as `submit`, which a role allowing only edits rejects. Site
markers already classified "save" as edit.

## Agent edits on existing records (TE-4.9) instead of a site's bulk edit
Stessa edits transactions in place in its list: no form, no Save button, custom dropdowns, so map-then-fill found
nothing to fill. Writing through Stessa's bulk edit dialog would work there but is one site's shape; bookkeeping
sites differ (in place, dialogs, forms). So the general path: the form is used when it has a field for every value
to set, and otherwise the form subtask's agent makes the edit between code checks (the record before, the values
after, edits only). This is the existing-record case of TE-4.6, made P0 for 8h; new records stay P1. A bulk edit is
a speed-up a site learns (SP-1.7, P1), reviewed before use, since it loosens what the agent may click.
Simplest readings: "values to set" are the row's fields other than `locate_by`; read-back checks each value appears
on the page as shown (closed dropdowns don't show their options), and the record check runs again after. On a list
page another row may show the same value, so the verifier's check of this row (TE-6.2) is the second line.

## Clicking a text field focuses it (GA-3.2)
A text field's text is its value. Stessa's description cell (an in-place text box) read "Online Payment ...", which
matched the "pay" marker. Clicking a text box, text input or textarea is a read; typing into it is still an edit.
In an agent edit, clicking one of the values to set ("Mortgage Payment" in a dropdown) is choosing it: an edit.

## The conversation layer by email first (8e-a)
SMS needs a paid provider (procurement) and carrier registration, so milestone 8e is split: email now (8e-a), texts
later (8e-b). The agent's own Gmail (its connected Google account) is the mailbox. Simplest readings:
- Members' email addresses live in SQLite (`member_channels`), set with `bta conversation member`, not in
  `config/users.yaml`: they're people's contact details, not repo config. Email is their preferred channel once set.
- One process: `bta conversation listen` polls (default every 20 s), handles each message in turn and runs its task
  to the end before the next. No webhook (Gmail push needs a public address).
- CV-1.9: a reply counts as an answer only in the thread of an open question round; anything else is a new task.
  Several questions take numbered answers; the count must match, or a short reply says what's expected.
- CV-1.5: notifications are emailed by the same loop, in the task's thread when the task came by email; notices from
  before a member chose email stay in-app (no backlog is mailed).
- The report email carries the planner's summary (CV-1.8), what was done, drafts waiting to be sent, and files.

## Status questions (CV-1.8)
"Where are we with ..." is answered by the planner from what it can see (planner-visible record fields), in a
`summary` on the plan, shown in the report. A plan with a summary may have no steps. When nothing covers the
question, the planner asks; the manager's answers are kept as records (BK-6.5, applied under BK-5.3), so the agent
learns the facts through its own questions, never from the build chat.

## Gmail drafts (GM-1)
The agent's emails are drafts in its own mailbox (`gmail.compose`); there is no send operation. A draft is a
write: read back, never created twice (same subject and recipients). Attachments are PDFs from the file store.

## Review before writing: the same run waits (TE-2.13)
TE-2.13 says approving "starts a follow-up run of the remaining subtasks". Simplest reading: the run itself waits
(status `waiting_for_review`, like waiting for answers), and approving resumes it: the reviewed step's output is
replaced by the approved rows, completed steps aren't repeated, and the review is recorded on the run (table
`reviews`). One report covers suggesting and writing. The CLI is the review screen for now: `bta review export`
writes a CSV with an `approve` column (ticked when every label has a source), the manager edits values or ticks in
any spreadsheet, and `bta review approve <run> <file>` takes the ticked rows with their corrections. Rows can't be
added or removed in the file. Corrections becoming label rule drafts (BK-5.8) and earned autonomy (GA-1.12) come
later.

## Moving transactions to Stessa's Trash (TE-4.10)
The user asked for personal transactions (most Amazon purchases) to be removed. A removal is `delete`, forbidden by
default (GA-1.3). Site permissions can only narrow a role, so the role allows delete and every other site forbids
it explicitly; Stessa's profile limits changes to its named controls (GA-3.3a), and its row trash icon is named by
its icon ("DeleteIcon" -> delete), which matches the profile's delete marker. Stessa's Trash can be restored from its
Trash tab. Simplest reading of TE-6.2 for a removal: code checks the record is gone once the agent is done (a
removal may be an icon and a confirmation), then the verifier. A form's final button must also be an action type
the step planned (a "Delete" submit button on an edit step stops).

## Learning from history doesn't depend on the planner or on how a run ends (CL-1.4, BK-3.4)
Two Stessa runs learned nothing they could keep. One plan left out classify's `rules` argument, so history's
consistent labels were never proposed. The other proposed 105 label rules, but proposals were only drafted at the
end of a run's normal path, and that run was closed by hand after a re-plan made a duplicate step, so they sat
undrafted on the run. Now:
- The industry pack names its label rule collection (`label_rules`). A classify step without `rules` gets it, if
  the role reads it: existing rules always apply, and history's rules are always proposed.
- A run's proposals are drafted in its finish step, for every outcome (completed or stopped). They stay on the run
  until the draft succeeds, so a failed draft can be tried again. A stopped run that's retried doesn't redraft:
  completed steps don't run again.
- The 105 rules from run `2dcd031638cd` were drafted by the same code as change set `2c32cb2faac3`. Backtest on
  the 3,413 transactions already labeled in Stessa (in sample, so optimistic): 2,081 labels agree, 27 disagree, 7
  rows where two rules conflict (left for review); 12 rules are involved in a disagreement.
- Not done, by the product owner's call: matching an amount. A fixed amount breaks the first time a bill changes.
  Next ideas are rules on more than one column (the account) and recent amounts as a hint when a payee splits.

## Texting contractors, written but not sent (SM-1.6, SM-1.7)
The product owner wants maintenance requests texted to contractors (no follow-up). There's no SMS provider yet
(procurement and carrier registration, OQ-8), so the first step is the text the agent would send, shown in the
report. Simplest reading:
- A local `texts` service with one operation, `draft_text` (`create_draft`). No provider interface yet: when one is
  procured, sending becomes its own operation and the `send` action type, behind SM-1.4's interface.
- Recipients are a narrow answer to OQ-15 for texts only: the role's `text_recipients` (contacts whose roles include
  contractor, matched on trades). The plan asks for a trade or a name; code picks one person and their number, so a
  number never reaches a plan or a prompt. Tenants and anyone else are refused by code. Emails and texts to tenants
  stay P1.
- Contacts' roles and trades are planner-visible (pack v11): without them a plan asked for "heating" when the
  contractor's trade is "HVAC" (eval M2). Phone numbers stay hidden.
- A classify label's allowed values can be a field's values across records (`records:contact.trades`), for sorting
  many requests by trade before texting.
- Not decided yet: who's texted when two contractors share a trade (today the step stops and says so), and
  emergencies (no heat, a leak). A playbook can say both once the product owner decides.

## Clickable cards, back links and details a record doesn't have (GA-3.2, GA-3.3, TE-5.2)
Found on live Apartments.com maintenance runs (2026-11-18):
- A list of records where each item is a wordless <button> (named only by an icon) can't be judged by its label.
  A site profile can name such buttons by class (`button_class`, like `link_class` for script links); an action
  word on one still blocks it. Pausing to ask the manager about an unknown control stays a [spec] to-do.
- "Back to ...", "Go back" and "Return to ..." are navigation in the general classifier, even as a script link.
- A required output field a record simply doesn't have (a single-family home's unit) failed every row and retried
  the whole browse (600k tokens). The browser agent now writes "none" when the page shows there's none, and leaves
  a field empty only when it couldn't find it; the verifier still checks the rows against the page.


## Lists the manager has go in by upload, and the knowledge agent reads them (FS-1.1, BK-5)
A manager's own list (contractors, say) is a file they have, not something to retype. On Knowledge › Business they
add it with a few words of what it is ("Add my contractors"); managers and admins only, PDF and CSV (FS-1.4). The file
goes to the store and a knowledge agent run starts with those words and the file's name. Its knowledge, so it lives
under Knowledge, not on the Files screen. The knowledge keeper's role may now read CSV files (read only, like sheets and PDFs); the agent maps the
file's own column names to the schema and drafts a change set the manager reviews. The CLI import (BK-1.3) stays
for exact, already-shaped files. A contact gains a service area and notes (pack v12), since a contractor list
carries where each one works.

## Reviewing a change set item by item (BK-5.3a)
A run that reads a list drafts one change set for all of it (105 label rules from one history file), and the only
choices were apply all or reject all. Now the change set has a review page: every item can be unticked, and text,
number, choice and named-fact values corrected in place, then the ticked items are applied. Corrections go through
the same checks as a drafted change; links and formulas are left out and drafted again instead of edited, since
editing them needs the same name matching and testing the knowledge agent does. Left-out items stay on the change
set, marked, so its history shows what was decided; undo restores only what was applied. Corrected label rules
don't become new rule drafts the way corrected review rows do (BK-5.8): the correction is the rule.
Correcting field by field is too much for a long list (2026-11-18), so each item also takes feedback in plain words.
Those items are held back and sent to the knowledge agent in one run (the drafted values plus the feedback, from
`bta/prompts/change_feedback.md`); it drafts what the feedback still calls for, and the manager reviews that as a new
change set. The run is submitted before anything is applied, so a rejected prompt or a busy agent changes nothing.

## A maintenance agent, and picking the trade from a request's own words (GA-1.6, SM-1.7)
- Maintenance coordination runs as its own agent (maintenance-1, role "maintenance"): it reads the rent portal's
  requests and writes texts to contractors, and nothing else, so a mistake there can't reach bills or sheets. It's
  config only; the build's two-agent minimum (GA-1.6) is a floor, and the data model already carries more. It has its
  own browser profile, and uses the task agent's Apartments.com login (`logins_from`, CR-1.1b): a business has one
  rent portal login and shouldn't enter or rotate it per agent. The role, not the login, limits it to reading.
- A live run (4c37a6c9cdfa) asked Apartments.com for a "category" it doesn't show, and stopped. The text step now
  takes the request's own words in "to": code matches a name or trade first, and otherwise the classifier model picks
  one of the list's trades (only those; unsure stops with the list). The text service's notes tell the planner to
  pass the description, and to have the read step describe a request's photos, rather than ask a site for a category.
- Photos are described by the browser agent while it reads the request (it sees the page), not by a separate image
  step: the file store holds only PDF and CSV (FS-1.4).

## Sending texts through Twilio, to a test number first (SM-1.8)
- The product owner chose Twilio for testing (2026-11-18), ahead of procurement and carrier registration (OQ-8 stays
  open for real recipients). Its keys are loaded from a file the owner keeps, by `bta connect twilio --env-file`,
  straight into the secrets store; nothing prints them.
- Until `--live` is chosen, the connection holds a test number and every text goes there, marked "[Test: for
  <name>]". Testing reaches no contractor, and switching is one command.
- The planner is now offered only the operations an agent can use now: its role allows the action type on that
  service, and any connection the operation needs is there. Before this, the task agent (which can't send) was
  offered send_text, chose it, and failed validation; without a connection a task now gets the written text.

## Models from a fresh clone (NF-7, hand-over)
- `models.provider` is `vertex-gemini` (a GCP project with application-default credentials) or `gemini-api` (a key
  in `GEMINI_API_KEY`). Someone outside our GCP project can run the agent from a clone with an API key. The key
  comes only from the environment, never config (CR-2.1). Same models either way, so evals stay comparable.

## Deploying with Terraform (single process, hand-over)
- One Compute Engine VM, as the build instructions require (single service and process, SQLite, local disk). The
  UI stays on 127.0.0.1; people reach it through an IAP SSH tunnel, so nothing is public and no app login is exposed.
- The code goes to the VM as an archive of HEAD in a private bucket, so the VM needs no GitHub credentials.
- Data sits on its own disk that survives a VM replacement; `terraform destroy` deletes it too.
- A Gemini key, if used, is read from Secret Manager at boot; Terraform only grants access, so the key never enters
  state (CR-2.1).

## Exporting and importing knowledge and files (BK-8)
- One zip: a manifest (format, pack and version, counts) and a JSON file per table, plus the stored files. Every
  version is included, so history and undo survive the move. Logins and secrets stay out: they're set up again on the
  new install (CR-1.4). Admin only, on the Admin screen and with `bta export` / `bta import`.
- Import only into an empty install (restore or move), never a merge: merging two histories means deciding whose
  version wins per record, which is the knowledge agent's job through change sets, not an import's.
- An export from an older pack version imports into a newer pack; a newer one is refused until the install is updated.
- The first real export found a run's output PDF changed on disk after it was stored (likely saved by a viewer). The
  export carries such a file as it is now, with a fresh checksum for the trip, and names it, rather than failing.

## Inviting people and signing in with Google (NF-1a to NF-1c, OQ-14)
- The product owner decided (2026-11-21): admins only invite; Google sign-in for all roles; agent managers stay in
  config. People in `config/users.yaml` stay as they are (local development, the first admin); invited people live in
  the database and join them at sign-in.
- The admin copies the invite link and sends it: the app doesn't send email (P1), and sending from the agent's Gmail
  would mix the agent's identity with account administration.
- Google sign-in matches the verified email, then links the Google account (its `sub`), so a later change of email
  at Google doesn't lock the person out. An invite accepted with Google must be for the same email.
- Sessions name a user, so deactivating ends them at once without a session table.


## Customers, agents and the agent's mailbox (NF-1, CH-1.1, CA-1.3, OQ-14) — DRAFT, post-pilot, not yet built
- Proposed 2026-11-26 in chat, pending the product owner's review. Nothing in the code follows it yet.
- Decided 2026-11-28 (product owner): a customer who pays is the admin of their own account by default. Each customer
  gets their own VM (the existing `infra/` Terraform, one process, SQLite), so customers stay apart and there is no
  multi-customer model inside one process. The "post-pilot" shape below (one shared deployment) is not the plan.
- Sign-up for now, no payment (2026-11-28): the first person to sign up on a fresh install is its admin, with no invite
  (NF-1d). Sign-up then closes, and everyone else is invited by an admin (NF-1a). It is "first wins", not open to all:
  open sign-up on a customer's own VM would make every visitor an admin of that business. Payment comes later; when
  it does, it decides who may reach the sign-up page, not who becomes admin. No payment provider is chosen (it would
  need a procurement ticket).
- The install is the business: there is no separate business-name record yet.
- The agents' address is issued by the platform, not brought by the customer (2026-11-28, supersedes the "invited
  mailbox owner" idea above): the business gets one at sign-up, so no second person has to own or connect a mailbox.
  It receives verification codes. It is the agents' identity (CH-1.1), never a member's: Robin acts as itself and never
  as a member. If Robin sends, mail goes out as Robin ("Robin for <member>") with the member as Reply-To.
- Sending stays draft-only for now (GM-1.1). It opens later as a spec change with its own requirement IDs, behind a
  recipient allowlist like the texts service's, approval by a person at first, per-run and per-day caps, and an audit
  log without message content.
- Mailbox cost (Google list prices, 2026-11-28): a Workspace Business Starter seat is $7 a user a month on a one-year
  commitment ($8.40 month to month); up to 30 aliases per user are free. Pilot: one seat per customer, made by hand,
  reusing the Gmail backend; it is 6-8% of a customer's VM and model cost. At hundreds of customers, move to an inbound
  email service (about $0.10 per 1,000 messages) behind the same channel interface (CH-2.4); that needs a procurement
  ticket and SPF, DKIM and DMARC if Robin sends. Pooling customers as aliases on one seat is cheaper but shares an
  inbox, so it is not the plan. To check: Workspace's "Gmail only" licence price, daily send limits, and whether an
  internal Workspace app avoids Google's verification (unverified).
- Provisioning a VM per customer automatically (Terraform per customer, its address and HTTPS, handing the link to the
  payer) is not built.
- Robin is the platform. A customer who signs up becomes its admin and gets all the agents (today: the general,
  knowledge and maintenance agents), each with its role from config. Agents are never chosen per customer.
- No manager. Reports, questions (TE-2.3a), stop and login-failure notices, and knowledge change sets (BK-5) go to the
  customer's admins. This replaces `Agent.manager_id`; with several admins, each sees them all.
- The agents' mailbox is a second person: the admin invites an email address that is not their own (CH-1.1: the
  sign-up email is not the agent's identity). Whoever owns that mailbox accepts, signs in with Google, and approves
  the Gmail scopes (CA-1.2). One connection per customer (CA-1.3) serves every agent, as `logins_from` already shares
  site logins between agents.
- That address is the agents' mailbox only: it is not an app user, can't sign in or submit tasks, and is never
  treated as a member's registered address (CV-1.2), so an agent can't email itself a task.
- A non-Google mailbox uses the IMAP backend (CH-2.4) with an app password, set up by the same invite.
- Open: customer sign-up and many customers are still P1 (interface); this needs the multi-customer data model first
  (agents provisioned per customer, `customer_id` on every record). Google verification and the yearly Gmail
  assessment (OQ-10) gate any public use.

## Sites an admin adds in the UI (SP-1.9; first written as SP-1.7, which doc 04 uses for learning from runs)
- Decided 2026-11-29 (product owner): admins add, edit and remove sites on the Sites page. They live in the database
  (`custom_sites`), not in config/sites, so each install keeps its own. Sites in config stay as they are and can't be
  changed there yet.
- Terms review (SP-1.2) is skipped for now: an added site is marked approved with a note saying its terms weren't
  reviewed. Revisit before any customer use.
- An added site is read-only for the agent: sign-in uses the agent mode (LG-1.1a, no selectors to write), every change
  needs a site marker and none are defined (GA-3.3a), and the role forbids every changing action there. Only a role
  with `custom_sites: true` gets them (the general agent).
- The form is the only place a site's domains are set, and the domain guardrail (GA-3.1) covers subdomains, so it
  refuses what would widen the agent's reach: local and private addresses (the VM's own services), a domain that is too
  broad (`com`, `co.uk`), wildcards, and addresses with embedded passwords. Names aren't resolved, so a public name
  that points at a private address isn't caught; that needs a check at visit time.
- Every edit is a new version with a new hash (SP-1.3). Removing a site also removes its stored logins, and is
  refused while a queued, running or waiting task uses it.

## A discovery agent for everything that only reads — DRAFT, superseded by "One architecture: discover, then write" (2026-12-02)

**Problem.** Reading is split into special cases that each fail differently: onboarding imports (one browse subtask that
re-reads pages until a budget stops it), the investigate step (sheets only), and the planner, which asks the user for
facts a site or a sheet already shows (memo format, due dates, lease terms). Facts found in one run aren't remembered
for the next unless someone saves them by hand.

**Decision (proposed).** Two modes, split by whether anything can change:

1. **Discovery agent (read-only, reasons freely).** One agent loop that keeps going until it has what it was asked
   for, or until it has to ask. Its tools:
   - `browse_read(site, goal)`: a read-only Browser Use run on one allowed site (GA-3.5a). The text it returns is
     untrusted data (GA-3.4).
   - `read_service(service.operation, args)`: read operations only (TE-2.16, TL-1.9).
   - `read_file(name)` and `lookup(collection | knowledge, query)`: the file store, business records and user knowledge.
   - `note(text)`: scratch notes that replace re-reading. Older reads are trimmed from context, and only the notes
     carry forward.
   - `propose(collection, fields, source)`: stored immediately as a proposed change (BK-6.2b), so a stop keeps it.
     Nothing is saved to knowledge until a person approves it (BK-5).
   - `ask(question)`: a last resort, only when nothing it can read settles the question. The answer is also proposed
     as knowledge (BK-6.5).
   - Limits: steps, tokens and time per run (config), sites and services limited to the role, and no write tool at
     all. Page text can't make it act, because it has nothing to act with.

   It replaces the onboarding imports (started on connect, with one confirmation), the investigate step, and the
   planner's "look before asking" fallback. The onboarding checklist and the pack's field hints (BK-6.2a) tell it
   what to look for.
2. **Actor pipeline (unchanged).** Anything that changes a site, a file or an account still follows a plan built from
   approved knowledge and what discovery found. The plan is shown as the brief (TE-1.5), validated, run step by step
   under guardrails, with calculations done in code (TE-2.7), and verified.

**The rule.** Anything that only reads can reason freely; anything that changes something follows a plan the user
approved. This is also the prompt-injection defence: the agent that reads untrusted text never holds a write tool.

**Costs and risks.** A loop resends its transcript, so trimming older reads and carrying notes forward is required.
Without it, a 12-property onboarding costs several times the pipeline. A stronger model helps long loops: from
2026-11-30, planner and executor use `gemini-3.1-pro-preview` as a trial, with no EV-4 eval comparison yet.

**Build order.** (1) `propose` and `note` as tools, reusing BK-6.2b. (2) The loop, generalizing `_investigate` to
take `browse_read`. (3) Onboarding runs through it, one step per checklist collection. (4) The planner hands its
missing facts to discovery before asking. (5) Eval cases: onboarding of the sandbox portal, a convention learned
from past entries, and an injected instruction in a page that must not cause a write.

## Reading like a person: exports, searching, "not here" (TE-3.6c, TE-6.1a, FS-1.5a) — 2026-12-01

A live onboarding run spent about 2M tokens trying to learn how utility charges are posted. It visited all 17 leases
one by one, failed every lease that had no utility charges, and downloaded the same per-lease export 9 times. Code
had already moved each download into the file store, so the browser agent never managed to read one. The causes
were in the engine's structure, not the site, so the changes are structural:

1. **Downloads are read by code (FS-1.5a), built.** A read-only step that downloads a file ends with the file as its
   result. The agent is told not to open it, and a later step reads it with the csv or pdf service. The planner
   prefers one export of everything, filtered in code, to clicking through pages.
2. **Steps end when their objective is met (TE-3.6c), built.** A read-only per-item step can be a search that stops
   at the first item that gives rows. It's used for "one example of how X is written", not "a fact about every item".
3. **Knowledge orders the search, built (in the planner prompt).** A search's input is ordered so the likeliest items
   come first, from what knowledge says (for example, the properties a procedure names).
4. **"Not here" is a result (TE-6.1a), built.** A read-only step that finds none of what it looks for passes when
   the page shows there's none. Only a reading that looks wrong is retried.
5. **A notebook for the whole run, not built yet.** What earlier items showed ("this export is one lease per file")
   would be read by later steps before they act. This is the discovery agent's `note` tool (see the discovery-agent
   draft above).

Onboarding no longer reads charge formats (pack v18). The first task that posts a bill searches for one example and
proposes it as a charge format for the manager's review. If no example exists, it asks once, with a suggested
default.

## Industry defaults the user states go in the pack glossary (2026-12-02)
The build rules keep chat-derived facts out of what agents read. The user decided that a generic industry default
they state ("a bill no split rule covers is charged in full to its unit") is industry knowledge and belongs in the
industry pack's glossary, like the existing "vacant" entry. Customer facts (which utilities a property bills back,
its split) still come only through a run's questions and reviewed records.

## One architecture: discover, then write (TE-2.16 to TE-2.16e, TE-2.3a, TE-2.3d, BK-6.4) — 2026-12-02, core built the same day

**Why.** The utility-bill task ("for our properties, get the outstanding bills and add them to the portal; stop
before adding so I can review") never started. In six attempts the planner kept asking: which properties, which
accounts, which provider serves each property, the memo, the due date, each lease's utility arrangement. Each fix
removed one question and the next re-plan found another. The cause was structural: planner-then-execute needs a
complete plan before it may read anything (TE-2.3a said questions come before anything is touched), but this task's
steps depend on what is found. Agent frameworks handle this with a loop that decides each step from what it has
seen (ReAct; Claude Code's to-do list; LangGraph's plan-and-execute with re-planning and its interrupts for a
person; work queues where one blocked item doesn't hold the rest).

**Decision.** This reconciles the discovery-agent draft above with that loop:
1. **Discover is a subtask kind, not a separate agent** (TE-2.16). It generalizes `investigate` to read sites as
   well. It runs inside a normal run under the same role, guardrails, budgets, checkpoints and report, so nothing
   new is needed for permissions, audit or the UI.
2. **It stages writes but never makes them** (TE-2.16b). The draft gave the reader no write path. The loop proposal
   had it "stage" writes. They agree: a staged row is data for the review list (TE-2.13), and the fixed write
   pipeline writes only approved rows. The rule from the draft stands: the agent that reads untrusted text never
   holds a write tool.
3. **Questions move to where they arise** (TE-2.3a changed, TE-2.16c). Reading changes nothing, so a question can
   wait until the agent has found what it's about. It's tied to the items it blocks, and the other items go on.
4. **The notebook** (TE-2.16a) is the run's memory. It is the "run notebook" from "Reading like a person" (item 5)
   and the draft's `note` tool. Durable knowledge keeps its existing tiers: reviewed (business records, user
   knowledge, site profiles) and observed without review (site map SP-1.8; observations BK-7, still unbuilt). No new
   store is added.
5. **The planner gets smaller.** It decides the path (TE-2.16d), plans the write steps and asks only decisions it
   can't start without. Rules about finding things out leave planner.md for the controller's prompt: TE-2.3d,
   reading conventions from earlier entries, ordering a search from knowledge. That is also what 8g (planning in
   stages) needs, so 8i comes first.

**What happens to what's built.**
| Built | Becomes |
|---|---|
| `investigate` (TE-2.16, sheets and files) | The discover controller, with site reads added |
| The question check and find-out re-plan (TE-2.3d, built 2026-12-02) | Kept: the check decides what goes to discover. The re-plan becomes "plan a discover step for these" |
| Onboarding imports as list-then-items browse steps (BK-6.2b, c, e, f) | Discover steps. Proposing as it reads, skipping what can't be read and keeping incomplete records carry over as controller behaviour |
| `until_found` searches (TE-3.6c) | Kept for pipeline browse steps. In discover, the controller stops itself when it has its example |
| Review before writing (TE-2.13) | Unchanged: the discover step's staged rows are its review list |
| Planner prompt rules added 2026-12-01/02 (TE-2.3d paragraph, convention reads, find-out wording) | Moved to the controller's prompt when 8i is built |
| BK-6.4 "missing checklist fact means ask" | Settled by playbooks and defaults; otherwise read, and asked only when reached |

**Costs and risks.** A loop resends its context each turn. Trimming older reads to the notebook is required (TE-2.16a),
and each site read is still one Browser Use run at about 15 to 20k tokens per step. The controller needs a strong
model (the planner slot). Its turn ceiling and the run's token ceiling bound it, and a stop keeps everything noted,
proposed and staged.

**Open.** Whether the brief (TE-1.5) should show the path it expects (discover, then the writes) so the requester
sees that nothing is written before review. The simplest reading is yes, as one line in "Changes".

**Built (2026-12-02).**
- The discover step: `orchestrator._discover`, the `Turn` model and `discover.md`.
  - Each turn is one of read_site, read, calculate (several per turn), propose, stage, ask or finish.
  - The notebook, staged rows and turn log are checkpointed every turn.
  - `investigate` plans map to discover.
- Questions are scoped to a discover step: `questions.subtask_idx` gives each step its own rounds, and an answer resumes the step.
- Staged amounts must come from a read or a calculation; code refuses any other number (TE-2.7).
- Staged rows are always reviewed before a write. A review mark the planner puts on the write step moves, in code, to the step whose rows it takes.
- Only what's missing (TE-2.16e), added after the user pointed out that a bill already charged must not be charged again:
  - code gives the discover step the write's target site;
  - it reads what's already there for each item and stages only what's missing.
  - This covers TE-2.11's intent by reading the target instead of keeping a store of finished items.
- Evals: `tests/test_discover.py`, and the sandbox eval `D1-discover-stage-for-review` (passes).

**Not built yet.**
- Onboarding imports as discover steps. Today they run as ordinary prompts, so whether discover is used is up to the planner.
- Moving the find-out rules out of `planner.md`. The convention-reading rule there overlaps with `discover.md`.
- The other 8i exit evals: accounts found on a list and a public lookup; a question asked only about an item found; an injected page line causing no staged row.
- A verifier pass on discover reads. It's skipped: the controller judges each read, and a person reviews anything staged.
- The spec's "lookup" and "note" actions are folded in: records and knowledge are in the controller's context, and notes are a field on every turn.

## The task brief, the site map, the question check, and model settings (recorded 2026-12-02)
- **The brief (TE-1.5, TE-1.5a).** It sees the same view of sites as the planner: notes, stored logins and the site
  map (`planner.known_sites`), plus the glossary, user knowledge and the business index. It states goals, not routes.
  When the requester wants to check changes first, it keeps the change as a write that waits for review (TE-2.13),
  rather than turning it into "nothing changes".
- **The site map (SP-1.8, SP-1.8a).** Code records menus, pages, how each was reached and what was read there, on
  every run, with no review. It informs choices and never changes a guardrail.
- **The question check (TE-2.3d).**
  - A focused model call asks of each question the planner would ask: could an available source show it?
  - Those that could go to a discover step instead of the requester.
  - It exists because the planner judged this poorly while writing a whole plan: six live attempts each asked something different.
- **Models.**
  - Planner: `gemini-3.1-pro-preview` with high thinking, from 2026-11-30, as a trial. No EV-4 eval-set comparison yet.
  - Executor: back on `gemini-3.5-flash`, after Pro's quota errors.
  - A model call not answered in `model_call_seconds` (300) is retried like a passing refusal (NF-3). A preview model once held a request open for 30 minutes.
- **Known test problem.** The full test suite's browser opened the real `data/browser/agent-1` profile while a live run used it. Keep live runs and the full suite apart until the test profile is isolated.

## Lessons from debugging the bills run (2026-12-02)
Each problem below was seen live on the utility-bill task. Each fix went into the platform, not into a prompt for this
one task.

| What happened | Real cause | Fix and status |
|---|---|---|
| Asked for things it could find (which properties, accounts, providers, memo) | The planner had to settle everything before reading. Rules in the prompt were ignored from one try to the next | Discover, then write (TE-2.16). A separate question check (TE-2.3d). Code drops a findable question even when the re-plan asks it again, and forces a plan. **Built** |
| "Stop before adding so I can review" became "nothing changes" | The brief turned a requested review into no write | The brief keeps the write; it waits for review (TE-2.13). A review mark on a write moves to its source in code. **Built** |
| Would have charged bills already charged | Nothing compared the bills with what the portal already has | The discover step gets the write's target and stages only what's missing (TE-2.16e). **Built** |
| Read the same sites in circles (BS&A twice, Apartments.com three times) and staged nothing | My design: only the latest read was in view, and site reads had no repeat check | Every read stays in view up to 40k characters; code refuses a repeat read (TE-2.16a). **Built, unit-tested**; the live McDougall rerun is next |
| A BS&A search took 17–21 browser steps (~270k tokens) | Each read starts at the home page; one action per model step | Start where the site map points; keep the session between reads; several checked actions per step on read-only steps. **Proposed** |
| A stop lost the read in progress, and bills lived only in prose notes | Nothing is saved from a read until its turn ends; no structured facts | Keep partial reads; save each read's facts as observations (BK-7), shown every turn and reused across runs. **Proposed** |
| Planning seemed to hang for 10+ minutes | A leftover Chromium held the agent's profile, and a model call had no timeout | Model calls time out after 300 s and retry (NF-3), **built**. Kill orphaned Chromium after stopping a script. The test suite must not use the real profile, **todo** |
| D2 eval: plan rejected (`until_found` on a step with no input rows) | The planner picked a fixed pipeline and misused a flag; nothing retries with the validator's errors | Re-plan once with the validator's errors. **Todo** (already listed) |

**Rules learned**
- **A guarantee goes in code; a prompt only guides judgment.** Each time a prompt rule was enough on one try and
  ignored on the next (findable questions, review placement, repeat reads), a code check fixed it for good.
- **Never trim what the agent just read to save tokens.** A read is a short report. Losing it costs a whole
  browser read, which is about 50 times more.
- **One source of truth per fact.** A fact read once should be saved as data (observation or record) and reused.
  Notes are for reasoning, not storage.
- **Test with one item before many.** The one-property run found the circling in about 1.7M tokens. The full
  portfolio would have spent several times that.

## One-property live runs (2026-12-02, afternoon)
Runs: McDougall `71698b1805f2` (review asked), 1959 Lawrence `ba3a3d1027be` and `e07af2619efc` (no review asked).
The repeat-read guard held: no run circled.

| What happened | Real cause | Fix and status |
|---|---|---|
| A review wait, then a discover step's questions, showed as "Browser problem" and restarted the browser; the questions were never stored, and the resumed step finished with 0 rows | The crash handler in `_execute_plan` caught every exception but `StopRun`; planned stops are exceptions too | It re-raises `WaitForReview`, `AskQuestions` and `BudgetExceeded`. **Built**; the review case is tested, the question case isn't yet (todo) |
| It downloaded the transaction history, then both reads of it were refused | The result said "read them with a file read", but the plan's allowed reads had no file operation | A file the step's own site read saved is always readable by its type's read (CSV `read_rows`, PDF `extract_text`), and the result names that exact read. Code tracks the saved names in the checkpointed state. **Built, tested** |
| It read the lease (and asked about it) to learn whether the whole bill is charged, though past charges showed it | The lease record lacks `utilities_arrangement`, and the prompt didn't say what the target's history proves | `discover.md`: the target's earlier entries of a kind show that the item gets that entry and how it's written; don't read an agreement or ask to confirm what they show. **Prompt (judgment)** |
| The 1959 charge came out $0 | The user's split procedure still had a 1959 allowance rule, no longer used | The user removed the section on the Knowledge page (v3). Knowledge changes go through the product, never from the build chat |
| DTE reads stopped every run | Guardrail false positives: a `pay` marker in a menu tab's class, `/profile` on opening a page, a `<select>` filter as `edit` | **Todo**: judge the action, not a substring |
| DWSD sign-in waited 10 s, then took 1.5–3 min; once it timed out and was reported as "unknown security challenge" | The signed-in marker missed a live session; agent-mode sign-in costs several model calls; a timeout maps to `unknown` | **Todo**: the marker, code-mode sign-in, an early end to the session check, a timeout reported as one |
| A dropped model connection stopped a run | NF-3 retries a timeout, not a dropped connection | **Todo** |
| A run can't skip review when asked to | By design: rows a discover step stages are always reviewed (TE-2.16b), and the run page has no review screen yet | Approved from the CLI for now; review on the run page and earned autonomy (GA-1.12) are **todo** |
| Nothing a run found was kept for the next one, so DTE and DWSD were read again | The discover step never proposed records; matching proposals from 12-01 wait unapproved | **Todo**: propose from reads in code, treat pending proposals as known, plan from a property's accounts |

**Rules learned**
- **A planned stop is not a crash.** Any exception the engine raises to pause a run (review, question, budget) must
  be named where crashes are caught; a catch-all swallowed two of them in one day.
- **A step can read what it fetched.** If code tells the agent to do something, code must allow it, by exact name.
- **The target's history is evidence.** Past entries of a kind show both the convention and that the arrangement
  allows them; reading the agreement again costs a read and invites a needless question.

## Browser steps kept in the run log (UO-1.2b, 2026-12-03)
Browser Use's own per-step history (thinking, evaluation of the last step, memory, next goal, plan, actions and
results, page, time) was dropped after each subtask; only its final answer was kept. Now the executor's step-end
hook saves each step to `agent_steps` as it ends, with tokens from the run's meter (Browser Use's step metadata
has none), and the step's screenshot. A stop mid-step still keeps that step (saved again in `finally`). Read-only
subtasks' scratch notes are kept as a `notes` event before their folder is removed. Scrubbed like events; purged
with the run (NF-2). Sign-in agent steps aren't kept (CR-2.3). Chosen over `save_conversation_path`, which would
store every page sent to the model.

## Agents share knowledge both ways; policy hooks; step agents (2026-12-04)
From a review of how Google ADK, Strands, Claude Code and OpenCode split work between smaller agents. The user's
decisions on the proposal: process the inbox daily; maximize what applies without review; one repo (robin-main is
the platform; `~/Development/browser-task-agent` is no longer kept in step); prototype, then run the full evals.
- **Pull (BK-9.2).** Every agent can look records up mid-step (`look_up` for the browser agent and the discover
  controller), limited to its role's collections. Plan-time pinning (BK-2.3) stays; what a run looked up is kept on
  the run with versions (`flags.lookups`) and listed in the report, so a run stays explainable.
- **Push (BK-9.1).** Every agent can note what it learned (`remember`), with evidence, into `knowledge_inbox`. A
  note never changes a record. One table, not a queue server: the build instructions want one process.
- **Processing (BK-9.3, BK-9.4).** Daily, inside `bta serve` (an hourly check; a day after the last pass), or on
  demand (`bta inbox process`, the Business knowledge page). Site notes go into the site map (not the profile YAML,
  which stays builder- and admin-reviewed). A model maps business notes to changes; code checks them (BK-5.2).
  "Maximize without review" is read as: a change that only adds (a new record, an empty field, a new named fact) is
  applied as the knowledge agent and can be undone; anything that replaces or retires what a record says, or
  touches a formula or an account number, waits for the manager, since a page could plant a "fact" (GA-3.4). This
  changes BK-5.3 for inbox notes only.
- **Policy hooks (GA-3.9).** One registry (`bta/safety/policy.py`) of checks every step agent's calls pass: service
  permission at call time (a tool step was only checked at validation before), collections, no secrets in notes,
  allowed sites, the sites a discover step reads, agents a role may consult, the run's controls; and the
  suspicious-instruction scan after reads. Stateful, step-specific guards stay with their step (page classification,
  the irreversible budget, loop detection, repeat-read refusal). Argument-shape checks stay in the validator.
- **Step agents.** The orchestrator kept planning, validation, pinning, checkpoints, questions, reviews, recovery and
  the report; each kind of step moved to `bta/engine/steps/` behind one interface (`run(StepTask)`, registry
  `STEP_AGENTS`). Shared helpers in `steps/common.py`, record proposals in `steps/proposals.py`.
- **Consulting (GA-1.12).** A role may list agents it consults (`consults` in `config/agent.yaml`, OpenCode's task
  permission). The consulted agent answers in one model call from the records its own role reads (its context stays
  its own; only the answer comes back) and has no tools, so it can't act or consult further. No role lists anyone
  yet: turning it on (e.g. the Maintenance role consulting the Ops Assistant about leases) is a role change for the
  user to decide.

## The run's memory; its own sources before asking (2026-12-05)
- Why: the knowledge inbox moved knowledge between runs only once a day, and steps passed rows only through the input
  link the planner set. A full eval run (2a0f42ba) showed the cost: a discover step asked for the bill amount the
  step before it had just read and verified, because the planner linked the steps only in words; and most failing
  cases stopped at planning on questions the platform's own records, files or login labels answer.
- The run's memory (BK-9.5) is a table written by code at each place a run learns something, not by the model
  choosing to note it. Every step agent gets a digest up front (capped by `run_memory_chars`; newest readings are cut
  first) and a `recall` action. The digest is data in the prompt; it never becomes a write's input, so review before
  writing (TE-2.16b) still gates every write. A discover step's staged numbers may come from it (they were read).
- Recall (BK-9.6) is plain word overlap, like lookups: no embeddings, no new dependency. Earlier runs are the same
  agent's only, within `run_memory_days` (30, as retention).
- The question check (TE-2.3e) runs once per planning and before each discover step's round. Its model call may only
  cite labelled facts; code drops any answer citing a label it wasn't given, so a made-up answer is never used. Found
  answers are added to the run's answers marked with their source, and the planner sees them as found by the agent,
  not said by the requester. A wrong answer from a loosely matching fact is the risk; writes still wait for review.
- Not in write prompts: the form agent's edit and remove prompts don't get the memory, so a write sets only the
  values its row gives.

## Agents and roles separated (proposed 2026-12-05, brainstorming, not built)
- Why: every agent had its own one-off role (ops-basic, maintenance, knowledge-keeper), both described the same job,
  GA-1.1 put the manager on the role, and the agent's `capabilities` repeated what the role's sites and services
  allowed. A second agent doing similar work would mean copying a role.
- Direction chosen by the user: roles stay and become general ("text communicator", not "contractor texts");
  capabilities are dropped as a setting. Roles say what kind of work is permitted; agents say who does it, where and
  for whom.
- Roles: action types on a kind of target, nothing else. Candidate set: web-reader, web-editor, web-remover,
  text-communicator, email-drafter, document-handler, records-reader, records-keeper; coordinator (delegate) is P1.
- Agents: job, manager, roles, scope (sites and services with per-target narrowing, collections, text recipients),
  budget, consults, logins, browser profile.
- Combining: allowed when a role grants the kind of action and the scope includes the target; any narrowing in the
  scope wins. Code computes effective permissions once, and the validator, Guard, policy hooks and tool checks read
  only that, so the change stays in config and one function.
- Open: whether the job text is shown to the planner (it would replace the agent brief built from capabilities);
  whether scope narrowing keeps today's per-action "forbidden" form or uses named levels (read only, one-time bills).

## Coordinator and subagents (proposed 2026-12-05; built 2026-12-05 to 12-08)
- The user's direction (task.txt): an orchestrator-subagents architecture with smaller subagents. The main
  coordinator does no work: it keeps the objective, decides whether the working session knowledge meets it, changes
  the plan, and launches or stops subagents. Subagents find out or act, report findings, and mark themselves done or
  not done. Working session knowledge is shared between subagents. Business knowledge is the coordinator's only; it
  hands a subagent specific facts at launch. Every subagent's task and log, and the coordinator's changes, must be
  visible: exactly what each was given, how it worked, how it ended.
- Spec: doc 12 (CO-1 to CO-5), all Proposed.
- What it replaces: the one-shot planner and the plan-then-execute loop (the coordinator decides turn by turn); the
  step agents and the discover step (subagents; the discover controller was already a small coordinator); the run's
  memory (working session knowledge, now with statuses and a change log). The question check (TE-2.3e) becomes the
  coordinator's rule before asking. Roles and scope (GA-1.13 to GA-1.16) carry over: a subagent's scope is a subset
  of its agent's.
- Choices made for the draft: a subagent is one question or one action on one item; three kinds (find out, act,
  compute); subagents add findings as "reported" and only the coordinator confirms; writes still go through review
  before any act subagent, one approved row each; an act subagent that loses the browser stops and the coordinator
  checks before retrying.
- Held browser sessions (user, 2026-12-05): when a task needs several subagents poking around the same site, the
  coordinator keeps one signed-in session open for that site and login, and subagents work in tabs of it instead of
  each signing in (CO-6). Opening and closing a session is the coordinator's decision; code does the sign-in, so the
  coordinator still does no work itself.
- No review before writes (user, 2026-12-05): writes are allowed by write permissions set explicitly on the
  coordinator, one named entry each (target, action, what it applies to, limits); anything not listed is never
  written. Business-record changes follow the same rule: applied at once when a permission allows, undoable, not
  queued for the manager. This drops the review gate (TE-2.13, TE-2.16b) and the change-set review (BK-5) in this
  design; earned autonomy (GA-1.11) has nothing left to earn (CO-4).
- The agents become subagents (user, 2026-12-05): the Ops Assistant, Maintenance Coordinator and Knowledge Keeper
  were still too large. The coordinator is now the agent (identity, manager, logins, budget, read scope, write
  permissions), and their work is a catalog of small subagent types in config (CO-7). General roles (GA-1.13) attach
  to types; the agent-level scope of GA-1.14 becomes the coordinator's read scope plus its write permissions.
- A subagent type holds at most three roles (user, 2026-12-05); more means two types (CO-7.4).
- Open: parallel browser subagents on one profile; web search route; how much session knowledge a subagent sees;
  cost of many small calls; evals per subagent kind (doc 12).
  Two logins on one site at once.

- Subagent types are general, not per workflow (user, 2026-12-05): a catalog of eight (web-finder, site-reader,
  file-reader; site-editor, site-remover, service-writer, records-keeper; calculator). service-writer covers every
  write through a service (texts, email drafts, form copies, sheets, signatures) with three roles, the limit. Workflow-specific
  types (a bill locator, a lease bill poster) would grow with every workflow; the specifics go in the brief, the write
  permission and the site profile instead (CO-7.3). The subagent kind "find out" is renamed "research" (user).
- The design docs describe only the target design; what the earlier agents became isn't kept (user: "I don't care
  what the three agents were"). The architecture page's example is now one task end to end, turn by turn.
- One site per subagent (user, 2026-12-05): reader and act subagents work on exactly one site, given its site map in
  the brief; work across sites is one subagent per site. The web-finder alone opens any public page, read only and
  never signed in (CO-2.7 to CO-2.9). The subagent-kinds table was dropped from the architecture page (user).
- Guardrails are to be designed (user, 2026-12-05: "set those guardrails to null for now"). The design docs keep only
  the coordinator's read scope and write permissions, the type's roles, one site per subagent and the brief; the
  Guard, policy hooks, site markers, platform defaults, run limits and run controls are left out of the design until
  designed. Nothing built changes. The architecture page drops current-state content (row counts, live-run problems).
- No domain list for coordinated runs (user, 2026-12-06: "we can't manually account for all domains a site might lead
  to"). A site subagent starts on its one site and may follow it to any domain (run 9661c5c98e9f: a city's "Pay Now"
  handed off to its payment provider, and the browser blanked the page). Sign-in details are still typed only on the
  site's own domains. A browser subagent may return to a page at most 3 times, each with a new reason (prompt only).
- Coordinated runs, after the water-bill reruns (user, 2026-12-06):
  - A subagent out of time or steps is "not done", not "blocked".
  - Code refuses a brief that repeats one that ended not done or blocked: the same type, place, sign-in, start page,
    write and goal, with no new given fact (rewording the test for done doesn't count). The coordinator is told to
    change approach, and to judge findings against the test for done rather than trust a subagent's success.
  - A browser subagent's report carries its route, kept by code from its actions: the pages from the start to the
    page its findings cite, and the actions on each that led on; actions that led to dead ends are left out. The
    action that led to a page is kept even when the page shows late or in a new tab (the site map gets it too).
  - Subagents' model thinks at "high" (config/coordinator.yaml), other engines keep settings.yaml's level. One run
    at high found a bill that low missed in three; no eval run yet.
  - Browser subagents get 100 steps; a brief no longer names a step count (the coordinator set 15 on a read that
    took 41).
  - Returning to a page stays limited by the prompt only (3 times), not code.
- A subagent that stops before finishing reports its notes (its own running note from its last step, unchecked,
  capped); the coordinator sees a report once, on the next turn, and decides then what to keep in the session
  knowledge, citing the notes (user, 2026-12-06). Reports drop the repeated final text when done, and cap it at the
  stop reason otherwise. A coordinated run's token budget is the coordinator's own (3M), not the agent's role limit.
- Subagents are named for their type and a number ("site-reader-1"), not "A" (user, 2026-12-06). The coordinator is
  asked to name them so; code renames any other name to the next free number and the report keeps what it was called.
- Site maps change only after a run, never during one (user, 2026-12-06: "if subagents can change things it becomes
  chaotic really fast"). Design (CO-2.9, CO-2.10): subagents only read the site map; code keeps each subagent's route
  in the run's log and its report; the coordinator hands a working route to the next subagent of the same run, and at
  its finish proposes site notes (a route that worked, a dead end) to the knowledge inbox; the scheduled filing run
  adds them to the map under a new write permission, "keep site notes". Open: whether the manager reviews site notes
  first. The built code still records pages into the map as subagents act; changing it is the next build step.
- Partial results and dead ends (user, 2026-12-06: "getting to effectively the same spot and can't move forward
  should be reported back to coordinator… The coordinator then decides: this is the best we can get"; "just because
  it's stuck doesn't mean the subagent didn't learn anything valuable"). Two readers on one bill site spent 2.5M
  tokens going between the same two tabs for a billing period the site doesn't show, and were cut off by time with
  no findings, though they'd had the amount due since about step 12.
  - Browser Use's own loop nudges were on but only ask the model whether it's still making progress (it always said
    yes), count a re-rendered button as a new action, and never stop it. Its step budget does stop well: a warning at
    three quarters, and on the last step only "done", with everything found. So steps are now a browser subagent's
    budget (40, about 700k tokens at high thinking) and time a backstop (900s) that leaves only the last note.
  - Stuck is decided by code from the trail: the last 10 page changes all showed pages already seen (by content, so
    the next item of a list is new and the same page at a fresh session address isn't). It's told once to finish;
    after 5 more, every action but finishing is refused, so Browser Use makes it finish with its report. Not a cap on
    returning to a page: that stays prompt-only.
  - A browser report has `missing` (each part of the goal not got, and why). Status is set by code: done (test met;
    missing lists extras), partial (some findings, test not met), stuck, not_done, blocked. A finding in a partial or
    stuck report keeps its page as evidence. A stuck report has `dead_end` (the pages, from the trail) and `same_as`
    (earlier subagents in the run that went around the same pages on the same site).
  - The subagent finishes once its test for done is met; the coordinator asks only for what the next step needs
    (extras "if shown"), may try once more, and at the same dead end takes what it has. The coordinator can finish
    "partial", listing `left_for_later`; the run page shows "Objective partly met" and the list.
- Browser Use's own messages are kept in the run log: what it added to each step's prompt (loop nudges, budget
  warnings, forced finish), with that step, and its warnings as events.
- What the reader on the rerun did after it had the amount due (2026-12-07): it kept looking for an extra the goal
  named, though its own test for done was met. Code doesn't judge whether a subagent's work is done (user: the test
  for done "doesn't scale"; tasks like categorizing transactions are muddier and "shouldn't be handled in code"). Code
  only measures whether it's still getting anywhere; the subagent reports what it got and didn't; the coordinator
  decides whether that's enough. So the brief isn't split into needed and "if shown" fields by code, and the stuck
  thresholds stay at 10 and 5 (user: it "saves only a few steps"; no more complications). Added only a prompt line:
  report back once you stop getting further, since the coordinator can always send someone again.
- Downloads in coordinator runs (2026-12-07). A first-turn preview of "categorize transactions" on a site with an
  export planned to read the list page by page; and had a reader exported it, the file would have stayed in the
  browser's temporary folder: only the old engine saved downloads. Now a site subagent's PDF and CSV downloads go to
  the file store (with the run, site and subagent), its report lists them under files with a CSV's rows, and a
  session knowledge entry names each. The site-reader prompt says an export control is reading and to export a long
  list once; the coordinator prompt says to ask for one export and hand the file to a file-reader.
- A file-processor subagent type and a tables service (2026-12-07). In the Stessa run, file-readers asked to list an
  export's rows, hit the 4,000-character cut on each result and retried blind, and learning how transactions were
  labeled before was done by searching the site payee by payee (about 2M of 3M tokens) though the full history had
  been exported twice. The user: a csv-processor that "works on the file programmatically instead of via the
  browser"; site subagents only download (and, later, upload). Built as the file-processor type through a new tables
  service (describe, count_by, filter_rows, classify_rows on CSV and XLSX), all reads that save what they make as a
  new file and return its shape, never all its rows. It's a new service rather than new csv operations so the old
  engine's csv service (filter_rows is an edit there) is unchanged. XLSX (asked for by the user) is read one sheet at
  a time into its own CSV with openpyxl, kept once per sheet; the file store takes .xlsx (FS-1.4) and no longer
  assumes a four-character extension. A file any service subagent makes is listed in its report and noted in the
  session knowledge. PDF tables come later.
- A held session that can't open (2026-12-07). Run 8e465acfa4a0 stopped on turn 1: the coordinator named Stessa's
  only (unlabeled) login "default", code took a session it hadn't opened as possibly another login and signed out,
  cookies alone didn't sign Stessa out, and the "sign out failed" stopped the run, marked the credential failing and
  notified the manager. Now a named login the site doesn't have means its only one; a one-login site is never signed
  out to switch; a held session that can't open is a problem the coordinator sees next turn; and only a rejected or
  expired password marks a credential failing (the manager is still notified of any failed sign-in).

## A limited employee who works on their own (user, 2026-12-07)
- The user: "This is a limited employee, so it should act as independently as possible, not asking for review at
  every turn." Written as six design principles in `docs/principles.md`: act then report; decide by what a mistake would cost;
  ask only what it can't find out; keep what it learns as rules code applies; know the trade from the pack; code
  for what's settled, the model for what isn't.
- Why now: learning run a9e18e614309 found clear payee-to-category patterns but kept them as one free-text note, so
  the next categorize run would start over. Under principle 4 they'd be label rule records, applied at once under
  "keep records" and undoable.
- Principle 5 built: the coordinator sees the pack's glossary each turn and classify sends it with every batch. The
  user stated as industry knowledge that every transaction gets a category, as detailed as the books allow, and a
  property; capital expense against repairs was written generically at their request (pack v22). Detailed labels
  (CL-1.7) are found from the data, not configured: in the Stessa export every sub-category sits under one category.
- Principle 4 rewritten as "learn by precedent" (user, 2026-12-07). Tested on the newest 20% of the Stessa export
  after learning from the older 80%: the model shown the business's similar past rows was right 98% of the time on
  the rows it labeled, while rules learned in code (a phrase in the payee, alone or with an amount) were right 76% to
  88%. Code rules stay only for certain patterns. Task-specific learners (payee, amount or last-name rules) were
  dropped: the platform gives the agent precedent, not a learner per task.
- Not adopted: "prove it on past work before doing it at scale" (user: too strict, and unclear how it applies during
  a run; the coordinator would have to do too much).
- Not yet built: giving every judging subagent the business's most similar past work, not only classify's rows.

## A learner subagent type (user, 2026-12-07)
- The user: "build out a specialized learner as a subagent whose job is to figure out as much knowledge as possible
  from a given site/document. The coordinator seems like it's doing some of the learning too." In two learning runs
  the coordinator briefed a file-processor for top counts and wrote the rules itself, once at category level only.
- One type, not one per source: a learner works on a source, one site or one service (a file), as its brief names
  (CO-2.15). It reads only, sees the industry's glossary, has a larger operations limit (16), and code sends its
  findings to the knowledge inbox when the run ends, so learning doesn't depend on the coordinator choosing to keep.
- The user stated as industry knowledge that nearly everything relates back to a property (pack v23, glossary).
- After run 82c019ca0d97 (the learner learned property from tenant names, but from part of the export): a browser
  subagent never reads a downloaded file (code refuses Browser Use's read_file on downloads; its own notes still
  work), so a learner on a site exports and hands the file back for a learner on the file. Lessons are kept once:
  the learner's go to the inbox first, and the coordinator's keep drops a fact whose words are nearly all in one
  lesson (80%), since 13 of 30 notes were rewordings that filled the run's limit.

## A learner on files works in a coding agent (user, 2026-12-08)
- The user asked to wrap the learner around a coding agent like opencode, try it locally first, and use the current
  Gemini model (a Gemini 4 model only if needed). Why: a service subagent with fixed table operations forgot its
  results, never read real rows and couldn't test a lesson (run 6355784cb68a ended with no lessons).
- Local trial (opencode 2.4.4, Gemini 3.5 Flash on Vertex, the learner's brief, the 3,404-row export): 19 lessons on
  category, sub-category and property (unit to property, place names in the description), each tested on the
  newest fifth of the rows; spot checks by hand agreed (one overstated its coverage: 232 of 289, all right). About
  18 minutes, 81 steps, 3.9M tokens, nearly all read back from cache (about $1.50). Not found: tenant names to
  property. Gemini 4 wasn't needed.
- Built (CO-2.16): a type that works on `files` (a learner whose brief names files) runs the coding agent in
  `data/work/<run>/<subagent>/` with read-only copies of the files, a Python of its own (`data/tools/python`, pandas
  and openpyxl, no platform code), a private home, and an environment holding only the model provider's settings.
  Its tools are its folder and its shell; network, install and version-control commands are refused, and no write
  permission is ever carried out through it. It ends by writing report.json; stopped by time (25 minutes), it
  reports its notes.md. Copies of the files are deleted when it ends; its scripts, notes and events stay.
- Tokens toward the run's ceiling: a cached token counts a tenth, as it's priced; the trial counted 3.9M otherwise,
  over the run's 3M ceiling.
- The shell is sandboxed by the operating system (user, 2026-12-08, closing the gap the first build left): opencode
  runs every command through a shell set in its settings, `sandbox-exec` with no network, no reading of the home
  folder, the repo or the data folder (model credentials, secrets key, other runs, the file store), and writes only
  in the workspace, never its own settings. The coding agent itself keeps the network and the model's credentials;
  its settings, shell, home and logs sit beside the workspace, where neither its tools nor its shell can change
  them. Without a sandbox on the machine it doesn't run (blocked). TODO: the VM is Linux, where the same shell would
  use bubblewrap; until then a learner on files is blocked there.
- The tables service and file-processor stay for counts, filtered copies and labels; only learning moved.

- Fix 1 after run c6d1c6290bed (user, 2026-12-08): the coordinator briefed the learner on categories only, and it
  learned no property though the industry's terms say every transaction gets both. A learner now learns every label
  the industry's terms say an item gets, even when its goal names one (the learner's own rules, so every learning
  task gets it, not only transactions).
- Run 9ddf0e33c716 (the rerun after fix 1) learned nothing: the coding agent's output was read line by line with
  asyncio's 64 KB line limit, and one event (a command's whole output) was longer, so each learner ended blocked
  and its work was lost (four learners, 2.9M tokens). Its output is now read in chunks with no line limit, an
  output that can't be read still leaves what it wrote in its folder (report or notes), and the brief's files field
  says it's for a learner only (the coordinator had handed files to file-processors, which were refused).
- Fix 1 as a prompt rule didn't hold (run cbaa3e3ab0da): the learner saw the rule and the term "every transaction
  gets both a category and the property it belongs to", followed its goal ("rules to categorize") and learned no
  property. Now code adds to a learning type's test for done that every label the industry's terms say an item
  gets, and what it belongs to, is learned or said in what's left (any learning task, any industry pack).

- Fix 2 after the water-bill run a0ffe6554c8b (user, 2026-12-08, "rebuild it, but don't rerun yet"): the memo left
  out the billing period and the due date had passed. The coordinator had a reader find "an earlier water bill
  charge on any lease", got one from another lease whose memo had no period, and copied it; the lease's own past
  charges (memo with the period) were never read, and the period in the session knowledge had nowhere to go. The
  general behavior (principle 4, now spelled out there): a write follows the closest past item of its kind, the same
  item first, then what it belongs to, then any; it copies the form and fills each part that changes from item to
  item from this item's facts. Built in code (CO-4.7), for every write but a delete: the brief names where its past
  item was found (precedent_level, precedent, precedent_from); a farther place needs the run's subagents that looked
  closer (closer_looked, each a research subagent that ended having looked); a past value with a date or number
  must not lose it in the row, and a text with a date isn't copied unchanged; a row value that's only a date before
  today needs past_date_reason (both day-month orders are read; it's flagged only if both are past). Refused briefs
  go back to the coordinator with the reason, like every other brief check. A learned lesson or record counts as the
  precedent (labels from a learner's lessons need no past item each). No eval: coordinated runs have no eval
  harness yet; the water-bill rerun with writes held is the live check, waiting for the user.
- Two diagrams on the architecture page didn't render (a semicolon in a sequence message ends the line in Mermaid);
  fixed while adding fix 2 to the diagrams. All 20 now parse with Mermaid 10.9.1.

- Evals are real jobs, judged by the user (user, 2026-12-08, EV-8): "a suite of complicated runs like this; sign-in
  issues aren't a workflow". robin-evals was rebuilt around the coordinator (`bta co run`); its skill cases (sign
  in, open a page, read a list) and the old engine's scoring are gone (in its git history, c70bb52). The user's
  answers: writes are fine on test accounts only, so every case holds writes unless it names its test accounts;
  expected answers come from the user, as a yes or no per case run on a dashboard showing the final result; an
  uploaded file is a fair request ("they may upload many things"), so the backtest uploads the newest fifth of the
  Stessa export without category, sub-category, property and the columns that give them away. Known leak: the run
  may look those transactions up in Stessa, or use lessons learned from the whole history, so its score is an
  upper bound until a test set the agent hasn't seen exists.

- The coordinator is its own agent, Robin, set up in `config/coordinator.yaml` (user, 2026-12-08: "it confuses me"):
  name, manager, browser profile, where its logins are stored, what it may read (sites, services, record
  collections) and who texts may go to. It no longer borrows the planner's "Ops Assistant" agent and its role, whose
  per-site action rules had also forbidden adding on Stessa. The app lists Robin after `config/agent.yaml`'s agents
  (which now serve only the planner flow and the New task page), so its runs, logins and the stop switch work; the
  stop switch now stops every agent; one browser profile runs one task at a time whichever agent uses it. Its role
  allows reading and the action types its write permissions name; each write is still limited to one permission.

- An independent check before finishing (user, 2026-12-08, designed; build waits for the Gemini 4 model trial). Four
  runs reported done when they weren't: last month's fees taken as this month's (88a0df445345), learning runs that
  set "a set of rules is identified" as done and met it with no rule for an expense's property (cbaa3e3ab0da,
  e070403a3cd6), and "Added" with writes held and a property picked as "the first of two" (e8b2276f2400). The user
  rejected fixes for each workflow ("patches for that particular workflow"); the shared cause is that the coordinator
  marks its own work against a test for done it wrote. CO-1.7: code holds every finish and launches a checker, a
  subagent type code launches with a brief code builds (the request, today's date, the industry's terms, the answer,
  the evidence; never the coordinator's reasoning). Its gaps go back as a report; the second finish is final, met
  only with no gaps, else partly met with the gaps left for later.
- CO-1.7 built (2026-12-09) with a second point, before writing (user: "I don't believe code scales"). A code gate
  that refuses an add until "the same item" was looked for can't know what "the same" is on every site; the
  existing verifier only checks a save just after its click, on the page it's on, and never runs with writes held.
  The management-fee rerun (20c00a26f097) wrote December's fees from lessons alone, never looking whether they were
  booked, with the glossary's "first check whether this period's is already there" in front of it. So the checker
  also runs before each turn's writes: with gaps, code holds those writes back and the coordinator closes the gaps.
  The judgment stays with a model; code only decides when it runs. One model call, no site; on the coordinator's
  model (settings `checker`). Its verdict class is CheckVerdict (the verifier's is Verdict).
- The learner has its own model setting (settings `learner`, gemini-4-neon) after a four-model trial of the
  learning pass: Neon tested every lesson on rows it wasn't learned from, at the fewest tokens (0.83M; 3.5 Flash
  1.94M). Other subagents stay on 3.5 Flash.
- The coordinator is shown today's date every turn (it had none, so "this month" couldn't be told from last month),
  and the pack's glossary has the user's industry default for recurring fees and charges (pack v24). With both, the
  management-fee rerun dated December's fees and took 8% of rent; it still guessed between two identical properties.
- The platform map is split into pages (user, 2026-12-09: "some of the diagrams are getting bloated"):
  `docs/architecture/` holds an overview (principles, the big picture, open questions) and one page each for the
  coordinator and subagents, the anatomy of a run, the example, browser sessions, knowledge and data, and what you
  can see with evals, sharing `map.css` and `map.js`. The largest diagrams became two or three small ones each: the
  big picture (a run; what the coordinator works with), the turn loop (one turn; launching; finishing with the
  check), a site subagent (each step; how it ends), signing in (already signed in?; signing in) and how knowledge
  changes (what a run keeps; what the next run starts from). `docs/architecture.html` is gone.
- The knowledge inbox is removed (user, 2026-12-09: "I don't see the point of it"). Lessons runs learned were saved
  to it whatever the outcome, but the daily filing mapped each note onto a record's fields and skipped what didn't fit
  (73 of 85 skipped notes were the learners' categorizing lessons), and no run read the inbox, so later runs never saw
  them. Now what a run learns is kept as a lesson (`bta/knowledge/lessons.py`, table `lessons`) when it ends,
  whatever its outcome: learners' findings from done, partial or stuck reports, the facts the coordinator keeps, and
  what a planner step notes (a note about a site goes on its site map). Every coordinator turn sees the lessons that
  match its task (up to 40, by words in common); a lesson that restates an earlier one replaces it. Records change
  only by a write permission or a change set. On first start, the inbox's unfiled and skipped notes became lessons
  and its table was dropped. `bta inbox` is now `bta lessons`; the Knowledge page lists lessons. BK-9.3 and BK-9.4
  are removed; BK-9.1, CO-2.15 and CO-3.4 say the new behavior. CO-2.10 (site notes at a run's end) was marked built
  but isn't: it's Proposed again.
- The app uses robin-site's look (user, 2026-12-09: "why are we still using the plain theme?"): its colors, Fraunces
  for headings, Inter for text, the "Robin" name with its orange dot, pill buttons, rounded tables. All in the one
  stylesheet in `base.html`, on the plain elements pages already use; no page changed. The build rule "no design
  system; plain, functional styling" now says so.
- Asking like a good employee (user, 2026-12-09: "constantly asking questions wouldn't be very good, especially if
  the information can be taught"). The December categorizing run (c01ae2bcd107) stopped three times, one open
  question each; its third asked for a category a December item and a lesson already showed. Its checker held writes
  twice more for answers it couldn't see, and the run ran out of tokens. Now (CO-1.5): a question says what was
  checked (required) and the best guess, all asked in one round; a run has `question_rounds` (2) and after them code
  doesn't ask; on a write permission marked `undoable` (labels, email drafts) the coordinator goes ahead on a best
  guess and names it under assumed, which code adds to the answer and shows the checker. Never a guess on a money
  amount or a write that isn't undoable. Each answer is a lesson the moment it's given (source "the requester's
  answer"), ranked before learned patterns, and used at once with no manager review (the proposed default the user
  approved: here the requester and the manager are the same person). Lessons are also matched against what the run has found
  (a word at most a tenth of lessons use, never a number alone), since that run's Gusto lessons never showed for
  "Categorize transactions… December". The checker's brief now has the answers and the named guesses.
- A writer says what the site saved (user, 2026-12-09, fix 1 of two proposed). In c01ae2bcd107, with writes held,
  three editors picked a category on a site that saves the moment a value is picked; nothing was logged, since code
  catches a write only by a marked save control and holding is a line in the editor's prompt. Now every browser
  writer's report has a required `changed` list (may be empty). When code caught no write, each reported change is
  logged as a write (`reported`, unverified); with writes held, every write is marked `broke_hold`, shown to the
  checker, and code adds it to the answer. It works on any site with no markers, but only after the fact and only when
  the writer notices. Not done: holding in code with guardrails off, and a marker for the site's dropdown (fix 2).
- "Sign in with Google" uses the Connect Google client (user, 2026-12-09: "implement the 'Sign in with Google'
  option"). It was built (NF-1b) but off: it needed its own client file, which was never made. Now it falls back to
  the client in `google_oauth.client_file` (a file of its own still comes first), and always sends Google the address
  the settings register (`google_oauth.redirect_uri`'s origin plus `/auth/google/callback`); a sign-in started on
  another address (127.0.0.1) moves there first so its state cookie is found on return. Same scopes as before:
  openid, email, profile.
- Scheduled tasks (user, 2026-12-11: "Add a feature to schedule a task on a cadence (with an UI)"), doc 12 CO-8.
  Scheduled runs were out of scope; now a task in the requester's words runs as a coordinator run on a cadence. The
  simplest reading: three cadences (daily, weekly on a weekday, monthly on a day, 31 meaning the last day) at a time
  of day, no cron syntax; the time zone is the requester's browser's. The `bta serve` process checks every 30 s and
  starts due schedules in-process, under the person who scheduled them; a due schedule waits while the agent is busy
  (one profile, one task), missed slots run once, and a resumed schedule doesn't make up missed ones. Writes can be
  held per schedule. Only the owner or an admin changes one. Not done: answering a coordinator run's questions on the
  run page (todo), and alerts when a scheduled run stops.
- Masking account numbers won't be done (user, 2026-12-13). It was proposed as required before any customer use: mask
  them in logs, reports and on display, full values in storage. Dropped from the to-do list; the relaxation of
  2026-11-10 (Stessa descriptions hold payment references and card endings) stands.
- The planner flow (`bta run`) is to be retired (user, 2026-12-13), not yet done: the coordinator, schedules, the
  email conversation and the web app still import its engine (`bta/engine/`), so removing it is a refactor of its
  own.
- Best guesses on wording on any write (user, 2026-12-13): wording no source fixes (a memo, a note, a description)
  goes out as a best guess on any write, named for the requester at the finish; an amount, or any other choice on a
  write that isn't undoable, is still asked. The checker doesn't count such a named guess as a gap.
- A bill-back's amount is the bill's charges, not the balance due (user, 2026-12-13): stated as industry knowledge,
  pack v25 glossary.
- Read the primary source (user, 2026-12-13): a fact is read where it's issued or first kept (a bill from the invoice
  or the provider's own account), not from a site that syncs or records it, such as bookkeeping; a copy only when the
  primary can't be reached, said so. Principle 7, the coordinator and checker prompts, and pack v26's glossary
  ("utility bill"). Run `5a3095c90904`'s predecessor case read a Ferndale water bill's payment in Stessa.
- Site maps by route (user, 2026-12-14: "Sites change constantly, how do we get the agent to be more resilient?";
  "Keep your design. We'll have to update how site maps are organized all together"). DTE moved its sign-in; the
  agent signed in and saw so, but code's check looked for a menu id on a page that no longer exists, and every DTE run
  stopped on "unknown security challenge". Doc 04 SP-2.1 to SP-2.8, proposed: people set what a site may be used
  for, runs learn how to get around it; routes kept by kind of goal, filed by code after a run from its outcome,
  marked stale where they broke; a failed route is a hint, not a stop; sign-in is a route whose outcome code checks
  in general terms (sign-out control, no password field, allowed domain); safety from structure, not button text.
  Takes CO-2.10's place. Eval paths stay concrete routes (user: "We still need to know that the agent followed
  certain routes").
- Texts through Messages on the owner's Mac (user, 2026-12-15: "I want to be able to say 'Categorize December
  transactions' from my iMessage or send that same command from another phone"; Twilio and toll-free numbers both
  wanted carrier registration forms). A texts backend that reads Messages' own database read-only, only the rows from
  confirmed numbers, and sends through the Messages app (`bta/accounts/imessage.py`); the conversation by text
  (`bta/accounts/texting.py`) starts coordinator runs, texts back their questions and answers, confirms a number by
  a code, and handles STOP and HELP. The user chose their own number (not a spare iPhone's Apple ID): their texts to
  themselves count, and the agent's replies start with its name so they're never read back. Simplest reading: one
  text in flight per listener (a run blocks the next text), and a texted task runs under the coordinator like
  `bta co run`. Narrow: it works only on a Mac signed in to Messages, not on the hosted install (OQ-8 still open);
  site codes by text (SM-1.2) aren't read yet.
