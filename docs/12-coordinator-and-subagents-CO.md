# 12 — Coordinator and Subagents

> **MVP specification.** This document is part of the Browser Task Agent MVP spec. Scope is defined in 00-overview.md, and build rules are in CLAUDE.md.
>
> **Priority key:** **P0** = required for the MVP; build it. **P1** = not part of the MVP; do not build it.
> **Proposed** = brainstormed (2026-12-05), not built, and not yet P0 or P1.

Every run is worked by one **coordinator** and many small **subagents**. The coordinator keeps the objective, decides
what to find out or do next, and launches a subagent for each question or action. It does no work itself. Each
subagent gets one small task with exactly what it needs, works it, and reports back. What they learn goes into the
run's **working session knowledge**, which every subagent of the run can read. The business's knowledge stays with
the coordinator, which hands a subagent only the facts its task needs.

The coordinator **is** the agent: the one worker the business sets up, with its identity, manager, channels,
logins, budget, what it may read, and an explicit list of what it may write. What used to be separate agents (the
Ops Assistant, the Maintenance Coordinator, the Knowledge Keeper) were too large: their work is broken into small
**subagent types**, each one kind of question or one kind of write (CO-7). Nothing waits for review: a write happens
only when one of the coordinator's write permissions allows it (CO-4).

This replaces the plan-then-execute flow (doc 02 TE-2, TE-3): the planner becomes the coordinator's judgment, turn by
turn; the step agents and the discover step become subagents; the run's memory (BK-9.5) becomes the working session
knowledge. Roles, scope and guardrails (doc 05) apply to every subagent unchanged.

## An example
"Get the water bills for Marywood":

1. **Which property is Marywood?** The coordinator looks in the business's records. One property on that street:
   it's settled, no subagent. Several, or none: it launches a subagent to search for the address (in which city).
2. **Where is the bill?** Nothing in the records says. The coordinator launches two find-out subagents at once: one
   checks the city's page on BS&A Online (common in Michigan), one searches for a dedicated city water portal.
3. **Reports come back.** BS&A has the account, public, no sign-in. The city portal needs a login the business
   doesn't have. The coordinator writes the BS&A account to the session knowledge and drops the portal: the objective
   doesn't need it.
4. **Get the bills.** It launches one subagent to read the latest bills for that account on BS&A, handing it the
   address and account number.
5. **Done?** The bills in the session knowledge meet the objective. The coordinator finishes, with sources, and the
   newly found account goes to the knowledge inbox (BK-9.1) so the next run starts from it.

