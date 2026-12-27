# Phase 8 report — Autonomous operations

Date: 2026-12-17. Status: implemented and tested on temporary databases; the live database was not touched; no commits were made (owner commits). Schema stays **v9** in this phase — no migration was added. Schedules reuse the existing `jobs` table (job kind `newsroom.schedule`); runs and knowledge reuse the existing workflow and knowledge tables (`workflow_runs`, `workflow_stages`, `knowledge_entries` with the existing `knowledge_fts`). Backlog items **MB8-01, MB8-02, MB8-03, MB8-04** are implemented.

## What was implemented

### MB8-01 — Agent registry and scope enforcement — `lexbrief/studio/agents.py`

- Nine agents are declared in `AGENT_SPECS` / `AGENT_NAMES`: Researcher, Verifier, Strategist, Editor, Writer, Designer, Video Producer, Publisher, Analyst. Each agent carries a role, description, enabled flag, provider (`ollama`), model (`deepseek-r1:latest`), prompt version, tools, scopes, permissions, evaluation and run statistics (runs, succeeded, failed, success rate, tokens in/out, seconds, cost INR, last run, recent outcomes).
- Stage-to-agent and stage-to-scope mappings (`AGENT_FOR_STAGE`, `SCOPE_FOR_STAGE`) let the newsroom executor ask `agents.require_scope` before an agent stage runs. An agent without the stage scope is refused (`out_of_scope`), a disabled agent is refused (`disabled`), and unknown agents/scopes are refused too.
- Protected scopes (`approval.approve`, `agents.manage`, `budget.override`, `publishing.bypass_gate`, `security.secrets`) can never be granted to an agent (`protected_scope`) — an agent cannot grant itself permissions or bypass a workflow state. Unknown scopes are refused (`unknown_scope`).
- `ensure_agents` registers the nine agents idempotently (audits `agents.registered` when rows are created); `list_agents` / `get_agent` read the registry; `set_enabled` enables or disables an agent with a reason (audits `agents.enabled` / `agents.disabled`); `update_agent`, `check_scope`, `require_scope`, `record_evaluation` and `agent_stats` complete the module.
- The module is owner-scoped: any actor other than the literal `"owner"` is refused with `forbidden_actor`.
- `tests/test_studio_agents.py` — 9 tests: nine agents seeded with narrow scopes; registration idempotent and owner edits kept; scope holder allowed and outsider refused; disabled agent refused even for its own scope; an agent cannot change the registry or grant itself permissions; protected and unknown scopes refused even for the owner; stats summed from recorded agent runs; evaluation recorded by the owner; stage agents hold the scope their stage needs.

### MB8-02 — Start Newsroom Run full workflow executor — `lexbrief/studio/newsroom.py`

- `start_newsroom_run(connection, actor, trigger, settings, input, adapter, now, before_stage, kind, max_attempts)` creates a run and executes the full workflow across 12 stages: `discover → score → research → verify → ideate → draft → media → quality_check → approval → schedule → publish → analytics`. Every stage is recorded independently in `workflow_stages` with status, attempts, timing, error and output; the run row lives in `workflow_runs` (statuses: queued, running, awaiting_approval, blocked, failed, completed).
- Pressing Start while a run is active returns that active run (`created: False`) instead of stacking a second one; a new run audits `workflow.started`.
- The approval stage waits for the owner (`awaiting_approval`) and never approves on the owner's behalf. `execute_run` is re-entrant: a run waiting on approval resumes there once the owner has frozen the approval.
- The publish stage blocks (`blocked`) until the publication is due, opted-in and not paused; nothing is published by the executor.
- A scheduled trigger is recorded on the run (`trigger="schedule:<task>"`).
- The executor is deterministic and offline (`EXECUTOR_VERSION = "newsroom-v1"`): no model call, no network access. Before every model-capable stage (research, verify, ideate, draft) a `budget.decide` decision is recorded through `lexbrief/budget.py`; a budget hard stop blocks before the stage runs.
- `retry_run` reopens failed/blocked stages and re-executes; stage attempts are capped at `DEFAULT_MAX_ATTEMPTS = 3` (raises `attempts_exhausted`), and `force=True` is the owner override; audits `workflow.retried`. `get_run` and `list_runs` read runs.
- Honest outcomes: an unknown topic fails the `discover` stage instead of inventing content; failed attempts keep their error; a run never fakes success from model text and never publishes.
- `tests/test_studio_newsroom.py` covers: run to owner approval with every stage recorded, second press returning the active run, approval waiting without self-approval, publish blocking until due/opted-in/unpaused, scheduled trigger recorded, disabled-agent refusal and retry after re-enable, missing-scope refusal, budget hard stop before a model stage, unknown-topic honest failure, capped retries with owner force override, and the **13-step E2E matrix with the mock publishing adapter including timeout-after-accept**.

