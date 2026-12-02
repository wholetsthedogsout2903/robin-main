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
| Navigation notes | Where things live on the site, as seen by runs. Most of it is learned rather than written: the site map (SP-1.8) |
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
| SP-1.8 | **The agent learns a site's layout while it works.** Every run that uses a site records, in code, the site's structure it saw: the navigation menus on each page (labels and where they lead), the pages it opened and the label it followed to reach each, and what it read there (its own extract queries). Structure only, never page content: no names, amounts, addresses or record values; addresses are kept with record ids replaced by a placeholder. The site map is data (kept per site and customer, citing the runs and dates that saw each entry), not a profile edit, and changes no guardrail: markers, domains and permissions still come only from the reviewed profile. The planner and the task brief see the map next to the site notes and pick where to read from it (TE-1.5a). Onboarding is where most of it is learned: its first steps on a site are reading the navigation, so a site needs no hand-written navigation notes before its first import | P0 |
| SP-1.8a | **A site nobody has mapped is explored first.** When a browse step's site has no map yet, its approach starts by reading the site's navigation from the signed-in home page (one extract of the menus, no clicking through every page) before it goes on with its goal; what it saw is recorded under SP-1.8 | P0 |
| SP-1.9 | **Sites an admin adds in the UI.** An admin can add, edit and remove a site in the app: its name, addresses and sign-in (agent mode, so no selectors are hand-written). Such a site is stored in the database, is read-only for the agent (it can't create, edit, submit, send or delete there), and is allowed for a role only when the role says `custom_sites`. A removed site is dropped from every role (DECISIONS.md, "Sites an admin adds in the UI") | P0 |
