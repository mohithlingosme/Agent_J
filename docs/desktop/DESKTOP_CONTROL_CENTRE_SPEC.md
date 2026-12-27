# Desktop Control Centre Specification — LexBrief

Status: R10 implemented, 2026-12-18. Source: spec §4.5, §19.1–19.3, §20.2, §26 R10, FR-008, FR-075. No schema change (live DB stays at v17).

## 1. Purpose and scope

The native Windows desktop control centre lets the owner supervise routine tasks (pausing channels, cancelling jobs, acknowledging legal alerts, reviewing tasks/calendar/spend/health) without using a terminal. It is a **supervisory client** over the existing services — it does not own business rules, does not call external APIs, does not run model inference and does not embed a browser.

- §4.5: **PySide6 / Qt Widgets** (`PySide6-Essentials==6.12.1`, pinned in `requirements.txt`); no Electron, no Qt WebEngine.
- §19.1: exactly **17 top-level destinations** in spec order.
- §19.2: the Autopilot Control Room displays the 14 required areas.
- §19.3: list/detail/action states, search, filters, sorting, loading/empty/warning/error states; a control exists only when its action exists; destructive actions require confirmation and write an audit row; desktop, CLI and Flask API share the same services; widgets reimplement no business rule; navigation stays responsive on 8 GB because controller reads run off the GUI thread.
- FR-008: failed, blocked, partial and stale tasks are visible in the control room.
- FR-075: native health surface (`API, Cost, Security and System Health` destination plus the control room's spend/health sections).

## 2. Architecture and boundaries

| Layer | File | Responsibility | Must not |
|---|---|---|---|
| Headless controller | `lexbrief/desktop/controllers.py` | Builds dict view models from existing services (`lexbrief.jobs`, `studio.publishing`, `studio.schedules`, `watchlists`, `legal`, `observability`, `budget`, `incidents`, `notifications`, `website`, `evidence.ledger`, `seo.studio`, `studio.brand/campaigns/knowledge/newsroom/research/scripts/audit/secret_backends`, `analytics.events/ml/review/visibility`, `video.studio`, `distribute.controls`); performs mutations through those services | Import Qt; contain SQL of its own; invent rules |
| Qt window | `lexbrief/desktop/app.py` | Renders view models into Qt Widgets; sends actions back to `DesktopController.perform_action`; asynchronously loads a workspace in a single-thread `QThreadPool` worker | Touch the database or services directly; import `sqlite3`; open network; embed a browser (`QtWebEngine`/`QWebEngineView`); run model inference |
| Entry point | `lexbrief/desktop/__main__.py` | `python -m lexbrief.desktop` | — |

The controller imports only stdlib plus existing LexBrief modules. `app.py` imports only `lexbrief.desktop.controllers` at module level; `Settings.from_env()` and `repo.connect()` are imported inside `main()`. Both boundaries are asserted in `tests/test_r10_desktop.py` and in the evaluation's `architecture` scenario.

Reads never write: `DesktopController.destination(id)` and `audit_tail()` only execute SELECTs (`test_r10_desktop.py::test_reads_do_not_write` and `actions.reads_do_not_write` compare `sqlite3.Connection.total_changes` before and after).

No credential value is read, displayed or passed to a widget: the system destination shows secret-backend **status** from `observability.health_snapshot` / `studio.secret_backends`, never secret material.

## 3. Destinations (§19.1, exact titles and order)

| # | id | Title | Sections |
|---|---|---|---|
| 1 | `autopilot` | Autopilot Control Room | 14 sections — see §4 |
| 2 | `brand` | Brand Studio | Brand profile |
| 3 | `news` | News and Trend Intelligence | Topics; Research sources |
| 4 | `legal` | Legal Intelligence | Legal alerts; Legal instruments; Watchlists |
| 5 | `research` | Research and Evidence | Evidence ledger totals; Claims |
| 6 | `knowledge` | Expert Knowledge / RAG | Knowledge index; Knowledge entries |
| 7 | `editorial` | Editorial Studio | Campaigns; Newsroom runs; Scripts |
| 8 | `website` | Website Management | Site pages; Site deploys |
| 9 | `seo` | SEO and Search Console | SEO records; Items without an SEO record |
| 10 | `linkedin` | LinkedIn Studio | Channel readiness; Accounts; Upcoming publications; Publications |
| 11 | `instagram` | Instagram Studio | Channel readiness; Accounts; Upcoming publications; Publications |
| 12 | `facebook` | Facebook Studio | Channel readiness; Accounts; Upcoming publications; Publications |
| 13 | `youtube` | YouTube and Video Studio | Channel readiness; Accounts; Upcoming publications; Publications; Video projects |
| 14 | `xthreads` | X and Threads Studio | Channel readiness; Accounts; Upcoming publications; Publications |
| 15 | `calendar` | Publishing Calendar and Queue | Upcoming publications; Schedules; Recorded publications |
| 16 | `analytics` | Analytics and ML Studio | Recommendations; ML models; Predictions; AI visibility events; Analytics events |
| 17 | `system` | API, Cost, Security and System Health | System health; Job queue; Workers; Cost; Security and backups; Model provider; Recent audit trail |

`DesktopController.destinations()` returns the 17 entries (`id`, `order`, `title`, `description`); `destination(id)` raises `KeyError` only for an unknown id and never raises for a service failure (see §5).

## 4. Autopilot Control Room (§19.2)

Fourteen sections, built independently, in reading order:

| Section id | Title | Source |
|---|---|---|
| `global` | Global status and emergency pause | `distribute.controls.state()` / `publishing.controls_state`; actions `emergency.pause` / `emergency.resume` |
| `channels` | Per-channel enablement and pause | publish controls per channel; actions `channel.pause` / `channel.resume` |
| `scheduled` | Today's and next scheduled jobs | `studio.schedules` (today + next occurrence) |
| `tasks` | Running, blocked, failed, partial and stale tasks | `jobs.JobStore` open/failed rows, `studio.newsroom` blocked/failed runs, orchestrator `reports/journalist/latest.json` partial/failed, `observability` stale workers; action `job.cancel` on open jobs |
| `legal_alerts` | New legal alerts and priority developments | `watchlists.list_alerts(status="new")`; action `alert.acknowledge` |
| `drafts` | Drafts waiting for review | content/review state from the studio services |
| `calendar` | Upcoming publishing calendar | scheduled `publication_records`; action `publication.cancel` |
| `publications` | Last verified publications | `publication_records` with `verified = 1` |
| `sources` | Source health and data freshness | `analytics/sources` health rows |
| `api_spend` | API spend, warning and hard-stop state | `budget` month spend against the ₹1,000 envelope, ₹640 warning, ₹800 automated stop |
| `hosting_spend` | Hosting spend | `hosting_costs.month_report` against ₹500 |
| `providers_connectors` | Provider and connector health | provider registry + `channel_connectors` / `connector_health_checks` |
| `incidents_notifications` | Incidents and notifications | `incidents` cases + `notifications` |
| `health` | Health alerts and errors | `observability.health_snapshot` alerts |

FR-008 mapping: a failed job appears as `kind="failed"` with the job's error text; a blocked newsroom run as `kind="blocked"`; a partial orchestrator report as `kind="partial"`; a running job with an expired lease as `kind="stale"`; a queued job as `kind="queued"`. The tasks section takes state `warning` when any `failed`, `blocked`, `stale` or `partial` item exists and says how many need attention (`test_r10_desktop.py::test_fr008_failed_blocked_partial_stale_tasks_are_visible`).

## 5. View model, states, search, filters, sorting

One workspace view is a dict:

```
{id, order, title, description, generated_at, state, state_label, status_text, source,
 sections: [{id, title, state, state_label, summary, message, error, items, columns,
             actions, source}],
 columns: [...], items: [...],
 filters: [{id, key, label, options: [{value, label}]}],
 sort_options: [{id, label}], actions: [...],
 empty_message, warning_message, error_message}
```

- **States** (`STATE_LABELS`): `ok` → "OK", `warning` → "Warning", `empty` → "Empty", `error` → "Error", `loading` → "Loading". A section is `error` if its reader raised, else `warning` if a warning/message was set, else `empty` if it has no items and is not a key/value list, else `ok`.
- **Error isolation**: every section builder is wrapped; one failing area becomes an `error` section carrying the exception text while the other sections still render. The overall workspace state is the worst section state (`error` > `warning` > `loading` > `empty`/`ok`). A closed connection yields a destination that still builds, with the global section in `error` ("closed database").
- **Lists/tables**: each item carries an id, a title, the mapped columns, and a `detail` list of label/value rows shown in the detail pane. Columns keyed `"detail"` are stored under `"note"` so they never collide with the detail rows.
- **Search / filter / sort**: `filter_items(items, search=…, filters=…, sort_key=…, descending=…)` and `apply_view(view, …)` are pure functions in the controller (also used by the widgets). Filter options are the distinct non-empty values across all of the workspace's sections' items. When the search/filter matches nothing the page shows "No items match the current search or filters." and keeps the base view intact.
- **Loading**: `loading_view(base)` marks every section `loading`; `WorkspacePage.show_loading()` renders it immediately. In the window, `load_destination(id)` runs the controller off the GUI thread (`_CallTask` in a `QThreadPool` with `maxThreadCount = 1`), so switching or refreshing a page does not block the event loop (§19.3; `tests/test_r10_desktop.py::test_gui_async_load_completes_off_the_gui_thread`). `--sync` forces synchronous loading for debugging.
- **Detail/action pane**: selecting a table row shows its detail rows and only the item-level actions present in `item["actions"]`. Buttons exist only for actions in `ACTION_SPECS` (`architecture.all_actions_reachable_from_control_room` checks all 8 are reachable).
- **Cached views**: once a destination is loaded it stays in the stacked widget, so navigation between visited pages is immediate and remains readable if a later refresh fails (the old view is replaced only by the new `set_view`); the error is shown in the banner.

## 6. Actions and audit

Every visible control calls `DesktopController.perform_action(action_id, payload, reason=…)`, which routes to the existing service and then appends one audit row (`audit.record(conn, actor, f"desktop.{action_id}", source="desktop", …)`). The result is `{ok, action, message, error, audit_action, audit_id, data}`; refusals return `ok=False` with an error text and write no audit row.

| Action id | Destructive | Confirm | Service call |
|---|---|---|---|
| `emergency.pause` | yes | yes | `publishing.pause_control(conn, actor, reason, …)` (master pause) |
| `emergency.resume` | no | yes | `publishing.resume_control(conn, actor, reason, …)` |
| `channel.pause` | yes | yes | `publishing.pause_control(conn, platform=…, …)` |
| `channel.resume` | no | yes | `publishing.resume_control(conn, platform=…, …)` |
| `job.cancel` | yes | yes | `jobs.JobStore.cancel(job_id, …)` |
| `alert.acknowledge` | no | no | `watchlists.acknowledge_alert(conn, alert_id, status="acknowledged", actor=…)` |
| `publication.cancel` | yes | yes | `publishing.cancel_publication(conn, publication_id, actor, reason)` |
| `schedule.toggle` | no | yes | `schedules.set_enabled(conn, schedule_id, enabled=…)` |

- Destructive actions (and every action with `requires_confirm`) go through `app.confirm_action(parent, action)`: a `QMessageBox.question` with Yes/No defaulting to No; destructive actions state that the action is recorded in the audit trail. Choosing No emits no action and changes nothing (`test_r10_desktop.py::test_gui_destructive_button_confirms_then_audits`).
- Unknown action ids are refused without an audit row; invalid payloads (unknown channel, double cancel, already-cancelled publication) surface the service's refusal and write no audit row.
- The audit trail is viewable in `API, Cost, Security and System Health` → Recent audit trail and via `DesktopController.audit_tail(limit=20)`.

## 7. Running the desktop

From `C:\LexBrief` with the project venv:

```
.venv\Scripts\python.exe -m lexbrief.desktop                    # open the window at the control room
.venv\Scripts\python.exe -m lexbrief.desktop --workspace system # open another destination
.venv\Scripts\python.exe -m lexbrief.desktop --check            # print JSON self-check and exit
```

Options: `--workspace <id>` (default `autopilot`), `--check` (prints app title, PySide6 version, destinations, actions, workspace ids, Qt platform), `--sync` (load workspaces on the GUI thread). In the window: the left navigation lists the 17 destinations (`1. Title … 17. Title`), `File → Refresh` (F5) reloads the current destination, `File → Quit` closes. For headless environments (tests, CI) set `QT_QPA_PLATFORM=offscreen` before starting.

The window uses the same `Settings.from_env()` database path as the CLI and Flask panel; it opens the SQLite database through `lexbrief.storage.repo.connect` and closes it on exit.

## 8. Verification

- **Tests** — `tests/test_r10_desktop.py` (25 tests, offscreen Qt, temporary data root; live DB never opened): 17 titles/order, every destination builds with no section errors, unknown destination KeyError, control room 14 sections, global/channel controls, FR-008 failed/blocked/partial/stale visibility, every action changes state + writes audit + audit chain verifies, refusals write no audit, reads do not write, search/filter/sort pure functions, states loading/empty/warning/ok/error isolation/closed connection, architecture source checks, `--check` CLI JSON, GUI navigation/filter/sort/detail/action/confirm/loading/error/async load.
- **Evaluation** — `python -m lexbrief.desktop_eval [--json] [--out docs/evidence/r10/desktop_eval.json]`, deterministic and offline (`model_calls=0`, `network_calls=0`, `db_quick_check=ok`, `live_database_opened=false`): 6 categories / 86 checks (navigation 8, control_room 24, actions 20, view 13, architecture 8, ui 13), all 6 metrics 1.0 at threshold 1.0; measured evidence in `docs/evidence/r10/desktop_eval.json`.
- **Live read-only check** — the controller run against the live `data/lexbrief.db` opened `mode=ro` with `PRAGMA query_only=ON`: 17 destinations, 0 error sections, 0 writes (`total_changes` 0 → 0), file bytes/mtime unchanged, `quick_check` ok, schema v17 (`docs/evidence/r10/live_db_readonly_control_room.json`).
- **Regression subset** — `tests/test_r2_observability.py` + `tests/test_secret_scan.py`: 19 passed in 13.83 s (`docs/evidence/r10/regression_r10_subset.log`; targeted R10 log `docs/evidence/r10/r10_targeted_tests.log`: 25 passed in 17.65 s).

## 9. Honest limits

- The GUI tests and the evaluation run under Qt's `offscreen` platform plugin; no interactive session on the owner's physical desktop was recorded for R10. The window is real Qt Widgets and was launched through `--check` and the offscreen widget tests.
- Read-only workspaces are complete for the listed sections, but **editing workflows** (creating brand facts, editing scripts, approving drafts, publishing pages, configuring connectors, training ML models) are not in R10 — those remain in the Flask Studio/CLI. The desktop's own mutations are the 8 actions in §6.
- The desktop is a local single-owner client: no multi-user auth, no remote transport, no background polling (views refresh on open and on F5).
- Cached views are in-memory for the session; nothing is persisted for offline restart.
- No Qt WebEngine, Electron, paid API, external network call or model inference is used; the PySide6 wheel is the only new dependency (`PySide6-Essentials==6.12.1`, `shiboken6==6.12.1`).
