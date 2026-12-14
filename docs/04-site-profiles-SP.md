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

## Site maps by route (proposed 2026-12-14)
Sites change their pages, addresses and labels all the time, so nothing about how to get around a site is kept by
hand where it can go stale unnoticed. People set what a site may be used for; runs learn how to get around it, keep
what worked with the run that showed it, and mark what stopped working. Not built; SP-1.8 and CO-2.10 stand until it
is.

| ID | Requirement | Priority |
|---|---|---|
| SP-2.1 | **Set by people, or learned.** A site has two parts. Set by people in the reviewed profile, and never learned: its addresses and allowed domains, automation status, task scope, markers and what the role may do there, and its credentials. Learned from runs, in the site map: its pages and its routes. What profiles hold by hand about getting around (navigation notes, login URL, session check URL, logged-in indicator) becomes the map's first entries, marked as written by hand with their date, and is used and replaced like anything learned | Proposed |
| SP-2.2 | **Routes, by what they're for.** The map keeps routes, each for one kind of goal on the site ("sign in", "a utility bill for an address", "add a bill on a lease"): its steps (the page, the control followed, the kind of value typed, never a value), the runs that reached a checked result by it and when, and its state: current, stale (with the step where it broke and the run that found it), or replaced (by which route). A browser brief names its goal's kind from the site's list, or a new one; code files the route under it | Proposed |
| SP-2.3 | **Filed by code from the outcome, after the run.** When a run ends, code files each browser subagent's route (CO-2.9) under its goal's kind: a route that led to findings the coordinator kept, or to a verified write, becomes current; a route the subagent was handed and couldn't follow is marked stale at the step where it left it, and the one it found instead becomes current. The coordinator's notes on a site (a dead end, a quirk) are kept with the page they're about. Nothing changes during a run. Takes CO-2.10's place | Proposed |
| SP-2.4 | **Pages know when they're gone.** A page records when a run last reached it and when it last failed there (not found, an error page, sent somewhere else, a maintenance notice). A page that has failed since it was last reached isn't handed out as a start page | Proposed |
| SP-2.5 | **A route is a hint; when it fails, look.** A browser subagent is handed the current route for its goal. When a step doesn't match (the page is gone, the control isn't there), it starts from the site's base address and looks for the goal, and reports where the route broke. It reports that the site changed only when it can't find the goal, with what it saw | Proposed |
| SP-2.6 | **Sign-in is a route; code checks its outcome in general terms.** The route to sign in is learned like any other. Code decides it's signed in when the page is on an allowed domain, shows a sign-out control (in frames too) and no password field; the profile's logged-in indicator, where there is one, is only a quicker check. A sign-in that fails says what was seen: maintenance, a captcha, a code it can't get, credentials refused, or signed in but not confirmed | Proposed |
| SP-2.7 | **Safety comes from structure, never wording.** Nothing learned grants anything: domains, markers and permissions come only from the reviewed profile and the role. A write is judged by what it does (a form sent, a change the site saved: the irreversible-click check, GA), with a marker's text as one more sign, so a renamed button doesn't change what an action is taken for | Proposed |
| SP-2.8 | **What the coordinator and the brief see:** the site's current routes by kind of goal (stale ones marked, with where they broke), its menus, and only the pages on a route or with a note, rather than the 40 most recently seen | Proposed |

Open: whether the manager reviews routes before they're filed (open since 2026-12-06); how kinds of goal are named
and matched across runs; moving the seven profiles' navigation notes into the map as hand-written first entries.
Eval paths stay concrete routes (robin-evals): a run that gets the result but misses steps is the sign a case's route
needs updating, and the route the run filed shows what to change it to.
