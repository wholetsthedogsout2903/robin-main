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
- The sign-in form is an iframe from auth.apartments.com (`#username`, `#password`, `#loginButton`). New
  `login_config.login_frame` opens the frame's page and fills it there.
- The Customer Portal loads invisible reCAPTCHA, which the agent would treat as a blocker; Rental Manager doesn't.
- Draft profile `config/sites/apartments.yaml`: every write action on the site maps to a forbidden type.
- Not built: "Sign in with Google" (multi-page SSO). Not needed for this account.

Tests: 107 passing. A full engine eval hasn't been re-run since the Billing profile changed (EV-4).

## Next

1. **You:** `uv run bta creds set apartments` (agent's email and password; blank TOTP).
2. **Supervised first sign-in** in a visible browser. Fill the profile's TODOs: `check_url`, `logged_in_selector`,
   the email-code field selectors, and `email_code_sender` (you read the sender off the email).
3. **You or IT:** Gmail OAuth client (Gmail API enabled, Internal consent screen, Desktop app JSON), then
   `uv run bta mailbox connect --client-secrets <file>` as the agent and `uv run bta mailbox check`. Keep the
   JSON out of the repo and delete it after connecting.
4. **Terms of Use review** for apartments.com. The profile stays `pending_tos_review` (runs rejected) until
   someone records the review and sets `approved`.
5. Run `uv run bta eval --mode engine` to confirm the Billing changes, then try "List the properties under
   management" on apartments.com.
6. Still open: OQ-1 (remaining launch tasks), OQ-2 (secrets store), OQ-5 (provider and security review, now
   including the agent's Gmail access).
