# 04 — Site Profiles

> **MVP specification.** This document is part of the Browser Task Agent MVP spec. Scope is defined in 00-overview.md, and build rules are in CLAUDE.md.
>
> **Priority key:** **P0** = required for the MVP; build it. **P1** = not part of the MVP; do not build it.

Every supported site has a version-controlled profile. No run may touch a site without one. Services used by the
tools capability get a **service profile** with the same rules (SP-1.6).

## Profile contents
| Field | Description |
|---|---|
| Login config | Sign-in mode (code or agent, LG-1.1a), login URL, field locators (code mode), session check URL, logged-in indicator, MFA type. Left out for a public site: the agent doesn't sign in and needs no credentials |
| Browser | Whether the site needs a visible (headed) browser, e.g. because it blocks headless Chromium |
| Verification config | Challenge markers (text or elements that mean "verify it's you"), allowed channels in order of preference, and per channel how to recognise the code (sender, pattern) and where to enter it (doc 09) |
| Navigation notes | Where things live on the site, so the agent goes there instead of exploring |
| Allowed domains | Domains the agent may visit for this site |
| Site notes | Quirks for the agent, e.g., "date format MM/DD/YYYY" or "Save button is at the bottom" |
| Irreversible action markers | Buttons and URLs that count as irreversible on this site |
| Action markers | Buttons and URLs mapped to an action type, including read-only navigation the general classifier can't place |
| Changes need markers | When on, a click the general classifier would treat as a change (edit, submit, or anything not a read) is allowed only if it matches one of the site's markers; otherwise it's unclassifiable (GA-3.3a). For sites where the role allows some changes and everything else must stay untouched |
| Manual entry allowed | Whether users may enter credentials manually for this site |
| Automation status | Whether the terms of service have been reviewed and automation is allowed |

## Requirements
| ID | Requirement | Priority |
|---|---|---|
| SP-1.1 | Runs referencing a site without a profile fail validation | P0 |
| SP-1.2 | Sites whose automation status isn't approved are blocked | P0 |
| SP-1.3 | Profile changes are versioned, and each run log records the version used | P0 |
| SP-1.4 | Site notes are updated whenever an eval failure reveals a site quirk | P0 |
| SP-1.5 | Admins edit profiles in the Admin screen, with change history | P1 |
| SP-1.7 | **Learned from runs.** After a run, what it saw about a site's navigation (the pages it used, controls that worked or blocked it, a bulk edit or select-all control) is proposed as site notes and markers, each citing the run. Learning may tighten on its own (a note, a control marked as forbidden); anything that loosens (a control classified as an edit, a bulk edit marker for TE-4.8) waits for an admin's review. Until then a site works one record at a time | P1 |
| SP-1.6 | Service profiles (provider, connected-account scopes, allowed operations with action types and argument schemas) for the tools capability. Google Sheets, PDF and business knowledge are P0 (the last two are local services, TL-1.8); other services are P1 (interface) | P0 |
