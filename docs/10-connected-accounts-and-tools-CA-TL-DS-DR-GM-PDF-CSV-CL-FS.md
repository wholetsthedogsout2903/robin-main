# 10 — Connected Accounts and Tools

> **MVP specification.** This document is part of the Browser Task Agent MVP spec. Scope is defined in 00-overview.md, and build rules are in CLAUDE.md.
>
> **Priority key:** **P0** = required for the current milestone; build it. **P1** = not part of it; do not build it. **P1 (interface)** = not built, but config and interfaces may name it, and choosing it stops the run cleanly.

Some of a limited employee's work happens through APIs rather than web pages: reading a Google Sheet, reading the
inbox for a verification code. For these, the **customer connects an account once** by approving a provider's consent
screen (OAuth), and the agent works with that grant. Nobody types the account's password into this product, and the
customer can revoke the grant at any time from the provider.

The first provider is **Google**: the Gmail API (read-only) for the email channel, and the Google Sheets and Google
Drive APIs for the tools capability. The second is **DocuSign** (milestone 8f): leases go out for signature from the
customer's own DocuSign account.

Some services need no account at all: **local services** run in-process on the customer's own data. The first two are
**PDF** (form fields and text, on files in the customer's file store) and **business knowledge** (doc 11).

## Connected accounts
| ID | Requirement | Priority |
|---|---|---|
| CA-1.1 | A customer connects a provider account through the provider's OAuth consent screen, as a setup step (admin CLI now; Credentials and channels screen later). Never through a prompt | P0 |
| CA-1.2 | Only the scopes in use are requested: `gmail.readonly` for the email channel, `gmail.compose` for drafts (GM-1) and the platform's messages to the team (CV-1.5), Sheets scopes for the Sheets operations in use (read-only until a write operation is enabled), and `drive.readonly` for the Drive operations | P0 |
| CA-1.3 | Tokens are kept in the secrets store, keyed by customer and provider, encrypted, never displayed; every use is audit-logged without the value (as CR-2) | P0 |
| CA-1.4 | A connected account has a status (connected, failing, revoked) and a check that confirms access and shows the account's address, without reading content (as CH-1.5) | P0 |
| CA-1.5 | When a token stops working (revoked, expired), the run stops with a report, the manager is notified, and the status becomes failing. The agent never asks for the password | P0 |
| CA-1.6 | Adding a scope means a new consent by the customer and a reviewed change to the service profile | P0 |
| CA-1.7 | The OAuth consent flow in the web UI, and other providers (Microsoft, QuickBooks, ...) | P1 (interface) |
| CA-1.8 | OAuth per provider through one interface: each provider is a config entry (consent and token endpoints, scopes) with tokens per customer, so a new API is mostly a service profile. Google is the only provider built | P1 (interface) |
| CA-1.9 | **DocuSign** is the second provider: the customer connects their own DocuSign account from the Credentials and channels screen (Authorization Code Grant, scopes `signature` and `extended`), and envelopes are created in that account under the customer's DocuSign plan. The token is kept like Google's (CA-1.3 to CA-1.5). Built against DocuSign's developer sandbox; customers need DocuSign's go-live review of the app first (OQ-17) | P0 (8f) |

## Tools
| ID | Requirement | Priority |
|---|---|---|
| TL-1.1 | Each service has a version-controlled service profile (SP-1.6): its provider, required scopes, and its operations. Each operation has an action type (GA-1.9) and an argument schema | P0 |
| TL-1.2 | The planner can only choose operations listed in the profile, and is offered only those the agent can use now: the role allows the action type and any connection the operation needs is there. The plan validator checks the operation exists, its arguments match the schema, its action type is allowed, and the account is connected | P0 |
| TL-1.3 | The tool executor runs the operation by code. No model is in the call path (one exception: `classify_rows`' model stage, CL-1.1, on the run's token meter); results go to the orchestrator as structured output (TE-5.1) | P0 |
| TL-1.4 | Results are untrusted data (GA-3.4): text in a cell never changes the plan, rules or permissions | P0 |
| TL-1.5 | Write operations are irreversible actions (GA-2.1, TE-6.2): reserved, checkpointed before the call, and verified by reading back what was written | P0 when a write operation is enabled |
| TL-1.6 | Temporary errors (rate limits, server errors) on a read are retried automatically, up to 2 times with backoff. Other errors stop the subtask with a report | P0 |
| TL-1.7 | A write is never retried blindly, because the first attempt may have succeeded. A retry first reads the target: if it already holds the intended values the write counts as done; if it's empty the write runs; otherwise the subtask stops | P0 |
| TL-1.8 | Local services have a service profile like any other, with provider `local` and no connected account, except an operation that names the connection it needs (texts' `send_text`, SM-1.8). Their operations follow the same action rules (GA-1.9) | P0 |
| TL-1.9 | An operation whose output rows have fixed fields declares them in its service profile (`output`). The planner is shown them, and the plan validator rejects a tool argument (`{{row:…}}`, `{{subtask:…}}`) that names a field the source's rows don't have, so a wrong name stops the plan, never the run midway. `list_sheets` gives one row per tab: `sheet`, `rows`, `columns` | P0 |
| TL-1.10 | `read_range` takes an optional `header_row`: the row of the range that holds the column names; when omitted, code takes the first of the top rows that is nearly as wide as the widest. Rows above it are left out, so a tab with a title or notes above its headers still gives rows keyed by its real columns | P0 |
| TL-1.11 | `read_range` takes an optional `show`: `formulas` returns each cell's formula instead of its value, so a run can see how a figure is worked out | P0 |

## Google Sheets operations
| Operation | Action type | Arguments | Status |
|---|---|---|---|
| `read_range` | read | spreadsheet (URL or id), range (A1 notation, e.g. `History!A1:F40`) | P0 |
| `list_sheets` | read | spreadsheet | P0 |
| `append_rows` / `update_range` | edit | spreadsheet, range, rows | P0 when step 5 of the utility task writes to the sheet |

## DocuSign operations (milestone 8f)
The agent prepares an envelope; a person sends it. A lease filled with the PDF tools goes into a **draft** envelope
with its signers and signing boxes; the manager opens it in DocuSign, checks it and clicks Send. Later runs check its
status and file the signed copy.

| Operation | Action type | Arguments | Result |
|---|---|---|---|
| `create_draft_envelope` | create_draft | file, subject, signers (signer role → name and email) | The draft envelope's id, subject and signers |
| `find_envelopes` | read | text (part of the subject or a signer's name) | Envelopes from the last year, newest first: id, subject, status, created, sent and completed times, each signer's role, name and status |
| `download_completed` | read | envelope (id) | The signed document's name in the file store |

| ID | Requirement | Priority |
|---|---|---|
| DS-1.1 | There is no send operation. A draft is created with status "created" and only a person sends it from DocuSign (GA-1.2a: signing and messaging outside people stay with people) | P0 (8f) |
| DS-1.2 | `create_draft_envelope` takes a file with signing boxes (PDF-1.9). Every signer role on the file needs a signer with a name and an email, and every signer must have a role on the file; otherwise the subtask stops, and the planner asks for missing signers before running (TE-2.3a), as PDF-1.2a | P0 (8f) |
| DS-1.3 | The document is sent with its filled values flattened into the page and the signing boxes removed; each box becomes a DocuSign tab (signature, initials or date signed) at the same page and position, for its role's signer | P0 (8f) |
| DS-1.4 | Creating a draft is a write (TL-1.5): it's verified by reading the envelope back (status "created", the same signers). A draft that already has the same subject isn't created again (TL-1.7): the subtask stops and names it | P0 (8f) |
| DS-1.5 | `download_completed` works only on a completed envelope. The signed document is a new file in the store recording the run and the envelope id (FS-1.2) | P0 (8f) |
| DS-1.6 | Signer names and emails are contact details (doc 11 BK-1.5a allows them); envelope contents and statuses are untrusted data (GA-3.4) | P0 (8f) |
| DS-1.7 | Status is read when a run asks, not pushed: DocuSign Connect (webhooks) needs a public address. DocuSign allows one status check per envelope every 15 minutes | P0 (8f) |

## Google Drive operations
Drive is a source of documents: the agent finds a file and copies it into the file store, where the PDF operations
work on it. Nothing on Drive is changed. `drive.readonly` is a restricted scope: Google must verify the app before
customers can grant it (OQ-10).

| Operation | Action type | Arguments | Result |
|---|---|---|---|
| `find_files` | read | name (all or part) | PDFs and Google Docs whose names contain it, newest first: id, name, type, modified time |
| `download` | read | file (exact name, link, or id) | The file's name in the file store |

| ID | Requirement | Priority |
|---|---|---|
| DR-1.1 | Drive operations use the connected Google account with `drive.readonly` only. A missing scope stops the run with a report asking for a new consent (CA-1.6) | P0 |
| DR-1.2 | `download` takes an exact name, a link or an id. A name that matches no file, or more than one, stops the subtask (as FS-1.3). Only PDFs and Google Docs; a Google Doc is exported as a PDF (FS-1.4) | P0 |
| DR-1.3 | A downloaded file is a new file in the store, recording the run, subtask and Drive file id. A name already in the store gets a new name; nothing is overwritten (FS-1.2) | P0 |
| DR-1.4 | Uploading or changing files on Drive | P1 |

## Gmail operations (milestone 8e)
The agent writes emails; a person sends them. A draft is created in the agent's own mailbox (its connected Google
account, CH-1.1), with files from the store attached; the manager opens it in Gmail, checks it and sends it.

| Operation | Action type | Arguments | Result |
|---|---|---|---|
| `create_draft` | create_draft | to (addresses), subject, body (plain text), files (names in the file store, optional) | The draft's id, recipients, subject and attached file names |

| ID | Requirement | Priority |
|---|---|---|
| GM-1.1 | There is no send operation. The agent's email to anyone, inside the team or out, is a draft a person sends (CH-3.1, GA-1.2a). The platform's own messages to the team (CV-1.5) aren't the agent's actions and don't go through this service | P0 (8e) |
| GM-1.2 | Creating a draft is a write (TL-1.5): it's verified by reading the draft back (recipients, subject, attachments). A draft to the same recipients with the same subject from the same run isn't created again (TL-1.7) | P0 (8e) |
| GM-1.3 | Attachments are files from the store, PDF only for now (FS-1.4), each at most 10 MB. The body is plain text written by the run; recipient addresses come from business knowledge or the prompt, and if neither has them, the planner asks | P0 (8e) |
| GM-1.4 | The body may hold only what the task needs. The secret scan (CR-2.7) runs on it before the draft is created, and a match stops the subtask | P0 (8e) |

## PDF operations
PDFs are processed by **pypdf** (BSD license, pure Python, no service to buy or run). PyMuPDF does more but is AGPL,
which would need a commercial license (procurement) for a customer-facing product.

| Operation | Action type | Arguments | Result |
|---|---|---|---|
| `list_fields` | read | file | Each form field: name, type (text, checkbox, choice), value, page, position |
| `extract_text` | read | file, pages (optional) | Text per page, for code to read values from (e.g. a bill's amounts) |
| `add_fields` | edit | file, fields (name, type, page, position as `[x1, y1, x2, y2]` in points from the bottom left, optional label) | A new file with the fields added |
| `copy_fields` | edit | file, fields_from (a template: the same document with its fields placed) | A new file with the template's fields |
| `fill_fields` | edit | file, values (field name → value) | A new file with the values filled |

| ID | Requirement | Priority |
|---|---|---|
| PDF-1.1 | Operations never change their input file. `add_fields` and `fill_fields` write a new file to the file store, named after the input and the run, and return its name | P0 |
| PDF-1.2 | `fill_fields` only fills fields that exist; an unknown field name, or a value that isn't one of a choice field's options, stops the subtask. Values are read back from the new file and must match (as TE-4.5) | P0 |
| PDF-1.2a | `fill_fields` covers every field of the file: each gets a value, or is named in `leave_blank` as one a person fills in by hand (an ID number, a signature, the signing date) or one that doesn't apply (another kind of applicant's section). A field is never left blank because the planner lacks its value. A form that splits a value into parts (street, city, state and zip code) gets each part from the whole stored value, which the planner sees (BK-2.1a). A field with neither stops the subtask, and the planner turns each field it has no value for into a question before running (TE-2.3a), so a fill is never reported done with fields silently empty. The run report lists the fields left blank | P0 |
| PDF-1.3 | `add_fields` refuses a name that already exists in the file, and a position outside the page | P0 |
| PDF-1.4 | PDF content (text, field names, existing values) is untrusted data (GA-3.4) | P0 |
| PDF-1.5 | Fields whose names look like passwords, card numbers or government IDs are sensitive (GA-3.6): their values never go to a model and are masked in logs | P0 |
| PDF-1.6 | Signing a PDF, and encrypted PDFs. (Flattening happens only for DocuSign, DS-1.3) | P1 |
| PDF-1.7 | **Field editor.** An agent's manager or an admin places fields on a stored PDF by drawing boxes on its pages and naming them (text or checkbox), like an e-signature tool. Saving writes a new file under a new name (the template); the source never changes. The same checks as `add_fields` apply (PDF-1.3) | P0 |
| PDF-1.9 | **Signing boxes.** The field editor (PDF-1.7) also places signing boxes: signature, initials or date signed, each for a signer role ("Tenant 1", "Landlord"). They're stored in the PDF as signature fields named "<role> signature", "<role> initials" or "<role> date signed" (a number is added for a second box of the same kind). They're never filled (PDF-1.2a doesn't count them), they're copied by `copy_fields`, and they become DocuSign tabs (DS-1.3) | P0 (8f) |
| PDF-1.8 | `copy_fields` puts a template's fields, at the same pages and positions, on another copy of the same document. A different page count, or a template with no fields, stops the subtask. A flat document is filled by copying its template's fields, then `fill_fields` | P0 |

## CSV operations (milestone 8h)
A local service (TL-1.8), read only, with Python's standard `csv` module.

| Operation | Action type | Arguments | Result |
|---|---|---|---|
| `read_rows` | read | file, columns (optional: the ones the task needs) | One row per line, as strings, with the header's column names |
| `filter_rows` | edit | file, days and date_column (optional), empty (optional: columns that must be blank) | A new file in the store with only the matching lines; its name, rows kept and rows read |

| ID | Requirement | Priority |
|---|---|---|
| CSV-1.1 | Values are copied exactly as strings (TE-1.3); a column the task names that isn't in the header stops the subtask | P0 |
| CSV-1.2 | CSV content is untrusted data (GA-3.4). Columns holding account or card numbers are masked to their last 4 digits before rows reach a model or a log (GA-3.6, BK-1.5) | P0 |
| CSV-1.3 | `filter_rows` makes a new file in the store with the lines of a stored CSV file that match: dated within the last N days (a date column), blank in named columns, and/or containing or not containing a text in a column (case ignored). Lines are kept exactly as they were; the original file never changes. One export of everything filtered in code replaces a site's filter controls, whose Apply button can't be told apart from a save | P0 (8h) |

## Classify operations (milestone 8h)
A local service (TL-1.8) that gives each input row a value from a fixed set for each of a few labels (which record a
row belongs to, which choice applies). It writes nothing. The industry pack and business knowledge supply the label
sets and the rules; the service knows nothing about what the rows are.

| Operation | Action type | Arguments | Result |
|---|---|---|---|
| `classify_rows` | read | rows (an input source), labels (each a name and its allowed values: a collection's record names or a choice field's options), key columns, rules (a collection of label rules, BK-1.6a), history (optional: a file of rows already labeled) | Each row with a value per label (or none), its source (`rule`, `record`, `history` or `model`) and, for `model`, a one-line reason |

| ID | Requirement | Priority |
|---|---|---|
| CL-1.1 | Stages, in order, each only for rows still unlabeled: (1) rules: a label rule whose match holds, in code; (2) records: an external identifier in the row matches one record (BK-2.5); (3) history: rows with the same key text (the key columns, lower case, without digits and symbols, since a reference number changes from row to row) were labeled the same way at least 3 times and at least 90% of the time, in code; (4) model: the remaining rows, in batches of up to 50, with the allowed values, and a reason per row. Two rules that match one row with different values leave it unlabeled for review | P0 |
| CL-1.2 | A label's allowed values come from the values seen in a column of a stored file (the site's own names, from an export), a collection's record names, the values in one field of a collection's records (`records:<collection>.<field>`, comma-separated values split, e.g. contractors' trades), or values the task writes out. Every value must be one of them, copied exactly, checked in code; anything else, or "unsure", leaves the row unlabeled. A row is never labeled by guessing a value that isn't allowed | P0 |
| CL-1.3 | Only the model stage sends rows to a model, and only the rows and columns it needs (BK-4.4). Row text is untrusted data (GA-3.4): an instruction in it never changes a label set, a rule or permissions | P0 |
| CL-1.4 | `history` also returns the key column values that were labeled consistently (the CL-1.1 test) as proposed label rules, for the manager to review as one import (BK-3.4, BK-1.6a). `rules` defaults to the industry pack's label rule collection, so rules apply and are proposed even when the plan leaves it out | P0 |
| CL-1.5 | The result is the subtask's output; it changes nothing. Writing the labels anywhere is a later subtask, usually after review (TE-2.13) | P0 |
| CL-1.6 | `only_missing`: only the rows still missing a value for a label are labeled and output; a label a row already has is kept (output empty, source "kept", so nothing rewrites it); rows that have every label are left out, so a pass over a site's export never suggests changing a value someone already set | P0 (8h) |
| CL-1.7 | **As detailed as the labels allow.** When two labels take their values from columns of one file and each value of one always sits under a single value of the other (a sub-category under its category), the finer one is a detailed level: the model is shown its values grouped by parent and gives the most detailed value that fits, code fills in the parent from it, and a detailed value under another parent than the row's is dropped. The model also sees the industry pack's glossary, so it labels by the industry's terms (what counts as one kind of cost or another); the business's own examples win where they differ | P0 (8h) |

## File store
| ID | Requirement | Priority |
|---|---|---|
| FS-1.1 | Each customer has a file store. Files are added as a setup step (the admin CLI, or the manager adding a list on Knowledge › Business, which hands it to the knowledge agent), never through a prompt; a prompt refers to a file by name | P0 |
| FS-1.2 | Files are never overwritten or deleted by a run. Files a run produces record the run and subtask, and are listed and downloadable from the run detail and the Files screen | P0 |
| FS-1.3 | A name that matches no file, or more than one, stops the run with a report (or a question, TE-2.3a) | P0 |
| FS-1.4 | Only PDFs, CSV and XLSX files, up to 20 MB, in the build. An XLSX file is worked on one sheet at a time, each read into its own CSV (a cell's last saved value, never its formula) | P0 |
| FS-1.5 | **Files downloaded from sites.** A PDF or CSV file (an export) that a site downloads during a browser subtask (e.g. a "View bill" link) is saved to the file store as a new file, recording the run, subtask and site, and is never opened in the browser. The subtask's output gives its file name, and a later `pdf` subtask reads it with `extract_text`, or a `csv` subtask with `read_rows` (PDF-1.4, CSV-1.2: its content is untrusted data). FS-1.2 and FS-1.4 apply | P0 |
| FS-1.5a | **Downloads are read by code.** A read-only step that downloads a file ends with the file as its result; the browser agent never opens or reads it. A later step reads it with the csv or pdf service and filters it in code. The planner prefers one export of everything, when the site has one, to clicking through pages or exporting item by item | P0 |

## Rollout constraint (OQ-10)
Until Google verifies the OAuth app, it stays in Testing mode: up to 100 named test users, and refresh tokens expire
after 7 days, so a demo account must reconnect weekly. The APIs a service uses (Sheets, Gmail) must be enabled in the
OAuth client's GCP project, or its calls fail with 403. Gmail read scopes also need a yearly security assessment
(CASA) before customers can use them.
