# 00 — Overview and Scope

> **MVP specification.** This document is part of the Browser Task Agent MVP spec. Scope is defined in 00-overview.md, and build rules are in CLAUDE.md.
>
> **Priority key:** **P0** = required for the current milestone; build it. **P1** = not part of it; do not build it.
> **P1 (interface)** = not built, but its place in the design is fixed: config values, enums and interfaces may name
> it, and choosing it stops the run cleanly with a report (see CLAUDE.md).

**Product:** Limited Employee Platform. First agent: Browser Task Agent MVP
**Status:** Draft v3.4, December 2, 2026 (v3.3: October 31, 2026; v3.2, v3.1, v3.0 and v2.0: October 30, 30, 30 and 20, 2026)
**Industry:** property management (residential landlords and small property managers)

## What changed in v3.4 (December 2, 2026)
- **Discover, then write (doc 01, TE-2.16).** A task that depends on what's found no longer has to be planned in full
  before the agent looks. A read-only discover step works it out turn by turn (reads, calculates in code, notes
  what it learns, stages the rows to write) and asks only what no source shows, when it reaches it. The writes
  still follow a fixed, validated plan, and only rows the requester approved are written.
- **Questions before writing, not before touching (TE-2.3a).** Reading never changes anything, so questions may wait
  until the agent has seen what they're about.

## What changed in v3.3
- **Property management is the assumed industry.** Its vocabulary, collections and standard rules ship as an
  **industry pack** in config (doc 11), so "the portal", "bill-back" or "vacant" mean something without the user
  explaining them. Platform code stays industry-neutral.
- **A knowledge agent (doc 11).** A second agent keeps business knowledge current. The manager tells it facts, and it
  applies them; anyone else's request, and every mismatch a task run notices, becomes a change set the manager reviews.
- **Ask, don't guess (TE-2.3a).** When a request is too vague, an agent asks the requester a short batch of specific
  questions before it touches anything, waits for the answers, and continues. No answer in time still means a clean stop.
- **Smaller subtasks and targeted recovery (doc 02).** The validator enforces how small a subtask is, forms on existing
  records find their record per row and check it before submitting, and a stopped run can retry or re-plan one subtask
  instead of starting over.
- **PDF tools (doc 10).** List, add and fill form fields in PDFs, and extract their text, with a local open-source
  library. Files live in the customer's file store.

## What changed in v3.2
- **Business knowledge (doc 11).** Facts about the customer's business that tasks refer to again and again
  (properties, units, utility accounts, split rules) are kept as structured, versioned records the manager
  maintains: the company binder a new employee is handed. Runs read them and propose corrections; they never edit
  them. User knowledge (doc 08) stays for how one person works.

## What changed in v3.1
- **Connected accounts (doc 10).** A customer connects their own Google account once, through Google's consent
  screen (OAuth). The agent then reads that account's Gmail for verification codes (OQ-7 answered) and uses Google
  Sheets through the API. No app passwords.
- **The tools capability is now P0 for Google Sheets**, for the second launch task (monthly utility split).

## What changed in v3
- The product is a **platform of limited employees** (agents), not a single browser agent. An agent is defined by
  its **capabilities**: browser, tools, channels and delegate (doc 01). The browser agent is the first one.
- **Verification is its own concern.** Challenges ("Verify it's you", emailed codes) can appear at sign-in or in the
  middle of a task, and are handled by a Verification service through the agent's **channels** (new doc 09).
- **Customer-facing (OQ-6 answered).** The design assumes many customers, each with its own agents, credentials and
  channels. The current build still serves one customer.
- Lessons from the first real site (Apartments.com Rental Manager) are now requirements: agent-mode sign-in,
  per-site visible browser, per-site permissions, and navigation notes in site profiles.

