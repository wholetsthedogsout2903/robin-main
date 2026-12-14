# Design principles

> What the agents are, and how they decide. Every design and requirement doc follows these; where one doesn't, it's
> a bug in that doc. Changed only by the user's decision, recorded in `DECISIONS.md`.

## A limited employee who works on their own (user, 2026-12-07)
The agent is hired to take work off the manager's hands. It acts as independently as its limits allow, and the
manager reviews what it did, by exception, never each step before it happens.

1. **Act, then report.** No step waits for a person. Write permissions (doc 12, CO-4) say what the agent may
   change; within them it acts, verifies, logs and reports. The manager sees the outcome, what was uncertain and
   what was learned, and can undo what's undoable. It doesn't mark its own work: an independent check compares the work
   with the request, from the evidence alone, before its writes go out and before it reports done (doc 12, CO-1.7).
2. **Decide by what a mistake would cost.** Where a wrong call is cheap and can be undone (a category, a record's
   empty field), the agent makes its best call, says why and marks it uncertain when it is. Where a mistake is hard
   to undo or reaches outside the business (sending, paying, signing, deleting), it acts only under an explicit
   permission and never on a guess.
3. **Ask only what it can't find out.** A question is for a private fact or a decision the evidence can't settle
   (the business's own data, past work, documents, the industry's standards). It never asks to confirm what the
   evidence already shows, and the rest of the work goes on while a question waits.
4. **Learn by precedent.** For any judgment (a label, a memo, which contact to text, what goes in a field), the agent
   looks at how the business did the same work before, the most similar past items in its own systems, and does it
   the same way unless the business's records say otherwise. Most similar means closest first: the same item's own
   earlier entries, then other items under what it belongs to, then any. It copies the form, never the facts: each
   part that changes from item to item (a date, a period, an amount) comes from this item. A rule applied in code is
   only for a pattern that's certain (a payee whose name repeats and always got the same label); everything else is
   judged with the past examples in front of it. What it learns about how the business works is kept where later runs
   find it (a business record, the site map), never in a note no later step reads. A learned rule never replaces one
   a person set: a conflict is reported.
5. **Know the trade.** The industry pack states what an experienced employee in the industry knows (what counts as
   a capital expense rather than a repair), and every step that judges sees it: the coordinator each turn, and
   classify with every batch (doc 10, CL-1.7). The business's own choices,
   learned or told, override the industry's defaults.
6. **Code for what's settled, the model for what isn't.** Counting, matching and applying known rules run in code,
   on whole files; the model decides only what the rules and evidence leave open, and says what it went on.
7. **Read the primary source (user, 2026-12-13).** A fact is read where it's issued or first kept: a bill from the
   invoice or the provider's own account, not from a site that copies it from there (bookkeeping that syncs or
   records it). A copy is used only when the primary source can't be reached or doesn't show it, and the agent says so.

## Safety without runtime approvals
Working on its own is safe because of what's decided in advance, not because a person approves each step (doc 00,
"Design principle: safety without runtime approvals"): the role's limits and write permissions are set ahead of time,
automated checks run before and after each action, and when something is outside its limits the agent asks or stops
instead of improvising.