### MB8-03 — Knowledge Base full-text search — `lexbrief/studio/knowledge.py`

- Reusable research and institutional memory is stored in `knowledge_entries` and searched through the existing SQLite FTS5 index `knowledge_fts`: indexed kinds are `dossier`, `claim`, `article`, `script`, `decision` and `lesson`; an additional `note` kind stores owner notes (notes are kept, not pruned by rebuilds). Bodies are capped at `MAX_BODY = 12000` characters.
- `upsert_entry`, `get_entry`, `list_entries`, `stats`, `search`, `evidence_links`, `rebuild_index` and the per-kind indexers (`index_dossiers`, `index_claims`, `index_content`, `index_decisions`, `index_lessons`) form the module.
- `search(connection, query, actor="owner", kinds=None, campaign_id="", topic_id="", limit=20, with_links=True)` uses FTS5 when available and falls back to LIKE when the FTS table is unavailable; a blank query returns recent entries with a note saying so. Every result carries a `snippet` and a `links` block produced by `evidence_links`: route, content item id, claim ids, citations, topic id, campaign id, approval id, feedback id, experiment id, source url — links back to the original evidence.
- `rebuild_index` re-indexes stored dossiers, claims, content, editorial decisions and lessons and reports counts and pruned rows.
- The module is owner-scoped (literal actor `"owner"`, otherwise `forbidden_actor`).
- `tests/test_studio_knowledge.py` — 7 tests: rebuild indexes every source kind and links back to evidence; FTS operators are treated as plain words and empty queries are named; search falls back to LIKE without FTS; access is scoped to the owner; upsert validates and manual notes survive a rebuild; rebuild prunes entries whose source is gone and resyncs the FTS index; search filters by campaign, topic and kind.

### MB8-04 — Newsroom run schedules — `lexbrief/studio/schedules.py`

- Schedules live on the existing `jobs` table (job kind `newsroom.schedule`, worker `schedule`) — no new table. Tasks are `discovery`, `research` and `production`; cadence is `daily` with a local `HH:MM` time in a named timezone (default `Asia/Kolkata`); timezone validation reuses `publishing._zone`.
- `create_schedule` stores the definition and its next UTC occurrence (`next_occurrence`), arms the job, and refuses a duplicate for the same definition with a message telling the owner to enable or disable the existing schedule instead (`created: False`). `get_schedule`, `list_schedules` (history capped at `HISTORY_LIMIT = 20`), `set_enabled` (cancels or re-arms the job) and `run_due_schedules` complete the module.
- A due schedule starts a newsroom run with `trigger="schedule:<task>"`, then re-arms the job for the next occurrence and appends the occurrence outcome (`awaiting_approval`, `skipped`, `blocked`, `error`) to the schedule history. The scheduler never approves and never publishes anything (`NO_SILENT_PUBLISH_NOTE`: "scheduled runs stop at the owner's approval stage; the scheduler never approves and never publishes anything").
- Audit actions: `schedule.created`, `schedule.enabled`, `schedule.disabled`, `schedule.ran`, `schedule.skipped`, `schedule.error`. The module is owner-scoped (`forbidden_actor`).
- `tests/test_studio_schedules.py` — 7 tests: create/list and next occurrence in the owner timezone; validation and owner scope; a due tick runs the newsroom to owner approval and re-arms; a second due tick while a run awaits approval is skipped and re-armed; a disabled schedule does not run and enabling re-arms; the production task runs with its trigger and, with no input, blocks honestly; a malformed schedule row fails once and is not re-armed.

### Phase 8 HTTP API — `lexbrief/studio/api.py`

