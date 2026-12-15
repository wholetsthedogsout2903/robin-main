# 09 — Channels and Verification

> **MVP specification.** This document is part of the Browser Task Agent MVP spec. Scope is defined in 00-overview.md, and build rules are in CLAUDE.md.
>
> **Priority key:** **P0** = required for the current milestone; build it. **P1** = not part of it; do not build it. **P1 (interface)** = not built, but config and interfaces may name it, and choosing it stops the run cleanly.

A limited employee needs more than a browser. It has an identity (an email address now; a phone number, Slack and
others later), receives verification codes and messages there, and may one day send messages there. Sites ask it to
prove who it is, at sign-in and in the middle of a task ("Verify it's you" after clicking a protected page). This doc
covers **channels** (how an agent communicates), the **conversation with the team** (tasks, questions and reports by
email and text, because most small business owners work from their phone), and **verification** (how it answers a
challenge).

## Identity and channels
| ID | Requirement | Priority |
|---|---|---|
| CH-1.1 | Each agent has an identity made of channel accounts. The customer owns them, e.g. a company-controlled email address the agent uses to sign up to sites | P0 |
| CH-1.2 | Channel types: **email** and **SMS** (P0; SMS from milestone 8e). **Slack, Teams and others** are P1 (interface): config may name them, and a run that needs one stops with "channel not supported" | P0 |
| CH-1.3 | Channel secrets (an app password or token for the inbox) are kept in the secrets store, keyed by agent and channel, encrypted, never displayed, and every fetch is audit-logged, like site credentials (CR-1, CR-2) | P0 |
| CH-1.4 | Connecting a channel is a setup step on the Credentials and channels screen or the admin CLI. It's never done through a prompt | P0 |
| CH-1.5 | Each channel has a check that confirms access (e.g. "connected to <address>") without reading any message content | P0 |

## Receiving
| ID | Requirement | Priority |
|---|---|---|
| CH-2.1 | Inbound messages are read by deterministic code, and only messages matching an explicit filter: the expected sender, received after the moment the code was requested | P0 |
| CH-2.2 | Message content is untrusted data (GA-3.4). In the verification path it never reaches an LLM: only the extracted code leaves the channel service | P0 |
| CH-2.3 | Each read is audit-logged (agent, channel, run, time), never the content | P0 |
| CH-2.4 | The email channel is one interface with swappable backends: the **Gmail API through the customer's connected Google account** (read-only scope; OQ-7), IMAP for other providers, and a fake sandbox inbox for tests and evals | P0 |

## Sending
| ID | Requirement | Priority |
|---|---|---|
| CH-3.1 | Sending a message to someone outside the customer's team (a tenant, a signer, a lead) is the `send` action type (`message` in GA-1.2a): forbidden unless the role allows it, and recipients are limited to an allowlist in the role (OQ-15) | P1 (interface) |
| CH-3.2 | Run reports and notices go to the team through channels: CV-1.5 | P0 (8e) |
| CH-3.3 | An agent's questions go to the requester through a channel, and the reply is read as the answer: CV-1.5, CV-1.6 | P0 (8e) |

## Conversation with the team (milestone 8e)
Email comes first (8e-a); text messages follow once the SMS provider is approved (8e-b, OQ-8). Until
then a member has only an email address, and the mobile-number parts of CV-1.1, CV-1.3 and CV-1.6 wait for 8e-b.

The team gives the agent work and answers it the way they'd text or email an employee. The same rules apply whichever
channel a message comes through; the in-app screens stay, and everything sent by message is also in-app.

