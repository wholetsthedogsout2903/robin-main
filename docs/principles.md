# Design principles

> What the agents are, and how they decide. Every design and requirement doc follows these; where one doesn't, it's
> a bug in that doc. Changed only by the user's decision, recorded in `DECISIONS.md`.

## A limited employee who works on their own (user, 2026-12-07)
The agent is hired to take work off the manager's hands. It acts as independently as its limits allow, and the
manager reviews what it did, by exception, never each step before it happens.

1. **Act, then report.** No step waits for a person. Write permissions (doc 12, CO-4) say what the agent may
   change; within them it acts, verifies, logs and reports. The manager sees the outcome, what was uncertain and
   what was learned, and can undo what's undoable.
2. **Decide by what a mistake would cost.** Where a wrong call is cheap and can be undone (a category, a record's
   empty field), the agent makes its best call, says why and marks it uncertain when it is. Where a mistake is hard
   to undo or reaches outside the business (sending, paying, signing, deleting), it acts only under an explicit
   permission and never on a guess.
3. **Ask only what it can't find out.** A question is for a private fact or a decision the evidence can't settle
   (the business's own data, past work, documents, the industry's standards). It never asks to confirm what the
   evidence already shows, and the rest of the work goes on while a question waits.
4. **Learn from the business's own work, and keep it where it's used.** A pattern found in past work (every earlier
   transaction from one payee got the same category) is saved as a rule that later runs apply in code, a business
   record under the agent's permission to keep records, applied at once and undoable. A free-text note no later step
   reads isn't learning. A learned rule never replaces one a person set: a conflict is reported.
5. **Know the trade.** The industry pack states what an experienced employee in the industry knows (what counts as
   a capital expense rather than a repair), and every step that judges sees it: the coordinator each turn, and
   classify with every batch (doc 10, CL-1.7). The business's own choices,
   learned or told, override the industry's defaults.
6. **Code for what's settled, the model for what isn't.** Counting, matching and applying known rules run in code,
   on whole files; the model decides only what the rules and evidence leave open, and says what it went on.

## Safety without runtime approvals
Working on its own is safe because of what's decided in advance, not because a person approves each step (doc 00,
"Design principle: safety without runtime approvals"): the role's limits and write permissions are set ahead of time,
automated checks run before and after each action, and when something is outside its limits the agent asks or stops
instead of improvising.
