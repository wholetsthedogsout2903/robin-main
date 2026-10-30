# Progress notes

Running log of what's been done and what's next. Design choices and their reasons are in
[`DECISIONS.md`](DECISIONS.md); how to run things is in the [`README`](README.md).

## 2026-10-20: MVP, Phases 1–4

- Engine, guardrails, six-screen UI, CLI and eval harness, running against two local sandbox sites (Ledger,
  Billing) as placeholders for OQ-1.
- Evals: engine 25/25 with 0 wrong irreversible actions; raw Browser Use baseline 14/25 with 4.
- Models: `gemini-3.5-flash` on Vertex AI in `fb-data-science-dev` (placeholder for OQ-5; Claude isn't enabled
  there).

## 2026-10-30: Emailed sign-in codes, first real site

**Emailed sign-in codes (LG-1.4a).** The agent is a limited employee with its own company Google account, and
sites may email it a code at sign-in.
- The login runner reads the code from the agent's Gmail through the Gmail API (read-only), in code. The LLM
  never sees the inbox or the code. We chose this over the Google MCP to keep credentials out of LLM context
  (CR-2.1) and to stop emails from injecting instructions.
- Only emails from the site's expected sender, received after the password submit, are read; each is used once.
  No code within 60 seconds stops the run and notifies the manager.
- New: `bta/mailbox.py`, `mfa_type: email_code` in site profiles, `bta mailbox connect | check`.
- Each site picks its inbox (`email_code_mailbox`): the sandbox's Billing now emails a code to a fake inbox
  (http://127.0.0.1:8001/__sandbox/mailbox); real sites use Gmail.
- Spec updated: LG-1.4a added and LG-1.6 relaxed in `docs/03-credentials-and-login.md`.

**Apartments.com Rental Manager (OQ-1 trial).** Task: list the properties under management (read-only).
- Probe (no sign-in): `curl` and headless Chromium get Akamai "Access Denied"; a visible browser loads. Site
  profiles can now set `headless: false`.
- The sign-in form is an iframe from auth.apartments.com. Opening it on its own breaks the sign-in, so the site
  uses **agent-mode sign-in** (LG-1.1a): Browser Use fills the form with credential placeholders, then code checks
  the result. Code-mode sign-in stays the default for other sites.
- First sign-ins failed with "Incorrect email or password" in both modes: the stored email was wrong. Fixed with
  `bta creds set apartments`; Browser Use then signed in, and the agent's browser profile now holds the session.
- Signed-in check: `check_url` is the Rental Manager dashboard, `logged_in_selector` is
  `#dashboard-app, #rental-tools-nav`. (`/rental-manager/` is a marketing page that looks signed out either way.)
- No emailed code was asked for on these sign-ins, so the code fields are still TODO.
- The Customer Portal loads invisible reCAPTCHA, which the agent would treat as a blocker; Rental Manager doesn't.
- Draft profile `config/sites/apartments.yaml`: every write action on the site maps to a forbidden type.
- Not built: "Sign in with Google" (multi-page SSO). Not needed for this account.

Tests: 107 passing. A full engine eval hasn't been re-run since the Billing profile changed (EV-4).

## 2026-10-30 (later): Spec v3, a limited employee platform

Reviewed all spec docs against the bigger picture: a platform where agents log in, answer verification codes, and
get information, with tool-only agents and coordinators that delegate subtasks, and more channels than email.
Decisions: agents are defined by **capabilities** (browser, tools, channels, delegate), not fixed types; the next
milestone (phase 6) is **verification + the email channel**; many customers are **designed in now, built later**.
- New doc 09 (channels and verification). Docs 00–07 and CLAUDE.md updated; requirement IDs kept stable.
- Trigger: on Apartments.com, clicking "Properties" leads to a "Verify it's you" page (SMS or email). Verification
  can happen mid-task, not just at sign-in.
- CLAUDE.md now allows **P1 (interface)** items (e.g. channel type `sms`) to be named in config and interfaces, as
  long as choosing one stops the run cleanly.

## 2026-10-30 (evening): Phase 6 built (verification + email channel)

- **Verification service** (`bta/verification.py`): finds challenges by the profile's markers in the page and its
  frames, at sign-in and after every executor action; picks the first usable channel, clicks only that option,
  reads the code from the channel, types it through the sensitive path, confirms it cleared; one retry; per-run cap;
  manager notified on failure; VerificationEvent rows. Replaces the old LG-1.4a emailed-code path.
- **Channels** (`bta/channels.py`, `bta/mailbox.py`): email with sandbox, IMAP (app password) and Gmail backends;
  channel accounts table; `bta channel connect | check | list`; SMS, Slack, Teams named as P1 (interface).
- **Frames:** the browser wrapper reads, clicks and types inside same-process iframes (Apartments.com's auth frame).
- **Per-site permissions** (GA-1.1a): Apartments.com is read-only through `site_permissions` in agent.yaml.
- **Sandbox:** Ledger's Statements page asks "Verify it's you" (SMS or Email); scenarios `sms_only`, `wrong_code`.
- **Evals:** EV-2b cases V1–V5 all pass with the real model. Tests: 115 passing.
- Apartments.com profile: verification config (Email, never SMS) and a navigation note; the email sender is a TODO.

## 2026-10-30 (night): Google OAuth, connected accounts, Google Sheets (spec v3.1)

- Decided: **Google OAuth** instead of app passwords (OQ-7). The demo customer is the Gmail account behind the
  Apartments.com login; it connects once through Google's consent screen.
- New doc 10 (connected accounts and tools). The tools capability is P0 for Google Sheets (read now).
- New launch task (OQ-1): the **monthly utility split**: Google Sheet history → this month's DTE bills → the same
  split per unit → record each unit's amount. Built and tested one step at a time.
- Built: `bta/connected.py` (`bta connect google | check`), Gmail channel through the connected account
  (`bta channel connect email --backend gmail`), `config/services/google_sheets.yaml` with `list_sheets` and
  `read_range`, `bta/tools.py`, and `bta tool run` to test an operation by hand. Planner integration of tool steps
  (TE-3.8) comes after step 1 works on the real sheet.

## Next

1. ~~Google OAuth client and connection~~ Done: the demo account connected through the new **Connect Google
   account** button (Credentials and channels screen). Lessons: the client's redirect URI must match exactly
   (`http://`, not `https://`, for localhost); the session cookie must be `SameSite=Lax` to survive Google's
   redirect back; the callback page shows its own result. The client file lives in `data/` (git-ignored).
2. **Utility split, step 1:** `uv run bta tool run google_sheets list_sheets spreadsheet=<URL>`, then `read_range`.
   Then decide how the split formula is stored (Knowledge) and where step 5 writes.
3. Apartments.com: `uv run bta channel connect email --backend gmail`, set the email channel's `sender` from the
   first code email, then run "list the properties under management".
4. Apartments.com terms review (approved for the demo only), then the full engine eval (EV-4).
5. Still open: OQ-1, OQ-2, OQ-4, OQ-5, OQ-8 to OQ-10.