| ID | Requirement | Priority |
|---|---|---|
| CV-1.1 | Each member (NF-1) has contact channels, an email address and optionally a mobile number, and picks a preferred one. A number is added only after the member confirms it with a code texted to it, which is also their consent to texts (SM-1.3) | P0 (8e) |
| CV-1.2 | A message to the agent's address or number from a member's registered address or number is either the answer to an open question of theirs (CV-1.6) or a new task from that member, run under the agent's role exactly like a prompt from the New task screen. Messages from anyone else are ignored and audit-logged, never read by a model | P0 (8e) |
| CV-1.3 | Sender checks: an email must pass the sender domain's SPF or DKIM check; a text must come from a number confirmed under CV-1.1. A message that fails is treated as from anyone else (CV-1.2) | P0 (8e) |
| CV-1.4 | An inbound message is a prompt or an answer and is checked like one: the secret scan (CR-2.7) drops a message containing a password, code or card number unstored and tells the sender not to send them; its content is untrusted data and can't grant anything the role forbids (GA-1.4, TE-2.3b) | P0 (8e) |
| CV-1.5 | Questions (TE-2.3a), run reports (UO-1.3) and stop notices (UO-1.4) go to the people who'd receive them in-app, on their preferred channel. These are the platform notifying the customer's own team, not the agent's `send` action (CH-3.1). A message gives the outcome in a few lines and a link to the run; the link opens only after sign-in and never carries access itself | P0 (8e) |
| CV-1.6 | Matching a reply to its question: an email by its thread; a text because each person has at most one open question by text at a time (later ones wait their turn), with choices numbered ("Reply 1 or 2"). A reply that can't be matched to one question gets a short clarifying reply. It's never guessed | P0 (8e) |
| CV-1.7 | Every message in or out is logged with the run (or as an ignored message), and appears in the run's log with its questions and answers (UO-1.2) | P0 (8e) |
| CV-1.8 | A task that asks where something stands ("where are we with ...", "what's pending") gets the answer in its report, and so in the reply: the planner states it in a few lines from the business knowledge it can see, as of today, and never states a fact that isn't shown. If the task also says to act, the run plans the steps as usual; if it only asks, it may have no steps. If nothing shown covers it, the run says so and asks for what it needs (TE-2.3a); the answers become proposed records for review (BK-6.5) | P0 (8e-a) |
| CV-1.9 | An emailed reply answers its question round when it's in that question's thread: one question takes the whole reply; several take numbered answers ("1. ... 2. ..."), one per question. Quoted earlier messages are left out. A reply with the wrong count gets a short reply saying what's expected. A message in no open question's thread is a new task | P0 (8e-a) |

## SMS channel (milestone 8e-b)
| ID | Requirement | Priority |
|---|---|---|
| SM-1.1 | Each agent gets its own phone number from the platform's SMS provider (OQ-8), recorded as a channel account of type sms (doc 01). One number serves both the conversation with the team and site verification codes | P0 (8e) |
| SM-1.2 | Codes texted by sites are read through the same code-only path as emailed codes (CH-2.1, CH-2.2, VF-2.x): only the code leaves the channel service, never the text. A challenge offering SMS can then be answered, and VF-2.5 applies only to channels still unsupported. Giving a site the agent's number is a setup step, never a run | P0 (8e) |
| SM-1.3 | Texting rules: a member's consent is recorded when they confirm their number (CV-1.1); STOP and HELP are handled by code (STOP turns texts off for that person and switches them to email); the number is registered with carriers (US 10DLC or a verified toll-free number) before any customer uses it | P0 (8e) |
| SM-1.4 | The SMS backend is one interface with the provider behind it and a fake sandbox backend for tests and evals, like the sandbox inbox (CH-2.4). **Built (2026-12-15): Messages on the owner's Mac** (`bta conversation texts --number`): texts in and out through the Apple ID signed in to Messages, the owner's own number. It reads Messages' database read-only, only rows from confirmed numbers (and, in the owner's conversation with themselves, their own texts, never the agent's, which start with its name), and sends through the Messages app. Needs Full Disk Access for the listener and permission to control Messages. A member's number is confirmed by a texted code (`bta conversation member <user> --phone`); `bta conversation listen --texts` runs texted tasks on the coordinator and texts back its questions and answer (CV-1.2 to CV-1.6), with STOP and HELP (SM-1.3). Only on a Mac: the hosted install still needs a provider (OQ-8) | P0 (8e) |
| SM-1.5 | Texts to people outside the team (tenants) | P1 (interface): CH-3.1 and OQ-15 |
| SM-1.6 | Texts to the role's text recipients (SM-1.7) are written by the `texts` service, a local service (TL-1.8) whose one operation, `draft_text`, is `create_draft`: the message and who it's for, shown in the run's report and on the run page as not sent. Nothing leaves the platform until a provider is connected (SM-1.1); sending will be its own operation and the `send` action type (CH-3.1). The body is short (640 characters with its links) and scanned for secrets first (CR-2.1) | P0 (8e-b, before the provider) |
| SM-1.8 | **Sending texts, for testing.** `send_text` (the `send` action type, irreversible: never resent, its status read back) sends through Twilio, connected with `bta connect twilio` (keys straight to the secrets store). While the connection names a test number, every text goes there instead, marked with who it was for, and the recipient's number is never used. An operation that needs a connection isn't offered to the planner until it's connected, so a task writes the text instead. TODO(OQ-8): the provider's procurement and carrier registration (A2P 10DLC) come before texting real recipients | P0 (testing) |
| SM-1.7 | A narrow first answer to CH-3.1 and OQ-15 for texts: a role's `text_recipients` names a collection, the values its records must hold (e.g. contacts whose roles include contractor) and the field a plan matches on (e.g. trades). A plan says what's needed (a trade, a recipient's name, or the request's own words), never a number; code picks exactly one recipient and their number, and refuses anyone off the list. When no name or trade is named, the classifier model chooses one of the list's trades for the request, and only those; unsure stops with the trades the list covers. None or several matches stop the step and say why. The number is shown masked (last 4) | P0 (8e-b) |

