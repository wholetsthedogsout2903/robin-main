# Pilot

Two separate things for the third-party pilot, merged later. The agent is called **Robin**.

1. **The Robin website** (public): people sign up and submit workflows they'd like Robin to take on, and see how much
   time it could give them back. Nothing runs there.
2. **The platform** (this repo): runs the pilots on real servers, for partners we've chosen and set up by hand.

Assumptions: pilot contracts are limited, so masking account numbers isn't needed for the pilot and we have
access to the partners' data. The internal pilot (the owner as customer zero) runs on the laptop.

## 1. The Robin website

Separate repo, separate Google Cloud (Firebase) project. Shares no code or data with the platform; submissions are
exported (CSV) and imported when the two merge.

### Pages
- **Sign up / sign in** (Firebase Authentication: email and password, Google sign-in, password reset, email
  verification).
- **Submit a workflow** (the form below), then **the estimate**.
- **My submissions**: each with its estimate and a status we set (received, reviewing, piloting, not yet).
- **Admin** (us): every submission, filters, CSV export, set status.

### The form
| # | Question | Kind |
|---|---|---|
| 1 | Give it a short name ("Categorize last month's transactions") | Text |
| 2 | What do you do, step by step? | Long text |
| 3 | Which websites or apps do you use for it? | Text (several) |
| 4 | **How long does it take each time?** | Number, in minutes or hours |
| 5 | **How often do you do it?** | Daily (workdays) · Weekly · Every 2 weeks · Monthly · Quarterly · Yearly |
| 6 | Who does it? | You · Someone on your team · An outside bookkeeper or assistant |
| 7 | **What would you rather spend that time on?** | Long text |
| 8 | Example files (a blank form, an export) | Optional upload |

Under the form: "Don't include passwords, account numbers or logins. Robin never needs them here." The text is
checked for things that look like secrets before it's saved; if found, the submission is refused with that message.

### The estimate (computed in code, never by a model)
- Times a month: daily 21 (workdays), weekly 4.33, every 2 weeks 2.17, monthly 1, quarterly 0.33, yearly 0.083.
- Hours today a month = minutes each time × times a month ÷ 60.
- Robin still asks the person to check its work. Checking time per time = the larger of 5 minutes and 15% of the
  manual time. Both numbers are assumptions until the pilot measures them.
- **Hours back a month** = hours today − checking time; also shown a year.
- Shown as: "If Robin takes this on, you'd get back about **6 hours a month** (72 a year) for *what they wrote in
  question 7*. You'd spend about 20 minutes a month checking Robin's work."
- Rounded (to the half hour under 10 hours, to the hour above), and labeled an estimate. Stored with the answers
  and the formula's version, so estimates can be recomputed when the pilot gives real numbers.
- Workflows under 10 minutes a month: "Robin may not save you much here", still accepted.

### Cost and effort
- Firebase Hosting, Authentication and Firestore stay within their free tiers at pilot traffic: about $0-5 a month
  plus a domain (about $1). Uploads need the pay-as-you-go plan (pennies at this scale).
- About 1 week, including the admin view and export.
- A public site collecting sign-ups will likely need a security or infra sign-off.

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
