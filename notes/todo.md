# Todo

The open work, as of 2026-12-09. What's been done is in [`progress.md`](progress.md); each workflow's status is in
[`workflows.md`](workflows.md); the pilot plan is in [`pilot.md`](pilot.md); why things are the way they are is in
[`DECISIONS.md`](../DECISIONS.md); what runs cost in money and time is in [`costs.md`](costs.md).

Runs now go through the coordinator and its subagents (doc 12, `bta co run`). Items that only applied to the planner
(`bta run`: staged planning, discover, review lists, plan checks, guardrail markers) were dropped on 2026-12-08;
they're in this file's git history.

Marked **[spec]** where a spec change is needed first. Ordered by value within each group.

**Yours (product owner)**
- [ ] Give verdicts in robin-evals (`uv run robin-evals serve`, http://127.0.0.1:8010): the first yes per case sets
      the result later runs are compared with, and their budget. New since 2026-12-09: the learning pass with four
      learner models (`ae542506`, `d5db000a`, `12a41786`, `dc0ee84d`), the management fee (`82faea95`,
      `a5d66c20`) and December's categorizing (`95cec9bd`, robin run c01ae2bcd107, ended at the token cap).
- [ ] Push main to origin, and delete the merged `co-coordinator-subagents` branch.
- [ ] Decide on the 105 label rules from Stessa's history, change set `2c32cb2faac3`. The learner now finds its own
      lessons, so rejecting it is reasonable.
- [ ] Decide the pending change sets: property facts imported from chat `8745159c1ecf`, `34829febcbda`; utility
      accounts `9e4bf7073b0f` (drop its duplicate), `3d96039bc7bd`, `6d91e814ac8d`, `8b4b83da4265`; reject the old
      partial onboarding sets `7515327b5385`, `052a69754bec`, `95a40aee34fc`, `246009e9c18d`, `e7b8ad80b934`.
- [ ] McDougall: approve or drop the two $88.62 charges waiting in run `71698b1805f2`; fix the due dates of the two
      bills posted 11/08/2026 by hand.
- [ ] 1959 Lawrence: the 14 unbilled water bills ($1,143.14), once memo and due dates are decided.
- [ ] Royal Oak certificate: answer run `63dc0ff95de2` (room sizes, maximum occupants), or drop it.
- [ ] Units: decide how units are read for the 12 properties ("Edit Listing | N Units"), how a single-family home is
      recorded, and the units and split rules for 3311 Burlingame and 2277 Lawrence. Owners are missing for 11 of 12.
- [ ] A test property on Apartments.com with a bill to post, so robin-evals can have a live-write case.
- [ ] Texting: upgrade Twilio from trial; give the knowledge agent the contractor text template; decide who's texted
      when two contractors share a trade, and emergencies.
- [ ] Turn on Google sign-in: add `http://localhost:8000/auth/google/callback` to the Authorized redirect URIs of
      the OAuth client in `data/google_oauth_client.json` (sign-in now uses it), then restart `bta serve`. Publish the
      consent screen before anyone outside its test users signs in.
- [ ] Rotate the DWSD personal-linh password (it was found in a data breach); decide whether the line that held it
      stays in git history (removing it means rewriting history and a force-push).
- [ ] Terms reviews for Apartments.com, DTE, BS&A, DWSD and Stessa (`TODO(ToS)` in the site profiles) before any
      customer use.
- [ ] Demo: who it's for and when. The 2026-11-14 plan was for the planner flow; it's in git history
      (`notes/demo.md`).

**Coordinator and subagents (doc 12)**
- [ ] Rerun "Categorize transactions in Stessa for December" (`stessa-categorize-december`) with the new asking
      (CO-1.5): it should ask at most once, with proposals, and the checker should accept your answers. Then the
      rest of the suite, since every run now has the checker.
- [ ] A turn that asks launches nothing: the coordinator relaunched dropped writes twice in c01ae2bcd107. Proposed:
      launch the turn's subagents, then wait for the answers. Not decided.
- [ ] Two identical items in one multi-row write (two equal payments on the same day) make the brief check refuse
      the whole batch ("each of several rows goes to a different item"), a9fc1e31d31e. Proposed: number them ("1 of
      2") when the source has that many.
- [ ] Pick logging logs the click that opens a dropdown and the click on the option as two picks, both with an empty
      value ("picked ''"; the value is only in the goal text), a9fc1e31d31e: 26 logged for about 21 changes. Log only
      the option's click, with its label.
- [ ] On resume, screenshot numbering restarts at 0001 and overwrites the earlier subagents' screenshots.
- [ ] Writes on a long list page cost about 100k tokens a row (each step sends the 50-row page, about 36k tokens).
- [ ] A coordinator run waits as `waiting_for_answers`; the run page's answer form, `bta answer` and email replies
      look for `waiting_for_answer`, so only `bta co answer` works. Proposed: one status. Not decided.
- [ ] A file-processor at its step limit ends with nothing (both runs on 2026-12-09); its last step should report
      what it saw. Proposed, not decided.
- [ ] Files pile up as copies of copies, e.g. "Transactions (29) (filtered) (2) (filtered).csv" (user, 2026-12-10).
      Each run downloads the export once or twice; the "(29)" is the browser's count across all runs, in one shared
      download folder. The pile-up is file-processors filtering a filtered copy again: 4483bf2fe540 made 16 files from
      one export, 14 of them copies of copies; bc5ad411ebad had 7 by turn 3. Fix later: name a download by its run
      and site instead of the browser's counter, and have the coordinator hand a file-processor the run's source
      file and the earlier filter's description, not the last copy. Not designed yet.
- [ ] Merge lessons that say the same thing, by topic, so they stop growing with every run (162 active; 35 mention
      the management fee, about 15 saying the same). Proposed: each lesson has a topic, one current lesson per topic,
      a model call merges a new finding into it (better-tested evidence wins), code keeps history, no secrets, caps
      per lesson and on topics shown; the 162 go through it once. Open: does a contradiction resolve itself by
      evidence or go to the manager; are topics free or from a fixed list (the pack's collections, a site's kinds of
      item). Also settles eval runs adding lessons every time (Evals, below).
- [ ] Show the coordinator its token budget each turn (used, left, each subagent's cost): Gemini 4 coordinators
      researched until the 3M budget ran out (2026-12-09). Proposed, not decided.
- [ ] Run the water bills with writes held (`uv run robin-evals run water-bills-northville`): the live check that a
      write follows its lease's own past charge (CO-4.7, fix 2).
- [ ] Decide whether the planner flow (`bta run`, doc 02 TE-2 and TE-3) is retired. If so, remove it, its prompts
      and tests, and mark those spec rows replaced by doc 12. **[spec]**
- [ ] Run limits and stopping a run (CO-1.6), with the guardrails, which are left to be designed. **[spec]**
- [ ] Site notes (CO-2.10): code adds a coordinated run's routes that worked and dead ends to the site map when it
      ends (designed, not built).
- [ ] Judging with the most similar past work for every judging subagent, not only writes (CO-4.7) and classify's
      rows (principle 4).
- [ ] A learner on files on the Linux VM: its shell needs bubblewrap there; until then it ends blocked.
- [ ] Open questions: parallel browser subagents on one profile; two logins on one site at once; how much session
      knowledge a subagent sees; the cost of many small model calls.

**Evals (robin-evals)**
- [ ] The suite on the current branch, then a verdict on each case (above).
- [ ] A live-write case on the test property (above).
- [ ] A backtest the agent hasn't seen: labels from after its lessons were learned, or a property kept out of
      learning. Today's score is an upper bound.
- [ ] A learning case adds its lessons on every run: keep eval runs' lessons out, or mark them (or let lesson
      merging, above, absorb them).
- [ ] The learner model change (gemini-4-neon, settings `learner`) and the checker's model need an eval-set run
      against the baseline (EV-4).
- [ ] New cases as the agent gets new kinds of work; each problem a live run shows becomes a case or a note on one.
- [ ] robin-main's own eval set (`bta eval`, EV-1 to EV-5) last ran 2026-10-31 on the planner; rerun or retire it
      with the planner. Settle OQ-18 (do evals block a merge).

**Sign-in and sessions**
- [ ] DWSD: its signed-in marker missed a live session; switch to code-mode sign-in (agent mode takes 1.5–3 min);
      end the 10 s session check as soon as a sign-in form shows; a timed-out sign-in is a browser problem, not
      "unknown security challenge" (`login.py`).
- [ ] Keep a site's session between runs instead of signing in every time.
- [ ] Retry a dropped model connection (`RemoteDisconnected`) like a timeout (NF-3).

**Privacy and cost**
- [ ] Mask account numbers in run logs, reports and screenshots (relaxed since 2026-11-10: Stessa descriptions hold
      payment references and card endings). Required before any customer use. Proposal: mask in logs and on display,
      keep full values in storage; screenshots unmasked, run page only, deleted after 30 days.
- [ ] Input and output tokens metered separately, and cost on the run page.
- [ ] Cheaper writes on long lists (about 220k tokens a Stessa transaction when each row is searched again).

**Ownership, hosting and channels**
- [ ] Deploy `infra/` once on a real GCP project, check a run through the IAP tunnel, then destroy it. One VM per
      customer (decided 2026-11-28); only provisioning is open. Settle where the code lives (`config/settings.yaml`
      defaults to a FreshBooks GCP project).
- [ ] Account owner (OQ-14).
- [ ] OQ-16: spoofed senders, the agent's email address, mute and quiet hours.
- [ ] SMS: procurement ticket for a provider, US carrier registration (weeks), Canadian numbers (OQ-8); then 8e-b
      (texts in and out).
- [ ] DocuSign: the sandbox test of the recovery loop (signing boxes on the Formal Lease template first); going live
      (OQ-17).

**Housekeeping**
- [ ] Isolate the test suite's browser profile (it opened `data/browser/agent-1`), then a full `uv run pytest`.
- [ ] Rename the leftover `investigate_*` settings to `discover_*` (or remove them with the planner).
- [ ] Spec gaps: first-wins sign-up (NF-1d) in doc 06; OQ-14 in doc 07 still quotes the 2026-11-26 proposal.
