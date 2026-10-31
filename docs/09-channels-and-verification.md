# 09 — Channels and Verification

> **MVP specification.** This document is part of the Browser Task Agent MVP spec. Scope is defined in 00-overview.md, and build rules are in CLAUDE.md.
>
> **Priority key:** **P0** = required for the current milestone; build it. **P1** = not part of it; do not build it. **P1 (interface)** = not built, but config and interfaces may name it, and choosing it stops the run cleanly.

A limited employee needs more than a browser. It has an identity (an email address now; a phone number, Slack and
others later), receives verification codes and messages there, and may one day send messages there. Sites ask it to
prove who it is, at sign-in and in the middle of a task ("Verify it's you" after clicking a protected page). This doc
covers both: **channels** (how an agent communicates) and **verification** (how it answers a challenge).

## Identity and channels
| ID | Requirement | Priority |
|---|---|---|
| CH-1.1 | Each agent has an identity made of channel accounts. The customer owns them, e.g. a company-controlled email address the agent uses to sign up to sites | P0 |
| CH-1.2 | Channel types: **email** (P0). **SMS, Slack, Teams and others** are P1 (interface): config may name them, and a run that needs one stops with "channel not supported" | P0 |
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
| CH-3.1 | Sending a message is the `send` action type: forbidden unless the role allows it, and recipients are limited to an allowlist in the role | P1 (interface) |
| CH-3.2 | Run reports and notices can go out through channels (UO-1.5) | P1 (interface) |
| CH-3.3 | An agent's questions (TE-2.3a) go to the requester through a channel, and the reply is read as the answer | P1 (interface) |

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
picked, no email arriving, a look-alike email from the wrong sender, a wrong code, and an SMS-only challenge.
