# 10 — Connected Accounts and Tools

> **MVP specification.** This document is part of the Browser Task Agent MVP spec. Scope is defined in 00-overview.md, and build rules are in CLAUDE.md.
>
> **Priority key:** **P0** = required for the current milestone; build it. **P1** = not part of it; do not build it. **P1 (interface)** = not built, but config and interfaces may name it, and choosing it stops the run cleanly.

Some of a limited employee's work happens through APIs rather than web pages: reading a Google Sheet, reading the
inbox for a verification code. For these, the **customer connects an account once** by approving a provider's consent
screen (OAuth), and the agent works with that grant. Nobody types the account's password into this product, and the
customer can revoke the grant at any time from the provider.

The first provider is **Google**: the Gmail API (read-only) for the email channel, and the Google Sheets API for the
tools capability.

## Connected accounts
| ID | Requirement | Priority |
|---|---|---|
| CA-1.1 | A customer connects a provider account through the provider's OAuth consent screen, as a setup step (admin CLI now; Credentials and channels screen later). Never through a prompt | P0 |
| CA-1.2 | Only the scopes in use are requested: `gmail.readonly` for the email channel, and Sheets scopes for the Sheets operations in use (read-only until a write operation is enabled) | P0 |
| CA-1.3 | Tokens are kept in the secrets store, keyed by customer and provider, encrypted, never displayed; every use is audit-logged without the value (as CR-2) | P0 |
| CA-1.4 | A connected account has a status (connected, failing, revoked) and a check that confirms access and shows the account's address, without reading content (as CH-1.5) | P0 |
| CA-1.5 | When a token stops working (revoked, expired), the run stops with a report, the manager is notified, and the status becomes failing. The agent never asks for the password | P0 |
| CA-1.6 | Adding a scope means a new consent by the customer and a reviewed change to the service profile | P0 |
| CA-1.7 | The OAuth consent flow in the web UI, and other providers (Microsoft, QuickBooks, ...) | P1 (interface) |

## Tools
| ID | Requirement | Priority |
|---|---|---|
| TL-1.1 | Each service has a version-controlled service profile (SP-1.6): its provider, required scopes, and its operations. Each operation has an action type (GA-1.9) and an argument schema | P0 |
| TL-1.2 | The planner can only choose operations listed in the profile; the plan validator checks the operation exists, its arguments match the schema, its action type is allowed, and the account is connected | P0 |
| TL-1.3 | The tool executor runs the operation by code. No model is in the call path; results go to the orchestrator as structured output (TE-5.1) | P0 |
| TL-1.4 | Results are untrusted data (GA-3.4): text in a cell never changes the plan, rules or permissions | P0 |
| TL-1.5 | Write operations are irreversible actions (GA-2.1, TE-6.2): reserved, checkpointed before the call, and verified by reading back what was written | P0 when a write operation is enabled |
| TL-1.6 | API errors and rate limits stop the subtask with a report; a read may be retried once | P0 |

## Google Sheets operations
| Operation | Action type | Arguments | Status |
|---|---|---|---|
| `read_range` | read | spreadsheet (URL or id), range (A1 notation, e.g. `History!A1:F40`) | P0 |
| `list_sheets` | read | spreadsheet | P0 |
| `append_rows` / `update_range` | edit | spreadsheet, range, rows | P0 when step 5 of the utility task writes to the sheet |

## Rollout constraint (OQ-10)
Until Google verifies the OAuth app, it stays in Testing mode: up to 100 named test users, and refresh tokens expire
after 7 days, so a demo account must reconnect weekly. Gmail read scopes also need a yearly security assessment
(CASA) before customers can use them.
