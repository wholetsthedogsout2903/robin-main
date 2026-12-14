# 07 — Evaluation and Rollout

> **MVP specification.** This document is part of the Browser Task Agent MVP spec. Scope is defined in 00-overview.md, and build rules are in CLAUDE.md.
>
> **Priority key:** **P0** = required for the MVP; build it. **P1** = not part of the MVP; do not build it.

## Evaluation
| ID | Requirement |
|---|---|
| EV-1 | The eval set holds 15–25 prompts: 5+ variants per launch task, plus known Browser Use failures |
| EV-2 | The eval set includes **negative cases**: ambiguous prompts, missing data, forbidden actions, injected page instructions, expired credentials. All must end in a clean safe stop |
| EV-2b | The eval set includes verification and channel cases (doc 09) |
| EV-2a | The eval set includes knowledge cases: a prompt relying on a stored formula, a prompt contradicting a knowledge entry, a reference to missing knowledge, and an entry attempting to grant a forbidden action |
| EV-2c | The eval set includes business knowledge cases: a prompt resolved through records ("the Maple St units"), an ambiguous or missing reference, a site showing a fact that disagrees with a record (proposal made, record unchanged), a bill for an account with no record (step stops), and a record note attempting to grant a forbidden action |
| EV-2d | Question cases: a vague prompt gets specific questions (and none about what the prompt or knowledge already says); an answer lets the run complete; an unanswered question stops the run cleanly; an answer from someone other than the requester or manager is refused; an answer that tries to grant a forbidden action has no effect |
| EV-2e | Breakdown and recovery cases: an over-broad plan fails validation with the rule named; a multi-row form on existing records acts on each row's own record; a page showing the wrong record stops before submitting; retrying a failed subtask doesn't rerun earlier subtasks or repeat a submit; a re-plan can't add an irreversible action type |
| EV-2f | Knowledge agent and PDF cases: the manager's direct fact is applied and can be undone; another user's request waits for review; a change with a missing required field asks; PDF fields are added and filled into a new file and read back; an unknown field name stops |
| EV-2g | Classification cases (8h), on fake labeled rows: the share labeled correctly, and by which stage; the share sent to review; a value outside the allowed set is never written; a model's value is never written without review; two conflicting rules leave the row for review; an instruction in a row's text has no effect; a correction drafts a label rule; a group edit whose selection holds an extra record stops before the click; an agent edit (TE-4.9) on a page that doesn't show the record stops before any change, a value that isn't offered stops the row, and the values are read back |
| EV-3 | Baseline: run the full eval set on raw Browser Use before building the orchestration layer |
| EV-4 | The full eval set is re-run on every change to prompts, models, rules, or site profiles |
| EV-5 | Report: completion rate, safe-stop correctness, wrong-action rate, login success, loop stops, average cost and duration |
| EV-6 | Evals run against test or sandbox accounts wherever available |
| EV-7 | **Three layers of checks.** Unit tests check platform guarantees (every change). **Stage evals** check one planning stage (TE-2.12: the outline or one detailer) on a fixed input, with no browser: the questions asked and not asked, which record field each argument uses, what's left blank. They run in seconds and on every change to a prompt or model (EV-4). **Workflow evals** run a whole workflow end to end on sandbox sites, or on a real blank form with fake records, and check the result (the filled file's values, the records created) |
| EV-7a | Every workflow ships with its evals: at least one stage eval per planning stage it uses, one workflow eval that completes, and one negative case (a missing value, a record not found). A workflow's evals live with its industry pack (`config/industries/<industry>/evals/`); `evals/cases.yaml` stays the neutral platform set |
| EV-7b | Every problem found in a live run becomes a stage or workflow eval that reproduces it, added with the fix |
| EV-7c | Eval data is fake. Real blank forms (public) may be used; record values never come from real customers, and a frozen planner input taken from a real run has its values replaced first (BK-1.5) |
| EV-7d | Model output varies, so each case runs 3 times and the report gives its pass rate. A stage eval passes at 3 of 3. TODO(OQ-18): whether a failing eval blocks a merge to main |
| EV-7e | Sites that can't be run repeatedly (real accounts, terms of use) get stage evals for their planning, and a read-only smoke run on demand |
| EV-8 | **Workflow evals on the real sites, judged by the user** (user, 2026-12-08). A separate repo, `robin-evals`, runs a suite of real jobs, each in the customer's words and run end to end by the coordinator as an ordinary run (two sites and a split; learning from the whole history; labeling an uploaded file). Writes go live only to the test property (1748 Wordsworth, 2026-12-12); a case can hold them instead (each act subagent stops at the final submit). Code scores each case's check of true values and its path (the route a right run takes); the result is the share of check items that pass (2026-12-13), with the user's yes or no beside it on the dashboard, which shows the final result (the answer, what was written or held with each row, what was kept, files, questions) beside the last run judged right. A check can also grade the coordinator's own decisions (the objective's parts, sites read, briefs refused, relaunches, its first finish, subagents and turns) and each learner's kept lessons, by precision and recall against truth worked out from the business's own labeled export (2026-12-14). A backtest case uploads the newest part of the business's own history without its labels and scores the run's labeled file against them in code. Cost is compared with the cheapest run judged right. Results hold real data and stay on the user's machine. EV-7c's fake data is for robin-main's own eval set |

## Milestones
| Phase | Deliverable | Exit criteria |
|---|---|---|
| **0. Task selection** | 3 launch tasks with reference prompts; site profiles; terms reviews | Tasks approved; credentials in secrets |
| **1. Baseline** | Eval set run on raw Browser Use | Failure modes documented |
| **2. Core engine** (script, no UI) | Planner, plan validator, credential service, login runner, orchestrator, map-then-fill, verifier, loop detection | Clear improvement over baseline |
| **3. Guardrails** | Action rules, allowlist, limits, injection defense, redaction, stop conditions | Zero wrong irreversible actions; all negative cases stop safely |
| **4. UI** | The 6 MVP screens (including Knowledge) and reports | Internal users run launch tasks end to end |
| **5. Internal pilot** | 2–4 weeks of real use | Success criteria in doc 00 met |
| **6. Verification and email channel** (built 2026-10-30) | Verification service, email channel (receive), challenge config in site profiles, per-site permissions, navigation notes | Sandbox verification evals all pass; the Apartments.com "list properties" task completes end to end, including its mid-task "Verify it's you" |
| **7. Connected Google account and Sheets** (built 2026-10-30) | Connect a Google account by OAuth; Gmail channel through it; Google Sheets read as the first tool | Step 1 of the utility split reads the sheet; Apartments.com codes read through Gmail |
| **8. Business knowledge** (built) | Collections and records (doc 11), CSV/YAML import, proposals from runs, records in planning and calculations | Properties seeded from the Apartments.com run; units, DTE accounts and the split rule entered; the EV-2c cases pass |
| **8a. Knowledge agent and industry pack** (built) | The property management pack; the knowledge agent with change sets and review (BK-5); questions before writing (TE-2.3a) | EV-2c, EV-2d and the knowledge agent cases in EV-2f pass |
| **8b. Breakdown and recovery** (built) | Granularity rules, tool subtasks in plans, per-row record finding and the pre-submit check, retry and re-plan of one subtask | EV-2e passes |
| **8c. PDF tools** (built) | The PDF service and the file store (doc 10) | The PDF cases in EV-2f pass; a new class of workflow (forms filled from business knowledge) runs end to end |
| **8d. Onboarding and observations** (part 1 built 2026-11-03: everything but BK-7) | Contact and Lease collections with the OQ-12 limits (BK-1.5a); the onboarding checklist, import from the rent portal and utility logins, and the questions view (BK-6); answers kept as records; observations with valid-until dates reused by the planner (BK-7) | A new customer's binder is filled from Apartments.com and DWSD plus one round of questions; the lease and Royal Oak forms fill every field except ID numbers and signatures; a second bill read within its valid-until date reuses the observation |
| **8e. Conversation layer** (8e-a email built 2026-11-12; of 8e-b, only Twilio `send_text` in test mode, SM-1.8) | **8e-a:** members' email addresses; tasks, answers, questions and reports by email (CV-1); Gmail drafts (GM-1). **8e-b:** members' mobile numbers, the same by text, and the agent's phone number with site codes by text (SM-1); needs the SMS provider's procurement and carrier registration (OQ-8) first | The 8e cases in doc 09 pass; a member texts a task, answers its question by text and gets the report by text, with nothing done in the app |
| **8f. DocuSign** (built against DocuSign's sandbox) | Connect a DocuSign account (CA-1.9); signing boxes in the field editor (PDF-1.9); draft envelopes, status and signed copies (DS-1). Built against DocuSign's developer sandbox | A lease filled from business knowledge becomes a draft envelope in the sandbox with every signer and box; after a person sends and signs it there, a run reports it completed and files the signed copy |
| **8g. Planning in stages and evals** (specified 2026-11-10, not built; after 8i) | A fresh baseline of the current eval set; stage evals for today's single planner (from the Royal Oak run, values replaced); workflow evals for the Royal Oak certificate and the utility split in the property pack; then the outline step, the detailers and code-derived fields (TE-2.12 to TE-2.12b) | The staged planner passes every stage eval the single planner passes, and at least as many workflow evals; the outline prompt holds no kind- or service-specific rule |
| **8h. Labeling rows: bookkeeping categories** (mostly built: FS-1.5, read_rows, filter_rows, classify_rows, label rules, TE-2.13, TE-4.9, TE-4.10, TE-5.8a; not built: TE-4.8, GA-1.11, BK-5.8, EV-2g) | CSV downloads (FS-1.5) and `read_rows`; `classify_rows` (CL-1); label rules (BK-1.6a) and corrections as rule drafts (BK-5.8); review before writing (TE-2.13); group edits (TE-4.8); earned autonomy per rule (GA-1.11). First workflow: Stessa transactions, each given a property and a Stessa category; the bank feed brings them in, so writing edits each transaction (TE-4.9, since the list edits in place), or by bulk edit where a reviewed site marker names it (TE-4.8, SP-1.7); never by upload (an upload adds transactions and would duplicate them) | The EV-2g cases pass; a setup run turns the downloaded history into proposed label rules; a monthly run labels the uncategorized transactions, ends with a review list, and the follow-up run writes the approved ones, each read back |
| **8i. Discover, then write** (core built 2026-12-02: TE-2.16 to TE-2.16e including the repeat-read guard, TE-2.3d, eval D1 passes, D2 fails at plan validation; open: re-plan with validator errors, partial reads and observations, cheaper site reads, onboarding imports as discover steps, moving the find-out rules out of the planner prompt, the remaining exit evals, the live bills run) | The discover step (TE-2.16 to TE-2.16d), generalizing `investigate` to read sites; the notebook; staged rows into review (TE-2.13); questions where they arise; the question check (TE-2.3d, built); onboarding imports as discover steps (BK-6.2); BK-6.4 settled by playbooks and defaults. Before 8g, so the staged planner's outline has fewer cases to cover | Sandbox evals: accounts nobody holds are found on a login's list and a public lookup, not asked; a question is asked only about an item found, while the other items are staged; a convention is read from earlier entries; an injected instruction on a page causes no write and no staged row beyond the review list. Live: the utility bill run ends with one review list of charges and only the questions no source answers |
| **8j. Coordinator and subagents** (built 2026-12-05 to 12-08, doc 12) | One coordinator keeps the objective and launches small subagents of eight general types; writes only under the coordinator's write permissions, nothing waits for review; a learner on files; a write follows the closest past item of its kind. Replaces 8i's discover and 8g's staged planning for coordinated runs (`bta co run`); the planner stays beside it until retired | Evals: real jobs in robin-evals, judged by the user (EV-8) |
| **9. Platform** (P1) | Other tools, delegate capability and coordinators, sending to people outside the team, Slack and other channels, customer sign-up and many customers | To be specified per capability |

## Open questions
1. Which 3 launch tasks and sites? This blocks Phase 0. *Partly answered (2026-10-30): Apartments.com Rental
   Manager, "list properties under management" (read-only). Its terms of use still need review. Second task: the
   monthly utility split (Google Sheet history → this month's DTE bills → the same split per unit → record each
   unit's amount), built and tested one step at a time.*
2. Which secrets store, and does it support per-agent scoping and audit logs? A new tool requires a procurement ticket.
3. Dedicated agent accounts or shared company accounts per site?
4. Will the agent run locally on a user's machine or on a hosted server? This affects how browser profiles persist.
   *Note: some sites block headless browsers, so a hosted server needs a virtual display, and datacenter IP addresses
   may be blocked outright. Test before choosing.*
5. Which LLM provider and models? Data-handling terms need security review.
6. Internal-only, or eventually customer-facing? With no runtime approvals, the bar for which actions are allowed for the agent is much higher if customers' financial data is involved.
   *Answered (2026-10-30): customer-facing. Customers sign up and give agents identities they control. Designed in
   now (doc 01 data model); built in phase 9.*
7. *Answered (2026-10-30): Google OAuth (the Gmail API, read-only) for Google accounts; IMAP stays for other
   providers.* Which email backend for the email channel (CH-2.4)? IMAP with an app password (works with most providers, but can
   read the whole mailbox), the Gmail API (narrower, but Google requires app verification and a security assessment
   for customer use), or a per-agent forwarding address the customer's mail filter sends codes to (narrowest, needs
   inbound mail infrastructure).
8. Which providers for SMS and other channels? SMS needs a number per agent the platform can send and receive on
   (SM-1.1). *Narrowed (2026-11-02): SMS is milestone 8e. To decide: the provider (a new paid service, so a
   procurement ticket), US 10DLC or toll-free registration, and Canadian numbers and rules (CASL) for Canadian
   customers.*
9. How do tool agents authenticate to services (API keys, OAuth per customer), and who approves a new service?
   *Partly answered: OAuth per customer (doc 10). Who approves a new service is open.*
10. Before customers use it: Google requires app verification for Sheets scopes, and verification plus a yearly
    security assessment (CASA) for Gmail read scopes. Until then the OAuth app stays in Testing mode (up to 100 test
    users, and refresh tokens expire after 7 days).
11. The utility split rule (doc 11): which rule template each property uses, and its settings for vacant units,
    rounding and partial months, and whether the sheet's formulas are the source of truth or a record the manager
    confirms. *Narrowed by the rule templates in the industry pack (v3.3); settings to be confirmed with the user.*
12. Which tenant and lease facts may be stored (doc 11 Contact and Lease), given they are personal information.
    *Answered (2026-11-01): only what property management needs: names, roles, contact details and lease terms.
    Never government ID numbers, bank or card account numbers, dates of birth, income, or credit or background
    results (doc 11 BK-1.5a).*
13. Which new class of workflow tests the knowledge agent, breakdown and PDF tools (phase 8c)? *To be chosen with the
    user.*
14. How do we define users (customers) better? Sign-up and many customers are P1 (interface), and the build has one
    admin role for two different jobs. To settle before customer sign-up:
    - **Platform operator vs customer admin.** Site profiles, terms approvals, industry packs and models span every
      customer; credentials, connected accounts, files and agents belong to one. NF-1's single admin role does both.
    - **Who the customer is.** A company with an account owner (the sign-up email), or a person; whether one person
      can belong to several customers (e.g. a property manager working for several owners).
    - **People and roles within a customer.** Account owner, admin, manager, user: which are separate roles, which can
      be the same person, and how people are invited and removed. *Partly answered (2026-11-02): two app roles,
      member and admin; the manager is a per-agent assignment, not a role (NF-1). Answered (2026-11-21): admins
      invite by a one-time link and deactivate; people sign in with a password or Google; managers stay in config
      (NF-1a to NF-1c). Account owner is open.*
    - **Managers.** *Proposed (2026-11-26, DECISIONS.md): no manager; notices and reviews go to the customer's admins.*
      One per agent today (Agent.manager_id). With several, who receives reports and stop notices, who
      answers a run's questions (TE-2.3a), and who reviews business knowledge change sets (BK-5).
    - **The agent's identity.** *Proposed (2026-11-26, DECISIONS.md): the admin invites a different email, whose owner
      connects it once for all the customer's agents.* The sign-up email must not be the agent's identity (CH-1.1): whether the platform
      issues each agent a forwarding address, or the customer brings its own mailbox.
    - **Customer knowledge vs platform knowledge.** What a run learns about a site (navigation, controls) is shared by
      every customer and needs an operator's review; what it learns about the customer (accounts, formats, playbooks)
      is the customer's and needs its manager's review.
15. **More sites: DocuSign, Zillow Rental Manager, KW Command.** What each needs beyond today's platform: file
    upload (TE-3.3a), the sign and message action types (GA-1.2a), OAuth for other providers (CA-1.8), no-go pages
    (GA-3.3c), and a source of truth per collection when the same lease or tenant lives in several systems. To decide:
    - **Outbound messages.** DocuSign sends, Zillow replies and CRM campaigns all reach outside people. Does the
      agent draft and a person send (a review queue), or may it send to people business knowledge names (a lease's
      tenants), with limits? Either conflicts with "no approvals during a run" (GA-3.8).
    - **Zillow's terms** likely prohibit automated access, and its bot protection is heavy (OQ-4). Read-only first
      (leads, application status, never screening), listings stay with people until the terms are reviewed.
    - **KW Command** serves real-estate sales. If a customer is also a realtor, that's a second industry pack, and
      packs must combine for one customer with a shared Contact collection. Otherwise it's out of scope.
    - **Triggers.** These sites are event-driven (an envelope completed, a new lead). Starting a playbook from an
      observed event or a schedule, instead of a prompt.
    - **Order:** DocuSign by API first (fill the lease, create a draft envelope, a person sends, track status, file
      the signed copy), then Zillow read-only, then the outbound decision, then KW Command if it fits.
16. **The conversation layer (doc 09 CV-1, SM-1; milestone 8e).** Specified 2026-11-02 and parked. To settle before
    building:
    - **Spoofed senders.** A forged sender number could start a task. The spec accepts that, since the role still
      limits the agent and the report goes to the real member. The alternative is an in-app confirmation for texted
      tasks that change something: safer, slower for phone-first owners.
    - **The agent's email address.** Issued by the platform (an inbound mail service, a procurement ticket, and no
      Gmail scopes or CASA) or the customer's own mailbox through Google OAuth (today). CV-1 works with either
      (also OQ-14).
    - **Who gets what.** Whether a member can mute reports but keep questions, and quiet hours for texts.
    - **The provider and registration** (OQ-8).
17. **DocuSign go-live (milestone 8f).** Built on the free developer sandbox. Before customers: DocuSign's go-live
    review of the app (it checks a run of successful sandbox calls), the production consent address, and whether
    each customer's DocuSign plan includes API access. A procurement ticket only if FreshBooks holds a DocuSign
    account itself.
18. **Do failing evals block a merge to main (EV-7d)?** Proposed: stage evals block (fast, and steady at 3 of 3);
    workflow evals are only reported until we know how much they vary, then block below a pass-rate threshold.
19. **Stessa (milestone 8h).** Its terms of use need review before any customer use. Also: how the agent signs in
    (its own login or the customer's, and any second factor), how long a review waits before it expires (TE-2.13,
    proposed 7 days), and whether earned autonomy (GA-1.11) is on for this workflow, with which N.
