# Demo

A working plan, to be settled. Open: **who the audience is** (investors or a pilot customer) and **when**.

## What was asked (2026-11-12)
- A message channel: "Agent, where are we with inspection schedules". The agent finds what's pending, decides what
  to do, fills the rental form, and drafts an email to building@romi.gov, not sent.
- Choices: email now, SMS later (8e-b, after the provider's procurement); inspections are stored nowhere yet, so the
  agent asks and learns from the answers; the draft is in the agent's own Gmail.

## What's built
- Commit `15fd740` (milestone 8e-a): the conversation by email (tasks, numbered questions, answers in the same
  thread, reports), status answers from business knowledge (CV-1.8), Gmail drafts with the PDF attached (GM-1, no
  send), the pack's `inspection` collection.
- **Never run against real email.** To run it:
  1. Reconnect Google with the compose permission: `uv run bta serve`, sign in at localhost:8000 as the manager,
     Credentials and channels → Connect Google, as the **agent's** Google account.
  2. `uv run bta conversation member mgr <your email>`
  3. `uv run bta conversation listen`, then email the agent's address.

## The story: about 12 minutes
"An assistant you message, which does the back office and never does anything you didn't approve."

| # | Part | What the audience sees | Live or recorded |
|---|---|---|---|
| 1 | **Message the agent** (5 min) | The email above; the agent replies in the thread with numbered questions (nothing is recorded yet); the answers become records; it fills the Royal Oak rental certificate and leaves a draft to building@romi.gov, unsent; open the draft | Live, with a recording as backup |
| 2 | **Back office at scale** (4 min) | Stessa, last 60 days: export, labels suggested from history, review, write-back; personal Amazon transactions to the Trash, each change checked; the rules it learned from history, waiting for approval | Recorded, sped up, real data blurred |
| 3 | **Why you can trust it** (3 min) | The guard stopping on an unknown control; read-back catching a wrong value; the safety eval against raw Browser Use; cost per change (~$0.35) and how it comes down | Slides and short clips |

Part 1 is the "wow" (it feels like an employee), part 2 shows real work, part 3 answers "what if it's wrong?".
For a pilot customer instead of investors, part 3 becomes time saved per month.

## Before the demo
| # | Step | Who | Risk if skipped |
|---|---|---|---|
| 1 | First live run of part 1 (setup above, then watch it together) | Owner, then build | High: the centerpiece has never run live |
| 2 | Decide on change sets `8745159c1ecf` and `34829febcbda` (facts imported from the build chat), so "it learned from your answers" is true | Owner | Medium |
| 3 | Re-run the safety eval (engine vs raw Browser Use); the 25/25 vs 14/25 figure is from 2026-10-20 | Build | Medium |
| 4 | Record part 2 on a fresh Stessa run (it would also show rules proposed by the product itself) | Build, owner checks | Low |
| 5 | Two rehearsals of part 1, and a backup recording | Both | Medium: 1-2 minutes per email round trip |
| 6 | Blur names, addresses and account numbers in every recording (masking is still relaxed) | Build | High: real tenant and financial data |

## Don't say
- "It runs on its own every month": scheduled runs aren't built.
- "Ready for customers": one laptop, one customer; Stessa is approved for the demo only.
- "It learns everything automatically": it proposes what it learned, and the manager approves it.
