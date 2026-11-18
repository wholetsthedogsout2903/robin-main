# Model prompts

Every instruction the platform gives a model lives here, one file per prompt, so it can be read and reviewed as
text. Code only loads a prompt and fills its `$placeholders` (`bta.prompts.load(name, **values)`). The model for each
slot is set in `config/settings.yaml` (NF-7).

The prompts are part of the platform, not of a customer: no customer, site, task or industry concept appears in
them (docs/CLAUDE.md). The customer's details reach a model only in the user message, built at run time from
config: site and service profiles, the industry pack, business and user knowledge.

| File | Model slot | Used by | What it does |
|---|---|---|---|
| `planner.md` | planner | `engine/planner.py` | Turns a task prompt into a plan or questions (TE-2, TE-2.3a, BK-2, PDF-1.2a). `$action_types` |
| `replan.md` | planner | `engine/planner.py` | Re-plans one failed subtask (TE-5.8) |
| `conflicts.md` | planner | `engine/planner.py` | Finds where the prompt and knowledge disagree (UK-3.2) |
| `browse_step.md` | executor | `engine/orchestrator.py` | The browser agent's task for one subtask (TE-3.1, TE-3.4) |
| `browse_reading.md` | executor | `engine/orchestrator.py` | How a read-only step reads long pages (added to `browse_step`) |
| `browse_download.md` | executor | `engine/orchestrator.py` | A step whose output is a downloaded file (FS-1.5; added to `browse_step`) |
| `agent_login.md` | executor | `browser/login.py` | Signing in through the site's own form (LG-1). `$name`, `$login_url` |
| `injection_rules.md` | executor | `browser/executor.py` | Added to the browser agent's system message (GA-3.4) |
| `verifier.md` | verifier | `engine/verifier.py` | Checks a step's result independently (TE-6) |
| `form_mapper.md` | form_mapper | `browser/formfill.py` | Maps input data to a web form's fields |
| `form_agent_edit.md` | executor | `engine/orchestrator.py` | The agent edits an existing record that has no form for the values (TE-4.9) |
| `form_agent_remove.md` | executor | `engine/orchestrator.py` | The agent removes one existing record, between code checks (TE-4.10) |
| `remember_answers.md` | form_mapper | `engine/orchestrator.py` | Keeps long-term facts from answers as a change set (BK-6.5, BK-1.2b) |
| `rows_to_changes.md` | form_mapper | `engine/orchestrator.py` | Maps a step's rows to record changes (BK-3.4) |
| `import_rules.md` | form_mapper | `engine/orchestrator.py` | Added to `rows_to_changes` for an onboarding import (BK-6.2) |
| `classify.md` | classifier | `tools/classify.py` | Labels the rows rules and history couldn't, from allowed values (CL-1.1 to CL-1.3) |
| `change_feedback.md` | planner (as a task for the knowledge agent) | `web/app.py` | The manager's feedback on drafted changes, sent back for a new draft (BK-5.3a). `$items` |
| `formula.md` | formula_builder | `knowledge/user.py` | Turns a plain-language formula into a spec (UK-2.3) |

A file's text is the prompt exactly: no header or comments, since they'd reach the model. `load` drops one trailing
newline, so a prompt that must end with a newline ends its file with a blank line (`browse_step.md`, `browse_reading.md`, `browse_download.md`).
