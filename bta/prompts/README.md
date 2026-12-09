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
| `planner_find_out.md` | planner | `engine/planner.py` | Plans again without the questions an available source could answer (TE-2.3d). `$questions` |
| `planner_must_plan.md` | planner | `engine/planner.py` | When the re-plan only re-asked findable questions: plan now, with a discover step (TE-2.3d) |
| `question_triage.md` | planner | `engine/planner.py` | Checks each question the planner would ask: could an available source answer it (TE-2.3d) |
| `answer.md` | planner | `engine/orchestrator.py` | Answers a read-only task's question from the rows it read (TE-2.14) |
| `brief.md` | planner | `engine/brief.py` | Restates a task as a structured brief for the requester to confirm before it runs (TE-1.5) |
| `discover.md` | planner | `engine/steps/discover.py` | One turn of a discover step: read a site or source, calculate by code, propose, stage a row, ask, or finish (TE-2.16) |
| `self_answer.md` | form_mapper | `engine/self_answer.py` | Before any question is asked: answers it from the agent's own sources, citing them, or names a site that would show it (TE-2.3e) |
| `replan.md` | planner | `engine/planner.py` | Re-plans one failed subtask (TE-5.8) |
| `conflicts.md` | planner | `engine/planner.py` | Finds where the prompt and knowledge disagree (UK-3.2) |
| `browse_step.md` | executor | `engine/steps/browse.py` | The browser agent's task for one subtask (TE-3.1, TE-3.4) |
| `browse_reading.md` | executor | `engine/steps/browse.py` | How a read-only step reads long pages (added to `browse_step`) |
| `browse_download.md` | executor | `engine/steps/browse.py` | A step whose output is a downloaded file (FS-1.5; added to `browse_step`) |
| `browse_one_item.md` | executor | `engine/steps/browse.py` | Tells a per-item browse step to handle only its row's item and finish (TE-3.6d) |
| `agent_login.md` | executor | `browser/login.py` | Signing in through the site's own form (LG-1). `$name`, `$login_url` |
| `injection_rules.md` | executor | `browser/executor.py` | Added to the browser agent's system message (GA-3.4) |
| `verifier.md` | verifier | `engine/verifier.py` | Checks a step's result independently (TE-6) |
| `form_mapper.md` | form_mapper | `browser/formfill.py` | Maps input data to a web form's fields |
| `consult.md` | form_mapper | `engine/learning.py` | A consulted agent answers another agent's question from the records its role reads (GA-1.12) |
| `form_agent_edit.md` | executor | `engine/steps/form.py` | The agent edits an existing record that has no form for the values (TE-4.9) |
| `form_agent_remove.md` | executor | `engine/steps/form.py` | The agent removes one existing record, between code checks (TE-4.10) |
| `remember_answers.md` | form_mapper | `engine/orchestrator.py` | Keeps long-term facts from answers as a change set (BK-6.5, BK-1.2b) |
| `rows_to_changes.md` | form_mapper | `engine/steps/proposals.py` | Maps a step's rows to record changes (BK-3.4) |
| `import_rules.md` | form_mapper | `engine/steps/proposals.py` | Added to `rows_to_changes` for an onboarding import (BK-6.2) |
| `classify.md` | classifier | `tools/classify.py` | Labels the rows rules and history couldn't, from allowed values (CL-1.1 to CL-1.3) |
| `change_feedback.md` | planner (as a task for the knowledge agent) | `web/app.py` | The manager's feedback on drafted changes, sent back for a new draft (BK-5.3a). `$items` |
| `formula.md` | formula_builder | `knowledge/user.py` | Turns a plain-language formula into a spec (UK-2.3) |
| `coordinator.md` | planner | `coordinator/loop.py` | The coordinator's turn: assess the session knowledge against the objective, change the plan and knowledge, launch subagents (a write following the closest past item of its kind), ask or finish |
| `checker.md` | checker | `coordinator/checker.py` | The independent check before a turn's writes and before a finish: the requester's words, today's date, the run's record and the knowledge, never the coordinator's reasoning; reports gaps (not asked, no evidence, picked without evidence) |
| `subagent_browser.md` | executor (Browser Use task) | `coordinator/workers.py` | A browser subagent's task: its type's rules, brief, site notes and map, session knowledge. `$type_rules` `$site_name` `$site_url` `$goal` `$done_when` `$given_facts` `$row` `$write` `$site_notes` `$site_map` `$session_knowledge` |
| `subagent_service.md` | executor | `coordinator/workers.py` | A service or records subagent's system prompt: one operation per step, then findings. `$type_rules` |
| `subagent_web_finder.md` | (inserted) | `coordinator/workers.py` | The web-finder type's rules, inserted as `$type_rules` |
| `subagent_site_reader.md` | (inserted) | `coordinator/workers.py` | The site-reader type's rules, inserted as `$type_rules` |
| `subagent_site_editor.md` | (inserted) | `coordinator/workers.py` | The site-editor type's rules, inserted as `$type_rules` |
| `subagent_site_remover.md` | (inserted) | `coordinator/workers.py` | The site-remover type's rules, inserted as `$type_rules` |
| `subagent_file_reader.md` | (inserted) | `coordinator/workers.py` | The file-reader type's rules, inserted as `$type_rules` |
| `subagent_file_processor.md` | (inserted) | `coordinator/workers.py` | The file-processor type's rules, inserted as `$type_rules` |
| `subagent_learner.md` | (inserted) | `coordinator/workers.py`, `coordinator/coder.py` | The learner type's rules (on a site or on files), inserted as `$type_rules` |
| `subagent_coder.md` | task | `coordinator/coder.py` | A subagent working on files in the coding agent: its workspace, how it works, its goal, and the report file it ends with |
| `subagent_service_writer.md` | (inserted) | `coordinator/workers.py` | The service-writer type's rules, inserted as `$type_rules` |
| `subagent_records_keeper.md` | (inserted) | `coordinator/workers.py` | The records-keeper type's rules, inserted as `$type_rules` |

A file's text is the prompt exactly: no header or comments, since they'd reach the model. `load` drops one trailing
newline, so a prompt that must end with a newline ends its file with a blank line (`browse_step.md`, `browse_reading.md`, `browse_download.md`).
