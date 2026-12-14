# 12 — Coordinator and Subagents

> **MVP specification.** This document is part of the Browser Task Agent MVP spec. Scope is defined in 00-overview.md, and build rules are in CLAUDE.md.
>
> **Priority key:** **P0** = required for the MVP; build it. **P1** = not part of the MVP; do not build it.
> **Built** = designed 2026-12-05 and built from 2026-12-05 to 12-08 (`bta co run`). **Partly built** says what's left.
> **Proposed** = designed, not built, and not yet P0 or P1.

Every run is worked by one **coordinator** and many small **subagents**. The coordinator keeps the objective, decides
what to research or do next, and launches a subagent for each question or action. It does no work itself. Each
subagent gets one small task with exactly what it needs, works it, and reports back. What they learn goes into the
run's **working session knowledge**, which every subagent of the run can read. The business's knowledge stays with
the coordinator, which hands a subagent only the facts its task needs.

The coordinator **is** the agent: the one worker the business sets up, with its identity, manager, channels,
logins, budget, what it may read, and an explicit list of what it may write. Its work is done by subagents, each an
instance of a small, general **subagent type**: one kind of research or one kind of write, on whatever its brief names
(CO-7). Nothing waits for review: a write happens only when one of the coordinator's write permissions allows it (CO-4).

This replaces the plan-then-execute flow (doc 02 TE-2, TE-3): the planner becomes the coordinator's judgment, turn by
turn; the step agents and the discover step become subagents; the run's memory (BK-9.5) becomes the working session
knowledge. Guardrails beyond write permissions are to be designed (below).

## Design principles
The agent is a limited employee who works on its own; how it decides is in `docs/principles.md`. This design is how
those principles are built.

## An example, end to end
"Bill the Marywood tenants for this month's water". The platform map (`docs/architecture/example.html`) draws
it turn by turn.

- **Start.** The coordinator states the objective (every active lease at the property has a one-time bill for its
  share of this month's water bill) and the test for done (one bill per active lease, each verified, the shares adding
  up to the bill).
- **Turn 1.** From the business's knowledge: one property on Marywood, no water account for it, and the requester's
  split formula. The property is settled without a subagent. Two **web-finders** start at once: is the water billed on
  BS&A Online; does the city have its own portal. The leases, and later the bills, mean several subagents on
  Apartments.com with one login, so the coordinator **opens a held session** there (CO-6) and starts a **site-reader**
  in it to list the active leases.
- **Turn 2.** The first web-finder reports the account on BS&A, public. The coordinator confirms it, stops the other
  web-finder, and starts a site-reader on BS&A with the account number. It reads the BS&A page the web-finder left in
  the session knowledge and starts there.
- **Turn 3.** The leases (three) and the bill (amount, period, due date, its PDF) come back; both are confirmed. A
  **calculator** runs the split formula by code. A site-reader in the held session reads each lease's own earlier
  water bills: the charge each new one will follow (CO-4.7).
