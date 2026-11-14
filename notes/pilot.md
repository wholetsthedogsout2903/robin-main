# Pilot

Two separate things for the third-party pilot, merged later. The agent is called **Robin**.

1. **The Robin website** (public): people sign up and submit workflows they'd like Robin to take on, and see how much
   time it could give them back. Nothing runs there.
2. **The platform** (this repo): runs the pilots on real servers, for partners we've chosen and set up by hand.

Assumptions: pilot contracts are limited, so masking account numbers isn't needed for the pilot and we have
access to the partners' data. The internal pilot (the owner as customer zero) runs on the laptop.

## 1. The Robin website

Its own repo, `robin-site` (next to this one): the design, the estimate and the costs are in its `DESIGN.md`. In
short: sign up, submit a workflow (how long it takes, how often, what they'd rather do), see the time Robin could
give back. Firebase free tiers: about $0-5 a month plus a domain. Nothing runs there.

## 2. The platform for pilots

No public sign-up: we create each partner's account. One hosted machine per active partner.

### Engineering (about 7-9 weeks)
1. **Off the laptop** (1.5-2 weeks, first): a VM per partner (SQLite, files and browser profile on a persistent
   disk, nightly backups); a virtual display for sites that need a visible browser; a live view a person can take
   over (a first sign-in, a code Robin can't read); real passwords and HTTPS; runs survive a restart (stopped and
   resumable, not stuck "running").
2. **Screens instead of the CLI** (about 2 weeks): a review page with dropdowns (TE-2.13); per-item decisions on
   change sets.
3. **Recurring tasks** (about 1 week) **[spec]**: scheduling is out of the MVP spec.
4. **Reliability** (2-3 weeks, partly in parallel): evals per pilot workflow (8g); staged planning for exports;
   the plan check for duplicate write steps; stop alerts by email.
5. **New sites without hand-edited profiles** (about 1 week) **[spec]**: a stop on an unknown control proposes the
   site profile change, for an admin to approve and retry.
6. **Cost and speed** (about 1 week): stay on the filtered list between rows; test Flash-Lite; input and output
   tokens metered separately.

### Cost a month
| | Each active partner | 3 partners |
|---|---|---|
| Machine (e2-standard-2 and disk; ~$31 with a 1-year commitment) | ~$50-55 | ~$165 |
| Model use (Gemini on Vertex, today's efficiency) | ~$50-75 | ~$180 |
| **Total** | | **~$350** |

List prices (Google's pricing pages and third-party calculators, 2026-11-14); check in the pricing calculator.

### Workflows to offer first
The ones that have worked live: bookkeeping labels, utility bills, forms filled from business knowledge. Each
partner site outside these adds 1-3 days of supervised first runs (less after item 5).
