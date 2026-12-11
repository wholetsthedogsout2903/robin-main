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

Partners' admins and members use screens only, never a terminal or code. We, the operator, may use the CLI and
Terraform. Anything a partner has to do needs a screen before their first run.

### Engineering (about 7-9 weeks)
Critical path to a first partner, in order: 1, 2, 4, then supervised first runs. Items 3, 5 and 6 can follow.
1. **Off the laptop** (1.5-2 weeks, first): a VM per partner (SQLite, files and browser profile on a persistent
   disk, nightly backups); a virtual display for sites that need a visible browser; a live view a person can take
   over (a first sign-in, a code Robin can't read); runs survive a restart (stopped and resumable, not stuck
   "running"). Getting the partner in:
   - HTTPS and real passwords. Today `bta serve` binds 127.0.0.1 only and the session cookie isn't `Secure`, so a
     partner can't reach it except through our IAP tunnel. Google sign-in and "Connect Google account" also need a
     public HTTPS address for their redirect.
   - The first admin: `bta admin invite <email>` **[new]**, run by us over SSH. It reuses the invite code (NF-1a) and
     prints a one-time admin link; the partner sets their own password and invites their members on the Admin screen.
     The first person to sign up becomes the admin (first-wins sign-up, built 2026-11-28; NF-1d in code).
   - No dev users on a partner's VM: `config/users.yaml` holds `admin` / `dev-admin` and other fake accounts, and
     `infra/package.sh` ships them. Deploy an empty users file.
2. **Screens a partner needs, before the first partner** (about 1-2 weeks): per-item decisions on change sets, and
   a **Connect email channel** button on the Credentials page, which shows a status only today (Apartments.com asks
   for a login code Robin reads from that channel). Coordinated runs don't wait for review before writing (doc 12
   CO-4.1): writes happen under the write permissions we set in config, so the review page (TE-2.13) is no longer on
   the critical path. Already screens: invites, site logins and TOTP secrets, Connect Google and DocuSign, tasks,
   questions, live view, knowledge, files, export and import. Twilio stays a CLI step that we do for partners who
   want texting.
3. **Recurring tasks**: built 2026-12-11 (doc 12 CO-8, the Scheduled page). Left: answering a scheduled run's
   questions on its run page (only `bta co answer` works for coordinator runs today), and stop alerts.
4. **Reliability** (2-3 weeks, partly in parallel with 2): evals per pilot workflow in `robin-evals`, real jobs we
   judge yes or no (EV-8); run limits (CO-1.6); stop alerts by email.
5. **New sites without hand-edited profiles** (about 1 week): site maps grow from the site notes coordinated runs
   propose (CO-2.10); open is whether an admin reviews them first.
6. **Cost and speed** (about 1 week): stay on the filtered list between rows; test Flash-Lite; input and output
   tokens metered separately.

### Approvals with lead time (start now; they gate any partner's data)
- Terms reviews for Apartments.com, DTE, BS&A, DWSD and Stessa (`TODO(ToS)` in each site profile).
- Model provider data-handling review (OQ-5).
- Google app verification (OQ-10): not needed for hand-picked partners while the app is in Testing mode (100 test
  users), but the agent's Google token then expires every 7 days and must be reconnected.
- Only for those workflows: Twilio upgrade and US carrier registration (weeks), DocuSign go-live (OQ-17).

### Cost a month
| | Each active partner | 3 partners |
|---|---|---|
| Machine (e2-standard-2 and disk; ~$31 with a 1-year commitment) | ~$50-55 | ~$165 |
| Model use (Gemini on Vertex, today's efficiency) | ~$50-75 | ~$180 |
| **Total** | | **~$350** |

List prices (Google's pricing pages and third-party calculators, 2026-11-14); check in the pricing calculator.
Measured per run, per working hour and per month on real runs (2026-12-09): [`costs.md`](costs.md).

### Workflows to offer first
The ones that have worked live: bookkeeping labels, utility bills, forms filled from business knowledge. Each
partner site outside these adds 1-3 days of supervised first runs (less after item 5).
