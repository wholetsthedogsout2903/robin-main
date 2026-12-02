# 03 — Credentials and Login

> **MVP specification.** This document is part of the Browser Task Agent MVP spec. Scope is defined in 00-overview.md, and build rules are in CLAUDE.md.
>
> **Priority key:** **P0** = required for the MVP; build it. **P1** = not part of the MVP; do not build it.

## Credential sources
| ID | Requirement | Priority |
|---|---|---|
| CR-1.1 | Credentials (username, password, optional TOTP secret) are pulled from the secrets store, keyed by agent and site | P0 |
| CR-1.1b | **Shared logins.** An agent's config can name another agent of the same customer whose site logins it uses (`logins_from`, one step). Saving or replacing such a login changes the one shared login; each fetch is audited under the agent that used it; its own role still decides what it may do on the site | P0 |
| CR-1.1a | **Several logins on one site.** A site's credentials can be stored under labels (e.g. one login per owner). With several, every subtask on that site names its login (`login_account`), taken from business knowledge (a record's login field, which the planner sees: a label, never a value) or the prompt, or asked. The validator rejects a missing or unknown label. Before a subtask needs a different login, the login runner signs out of that site only (its sign-out address if the profile has one, then that site's cookies) and signs in with the named login. Status, audit and failure notices name the login | P0 |
| CR-1.2 | Admins configure which sites allow users to enter credentials manually | P0 |
| CR-1.3 | Manual entry is a setup step in the Credentials screen, separate from runs, using a dedicated masked form. Credentials are never entered through the prompt | P0 |
| CR-1.4 | Manually entered credentials go straight to the secrets store, scoped to that agent and site, and are never displayed after saving | P0 |
| CR-1.5 | Users can replace or delete credentials they entered | P0 |
| CR-1.6 | The plan validator rejects runs for sites with missing credentials before execution starts | P0 |
| CR-1.7 | Each credential record states whether it's a dedicated agent account or a shared company account; shared accounts are flagged | P1 |

## Handling rules
| ID | Requirement | Priority |
|---|---|---|
| CR-2.1 | Credentials never appear in any LLM prompt, context, or memory | P0 |
| CR-2.2 | Credentials never appear in logs, run history, error messages, or URLs | P0 |
| CR-2.3 | Login page screenshots are masked or skipped, and password fields are redacted from any page content sent to an LLM. Exception: in agent-mode sign-in (LG-1.1a) the model sees the sign-in page, where password fields render masked but the typed username can be visible | P0 |
| CR-2.4 | Credentials are fetched just in time and cleared from memory after use | P0 |
| CR-2.5 | Every credential fetch is audit-logged (agent, site, run, time), never the value | P0 |
| CR-2.6 | The secrets store is encrypted at rest, and access is limited to the credential service | P0 |
| CR-2.7 | If a prompt appears to contain a password or other secret, the run is rejected, the prompt isn't stored, and the user is told to use the Credentials screen | P0 |

## Login runner
| ID | Requirement | Priority |
|---|---|---|
| LG-1.1 | Login is performed by deterministic code using the site profile's login config: URL, field locators, submit locator, logged-in indicator (`mode: code`, the default) | P0 |
| LG-1.1a | A site profile can set `mode: agent` when its sign-in form can't be filled from selectors (for example, inside an embedded frame). Browser Use then fills the form with credential placeholders (prompts and logs hold only the placeholder names); code still decides the outcome, and LG-1.2 to LG-1.7 apply unchanged. Exception to CR-2.3: the model sees screenshots of the sign-in page, where password fields are masked but the typed username can be visible | P0 |
| LG-1.2 | Before execution, a session check runs for each site; login happens only if the session is missing or expired | P0 |
| LG-1.2a | **Sign in when the step comes.** A run signs in to each site just before its first step on that site, not to every site at the start, so a site that can't be signed in to stops the run after the work on other sites is done and kept; the run can be resumed once the site is fixed | P0 |
| LG-1.3 | Sessions persist in a browser profile per agent | P0 |
| LG-1.4 | TOTP codes are generated from the stored secret and filled by code | P0 |
| LG-1.4a | *Moved to doc 09 (VF-2) and generalized to any channel and any point in a run.* Sites can be set up for codes emailed to the agent's own company inbox. Code reads the inbox (read-only), takes only messages from the site's expected sender received after the sign-in submit, extracts the code, and fills it. The inbox and the code never reach an LLM. No code within the wait time stops the run (LG-1.7) | P0 |
| LG-1.5 | Login attempts are capped at 2 per site per run, to avoid lockouts | P0 |
| LG-1.6 | CAPTCHAs, unknown security challenges, suspicious-login warnings, locked accounts, and verification the site profile and the agent's channels can't answer (doc 09) stop the run with a report. The agent never attempts to bypass them | P0 |
| LG-1.6a | **A captcha is a request, not a mention.** Only a visible captcha widget or wording that asks to solve one ("complete the CAPTCHA", "verify you are human") blocks sign-in; a mention such as "protected by reCAPTCHA" doesn't. After the sign-in agent reports a blocker, the site's signed-in check decides: a session that holds wins | P0 |
| LG-1.7 | Expired credentials or a failed login send a notice to the manager naming the site and the failure type | P0 |
| LG-1.8 | When a login locator fails, the agent may find the field from intent, but values are still entered by code | P1 |
| LG-1.9 | A session that expires mid-run triggers re-login and resumes from the checkpoint | P1 |
