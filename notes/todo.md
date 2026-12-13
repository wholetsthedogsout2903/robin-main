# Todo

The open work, as of 2026-12-13. One line or two per item: the detail lives in the run it names, `DECISIONS.md`,
the docs or git history. Done work goes to [`progress.md`](progress.md); workflows' status is in
[`workflows.md`](workflows.md), the pilot in [`pilot.md`](pilot.md), costs in [`costs.md`](costs.md).
**[spec]**: a spec change comes first. Ordered by value within each group.

**Yours (product owner)**
- [ ] Decide on fixes 1 to 3 from the workflows baseline (Coordinator, below).
- [ ] water-bills-stessa-apartments: read the bill from Stessa or the city's BS&A site, and its true amount ($305.92
      is the previous bill's payment).
- [ ] Run `b8941d48ca66` (single-bill-apartments) waits for its memo answer: answer or stop it.
- [ ] Check robin-evals' `masters/basics.yaml`, then run the basics suite.
- [ ] Push main (69 commits ahead of origin).
- [ ] Property notes from `7515327b5385` and `052a69754bec` were left out (the properties changed since): a run
      drafts them again.
- [ ] McDougall: approve or drop the two $88.62 charges in `71698b1805f2`; fix the due dates of the two 11/08 bills.
- [ ] 1959 Lawrence: 14 unbilled water bills ($1,143.14), once memo and due dates are decided.
- [ ] Units (answered 12-13: all single-family except 2277 Lawrence, rented by the room, 7700 Reuter and 9537
      McDougall): enter them yourself on the Business page, or answer when a run asks; the build chat can't write
      records. 2277 Lawrence's shared bills split by units (user, 12-13).
- [ ] Texting: Twilio out of trial; the contractor text template; two contractors in one trade; emergencies.
- [ ] Google sign-in: add `http://localhost:8000/auth/google/callback` to the OAuth client's redirect URIs, restart;
      publish the consent screen before outside users.
- [ ] Rotate the DWSD personal-linh password (breached); decide whether to scrub it from git history.
- [ ] Terms reviews (`TODO(ToS)`) for Apartments.com, DTE, BS&A, DWSD and Stessa before any customer use.
- [ ] Demo: who and when.

**Coordinator and subagents (doc 12)**
- [ ] Fix 1 (proposed): log a write only when the site saved something; an unverified irreversible click stays an
      attempt (`25b1459af190` logged three payment-flow clicks as writes).
- [ ] Fix 2 (proposed): go ahead on a best guess for wording (a memo) and name it at the finish; never guess an
      amount (`b8941d48ca66`).
- [ ] Fix 3 (proposed): readers report a bill's charges apart from its balance due (`5a3095c90904` read $0.00).
- [ ] Pick logging: log only the option's click, with its label, not the dropdown's too ("picked ''",
      `a9fc1e31d31e`, `7739fb527beb`).
- [ ] Next (decided 12-13): one status for a run waiting on answers (`waiting_for_answers` vs
      `waiting_for_answer`); today only `bta co answer` works.
- [ ] A turn that asks launches nothing (`c01ae2bcd107` relaunched dropped writes twice). Proposed: launch, then wait.
- [ ] Two identical items in one multi-row write are refused (`a9fc1e31d31e`). Proposed: number them ("1 of 2").
- [ ] Merge lessons by topic, one current lesson per topic (162 active, many repeats). Open: contradictions by
      evidence or by the manager; free or fixed topics.
- [ ] Files pile up as copies of copies: name downloads by run and site; hand a file-processor the source file and
      the earlier filter, not the last copy.
- [ ] Writes on long list pages cost 100k to 220k tokens a row (the 50-row page sent each step).
- [ ] A file-processor at its step limit ends with nothing; its last step should report what it saw.
- [ ] Show the coordinator its token budget each turn.
- [ ] On resume, screenshot numbering restarts and overwrites earlier screenshots.
- [ ] Site notes (CO-2.10): code adds a run's steps to use and dead ends to the site map at its end.
- [ ] The most similar past work for every judging subagent, not only writes and classify (principle 4).
- [ ] A learner on files on the Linux VM needs bubblewrap.
- [ ] Next (decided 12-13): retire the planner flow (`bta run`), its prompts, tests and `investigate_*` settings;
      the coordinator, schedules, email and web app still import `bta/engine/`. **[spec]**
- [ ] Run limits and stopping a run (CO-1.6), with the guardrails. **[spec]**

**Evals (robin-evals)**
- [ ] Commit the scorer fixes made after the baseline.
- [ ] Rerun workflows after fixes 1 to 3, against baseline `e1296530` (1 of 7, about 4.1M tokens); it also covers
      the learner and checker model changes (EV-4).
- [ ] Keep eval runs' lessons out of the lessons, or mark them.
- [ ] A backtest the agent hasn't seen (labels after its lessons, or a property kept out).
- [ ] robin-main's own eval set (`bta eval`) last ran on the planner: rerun or retire it; settle OQ-18.

**Sign-in and sessions**
- [ ] DTE (`ac129e8e24e5`) and DWSD end "unknown security challenge": sign in to DTE by hand once; a timed-out
      sign-in is a browser problem (`login.py`); DWSD to code-mode sign-in.
- [ ] Keep a site's session between runs.
- [ ] Retry a dropped model connection (`RemoteDisconnected`) like a timeout (NF-3).

**Privacy, cost and hosting**
- [ ] Input and output tokens metered apart, and cost on the run page.
- [ ] Deploy `infra/` once on a real GCP project, check a run through IAP, destroy it; settle where the code lives.
- [ ] Open: account owner (OQ-14); spoofed senders, the agent's address, quiet hours (OQ-16); SMS procurement and
      registration (OQ-8, then 8e-b); DocuSign sandbox test and going live (OQ-17).

**Housekeeping**
- [ ] Isolate the test suite's browser profile, then a full `uv run pytest`.
- [ ] Spec gaps: first-wins sign-up (NF-1d) in doc 06; OQ-14 in doc 07 quotes the 2026-11-26 proposal.