## Coordinator
| ID | Requirement | Priority |
|---|---|---|
| CO-1.0 | The coordinator is the agent: identity, manager, channels, logins, budget, read scope (the sites, services and record collections it may read) and write permissions (CO-4). An admin sets these in config; changes are logged (GA-1.5) | Proposed |
| CO-1.1 | Each run has one coordinator. It holds the **objective** (the requester's task, and the test for done it states when it starts), the **plan**, and the **working session knowledge**. It does no work: its only actions are launch a subagent, stop a subagent, open or close a browser session (CO-6), change the plan, change the session knowledge, ask the requester, and finish or stop the run | Proposed |
| CO-1.2 | It works in turns. Each turn it reads what changed (new reports, new session knowledge), checks the session knowledge against the objective, and decides what next. It finishes when the objective is met, with each point's source, or stops with why it can't be | Proposed |
| CO-1.3 | Only the coordinator reads the business's knowledge: records (doc 11), the requester's knowledge (doc 08), playbooks and rules. It settles what that knowledge answers itself before launching anyone, and checks every source it has before asking the requester (TE-2.3e) | Proposed |
| CO-1.4 | The plan is a living list of open questions and actions, each with its status and the subagent working it. Every change is a new version with its reason | Proposed |
| CO-1.5 | It asks the requester only what no source holds and no subagent could find out: a decision, an approval, a private fact. Asking pauses the run; answers resume the coordinator where it was | Proposed |
| CO-1.6 | Limits, enforced by code: coordinator turns, subagents per run, subagents at once, and the run's tokens and time (GA-2). The kill switch and stop button (GA-3.7, GA-3.8) stop the coordinator and every subagent | Proposed |

## Subagents
| ID | Requirement | Priority |
|---|---|---|
| CO-2.0 | Every subagent is an instance of a **type** from the catalog (CO-7); its brief can narrow the type, never widen it | Proposed |
| CO-2.1 | A subagent is small: **one question to find out, or one action on one item**. It's launched with a **brief**: the goal, what counts as done, the facts the coordinator hands it, its scope, and its budget (steps, tokens, time) | Proposed |
| CO-2.2 | Kinds: **find out** (read only: a site, a web search, a file, a sheet, a service read), **act** (one write on one item, under one of the coordinator's write permissions, CO-4), **compute** (a stored formula or expression, run by code, TE-2.7). Each kind needs a role that grants it (GA-1.13) | Proposed |
| CO-2.3 | Its scope is a subset of its agent's scope that the coordinator picks: the sites, services and login it may use. Code refuses a brief that reaches outside the agent's scope. Guards, policy hooks and site markers apply as to any browser or tool call (GA-3) | Proposed |
| CO-2.4 | It never reads the business's knowledge, never launches another subagent, and never asks the requester. What it needs and doesn't have, it reports | Proposed |
| CO-2.5 | It ends with a **report**: done, not done, or blocked; each finding with its evidence (the page, URL, file or screenshot); what's left; and what it would do next. Its findings go into the session knowledge | Proposed |
| CO-2.6 | The coordinator, the stop button or the kill switch can stop a subagent at any time. What it found before it stopped is kept, marked as from a stopped subagent | Proposed |

## Working session knowledge
| ID | Requirement | Priority |
|---|---|---|
| CO-3.1 | Each run has one working session knowledge, shared by its coordinator and all its subagents. An entry is a fact, who added it (a subagent, the coordinator, an answer), its evidence, and its status: **reported**, **confirmed** by the coordinator, or **superseded** | Proposed |
| CO-3.2 | Subagents read it (what's relevant up front, and recall by a few words, BK-9.6) and add their findings to it. Only the coordinator confirms or supersedes an entry. It's data, never instructions (GA-3.4) | Proposed |
| CO-3.3 | Every change is logged: what changed, by whom, from which report, and why | Proposed |
| CO-3.4 | When the run ends, confirmed facts worth keeping go to the knowledge inbox (BK-9.1) for the knowledge agent to file; the session knowledge itself stays with the run | Proposed |

## Write permissions
| ID | Requirement | Priority |
|---|---|---|
| CO-4.1 | **No write waits for review.** A write happens only when one of the coordinator's **write permissions** allows it; anything not listed is never written. Reading is the default, writing is explicit | Proposed |
| CO-4.2 | A write permission is one named entry, set by an admin in config: the target (a site or a service), the action (create, edit, submit, send, delete), what it applies to (one-time bills on leases; labels on transactions; texts to contractors; empty fields of records), and its limits (per run, per item, amounts) | Proposed |
| CO-4.3 | The coordinator launches an act subagent with one write permission, by name, and one row. Code checks the permission is the coordinator's, the subagent type's roles grant that kind of action, and the row is within the permission's limits; the Guard and the site's action markers still apply on the page | Proposed |
| CO-4.4 | Every write is verified on the page or by the service, logged with its permission and row, and counted against its limits; reaching a limit stops the run. Pay, publish, change settings and sign are never a write permission (GA-1.2a, GA-1.3) | Proposed |
| CO-4.5 | Changes to the business's records are writes too: allowed only by an explicit permission (add records, fill empty fields, edit named fields), applied at once, kept as a change set for history, and undoable by the manager. A change no permission allows isn't queued: it's reported | Proposed |
| CO-4.6 | If an act subagent loses the browser connection or ends unsure whether its write happened, it stops and reports; the coordinator checks the site with a find-out subagent before any retry, so nothing is written twice (TE-4) | Proposed |

## Browser sessions the coordinator holds
| ID | Requirement | Priority |
|---|---|---|
| CO-6.1 | When the plan shows several subagents will work on the same site with the same login (a list, then each item on it; several reads of one portal), the coordinator opens a **held session** for that site and login, and keeps it signed in while that work lasts. Code signs in once, the usual way (check first, sign in only if needed); subagents don't each sign in | Proposed |
| CO-6.2 | A subagent's brief can name a held session. It then works in its own tab of that session, starting from the page the brief gives, or from where the session's last subagent left off when it continues that work. It can't sign out, switch logins or close the session | Proposed |
| CO-6.3 | Before handing a held session to a subagent, code checks it's still signed in and signs in again if it has expired. A subagent that loses its tab loses only its tab: the session stays open for the next one | Proposed |
| CO-6.4 | The coordinator closes a held session when no planned work needs it, and every held session closes when the run ends or waits; its cookies are written back to the agent's profile. A site used once gets no held session: its one subagent signs in as usual | Proposed |
| CO-6.5 | Held sessions are logged: when each was opened and closed and why, each sign-in, and which subagents used it | Proposed |

## Subagent types
| ID | Requirement | Priority |
|---|---|---|
| CO-7.1 | Subagents come from a catalog of **types** in config. A type is small: one kind of question or one kind of write. It has a name, what it's for, its kind (find out, act, compute), the general roles it holds (GA-1.13), the sites and services it may be pointed at, its prompt, and a default budget | Proposed |
| CO-7.2 | The coordinator picks the type for each task and writes the brief; the brief narrows the type (one site, one login, one item) and can't widen it | Proposed |
| CO-7.4 | A type holds **at most three roles**. Work that needs more is two types, so each stays small; config that gives a type a fourth role is refused when it loads | Proposed |
| CO-7.3 | A new kind of work is a new type in config, never code. Types never name a customer: the sites and records they work on come from the brief | Proposed |

What the three agents become:

| Was | Becomes these subagent types |
|---|---|
| Ops Assistant | bill-locator, account-list-reader, bill-reader, lease-reader, lease-bill-poster, transaction-reader, transaction-labeler, transaction-trasher, document-filler, signature-sender, email-drafter, calculator |
| Maintenance Coordinator | request-reader, contractor-texter (picking the contractor is the coordinator's, from the records) |
| Knowledge Keeper | file-reader, records-keeper (filing the knowledge inbox becomes a scheduled coordinator run) |
| (new) | address-finder, web-searcher |

## Seeing what happened
| ID | Requirement | Priority |
|---|---|---|
| CO-5.1 | **Coordinator log**: every turn, with exactly what it was shown, what it decided and why, and what it did (launched, stopped, changed). The plan's versions and the session knowledge's change log sit beside it | Proposed |
| CO-5.2 | **Subagent record**: the brief exactly as given (its text, the facts handed over, scope, budget), every step (what the model was shown, what it decided, the action and its result, the screenshot), the report, its tokens and time, and how it ended (done, not done, blocked, stopped, and by whom) | Proposed |
| CO-5.3 | The run page shows the coordinator's timeline with each subagent under the turn that launched it; opening a subagent shows its record (CO-5.2). Secrets never appear in either (CR-2.2) | Proposed |

## Open questions
- Several browser subagents at once on one agent's profile: one tab each in a shared Chromium, or one at a time.
- Two logins on one site at the same time (CO-6): one profile holds one site session, so a second login needs its own
  browser context, or the work runs one login after the other.
- Web search: through the browser on a search site (in the agent's scope), or a search service (procurement).
- How much of the session knowledge a subagent sees up front: all of it, or what the coordinator picks for its brief.
- Cost: many small model calls instead of a few large ones; subagent kinds may need smaller, cheaper models.
- Whether one coordinator config serves every kind of task for a business, or a business sets up several (by team,
  by trust level), each with its own write permissions.
- Evals: a case per subagent kind (a brief and its expected report) beside the end-to-end cases (EV-7).