## Document set
| Doc | Contents | Requirement IDs |
|---|---|---|
| 00-overview.md | Product summary, scope, success criteria, launch task selection |  |
| principles.md | Design principles: a limited employee who works on their own, and how it decides |  |
| 01-architecture.md | Components, execution flow, model configuration, data model |  |
| 02-task-execution-TE.md | Prompt input, planning, execution, form filling, state, verification | TE task execution |
| 03-credentials-and-login-CR-LG.md | Credential sources, handling rules, login runner | CR credentials, LG login |
| 04-site-profiles-SP.md | Per-site configuration | SP site profiles |
| 05-guardrails-and-autonomy-GA.md | Agent roles, autonomy rules, guardrails, stop conditions | GA guardrails and autonomy |
| 06-ui-and-observability-UO-NF.md | Screens, logging, non-functional requirements | UO UI and observability, NF non-functional |
| 07-evaluation-and-rollout-EV-OQ.md | Eval set, milestones, open questions | EV evaluation, OQ open questions |
| 08-user-knowledge-UK.md | Per-user formulas, procedures, defaults, and definitions | UK user knowledge |
| 09-channels-and-verification-CH-CV-SM-VF.md | Agent identity, communication channels, and verification challenges | CH channels, CV conversation, SM SMS, VF verification |
| 10-connected-accounts-and-tools-CA-TL-DS-DR-GM-PDF-CSV-CL-FS.md | Customer-authorized accounts (OAuth) and the tools capability | CA connected accounts, TL tools, DS DocuSign, DR Google Drive, GM Gmail drafts, PDF PDF tools, CSV CSV files, CL classify, FS file store |
| 11-business-knowledge-BK.md | The customer's shared business facts: properties, units, accounts, rules | BK business knowledge |
| 12-coordinator-and-subagents-CO.md | Built (`bta co run`): a coordinator that keeps the objective and launches small subagents; working session knowledge; what each was given and did | CO coordinator and subagents |

## Product summary
A platform of AI agents that each work like a limited employee: they carry out defined tasks without supervision, on
the sites, tools and channels their role allows. **The only input to a run is the task prompt.** An agent plans,
signs in with stored credentials, gets past verification challenges through its own channels, executes, verifies its
own work, and reports the outcome. No human approves plans or actions during a run.

Customers sign up and give each agent an identity they control (for example a company email address the agent signs
up and receives codes with). The first agent is the Browser Task Agent: a set of websites, driven by Browser Use.

## Positioning
The agent is a **limited employee** with:

- a defined role (allowed sites, allowed actions),
- its own credentials,
- a fixed set of actions it may take independently and actions it may never take,
- its own identity and channels (an email address now; SMS, Slack and others later),
- a named manager who receives reports and failure notices, and keeps the company facts it works from up to date,
- a full activity log.

Agents differ only in capabilities: **browser** (websites through Browser Use), **tools** (API or function calls),
**channels** (receive and send messages), and **delegate** (launch other agents for subtasks). A coordinator is an
agent whose main capability is delegate. Every agent follows the same role, guardrail and logging rules.
(Designed 2026-12-05, built by 12-08 as `bta co run`; the planner's `bta run` still exists beside it: the agent becomes a coordinator with a read scope and explicit write permissions,
and its work is done by small subagents of general types, each holding at most three general roles, such as
web-reader or text-communicator. Capabilities stop being a setting. Doc 12.)

## Differentiation
Browser Use is unreliable on multi-site, multi-turn tasks that need logins. It gets stuck on login, fails to find form fields, loops, and loses context across sites. This product uses Browser Use as its page engine and adds an orchestration layer that targets those failures directly.

## Design principle: safety without runtime approvals
With no human in the loop, safety comes from three places:

1. **Role limits decided in advance.** Every action is either *allowed* or *forbidden* for the agent, with nothing in between.
2. **Automated checks.** Validation runs before execution, verification after each step, and hard limits throughout.
3. **Ask or stop, don't guess.** When the request is unclear, the agent asks before it writes anything (TE-2.3a), about what it has found. When something
   is uncertain once it has started, the run stops safely and reports. It never improvises.

Answering an agent's questions isn't an approval: answers are data, like the prompt, and can't grant anything the
role forbids.

