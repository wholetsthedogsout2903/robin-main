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

Some services need no account at all: **local services** run in-process on the customer's own data. The first two are
**PDF** (form fields and text, on files in the customer's file store) and **business knowledge** (doc 11).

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
| TL-1.6 | Temporary errors (rate limits, server errors) on a read are retried automatically, up to 2 times with backoff. Other errors stop the subtask with a report | P0 |
| TL-1.7 | A write is never retried blindly, because the first attempt may have succeeded. A retry first reads the target: if it already holds the intended values the write counts as done; if it's empty the write runs; otherwise the subtask stops | P0 |
| TL-1.8 | Local services have a service profile like any other, with provider `local` and no connected account. Their operations follow the same action rules (GA-1.9) | P0 |

## Google Sheets operations
| Operation | Action type | Arguments | Status |
|---|---|---|---|
| `read_range` | read | spreadsheet (URL or id), range (A1 notation, e.g. `History!A1:F40`) | P0 |
| `list_sheets` | read | spreadsheet | P0 |
| `append_rows` / `update_range` | edit | spreadsheet, range, rows | P0 when step 5 of the utility task writes to the sheet |

## PDF operations
PDFs are processed by **pypdf** (BSD license, pure Python, no service to buy or run). PyMuPDF does more but is AGPL,
which would need a commercial license (procurement) for a customer-facing product.

| Operation | Action type | Arguments | Result |
|---|---|---|---|
| `list_fields` | read | file | Each form field: name, type (text, checkbox, choice), value, page, position |
| `extract_text` | read | file, pages (optional) | Text per page, for code to read values from (e.g. a bill's amounts) |
| `add_fields` | edit | file, fields (name, type, page, position as `[x1, y1, x2, y2]` in points from the bottom left, optional label) | A new file with the fields added |
| `fill_fields` | edit | file, values (field name → value) | A new file with the values filled |

| ID | Requirement | Priority |
|---|---|---|
| PDF-1.1 | Operations never change their input file. `add_fields` and `fill_fields` write a new file to the file store, named after the input and the run, and return its name | P0 |
| PDF-1.2 | `fill_fields` only fills fields that exist; an unknown field name, or a value that isn't one of a choice field's options, stops the subtask. Values are read back from the new file and must match (as TE-4.5) | P0 |
| PDF-1.3 | `add_fields` refuses a name that already exists in the file, and a position outside the page | P0 |
| PDF-1.4 | PDF content (text, field names, existing values) is untrusted data (GA-3.4) | P0 |
| PDF-1.5 | Fields whose names look like passwords, card numbers or government IDs are sensitive (GA-3.6): their values never go to a model and are masked in logs | P0 |
| PDF-1.6 | Signatures, flattening, encrypted PDFs, and downloading PDFs from sites | P1 |

## File store
| ID | Requirement | Priority |
|---|---|---|
| FS-1.1 | Each customer has a file store. Files are added as a setup step (admin CLI first), never through a prompt; a prompt refers to a file by name | P0 |
| FS-1.2 | Files are never overwritten or deleted by a run. Files a run produces record the run and subtask, and are listed and downloadable from the run detail | P0 |
| FS-1.3 | A name that matches no file, or more than one, stops the run with a report (or a question, TE-2.3a) | P0 |
| FS-1.4 | Only PDFs up to 20 MB in the build | P0 |

## Rollout constraint (OQ-10)
Until Google verifies the OAuth app, it stays in Testing mode: up to 100 named test users, and refresh tokens expire
after 7 days, so a demo account must reconnect weekly. Gmail read scopes also need a yearly security assessment
(CASA) before customers can use them.