- Pydantic models with `extra="forbid"` and routes (all under the existing `/studio/api` blueprint and panel guard):
  - Newsroom: `POST /studio/api/newsroom/execute`, `GET /studio/api/newsroom/runs`, `GET /studio/api/newsroom/runs/<run_id>`, `POST /studio/api/newsroom/runs/<run_id>/retry`.
  - Agents: `GET /studio/api/agents`, `POST /studio/api/agents/register`, `POST /studio/api/agents/<agent>/toggle`.
  - Knowledge: `GET /studio/api/knowledge/stats`, `GET /studio/api/knowledge/search`, `GET /studio/api/knowledge/entries`, `POST /studio/api/knowledge/rebuild`, `POST /studio/api/knowledge/entries`.
  - Schedules: `GET /studio/api/schedules`, `POST /studio/api/schedules`, `POST /studio/api/schedules/<schedule_id>/toggle`, `POST /studio/api/schedules/due`.
- Responses use the standard `{"ok", "data", "error"}` envelope; create routes answer 201 when a row was created and 200 when an existing run/schedule/registration is returned. Module errors are mapped through `_raise_newsroom_error`, `_raise_agent_error`, `_raise_schedule_error` and `_raise_knowledge_error`. The API maps the signed-in single-owner session to the literal actor `"owner"` via `_phase8_actor()`.
- `tests/test_studio_phase8_api.py` — 5 tests: anonymous access refused and CSRF required; agents API registers, lists and toggles; newsroom execute runs to approval and reads runs; knowledge API stats, notes, search and rebuild; schedules API creates, toggles and runs due to approval with 0 publications.

### Studio pages — `lexbrief/studio/web.py` and templates

- `/studio/operations` (`lexbrief/admin/templates/studio_operations.html`): the **Start Newsroom Run** form (topic id, title, url, publisher, summary, pillar slug, published date); a selected-run detail card with every stage's status/attempts/timing and a **Retry run** form (with owner force override) shown only when a stage is failed or blocked; the list of the 10 latest runs with a per-stage summary and an "Open run" link; the **agent registry** (register the nine agents; per-agent enable/disable control with a reason); the **schedules** card (list, enable/disable toggle, "Run due schedules now", and a create-schedule form with task, local time, timezone, name, optional topic input and enabled flag). Routes: `POST /studio/newsroom/execute`, `POST /studio/newsroom/runs/<run_id>/retry`, `POST /studio/agents/register`, `POST /studio/agents/<agent>/toggle`, `POST /studio/schedules/create`, `POST /studio/schedules/<schedule_id>/toggle`, `POST /studio/schedules/due`.
- `/studio/knowledge` (`lexbrief/admin/templates/studio_knowledge.html`): index summary (total entries, FTS rows, per-kind counts), **Rebuild knowledge index**, a search form (query, kind, campaign id, topic id) with results, snippets and evidence links back to the stored source, and a **Save an owner note** form. Routes: `POST /studio/knowledge/notes`, `POST /studio/knowledge/rebuild`.
- Navigation (`base.html`): links to **Operations** (`/studio/operations`), **Research** and **Knowledge** (`/studio/knowledge`) added next to the existing items; the legacy `/studio/newsroom` routes are unchanged and still work.
- Every POST carries the panel CSRF token; every GET writes nothing; templates contain no inline `style=` or `<script>` and every visible control is labelled (audited in tests). All audit actions are mirrored to `logs/actions.jsonl` via `_mirror`.
- `tests/test_studio_phase8_ui.py` — 7 tests: login-guarded empty pages with zero writes; execute run and list stages; retry route and missing-run error; agent register/list/toggle; knowledge note save/search/rebuild; schedule create/toggle/run-due stopping at approval; legacy newsroom routes still working.

## Files and database changes

Created:

- `lexbrief/studio/agents.py` (MB8-01)
- `lexbrief/studio/newsroom.py` (MB8-02)
- `lexbrief/studio/knowledge.py` (MB8-03)
- `lexbrief/studio/schedules.py` (MB8-04)
- `lexbrief/admin/templates/studio_operations.html`
- `lexbrief/admin/templates/studio_knowledge.html`
- `tests/test_studio_agents.py`
- `tests/test_studio_newsroom.py`
- `tests/test_studio_knowledge.py`
- `tests/test_studio_schedules.py`
- `tests/test_studio_phase8_api.py`
- `tests/test_studio_phase8_ui.py`
- `mohithbrief-studio/docs/phase8/PHASE_8_REPORT.md` (this file)