The coordinator design (doc 12) adds how the agent works within those limits: as independently as they allow, acting
first and reported on after, learning rules from the business's own work and keeping them, and knowing the trade
from the industry pack (`docs/principles.md`, 2026-12-07).

## In scope (current milestone)
- 3 launch tasks across 2–3 supported sites (first real site: Apartments.com Rental Manager, read-only)
- Tasks of up to roughly 5 subtasks; data may be included inline in the prompt (e.g., a list of rows)
- Credentials from a secrets store, or entered manually by users ahead of time for permitted sites
- Automated login, including TOTP-based MFA, by deterministic code or, per site, by Browser Use with placeholders
- Verification challenges at any point in a run, answered with a code from the agent's **email channel** (doc 09)
- Per-site permissions in the role (e.g. read-only on one site)
- Connected accounts: the customer's Google account, connected once by OAuth consent, used by the email channel
  (Gmail, read-only) and the tools capability (doc 10)
- The tools capability for Google Sheets (read first; writing is added when the utility task's last step needs it)
- User knowledge (formulas, site procedures, defaults, definitions) maintained by each user and applied to their runs
- Business knowledge (properties, units, utility accounts, rules) maintained by the manager, read by runs, with
  corrections proposed by runs and accepted by the manager (doc 11)
- The knowledge agent: business knowledge changes from the manager's instructions, other users' requests and runs'
  proposals, with the manager's review (doc 11)
- The property management industry pack: collections, glossary and rule templates (doc 11)
- Questions before writing when a request is too vague or a found item needs a decision (TE-2.3a, TE-2.16c)
- Granular subtasks, per-row record checks, and retry or re-plan of a single subtask (doc 02)
- PDF tools: list, add and fill form fields, extract text, on files in the customer's file store (doc 10)
- Autonomous execution with stop-and-report on blockers
- Run logs and outcome reports

## Out of scope (current milestone)
- Teaching by demonstration
- Human approval of plans or actions during a run (a manager reviewing a knowledge change set is not part of a run)
- Manual takeover, or human input once anything has been written. Answers to questions asked before writing, and
  review of rows before a write, are in scope (TE-2.3a, TE-2.13, TE-2.16c)
- Structured inputs other than the prompt. Files are added to the file store as a setup step, and a prompt refers to
  them by name (doc 10)
- Unsupported sites or open-ended web tasks
- Public API, mobile (scheduled tasks are in scope since 2026-12-11, doc 12 CO-8)
- Bypassing CAPTCHAs or bot detection
- **P1 (interface):** tools other than Google Sheets, PDF and business knowledge, the delegate capability (coordinators), SMS and other
  channels besides email, sending messages through channels, and customer self sign-up with many customers
- Push or hardware-key verification

## Success criteria
| Metric | Target |
|---|---|
| Completion rate on the eval set | ≥ 85% |
| Wrong-action rate | 0 on irreversible actions; < 2% overall |
| Safe-stop rate (blockers handled by stopping cleanly rather than guessing) | 100% |
| Login success rate (with valid credentials) | ≥ 95% |
| Verification success rate (challenge answered with a code from a connected channel) | ≥ 95% |
| Improvement over raw Browser Use | Clear, measurable improvement in completion rate |

## Launch task selection
Score each candidate 1–5 per criterion. Pick the top 3, including at least one task raw Browser Use has already failed on.

| Criterion | What good looks like |
|---|---|
| Frequency | Weekly or more, by more than one person |
| Pain | 10+ minutes of manual work per run |
| Site count | 1–2 sites per task |
| Reversibility | Mistakes are recoverable. **This weighs more heavily now that there are no runtime approvals.** |
| Verifiability | Success can be confirmed on the page |
| Prompt-describable | The full task and its data fit in one prompt |
| Login feasibility | Credentials can be stored; MFA and verification are TOTP, an emailed code, or absent |
| Automation permitted | Site terms allow automated access |

**Per selected task, deliver:** a reference prompt, checkable success criteria, a site profile for each site involved, and 5+ eval variants.
