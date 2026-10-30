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

## Next

1. **Build phase 6** (doc 09): Verification service (challenges at sign-in and mid-task, choose email, code read
   and typed by code), email channel interface with the sandbox inbox, challenge config in site profiles, per-site
   permissions in the role (replacing the read-only marker workaround), navigation notes. Sandbox evals for EV-2b.
2. **Decide OQ-7** (email backend). The Apartments.com account is a regular Gmail address; IMAP with an app password
   is the quickest for the demo (needs 2-Step Verification on that account).
3. Finish the Apartments.com task: navigation note "Dashboard → Properties", then its "Verify it's you" step.
4. Apartments.com terms review (approved for the demo only), then the full engine eval (EV-4).
5. Still open: OQ-1, OQ-2, OQ-4, OQ-5, OQ-7 to OQ-9.
