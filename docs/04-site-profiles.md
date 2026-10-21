# 04 — Site Profiles

> **MVP specification.** This document is part of the Browser Task Agent MVP spec. Scope is defined in 00-overview.md, and build rules are in CLAUDE.md.
>
> **Priority key:** **P0** = required for the MVP; build it. **P1** = not part of the MVP; do not build it.

Every supported site has a version-controlled profile. No run may touch a site without one.

## Profile contents
| Field | Description |
|---|---|
| Login config | Login URL, field locators, submit locator, MFA type, logged-in indicator |
| Allowed domains | Domains the agent may visit for this site |
| Site notes | Quirks for the agent, e.g., "date format MM/DD/YYYY" or "Save button is at the bottom" |
| Irreversible action markers | Buttons and URLs that count as irreversible on this site |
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