Modified:

- `lexbrief/studio/api.py` (Phase 8 request models, error mappers, `_phase8_actor`, 16 routes; imports `agents`, `knowledge`, `newsroom`, `schedules`)
- `lexbrief/studio/web.py` (imports `agents`, `knowledge`, `newsroom as newsroom_engine`, `schedules`; Operations and Knowledge pages and POST routes; the legacy `newsroom` route function keeps its name, hence the alias)
- `lexbrief/admin/templates/base.html` (nav links Operations, Research, Knowledge)

Database: schema version remains **9** — no migration, no table added, altered or dropped in this phase. Schedules use the existing `jobs` table (job kind `newsroom.schedule`); runs/stages use the existing `workflow_runs` / `workflow_stages` tables; knowledge uses the existing `knowledge_entries` / `knowledge_fts` tables and the existing FTS triggers. The live database at the owner's data root was not opened for writing in this phase; temporary test databases only were used.

## Tests executed and results

All runs used the project venv (`C:\LexBrief\.venv\Scripts\python.exe -m pytest ... -o addopts='' -q`) on temporary databases; no live data was touched.

| Command scope | Result |
| --- | --- |
| Phase 8 six test files: `tests/test_studio_agents.py`, `test_studio_newsroom.py`, `test_studio_knowledge.py`, `test_studio_schedules.py`, `test_studio_phase8_api.py`, `test_studio_phase8_ui.py` | 46 passed in 435.56s |
| Per-file collected counts (same six files) | agents 9, newsroom 11, knowledge 7, schedules 7, phase8_api 5, phase8_ui 7 = 46 collected |
| `tests/test_studio_phase8_ui.py` final re-run after template/test fixes | 7 passed |
| Regression batch (9 files): the six Phase 8 files plus `tests/test_studio_workflow.py`, `tests/test_studio_panel.py`, `tests/test_studio_phase7_ui.py` | all passed |
| Regression batch: `tests/test_studio_workflow.py`, `tests/test_migrations_v9.py`, `tests/test_budget.py`, `tests/test_restore.py` | 66 passed in 32.61s |
| Broad `pytest tests/ -q -k studio -p no:cacheprovider` | surfaced failures only in the legacy `tests/test_creative_studio.py` (see below) |
| `tests/test_creative_studio.py` standalone re-run on the busy machine | 11 failed, 21 passed in 2.18s — renderer tests defer because free RAM was below the 900 MB floor (see below) |

Failures met and fixed during the phase:

- `web.py`: the existing route function `newsroom()` shadowed the `from lexbrief.studio import newsroom` module (`AttributeError: 'function' object has no attribute 'list_runs'`). Fixed by importing the module as `newsroom_engine` and using it for all Phase 8 calls.
- `test_studio_phase8_ui.py`: two assertions used "Save owner note" while the template heading is "Save an owner note"; corrected the test strings.
- Knowledge stats markup: the summary text was not contiguous with the count; the template now renders `<total> entries` in one text run so "1 entries" renders as expected.
- The search result's `fts` flag (meaning "FTS was used for this search") was renamed to `used_fts` in the page context so it is not confused with the index-availability flag.

Observation not fixed in this phase (environment, not Phase 8 code):