- **Turn 4.** Three shares that add up to the bill. Three **site-editors** start, one row each, under the write
  permission "post one-time bills", each in its own tab of the held session, each with the Apartments.com site map
  (where earlier runs saw "Add a Bill" under a property's Transactions). Each row follows its lease's last water bill,
  with this bill's period and amount in place of the old ones. Code checks each brief first: the permission is the
  coordinator's, the type may submit, the rows are within its limits, the past charge it follows is named and was
  found on the lease itself, and no part that changes from bill to bill was copied or dropped. Then code holds the
  three writes and launches a **checker** (CO-1.7) with the request, today's date, the three rows and the run's record:
  the leases are the active ones, the period is this month's, and the turn-3 reader saw no bill for it on any lease
  yet. No gaps, so the three site-editors start.
- **Turn 5.** Two bills are posted and verified. The third site-editor lost its tab after clicking Save and can't tell
  whether the bill posted; it stops and reports. The coordinator doesn't retry blind: a site-reader looks at that
  lease.
- **Turn 6.** No bill for the period on that lease. The coordinator supersedes the "unsure" entry and starts a new
  site-editor with the same row, checked again before it goes.
- **Turn 7.** Verified. The coordinator closes the held session and finishes with the three bills and their sources.
  Code holds the finish and launches a checker again, with the answer and the evidence.
- **Turn 8.** The checker finds no gaps: three active leases, three bills, this month's period, shares adding up to
  the bill, each verified on the page. The finish stands: the objective is met. The BS&A account was added to the records by a
  records-keeper under "keep records" in turn 3, so next month's run settles it in turn 1. What the run learned is
  kept as lessons; the route the BS&A site-reader took to the bill PDF and the page that was a dead end go on the BS&A
  site map.

Subagents never talk to each other or to the requester. The coordinator reaches a subagent only through its brief and a
stop; a subagent answers only through its report. The session knowledge is what they share.

## Coordinator
| ID | Requirement | Priority |
|---|---|---|
| CO-1.0 | The coordinator is the agent: identity, manager, channels, logins, budget, read scope (the sites, services and record collections it may read) and write permissions (CO-4). An admin sets these in config; changes are logged (GA-1.5) | Built |
| CO-1.1 | Each run has one coordinator. It holds the **objective** (the requester's task, and the test for done it states when it starts), the **plan**, and the **working session knowledge**. It does no work: its only actions are launch a subagent, stop a subagent, open or close a browser session (CO-6), change the plan, change the session knowledge, ask the requester, and finish or stop the run | Built |
| CO-1.2 | It works in turns. Each turn it reads what changed (new reports, new session knowledge), checks the session knowledge against the objective, and decides what next. It finishes when the objective is met, with each point's source; **partly met** when it has done what can be done now, with each part left for later and why; or stops with why it can't be. A finish is checked first (CO-1.7) | Built |
| CO-1.3 | Only the coordinator reads the business's knowledge: records (doc 11), the requester's knowledge (doc 08), playbooks and rules. It settles what that knowledge answers itself before launching anyone, and checks every source it has before asking the requester (TE-2.3e) | Built |
| CO-1.4 | The plan is a living list of open questions and actions, each with its status and the subagent working it. Every change is a new version with its reason | Built |
| CO-1.5 | **It asks like a good employee: rarely, once, with a proposal.** It looks first (the requester's earlier answers, the records, the lessons, items of the same kind already done) and asks only what's still open and would cost if guessed wrong: a decision, an approval, a private fact, or a choice on a write that isn't undoable. Its questions go together in one round; each says what it looked at and its best guess, so most answers are a yes (code requires what it looked at). A run has a few question rounds (budget `question_rounds`); after them code doesn't ask and the run goes on. On an **undoable** write (CO-4.2), when what it saw points one way, it goes ahead on its best guess instead of asking and names it under assumed; code adds every named guess to the answer for the requester to correct, and shows them to the checker. Never a guess on an amount of money or a write that isn't undoable. Asking pauses the run; answers resume the coordinator where it was. **Each answer is kept as a lesson the moment it's given** (CO-3.4), with its question and the guess it confirms, so no later run asks it again | Built |
| CO-1.6 | Run limits and stopping a run: to be designed with the guardrails (below) | Proposed |
| CO-1.7 | **An independent check before writing and before finishing.** Robin doesn't mark its own work. At two points code holds what the coordinator decided and launches a **checker** (CO-7) with a brief code builds: the requester's words and their answers to the run's questions, the best guesses the coordinator named (CO-1.5), today's date, the objective, the knowledge the coordinator had (records, the requester's knowledge, the industry's terms, the lessons that match the task) and the run's record (each subagent's findings with their evidence, rows written or prepared, the session facts). Never the coordinator's reasoning or its own test for done. **Before a turn's writes:** the checker sees the writes about to go out; with any gap, code holds them back (the turn's other subagents still go) and the gaps go to the coordinator. **At a finish** "done" or "partial": it sees the proposed answer and what's left for later. The checker reports gaps, each with why: not what was asked (the wrong items or period, items left out, work already done this period), something with no evidence in this run (a claim no finding backs; how things stand now, which knowledge from earlier runs doesn't show), or a choice made without evidence (one of two identical options). It opens no site: the coordinator closes a gap with a reader, a changed write or a question to the requester, then launches the writes or finishes again. The second finish is final: **met** only if its check finds no gaps; otherwise code makes it **partly met**, with the gaps left for later and why. A finish "cannot" isn't checked | Built |

## Subagents
| ID | Requirement | Priority |
|---|---|---|
| CO-2.0 | Every subagent is an instance of a **type** from the catalog (CO-7); its brief can narrow the type, never widen it | Built |
| CO-2.1 | A subagent is small: **one question to research, or one action on one item**. It's launched with a **brief**: the goal, what counts as done, the facts the coordinator hands it, its site and that site's map, its scope, and its budget (steps, tokens, time) | Built |
| CO-2.2 | Kinds: **research** (read only: a site, a web search, a file, a sheet, a service read), **act** (one write on one item, under one of the coordinator's write permissions, CO-4), **compute** (a stored formula or expression, run by code, TE-2.7). Each kind needs a role that grants it (GA-1.13) | Built |
| CO-2.3 | Its scope is a subset of the coordinator's read scope that the coordinator picks: the sites, services and login it may use. Code refuses a brief that reaches outside it | Built |
| CO-2.4 | It never reads the business's knowledge, never launches another subagent, and never asks the requester. What it needs and doesn't have, it reports | Built |
| CO-2.5 | It ends with a **report**: **done** (its test for done was met), **partial** (some of it found), **stuck** (it went around the same pages without getting further), **not done**, or **blocked**; each finding with its evidence (the page, URL, file or screenshot); what it didn't get and why (not shown, behind a sign-in or a fee, an error, the site down); and what's left. A site-reader's or site-editor's report also has the **steps to use** for its goal next time (open, click, pick, type, submit, each with its label or text), each kept only when code finds it among the actions the subagent really took, with the page it was taken on; a browser subagent without them (cut off, or reporting none) has its route instead, kept by code from its actions; and, when it went in circles, its **dead end** (the pages it kept returning to) and which earlier subagents ended on the same pages. Findings in a partial or stuck report count like any others. Its findings go into the session knowledge; the coordinator decides whether they're enough | Built |
| CO-2.6 | The coordinator can stop a subagent at any time. What it found before it stopped is kept, marked as from a stopped subagent | Built |
| CO-2.7 | **One site per subagent.** A site-reader, site-editor or site-remover works on exactly one site, named in its brief; code refuses a brief naming two. It starts on that site and may follow the site to any domain it leads to (a payment provider, a document host): a site's hand-offs change too often to list. Sign-in details are typed only on the site's own domains. Work across sites is one subagent per site, joined by the coordinator in the session knowledge | Built |
| CO-2.8 | **The web-finder is the exception:** it may open any public page, to find where something is, but it never signs in, never fills anything but a search box, and never writes. It reports where (the site and the page); a site-reader then reads it there | Built |
| CO-2.9 | **Site maps: read during a run, changed only after it.** The coordinator sees the site map (SP-1.8) of every site in its read scope and hands a browser subagent the map of its one site in its brief. A subagent only reads the map; nothing it does changes it. Code keeps each subagent's trail in the run's log (the pages it reached, the actions on each, the route to what it found) and puts the route in its report. Within the run, the coordinator hands the steps to use (or a route) that worked to the next subagent on that site as a given fact | Built |
| CO-2.10 | **Site notes** (to be replaced by doc 04 SP-2.3, proposed 2026-12-14). When it finishes, the coordinator proposes what later runs should know about a site: a route that worked, a page that was a dead end, each with the page it's about and the subagent whose route showed it. Code adds them to the site map when the run ends, with the run that saw them. The site map changes in this one place, never during a run | Proposed |
| CO-2.11 | **A browser subagent's budget is steps**, with a time limit only as a backstop. The browser library warns it at three quarters of its steps and allows only finishing on its last step, asking for everything it found. Everything the library tells the model (its loop nudges, budget warnings and forced finish) is kept with the step in the subagent's record | Built |
| CO-2.12 | **Going in circles.** Code watches what a browser subagent's pages show. When its last page changes all went back to pages it had already seen, it's told once; if it keeps circling, only finishing is allowed and it ends **stuck** with what it found. A second try at the same thing is allowed; one that ends at the same dead end is reported as such, and the coordinator takes what it has | Built |
| CO-2.13 | **Downloads are kept.** A PDF, CSV or XLSX file a site subagent downloads (an export, a bill) goes to the file store with the run, the site and the subagent; its report lists it (with the rows of a CSV) and the session knowledge notes it, so the coordinator can hand it to a file-processor (CSV, XLSX) or a file-reader (PDF). For a long list a site can export, one export is read instead of the pages A browser subagent never reads a downloaded file itself (code refuses it): a whole file read through the page model is seen only in part, at the highest cost | Built |
| CO-2.14 | **Files are worked on in code.** A file-processor works on a whole CSV or XLSX file through the tables service: its shape (columns, rows, blanks per column, a few example rows), counts by column (how rows already done were labeled), filtered copies, and a label for each row. Each result is a new file with its shape, never all its rows, so a file of any size stays a file. A file a service subagent makes is listed under files in its report and noted in the session knowledge. A file-reader reads PDFs, Google Sheets and email | Built |
| CO-2.15 | **A learner finds out how the business works.** A learner works on one site, or on files from the file store, named in its brief, and only reads. It learns every label the industry's terms say an item gets, even when its goal names one. Its job is to find out as much as it can about how the business does its work: what decides how each kind of item is labeled, filled in or handled, what it relates to among the business's records, and what's always, mostly or not true, each lesson with how strong it is and where the evidence is. It sees the industry pack's glossary, so it looks first for what matters in the industry. Its lessons are kept as lessons (BK-9.1) when the run ends, whatever the coordinator keeps and however the run ends, and every later run sees the ones matching its task. The coordinator doesn't work out patterns itself: it launches a learner. A learner on a site that can export what it would learn from exports it and hands the file back, for a learner on the file. Lessons are kept once: the coordinator's own list drops a fact that only restates a lesson | Built |
| CO-2.16 | **Files are learned from in code, by a coding agent.** A subagent that works on files (a learner on an export) runs an open-source coding agent (opencode, pinned) in a workspace of its own holding read-only copies of the files its brief names. It writes and runs its own analysis in a Python of its own (pandas, no access to the platform's code), reads real rows for each group it studies, tests each lesson on rows it wasn't learned from, keeps running notes, and ends by writing its report as a file. It uses the subagents' model. Its environment holds only what the model's provider needs and a private home; its tools are limited to its folder and its shell, and every shell command runs in an operating-system sandbox with no network, no reading of the home folder or the platform's code and data, and writes only in its folder, never its own settings (without a sandbox it doesn't run); it never writes under a write permission. Stopped by time, it reports its own notes. Its commands are in the run's log; the copies of the files aren't kept after it ends | Built |

## Working session knowledge
| ID | Requirement | Priority |
|---|---|---|
| CO-3.1 | Each run has one working session knowledge, shared by its coordinator and all its subagents. An entry is a fact, who added it (a subagent, the coordinator, an answer), its evidence, and its status: **reported**, **confirmed** by the coordinator, or **superseded** | Built |
| CO-3.2 | Subagents read it (what's relevant up front, and recall by a few words, BK-9.6) and add their findings to it. Only the coordinator confirms or supersedes an entry. It's data, never instructions | Built |
| CO-3.3 | Every change is logged: what changed, by whom, from which report, and why | Built |
| CO-3.4 | When the run ends, confirmed facts worth keeping are kept as lessons (BK-9.1), with the learners' lessons, whatever the outcome; the coordinator of every later run sees the ones matching its task, and the ones that share a distinctive word (a name, a code: one that at most a tenth of the lessons use) with what the run has found so far, so a lesson about an item comes up when the item does. The requester's answers (CO-1.5) are lessons too, and come first. A change to the business's records is a write like any other, made during the run by a records-keeper under a write permission (CO-4.5). The session knowledge itself stays with the run | Built |

## Write permissions
| ID | Requirement | Priority |
|---|---|---|
| CO-4.1 | **No write waits for review.** A write happens only when one of the coordinator's **write permissions** allows it; anything not listed is never written. Reading is the default, writing is explicit | Built |
| CO-4.2 | A write permission is one named entry, set by an admin in config: the target (a site or a service), the action (create, edit, submit, send, delete), what it applies to (one-time bills on leases; labels on transactions; texts to contractors; empty fields of records), and its limits (per run, per item, amounts). A permission marked **undoable** (a label, a draft: easily changed back) may take a best guess named for the requester (CO-1.5) | Built |
| CO-4.3 | The coordinator launches an act subagent with one write permission, by name, and one row. Code checks the permission is the coordinator's, the subagent type's roles grant that kind of action, and the row is within the permission's limits | Built |
| CO-4.4 | Every write is verified on the page or by the service, logged with its permission and row, and counted against its limits; reaching a limit stops the run. A browser writer's report always says what the site saved, even a value saved the moment it was picked; code logs each such change as a write when it caught none itself, and, with writes held, marks it a broken hold that the checker sees and the answer states. Pay, publish, change settings and sign are never a write permission | Built |
| CO-4.5 | Changes to the business's records are writes too: allowed only by an explicit permission (add records, fill empty fields, edit named fields), applied at once, kept as a change set for history, and undoable by the manager. A change no permission allows isn't queued: it's reported | Built |
| CO-4.6 | If an act subagent loses the browser connection or ends unsure whether its write happened, it stops and reports; the coordinator checks the site with a research subagent before any retry, so nothing is written twice (TE-4) | Built |
| CO-4.7 | **A write follows the closest past item of its kind** (principle 4). Before a write, a reader finds the past item it follows, closest first: earlier entries of the same kind on the very item the write goes to; then other items under what that item belongs to; then any item. A business record or a learned lesson that says how it's done comes first. The write's brief names where the past item was found and gives its values by the row's names. Code refuses the brief when it doesn't say where its past item came from; when it follows one from a farther place without naming the subagents of the run that looked closer and found none; when a part of the past item that changes from item to item (a date, a period, an amount, a number) is dropped from the row's value, or a text with a date in it is copied unchanged, instead of filled from this item's own facts; or when a value of the row is a date before today and the brief doesn't say why that's right. A delete follows no past item | Built |

## Browser sessions the coordinator holds
| ID | Requirement | Priority |
|---|---|---|
| CO-6.1 | When the plan shows several subagents will work on the same site with the same login (a list, then each item on it; several reads of one portal), the coordinator opens a **held session** for that site and login, and keeps it signed in while that work lasts. Code signs in once, the usual way (check first, sign in only if needed); subagents don't each sign in | Built |
| CO-6.2 | A subagent's brief can name a held session. It then works in its own tab of that session, starting from the page the brief gives, or from where the session's last subagent left off when it continues that work. It can't sign out, switch logins or close the session | Built |
| CO-6.3 | Before handing a held session to a subagent, code checks it's still signed in and signs in again if it has expired. A subagent that loses its tab loses only its tab: the session stays open for the next one | Built |
| CO-6.4 | The coordinator closes a held session when no planned work needs it, and every held session closes when the run ends or waits; its cookies are written back to the agent's profile. A site used once gets no held session: its one subagent signs in as usual | Built |
| CO-6.5 | Held sessions are logged: when each was opened and closed and why, each sign-in, and which subagents used it | Built |
| CO-6.6 | A held session that can't be opened (a blocker, a sign-out that didn't take) doesn't stop the run: the coordinator is told why on its next turn and decides. A login the coordinator names that the site doesn't have means the site's only login when it has one, and a site with one login is never signed out to switch. Only a password the site rejects or reports expired marks the credential as failing | Built |

## Subagent types
| ID | Requirement | Priority |
|---|---|---|
| CO-7.1 | Subagents come from a catalog of **types** in config. A type is general: one kind of research or one kind of write, on whatever site, file or service its brief names. It has a name, what it's for, its kind (research, act, compute), the general roles it holds (GA-1.13), its prompt, and a default budget | Built |
| CO-7.2 | The coordinator picks the type for each task and writes the brief; the brief narrows the type (one site, one login, one item) and can't widen it. The one exception is the checker, which code launches with a brief code builds (CO-1.7) | Built |
| CO-7.3 | The specifics of a task live in the brief, the write permission and the site profile, never in a type. A new kind of work is a new brief (and, if it writes, a new write permission), not a new type. Types never name a customer, site or industry | Built |
| CO-7.4 | A type holds **at most three roles**. Work that needs more is two types, so each stays small; config that gives a type a fourth role is refused when it loads | Built |

The catalog:

| Type | Kind | Does one | Roles |
|---|---|---|---|
| web-finder | research | Finds where something is on the web: which address a name means, which site holds an account | web-searcher, web-reader |
| site-reader | research | Reads facts or a list from one site, signed in or not | web-reader |
| file-reader | research | Reads one PDF, Google Sheet or email | document-handler |
| file-processor | research | Works on a whole CSV or XLSX file in code: shape, counts, filtered and labeled copies, each a new file | document-handler |
| learner | research | Finds out how the business does its work from one site, or from files in code (CO-2.16), as lessons with their strength, kept for later runs | web-reader, document-handler |
| site-editor | act | One create, edit or submit on one item on one site | web-reader, web-editor |
| site-remover | act | One delete on one item on one site; apart from site-editor because deleting is riskier | web-reader, web-remover |
| service-writer | act | One write through a service: a text, an email draft, a filled copy of a form, a sheet update, a document sent for signature | text-communicator, email-drafter, document-handler |
| records-keeper | act | One change to the business's records | records-keeper |
| calculator | compute | One stored formula or expression, run by code, no model | none |
| checker | research | Checks a turn's writes before they go out, and a run's result before it finishes, against the request and the run's own record (CO-1.7): what's not what was asked, unbacked, or picked without evidence. Launched by code, never by the coordinator; opens no site | none (reads only the run's record) |

## Guardrails
To be designed (2026-12-05). For now the design has only what's above: the coordinator's read scope and write
permissions, the type's roles, one site per subagent, and the brief that narrows them. Still open: which actions are
never allowed, how a page action is classified, run limits, stopping a run, how untrusted page content is handled,
where each guardrail is defined, and how a subagent gets its own set.

## Seeing what happened
| ID | Requirement | Priority |
|---|---|---|
| CO-5.1 | **Coordinator log**: every turn, with exactly what it was shown, what it decided and why, and what it did (launched, stopped, changed). The plan's versions and the session knowledge's change log sit beside it | Built |
| CO-5.2 | **Subagent record**: the brief exactly as given (its text, the facts handed over, scope, budget), every step (what the model was shown, what it decided, the action and its result, the screenshot), the report, its tokens and time, and how it ended (done, not done, blocked, stopped, and by whom) | Built |
| CO-5.3 | The run page shows the coordinator's timeline with each subagent under the turn that launched it; opening a subagent shows its record (CO-5.2). Secrets never appear in either (CR-2.2) | Built |

## Scheduled tasks
Added 2026-12-11 (user: "Add a feature to schedule a task on a cadence (with an UI)"); scheduled runs were out of scope
until then.

| ID | Requirement | Priority |
|---|---|---|
| CO-8.1 | A requester schedules a task in their own words on a cadence: every day, every week on a weekday, or every month on a day (a day past the month's end is its last day), at a time of day in the requester's time zone (taken from their browser). Code works out each next time; the same wall-clock time holds across daylight-saving changes. The task is screened as a run's prompt is, when it's scheduled | P0, Built |
| CO-8.2 | When a schedule comes due, the server starts it as a coordinator run under the person who scheduled it, with writes held if the schedule says so; the run names its schedule. Slots missed while the server was down run once, not once each | P0, Built |
| CO-8.3 | One browser profile runs one task at a time: a due schedule waits while the agent is busy and starts when it's free. Paused, a schedule starts nothing; resumed, it starts at its next time from then, without making up missed ones | P0, Built |
| CO-8.4 | The Scheduled page lists a person's schedules (an admin sees all) with the cadence in words, the next time, and recent runs, and creates, pauses, resumes and deletes them. Only the owner or an admin changes one. Deleting keeps its past runs | P0, Built |

## Open questions
- Several browser subagents at once on one agent's profile: one tab each in a shared Chromium, or one at a time.
- Two logins on one site at the same time (CO-6): one profile holds one site session, so a second login needs its own
  browser context, or the work runs one login after the other.
- Web search: through the browser on a search site (in the agent's scope), or a search service (procurement).
- How much of the session knowledge a subagent sees up front: all of it, or what the coordinator picks for its brief.
- Cost: many small model calls instead of a few large ones; subagent kinds may need smaller, cheaper models.
- Whether one coordinator config serves every kind of task for a business, or a business sets up several (by team,
  by trust level), each with its own write permissions.
- Whether a general type needs a variant for one site (extra prompt text) when evals show it struggles there, or
  whether the site map and profile are always enough.
- Evals: a case per subagent type (a brief and its expected report) beside the end-to-end cases (EV-7).
- Whether the manager reviews site notes before code adds them to a site map at a run's end, or they're added at once and
  can be removed.
