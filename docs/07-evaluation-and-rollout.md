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
| EV-3 | Baseline: run the full eval set on raw Browser Use before building the orchestration layer |
| EV-4 | The full eval set is re-run on every change to prompts, models, rules, or site profiles |
| EV-5 | Report: completion rate, safe-stop correctness, wrong-action rate, login success, loop stops, average cost and duration |
| EV-6 | Evals run against test or sandbox accounts wherever available |

## Milestones
| Phase | Deliverable | Exit criteria |
|---|---|---|
| **0. Task selection** | 3 launch tasks with reference prompts; site profiles; terms reviews | Tasks approved; credentials in secrets |
| **1. Baseline** | Eval set run on raw Browser Use | Failure modes documented |
| **2. Core engine** (script, no UI) | Planner, plan validator, credential service, login runner, orchestrator, map-then-fill, verifier, loop detection | Clear improvement over baseline |
| **3. Guardrails** | Action rules, allowlist, limits, injection defense, redaction, stop conditions | Zero wrong irreversible actions; all negative cases stop safely |
| **4. UI** | The 6 MVP screens (including Knowledge) and reports | Internal users run launch tasks end to end |
| **5. Internal pilot** | 2–4 weeks of real use | Success criteria in doc 00 met |
| **6. Verification and email channel** (current) | Verification service, email channel (receive), challenge config in site profiles, per-site permissions, navigation notes | Sandbox verification evals all pass; the Apartments.com "list properties" task completes end to end, including its mid-task "Verify it's you" |
| **7. Connected Google account and Sheets** (current) | Connect a Google account by OAuth; Gmail channel through it; Google Sheets read as the first tool | Step 1 of the utility split reads the sheet; Apartments.com codes read through Gmail |
| **8. Business knowledge** | Collections and records (doc 11), CSV/YAML import, proposals from runs, records in planning and calculations | Properties seeded from the Apartments.com run; units, DTE accounts and the split rule entered; the EV-2c cases pass |
| **9. Platform** (P1) | Other tools, delegate capability and coordinators, sending through channels, SMS and other channels, customer sign-up and many customers | To be specified per capability |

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
8. Which providers for SMS and other channels (phase 9)? SMS needs a number per agent the platform can receive on.
9. How do tool agents authenticate to services (API keys, OAuth per customer), and who approves a new service?
   *Partly answered: OAuth per customer (doc 10). Who approves a new service is open.*
10. Before customers use it: Google requires app verification for Sheets scopes, and verification plus a yearly
    security assessment (CASA) for Gmail read scopes. Until then the OAuth app stays in Testing mode (up to 100 test
    users, and refresh tokens expire after 7 days).
11. The utility split rule (doc 11): how each unit's share is decided (fixed percentages, occupancy, meters or
    something else), what happens for vacant units and partial months, and whether the sheet's formulas are the
    source of truth or a record the manager confirms. *To be specified with the user.*
12. Which tenant and lease facts may be stored (doc 11 Tenant / lease), given they are personal information. Decided
    with step 5 of the utility split.