- The broad `-k studio` selection also collects the legacy `tests/test_creative_studio.py`, whose card-render tests depend on the local renderer launching a browser. On this machine at the time of the run, the renderer deferred: `LibraryError: ast_25aece57237ae4a6 is deferred, not ready: 816 MB free, below the 900 MB floor set for a browser launch. Nothing was started and no file was written` (free physical memory measured at 747 MB of 8073 MB while the owner's `run_journalist.py` and the desktop app were running). The `lexbrief/creative` render path was not changed in Phase 8. These tests must be re-run on an idle machine in the Phase 9 release gate.

Not run in this phase: the full repository suite (left for the Phase 9 release gate, task MB9-05) and live-database verification.

## Integrations actually connected and verified

- No new external integration was connected or exercised in this phase. The newsroom executor is deterministic and offline (`newsroom-v1`) — no network call, no model call, no credential. The only publishing path exercised is the existing mock publishing adapter in the 13-step E2E matrix test (including timeout-after-accept), which proves the run stops at owner approval and that the timeout is handled honestly.
- Executed and scheduled runs stop at the owner's approval stage: tests assert 0 publications and 0 campaign approvals after an execute press and after a due-schedule tick.
- Knowledge search reads only local SQLite tables (`knowledge_entries` / `knowledge_fts`); schedules use only the local `jobs` table. The "Run due schedules now" button and the two `due` API routes are the only triggers for due schedules in this phase (see Known limitations).
- Existing integrations were not changed; no credentials were added to templates, logs, Git or unprotected database columns.

## Known limitations

- The executor is deterministic and offline: it records a `budget.decide` decision before each model-capable stage and refuses on a hard stop, but it does not call a model, write finished copy or render media. Real generation through the gateway remains a later wiring step.
- `run_due_schedules` is invoked only from `POST /studio/schedules/due` and `POST /studio/api/schedules/due`. It is not wired into any background tick or worker in this phase (the owner's standing constraint forbids changing `scripts\work.cmd tick` unasked). An owner or external trigger must call the due route for a schedule to fire.
- Schedule cadence is daily only (`EVERY = ("daily",)`) at one local time per schedule; there is no weekly or monthly cadence. A second due occurrence while a run is awaiting approval is recorded as `skipped` and the job re-armed; a malformed schedule row fails once and is not re-armed.
- Timezone validation reuses `publishing._zone`, a fixed-offset fallback rather than a full tz database, so zones with daylight-saving rules may be refused on this host; `Asia/Kolkata` and `UTC` work.
- The Studio pages expose agent registration and enable/disable only; editing an agent's provider, model, prompt version or scopes is available through `agents.update_agent` in the module but has no page or API route yet.
- Knowledge search covers `knowledge_entries` (title/body, FTS5 with LIKE fallback). Stored dossiers, claims, content, decisions and lessons are only in the index after an owner-triggered **Rebuild knowledge index**; nothing indexes on a schedule.
- The new pages show tables and text, not charts.
- `/studio/operations` shows a selected run only when opened with `?run=<run_id>`; there is no live auto-refresh while a run is executing.

## Security and operational concerns

- All new pages and API routes sit behind the existing panel guard: anonymous requests receive a redirect/401, and every POST requires the session CSRF token (form field or `X-CSRF-Token`; missing token → 400). Tests confirm GET `/studio/operations`, `/studio/knowledge`, the API list/search/stats routes write nothing (workflow, agent, knowledge, job and audit row counts unchanged).
- The new modules (`agents`, `knowledge`, `schedules`) enforce the literal owner actor; `agents.require_scope` refuses protected scopes and out-of-scope or disabled agents at the executor boundary, so an agent cannot grant itself permissions or skip a workflow state.
- The executor and scheduler never approve or publish: approval is only the owner's action, and publishing stays behind the existing gate (due, opted-in, not paused).
- No secrets are displayed or stored by these pages; the registry stores only provider/model names. Templates contain no inline script, no inline style and no positive `tabindex`; controls are labelled (checked by the HTML auditor in tests).
- No model calls, no network calls, no new dependencies and no paid services were added.
- Operational note: the broad `-k studio` run coincided with the owner's running daily journalist process and the desktop app; the machine had ~750 MB free RAM, which made the legacy creative-studio renderer defer (see above). Do not judge `test_creative_studio.py` on a busy machine; run the release gate on an idle one.
- No live database was opened for writing; schema stays v9, so no migration is pending on the next `connect()` for this phase.

## Remaining tasks for the next phase

Phase 9 — Production readiness (MB9-01..MB9-05):

- **MB9-01** Full E2E acceptance run with recorded evidence: start run through approval and publishing (mock adapter), timeout-after-accept, analytics ingest and goal update; write the evidence file from measured runs.
- **MB9-02** Security review against §9, secret scan of the tree, a no-secrets-in-logs test, and a restore drill including the new tables.
- **MB9-03** Performance and RAM check on the 8 GB host with the Studio pages and jobs; record measurements.
- **MB9-04** Documentation refresh: RUNBOOK studio section, CHANGELOG, ADR updates, `.env.example`.
- **MB9-05** Release gate: full suite green on an idle machine, no skipped critical tests, documented rollback path (including the `test_creative_studio.py` RAM-floor check and the background wiring decision for schedules).