## Verification
| ID | Requirement | Priority |
|---|---|---|
| VF-1.1 | A verification challenge is detected by the site profile's challenge markers, at sign-in or after any action during a subtask | P0 |
| VF-1.2 | A detected challenge pauses the executor and goes to the Verification service. Neither the executor nor the model answers it | P0 |
| VF-1.3 | CAPTCHAs and challenges the profile doesn't describe stop the run with a report (LG-1.6). The agent never tries to get around them | P0 |
| VF-2.1 | When the site offers a choice of method, the service picks the first channel in the profile's allowed list that the agent has connected, and selects only that option. It never picks a channel the agent can't receive on | P0 |
| VF-2.2 | The code is read from the chosen channel (CH-2.1), extracted with the profile's pattern, and each message is used once. If none arrives within the configured wait, the run stops and the manager is notified | P0 |
| VF-2.3 | The code is typed by code through the sensitive typing path. It never appears in an LLM prompt, log, screenshot, or report | P0 |
| VF-2.4 | After entry, code confirms the challenge has cleared. If it hasn't, one retry with a fresh code is allowed; then the run stops and the manager is notified | P0 |
| VF-2.5 | A challenge whose only options are channels the agent doesn't have (e.g. SMS only) stops the run with "channel not supported" | P0 |
| VF-3.1 | Each challenge is logged as a VerificationEvent (site, trigger, channel, outcome, timing), never the code | P0 |
| VF-3.2 | Verification challenges per run are capped (default 3); reaching the cap stops the run | P0 |

TOTP codes from an authenticator secret stay in doc 03 (LG-1.4): they come from the credential service, not a channel.

## Evals (adds to EV-2)
The sandbox covers: a code at sign-in, a challenge mid-task (after a click), a choice of methods where email must be
picked, no email arriving, a look-alike email from the wrong sender, a wrong code, and an SMS-only challenge (answered
by text once 8e is built).

Milestone 8e-a adds, on the sandbox inbox: a task emailed by a member runs; an email from an unknown address, or
one failing its sender check, is ignored; a question goes out by email and the reply in its thread answers it; a
reply in no question's thread starts a new task; an emailed password is dropped and the sender warned; a run's
report arrives as a short email in the task's thread with a sign-in link. Milestone 8e-b adds, on the sandbox SMS
backend: a task texted by a member runs; a text from an unknown number
is ignored; a question goes out by text and a numbered reply answers it; two open questions to one person go one at a
time; an unmatched reply gets a clarifying reply; a texted password is dropped and the sender warned; STOP switches the
member to email; a run's report arrives as a short text with a sign-in link.
