# Changelog — Mohith's Brief

Development record for `C:\LexBrief`. Newest first.

This file starts at the Phase 1 boundary. `C:\LexBrief` is not a git repository, so
anything before today is reconstructed from the task log, the phase plans in
[`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md) and the state of the code —
not from diffs. Phase 0.5 is summarised under *Before the changelog* so the entry points
are documented; Phase 1 onwards is recorded as it lands.

Every entry states what a reader can go and check, because "done" here means tests pass
and the live install behaves.

## 2026-12-18 — LXB-ENG-SPEC-001 R11: Production hardening — read-only SLO and security-posture reports, 20 failure-test and 29 E2E-stage traceability maps, 9-item release checklist with an owner-only sign-off, restore-drill proof and the release runbook

R11 of the specification programme (R0–R10 landed earlier). No schema change — the live
database stays at v17 and was only opened read-only (`mode=ro` URI; `docs/evidence/r11/`).
No external API was called, no model or network call was made (`model_calls=0`,
`network_calls=0`), nothing was published, no account/token/payment action was taken, and
committing is the owner's step.

- **Hardening report layer** (`lexbrief/hardening.py` new; read-only, offline, stdlib; no
  schema change): 8 SLOs (`evaluate_slos`: `backup_freshness`, `restore_drill`,
  `queue_backlog`, `schedule_overdue`, `source_freshness`, `ai_budget`, `hosting_budget`,
  `offsite_copy`; states `met`/`at_risk`/`breached`/`unmeasured`; "missing is not zero"),
  12-check `security_posture` (`policy_flags_locked`, `publish_controls`, `secrets`,
  `panel_auth`, `audit_chain`, `single_tenant`, `connectors_live_verified`, `offsite_backup`,
  `backup_and_drill`, `db_integrity`, `schema_version`, `deploy_mode`; no secret value,
  `secret_values_included: false`), `FAILURE_TEST_MAP` (20 spec §25.5 items) and
  `E2E_SCENARIO_MAP` (scenario A 15 stages, B 14 stages) verified against real test nodes,
  9-item `release_checklist` (`full_suite_gate`, `secret_scan_in_critical`,
  `hardening_evaluation`, `restore_drill_proof`, `failure_traceability`,
  `end_to_end_traceability`, `slo_state`, `security_posture`, `owner_signoff`) with
  `checklist_digest` (sha256 over `[{id, state}]` excluding the owner item), owner sign-off
  file `admin_root/release_signoff.json` (`lexbrief-release-signoff-v1`), CLI
  `python -m lexbrief.hardening slo|posture|checklist|status|signoff` (`--json`, `--out`,
  `--evidence-dir`, `--now`). Sign-off without `--i-am-the-owner` is refused before the DB
  opens; engineering never signs against live.
- **Evaluation** (`lexbrief/hardening_eval.py` new): deterministic offline
  `r11_production_hardening`, 5 metrics at threshold 1.0, 5 scenarios / 39 checks (slo 12,
  posture 9, checklist 12, traceability 4, offline 2), `model_calls=0`, `network_calls=0`.
- **Tests** (`tests/test_r11_hardening.py` new, 25 tests; `scripts/release_gate.py`
  `CRITICAL_GLOBS` adds `tests/test_r11_*.py`).
- **Bug found and fixed by the live read-only run:** `_open_readonly` now sets
  `row_factory = sqlite3.Row` like the application connection, so a real `publish_controls`
  row no longer raises `TypeError` in `publishing.controls_state`
  (`test_cli_posture_sees_publish_controls_rows_on_a_readonly_connection`).
- **Docs:** `docs/operations/SLO_AND_ALERTING.md` (new), `docs/operations/RELEASE_RUNBOOK.md`
  (new), `docs/security/THREAT_MODEL_AND_CONTROLS.md` (R11 rewrite; §8 the 12 posture
  checks), ADR-030, `FUNCTIONAL_REQUIREMENTS_TRACEABILITY.md` (FR-074/FR-075 R11 evidence;
  counts unchanged, Implemented 63 · Partial 11 · Gap 0 · By absence 1), `DATA_AND_EVENT_CONTRACTS.md`
  §11, `OWNER_ACTIONS.md` gates #13 (owner sign-off) and #14 (live queue backlog),
  `CLOUD_DEPLOYMENT_AND_RECOVERY.md` §6a, `IMPLEMENTATION_LOG.md`, `MASTER_ROADMAP.md`.
- **Measured evidence (2026-12-18):** targeted tests `tests/test_r11_hardening.py` +
  `tests/test_secret_scan.py` → 30 passed; `hardening_eval.py` → 5/5 metrics 1.0, 39 checks,
  passed (`docs/evidence/r11/hardening_eval.json`); restore-drill evidence ok — copy and
  rebuilt bytes share sha256 `8156ff68…`, schema v17, zero deltas, `live_database_written: false`
  (`docs/evidence/r11/restore_drill.json`); live read-only posture **warning** — 10 ok,
  2 warning (`connectors_live_verified`, `offsite_backup`), 0 fail; live read-only SLO
  **breached** — `queue_backlog` oldest open job 165.60 h (49 deferred `model.extraction`
  jobs parked since 2026-12-11 for low free RAM + 1 queued), met 3, unmeasured 4; release
  checklist `engineering_ready: false`, `signed: false`, 7 pass / 1 fail (`slo_state`) /
  1 `pending_owner` (`owner_signoff`); full release gate `result: pass`, 9/9 checks, 3,557
  collected, 3,556 passed, 1 allow-listed skip, 0 failed, exit 0, 1,881.04 s, 73 gate-critical
  files (`docs/evidence/r11/gate/`); repo secret scan clean (364 files).
- **Open owner actions:** gate #13 sign-off and gate #14 clear/drain the stale deferred
  `model.extraction` backlog (the checklist's `slo_state` item stays `fail` until then; the
  live job rows were not touched); `offsite_copy` and `hosting_budget` stay unmeasured until
  owner gate #2.

## 2026-12-18 — LXB-ENG-SPEC-001 R10: Native desktop control centre — PySide6 workspaces over a headless controller, 17 destinations, 14-section Autopilot Control Room, 8 audited actions, FR-008 failed/blocked/partial/stale task visibility and the desktop evaluation

R10 of the specification programme (R0–R9 landed earlier). No schema change — the live
database stays at v17 and was only inspected read-only (`mode=ro` + `PRAGMA query_only=ON`:
17 destinations, 0 error sections, 0 writes, file unchanged, `quick_check` ok). No external
API was called, no model or network call was made (`model_calls=0`, `network_calls=0`),
nothing was published, no account/token/payment action was taken, and committing is the
owner's step.

- **Controller layer** (`lexbrief/desktop/controllers.py` new, 2,961 lines): no Qt import, no
  SQL of its own. `DESTINATIONS` (17 in spec order with the exact §19.1 titles),
  `CONTROL_ROOM_SECTIONS` (14, §19.2), `ACTION_SPECS` (8), `STATE_LABELS`. `DesktopController`
  builds JSON-shaped view models from the existing services (`jobs`, `studio.publishing`
  controls, `studio.schedules`, `watchlists`, `legal`, `observability`, `budget`, `incidents`,
  `notifications`, `website`, `evidence.ledger`, `seo.studio`, `brand/campaigns/knowledge/
  newsroom/research/scripts/audit/secret_backends`, `analytics.events/ml/review/visibility`,
  `video.studio`), isolates every section error (one bad area becomes an `error` section, never
  a blank page), issues SELECTs only on reads, and routes every mutation through
  `perform_action()` → the owning service + one `audit_logs` row `desktop.<action_id>` with
  `source="desktop"`. Pure helpers `filter_items`, `apply_view`, `loading_view`.
- **Qt Widgets window** (`lexbrief/desktop/app.py` new, 740 lines; `__main__.py`, `__init__.py`):
  PySide6 Qt Widgets only, no Electron / Qt WebEngine / model inference. 17-destination
  navigation, stacked workspace pages cached in memory, search box + filter combos + sort/order
  combos per workspace, section boxes with tables, detail pane showing only the actions an item
  actually has, loading/empty/warning/error banners, File → Refresh (F5) / Quit, `--workspace`,
  `--check` (JSON self-check), `--sync`. Workspace loads run in a single-thread `QThreadPool`
  worker off the GUI thread. `confirm_action()` uses `QMessageBox.question` with default No;
  destructive actions (`emergency.pause`, `channel.pause`, `job.cancel`, `publication.cancel`)
  state that the action is audited.
- **Actions (8)** — `emergency.pause`/`emergency.resume`, `channel.pause`/`channel.resume`,
  `job.cancel`, `alert.acknowledge`, `publication.cancel`, `schedule.toggle` — call
  `publishing.pause_control`/`resume_control`, `JobStore.cancel`,
  `watchlists.acknowledge_alert`, `publishing.cancel_publication`, `schedules.set_enabled`
  respectively; refusals and unknown actions write no audit row.
- **Dependency**: `PySide6-Essentials==6.12.1` pinned in `requirements.txt` (`shiboken6==6.12.1`
  installed alongside).
- **Evaluation** (`lexbrief/desktop_eval.py` new, 919 lines; evidence
  `docs/evidence/r10/desktop_eval.json`): evaluation `desktop_control_centre` passed — 6/6
  metrics 1.0 (navigation, control_room, action_audit, view_state, architecture, ui), 6
  scenarios / 86 checks (navigation 8, control_room 24, actions 20, view 13, architecture 8,
  ui 13), `failed_metrics=[]`, `failed_checks=[]`, `model_calls=0`, `network_calls=0`,
  `live_database_opened=false`, `db_quick_check=ok`, corpus 17 destinations / 14 control-room
  sections / 8 actions.
- **Verification**: R10 targeted tests `tests/test_r10_desktop.py` 25 passed, 0 failed, 0
  skipped, exit 0, 17.65 s (offscreen Qt, temporary data root; `docs/evidence/r10/
  r10_targeted_tests.log`); regression subset `test_r2_observability.py` + `test_secret_scan.py`
  19 passed in 13.83 s (`docs/evidence/r10/regression_r10_subset.log`); live read-only check
  (`docs/evidence/r10/live_db_readonly_control_room.json`, generated 2026-12-18T14:10:22+00:00):
  schema v17, `quick_check` ok, 17 destinations, 0 error sections, 0 writes, `audit_logs` 0 → 0,
  `jobs` 64; full release gate passed (`docs/evidence/r10/gate/release_gate_evidence.json`,
  generated 2026-12-18T14:40:26+00:00; `docs/evidence/r10/gate_run.log`): 9/9 checks, exit 0,
  1,694.35 s, 3,532 collected, 3,531 passed, 1 allow-listed skip, 0 failed, summary
  `3531 passed, 1 skipped in 1691.01s (0:28:11)`, 72 gate-critical files, repo before == after
  (head `6ba7850`, 37 modified/deleted, 143 untracked, 180 dirty).
- **Docs**: `docs/desktop/DESKTOP_CONTROL_CENTRE_SPEC.md` (new), ADR-029,
  `FUNCTIONAL_REQUIREMENTS_TRACEABILITY.md` (FR-008 → Implemented (R10); FR-075 R10 evidence;
  counts Implemented 63 · Partial 11 · Gap 0 · By absence 1 — total 75),
  `DATA_AND_EVENT_CONTRACTS.md` (§10 `desktop.<action>` audit events, §11 R10 no schema
  change), `IMPLEMENTATION_LOG.md` R10 section, `MASTER_ROADMAP.md`.
- **Honest limits**: GUI tests and the evaluation run under `QT_QPA_PLATFORM=offscreen`; no
  interactive session on the owner's physical desktop was recorded; the desktop's own mutations
  are the 8 actions (editing workflows stay in the Flask Studio/CLI); no background polling
  (refresh on open and F5); cached views are in-memory for the session only; single-owner local
  client with no multi-user auth or remote transport.

## 2026-12-18 — LXB-ENG-SPEC-001 R9: Analytics and ML stage 0–2 — append-only topic-to-publication events, within-cohort baselines and metric definitions, traceable weekly/monthly reviews, chronological ML splits with leakage checks, owner-gated model activation, separated AI-visibility event kinds and the analytics evaluation

R9 of the specification programme (R0–R8 landed earlier). The live database is at schema v17
(applied automatically by schema initialisation on connect at 2026-12-18T11:32:14+00:00;
additive only — 8 tables, 7 indexes, 2 triggers, no `ALTER`; nearest prior backup
`data/backups/lexbrief-20261218T095252535158Z.db`, 53,256,192 bytes, schema v16, quick_check
ok). No external API was called, no model or network call was made (`model_calls=0`,
`network_calls=0`), nothing was published, no account/token/payment action was taken, and
committing is the owner's step.

- **Schema v17** (`lexbrief/storage/migrations_v17.py` new, 407 lines; schema version `"17"`):
  `analytics_events` (append-only via `trg_analytics_events_no_update` /
  `trg_analytics_events_no_delete`; 31 CHECK event types, occurred_at + timezone, content/channel/
  campaign/UTM/source, detail_json, schema version, deterministic id `aev…`), `content_features`
  (`UNIQUE(content_id, content_version)`, pre-publication features only), `metric_definitions`
  (`UNIQUE(name, version)`), `analytics_recommendations`, `ml_models`, `ml_evaluations`,
  `ml_predictions`, `ai_visibility_events` (kind CHECK 5 values) + 7 indexes, 2 triggers.
- **Events** (`lexbrief/analytics/events.py` new, 583 lines): `record_event` requires an ISO
  timestamp with offset and timezone, enforces per-type content/channel/detail requirements,
  refuses forbidden personal-data keys and replays (`duplicate_event`); `event_completeness`
  (rate, per type, missing fields, funnel stages/rates/drop-offs); `cost_for_content`
  reconciles `budget_ledger` + local `agent_runs` and returns `None` with
  `no_ledger_row_for_content` when unmeasured; `record_cost_event` refuses negative cost;
  `timeline_for_content`, `stage_latency_hours`.
- **Cohorts and definitions** (`lexbrief/analytics/cohorts.py` new, 779 lines): versioned
  metric definitions with the ten §14.5 defaults and `definition_audit`; `cohort_baselines`
  within channel/format only, `MIN_COHORT_N = 5` (below it `available=False`,
  `insufficient_sample`, never zero); mid-rank `percentile_rank`; `SHRINK_K = 5.0` shrinkage;
  `compare_within_cohort` raises `incomparable_cohorts`; `score_content` with versioned
  weights, per-component availability and `None` when reach is missing; owner-only
  `set_weights`.
- **Reviews and recommendations** (`lexbrief/analytics/review.py` new, 709 lines):
  `weekly_review`/`monthly_review` sections topics, formats, cost, outcomes, funnel,
  ai_visibility each carrying `{formula, sources, n}`; `render_review` writes `_Calculation_:`
  lines; `generate_recommendations` with three explainable rules, minimum-n withholding,
  `advisory_only`, deterministic ids; `decide_recommendation` requires an actor and is
  single-shot.
- **ML stage 0–2** (`lexbrief/analytics/ml.py` new, 931 lines): `chronological_split`
  (60/20/20, `day` required, ≥5 rows), `split_checks`, `leakage_checks` (target not in
  features, no future/outcome metrics, allow-list); `train_model` refuses leakage, fits
  stdlib mean baseline and ridge, scores validation and held-out test against the baseline
  and stores the `chronological` policy; `activate_model`/`rollback_model` owner-only;
  `predict` needs an active model, returns interval, confidence `n/(n+20)` (halved on >3σ
  feature), sample size and model version; `drift_report`.
- **AI visibility** (`lexbrief/analytics/visibility.py` new, 350 lines): five separate kinds
  (`crawler_request`, `verified_crawler_identity`, `synthetic_citation_test`,
  `ai_referral_visit`, `conversion_repeat`) with per-kind validation (crawler can never
  convert); `visibility_summary` returns `combined_score: None` with a reason — no universal
  AI visibility score; `dashboard_labels`, `audit_separation`.
- **Evaluation** (`lexbrief/analytics_eval.py` new, 1,059 lines; evidence
  `docs/evidence/r9/analytics_ml_eval.json`): 7/7 metrics 1.0 across 7 scenarios / 97 checks,
  `passed=true`, `failed_metrics=[]`, `failed_checks=[]`, `model_calls=0`, `network_calls=0`,
  `db_quick_check=ok`. This is the metric reconciliation and temporal evaluation report.
- **Verification**: R9 targeted tests 18 passed / 0 failed / 0 skipped, exit 0, 4.14 s;
  regression subset 14 files, 479 passed outcomes, exit 0; live DB verified read-only at v17
  (`docs/evidence/r9/live_db_v17_migration.json`; all 8 v17 tables 0 rows, 7 indexes, 2
  triggers, quick_check ok, `content_items` 69, `content_versions` 76); full release gate
  9/9 checks, exit 0, 3,507 collected, 3,506 passed, 1 allow-listed skip, 3,378.92 s
  (`docs/evidence/r9/gate/`).
- **Docs**: `docs/analytics/ANALYTICS_AND_ML_SPEC.md` (rewritten to R9), ADR-028,
  traceability (FR-059/061/063/064/066/067 → Implemented; counts Implemented 62 · Partial
  12 · Gap 0 · By absence 1 — total 75), data/event contracts (§8, §10, §11 v17),
  `IMPLEMENTATION_LOG.md` R9 section, `MASTER_ROADMAP.md`.
- **Honest limits**: offline and synthetic evaluation; no live crawler-log/referral
  ingestion or Search Console pull; stdlib baseline/ridge on small samples only; stages 3–4
  not implemented; no Studio/panel UI for the v17 tables; live v17 tables empty until first
  use.

## 2026-12-18 — LXB-ENG-SPEC-001 R8: Distribution connectors — provider catalog with official scopes, single active publisher per channel, mock adapters for IG/Facebook/LinkedIn/YouTube/X/Threads, rate-limit and token-revocation handling, and connector evaluation

R8 of the specification programme (R0–R7 landed earlier). The live database is at schema v16
(applied automatically by schema initialisation on connect at 2026-12-18T06:34:52+00:00;
additive only — nearest prior backup `data/backups/lexbrief-20261217T130254142092Z.db`,
49,463,296 bytes, schema v11; no backup was taken between that stamp and the automatic
migration). No live provider API was called, no model or network call was made
(`model_calls=0`, `network_calls=0`), nothing was published, no account/token/payment action
was taken, and committing is the owner's step.

- **Schema v16** (`lexbrief/storage/migrations_v16.py` new, 214 lines, re-exported from
  `lexbrief/storage/migrations.py`, `lexbrief/storage/schema.py` `SCHEMA_VERSION = "16"`):
  additive and idempotent. New tables: `channel_connectors` (channel CHECK 7 values,
  provider non-blank, API version, docs URL + retrieved date, account identity/id,
  permission scopes JSON, connected_status 6 values, `credential_ref` = vault secret name,
  publisher_enabled 0/1, cost_model 4 values, fallback_mode 3 values, live_verified 0/1 +
  live_verification_ref, revoked_at, rate_limited_until, rate_limit_detail, detail_json,
  `UNIQUE (channel, provider)`), `connector_health_checks` (append-only trail, status 6
  values, detail JSON, FK CASCADE) — 2 tables plus 3 indexes, 0 triggers. The partial unique
  index `idx_channel_connectors_active ON channel_connectors (channel) WHERE
  publisher_enabled = 1` enforces one active publisher per channel (FR-051) at the database
  level. Live DB verified read-only: `schema_version` "16", `PRAGMA quick_check` ok,
  migration applied_at 2026-12-18T06:34:52+00:00, both tables and all 3 indexes present,
  both tables empty (0 rows), `db_bytes` 53,186,560; evidence
  `docs/evidence/r8/live_db_v16_migration.json`.
- **Connector layer** (`lexbrief/connectors.py` new, 1,689 lines): `PROVIDER_CATALOG` for 7
  channels (instagram, facebook, linkedin, youtube, x, threads, website) with official
  scopes only, API version, docs retrieved date `2026-12-13`, cost model and fallback;
  `register_connector` (unknown_provider, validation, scope_not_official, channel_conflict),
  `health_check`/`evaluate_connector`, `enable_publisher`/`disable_publisher`/
  `switch_publisher` (owner actor, channel_conflict), `revoke_connector`/`reconnect_connector`,
  `record_rate_limit`/`clear_rate_limit`, `record_live_verification` (blank approval_ref →
  approval_required), `dispatch_gate`, `active_publisher`, `connector_matrix`,
  `install_mock_adapters` (opt-in) and `ChannelMockAdapter` with explicit §18 outcomes
  (accepted, timeout_after_accept, timeout_lost, server_error_after_accept, server_error,
  rejected, rejected_no_id, rate_limited, token_revoked); `refresh_credentials`/`get_metrics`
  unsupported; metered X cost estimate is unknown, non-zero `record_cost` →
  `paid_capability_blocked`. Legacy `distribute/` Instagram and YouTube adapters preserved.
- **Publishing integration** (`lexbrief/studio/publishing.py`): `dispatch_publication` step
  3b calls `connectors.dispatch_gate` only for `platform in connectors.CONNECTOR_CHANNELS`
  (the test-only `mock` platform is not routed through the connector layer); `rate_limited`
  and `token_revoked` outcomes look up `active_publisher` / call `revoke_connector` only for
  connector channels. Audit actions `publishing.publication.rate_limited`,
  `publishing.publication.token_revoked`.
- **Evaluation** (`lexbrief/connector_eval.py` new, 1,320 lines,
  `docs/evidence/r8/distribution_eval.json`): deterministic offline evaluation
  `distribution_connectors` over an in-memory DB; 7 scenarios (matrix 4, publisher 5,
  contract 4, outcomes 4, rate_limit 4, revocation 3, preserve 4 — 28 checks), 7 metrics at
  threshold 1.0 (`capability_matrix_accuracy`, `connector_contract_accuracy`,
  `outcome_handling_accuracy`, `preservation_accuracy`, `rate_limit_accuracy`,
  `revocation_accuracy`, `single_publisher_accuracy`). Measured pass, `failed_metrics=[]`,
  `failed_checks=[]`, all seven metrics 1.0; corpus `audit_logs` 203, `channel_connectors` 5,
  `connector_health_checks` 14, `publication_records` 9, `social_accounts` 4;
  `model_calls=0`, `network_calls=0`, `db_quick_check` ok.
- **Tests** (new, 28): `tests/test_migrations_v16.py` (6, 293 lines),
  `tests/test_r8_connectors.py` (17, 766 lines), `tests/test_r8_connectors_eval.py` (5,
  115 lines) — targeted run 28 passed in 3.52 s. `scripts/release_gate.py` `CRITICAL_GLOBS`
  extended (`tests/test_migrations_v16.py`, `tests/test_r8_*.py`; 68 gate-critical files).
  Schema-version test fixtures bumped `"15"` → `"16"` in 15 existing test files;
  `tests/test_migrations_v8.py` extended with the v16 tables in its later-tables set.
  A publishing/connector regression run first failed 8 / passed 342 in 1,033.69 s because
  `publishing.dispatch_publication` called the connector gate for the test-only `mock`
  platform (`ConnectorError: channel must be one of …, not 'mock'`); fixed by the
  `connector_channel` guard above, rerun 350 passed (exit 0).
- **Release gate**: final pass in `docs/evidence/r8/gate/release_gate_evidence.json`
  (generated 2026-12-18T09:49:29+00:00) — 9/9 checks, exit 0, 3,489 collected, 3,488 passed,
  1 allow-listed skip (`tests/test_studio_secrets.py:191`), 0 failed, `3488 passed, 1 skipped
  in 3548.28s (0:59:08)`, gate duration 3,557.47 s, 68 gate-critical files, repo before/after
  identical (head `6ba7850`, 36 modified, 129 untracked, 165 dirty). The owner's scheduled
  `llama-server.exe` (~4.9 GB) ran during part of this gate (first seen 10:17 UTC, host free
  memory fell to 149.6 MB at 10:33 UTC, gone by 10:40 UTC); it was not killed and the gate
  still ran to completion. One earlier attempt is preserved honestly at
  `docs/evidence/r8/gate_attempt_20261218T090844_duplicate_measurement_fail/`: result fail,
  7/9 checks, exit 1, 1,687.2 s, 3,489 collected, 3,487 passed, 1 allow-listed skip, 1 failed
  (`1 failed, 3487 passed, 1 skipped in 1683.65s (0:28:03)`). The failure was the pre-existing
  `tests/test_studio_phase7_ui.py::test_phase7_api_auth_csrf_validation_and_flow` line 727
  (`assert duplicate.status_code == 409` → 201): `goals.record_measurement` keys its
  duplicate check on `retrieved_at`, which defaults to the wall-clock second when omitted, so
  two identical POSTs crossing a second boundary get different `measurement_id`s. Fixed
  test-only by sending an explicit `"retrieved_at": "2026-12-15T10:00:00+00:00"` in both
  POST bodies (no production code changed); the test then passed twice in isolation
  (7.09 s, 6.85 s).
- **Honest limits**: mock adapters only — no live connector is verified and no live API call
  or publication was made; the authorised live test is owner-gated and needs official app
  credentials (Windows Credential Manager/DPAPI, never source, logs, Git or unprotected
  SQLite fields); no Studio/panel UI for the connector tables; live v16 tables empty until
  first use; no live backup was taken between 13:02:54Z (2026-12-17) and 06:34:52Z
  (2026-12-18) (nearest prior backup exists; v16 alters nothing existing). Docs updated:
  `docs/publishing/CONNECTOR_AND_PUBLICATION_SPEC.md` (rewritten to R8), ADR-027
  (`docs/architecture/ARCHITECTURE_DECISIONS.md`), traceability matrix (FR-051, FR-058 →
  Implemented (R8), FR-054 → Implemented (R8, mock adapters only); counts Implemented 56 ·
  Partial 14 · Gap 3 · By absence 2), `DATA_AND_EVENT_CONTRACTS.md` (§6, §10, §11),
  `IMPLEMENTATION_LOG.md`, `MASTER_ROADMAP.md`.

## 2026-12-18 — LXB-ENG-SPEC-001 R7: Website and CMS — full page set, page CMS with revisions, SEO/machine surfaces, double opt-in newsletter store, gated DNS change requests and owner-approved deploy with rollback

R7 of the specification programme (R0–R6 landed earlier). The live database is at schema v15
(applied automatically by schema initialisation on connect at 2026-12-18T02:33:11+00:00;
additive only — nearest prior backup `data/backups/lexbrief-20261217T130254142092Z.db`,
49,463,296 bytes; no backup was taken between that stamp and the automatic migration). No
live source was fetched, no model or network call was made (`model_calls=0`,
`network_calls=0`), nothing was deployed or emailed, no DNS/account/payment action was taken,
and committing is the owner's step.

- **Schema v15** (`lexbrief/storage/migrations_v15.py` new, 357 lines, re-exported from
  `lexbrief/storage/migrations.py`, `lexbrief/storage/schema.py`): additive and idempotent.
  New tables: `site_pages` (15 CHECK-constrained page types, status draft/in_review/approved/
  published/unpublished/archived, current/approved/published revision pointers,
  `UNIQUE (page_type, slug)`), `site_page_revisions` (`UNIQUE (page_id, revision_number)`,
  `sources_json`/`tags_json`/`categories_json`, author, editor, change/correction notes,
  autosave flag), `site_redirects` (301/302/307/308, `from_path <> to_path`), `site_deploys`
  (preview/staging/production; built/deployed/verified/failed/rolled_back; manifest digest
  length 64, approval ref/by, `restored_from`), `newsletter_subscribers` (`email_norm` UNIQUE,
  pending/confirmed/unsubscribed/deleted, only `token_hash`), `newsletter_events`,
  `dns_zone_backups` (content-addressed digest), `dns_change_requests` (11 record types,
  blocked_no_backup/blocked_no_approval/approved/applied/cancelled) — 8 tables plus 9 indexes,
  0 triggers. Live DB verified read-only: `schema_version` "15", `PRAGMA quick_check` ok,
  migration applied_at 2026-12-18T02:33:11+00:00, all 8 tables and 9 indexes present, all 8
  tables empty (0 rows), `db_bytes` 51,634,176; evidence
  `docs/evidence/r7/live_db_v15_migration.json`.
- **Website CMS** (`lexbrief/website.py` new, 2,584 lines, 34 public names): `PAGE_TYPES` (15),
  `FIXED_PAGE_TYPES` (10) with canonical paths, `REQUIRED_PAGES` (11 seeds incl.
  `editorial-policy`, `corrections-policy`), `bootstrap_required_pages`; lifecycle
  `create_page`, `edit_page`, `autosave_draft`, `submit_page`, `approve_page` (owner only),
  `publish_page` (approval must match the current revision), `unpublish_page` (keeps
  approval), `archive_page` (owner + `confirm`), `restore_page`; revision history
  (`page_revisions`, `get_revision`); redirects `add_redirect` (refuses live URLs,
  self/loop targets, chains), `resolve_redirect`, `deactivate_redirect`; rendering
  `render_page_html` (semantic HTML, canonical link, meta, Open Graph, JSON-LD incl.
  Organization publisher, nav, article metadata, `<section aria-label="Sources">`) and
  `build_site` (live pages + `sitemap.xml`, `robots.txt`, `feed.xml`, `manifest.json`),
  `broken_links`, `site_audit`, `link_suggestions`; releases `record_build`, `approve_release`,
  `publish_release` (pluggable publisher/verifier; no publisher ⇒ nothing sent; production
  needs `approval_ref`; default verifier = local site audit; failed verifier ⇒ `failed`),
  `rollback_to` (verified target only, records `restored_from`), `current_release`,
  `list_deploys`. Audit actions `site.page.*`, `site.redirect.*`, `site.deploy.*`.
- **Newsletter store** (`lexbrief/newsletter.py` new, 443 lines, 14 public names): double
  opt-in (`subscribe` returns a single-use token once and stores only its hash;
  `mark_confirmation_sent`; `confirm_subscription`; unknown/used token → `confirm_refused`),
  `unsubscribe_by_token`/`unsubscribe_by_email` (idempotent), `delete_subscriber`/
  `delete_by_email` (`deleted` tombstone, email and token hash scrubbed), `is_opted_in`,
  `newsletter_counts`; `DELIVERY_NOTE` — no mail provider is connected, the confirmation
  token must be delivered by the owner through a trusted channel.
- **DNS gate** (`lexbrief/dns_gate.py` new, 403 lines, 12 public names): `backup_zone`
  (content-addressed, audit `dns.backup.taken`), `request_change` (starts `blocked_no_backup`;
  MX/SPF/DKIM/DMARC flagged `mail_record`), `approve_change` (owner only, non-empty
  `approval_ref`, matching-zone backup), `record_applied` (approved requests only; the change
  is made externally), `cancel_change`, `assess_request`. No DNS write path exists.
- **Evaluation** (`lexbrief/website_eval.py` new, 1,578 lines,
  `docs/evidence/r7/website_eval.json`, generated 2026-12-18T02:30:00+00:00): deterministic
  offline evaluation `website_cms` over an in-memory DB; 7 scenarios (pages 5, cms 10,
  revisions 4, seo 9, newsletter 6, deploy 10, dns 6 — 50 checks), 7 metrics at threshold 1.0
  (`public_page_set_accuracy`, `cms_lifecycle_accuracy`, `revision_history_accuracy`,
  `seo_audit_accuracy`, `newsletter_lifecycle_accuracy`, `deploy_rollback_accuracy`,
  `dns_gate_accuracy`). Measured pass, `failed_metrics=[]`, `failed_checks=[]`, all seven
  metrics 1.0; corpus `site_pages` 19, `site_page_revisions` 26, `site_redirects` 2,
  `site_deploys` 7, `newsletter_subscribers` 2, `newsletter_events` 7, `dns_zone_backups` 1,
  `dns_change_requests` 2; `model_calls=0`, `network_calls=0`, `db_quick_check` ok.
- **Tests** (new, 44): `tests/test_migrations_v15.py` (6), `tests/test_r7_website.py` (21),
  `tests/test_r7_newsletter_dns.py` (13), `tests/test_r7_website_eval.py` (4) — targeted run
  44 passed in 11.05 s. `scripts/release_gate.py` `CRITICAL_GLOBS` extended
  (`tests/test_migrations_v15.py`, `tests/test_r7_*.py`; 65 gate-critical files).
  Schema-version test fixtures bumped `"14"` → `"15"` in 14 existing test files (v14/v15
  migration self-tests keep their own expected values).
- **Release gate**: final pass in `docs/evidence/r7/gate/release_gate_evidence.json`
  (generated 2026-12-18T05:00:52+00:00) — 9/9 checks, exit 0, 3,461 collected, 3,460 passed,
  1 allow-listed skip (`tests/test_studio_secrets.py:191`), 0 failed, `3460 passed, 1 skipped
  in 1790.04s (0:29:50)`, gate duration 1,792.83 s, 65 gate-critical files, repo before/after
  identical (head `6ba7850`, 36 modified, 122 untracked, 158 dirty). One earlier attempt is
  preserved honestly at `docs/evidence/r7/gate_attempt_20261218T0339_timeout_fail/`: timed out
  at 3,601.45 s (6/9 checks, collected 3,461, accounted 0) while the owner's scheduled
  `scripts/run_journalist.py` loaded `llama-server.exe` (~4.89 GB, host memory 174.5 MB free /
  97% load); the pytest log's 21 failure marks mapped to 20 hard-coded `"14"` schema-version
  assertions across 14 test files plus one host-load flake that passed in isolation and in
  the final gate. Fixed by the fixture bump above and waiting for the owner's model process
  to exit naturally (not killed).
- **Honest limits**: R7 is deterministic and offline (`model_calls=0`, `network_calls=0`); no
  live publisher/deploy target is configured (nothing deployed; Cloudflare Pages Direct
  Upload from Phase 6 is the candidate behind the owner gate — ADR-026); no mail provider is
  connected (nothing sent); no DNS automation by design; no Studio/panel UI for CMS,
  newsletter or DNS tables; live v15 tables empty until first use; the stdlib `build_site`
  is the static builder (no Astro installed). Docs updated: `docs/website/
  WEBSITE_AND_CMS_SPEC.md` (new), ADR-026 (`docs/architecture/ARCHITECTURE_DECISIONS.md`),
  traceability matrix (FR-044, FR-048, FR-050 → Implemented (R7), FR-045, FR-046, FR-047,
  FR-049 → Implemented (R7); counts Implemented 53 · Partial 16 · Gap 4 · By absence 2),
  `DATA_AND_EVENT_CONTRACTS.md` (§5, §7, §10, §11), `IMPLEMENTATION_LOG.md`,
  `MASTER_ROADMAP.md`.

## 2026-12-18 — LXB-ENG-SPEC-001 R6: QC, rights and approval — five independent QC gates, hard-fail override, risk routing, review queue, incident case module and forbidden-agent-action guard

R6 of the specification programme (R0–R5 landed earlier). The live database is at schema v14
(applied automatically by schema initialisation on connect at 2026-12-17T19:52:53+00:00;
additive only — nearest prior backup `data/backups/lexbrief-20261217T130254142092Z.db`,
49,463,296 bytes); no live source was fetched, no model call was made (`model_calls=0`,
`network_calls=0`), no account or payment action was taken, and committing is the owner's step.

- **Schema v14** (`lexbrief/storage/migrations_v14.py` new, 381 lines, re-exported from
  `lexbrief/storage/migrations.py`, `lexbrief/storage/schema.py`): additive and idempotent.
  New tables: `qc_runs`, `qc_gates` (`UNIQUE (qc_run_id, gate)`), `qc_scores` (8 metrics,
  score 0–1 with the threshold applied and passed flag), `qc_policies` (versioned threshold
  sets), `review_queue` (`UNIQUE (qc_run_id, item_id)`, status waiting/claimed/approved/
  rejected/cancelled), `incident_cases`, `incident_evidence`, `incident_actions` — 8 tables
  plus 8 indexes plus 2 append-only triggers on `incident_evidence`
  (`trg_incident_evidence_no_update`, `trg_incident_evidence_no_delete`). Live DB verified
  read-only: `schema_version` "14", `PRAGMA quick_check` ok, migration applied_at
  2026-12-17T19:52:53+00:00, all 8 tables present and empty (0 rows); evidence
  `docs/evidence/r6/live_db_v14_migration.json`.
- **QC gates and decision** (`lexbrief/qc.py` new, 1,821 lines): `run_qc` runs the five named
  gates (`GATES`: factual, citation, editorial, technical, rights) as five independent
  `qc_gates` rows with their own named checks, findings and hard failures; records the eight
  independent `SCORE_METRICS` side by side (never averaged) against the active versioned
  policy (`DEFAULT_POLICY_VERSION = "qc-policy-v1"`, `DEFAULT_THRESHOLDS`,
  `register_policy` requires `calibration_samples >= 1` and `calibrated_against` and audits
  `qc.policy.registered`); hard failures decide before any numeric score; `pass` only when
  all five gates pass, risk is low and `autopilot_eligible`; one deterministic run id per
  item, version, content digest, format, platform, policy version and risk-flag set (a fix
  surfaced while building the evaluation). `classify_risk` (low/medium/high/blocked),
  `review_queue`/`claim_review`/`resolve_review`/`review_decision`/`queue_summary`
  (priorities blocked 100 · high 80 · medium 50 · low 30; deterministic
  `priority DESC, created_at ASC, rowid ASC` order), and `publish_precheck`/
  `require_publishable`/`QCPublishBlocked` (codes `qc_required`, `qc_blocked`,
  `high_risk_review_required`, `review_required`).
- **Incident cases** (`lexbrief/incidents.py` new, 1,227 lines): 10 CHECK-constrained
  categories, severity by category (low/medium/high/critical), status
  open/investigating/escalated/awaiting_owner/resolved/closed; `create_case`,
  `preserve_evidence`/`preserve_item`, `identify_channel`, `pause_affected` (scoped pause
  reporting `master_pause_untouched`), `notify_owner`, `prepare_dossier` (schema
  `lexbrief-incident-dossier-v1`), `escalate`, `route_to_counsel`, `record_decision`,
  `resolve_case`; seven `FORBIDDEN_AGENT_ACTIONS` (`admit_liability`, `contact_complainant`,
  `file_legal_reply`, `send_legal_reply`, `submit_legal_response`, `submit_appeal`,
  `destroy_evidence`) refused for every agent through `check_agent_action`/
  `require_agent_action` and recorded as `incident.agent_action_refused`.
- **Evaluation** (`lexbrief/qc_eval.py` new, 1,033 lines, `docs/evidence/r6/qc_eval.json`,
  generated 2026-12-17T20:40:00+00:00): deterministic offline evaluation `qc_risk_incidents`
  over an in-memory DB; 10 scenarios (gates, hard_fail, risk, queue, precheck, policy,
  incident, evidence, agent, pause), 36 checks, 10 metrics at threshold 1.0. Measured pass,
  `failed_metrics=[]`, all ten metrics 1.0; corpus `qc_runs` 10, `qc_gates` 50, `qc_scores`
  80, `qc_policies` 4, `review_queue` 8, `incident_cases` 11, `incident_evidence` 5,
  `incident_actions` 25; `model_calls=0`, `network_calls=0`, `db_quick_check` ok.
- **Tests** (new, 39): `tests/test_migrations_v14.py` (5), `tests/test_r6_qc.py` (20),
  `tests/test_r6_incidents.py` (10), `tests/test_r6_qc_eval.py` (4) — targeted run 39 passed
  in 3.42 s. `scripts/release_gate.py` `CRITICAL_GLOBS` extended
  (`tests/test_migrations_v14.py`, `tests/test_r6_*.py`; 61 gate-critical files).
- **Long-suite test-fixture fixes** (no production code changed): `tests/test_failure_injection.py`
  now stamps provider "fresh" rows with `utc_now()` at call time (a module-import-time stamp
  exceeded the gateway's freshness window late in the suite) and passes `min_free_mb=0` to
  four injected-screenshot renders; `tests/test_studio_panel.py` derives the research scoring
  fixture from the real UTC date (`today - 5 days`) so a UTC-midnight crossing cannot move the
  timeliness bracket; `tests/test_creative_studio.py` pins `render._free_mb` to 4000.0 MB in
  the autouse `steady_engine` fixture.
- **Release gate**: final pass in `docs/evidence/r6/gate/release_gate_evidence.json`
  (generated 2026-12-18T00:45:48+00:00) — 9/9 checks, exit 0, 3,417 collected, 3,416 passed,
  1 allow-listed skip (`tests/test_studio_secrets.py:191`), 0 failed, duration 1,574.12 s,
  repo before/after identical (head `6ba7850`, 36 modified, 113 untracked, 149 dirty). Three
  earlier attempts are preserved honestly under `docs/evidence/r6/`: a timeout (6/9 checks,
  3,601.1 s), 5 failures in `test_failure_injection.py` from the import-time clock stamp
  (`gate_attempt_20261217T2244_clock_fixture_fail`, 7/9, 2,853.51 s), and 4 failures — three
  renders deferred by the host RAM floor and one scoring assertion across UTC midnight
  (`gate_attempt_20261217T2346_host_memory_and_midnight_fail`, 7/9, 2,068.76 s).
- **Honest limits**: R6 QC gates and incident handling are deterministic and offline
  (`model_calls=0`); no model-backed QC opinions and no Studio/panel UI for the QC or incident
  tables yet; live v14 tables are empty until first run; the automatic v14 migration had no
  dedicated pre-migration backup between 13:02:54Z and 19:52:53Z (nearest prior backup exists;
  v14 alters nothing existing). Docs updated: traceability matrix (FR-039, FR-040, FR-043,
  FR-073 → Implemented (R6), FR-042 → Implemented (R6), FR-041 R6 evidence; counts
  Implemented 46 · Partial 20 · Gap 7 · By absence 2), `DATA_AND_EVENT_CONTRACTS.md` (§5,
  §11), `EDITORIAL_AND_QC_SPEC.md` (status, §4–§6, §8, §10), `IMPLEMENTATION_LOG.md`,
  `MASTER_ROADMAP.md`.

## 2026-12-17 — LXB-ENG-SPEC-001 R5: expert and editorial engine — versioned expert profiles, structured parallel analysis, conflict reconciliation, EIC brief, channel adaptations and evaluation

R5 of the specification programme (R0–R4 landed earlier the same day). The live database is
at schema v13 (applied automatically by schema initialisation on connect at
2026-12-17T15:32:12+00:00; additive only — nearest prior backup
`data/backups/lexbrief-20261217T130254142092Z.db`, 49,463,296 bytes); no live source was
fetched, no model call was made (`model_calls=0`, `network_calls=0`), no account or payment
action was taken, and committing is the owner's step.

- **Schema v13** (`lexbrief/storage/migrations_v13.py` new, re-exported from
  `lexbrief/storage/migrations.py`, `lexbrief/storage/schema.py`): additive and idempotent.
  New tables: `expert_profiles` (versioned, `UNIQUE (profile_key, version)`),
  `expert_reports` (structured §5.4 response), `expert_conflicts` (open/unresolved/resolved,
  `requires_more_evidence`), `editorial_briefs`, `editorial_adaptations`
  (`UNIQUE (brief_id, format)`) — 5 tables plus 7 indexes; CHECK constraints on profile
  status/risk_class, report status/confidence, conflict severity/status, brief and adaptation
  status. Live DB verified read-only: `schema_version` "13", `PRAGMA quick_check` ok,
  migrations rows 6–13 applied, all 5 tables and 7 indexes present, v13 tables empty (0 rows);
  evidence `docs/evidence/r5/live_db_v13_migration.json`.
- **Expert engine** (`lexbrief/experts.py` new, 2096 lines, 26 exports): seven seeded active
  domain expert profiles with the §6.6 fields, versioned with history and audited
  (`experts.profile_versioned`), relevance-based selection (`select_experts` — never all
  experts), the §5.4 typed job envelope (`build_job_envelope`, `validate_envelope`) and
  structured response contract (`validate_agent_response`, `response_schema` — prose or an
  incomplete envelope is refused), deterministic offline `analyze_expert` (every finding
  cites a dossier evidence id; `insufficient_evidence` / `abstained`), conflict detection and
  reconciliation (higher authority tier resolves by precedence; equal-tier disagreement stays
  `unresolved` with `requires_more_evidence`), parallel `run_expert_analysis`
  (`ThreadPoolExecutor`, deterministic across runs) and `dossier_from_retrieval`.
- **EIC and adaptations** (`lexbrief/eic.py` new, 863 lines, 10 exports): `synthesize_brief`
  (structured brief — audience + basis, angle, thesis, key claims with evidence and expert
  report ids, limitations, unresolved issues, platform requirements — stored as a
  `content_item` kind `brief` versioned in the content ledger; same inputs ⇒ same brief;
  regeneration supersedes and keeps history), `generate_adaptations` (channel-native drafts
  validated against `studio/formats.py` contracts — default `website_article`,
  `linkedin_post`, `x_thread` — sharing one parent content item; unknown format refused;
  unchanged brief adds no version), and `run_editorial_pipeline` (dossier → expert analysis
  → brief → adaptations).
- **Evaluation** (`lexbrief/expert_eval.py` new, 968 lines, `docs/evidence/r5/expert_eval.json`):
  deterministic offline evaluation over in-memory DBs; 8 scenarios, 35 checks, 9 metrics at
  threshold 1.0. Measured pass, `failed_metrics=[]`, all nine metrics 1.0; corpus profiles 8
  (7 active), reports 15, conflicts 2, briefs 5, adaptations 6; `model_calls=0`,
  `network_calls=0`, `db_quick_check` ok.
- **Tests** (new, 22): `tests/test_migrations_v13.py` (5), `tests/test_r5_experts.py` (8),
  `tests/test_r5_eic.py` (6), `tests/test_r5_expert_eval.py` (3) — targeted run 22 passed in
  3.11 s. `tests/test_migrations_v8.py` schema-pin updated; `tests/test_restore_cli.py`
  age-fixture given a 30 s margin (fixes a pre-existing truncation flake where a stamp exactly
  21 h old could render "20 h 59 m"). `scripts/release_gate.py` `CRITICAL_GLOBS` extended
  (`tests/test_migrations_v13.py`, `tests/test_r5_*.py`; 57 gate-critical files).
- **Release gate**: final pass in `docs/evidence/r5/gate/release_gate_evidence.json`
  (generated 2026-12-17T18:42:30+00:00) — 9/9 checks, exit 0, 3,378 collected, 3,377 passed,
  1 allow-listed skip (`tests/test_studio_secrets.py:191`), 0 failed, duration 1,579.48 s,
  repo before/after identical (head `6ba7850`, 34 modified, 105 untracked, 139 dirty). An
  earlier attempt (2026-12-17T17:49:57+00:00) failed 7/9 checks: 14 tests — 11 in
  `tests/test_creative_studio.py` and 3 in `tests/test_failure_injection.py` — failed because
  host free memory dipped to 337 MB, below the 900 MB render floor (renders returned `deferred`
  instead of producing a card / refusing); no gate-critical test failed, the files re-ran green
  (73 passed in 13.92 s), and the attempt is preserved under
  `docs/evidence/r5/gate_attempt_20261217T1749_memory_pressure_fail/`.
- **Honest limits**: R5 expert and EIC synthesis is deterministic and offline (`model_calls=0`);
  no model-backed EIC call behind the gateway and no Studio/panel UI for the expert/editorial
  tables yet; live v13 tables are empty until first run; `tools` registry (FR-006) and a central
  required-source-refs registry (FR-005) stay Partial. Docs updated: traceability matrix
  (FR-018, FR-019, FR-035 → Implemented (R5); counts Implemented 41 · Partial 24 · Gap 8 ·
  By absence 2), `DATA_AND_EVENT_CONTRACTS.md` (§5, §11), `EDITORIAL_AND_QC_SPEC.md`,
  `IMPLEMENTATION_LOG.md`, `MASTER_ROADMAP.md`.

## 2026-12-17 — LXB-ENG-SPEC-001 R4: legal intelligence — instrument lifecycle, dates, versions/diffs, watchlists, alerts, legal brief and evaluation

R4 of the specification programme (R0–R3 landed earlier the same day). The live database is at
schema v12 after a pre-migration backup; no live source was fetched, no model call was made
(`model_calls=0`, `network_calls=0`), no account or payment action was taken, and committing is
the owner's step.

- **Schema v12** (`lexbrief/storage/migrations_v12.py` new, re-exported from
  `lexbrief/storage/migrations.py`, `lexbrief/storage/schema.py`): additive and idempotent.
  New tables: `legal_instruments`, `legal_dates`, `legal_instrument_versions`,
  `legal_provisions`, `section_diffs`, `judgment_extractions`, `precedent_treatments`,
  `watchlists`, `legal_alerts`, `legal_lifecycle_events`, `legal_briefs` (11 tables) plus 11
  indexes; CHECK constraints on instrument_type, date_kind and watchlist min_priority. Live DB
  verified read-only: `schema_version` "12", `PRAGMA quick_check` ok, migrations rows 6–12
  applied, all 11 tables and 11 indexes present; evidence
  `docs/evidence/r4/live_db_v12_migration.json`; pre-migration backup
  `data/backups/lexbrief-20261217T130254142092Z.db` (49,463,296 bytes).
- **Legal engine** (`lexbrief/legal.py` new, 2140 lines, 32 exports): instrument registration
  (default `verification_status="UNVERIFIED"`), separate legal dates (`parse_date`,
  `extract_dates_from_text`, `record_date`, `list_dates`), lifecycle validation
  (`validate_transition`, 25 event types, separate legislative/judicial transitions; duplicate
  same-House passage invalid; second House → `REQUIRED_HOUSES_PASSED`; judicial instruments
  reject ASSENT_RECEIVED), append-only lifecycle events and states, statute section extraction,
  instrument versions/statute sections/diffs (`classify_diff_class`, `compute_section_diffs`),
  judgment extraction, precedent treatments and `assess_precedential_significance` (High Court
  `binds_nationwide=False`); `process_legal_instrument` runs the whole pipeline on an ingested
  R3 `document_id` with `model_calls: 0` and is idempotent (unchanged judgment: `new_events=0`,
  `alerts=[]`, `brief=None`).
- **Watchlists and alerts** (`lexbrief/watchlists.py` new, 663 lines, 11 exports): idempotent
  watchlists (keywords, jurisdictions, streams, min_priority), matching, priority
  classification (Critical/High/Normal/Informational; unverified → Informational),
  deduplicated alert emission (`new` then `update` with `update_of`; sibling alerts never
  chain; same event re-emitted is skipped), acknowledge/close with audit
  `legal.alert_acknowledged`, and `alert_counts`.
- **Legal impact brief** (`lexbrief/legal_brief.py` new, 1020 lines, 10 exports): 14 fields with
  the five segment labels (official text, extracted fact, AI explanation, editorial opinion,
  unresolved question); ungrounded fields fall back to an UNRESOLVED QUESTION "Not established
  from the recorded source…"; idempotent per (instrument, event); `validate_legal_brief_fields`;
  Markdown `render_legal_brief`; review workflow `set_brief_review` (unreviewed → in_review →
  reviewed/approved/rejected; draft/needs_review/ready/withdrawn; audit `legal.brief_review`).
- **Legal evaluation** (`lexbrief/legal_eval.py` new, 1481 lines, `docs/evidence/r4/legal_eval.json`):
  deterministic offline evaluation over an in-memory DB with a scripted mock fetcher; 9
  scenarios (new_judgment, judgment_idempotency, high_court, appeal_and_stay,
  larger_bench_reference, legislative_change, full_commencement, bill_lifecycle,
  unverified_tier_b), 82 checks, 6 metrics at threshold 1.0. Measured pass,
  `failed_metrics=[]`, all six metrics 1.0; corpus 8 instruments, 5 versions, 9 provisions,
  3 section diffs, 3 judgment extractions, 3 treatments, 15 dates, 19 lifecycle events,
  4 watchlists, 10 alerts, 11 briefs; `fetcher_calls=10`, `model_calls=0`, `network_calls=0`,
  `db_quick_check=ok`.
- **Tests**: new `tests/test_migrations_v12.py` (4), `test_r4_legal.py` (10),
  `test_r4_watchlists.py` (9), `test_r4_legal_brief.py` (6), `test_r4_legal_eval.py` (3) =
  32 new tests. Targeted set: 32 passed in 5.57 s; regression sets 175 passed in 97.46 s and
  43 passed in 18.75 s. Full release gate
  (`docs/evidence/r4/gate/release_gate_evidence.json`): 9/9 checks, exit 0, 3,356 collected,
  3,355 passed, 1 allow-listed skip (`tests/test_studio_secrets.py:191`), 0 failed,
  `3355 passed, 1 skipped in 1716.89s (0:28:36)`, gate duration 1,722.18 s, 53 gate-critical
  files (`scripts/release_gate.py` now includes `tests/test_migrations_v12.py` and
  `tests/test_r4_*.py`).
- **Docs**: `docs/legal/LEGAL_INTELLIGENCE_SPEC.md` (R4 state, remaining limits),
  `docs/requirements/FUNCTIONAL_REQUIREMENTS_TRACEABILITY.md` (FR-022…030 → Implemented (R4);
  FR-025 Partial → Implemented; FR-009/012/013/017/021/031 honest notes; counts at R4:
  Implemented 38 · Partial 26 · Gap 9 · By absence 2), `docs/requirements/DATA_AND_EVENT_CONTRACTS.md`
  (§4 v12 tables, §11 change log), `docs/implementation/IMPLEMENTATION_LOG.md` (R4 entry),
  `docs/implementation/MASTER_ROADMAP.md`.
- **Open**: official legal connectors and owner rights review (the 5 legal `source_registry`
  entries stay `manual_only`/`unreviewed`; FR-021 Partial); retrieval not yet filtered by
  `legal_dates` (FR-017 Partial); real official documents and a labelled law-as-at-date set;
  UI surfacing of coverage limits → R7 (FR-031 Partial); the optional §7.6 9-term topic score
  formula is not aligned with `studio/scoring.py` v1 (FR-013 note); `processing/events.py`
  clustering is not legal-type-aware.

## 2026-12-17 — LXB-ENG-SPEC-001 R3: shared source registry, conditional ingest, passage layer, hybrid retrieval and retrieval evaluation

R3 of the specification programme (R0–R2 landed earlier the same day). The live database is at
schema v11 after a backup; no live source was fetched, no model call was made (`model_calls=0`,
`network_calls=0`), no account or payment action was taken, and committing is the owner's step.

- **Schema v11** (`lexbrief/storage/migrations.py`, `lexbrief/storage/schema.py`): additive and
  idempotent. New tables `source_registry`, `documents`, `document_versions`, `passages`,
  `fetch_state`, `retrieval_traces` plus six indexes; CHECK constraints on tier (A/B/C), rights
  status, retrieval method and fetch-state status. Live DB verified read-only: `schema_version`
  "11", 73 tables, `PRAGMA quick_check` ok, the six v11 tables have 0 rows; backup
  `data/backups/lexbrief-20261217T120916987505Z.db` (49,459,200 bytes); evidence
  `docs/evidence/r3/live_db_v11_migration.json` (records that an earlier `connect()` had already
  applied the migration before the verification script ran).
- **Source registry** (`lexbrief/source_registry.py` new): 18-source catalog — Tier A 7 · B 8 ·
  C 3; streams T 10 · C 5 · L 10 · W 0; rights unreviewed 13 · manual_only 5; methods RSS 10 ·
  manual 5 · HTML 3. `sync_registry` is additive and keeps owner rights unless `overwrite=True`;
  `set_rights` is audited (`source.rights`); `registry_report` counts 18 total / 18 active /
  13 fetchable / 13 rights pending and joins the latest `source_health` row per source;
  `coverage_report` lists per-stream gaps (C: no Tier A primary-evidence source; W: no sources).
  CLI `python -m lexbrief.source_registry sync|list|report|coverage`.
- **Passage layer** (`lexbrief/passages.py` new): `extract_passages` emits paragraphs and
  blank-line-separated headings with 0-based `char_start`/`char_end` into the normalised text,
  `text_sha256`, 1-based form-feed `page_no`, `paragraph_no`, `section_ref`, `token_count`;
  `verify_passage` re-checks bounds, slice equality and hash.
- **Conditional ingest** (`lexbrief/ingest.py` new): blocked sources (inactive, restricted,
  manual_only, manual) never fetch; fetchable ones send `If-None-Match`/`If-Modified-Since`;
  304 or identical bytes ⇒ `unchanged`, no new version, 0 model calls; new/changed content is
  stored write-once at `<raw_root>/docs/<sha[:2]>/<sha>.bin`, writes `documents` +
  `document_versions` (prior active version `superseded`, never overwritten), extracts passages,
  updates `fetch_state` with failure backoff (base max(60, poll), doubling, cap 604800 s) and
  audits `document.new`/`document.changed`/`document.status`. Extraction confidence: `plain` 1.0,
  `html_text` 0.75, JSON/XML 0.6, unsupported content types (e.g. PDF) ⇒ `manual_required`
  with no document rows.
- **Hybrid retrieval and provenance** (`lexbrief/retrieval.py` new): `build_context` applies hard
  filters (authority tier, jurisdiction, stream, doc_type, source_id, allowed set, status,
  point-in-time version windows for `requested_date`), scores 0.45 lexical (FTS5 `passage_fts`,
  created on demand) + 0.15 semantic (only when an embedder is injected) + 0.20 authority +
  0.10 temporal + 0.10 exactness, dedups near-duplicates with `also_found_in`, packs context to
  `max_chars`, returns offsets/hashes/version ids and a `citation`, writes a `retrieval_traces`
  row per call, abstains with `insufficient_reason` + `ANSWER_POLICY` on no match, and
  `validate_claims` rejects claims whose quote is not verbatim in a passage returned by the
  named trace. CLI `python -m lexbrief.retrieval --query …` (exit 3 on abstain).
- **Retrieval evaluation** (`lexbrief/retrieval_eval.py` new, `docs/evidence/r3/retrieval_eval.json`):
  deterministic offline, k=4, 12 labelled cases + 1 claim-validation case on a mock-fetcher
  corpus (19 sources, 5 documents, 6 versions, 25 passages, 13 traces, 2 unchanged events,
  8 fetcher calls). Measured pass, `failed_metrics=[]`: recall@4 0.975 (threshold 0.95),
  precision@4 0.9 (0.85), MRR 1.0 (0.95), nDCG@4 1.0 (0.95), citation_exactness 1.0,
  temporal_correctness 1.0, jurisdiction_correctness 1.0, tier_compliance 1.0,
  no_source_abstain_rate 1.0, answer_coverage 1.0, claim_validation_accuracy 1.0; claim
  validation 4 checked, 1 supported, 3 unsupported (rate 0.75). The cases are synthetic; a real
  labelled set is not yet built.
- **Tests**: new `tests/test_migrations_v11.py` (5), `test_r3_source_registry.py` (9),
  `test_r3_passages.py` (5), `test_r3_terms.py` (2), `test_r3_ingest.py` (12),
  `test_r3_retrieval.py` (11), `test_r3_retrieval_eval.py` (3) = 47 new tests; schema-version
  pins moved from "10" to "11" across the migration, restore, offsite and panel tests. Targeted
  set: 77 passed in 21.62 s. Full release gate
  (`docs/evidence/r3/gate/release_gate_evidence.json`): 9/9 checks, exit 0, 3,324 collected,
  3,323 passed, 1 allow-listed skip (`tests/test_studio_secrets.py:191`), 0 failed,
  `3323 passed, 1 skipped in 1966.07s (0:32:46)`, gate duration 1,979.47 s, 48 gate-critical
  files (`scripts/release_gate.py` now includes `tests/test_migrations_v11.py` and
  `tests/test_r3_*.py`).
- **Docs**: `docs/knowledge/RAG_AND_RETRIEVAL_SPEC.md` (R3 state per section, gap table),
  `docs/requirements/FUNCTIONAL_REQUIREMENTS_TRACEABILITY.md` (FR-005/009/010/011/012/014/015/
  016/017/020/025/031; counts at R3: Implemented 29 · Partial 27 · Gap 17 · By absence 2),
  `docs/implementation/IMPLEMENTATION_LOG.md` (R3 entry), `docs/implementation/MASTER_ROADMAP.md`.
- **Open**: owner rights review for the 13 unreviewed sources; manual extraction for the 5
  manual-only legal sources; legacy `scraper/` connectors are not yet stream-tagged or switched
  to conditional fetch; W stream has no source; default semantic vectors need an embedder and
  an evaluation showing benefit; legal-type/lifecycle clustering, query parsing and relation
  expansion are R4 work.

## 2026-12-17 — LXB-ENG-SPEC-001 R2: durable jobs, scheduler catch-up, worker, hosting ledger, cloud secret adapter, off-disk backups and observability

R2 of the specification programme (R0 forensics and R1 cloud model adapter landed earlier the
same day). The live database was migrated from schema v9 to v10 after a pre-v10 backup; the
live `data\` folder, the owner's accounts and the live backup set were not otherwise written;
no cloud account, plan, bucket or payment method was created and no model or hosting call was
made. Committing is the owner's step.

- **Schema v10** (`lexbrief/storage/migrations.py`, `lexbrief/storage/schema.py`): additive and
  re-runnable. New tables `hosting_costs` and `workers`; six new `jobs` columns (`lease_owner`,
  `lease_expires_at`, `heartbeat_at`, `idempotency_key`, `max_attempts`, `timeout_seconds`)
  added by name; existing rows backfilled `idempotency_key = job_id`; partial unique index
  `idx_jobs_idempotency` over non-empty keys. Live DB verified read-only: `schema_version`
  "10", 67 tables, `PRAGMA quick_check` ok, `jobs` 61, `hosting_costs` 0, `workers` 0,
  `budget_ledger` 0.
- **Durable leases and worker** (`lexbrief/jobs.py`, `lexbrief/worker.py` new): `JobStore.claim`
  takes one due job with a conditional UPDATE guarded by `status IN ('queued','deferred')`;
  `heartbeat` and `recover_stale_leases` requeue a dead worker's job (or abandon it once
  `max_attempts` is reached); `DEFAULT_LEASE_SECONDS = 600`. `worker.py` is the single entry
  point (`--once`/`--drain`, `--limit`, `--kinds`, `--lease-seconds`, `--worker-id`, `--json`),
  registers each process in `workers`, dispatches only registered handlers (`publish.dispatch`,
  `newsroom.schedule`), and wires the newsroom `before_stage` callback to `heartbeat`. Handlers
  keep their existing idempotency (delivery idempotency key, active-run guard), so a killed and
  resumed job does not publish or start a run twice.
- **Scheduler catch-up** (`lexbrief/studio/schedules.py`): `missed_occurrences` returns the due
  windows that were skipped while the PC was off; `run_due_schedules` runs one catch-up for
  the missed window, records the missed timestamps and writes a `schedule.catch_up` audit row
  instead of computing the next slot from now and silently dropping the day.
- **Hosting ledger against ₹500** (`lexbrief/hosting_costs.py` new, FR-070): `record_cost`,
  `delete_cost`, `list_costs`, `month_report`, `history` over the separate `hosting_costs`
  table (categories compute/storage/egress/domain/backup/addon/other; audit
  `hosting_cost.recorded`/`hosting_cost.deleted`); report flags over-budget honestly and an
  empty month says "recorded: false" rather than "free"; CLI `record|list|report` (exit 1 over
  budget, 2 invalid). Live ledger: 0 rows, ₹0.
- **Cloud secrets adapter** (`lexbrief/studio/secret_backends.py` new, FR-072): storage modes
  `cloud_env` (`LEXBRIEF_SECRET_<NAME>`) and `cloud_file` (`LEXBRIEF_CLOUD_SECRETS_DIR/<name>`),
  fail-closed `resolve_secret`, `register_cloud_secret`, `backend_report`. Cloud
  `store_secret`/`rotate_secret` raise on purpose — rotation means a new provider-side secret
  version plus a worker restart. The local DPAPI vault stays the default; no live cloud secret
  manager is connected.
- **Off-disk backup and restore** (`lexbrief/offsite.py` new, FR-074): copies the database plus
  a `raw` tarball and a SHA-256 manifest to an off-disk root (`backup`, `list`, `restore`,
  `status`; `--if-due --max-age-hours 24 --keep 7`); restore refuses the live database path and
  non-empty targets; a local-directory stand-in backend is used until a cloud bucket exists.
- **Observability** (`lexbrief/observability.py` new, FR-075/FR-008): `health_snapshot` covers
  queue, workers, provider, schedules, sources, connectors, cost (AI ledger + hosting ledger
  against ₹500) and security (secret backend, off-disk copies, scan state) with `warn`/`critical`
  alerts; CLI `--json`; authenticated `GET /studio/api/metrics`; additive `/healthz` headers
  `X-LexBrief-Health` and `X-LexBrief-Alerts` (body stays `ok`; never creates a database file).
- **Costed hosting comparison** (`docs/architecture/ARCHITECTURE_DECISIONS.md` ADR-025): prices
  verified live 2026-12-17 (FX USD→INR 92.213571 at 00:02:32Z). Selected: Fly.io
  shared-cpu-1x 512 MB + 1 GiB volume at $3.84 ≈ ₹354.10/month (headroom ₹145.90 under the
  ₹500 hosting budget) plus Cloudflare R2's free tier for the off-disk copy; runner-up
  DigitalOcean $4.00 ≈ ₹368.85; options above ₹500 (Hetzner CX23 €5.99 ≈ ₹589.66; Cloudflare
  Workers Paid $5 ≈ ₹461.07 plus overage) recorded honestly with their caveats. Projection
  only — nothing activated (owner gate #2).
- **Config**: `LEXBRIEF_SECRET_BACKEND`, `LEXBRIEF_CLOUD_SECRETS_DIR`, `LEXBRIEF_OFFSITE_ROOT`
  (defaults keep local mode); `.env.example` documented.
- **Tests**: new `tests/test_migrations_v10.py`, `tests/test_r2_worker_and_leases.py` (18),
  `tests/test_r2_hosting_costs.py` (9), `tests/test_r2_observability.py` (14),
  `tests/test_r2_offsite.py` (7), `tests/test_r2_secret_backends.py` (7) — R2 targeted total
  55 passed, 0 failed, 0 skipped; `test_r2_observability.py + test_admin_panel.py +
  test_desktop.py` → 63 passed. Gate attempt 1 failed 7 tests: two schema-version pins still at
  "9" (`tests/test_review_export.py`, `tests/test_storage_repo.py`, moved to "10") and five
  RAM-floor deferrals in `tests/test_failure_injection.py`/render while the host reported
  ~270 MB free (they passed on re-run: 60 passed in 12.22 s); attempt 1 is kept in
  `docs/evidence/r2/gate_attempt1_low_ram_and_v10_pins/`. Full release gate attempt 2:
  `docs/evidence/r2/gate/` — 9/9 checks, exit 0, 3,277 collected, 3,276 passed, 1 allow-listed
  skip (`tests/test_studio_secrets.py:191`), 0 failed, 1,388.88 s pytest / 1,392.97 s gate,
  41 gate-critical files. `scripts/release_gate.py` `CRITICAL_GLOBS` now includes
  `tests/test_migrations_v10.py` and `tests/test_r2_*.py`.
- **Docs**: `docs/operations/CLOUD_DEPLOYMENT_AND_RECOVERY.md` rewritten to R2 status with the
  live-verified comparison, restore and secret-rotation procedures; `docs/operations/
  BUDGET_AND_COST_CONTROLS.md` §7 hosting ledger; `docs/operations/OWNER_ACTIONS.md` gate #2;
  traceability FR-001/002/003/004/006/008/070/072/074/075 and counts at R2 (Implemented 27 ·
  Partial 25 · Gap 21 · By absence 2); roadmap, implementation log and ADR-025.

## 2026-12-17 — LXB-ENG-SPEC-001 R1: cloud model adapter, policy v2, real cost ledger and hard-stop enforcement

First release of the specification programme (R0 forensics landed earlier the same day). The
live database, the live `data\` folder and the owner's accounts were not written; every test
uses temporary roots and the cloud path uses a scripted mock transport. Committing is the
owner's step.

- **Policy v2** (`lexbrief/policy.py`): the ₹1,000 envelope is read from `budget.py`
  (`AI_BUDGET_INR = 1000.0`); every boolean switch (`ALLOW_AUTO_BILLING`, `ALLOW_CREDIT_PURCHASE`,
  `ALLOW_PAID_FALLBACK`, `ALLOW_GPU_RENTAL`, all paid capability flags) stays `False`. The new
  `cloud_model` capability is the single budget-gated exception: it admits only the configured
  provider's own host (`api.anthropic.com`, `api.openai.com`, `generativelanguage.googleapis.com`),
  refuses billing-shaped paths, and every other metered host stays blocked for every other
  capability. `assert_free` stays strict for local/free routes.
- **Cloud adapter** (`lexbrief/ai/cloud.py`, new): one adapter per vendor wire format behind
  `CloudModelClient.generate_json` — structured output, token and cached-token usage, request id,
  stop reason, wall time; typed errors (`CloudAuthError` 401/403 no retry, `CloudRateLimitError`
  429 + Retry-After clamp, `CloudUnavailableError` timeout/5xx, `CloudRequestError`,
  `CloudError`); bounded retry only on 429 and malformed-JSON repair; the API key comes from the
  DPAPI vault by secret name and never enters config, logs, errors or SQLite.
- **Gateway metered gate** (`lexbrief/ai/gateway.py`): before any cloud HTTP call, under the
  one-call lock: declared vendor → configured model → stored price row (`model_prices`) →
  positive FX rate → vault credential → token estimate → `budget.decide(actor="automation")`.
  A refusal makes **zero HTTP calls**, returns `BLOCKED_BUDGET` with the estimated INR, spend,
  ceiling and untouched ₹200 owner reserve, and records cost 0 rows only. WARN (≥ ₹640) is carried
  on the result and the call proceeds. After a response, one priced `budget_ledger` row (tokens,
  cached tokens, USD, actual FX, INR, price id, request id, attempts) and matching
  `agent_runs`/`provider_calls` costs are written. `status()`/`as_json()` report real month spend
  and the envelope; the pipeline status line prints the real cost. Default stays local Ollama and
  cost ₹0.
- **Provider catalogue/registry**: three metered specs (`anthropic-cloud`, `openai-cloud`,
  `google-cloud`) with capability `cloud_model`, cost model `paid`; `record_call` accepts a
  non-zero cost only for them and every other route still goes through `policy.assert_free`;
  metered checks report `UNCHECKED` honestly; summary reports real spend.
- **Config**: `LEXBRIEF_MODEL_PROVIDER`, `LEXBRIEF_CLOUD_MODEL`, `LEXBRIEF_CLOUD_BASE_URL`,
  `LEXBRIEF_FX_INR_PER_USD`, `LEXBRIEF_CLOUD_CREDENTIAL`, `LEXBRIEF_CLOUD_TIMEOUT`,
  `LEXBRIEF_CLOUD_MAX_RETRIES`, `LEXBRIEF_CLOUD_MAX_RETRY_WAIT` (documented in `.env.example`
  with placeholders; defaults leave the cloud path off).
- **Tests**: `tests/test_r1_cloud_model.py` (new, 31 tests) plus updated policy/gateway/providers
  expectations; targeted set 233 passed (59.23 s). Full release gate:
  `docs/evidence/r1/gate/` — 9/9 checks, exit 0, 3,213 collected, 3,212 passed, 1 allow-listed
  skip, 1,412.90 s pytest / 1,416.17 s gate. One pre-existing time-dependent test in
  `tests/test_studio_publishing.py` (hard-coded `now` vs real-time enqueue) failed in attempt 1
  after 04:05Z and was fixed test-only with an explicit `now`; attempt 1 is kept in
  `docs/evidence/r1/gate_attempt1_timestamp_flake/`.
- **Docs**: `docs/operations/BUDGET_AND_COST_CONTROLS.md` R1 status, traceability FR-068/069/071
  implemented (FR-075 cost part), `OWNER_ACTIONS.md` gate #1 expanded with the exact vault/env
  steps, roadmap and implementation log updated. Live database read-only check: schema v9,
  `budget_ledger` 0 rows, `model_prices` 3 rows, `providers` 16 rows (no cloud rows yet).

## 2026-12-17 — MohithBrief Studio: Phases 1–9 (schema v7–v9), acceptance, security review, restore drill and 8 GB measurements

The owner attached the *MohithBrief Studio — Software Engineering Handoff and Project
Implementation Guide* and asked for it to be implemented in the existing build, phase by phase,
without touching the live data. Phases 1–8 landed on 2026-12-16 and the Phase 9 review and
evidence on 2026-12-17. Every run below used a fresh temporary data root; the live database,
the live `data\` folder and the owner's real accounts were not written by any of this work.
Committing is the owner's step.

- **Schema v7–v9, additive only** (`lexbrief/storage/migrations.py`, `SCHEMA_VERSION = "9"`).
  v7 adds the 23 Studio tables (brand, research, ideas, campaigns, approvals, workflow runs and
  stages, agents, goals, social accounts, secret refs, audit logs and the rest); v8 adds
  `publication_records`; v9 adds `experiments`. Phase 8 added no migration. Existing tables and
  rows are untouched; the live database is upgraded by the owner, not by tests.
  `tests/test_migrations_v7.py`, `v8.py` and `v9.py` cover each step.
- **Phase 1 — Studio shell and foundation.** `lexbrief/studio/secrets.py`: DPAPI
  (current-user) vault under `<data_root>/secrets`, owner-only ACL, `secret_refs` holds no
  value — only a SHA-256 of the ciphertext; non-Windows refuses with `SecretVaultUnavailable`.
  `lexbrief/studio/envsettings.py` + `/studio/settings`: `studio.env` editor for non-secret
  keys, vault buttons for secrets, connection checks. `lexbrief/studio/api.py`: JSON envelope
  at `/studio/api`, Pydantic models with `extra="forbid"`, 422 `validation_error` that never
  echoes the input. `lexbrief/studio/audit.py`: hash-chained `audit_logs` (`prev_hash` →
  `entry_hash`, `verify_chain()`) mirrored to `logs/actions.jsonl`. Brand seeds, the Studio
  layout and the first two pages (`/studio/newsroom`, `/studio/brand`) and Start Newsroom Run.
  Phase tests: 105 passed, 1 skipped (the non-Windows vault refusal). Limit: no external
  integration connected; no browser visual review (ADR-012).
- **Phase 2 — Research intelligence.** `lexbrief/studio/research.py` (sources, seed sources,
  discovery intake), `lexbrief/studio/netguard.py` (SSRF guard: scheme/port, private, loopback
  and link-local addresses refused, every redirect re-checked, 1,000,000-byte and 5 s caps),
  `lexbrief/studio/scoring.py` (seven weighted components, versioned), `/studio/research`.
  Limits: heuristic entity extraction; HTML sources manual-only; RSS 2.0 / Atom only.
- **Phase 3 — Verification hardening and the editorial pipeline.** `claims_auto.py` hooked into
  `ai/generator.py` and `publishing.py`; `dossier.py`; `ideation.py`; `campaigns.py` (24
  states); `approval.py` (freeze and verify); `review.py` (five risk flags — legal, financial,
  criminal allegation, breaking, synthetic media — each with a mandatory checklist that
  `require_enhanced_review` enforces); `untrusted.py` for fetched text entering prompts
  (prompt-injection defence). Limit: ideation is deterministic templates; the defence is
  pattern-based.
- **Phase 4 — Script Studio.** `lexbrief/studio/formats.py` (11 draft contracts), `scripts.py`
  (generate, edit, version diff, claim coverage), `/studio/scripts`. Limit: deterministic
  template rendering; coverage is normalised substring matching.
- **Phase 5 — Media production.** `lexbrief/media/tts.py` (honest `ready` / `unconfigured` /
  `unavailable` states), `assets.py` (provenance fields, voice-over, captions), `worker.py`
  (job queue, QC report), `profiles.py` (16:9 and 9:16), `remotion.py`, 13 `/studio/api/media`
  routes. On this host Piper, FFmpeg and Node are not configured, so no real MP4 or voice-over
  was produced and frame rate/loudness are recorded as `not_measured`, not guessed.
- **Phase 6 — Publishing and scheduling.** `lexbrief/studio/publishing.py`: capability matrix,
  the legacy master pause as global kill switch, per-platform automatic opt-in
  (`set_automatic(..., confirm=True)`), account readiness with `missing_scopes`, disclosures
  frozen at approval and re-checked at dispatch, manual packages, `MockAdapter`. 25
  `/studio/api/publishing` routes; `/studio/publishing`. No real adapter or OAuth flow is
  connected — every real platform reports `publishing_unavailable`.
- **Phase 7 — Goals, performance, experiments.** `goals.py` (unset goals, measurements where
  missing stays missing and is never zero), `performance.py` (minimum-n gate), `experiments.py`
  (schema v9), `/studio/goals`, `/studio/performance`. Limit: experiments do not auto-evaluate
  outcomes; no charts.
- **Phase 8 — Autonomous operations.** `agents.py`: nine agents with explicit scopes; the
  `approval.approve` scope is protected and held by no agent, so only the owner approves.
  `newsroom.py`: Start Newsroom Run is a deterministic, offline 12-stage executor
  (`newsroom-v1`), records each stage in `workflow_runs` / `workflow_stages` / `agent_runs`,
  stops at `awaiting_approval`, and records failures as failures. `knowledge.py`: FTS5
  knowledge base. `schedules.py`: `newsroom.schedule` jobs (daily cadence). Pages
  `/studio/operations`, `/studio/knowledge`. Limits: the executor makes no model call and
  produces no copy or media; no background tick is wired (`scripts\work.cmd tick` unchanged);
  schedules run only through the operations routes.
- **Phase 9 — review and evidence** (all scripts write JSON + Markdown into the Qoder
  workspace `mohithbrief-studio\docs\phase9\`):
  - *MB9-01 acceptance.* `scripts\studio_acceptance.py` ran the guide's §12 critical flow
    (13 steps, MockAdapter with a timeout-after-accept) end to end: **13/13 passed in 1.39 s**
    (`acceptance_evidence.md`).
  - *MB9-02 security and recovery.* `SECURITY_REVIEW.md` checks the 18 §9 requirements with
    the code location and evidence for each. `scripts\restore_drill.py` (schema v9 copy with
    the Phase 7 and 8 tables): **24/24 checks, 1.411 s**, `quick_check ok`, 64 tables, the 18
    counted tables match row for row, source SHA-256 unchanged (`restore_drill_evidence.md`).
    `tests\test_phase9_no_secrets_in_logs.py` (2 passed) walks database text, logs and files
    for a fixture secret after a vault write, rotate and a mock publish. `scripts\secret_scan.py`:
    the 364 tracked files scanned clean (exit 0); inside a Git repository the script reads
    `git ls-files`, so untracked files were copied to a directory outside the repository and
    scanned there with `--root` (82 files after the Phase 9 additions, 0 findings) — three
    test fixtures that matched the OpenAI-key pattern were renamed to non-token-shaped
    values first.
  - *MB9-03 performance on the 8 GB host.* `scripts\studio_perf.py`: **20/20 checks in
    61.02 s** on 2026-12-17 while the host was busy (8,073 MB total, ~304 MB available, 96 % in
    use — recorded in the evidence, not hidden). Page medians: nine Studio pages
    46.95–146.33 ms; `/studio/newsroom` 2,115.12 ms and `/studio/settings` 2,153.45 ms, because
    both call `envsettings.connection_checks` → live `GET <OLLAMA_BASE_URL>/api/tags` with a
    2.0 s timeout on every load. The probe measured **2,048.45 ms via `localhost`** and
    **30.63 ms via `127.0.0.1`**, so `.env.example` now sets
    `OLLAMA_BASE_URL=http://127.0.0.1:11434`. Process working set 54.4 → 67.5 MB (peak
    69.5 MB), Python allocation peak 0.18 MB. Jobs: newsroom start to approval 2,718.35 ms,
    approval freeze 69.15 ms, execute to completion 680.68 ms, backup 462.4 ms (1,056,768
    bytes), restore drill 322.31 ms (`studio_perf_evidence.md`).
  - *MB9-04 documentation.* RUNBOOK §5.17 (the Studio pages, secrets, publishing pause, the
    Phase 9 commands, rollback), ADR-013 … ADR-019, `.env.example` refresh (new Studio keys,
    secrets as names only, `127.0.0.1` for Ollama), this entry.
  - *MB9-05 release gate.* `scripts\release_gate.py` ran the complete pytest suite once as a
    child process: **3181 passed, 1 skipped, 0 failed, 0 errors** (3,182 collected, all
    accounted for) in 2,374.69 s; host memory 3,702.7 MB available (54 % in use) at the start
    and 1,117.0 MB (86 %) at the end; HEAD `6ba7850`, 76 uncommitted changed paths at the time.
    The one skip is the documented non-Windows vault-refusal test
    (`tests\test_studio_secrets.py:191`) — the Windows DPAPI path runs and passes in the same
    file; no other gate-critical test was skipped or failed (`release_gate_evidence.md`). The
    first gate run was red and found a time-dependent test:
    `tests\test_studio_panel.py::test_dashboard_numbers_are_live_from_the_database` inserted a
    hard-coded `2026-12-16` `created_at` that stopped matching "today" (UTC) on 2026-12-17; the
    test now stamps the row with `utc_now()`. The legacy `tests\test_creative_studio.py`
    RAM-floor tests that failed on the busy Phase 8 machine passed in this run. Rollback path:
    RUNBOOK §5.17 (*Rollback*) — stop the panel and the scheduled task,
    `scripts\restore.cmd drill` then `restore --apply` from `data\backups`, keep the previous
    code tree.
- **Open with the owner.** ADR-011 (brand rename to "MohithBrief — Law. Technology. Business.
  Explained." — seeds stored, existing exports untouched until the owner confirms) and ADR-012
  (the UI collage was not attached). `docs/phase9/SECURITY_REVIEW.md` carries the hygiene
  items to settle before sign-off; the remaining owner step there is refreshing the live
  `restore.cmd drill` record against `data\backups`.

## 2026-12-15 — schema v6 (the budget spine) and the budget arithmetic, with the paid path still closed

The owner authorised a paid model inside a fixed envelope and asked for the migration report to be
implemented in the existing build. This entry is the half that can be done without a credential,
a network call or a rupee: the schema that can record what a paid call costs, and the arithmetic
that answers "what is left this month". `policy.py` is unchanged, `BUDGET_INR` is still `0.0`, and
every `guard()` still refuses every paid host — so no call in this entry could spend anything.

- **Schema v6** (`lexbrief/storage/migrations.py`, `SCHEMA_VERSION = "6"`). Three additions —
  `schema_migrations`, `model_prices`, `budget_ledger` — and one rebuild: the seven tables that
  pinned `CHECK (cost_inr = 0)` (`verification_reports`, `provider_calls`, `agent_runs`,
  `publications`, `analytics_observations`, `analytics_reports`, `profile_proposals`) now carry
  `CHECK (cost_inr >= 0)`. The rebuild is driven from the live DDL in `sqlite_master`, not a second
  copy of each table, and it verifies the new constraint before and after the swap. Rows, indexes,
  triggers and the `AUTOINCREMENT` high-water mark are carried over; a negative cost is still
  refused.
- **The version record never moves backwards.** `migrate_v5()` used to stamp `schema_version = 5` on
  every connect; on a v6 database that would (briefly) claim an older version and make v6 rewrite its
  own record on every open — which `tests\test_providers.py` catches as a dry run changing the file.
  It now writes 5 only when the stored version is absent or older.
- **`lexbrief/budget.py`.** Prices come only from `model_prices` (USD per 1M read from the vendor's
  page on 2026-12-15, with the URL stored); an unpriced model raises instead of being charged at
  zero. Months are IST calendar months; cached tokens and the 50 % batch discount are billed at their
  own rates; `decide()` implements the envelope the owner set — warn ₹640, automation stop ₹800,
  owner reserve ₹200, wall ₹1,000 — and `record_usage()` writes the USD, the rate the owner was
  charged at, and the INR.

Verified on this install, 2026-12-15: a WAL-safe backup was taken first to
`data\backups\pre-v6-20261215T213224.db` (41,971,712 bytes, `integrity_check` ok, version 5). The
migration was rehearsed on a copy, then applied to `data\lexbrief.db`: version 5 → 6,
`schema_migrations` records `previous_version: 5`, the seven rebuilds and 3 seeded prices; the seven
tables still hold 4 / 85 / 89 / 0 / 0 / 0 / 0 rows, `sqlite_sequence` still reads 85 and 89, and
`integrity_check` is ok. `model_prices` holds claude-haiku-5.5 at $0.10/$0.50, gpt-6-luna at
$0.10/$0.50 and gemini-3.5-flash-lite at $0.30/$2.50.

The tests that pinned the old rule were rewritten rather than deleted (six sites across
`test_migrations_v5`, `test_analytics_store`, `test_analytics_reports`, `test_ai_gateway`,
`test_providers`, `test_distribute_store`): a metered amount is now storable, a negative one is not.
New: `tests\test_migrations_v6.py` (10 cases) and `tests\test_budget.py` (11 cases). Full suite:
**2,888 collected, all passing**, exit 0.

Not done, and deliberately so — these need the owner's decisions or credentials:
the cloud adapter behind `GatewayClient` (P5-01), policy v2 reading prices and the ledger (P5-02),
the prompt/stage changes and the config model registry (P5-03), the golden-set gate that picks
among the three shortlisted models (P5-04), and the cutover that removes Ollama from production
behind an archive tag.

## 2026-12-13 — lean mode pauses LexBrief's own work when RAM is tight; the laptop report measures before it acts

The owner asked for a way to disable non-essential functions that consume RAM on this laptop.
The answer is one persisted switch plus a report, not a scatter of disabled features:

- **Lean mode** lives in `<data_root>\lean.json` (`enabled`, `since`, `reason`; atomic write,
  `LEXBRIEF_LEAN=1/0` overrides). `scripts\resources.cmd lean on|off|status` toggles it.
  `scripts\work.py tick` — the hourly scheduled entry point — checks it first: with lean on it
  prints `LEAN paused — selector off since … (reason); nothing claimed` and exits 0, so the
  selector stands down without being unregistered. A manual `work.py claim` still works, so the
  pause is a default, not a lock.
- **The laptop report** (`resources status|apps|startup`) measures free RAM, resident models,
  top processes and Run-key startup items read-only. `resources close NAME --yes` can stop a
  running app but refuses every image outside a six-name browser allow-list; without `--yes` it
  only reports what it would close. It cannot stop Ollama, Python or anything else by name.

Measured on this install, 16:19 IST: lean off, 3,153 MB free, no model resident, `Qoder.exe`
16 processes / 2,358.2 MB, `msedge.exe` 11 processes / 867.9 MB — the largest consumers were
outside LexBrief, so the report says that instead of closing them. Lean on at
`2026-12-13T16:19:31+05:30` made a dry-run tick print the `LEAN paused` line; lean off made the
same dry run print `WOULD SELECT P02-01`. `close msedge` without `--yes` reported
"would close 11 process(es) of msedge.exe (857 MB)" and closed nothing. Mode was left off.
`tests\test_resources.py` — 8 cases, all passing. The desktop Cost and Resource Manager will
surface the same state and switch (backlog P06-07); the migration decisions section §7 records
this as the low-resource answer.

## 2026-12-13 — an hourly selector claims one migration task at a time (desktop migration)

The desktop specification asks for an automation that picks up specific work on an interval. It now
runs **inside LexBrief's own queue**, which is where the specification puts it (module 20, Automation
and Job Queue): a Windows task fires `scripts\work_tick.cmd` every hour, and `scripts\work.cmd tick`
claims the next selectable task from `docs\DESKTOP_MIGRATION_BACKLOG.md` into the existing `jobs`
table as kind `migration.claim` (`job_id mig_<TASK>`, priority 40). One claim at a time; a task whose
`depends:` are not all `[x]` cannot be claimed; a tick loads no model, opens no socket and edits no
code — it writes at most one jobs row, one `claimed:` line, one append-only log line and the TODO
reminder block. Finishing a task stays a deliberate action:
`scripts\work.cmd done P01-02 --note "<what was proved>"`.

Measured on this install: the task **LexBrief Work Selector** was registered unelevated for the
current interactive user (daily trigger, `PT1H` repetition, `IgnoreNew`, 10-minute limit) at 16:01 IST
and its manual instance returned **0**; the 16:02 scheduled fire also returned **0** while a claim was
open, which is the designed `BUSY` outcome. The full loop ran twice: P01-01 was claimed 10:29:44Z and
closed 10:30:21Z, then the scheduled instance claimed P01-02 at 10:31:19Z and it closed 10:34:01Z with
the 122-verb / 66-route / 105-module workspace inventory in `docs\DESKTOP_MIGRATION.md`, generated by
`.scratch\p01_02_inventory.py`, which exits non-zero if any item lacks a destination. The selector's
write rules — only the task block and the TODO block, atomic replace, CRLF preserved — are what
`tests	est_workqueue.py` (12 cases, **12 passed in 0.35 s**) asserts.

## 2026-12-13 — the smoke test runs twice, and the second time it runs on this install (#105)

Pass 1 has always proved what its fixtures describe, and on this machine the fixtures never disagree with
reality: a synthetic brief is short because the fixture is short, a synthetic media row points where the test
put it, and a folder no fixture ever created cannot be found missing. #105 gives `scripts\smoke_test.py` a
**second pass over a copy of the install that actually exists** — 73 checks on the synthetic tree, 41 on the
live one, **114/114 passed, exit code 0, 47 seconds** (10:49:10 → 10:49:58 local). Two rules make that safe,
and the run checks both instead of asserting them in prose: the live tree comes out byte-identical, and
nothing leaves the machine.

**The copy is this install, right down to its row counts.** sqlite's backup API against a read-only
connection — 37,765,120 bytes, `journal_mode=wal`, `quick_check=ok` — so no snapshot can land
mid-transaction; then the copy carries articles=2889, briefs=39, content_items=39, content_versions=41,
events=2607, evidence_claims=496, jobs=40, media_assets=5, providers=16, publications=0, runs=147,
seo_records=36. Every `media_assets.path` is re-rooted into the sandbox (5 of 5, and the pass asserts none
was left behind) so a card the panel serves is served from the copy; every `LEXBRIEF_*` root — data, db, raw,
reports, logs, exports, social, media, backups, admin credentials — is redirected, with
`LEXBRIEF_DEPLOY_MODE=none`. What pass 2 then does is what pass 1 could only describe: 19 screens rendered
over live data (slowest `/distribute` at 0.12 s), six owner rewrites landing on six real pieces so the
minimum-n gate actually opens (`body_words [300, 450] → [120, 228]`, then reversed back), the master pause
holding all five channels *while packages still build* (10 → 20 files under the sandbox social root), the
SEO sweep over the 39 records the sandbox has stored by then (the live 36 plus 3 its own build added),
`ensure`/`drill` and then deliberate damage — `seo_records` 39 → 36 — and a restore that brings it back to 39
with a **fresh** panel boot answering 200 on `/studio/seo` over the restored file.

**The live tree came out identical, and the one exception is named in the transcript rather than hidden.**
`data\lexbrief.db` md5 `2029a6cac72e1ee8…` on both sides, 330 files measured in 0.9 s, and the guard's own
detail line reading `changed=none removed=none`, 3.95 GB free before and 3.96 after. One file does differ and
the guard says why:
`data\lexbrief.db-shm` is sqlite's write-ahead-log *index*, which opening a database rewrites even through a
read-only connection, and the `.db` itself is proven identical by the hashes. A `-wal` difference is not
exempt — that would mean a transaction was written or checkpointed mid-pass, which is the exact race the
guard exists to catch.

**Harsher residue assertions caught a real leak: reject does not remove the LinkedIn deck.** Pass 1 now walks
both trees after the reject and asks two questions — does any *file* still carry the rejected brief's id, and
does any `.md`/`.xml`/`.json`/`.txt` under `exports` or `social` still *name* it. On its second run the pass
failed both, by one file: `[FAIL] no orphan files for B — 1 orphan(s)` and
`['linkedin\\brf_d999c5aa0487\\slides.json']` (`.scratch\smoke-105-attempt2.txt`). The reason is that
`approve`'s distribution hook builds `social\linkedin\<brief>\deck` while `publishing._remove_social_files`
only knew the flat post files. The green run reads `0 orphan(s)` and `[]` because the folder is now removed
too — fixed in `lexbrief\publishing.py` and covered by
`tests\test_publishing.py::test_reject_removes_the_linkedin_deck_the_phase_six_builder_wrote`, which asserts
the deck goes *and* that a different brief's deck survives. Writing that test moved a second assertion, and
moved it correctly: the publish CLI's reject case now reports `2 file(s) removed`, because the deck folder is
now something reject removes. Nothing on this install was orphaned by the gap: `data\social` holds only
`instagram` and `youtube`, and the 39 stored briefs are 37 `pending` and 2 `published` — no rejected brief ever
had a deck to lose. The leak was reachable, not reached.

**Two more findings belonged to the harness, and both are worth more than the check they were written for.**
First: cleaning up after a pass needs every sqlite connection closed, and that includes the long-lived job
connection `create_app` holds — so the panel check that ran *after* the restore raised
`ProgrammingError: Cannot operate on a closed database`. The fix was not to dodge the close but to boot a
fresh app over the restored file, which is the stronger claim anyway. Second: **Windows lets a handle owned
outside the process hold an empty directory.** The sandbox's files go; its directory skeleton refuses
`rmdir` with winerror 5 for minutes; `icacls` shows plain owner-full-control, so it is a handle and not a
permission. The pass therefore asserts the claim it can prove — *no file of the live database survives* —
closes connections and file handles, retries to ~20 s, sweeps the skeleton bottom-up, and sweeps any stale
sandbox at the start of the next pass 2 (this run: 0 predecessor files, 1 skeleton still held, 0 files found).

**The tripwires had to admit exactly one thing, and it is scoped.** `urlopen`, both `http.client` classes,
`subprocess.Popen`, both model seams and `os.startfile` are replaced by counters that raise and record
(`tripwire calls=none`, measured after the read-only browsing, after the distribution run and at the end).
Two commands pass: `whoami` and `icacls`, each with every path token checked to sit inside the sandbox and
each refused invocation recorded — because when the temp sandbox first refused to delete, the only question
that mattered was whether the ACL was wrong or a foreign handle held the directory, and a pass that cannot
ask cannot answer. The first version banned all processes and could not diagnose its own cleanup.

**The suite's summary line is back, and its own number came with it** — `2838 passed, 4 skipped in 923.03s (0:15:23)`,
exit code 0 — 10:57:24 → 11:12:49 local, on a box the idle waiter certified at 3.95 GB free
with no `llama-server` and no `running` pass, 10 minutes clear of the 11:22:49 fire. The command is the
documented one with the double-`-q` removed (`-o addopts=` clears `pytest.ini`'s `addopts = -q`), which is
what #130's run was missing. **2,842 on the tree**, one more than 2,841: the deck test above. The 4 skips
are `tests\test_distribute_carousel.py`'s independent-reader cross-checks (1063, 1077, 1101, 1129 — *no
independent PDF reader installed*), and they are the runner's environment rather than the deck's: with
`PATH` reduced to `C:\WINDOWS\system32;C:\WINDOWS` that file reports `89 passed, 4 skipped`, and with
`pdftotext` resolvable it reports `93 passed` in 28.61 s. The run also corrects a number this file would
gladly have gotten wrong: reading the rate off the first eight minutes gives 0.4 tests/s and a two-hour
suite, because the `test_admin_*` files cost ~2.4 s each while the middle of the run does ~10/s — 196
results in the first 8 minutes, 1,739 by minute 12. An early rate predicts nothing; the only honest figure
is the one the framework prints at the end.

**Still owed, unchanged by this task:** the owner's `w32time` step, `C:\LexBrief\data`'s inherited `Authenticated Users:(I)(M)`, 2,382 of 2,417 events never briefed, scheduled runs recording `partial` with no
reason line, and the live Instagram pack `brf_2d98b705f17c / 20261108T125616Z` still `image_failed` pending
an explicit **Regenerate images** press. Housekeeping the pass counted rather than cleaned: `%TEMP%` holds 15
stale `lexbrief-smoke-*` trees — 15 files between them, 6.4 MB, each one a pass-1 synthetic `smoke.db`, so no
live data — plus a `-bis` and a `-drill` leftover and two `lexbrief-livecopy-*` skeletons holding **0 files**
across 24 empty directories each (the deletion finding above, visible from outside); `.scratch` is 1.79 GB.

Docs: RUNBOOK §1 (the suite command that keeps its own summary), §5.6 (the authoritative run, and why its
early rate lies), §5.8 (the two passes, the `-shm` exception, the sandbox-scoped commands, the deletion
semantics), §5.11 (the seam count 73 → 114), `docs\smoke-test-output.txt` (the 114-check verbatim
transcript), `docs\smoke-test-report.txt` (a 2026-12-13 addendum), README's `smoke_test.py` row,
`TODO.md`, `docs\IMPLEMENTATION_PLAN.md` Phase 3 acceptance and Phase 8 status. The command-hint guard was
re-read after every word above: **0 failures over 425 commands** — the same 425 #130 recorded, because this
entry names no new `scripts\*.cmd` verb. That closes **#105**, and
with it Phase 8; what remains is **#70**.

## 2026-12-13 — the panel is measured as one surface, and every route on it answers for itself (#130, #69g)

#69 was six sub-tasks of making controls work and one of proving the whole page at once. #69g is the proving.
It did three things: it read `lexbrief\admin\panel.py` as a route table rather than a task list and tested what
had no test, it pressed the entire panel once against a copy of the live database, and it re-ran the whole
suite on an idle box so the authoritative number stops being four tasks old.

**The reading found nine routes that no test ever reached, and six verbs that logged nobody.**
`.scratch\audit_panel_routes.py` parses the `@app.get`, `@app.post` and `@app.route` decorators — **66** of them
(43 post, 21 get, 2 `route`), which Flask serves as **68** method/path rules because `/login` and `/healthz`
each answer GET and POST — and asks three questions per registration: is the path a *string literal* in
`tests\` (read with `ast`, so a route in a comment is not coverage), does the view attribute itself, and is its
last path segment named in the RUNBOOK. Nine routes had no literal: the dashboard's backup button, four
Instagram pack controls, both generate buttons, YouTube's download, YouTube's delete. Six of the nine write a
file, a folder or a `jobs` row, and every one of them was older than #69's sixteen presses — each had arrived
with a module test that called the same function directly, so the behaviour was covered and the route was not.
All nine are pressed by name now, which is what makes the columns mean something: a tokenless press spends
nothing, an empty form queues nothing, a generate press returns while its work is still running, and a refusal
leaves the stored choice alone.

**Four routes reach Explorer, and three of them logged nothing at all.** `open_folder()` is the helper behind
`instagram_open`, `youtube_open`, `studio_media_open` and `distribute`'s folder button. Before this task only
the studio caller wrote a record, and it wrote it *before looking* — so a pack somebody had cleaned up was
recorded as a window that appeared, while the other three left no trace of a press that opened a real folder.
The audit line moved into the helper, where the truth is: `opened`, `open-refused`, `open-failed`, with the
resolved path in `detail` and the caller's own identifiers beside it. Writing the test for it surfaced a latent
bug worth more than the coverage — `distribute.packages.contents()` answers an **empty** folder string for a
brief that never had an Instagram or YouTube pack, and `Path("").resolve()` is `C:\LexBrief` on this install, so
that press opened the source tree in Explorer and logged it as a package folder. The route now refuses before
the helper sees the value, quoting the module's own sentence: *"no Instagram pack exists for this brief, so
there is no card folder to measure."*

**The audit script was the second thing that needed testing.** It can only be trusted in the directions it has
been shown to fail, and it had been shown only one: a deliberate ghost-route control proves the matcher can say
*no* (3 routes that were never registered match 0 literals). The first run of the new Explorer cases produced
four **NO ACTOR** verdicts on routes that do log, because `block_at()` measured indentation from the line after
`def` and so truncated a multi-line signature — an extractor that reads empty bodies accuses everything it
reads. The fix came with the opposite control, now counted in the script's exit status. The final reading, re-run
after every word of this entry was written, is in `.scratch\panel-routes-130.txt`:

```
self-test: 3 routes that do not exist, 0 wrongly matched
self-test: extractor read 4221 chars of a delegating view and found its audit call
registrations read from panel.py : 66      not exercised in tests/          : 0
POST view bodies read            : 44      POST views naming no actor       : 0
RESULT: 0 failure(s)
```

**Two of the new assertions were wrong, and each one taught a different thing.** `test_admin_panel.py` asserted
that the job detail page prints `job.id`; it does not — `job.html` names a job by its title, and the id lives in
the URL alone, which the template reading confirmed before the assertion was rewritten rather than relaxed. The
distribution case asserted that the website package job leaves a folder behind; it does not, because
`BUILDERS` is `("linkedin", "instagram")` and the website channel's "package" is a ledger row over the export
tree that *approve* writes. The test now says so — `folder.is_dir() is False` right after a job that reports
`ok` — and creates the tree by hand to reach the `opened` branch. The whole group is
`tests\test_admin_panel.py` 42, `test_admin_distribute.py` 27 (26 → 27), `test_admin_studio.py` 82 unchanged in
count with two new branches inside the media-folder case, plus the two files whose modules those presses call:
**211 result characters over those five files, 0 `F`, 0 `E`, 0 `s`**, 03:17:35Z → 03:23:52Z.

**The live sweep was consolidated, and two of its own checks had to be rewritten.** `.scratch\verify_panel_69g.py`
copies the real `data\lexbrief.db` (37,519,360 bytes, `00e389c4f887e3c1…`) with its media and packs into a
sandbox, points every `LEXBRIEF_*` variable at it, and answers three questions on live data shapes: 19 screens
rendered 200 with no row changed in any of 31 tables and no backup copy appearing; all 44 POST routes outside
the login form refuse an anonymous visitor with 302 and a tokenless session with 400, every one the same way,
and none of the 88 presses wrote a row; 208 rendered forms all name a registered route. `RESULT: 0 failure(s)`
over 17 checks, elapsed 4.6 s, live database and WAL byte-identical after, 4 media and 10 pack files unchanged,
live `actions.jsonl` 2,070 → 2,070 bytes, sandbox removed with no residue. The two checks that failed first were
both the script's own errors, not the panel's: it compared every `<form>` on a page against every `name="csrf"`
on that page — so it blamed the panel for `/distribute`'s two **GET** filter boxes, which need no token because
`guard()` only refuses POSTs — and it demanded that the refused presses leave *no* audit line, which is
impossible, because signing in is itself an audited act and the 164 bytes it found were one `login` record
written before the first press. Forms are now read one block at a time (206 POST forms, 206 token fields) and
the log claim is the narrower true one (164 → 164 bytes over 44 presses).

**The suite number is 2841, from three readings that agree, and the run also found a documentation bug.** The
box was certified idle at 03:08:10Z (4,326 MB free, no `llama-server`, no `running` pass) and the run started
03:26:30Z and finished 03:40:24Z — 12½ minutes clear of the 03:52:52Z pass. Its log holds 2,841 result
characters with 0 `F`, 0 `E` and 0 `s`, exit code 0, and `--collect-only -q` sums to 2,841 across 89 files, so
**2743 → 2841 (+98)**. What it does not hold is pytest's own `N passed in Xs` line, because
`pytest.ini` sets `addopts = -q` and the RUNBOOK's documented command added a second one: `-qq` prints the dots
and swallows the summary. §1's quick-reference row and §5.6 now tell you to type no `-q`, and the elapsed
figure for this run comes from the shell's clock rather than the framework's. The command-hint guard reports
**0 failures over 425 commands**, re-read after every document in this entry was written (420 before the task's
prose).

**Still owed, still open, and one that closed itself.** `data\admin`'s parent folder is still
`Authenticated Users:(I)(M)` by the owner's decision, the owner's half of the clock problem (`w32time` stopped)
is untouched, 2,382 of 2,417 events have never been briefed, and the live Instagram pack
`brf_2d98b705f17c / 20261108T125616Z` is still `image_failed` pending an explicit **Regenerate images** press.
What did close is #123's production observation: `data\logs\ai.log` now carries two `model released for RAM`
lines from the 01:52:53Z pass — `202.0 -> 5296.0 MB free` at 02:32:12Z and `217.2 -> 5163.3 MB` at 02:55:02Z,
`waited 0.0 s` both times — each followed by the `brief ok` line for the event it unblocked, one of those events
having been `skipped low RAM` twice the previous evening. RUNBOOK §6 records both lines.

Docs: RUNBOOK §1.1 (the suite command, with the flag that swallows its own summary), §5.2 (the two new
paragraphs on route coverage and the four Explorer routes, plus the #69g measured block), §5.7 (the social audit
verbs), §5.6 (the authoritative run figure) and §6 (the production release lines); `docs\IMPLEMENTATION_PLAN.md`
Phase 8 status. That closes #69. What remains of Phase 8 is #105, and then #70.

## 2026-12-13 — the recovery card stops handing out two commands and starts pressing them (#129, #69f)

`Can this be restored?` could tell you that the newest copy was twelve hours behind the live file and that the
restore path had never been walked, and then point at `scripts\restore.cmd drill` and `scripts\restore.cmd ensure
--apply`. #69f puts
the two buttons on the card — `POST /restore/drill` and `POST /restore/ensure`, on the morning screen and on
`/studio`'s `Backups` card, which is the same reader rendered twice — so the check that takes four seconds to type
is available on the day a disk fails and a console is the thing you do not have.

**Neither press takes a verified backup, and that inverts #69e's rule rather than breaking it.** There the page
made itself as expensive as the command because the command already refused the cheap things first; here the
command costs nothing, so the press costs nothing: `restore.rehearse` writes exactly one file —
`data\backups\last_drill.txt`, the record the card reads back — so a copy taken before it would protect nothing,
and `backup_if_stale(apply=True)` *is* the copy, so a backup before that would spend two of fourteen rotation
slots to make one file. Both presses are the module calls with the verbs' own defaults: no `--from`, no
`--max-age-hours`, no path from a form field, which is also why a made-up `source` in the POST is inert — the panel
never composes a path out of a request.

**Neither is queued, which is the plan that measurement overrode.** The task said *job-queued* for the drill; the
verb turned out to take **0.87 s** against this install's real 35 MB database (0.94 s on the copy, 1.16 s with a
296,672-byte `-wal` still beside the live file, which is the state a copy is made from), and an `ensure` that finds
a copy due **0.38 s**, one that finds nothing due **0.00 s**. A video encode outlasts a request; these finish
before their own redirect would be fetched, and a `jobs` row for a press that wrote no row would record nothing. So
both answer with a flash and a redirect back to the screen the button was on — and where that is comes from
`RESTORE_PAGES = {"dashboard", "studio"}`, not from the `page` value the form posted, because `flash_url` accepts
any endpoint and an unknown word has to land on the morning screen rather than wherever a hand in a form field
typed. `restore --from <copy> --apply` and `snapshot --to <folder> --apply` stay at a console: one replaces the
live database, the other writes the only copy of this machine's authenticator secret somewhere else.

**The card grew a third reading, and the fix was in what it printed.** `a copy is due` is `backup_if_stale` as a
dry run — the identical call the `ensure` press makes with `apply` left off, which reads a folder and a volume and
writes nothing — so the verdict above the button and the decision inside it cannot disagree about what
`STALE_AFTER_HOURS = 20` means, and the allowance is printed as the module's number rather than a panel default.
Under `last drill` the card now shows the record's own `it read`, `copy vs live` and `it refused` lines. Those
three arrived with a helper, `_drill_field`, because of a defect this task found rather than made:
`restore._drill_lines` writes the literal `none` into `missing_tables` and `refusals` for a clean run, both
templates guarded on the value being truthy, and so **every healthy drill on this install had been printing
"The drill's own copy was missing tables this build later added: none"** on both screens since #120 put the card
there. The word for nothing is now the absence of a line. Two other guards went in the same pass, both the same
class of bug: the paragraph explaining the buttons printed on `/studio` even when the folder could not be read and
there were no buttons, and the morning screen's version of it — so both are now inside `if restore_card.available`
/ `if backup.available`, and the unreadable branch says *run `status`, and press nothing until that reads*.

**The hub's wiring finished with #69a's two pages.** `/studio` now links `/providers` and `/policy` beside the six
studio screens, and `STUDIO_PAGES` in the test file grew from six entries to eight, which puts the session
redirect, the empty-database render, the every-table read-only sweep, the inline-style check and the command-hint
guard on those two pages as well — all five pass unchanged, which is the point: #124 wrote them to the same rules
and #69f is the test that says so.

**Tests.** `tests\test_admin_studio.py` is **82 passing** (76 → 82), and with the two files whose modules these
presses call — `tests\test_admin_providers.py`, `tests\test_restore.py` — **142 passed in 225.91 s** on an idle box
(3,749 MB free, no `llama-server`), sequenced to finish at 01:40:18Z, clear of the 01:52:52Z scheduled pass. The
six new cases cover: the due verdict printing on both screens and flipping from `due now` to `not yet` when a copy
exists; a drill press leaving every table counted identical, spending no rotation slot, rewriting the record, and
ignoring a smuggled `source`; a drill against an empty folder refusing at `warn` with the module's own reason,
writing no record, and leaving `never drilled` standing; a clean record printing no caveat and no refusal line while
a record that names a missing table and a refusal prints both; an `ensure` taking one copy when the folder holds
none — with `last_backup.txt` naming `panel editor` — and writing nothing when the newest copy is seconds old; and
four `page` values resolving through the allowlist, `https://example.com/` among them. The two existing guard
sweeps gained the new routes, so a tokenless POST is still `400`, a GET on a POST-only route `405`, and a press
with no session a redirect to `/login`. The command-hint guard reports **0 failures over 420 commands** (415 before
this task's prose); the tree collects **2830** against **2824** at #128's close.

**Verified live, on a copy.** `.scratch\verify_studio_restore_presses.py` → `.scratch\verify_studio_restore_presses.txt`,
`ALL CHECKS PASSED`: the real `data\lexbrief.db` copied with its 296,672-byte WAL into a sandbox, every
`LEXBRIEF_*` variable pointed at it, then four drills and two ensures pressed through the panel's own test client.
The copy carried 2,589 events, 35 briefs, 145 runs, 36 pieces, 496 claims, and the drill answered with them —
`tables: 31`, `quick_check: ok`, `app_reads: pending events=2553, pending publications=29`, and the screen printed
exactly those numbers because the record holds them. `jobs` stayed at the 40 rows the copied database already
held, the folder kept its one copy, the four `page` values landed where the allowlist says, and the audit trail
carries all four statuses: `drill`, `drill-refused`, `ensure`, `ensure-none-due`. Live `8bd4e76ea51a4977…` after,
identical, WAL hash unchanged. The script also had to learn a cleanup lesson: `create_app` starts the panel's job
worker, that thread keeps its own connection, and an `rmtree` at interpreter exit therefore left a full copy of the
live database in `.scratch` — so the run now closes every reachable `sqlite3.Connection` before it deletes, and
says `RESIDUE` instead of staying quiet if anything survives.

Docs: RUNBOOK §1.1 quick-reference (three rows now naming their buttons), §5.2.1 (two press rows, the #69f
parity-and-timing paragraph, the rewritten restore-card paragraph, the measured block, the hub-link sentence), and
§5.16 (the paragraph naming which verbs are presses and which two must stay typed). What remains of #69 is #130:
the idle-box full-suite re-run that replaces **2743** with an authoritative number, and the closing docs pass.
That re-run landed the same day as **#130** — **2841** — and its docs pass is the entry above.

## 2026-12-13 — the profile-diff queue gets its three answers on the page, and they cost exactly what the console costs (#128, #69e)

`/studio/analytics` could show you the learner's whole ledger and then do nothing about it: the diff list, the
band it proposed and the sentence explaining why the sample was thin were all on screen, and *approve*, *reject*
and *reverse* were still three lines to type. #69e makes those three cells press — `POST /studio/analytics/approve`,
`…/reject`, `…/reverse`, each one call to `learning.decide_many` with a single id, so the page reads the same
`results` / `failed` / `stopped_early` shape the CLI prints and a refusal arrives as the module's sentence rather
than a paraphrase of one. The actor is the signed-in admin's name, never a flag, which means the wall a machine
would hit is the *same* wall: `require_human` is the first line of the route.

**These are the only studio presses identical to their console, and that is deliberate.** The earlier pages are
cheaper than their commands in one stated place — a press naming a row that does not exist is refused before the
copy, because a nonexistent row cannot write anything. Here the command already refuses the two things it can
refuse cheaply (`--actor learning-agent`, a diff id the ledger has never seen) *before* it copies, so the page
refuses them there too and then spends what the command spends: ledger read, verified copy, `decide_many`, audit
line. Which means a press the module itself turns away — answering a decided diff, reversing one a later approval
overtook — costs a copy and writes nothing, exactly as it would in a terminal. A page that quietly refunded those
slots would make the two surfaces disagree about what a decision costs. One diff per press is a rule rather than
a shortcut: `approve --all` has no button here for the same reason `seo.cmd build --write` stayed a sweep, and
`reverse --all` is refused by the command outright because putting every field back at once is a profile reset.

**Measured on a copy of the live database** (`.scratch\verify_studio_analytics_presses.py` →
`.scratch\analytics-presses-128-verify.txt`, `RESULT: 0 failure(s)`). The live ledger is honestly empty, and the
run prints that rather than inventing a subject: **37 stored versions, every one `author='agent'`, 0 diffs, 0
profile rows, 0 memory rows**, so `propose` has nothing to learn from and the queue the presses answer had to be
filed first — by writing owner versions on the copy through the same `ContentStore.add_version(author="owner")`
a person's edit in the review queue goes through, reusing each piece's own stored words. Two live drafting briefs,
one rewrite each, a second pass over both later, and the gate demonstrated from both sides:

```
live db: [('agent', 37)] version(s) by author, 0 profile diff(s), 0 profile row(s), 0 memory row(s)
   ok  an empty queue offers no button the module would refuse
propose at the default gate (minimum_n=5): 0 diff(s) filed, 9 held
   why: … every field is measurable in fewer than 5 owner rewrite(s) in this window, or only within one piece …
propose --minimum-n 1 --apply: 8 diff(s) filed in bat_live, 1 held
approve -> prp_c82e75e89903561e: approve by editor — headline length is now 6-9 words in the house profile
   (it was 4-16 words)   the copy went before the write and is named: lexbrief-20261213T010429417030Z.db
   ok  the live voice moved to the diff's band -- [4, 16] -> [6, 9]   ok  no other field of the voice moved
reject -> prp_dbccedc779c1e33b: … the diff's status is the only write
   ok  a rejection left the live voice exactly where it was   ok  no profile row came from a rejection
reverse -> prp_c82e75e89903561e: … went back from 6-9 words to 4-16 words, read off this row's own ``from_value``
second answer -> approve refused — … is already reversed, so it cannot be approved again — run propose again
   ok  the refusal wrote nothing -- {}   ok  and it still spent the copy the command would have spent
a second batch filed 7 diff(s) in bat_second
   ok  the second diff starts where the first approval left the profile -- [143, 251] -> [134, 242]
   ok  the older approval names the decision that overtook it, and offers no reverse button for it
   ok  the module's own refusal: reverse refused — body_words was approved again after this diff (prp_0799…)
   ok  'learning-agent' refused by the learner, not the page: … needs the owner's name …
   ok  an unsigned press cost no copy, no lookup and no row -- {}   ok  the diff it aimed at is still waiting
rows the whole run wrote to the copy: {'content_versions': 4, 'content_states': 4, 'editorial_feedback': 4,
   'editorial_profiles': 1, 'profile_proposals': 15}
   ok  the two tables this page owns are the only ones that grew -- diffs 15, profiles 1
distinct verified backups the run took: 7, rotation holding 7
live db sha256 unchanged: True   (8bd4e76ea51a4977…)   wal: 296672 B -> 296672 B, mtime moved=False
RESULT: 0 failure(s)
```

Seven copies for the seven presses that reached the module and none for the nine the guard turned away before a
route ran; `analytics.cmd`'s own gate is what the empty card still reports, and `check_contract()` passed on the
data the run filed. Two page loads — bare and `?proposal=prp_never_written` — changed no row in any of 31 tables,
`urlopen` was replaced by a recorder that raises and never fired, and `provider_calls` never moved: approving a
band changes the *prompt of the next brief*, and spends no call on this one.

**No engine or panel defect came out of pressing this one; what the presses found were three wrong assumptions in
the checking itself**, which is the useful kind of nothing. `_diff_cell` sliced the text *after* its anchor and so
returned the following row — every assertion about a card was reading its neighbour. `profiles.voice()` merges
`defaults()`, which carries the derived `acceptable_words`, so `set(voice()) == set(profiles.FIELDS)` is false by
design and the assertion became a subset test plus an explicit derived-field check. And `auth.create_admin` holds
one credential file: signing in as `learning-agent` to prove the machine refusal had taken `editor` off disk, so
the refusal moved to the end of the run and the human presses came first. A fourth was worth changing in the
script rather than the code — `data\lexbrief.db-wal` is 296,672 bytes between passes here, not 0, so the run now
measures the WAL before and after instead of demanding it be empty, because a last read-only connection out can
checkpoint a live log without changing a row.

**Tests.** `tests\test_admin_studio.py` is **76 passing** (65 → 76), and with the two suites whose module the
presses call it is **216 passed in 189.04 s** (`test_analytics_cli.py`, `test_content_feedback.py`). The eleven
new cases cover the card counting the ledger the query reads rather than a window of its own, a filled ledger
read back without writing a row, the approve press making one field live and nothing else, the reject writing a
status only, the reverse restoring `from_value`, `applied_since` suppressing the button on a superseded approval,
the blank and made-up ids refused before any backup with no `backup` key in their audit lines, the machine name
refused by the learner with the live voice untouched, the memory row marked only when nothing else cites it, and
the empty queue offering no button. The
command-hint guard reports **0 failures over 415 commands** (up from 408 at #127); the tree collects **2824**.
Docs: RUNBOOK §5.2.1 (the page row, three press rows, the parity paragraph, the measured block), §5.15 (the
*only a person decides a diff* rule now naming its panel half, the re-measured live numbers, and the closing
sentence about which verbs are buttons).

## 2026-12-13 — the video page gets its three buttons, the run goes through the job queue, and a shut route is refused before a job exists (#127, #69d)

`/studio/video` was the one studio page that printed a *Next* column and then told you to go type the command it
named: a project could not be opened, a board could not be cut, a stage could not be run from the panel. #69d
makes those three cells press, against the engine's own entry points and no others — `POST /studio/video/open` is
`video_studio.open_project(apply=True)`, `POST /studio/video/storyboard` is `video_studio.storyboard_stage`, and
`POST /studio/video/run` queues a job whose `work()` calls `video_studio.run(..., apply=True)` with the machine's
measured capabilities handed in, so no stage probes a second time behind the panel's back. The *Next* column is
now literally that: `video_studio._next_action` names a stage, and the template renders a form for that stage
under the same sentence, with the console command still printed beside it.

**The honest refusal is the point of the task, and it happens before the queue.** A run press asks
`plan_run` first — the same function the page's tool block reads — and every stage that answers `can: False`
stops the press with *the probe's own sentence and its own install hint*: `not queued, because this machine cannot
finish the job. Nothing was spent: no job, no backup, no frame drawn, no process started.` A job that starts and
stops itself is an owner watching a spinner to learn their laptop has no FFmpeg, so nothing is created to be
stopped. On this machine, which has no FFmpeg, no Piper and no whisper.cpp, that is the normal answer:
`run assemble` before any frame exists refuses with *none of the board's 10 scene(s) has a drawn frame, so there
is nothing to encode*, and the identical press after the frames job lands refuses with the probe's own
*ffmpeg is not on PATH on this machine*. Two refusals, two different true reasons, neither of them written by the
panel. What `plan_run` *cannot* decide — the memory floor, a frame that fails to draw — stays the run's own answer
and arrives on `/jobs/<id>`, which is also why run is the only studio press that redirects there: an encode can
outlast the request, and a route that waited for it would look like a hung panel.

**Unlike the SEO and media pages, this page does not hide buttons the module would refuse** — with one exception
that is the module's own reading rather than a panel rule. A shut route is a state with a reason, so the page
shows the run press and lets the press say no in the tool's words. What it does filter is the *stage*: a project
whose next step is reviewing the film, or nothing pending, keeps its sentence as text and grows no form at all.
`video_projects` is written by `open_project` alone, and the id is derived from `(item, shape)`, so a re-press
cannot start a second film: measured, `vid_cb92fe4e679b132f` twice, still one row.

**Two defects came out of pressing rather than reading.** `video_studio.get_project` answers a project nobody
filed with an empty mapping, never `None` — the CLI tests it with `if not project:`, and the panel tested
`is None`. A storyboard press naming a made-up id therefore fell through to the stage and spent a *verified
backup* before failing, and a run press answered `require_project`'s sentence instead of the route's own; both
routes now make the module's test. Second, a refusal that quotes two shut stages with their reasons and hints is
longer than `FLASH_MESSAGE_LIMIT` (400), and a cut landing mid-sentence loses the refusal: the message now leads
with the panel's two claims, puts the probe's reason next, and drops the install hints whole rather than
truncating them, because the tool block above already prints each hint in full on the same page.

**Measured on a copy of the live database** (`.scratch\verify_studio_video_presses.py` →
`.scratch\video-presses-127-verify.txt`, `RESULT: 0 failure(s)`). The subject is `itm_f79dfdcebf1f` — the §5.13
piece, the longest stored article the ledger holds, already measured at a ten-scene `explainer-90s` cut — and the
copy started from `video_projects=0 video_scenes=0`, so every video row below is this run's:

```
probe: routes [captions, draw, storyboard] open / [assemble, narrate, transcribe] shut; can_render=False encoder=none
open itm_f79dfdcebf1f (explainer-90s): 302 -> vid_cb92fe4e679b132f: project created — Landscape explainer (16:9), 90s target
   one verified backup first, then the INSERT: lexbrief-20261213T002357627780Z.db
open again: project existing — the same id, still 1 rows, and it spent a copy anyway (open_project has no unchanged branch)
open landscape-4k: 302 -> The engine refused to open a project for itm_f79dfdcebf1f: unknown video format 'landscape-4k'; …
storyboard: 302 -> 10 scene(s) totalling 67.8s are stored … Backup first: lexbrief-20261213T002358565019Z.db
   10 rows, positions 1..10, kinds [closing, context, hook, outro, point, quote]; provider_calls stays 54
run assemble (before frames): not queued … assemble — none of the board's 10 scene(s) has a drawn frame
   no job, no copy, no row, no file: the refusal is the whole response
run frames: 302 -> /jobs/veJIzRLM2rOT   job ok in 13.0 s   durable row ('veJIzRLM2rOT', 'video-run', 'ok')
   the copy belongs to the job, not the click: lexbrief-20261213T002359045955Z.db (35.8 MiB)
   10/10 scenes carry an asset; 10 new media rows, all PNGs inside the sandbox media root, 29-64 KiB each
run assemble (every frame drawn): not queued … assemble — ffmpeg is not on PATH on this machine.   no output_path
run preview: job ok in 0.4 s -> .scratch\video_presses_sandbox\reports\video\vid_cb92fe4e679b132f\preview.html (13120 B, 10 frames)
module says next_stage=assemble / scenes 10 drawn 10 / status framed / the page offers [('/studio/video/run', 'assemble')]
rows the whole run wrote to the copy: {'media_assets': 10, 'video_projects': 1, 'video_scenes': 10, 'jobs': 2}
nine refused requests spent no backup slot and wrote no row: guard() answers before the route runs
itm_f79dfdcebf1f is still drafting: this engine reads the article and never edits it
distinct verified backups the run took: 6, rotation holding 6 of 14
live db sha256 unchanged: True   (8bd4e76ea51a4977…)   live media files unchanged: True (4 files)
```

Three GETs — bare, filtered, unknown-item — changed no row in any of 31 tables (62/35/33 ms, ~11 KiB each);
the three existence refusals spent no copy; the whole run wrote to four tables and nothing else; `urlopen` was
replaced by a recorder that raises and was never called; `provider_calls` stayed at 54, because the storyboard is
arithmetic on words the pipeline already stored and the frames go through headless Chromium. This is the first
studio verification that could write image files, so the live `data\media` folder is checked by listing before and
after as well as the database by SHA256 — 4 files, same sizes, and the copy's five `media_assets.path` values were
rewritten into the sandbox first because the column is absolute. Audit tail:
`login, project-created, project-existing, open-refused, storyboarded, run-refused, run, run-refused, run` —
every one with the signed-in name as actor.

**Tests.** `tests/test_admin_studio.py` is **65 passing in 137.96 s**, nine of them this task's (56 → 65):
from `test_the_open_press_files_the_row_the_command_would_write` through
`test_a_run_press_for_a_project_that_was_never_opened_answers_a_flash_not_a_job`, covering the derived id, the
module's refusal sentence, the blocked board keeping its copy, the Next column as a button, the plan-refusal
spending nothing (asserted against `plan_run`'s own `reason`, so the panel cannot invent a stage-to-route table),
and the queued job's own rows and report page. `tests/test_video_studio.py` is **104 passing in 3.78 s**
unchanged — the engine needed no edit for this, which is the point. The command-hint guard
(`.scratch\check_command_hints.py`) reports **0 failures over 408 commands**, up from 402 at #126. Docs: RUNBOOK
§5.2.1 (page table, three new press rows, the queued-backup reasoning, the measured block and both fixes) and
§5.13's new paragraph naming which of its verbs are buttons now.

## 2026-12-12 — the SEO and media pages get their five buttons, and a re-check learns to repair the card it drew (#126, #69c)

`/studio/seo` and `/studio/media` were the two pages where the table was a screen and the decision was still a
console verb: scores you could read but not rebuild, an item you could not walk to `seo_ready`, a library whose
rights rows were printed in a to-do list with nothing to tick, a card you could not choose without typing an
`ast_…` string at a prompt. #69c puts the five verbs on the pages, and calls the modules rather than
re-implementing them: `POST /studio/seo/build` is `seo_studio.build_for_item` + `store`, `POST /studio/seo/ready`
is `mark_ready` with the typed reason and `g.session.admin_id` as the actor, `POST /studio/media/select` is
`library.select_asset`, `POST /studio/media/licence` is `library.mark_reviewed` (the same route for
`--unmark`), and `POST /studio/media/verify` is `library.verify(repair=True)` — the re-check the media page's own
comment had already named.

**The write rules are the CLI's, and the panel is allowed to be cheaper in exactly one place.** `seo.cmd build`,
`creative.cmd select`, `creative.cmd review` and `creative.cmd verify --repair` each take a verified backup before
they know the outcome, so the buttons do too: an unchanged build on a record the builder reproduces byte for byte
still spent a copy, and a selection the library refused still copied first. The one deliberate difference is that
a press naming an item or asset that does not exist is answered *before* the copy, because a nonexistent row
cannot write anything and spending one of fourteen backup slots on it would be the panel inventing a cost. That
is measured both ways: `No content item itm_never_written — no record was built.` wrote no row and spent no
slot, while `ast_6d24b793562e2323 is unavailable, not ready: ProviderDeferred. Fix the asset or choose another
one.` wrote no row and did spend one.

**Two controls are gated on what the module would answer, not on a panel rule.** `/studio/seo` prints *mark SEO
ready* only while `lifecycle.route(state, 'seo_ready')` returns a path; a published piece gets the note that
quotes the `None` and keeps its build press, and a piece already at `seo_ready` gets neither. `/studio/media`
offers *select* only for a row that is `ready`, has its file on disk and does not already hold its slot — so on
this install's ledger it offers none, because all four ready cards already hold their own `(item, role)`, and the
fifth row (`unavailable`, no file) is printed as *"not selectable while unavailable"* with its id nowhere on the
page. Naming it is still possible, the way the console names it, and it answers with the library's own sentence.

**Two defects came out of running the presses.** First, the one that made the re-check useless on real data:
`library.verify`'s repair branch called `register_asset` without the row's own id, so it derived one from
`(item_id, role, path)` — but a card drawn by the graphics engine is filed under `card_identity`, which hashes
`(item, role, template)`. The repair therefore looked like a *new* asset and died on the `UNIQUE (item_id,
role, path)` index instead of correcting the row it had just measured. Every media row on this machine is a
`card_identity` id, so `scripts\creative.cmd verify --repair` was broken for all of them, not just for the
button. Passing `asset_id=asset["asset_id"]` back makes it the same row: on the live-shaped copy, a file grown by
one byte and another truncated by eight each came back `1 corrected`, the ids stayed the same five,
`detail.previous_sha256` held the hash the row used to carry, and `selected`, `created_at`, `role`,
`rights_reviewed` and `licence` were untouched while `updated_at` moved. Nothing was deleted, moved or re-drawn:
`ast_ee3b10c12ad81fc9.png` was still 72,168 B when the run finished.

Second, and panel-only: the build press blanked `seo_records.updated_at`. `store` writes
`record["updated_at"] or now`, and the route passed neither, while `build_many` computes one `now` and hands it to
both the builder and the writer — so a scheduled sweep stamped the column and a click cleared it, on the very page
that prints *"stored …"*. The route now takes a single `utc_now()` for both calls. The test that should have
caught it asserted only that the stamp *changed*, which an empty string satisfies; it and its sibling now match
`\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00`.

**Measured on a fresh copy of the live database** (`.scratch\verify_studio_seo_media_presses.py` →
`.scratch\seo-media-presses-126-verify.txt`, `RESULT: 0 failure(s)`). Four live pieces were chosen as subjects
because each exercises a different branch — drifted record, reproducing record, a legal two-edge walk, a piece
past the gate:

```
build itm_79b59e7c5401: record updated — score 95, 0 blocker(s), 1 warning(s)
   stored before: slug 'brief' title 'Untitled brief' score 55
   stored after : slug 'supreme-court-allows-bike-taxi-services-in-karnataka' score 95
ready itm_21b516dd1371 from 'drafting': drafting → editing → seo_ready — scored 100 … by editor
   route(drafting, 'seo_ready') = ['editing', 'seo_ready'] → 2 content_states rows, one per edge
ready itm_4b3ed9dce94d (published): not moved — no forward route from published to seo_ready
licence ast_4f8ca804305953dd: review recorded … the empty licence_url box was left alone
verify after drift: Re-measured 5 row(s) …: 1 corrected. Findings file_changed=1
rows the whole run wrote to the copy: {'content_states': 4}
fifteen refused requests spent no backup slot and wrote no row: guard() answers before the route runs
live db sha256 unchanged: True   (8bd4e76ea51a4977…)   live media files unchanged: True (4 files)
```

`data/media` was copied into the sandbox and `media_assets.path` rewritten into it first — the column is absolute,
so without that a repair would have written the live cards. The `media_assets` count never moved (a repair is an
UPDATE), the ready press's piece was walked back to `drafting` through the hub's own move card afterwards, and the
copy ended in the same states the live ledger holds. Seven GETs — the two bare pages, two filtered `/studio/seo`
pages, one filtered `/studio/media` page and one unknown-item page apiece — changed no row in any of 31 tables;
`urlopen` was replaced by a recorder that raises and was never called; `provider_calls` stayed at 54. Five new routes × three ways a page cannot ask =
fifteen refusals: `405` for a GET, `400` tokenless, `302` to `/login` signed out. 15 distinct verified backups were
taken against a rotation holding 14 of 14, which is why the script counts copies by *name* — a length check goes
blind on the fifteenth press.

**Tests.** `tests/test_admin_studio.py` is 56 passing in 117.85 s, of which 21 are this task's — from
`test_the_seo_page_offers_the_presses_only_where_the_module_would_obey` through
`test_the_media_presses_leave_their_own_rows_on_the_page` — plus the two tightened `updated_at` assertions.
`tests/test_creative_library.py`, `tests/test_seo_studio.py` and `tests/test_content_lifecycle.py` together are
141 passing in 2.11 s, including
`test_a_repair_corrects_the_row_it_measured_even_when_its_id_came_from_a_template`. The command-hint guard
(`.scratch\check_command_hints.py`) reports **0 failures over 402 commands** — 393 before this entry's own
prose, which is what keeps the commands the pages and the RUNBOOK point at real. Docs: RUNBOOK §5.2.1 (the press
table, the backup reasoning, the measured block and both fixes), §5.11 and §5.12's command tables now say which of
their verbs are buttons.

## 2026-12-12 — the pipeline strip and the evidence ledger get their buttons, and two numbers stop disagreeing (#125, #69b)

#104 built the five studio pages to be *read*: "a page load reads; a press writes" was written into them as a
promise about what they did not do. #124 broke that promise in the only way it needed breaking, on two new
pages. #69b is the same thing done to the two pages an owner already opens — `/studio` and `/studio/evidence`
— where the decisions waiting there (move this piece forward, re-verify it, settle this claim) were still
console verbs while the tables showing them were screens.

**Three presses, and no new read path.** `POST /studio/move` calls `ContentStore.transition` with
`g.session.admin_id` as the actor; `POST /studio/evidence/verify` calls `report_for_item(store=True)`;
`POST /studio/evidence/claim` calls `EvidenceLedger.set_status` with the typed reason and the session name. Each
one is the exact call the CLI verb makes, so the panel adds a name to the audit trail rather than a second
opinion about what a state means. The hub's pipeline strip gained the move card, which is
`lifecycle.allowed_next(state)` rendered — not a dropdown of all seventeen states — and the card re-reads
itself from whatever state the last press produced. Measured on a copy of the live database
(`.scratch\verify_studio_presses.py` → `.scratch\studio-presses-125-verify.txt`, `RESULT: 0 failure(s)`): the
subject piece `itm_281f6e6d5d32` sits in `drafting` with 21 claims, the card printed **7** forms against
`allowed_next(drafting)`'s **7** targets, **6** `required` reason inputs against `requires_reason`'s 6, **4**
confirm dialogs against the protected-or-exit rule's 4, and after the press into `approval` the same card
offered `scheduled, published, editing, rejected, cancelled, archived` — `approval`'s edges, not `drafting`'s.
`/studio` with no `?move=` prints one form on the whole page, the shared sign-out.

**The write rules are the CLI's, copied not invented.** `content.cmd move` takes no backup, because a move is
an appended `content_states` row the same lifecycle lets you move back; `evidence.cmd report` takes none,
because a report row is append-only and `latest_report` reads the newest, so a press can add a verdict but
cannot destroy one; `evidence.cmd status` **does** take a verified copy, because that press overwrites the
ledger's own derivation with your word. So: four accepted moves wrote 4 rows and nothing else, one re-verify
appended `{'verification_reports': 1}` — report `ver_a83ca65645d23e43`, `clean`, named in the flash and on the
page as the stored verdict — and the claim press wrote
`lexbrief-20261212T224337544613Z.db` (35.7 MiB) *before* the UPDATE, with that filename in the `actions.jsonl`
line. Its three refusals (blank reason, unknown status, unknown claim) wrote no row **and spent no backup
slot**, which is the part that would otherwise be a preference.

**Two findings, both of them this task's own kind of bug.** First: the panel spelled its weak-claim set by
hand (`LEDGER_WEAK`) while `EvidenceLedger.weak_claims()` filtered on its own set, and the two disagreed on
`outdated` — a piece whose only unsettled claim had gone stale printed "1 weak" above a table that listed
nothing. That is the exact failure the read-through-modules rule exists to prevent, hiding in the one place
that rule was not applied. There is now one constant, `WEAK_STATUSES`, derived in the ledger as
`CLAIM_STATUSES` minus `verified` (so an unrecognised future status arrives *weak* rather than quietly
settled), imported by the panel behind an import-time assert. Reverting the filter makes both new page tests
fail, so the guard is measured rather than asserted: with the old code the pieces row printed 3 and the list
held 2. Second, and worse to read: `IllegalTransition` built one sentence for every refusal, so a move into
the gate with no reason came back as *"editing → approval is not an allowed move; from editing the next states
are seo_ready, drafting, approval, …"* — denying an edge and then naming it, on the screen where the reason is
meant to be typed. `check` reaches the reason test only along an edge that exists, so that branch now says
what was missing (*"editing → approval is an allowed move, but it needs a written reason"*, as printed by the
live run), and the panel's lead-in dropped "this move" so one wrapper carries either refusal.

**Still a read-only GET, still no outbound request, still not the live file.** Five GETs — both `?move=` pages
and both `?item=` pages, plus the bare hub — changed **no row in any of 31 tables** on the copy. `urlopen` was
replaced with a recorder that raises (in `urllib.request` and in the flux module's own namespace, which are the
two places the tree can reach the network) and **was never called**; `provider_calls` stayed at 54. Routing
behaves as #124 recorded it: `405` for a GET on each POST-only route, `400` for a tokenless POST even to a
GET-only page, `400` for a bad token, `302` to `/login` signed out. The live `data/lexbrief.db` hashed
`8bd4e76ea51a4977…` before and after — the same value #124 recorded — with 189,552 WAL bytes, none of them
written by this run.

**Tests.** 18 new cases: 16 in `tests\test_admin_studio.py` (the card against `allowed_next`, an accepted press
and the state history naming the actor, an illegal hand-made press, a reason-less press into the gate, a locked
piece, a same-state press writing nothing, a piece that does not exist, POST-only/CSRF/signed-out refusals, the
verify press appending exactly one row, the claim press behind a backup, the three claim refusals, the status
vocabulary the page will accept, and the weak count against the weak table), plus one in
`tests\test_evidence_ledger.py` for `outdated` being on the reviewer's list and one in
`tests\test_content_lifecycle.py` for the two refusal sentences being different facts. Measured on this box:
`test_evidence_ledger` 40 passed in 0.54 s, `test_admin_studio` 35 in 71.63 s, the twelve admin+evidence files
**304 passed in 355.87 s**, the three content files 122 in 8.12 s, and the group that must never move —
`test_orchestrator`, `test_evaluation`, `test_publishing`, `test_review_export`, `test_admin_panel`, `test_jobs`,
`test_evidence_gate`, `test_deploy`, `test_notifications`, `test_maintenance`, `test_console_guard` —
**205 passed in 176.21 s** (`.scratch/critical_group_125.txt`, exit 0). `pytest --collect-only -q` over the tree now
reads **2779 tests collected**, against the **2761** read at #124's close — the difference is those 18, and the
whole-suite *run* figure stays **2743** until #69g re-runs it on an idle box.

## 2026-12-12 — the provider ledger and the cost policy get the screens they were written for (#124, #69a)

Phase 1 wrote :meth:`lexbrief.providers.registry.ProviderRegistry.panel_view` "Rows grouped for the
dashboard, with the honest wording pre-computed", and :func:`lexbrief.policy.report` "Everything the panel
needs to show the policy honestly". Neither panel existed. Until this entry the only way to read either was a
console — `scripts\providers.cmd` — and the closest the panel came to showing either was the
`provider_state` badge on each row of `/studio/media`: a state copied onto a picture, not the ledger it came
from. So the ₹0 rule and the seven-state ledger were both real, both enforced, and both invisible at the
moment an owner was deciding something.

**Four routes, and one nav entry.** `GET /providers` renders `panel_view()`/`summary()`/`calls(25)`/
`catalogue.validate()` unchanged — the reader in `panel.py` runs every number through those returns rather
than writing a query, for the same reason the studio readers do: the moment the panel decides what
`deferred` means, the panel and the CLI can disagree about a figure an owner is about to act on. `GET /policy`
renders `policy.report()` and prints `flags_editable: False` on the page instead of hiding it, because a
control that could flip a flag would be a way to spend money. `POST /providers/sync` and `POST /providers/check`
are the two writes, both POST-only (the panel's connection is autocommit — a GET page write cannot be rolled
back), both behind `guard()`, both logged to `data\logs\actions.jsonl`, and both taking a verified backup
before the write and refusing to proceed without it, exactly as the CLI does. **Providers** joins the nav;
`job.html` gained a generic `result.back` link so a job that belongs to no brief still has somewhere to
return to.

**The two controls are deliberately different from each other.** A sync is bookkeeping: it records what is
declared, probes nothing, and leaves every automatic route `unchecked`. It also skips a row whose declaration
has not changed — which is the same rule #123's gate depends on, since `providers.updated_at` is the column
`ModelGateway._refresh_stale_state` ages a latched refusal against, and a sync that re-stamped it once per
press would keep a block permanently fresh. A check measures, and says so on the page in the same breath as
the button: it reads free RAM, asks the model server, looks for a Chromium build, and if RAM is under the
1,500 MB floor at that second it writes `ollama` as `FREE_BUT_QUEUED`. That is survivable — the gate
re-derives a queued model state on its own after thirty minutes — but it is a consequence, so the page names
it. The `remote` tick is off by default, and the sentence it prints when left alone is *"no request left this
machine"*; unticked, a route whose only open question is remote stays `unchecked` rather than being guessed.

**Measured live, against a COPY of the working database** (`.scratch\verify_providers_panel.py` →
`RESULT: 0 failure(s)`; the second of two runs, verbatim in `.scratch\providers-panel-124-verify.txt`). The
copy carried the ledger the install actually has: 16 provider rows, 54
`provider_calls`. Both pages answered 200 — 44,086 B in 41 ms and 14,423 B in 27 ms on the saved run, 34 ms
and 29 ms on the first — every reading rendered
without a danger badge, and **the two GETs changed no row in any table** — counted over every table, before
and after. `POST /providers/sync` reported `0 row(s) added, 0 declaration(s) changed` and rewrote **0 of 16
rows**; pressed again a second later, `state`, `updated_at` and `detail` were still identical for all
sixteen, including the latched one (`ollama FREE_BUT_QUEUED @ 2026-12-12T20:26:03+00:00`) — on both runs.
Two backups landed in the sandbox's `backups` folder per press, newest
`lexbrief-20261212T214521866837Z.db` on the saved run. The check queued as a
job (`provider-check`, `ok`), reported `checked: 16` split `3 FREE_AND_AVAILABLE · 8 TEMPORARILY_UNAVAILABLE
· 2 MANUAL_BROWSER_REQUIRED · 3 UNSUPPORTED_OR_PAID`, identically on both runs. The tick came back
`remote: False`, and `default_remote` — wrapped to
raise on any call — **was never called**, so the unticked claim is proved rather than promised. It left
`provider_calls` at 54: a probe is not a call. The live file was not involved: `data/lexbrief.db` hashed
`8bd4e76ea51a4977…` before and after, with 0 WAL bytes.

**One result worth reading twice.** On the copy, the check moved `ollama` from `FREE_BUT_QUEUED` to
`FREE_AND_AVAILABLE` with the measurement in its own words: *"http://localhost:11434 is answering with 1
model(s) installed; 3756 MB free"* — 3923 MB on the earlier run, four minutes before. That is the latch from
20:26:03Z describing a machine it no longer
describes — which is what **Re-check** is for, and what the gate now also does by itself every thirty
minutes. The live row was untouched; the copy is where that was demonstrated.

**Routing order, found rather than assumed.** A POST with no token answers `400`, not `405`, even to a route
that does not accept POST at all: Flask defers a method mismatch until after `before_request`, so the CSRF
guard speaks first. A GET on a POST-only route reaches the router and answers `405`. Both are recorded in the
verification script so the next reader does not "fix" the 400.

**Tests.** `tests\test_admin_providers.py`, 18 cases: session required on all four routes; the no-write GET
sweep twice (before and after a sync — the first sweep alone would pass on a page that silently synced, since
an empty table has nothing to change); a sync leaves no automatic row looking observed; a second sync leaves
`updated_at` alone; a refused backup writes nothing and says so; a successful sync names a backup file that
exists; a check is queued, stores measured states, and never asks a Space it was not told to; the tick asks
each declared Space exactly once; a 300 MB reading really does latch `ollama` to `FREE_BUT_QUEUED` naming the
floor; a check cannot make a manual route automatic; a failing sweep leaves the stored states it could not
measure. The admin group passes as a whole — `test_admin_panel`, `test_admin_studio`, `test_admin_distribute`,
`test_admin_auth`, `test_jobs`, **116 passed in 210.84 s** — so the nav and `job.html` changes broke nothing
that was watching. The whole-suite *run* figure stays at **2743** until #69g re-runs it on an idle box. What
replaces the arithmetic is a second collection: at 21:45Z `pytest --collect-only -q` over the tree reads
**2761 tests collected** and the same command on `test_admin_providers.py` alone reads **18**, so the addition
is a measured difference of two readings rather than 2743 + 18 by assumption.

**Not done, and said plainly.** The ticked path has been exercised only against a scripted Space: nothing in
this run reached `huggingface.co`, so the page's claim about the two public Spaces is still the CLI's claim
and not a fresh observation. And the calls table inherits a real limitation of the ledger —
`record_call()` stamps `requested_at` when the call finishes — so the page says *Recorded* and shows the wait
in the seconds column rather than implying it knows when the request was made.

## 2026-12-12 — a pass stops deferring a brief on the RAM its own last call is holding (#123)

Two passes, the same two seconds. 17:52:52Z: `provider_calls` 51 is `extraction · ok`, 774.607 s, stamped
18:35:42Z; 52 is `brief`, stamped one second later, `deferred` after 0.283 s with *"only 176.7 MB free, below
the 256 MB inference headroom"*. 19:52:52Z: call 53 ran 1,538.795 s and is stamped 20:26:01Z; call 54 follows
at 20:26:03Z with 168.0 MB. `registry.record_call()` stamps `requested_at` when the call *finishes*
(`providers/registry.py:345`), so those are finish times, and the fact they spell is not "the machine ran out
of memory during a long call" — it is that the brief was refused a second after the call that filled the memory
returned, while the weights it needed were the weights that call had left behind. `OLLAMA_KEEP_ALIVE` is `5m`
(`config.py:214`) and every generate sends it (`ai/client.py`), so `llama-server` was still holding ~4.35 GB,
and the floor it was measured against was deliberately small (256 MB) because the model was *already* resident.
The box read 5,152 MB free at 20:32Z, six minutes later, with nothing else done about it.

**The gate now gets one bounded chance to undo its own cause.** When `check_memory()` would raise *with the
resident floor* — that is, only for a model already in RAM, never for a cold load — `OllamaClient` posts the
`keep_alive: 0` generate `bench.unload_model` already makes, waits up to `RELEASE_WAIT_SECONDS = 10.0` s for
`/api/ps` to stop listing the model, re-reads free RAM once, and re-decides against the load floor the cold
path has always paid. Four things are deliberately not negotiable. The release is issued under the same
`_MODEL_CALL_LOCK` as a call, with a bounded acquisition, because dropping weights another thread is generating
with would corrupt a different request to save this one. It is asked for once per gate, never retried in a
loop. A refusal after a release names **both** readings and which floor each belongs to, and because the
gateway turns `str(InsufficientMemory)` into the run row's reason, the ledger says what happened rather than
repeating the old sentence. And `orchestrator.py`'s pre-flight stays a pure read: `may_release` is off unless
the code is actually about to spend the model.

**Measured live, on this laptop, at about 21:00Z.** `.scratch\verify_release_123.py` → `RESULT: 0 failure(s)`:
`deepseek-r1:latest` loaded in 41.432 s, **1,037.9 MB free while resident**, the gate ordering one release,
**6,167.9 MB free** after it — 5,130.0 MB returned — with `waited_seconds: 0.0`, because Ollama's answer to the
release POST was already an empty `/api/ps`. The whole decision took 6.217 s. The trade is therefore priced:
a reload is the 37-47 s of RUNBOOK §6.1, and a deferred brief is the event plus the extraction that fed it,
which on the 19:52:52Z pass was 1,538.795 s spent and thrown away because extraction text is only persisted
inside a finished brief.

**Tests**: `tests/test_ai_prompts_client.py` is 18 cases, five of them new — a release that recovers RAM and
the call goes ahead (with the metric recorded), a release that recovers too little and the message names both
figures, a server that keeps the model anyway, a held `_MODEL_CALL_LOCK` that stops the release being ordered
at all, and `check_memory()` answering the same block without touching the model. `FakeHTTP` had to learn the
difference between a generation and a release: a `keep_alive: 0` POST is logged separately and clears its
`/api/ps` list, so the existing "no HTTP before the gate refuses" and "one call made" assertions still mean
what they said. `tests/test_failure_injection.py` is 41, the two new ones pinning the `ai.log` line —
`model released for RAM: 168.0 -> 5152.0 MB free, load floor 1500 MB, waited 0.0 s` — and the silence when no
release happened, which is the same discipline #114 established for a latch the gate lifts: a recovery looks
like an ordinary slow call in every other table, so it is the one place a person can see it.
`test_ai_prompts_client.py` + `test_failure_injection.py` + `test_ai_gateway.py` → 107 passed in 10.92 s;
the wider model layer (`test_ai_generator.py`, `test_orchestrator.py`, `test_evaluation.py`, `test_startup.py`,
`test_providers.py`) → 252 passed in 26.75 s with the same change underneath.

**The suite was re-run for it, on the same idle-box rule.** The 21:52:52Z pass had not started at 21:06Z and the
box measured 4,347 MB free with an empty `/api/ps`, so the full run went there rather than being owed: **2743
passed in 574.87 s**, exit 0, 2743 result dots with no `F`, `E` or `s` among them, and `--collect-only -q` on the
same tree collecting 2743 — the two readings agreeing again, 2736 + 7 = 2743 with the seven counted from the
collection rather than from this entry. It wrote `.scratch/phase8-release-123-full-suite.txt`, kept its summary
line, and finished at 21:16:46Z, thirty-six minutes clear of the pass — which is the other half of why the rule
exists. The live database never came near it: `data\lexbrief.db` last wrote at 20:26:11Z.

**Still not done, and said plainly**: the first production `model released for RAM:` line, which can only come
from a pass whose second brief is genuinely blocked. Both readings are in the deferral reason either way, so a
pass that does not need the recovery still records that the gate was asked.
`findstr "model released" data\logs\ai.log` is the lookup.

*Closed 2026-12-13 by #130*: the 01:52:53Z pass wrote two of them, at 02:32:12Z and 02:55:02Z, each followed by
the `brief ok` line for the event it unblocked, and RUNBOOK §6 quotes both.

## 2026-12-12 — the five engines get screens, and one of them says so in three numbers (#104)

`/studio` now shows what Phases 2-7 built, read back: the evidence ledger, the SEO studio, the media
library, the video engine and the analytics store, plus a hub and a restore card on the morning screen.
Nothing on those six routes writes a studio record, contacts a platform or spends a model call — which is
a claim the entry below supports with row counts rather than with intent.

**The hub's pipeline strip was seventeen numbers and three of them meant anything.**
`ContentStore.counts()` answers for every lifecycle state *including the empty ones* — that is right for
the API, so a caller cannot mistake "no row" for "no such stage" — and the strip printed all seventeen.
On this machine that is `29 Drafting · 2 Published · 5 Failed` sitting under fourteen zeros, which reads
as a system that has run out of ideas rather than one that has twenty-nine drafts. The hub now renders
only the states that hold something, so a database with no items at all prints the sentence the template
already had waiting for it (`No content items yet — the mirror in Phase 2 fills this from stored briefs`)
instead of a silent wall of zeroes. Measured on a copy of the live file, after the change:
`hub pipeline chips: [["29","Drafting"],["2","Published"],["5","Failed"]]`.

**The analytics page could be empty and look full, in the other direction.**
`analytics_store.coverage()` lists all five channels whether or not any of them has a row, so the
`No observations stored for any platform yet.` branch — and the note underneath it explaining the two
ways data can arrive — only rendered when that dict came back empty, which it never does. The page looked
like a dashboard with a quiet week. It now states the emptiness under the table when no channel holds an
observation, and shows the way in either way round:

```
analytics emptiness: ["No observations stored for any platform yet — every channel above is listed and
 every one of them is empty.", "No source has been checked since this table existed.",
 "No report has been filed. A report needs the sample its own minimum-n gate asks for, …"]
```

**A tool probe is not a tool, and the video page learned that the hard way.**
`lexbrief.video.tools.capabilities()` returns one dict holding the four probes *and* `routes`, `missing`,
`registry`, `can_render`, `encoder`, `cost_inr`, `checked_at`. Iterating it as though every key were a tool
raised `ValueError: dictionary update sequence element #0 has length 4; 2 is required` on the first
non-mapping value — a 500 on the page whose whole job is to explain why the machine cannot film. The page
now takes its rows by name (`panel.VIDEO_TOOLS`) and reads the non-tool keys from where `video_studio.status()`
actually nests them, under `tools`. What it prints is the probe's own sentence per shut route, with the
install hint under it — `narrate · piper is not on PATH on this machine · Not installed. Put a Piper build on
PATH and drop its voices in …\models`, and two more — with `generic=0 install-hints=3` counted on the page,
and `ffmpeg · pending, piper · pending, whisper-cpp · pending, graphics · ok` against the provider registry.
`capabilities(include_check=True)` writes a probe MP4 and creates directories, so the panel calls it with the
check off: reading the page must not start a render.

**The media file route takes a library key, and four refusals were tested before one success.**
A row in `media_assets` knows where a file is; the row is not permission to read it. `ast_outside_root` —
a real row whose path is the database itself — answers 404, and so does a key with no row, a key that is not
a key, and four traversal probes (`..%2F..%2F..%2Flexbrief.db`, `%2e%2e%2f%2e%2e%2fdata%2flexbrief.db`, and
two more) with no `SQLite format 3` in any of the bodies. The one row that should serve does: 72,167 bytes,
`image/png`, magic `89504e470d0a1a0a`. `POST /studio/media/open-folder` answers 400 with no CSRF token and
reaches Explorer only with one: `startfile calls: ["C:\\LexBrief\\data\\media\\itm_4b3ed9dce94d"]` — the
folder the library owns for that piece, not a path from the query string.

**The read-only promise, counted.** `.scratch/verify_studio_panel.py` boots the panel against a copy of
`data/lexbrief.db`, reads every studio page including the per-piece views, then counts the tables again:
`{"evidence_claims": 496, "seo_records": 36, "media_assets": 5, "verification_reports": 3,
"analytics_observations": 0, "video_projects": 0}` — unchanged, and `verification_reports` holding at 3 is
the one that matters, because a page that decided to write a verdict would move it.
`live db sha256 unchanged: True` (`791c862c7c97…`) and `live wal bytes: 0` say the real file was never the
subject of the experiment. `RESULT: 0 failure(s)`.

**Five of the commands these pages told people to run did not exist.** Chasing the CLI pointer in a test
assertion turned up `python -m lexbrief.cli seo build --item …` and `python -m lexbrief.cli video
storyboard|draw|assemble --item …` on the SEO and video pages, and `python -m lexbrief.creative.cli draw`,
`select` and `review` on the media page. `lexbrief.cli` is the inspection entry point — it parses `--version`
and `--show-config` and nothing else — `lexbrief.creative.cli` is not a module at all, and the creative
studio's verb is `make`, not `draw`. Every pointer now names a wrapper and a verb the checkout really
registers: `scripts\seo.cmd show --item <id> --write`, `scripts\creative.cmd make --item <id> --apply`,
`scripts\video.cmd open --item <id> --apply`, `scripts\content.cmd move`, `scripts\analytics.cmd import <csv>`
(positional — `--file` was a fifth invention, and it is not a flag that parser has). The guard is now a test:
`test_the_commands_the_pages_point_at_exist` reads `add_parser("…")` out of `scripts\*.py` and
`lexbrief\*_cli.py` and rejects any verb the pages print that those files do not define, plus the two entry
points this checkout cannot run.

**The verb guard passed a command that still could not be run.** That first sweep checked verbs and left flags
alone, so the hub kept printing `scripts\restore.cmd drill --apply` — a real wrapper, a real verb, and a flag
`drill` does not take, because it never touches the live database and so has nothing to apply. Introspecting
`lexbrief/restore_cli.py` gives `drill [--from --keep-workspace --json]`, and `--apply` belongs to `ensure`,
`snapshot` and `restore` alone. So the guard was widened from verbs to verb **and** flags, scoped to the
sentence rather than the page — `--write` is legal on `seo build` and would be an error on any verb that lacks
it — which needed three things the naive scan gets wrong: a verb block is cut at the next top-level `def`,
because `seo show`'s `--item` comes from a `_target(parser)` helper written *after* the last subcommand; a
helper called inside a block lends it its flags; and a parser built in a loop (`for verb in ("pause",
"resume")`, `for verb in ("approve", "reject", "reverse")`) or fed by `parents=[common]` registers real verbs
and real flags that no single `add_parser("…")` line contains. `test_the_hint_guard_notices_a_command_that_was_never_written`
is the negative control, so the guard cannot pass by matching nothing.

**The same rule applied to the prose found three more, and no code defects.** `.scratch/check_command_hints.py`
is a read-only audit of every `scripts\x.cmd verb --flag` mention in the templates, README, TODO, CHANGELOG and
`docs/*.md` — 383 commands by its last run, against the parsers the wrappers really reach, resolved through the `.cmd` files
because `eval.cmd` runs `scripts\evaluate.py` whose parser lives in `lexbrief\evaluation_cli.py`. It reported
145 problems on its first run and 0 on its last, and 142 of those were the auditor's blind spots. Three were
documentation errors: README's `analytics import --manual --metric views --value 214`, where no `--value` flag
exists and a manual figure is `--metric NAME=VALUE`; a RUNBOOK section pointing at a test wrapper in `scripts\`
that has never existed, with a stale 272-case count, now replaced by the command that actually runs the suite;
and RUNBOOK's `distribute push --platform instagram`, where `push` takes a positional platform list. One
IMPLEMENTATION_PLAN bullet claimed `scripts\audit.cmd` was planned; it was never written and none is planned, so
the bullet now says where the hardware facts actually come from.

**What that sweep found was not the studio's fault, and is now fixed rather than written down.** One table
did move on the first page load of a fresh database: `publish_controls` goes 0 → 6.
`distribute/controls.py:53-77` is `state()` — documented as *"Reads nothing else and writes nothing"* —
calling `initialize()` and `_ensure()`, which `INSERT` a default row per channel and commit. Idempotent, and
the defaults are exactly what an absent row already means, which is the sentence that made it feel harmless.
It is not harmless: a read path that commits is a read path that cannot be proved read-only, and it is why
the hub's "nothing here writes" line and the RUNBOOK needed the word *mostly* instead of the plain claim.
`state()` now answers from the defaults through a new `_view()` and writes nothing at all; `_ensure()` stays
where a row is about to be `UPDATE`d, so a pause still creates the row it records itself in. The studio test
lost its permitted table and gained `test_reading_the_controls_does_not_seed_them`, which asks the same
question twice and checks the table stays empty in between — then presses the pause and requires the row to
appear, because a read that stopped seeding is only correct if the write still seeds what it writes.

**Tests**: `tests/test_admin_studio.py`, 18 new cases — session required on all six routes, every page
renders on a database with nothing recorded, the hub links to each studio, the no-row-anywhere count above
(with the `publish_controls` exception pinned to exactly six default rows, `actor='system'`, and a second
sweep that changes nothing), the evidence page reading a stored verdict rather than making one, the SEO page
naming the two services it cannot measure and pointing an unscored piece at the CLI, the media route's key
discipline, the folder button's CSRF, the video page surviving both a probe that mixes tools with non-tools
and one that raises, a failing reading printed in its own slot instead of blanking the page, and no inline
`style=` attribute anywhere on the surface (the CSP is `style-src 'self'`). 18 passed; the 91 cases beside
them (`test_admin_panel.py`, `test_analytics_store.py`, `test_seo_export.py`) passed too, 84.9 s. The hint guard
has since become two cases — the sentence-scoped page sweep and the negative control — and #122 adds one to
`test_distribute_store.py`, so both files were re-run once the box was free.

**The counts are measured now, and they reconcile.** `tests/test_distribute_store.py` +
`tests/test_admin_studio.py` → **42 passed in 55.61 s** — 23 + 19, which is what the collection listing reports
for those two modules. The full suite ran 2026-12-12 20:32:07Z → 20:45:14Z, after the 19:52:52Z pass closed at
20:26:01Z and the machine read 5152 MB free, and printed **2736 result dots with no `F`, `E` or `s` among them**
at exit code 0; `--collect-only -q` on the same tree sums to **2736 across 88 module lines**, so the run and the
collection agree instead of one being inferred from the other. Against #103's 2716 the delta is exactly this
entry's additions — 19 studio cases plus the seeding test, 2716 + 20 = 2736.

`.scratch/verify_studio_panel.py` → `RESULT: 0 failure(s)`, **`live db sha256 unchanged: True`**, `live wal bytes: 0`.
`.scratch/check_command_hints.py` → 13 wrappers with a subcommand parser, **383 commands checked, 0 failures**.

**#122 was checked against a snapshot, not only a fixture.** The live `publish_controls` table holds six rows,
every one stamped `2026-12-12T07:02:32+00:00` — a single moment, the morning before the fix. Copied to a scratch
database and cleared to 0, `state()` then returned the whole default view (`paused: False`, all five channels
allowed, *"no pause: every channel may send when asked"*) and left the table at **0 across two reads plus
`check()`, `is_paused()` and `wants_automatic()`**; the `pause()` that followed wrote exactly `[('*', 1)]`. Like
#117 this is forward-only: nothing deletes the six rows the old read path seeded, because a row holding the
defaults and an absent row already mean the same thing to every caller.

**Still not exercised**: these pages have only ever been rendered on this install's real shape, which is zero
video projects and zero analytics observations. The first imported Search Console row is the next test they have
not had.

## 2026-12-12 — one pass, one brief, and three things the stored row got wrong (#115, #116, #117)

The 17:52:52Z pass is the most informative 2,570 seconds this project has, because it is the first
that reached the model, finished on its own, and wrote down everything it did. Its `runs` row:

```
run_id    20261212T175252941218Z   status partial   17:52:52Z → 18:35:43Z
stats     {"stages": {"scrape": "partial", "process": "ok", "briefs": "skipped_low_ram"}, …}
error     briefs: only 176.7 MB free, below the 256 MB inference headroom; …
journalist.log  stored=186 new=7 events+=7 briefs=1/2 duration=2570.3s
```

Four mechanisms this file has been waiting on appeared in that one pass, all of them in the state the
code intends: `evt_d4a6609417f0` has a stored brief for the first time (`brf_c00bcc3b45d9`, `ok`, and
the event `done`) where every earlier pass left it `pending` behind a refusal, which is the #102 repair
rule seen working; both stale `running` rows were reclaimed at its start, on the grace, with named
causes; its second event was deferred by the memory gate and **stayed `pending`**
(`evt_86729b02c284`, `updated_at` still `13:52:53Z`), which is #110 holding for a cause no test has ever
injected before; and the provider latched `FREE_BUT_QUEUED @ 18:35:43Z` from a measurement taken that
second rather than from history.

And the ledger told three stories nobody had decided to tell.

**A length repair can make the brief worse, and the store used to keep it anyway.** Call 50 took
**357.094 s** of the only model and moved `evt_d4a6609417f0` from **232 words to 173** against a
**280-550** band — `raw_output.length_repair = {"from_words": 232, "band": [280, 550], "to_words": 173}`
— after which the row read `status: ok` with the shorter draft in it. The code asked one question of a
repair, *did it answer*, and treated any parsable answer as an improvement. `generate_event_brief` now
compares the two drafts with `_off_band()` — 0 inside the band, otherwise the gap to the nearer edge —
and keeps the closer one, recording `kept: "repaired" | "original"` in `raw_output.length_repair`, in
the returned metrics, and in a new `ai.log` line:

```
brief length repair backfired event=evt_1: 232 -> 173 words against the 280-550 band — keeping the draft that was nearer it
```

No extra call, no new failure mode: a repair that ties is still taken (the owner asked for that text),
and a repair that throws away the news is still impossible, because the rule that governs the whole
path is unchanged — a style constraint may not destroy the brief.

**The repair asked for numbers the profile does not own.** `_LENGTH_INSTRUCTION` in
`lexbrief/ai/prompts.py` hardcoded *"total between 300 and 450 words"* while the trigger that fires it,
`profiles.repair_band()`, reads `acceptable_words` — derived from `body_words` by `ACCEPTABLE_PAD`.
`profiles` documents that very drift as the reason the band is derived instead of set: *"a profile whose
prompt says 300-450 and whose repair trigger says something else."* The instruction was the third number
nobody was reconciling. `length_repair_instruction(words, body_words=None)` now takes the live target,
`_house_voice` returns it alongside the band it already read, and the default is `VOICE_DEFAULTS`, so a
machine with no approved profile renders the identical sentence — which `test_short_brief_is_rewritten_once`
and the new `test_the_repair_instruction_asks_for_the_approved_body_range` (approve `body_words 200-260`,
see the repair ask for 200-260 and the band move to 180-360) hold from both sides.

**A stored brief was stamped with the minute the pass picked it up.** `generate_event_brief()` took
`now = now or utc_now()` at entry and used it for `created_at`, `updated_at` and `events.updated_at`
*after* 21 minutes of model calls: `brf_c00bcc3b45d9` and its event both read `18:01:09Z` — call 48's
start, `18:09:20Z − 490.963 s` — while `ai.log` stamped the finished brief `18:22:47Z`. The failure path
in `generate_pending` has always stamped itself freshly; the success path did not. When no caller
injects a stamp — every production call — the row now carries the write moment; when one does, the
evaluation harness and the tests get exactly the stamp they passed, unchanged. What the stale stamp
costs is in the queries, not in prose: `list_briefs` ends `ORDER BY b.updated_at DESC`, so the pending
list and the feed ordered by pick-up time; and `--since` compares
`COALESCE(NULLIF(substr(e.event_date,1,10),''), substr(b.created_at,1,10))`, so an event with no
`event_date` gets filed under the day its pass *began* if that pass runs across midnight.

The pass also measured a limit that no test can fix. One event is 490.963 + 449.283 + 357.094 =
**1,297.34 s of model** on this laptop. Calls 48-52 sum to **2,072.23 s** inside a pass that lasted
2,570.3 s, so scraping and processing took the remaining ~498 s, and a pass that briefed two events
would need roughly 2,521 s of model plus that ~498 s — **about 50 minutes against a two-hour interval**,
which fits with an hour to spare. The clock was never the constraint; **the resident model is**. Call 51
had already run event two's extraction to completion — **774.607 s**, `ok`, 18:22:47Z → 18:35:42Z — and
call 52 was refused a second later because `llama-server` was still holding its ~4.35 GB working set for
`OLLAMA_KEEP_ALIVE=5m`, which the gate reads as its own shortage: 176.7 MB available against a 256 MB
requirement. Unload the model between events and the free memory climbs back and the brief is servable;
keep it loaded and every further brief in the same pass meets the same 176.7 MB, which is why this one
stopped at one. Worse, none of event two's thirteen extraction minutes survive, because extraction text
is only stored inside a completed brief's `raw_output` — the next pass pays them again. Both fixes are in
`TODO.md`: releasing the model between events, and caching extraction per event keyed on `prompt_version`
and the article set, which is a schema change and so is written as an item rather than landed here.

One correction, recorded because this file's rule is that a figure gets checked before it is quoted. The first
version of the paragraph above read *a two-brief pass does not fit inside a two-hour interval at all*, which its
own arithmetic disproves: 2 × 1,297.34 + ~498 ≈ 3,020 s against an interval of 7,200 s. The sentence was
carried across from the plan's throughput ceiling without being multiplied out — the same failure mode as the
test count TODO.md records as having been "short by 100", a number inherited instead of measured.

Tests: six new cases in `tests/test_ai_generator.py` (backfire keeps the closer draft, an in-band repair
is kept, a tie takes the newer text, an approved profile moves the ask, a produced brief carries the
write stamp, an injected stamp is honoured exactly), and `test_length_repair_instruction_reports_the_previous_word_count`
now locks the default sentence as well as the count. `pytest tests/test_ai_generator.py
tests/test_ai_prompts_client.py` → **36 passed in 6.17 s**.

**Full suite, on an idle machine, which is also the run #103 was owed:**

```
2716 passed in 655.25s (0:10:55)
```

Started 18:43:45Z, ended 18:54:42Z on 2026-12-12, exit code 0, every character a pass — no `F`, no `E`,
no `s`, no skip directive. That is the exact number `pytest --collect-only` reads on the tree, so the
count and the outcome agree rather than one being inferred from the other. The machine was verified idle
first, by the same measurement that has to be made before any suite run on this box: no `llama-server`
process and 4,322 MB available, checked in a loop rather than assumed, because `render.py` gates a card
on free memory and the studio tests drive that gate for real — a suite run beside a scheduled pass does
not fail loudly, it reports ~11 renders as failures when they were in fact deferrals. The verbatim output is
kept at `.scratch\phase8-full-suite-115-117.txt`. The 655.25 s is 110 s longer than the 545 s recorded earlier
the same evening, and the suite is 116 tests bigger than the 2,600 that ran then — 110 seconds is not what 116
tests costs at the rates the isolated runs show (87 in 10.89 s, 66 in 10.77 s), and this entry does not offer a
cause: no pass and no model call overlapped the run, so the difference stands as untimed rather than explained.

The fix in #117 is forward-only and worth saying so plainly, because the ledger still shows the old
stamp: `brf_c00bcc3b45d9` reads `updated_at 2026-12-12T18:01:09+00:00` and will go on reading it. Nothing
rewrites a stored row to a time nobody recorded, so the row that demonstrated the defect remains as the
demonstration — `ai.log` has its true completion line at 18:22:47Z beside it.

## 2026-12-12 — the latch that reopened in silence now writes a line (#114)

Closing #111 left one honest gap, recorded in its own TODO item: *nothing in `data\logs\*.log` says the moment
a latched provider reopened.* The proof that the latch had lifted was assembled afterwards, by noticing that
two calls on 2026-12-12 had reached the model at 15:59:56Z and 16:19:53Z — which is only possible with the gate
open — and by the absence of any `failed event=… FREE_BUT_QUEUED` line after 12:42:10Z. Inference from the
ledger, not a record. Worse, the row that looked like the record was not one: `providers.detail` is overwritten
by the next call, so by the time the reopen was being checked the column read
`last real attempt at 2026-12-12T16:53:59+00:00: ok — extraction · ok` and every word about the latched state it
had just escaped was gone.

`ModelGateway._refresh_stale_state()` is where a stale `FREE_BUT_QUEUED` is re-derived from a real probe, and it
changed the row without saying so. It now does:

```
2026-12-12T…+00:00 provider ollama FREE_BUT_QUEUED -> FREE_AND_AVAILABLE (gate refresh)
```

Three decisions in five lines of code, all of them about where this sits in the hot path. The line is written
**after** `with self._db_lock:` releases, because a file open has no business extending the window in which the
ledger is single-writer. It is written **only when the state actually moved** — a re-probe that confirms the
latch, which is the common case on a machine that is genuinely out of RAM, leaves the log alone, so the file
stays a record of events rather than a heartbeat. And the call is wrapped in `try: … except OSError: pass`,
because a diagnostic that can raise is a diagnostic that can cost a brief: the worst a full disk can do here is
lose the line, which is exactly what used to happen on every reopen.

`tests/test_failure_injection.py` grows three cases, in the file whose whole subject is "the machine gives way,
and does the platform say so afterwards": the reopen writes its line; a probe that confirms the latch writes
nothing; and a `append_log` that raises `OSError(28, "No space left on device")` still lets the call succeed with
the provider row reopened. `pytest tests/test_failure_injection.py tests/test_ai_gateway.py` → **87 passed in
10.89 s** — twice, 12.30 s before the final comment edit and 10.89 s after it.

What it did **not** have when this was written was its own live line. As of 17:45Z the provider row was
`FREE_AND_AVAILABLE @ 2026-12-12T16:53:59+00:00`, so `_refresh_stale_state()` returned before probing and the
17:52:52Z pass correctly wrote no such line — there was no latch for it to lift.

The 18:35:43Z pass left exactly such a latch, and the first live line arrived 85 minutes later. `data\logs\ai.log`
line 96:

```
2026-12-12T20:00:26+00:00 provider ollama FREE_BUT_QUEUED -> FREE_AND_AVAILABLE (gate refresh)
```

It is readable as an event rather than a restamp, which was the point of #114: the row it moved reads
`FREE_AND_AVAILABLE`, `updated_at = 2026-12-12T20:00:22+00:00` — four seconds ahead of the log line, inside the
same first gateway of the 19:52:52Z pass — and its `detail` is the probe's own sentence, *"http://localhost:11434
is answering with 1 model(s) installed; 3486 MB free"*, not the *"last real attempt at …"* text a call overwrites
it with. 3486 MB is the number the RAM gate needed to see to lift a `176.7 MB` deferral, and the log line exists
because the state *moved*: a refresh that confirmed the latch still writes nothing.

## 2026-12-12 — Phase 8: 1,176 seconds of the only model on this machine, and six things that described it wrongly (#103)

#103 asked for performance numbers on 8 GB and a working Windows startup path. Getting them means reading what
the platform says about itself, and inside an hour of reading, five things it said were false — and the ledger
showed a sixth, in the generator rather than the reporting. None of the six was a hypothetical found by
reading the code; each was caught by running the command, looking at the machine, and noticing they disagreed.

| What was wrong | The one line that shows it |
| --- | --- |
| `providers.cmd --dry-run` printed `unchecked` for a provider the database holds as available | `scripts\providers.cmd --no-check --dry-run --provider ollama` → `FREE_AND_AVAILABLE` |
| Two commands documented in three places do not exist | `scripts\providers.cmd --check` → the flags are `--dry-run --no-check --remote --no-backup --json --provider` |
| The warm-model check looked for a process name this Ollama never spawns | `tasklist /fi "imagename eq llama-server.exe"` → a 4.9 GB process, reported as `cold` |
| A `…Z` timestamp was written into columns that sort on `+00:00` | `SELECT finished_at FROM runs ORDER BY started_at DESC LIMIT 1` |
| RUNBOOK §6.1 claimed a guarded death reports `Last Result: 130` | the guarded console-close reported `0xC000013A`, like every unguarded one |
| A brief outside its length band was deleted when the call that would fix it failed | `provider_calls` 45 and 46 are `ok`; `briefs` has no row for `evt_d4a6609417f0` |

**#113 proved itself in production before its own benchmark could be taken.** The 15:52:53Z pass — the first
scheduled pass in two days that reached the model — had the guard installed
(`journalist.log`: `2026-12-12T15:52:53+00:00 journalist pass console guard installed (console window 0x1C70488)`)
and its console was closed at 16:25:36Z. What the guard left behind:

```
journalist.log  2026-12-12T16:25:37+00:00 journalist pass terminated by console-close at 2026-12-12T16:25:36Z;
                locks released: journalist.lock, generate.lock; run row: finished as abandoned
runs            status=abandoned  error="terminated by console-close at 2026-12-12T16:25:36Z,
                recorded by the console guard"  stats_json={"abandoned_by": "console-guard",
                "event": "console-close", …, "locks_released": ["journalist.lock", "generate.lock"]}
schtasks        Last Result: -1073741510 (0xC000013A)
data\logs       no .lock files; no orphaned python.exe
```

The same exit code that used to mean *"a pass died somewhere and something may still hold the lock"* now means
*"the pass was ended by the OS, its locks are gone, and here is the row that says so."* Reconciling that table
against what actually happened produced a sixth wrong statement, this one in the documentation written for
#113: §6.1 said a guarded death shows `Last Result: 130`. It does not. The handler calls `os._exit(130)` and the
scheduler still reported `0xC000013A`, so the entry now says the plain thing that is true — **the log line is
the signal, the exit code never was** — and `check --only task` (which pairs the result with the newest
`recorded by the console guard` line, both branches tested in `test_startup.py`) is the way to ask the question.
Whether Windows overrode the requested status during console teardown or the scheduler preferred the termination
status is not observable from inside the process, and the RUNBOOK says so rather than guessing.
The boundary is worth
stating as plainly as the win: the guard writes the `runs` row and the log line, and it does **not** rewrite
`data\reports\journalist\20261212T155253770448Z.json`, which still reads `status: running` for a run that
ended at 21:55:36 local. Teardown code that opens a database and writes files is the thing this whole entry is
about; the guard deliberately does less. (§6.1 now says which of the three places to look is authoritative.)

**The dry run had become the one place that could not be trusted.** `--no-check --dry-run` is the combination
the RUNBOOK tells the owner to reach for when the machine must not be probed — it prints stored states, writes
nothing. It was printing `unchecked` for `ollama` while the database held `FREE_AND_AVAILABLE`, because the
table rendered the fresh probe results (which `--no-check` suppressed) instead of the rows it was claiming to
show. A tool whose entire purpose is not to overstate a provider's state was understating one the latch had
just reopened. `scripts\providers.py` now splits the two cases (`preview = args.dry_run and not args.no_check`):
a dry run that probed shows what it *would* write, a dry run that did not shows what the registry holds. The
footer moved with it — a `--provider` filter prints `1 of M providers shown · 1 free_and_available`, the tally
of the rows on screen rather than of the whole catalogue. Two tests in `tests/test_providers.py` pin both
halves, and one of them asserts the database file is byte-identical afterwards, because *"a dry run writes
nothing at all"* was a comment rather than a check until today.

**Two commands nobody could run.** `startup.py`'s boot inventory, its `_check_provider` action text, RUNBOOK
§6.1, `scripts\creative.py` and `lexbrief\providers\registry.py` all told the owner to run
`providers.cmd --check` or `python -m lexbrief.providers status`. Neither exists — `lexbrief.providers` has no
`__main__` (`Error: No module named lexbrief.providers.__main__`) and `--check` is not a flag. Every reference
now points at `scripts\providers.cmd --dry-run --provider ollama`, which is the form that is both honest and
side-effect-free. Note the trap that made this worth fixing rather than tidying: plain `--no-check` *without*
`--dry-run` does write — it takes a backup and runs `registry.sync()` — so the documented way to look at a
provider had a cost the sentence didn't mention.

**The machine reported itself cold while a 4.9 GB model sat in RAM.** Ollama 0.40.18 — the build on this
laptop — spawns `llama-server.exe`; the checks were matching `ollama_llama_server.exe`, a name from an older
build. So `startup.cmd boot` step 4 said `cold`, `check --only model` stayed silent, and the RUNBOOK's advice
was to accept a model load that had already been paid. Detection moved to one platform-independent helper,
`startup.model_process()` over `MODEL_PROCESS_NAMES = ("ollama_llama_server", "llama-server")`, used by both
the boot inventory and `_check_boot_links`, with the reason recorded in the constant's comment. Two tests in
`tests/test_startup.py` drive a fake `tasklist` naming each binary and assert `state == "warm"` for both.

**Three timestamps of the same instant that did not sort together.** `lexbrief.storage.repo.utc_now`,
`sysinfo.utc_now` and `scraper.dates.utc_now_iso` all produce `2026-12-12T16:25:36+00:00`. The console guard,
`startup.py`'s bench (`measured_at`) and its check (`checked_at`) used `time.strftime(…, gmtime)` + `Z`. Same
moment, different text — and `Z` (0x5A) sorts after `+` (0x2B), so a `…Z` row is also newer to any string
comparison than the `+00:00` row written before it. The guard's first production row demonstrates it: run
`20261212T155253770448Z` has `finished_at = 2026-12-12T16:25:36Z` sitting in a column whose other rows end in
`+00:00`. All three now go through a `_utc_stamp()` / `_stamp()` that reproduces the repo shape exactly, and
`tests/test_console_guard.py` asserts the guard's stamp is the same length and shape as `utc_now()` and equals
the `runs.finished_at` it writes. (The `…Z` row on the live install stays as it was written; it is history, not
a bug to scrub.)

**A finished brief, thrown away by a style rule.** This is the expensive one, and the ledger is the reason it
is known at all:

```
15:52:53  pass 20261212T155253770448Z starts
15:59:56  provider_calls 45 · extraction · 998 tokens in, 752 out, 682.87 s · ok   → completed 16:11:39
16:11:40  provider_calls 46 · brief      · 1111 tokens in, 470 out, 493.41 s · ok  → completed 16:19:53
16:19:53  the length repair asks for the same brief again
16:25:36  console-close, 343 s into that repair
```

The two `ok` rows are one second apart at the boundary — 45 completes at 16:11:39/40 and 46 starts at 16:11:40 —
which is the *one call at a time* rule visible in data rather than asserted in prose. What the ledger cannot
show is the third call, because a killed process writes nothing: the brief was written, was outside the
300-450 band, and `generate_event_brief` let the repair exception escape. The whole function then raised,
`upsert_brief` never ran, `evt_d4a6609417f0` stayed out of `briefs`, and 1,176 s of the only model on the
machine bought nothing. Had the process survived another eight minutes it would have been worse than a wasted
call: a repair that fails with anything except a RAM refusal reaches `generate_pending`'s generic branch, and
`_store_failure` writes an `error` brief and marks the event — so a Supreme Court story would have been retired
by a word count. That is #110's disease arriving one stage further along, and the story survives today only
because the console closed first: `evt_d4a6609417f0` reads `pending` with **zero** brief rows, still briefable. The repair is now attempted inside its own `try`, its failure lands
in `raw_output.length_repair` (`from_words`, `band`, `error`, `kept_words`), its success lands there too
(`to_words`), the out-of-band brief is stored with `status='ok'`, `ai.log` says
`brief length repair failed event=… — keeping the N-word brief outside the X-Y band`, and the pass summary
carries the same key. Nothing about a brief can be lost by trying to improve it. `band` comes from
`profiles.repair_band()` — a test compares the recorded band against that function rather than hard-coding
`280/550`, so an approved voice profile moves the assertion with it. Three tests in `tests/test_ai_generator.py`
cover a refused repair, a repair that answers badly, and the no-repair-needed case that must not change shape.

**What #103 measured, once the harness actually ran.** Three completed calls from today's two passes, all ₹0,
all whole-call rates:

| Call | Tokens in | Tokens out | Seconds | tok/s, whole call |
| --- | --- | --- | --- | --- |
| `agent_runs` 45 — extraction | 998 | 752 | 682.87 | 1.10 |
| `agent_runs` 46 — brief | 1,111 | 470 | 493.41 | 0.95 |
| `agent_runs` 47 — extraction | 998 | 721 | 707.229 | 1.02 |

An earlier draft of this entry compared the brief row against November's 43.6 s cold load and concluded that
*either this laptop is 40 % slower per token or the November numbers do not transfer*. It was wrong, and the three
reasons it was wrong are each worth writing down. First, `record_call` inserts the row when the outcome
exists: `provider_calls.requested_at` is a **completion** stamp, so start = `requested_at − duration_seconds`,
and subtracting one row's `requested_at` from the next one's measures the gap between calls, not a start time.
The 1 s between 45 and 46 is the one-call rule, not a load time. Second — the practical error — the sentence
"`docs/benchmarks/` stays empty until the laptop is genuinely idle" was a claim about a tool I had not run,
about a directory I had attributed to the wrong program. `scripts\startup.cmd bench` measures the *boot path*
and writes only into `.scratch\startup-bench`; the model benchmark is `scripts\bench_deepseek.cmd`, which posts
straight to `/api/generate` and unloads the model between cases. There was an idle window — the 16:34:56Z pass
died at 17:00:45Z and the next is scheduled for 17:52:52Z — and the laptop was benchmarked inside it. Third — the
conceptual one, and the one that had been quietly excusing every inherited number in the project — the comparison
was between two machines when there is only one. See below.

| `num_ctx` | Load | Prefill (365 tok) | Generation (256 tok) | tok/s | Worst free RAM |
| --- | --- | --- | --- | --- | --- |
| 2048 | 47.471 s | 44.261 s | 154.225 s | 1.66 | **0.5 MB** (99 % used) |
| 4096 | 42.911 s | 42.970 s | 136.674 s | 1.873 | **0.2 MB** (100 % used) |
| 8192 | 37.544 s | 41.666 s | 140.244 s | 1.825 | **0.4 MB** (99 % used) |

[`bench_Latitude_20261212T171811Z.json`](docs/benchmarks/bench_Latitude_20261212T171811Z.json) for the first two
rows and [`bench_Latitude_20261212T172638Z.json`](docs/benchmarks/bench_Latitude_20261212T172638Z.json) for the
third, run four minutes later so it would finish 26 minutes before the next call was allowed to start; phases
taken from Ollama's own `load_duration` / `prompt_eval_duration` / `eval_duration` rather than inferred from wall
clock. November's numbers transfer exactly — 43.6 s load is now 47.5, 42.9 and 37.5, 1.77 tok/s is now 1.66,
1.873 and 1.825 — for a reason nobody had checked: **they were measured on this laptop.** `Win32_ComputerSystem`
answers **Latitude 5280**, `Win32_Processor` an **i5-7300U at 2 cores / 4 threads**, and RAM is 8,465,231,872
bytes, which is the machine `HARDWARE_AUDIT.md` §1 recorded on 2026-12-11 when it flagged the README's
"Latitude 5520" as an assumption. That assumption had since spread into this file and into
`MODEL_BENCHMARK_PLAN.md` as though it were an observation — "the 1.77 figure came from a different laptop, never
reproduced here" — and it was the excuse every inherited number had been given. There is no second laptop. Every
throughput figure in this project has been measured on the box that has to live with it.

The ledger's numbers still do not transfer, and that is the same sentence seen from the other side: the benchmark
column is generation, the ledger column is the whole call. Applying this file's own measured phases back to the
ledger (47 s load,
prefill at ~8.3 tok/s) leaves **1.31, 1.46 and 1.34 tok/s** for calls 46, 45 and 47. Production is not a slower
machine; it is the same machine with ~180 s of load and prefill inside every figure that gets quoted as a rate.
Hence the number to plan on: **1 tok/s per whole production call, ~1.5 tok/s for generation once the prompt is
in** — the second half of that being an estimate built from four data points, not a measurement of production.

The three facts that were not predictable at all: prefill runs at a fifth of the generation rate, so a
1,111-token brief prompt is ~135 s of work before the first word of prose exists and prompt length is a *time*
budget that no stage of this project has treated as one; `recommendation.safe` is `false` at
**2048, 4096 and 8192 alike**, because all three bottomed out at 0.2–0.5 MB available against a
`LEXBRIEF_MIN_FREE_RAM_MB = 1500` floor that is checked
*at the start* of a call and cannot see the trough; and 8192 was neither slower nor safer than 4096 — at a
365-token prompt the KV cache is allocated rather than filled, so `num_ctx` is not this machine's lever and
turning it down will not buy back the RAM. The model reports 5.64 GB resident on an 8.07 GB box that
never rests above ~4.85 GB free. `skipped_low_ram` is this machine behaving normally, not a fault to tune away.

**The boot-path bench found two bugs in itself.** Running `scripts\startup.cmd bench --json` to settle the other
half of #103 was the point of the exercise; the tool turned out to be the thing that needed measuring.
`panel_boot()` had reported `boot_seconds: null` on every run since it was written, because it started the admin
panel and then polled `/login` for 30 s against a sandbox that had no `admin.json` to authenticate against — the
panel answered 404 forever, the deadline expired, and the row recorded nothing but a `URLError`. It now provisions
its own credential into `data_root/admin` when none exists, exactly the way `init` does, and the sandbox admin is
created under the sandbox root so the live `data\admin\admin.json` is untouched and byte-identical afterwards.
The second bug only appeared once the first was gone: Flask's startup banner is written to **stdout** by
`click.echo`, so the first successful panel run produced a file beginning `* Serving Flask app
'lexbrief.admin.panel'` and nothing downstream could parse the JSON. The banner is redirected to stderr, where
Werkzeug already puts its access log. With both fixed the panel boots in **0.548 s** (6.2 ms median request,
13.9 ms slowest of ten) where it previously spent 30 s producing a null. Note that `panel_boot` uses port 8794,
not the live `admin_port` of 8790 — it is a separate listener on purpose, and it is worth knowing which one you
are looking at when you read a report.

Fixing that introduced a hazard one line away, and it is worth naming because it was invisible until the fix made
it reachable. With no `database` argument, `panel_boot` fell back to `PROJECT_ROOT / "data"` — the live tree — so
the new sandbox-admin provisioning would have written a `bench` admin into `data\admin\admin.json`'s directory and
pointed `serve()` at the production database, in the one function whose docstring promises it cannot touch either.
Nothing in the repository reaches that branch (`bench()` calls it only when the copy has bytes), so the correct
change was to refuse rather than to invent a safer live path: no `database` now returns
`error: "refused: panel_boot needs a sandbox database copy to run against"` and touches no environment variable.
Verified live as well as in tests — `data\admin\admin.json` is still the one-admin file it was, last written
2026-11-12, and no `bench` credential exists anywhere outside `.scratch`.

Two runs of the whole boot path, twenty minutes apart, on a machine that was otherwise idle: command cold starts
0.106 / 0.106 / 1.263→1.372 / 0.204 s, DB copy 0.399→0.358 s, connect+query 0.009→0.007 s, `quick_check`
0.065→0.072 s over a 35.52 MB database, total wall 43.4 s→13.8 s (the difference being the panel's 30 s timeout,
not any change in the boot path). `-X importtime` says where the 1.26 s of `path` goes: 1,441 ms cumulative for
the orchestrator import, of which `lexbrief.ai.client` is 846 ms and **`requests` alone is 839 ms — 58 %** — with
`bs4` at 207 ms. That is a constraint worth stating plainly rather than acting on: the platform is allowed one
HTTP dependency, and it pays for it in every cold start. Artifacts are in
[`docs/benchmarks/`](docs/benchmarks/) — `boot_Latitude_20261212T170829Z_before_the_panel_fix.json` and
`boot_Latitude_20261212T172001Z.json`, named so the difference between them is visible in the file list. The docs
that told the reader `startup.cmd bench` writes `docs\benchmarks\bench_….json` have been corrected in RUNBOOK §6.1,
MODEL_BENCHMARK_PLAN and TODO; that single conflation is the reason #103 sat open.

**Tests.** `tests/test_ai_generator.py` 17 passed, the generator-dependent suites
(`test_orchestrator`, `test_evaluation`, `test_ai_gateway`, `test_ai_prompts_client`, `test_failure_injection`,
`test_cli`, `test_pipeline_cli`, `test_jobs`) 150 passed, and `test_console_guard`, `test_startup`,
`test_providers`, `test_maintenance` 167 passed — eight new tests this entry, all in under 20 s each.
`tests/test_startup.py` was re-run after the `panel_boot` changes and passes 66/66 in 10.77 s, including two new
tests: `test_panel_boot_brings_its_own_admin_to_the_sandbox` stands up a real HTTP server, asserts the sandbox
admin appears and the live one does not, and asserts the row now carries a `boot_seconds` instead of a null;
`test_panel_boot_refuses_without_a_sandbox_copy` asserts the refusal row, that nothing listens on the probe port,
that no live data root is created, and that a call which refused to run also left every `LEXBRIEF_*` variable
exactly as it found it. One older
assertion had to move with the code: `test_check_assembles_only_the_sections_asked_for` still expected
`checked_at.endswith("Z")` after `_stamp()` was changed to the `+00:00` offset form that sorts alongside
`runs.started_at`. The full suite re-run is on an idle machine, per the note at the top of TODO.

## 2026-12-12 — Phase 8: one honest deferral, repeated 38 times, and the machine that was fine the whole time (#102)

The last brief on this install was **16 h 42 m** old. Ollama was answering `/api/tags`, `deepseek-r1:latest`
was installed, and 2,400 MB was free. The provider row explained itself:

```
state   FREE_BUT_QUEUED
detail  ollama is FREE_BUT_QUEUED: last real attempt at 2026-12-12T12:42:10+00:00: deferred — extraction
         · ollama is FREE_BUT_QUEUED: last real attempt at 2026-12-12T12:11:04+00:00: deferred — …
```

The phrase *last real attempt* appeared five times in one 400-character column. That is the whole bug in one
string: a call the gate refused to make was recorded as having been made, and the record of the refusal was
the reason the next call was refused. #102 broke the queue, the ledger and the renderer on purpose — 36 cases
in `tests\test_failure_injection.py` — and each break below was in the code before it, not a hypothetical.

* **A call that never reached the provider is not a call.** `GatewayResult` gained one field, `reached`, and it
  is the only thing that decides whether the ledger may move. A gate block or a gate timeout now leaves one
  `agent_runs` row (`deferred` / `queued`, `reached = False`) and nothing else — no `provider_calls` row, no
  state change, no moved `updated_at`. `_record` guards `registry.record_call` behind `if result.reached:`,
  and the three places that set it false are named in tests rather than inferred from a traceback. The old
  behaviour is still on the record: the last completed pass, `20261212T123458224797Z`, reports
  `briefs: requested 2, failed 2, skipped_low_ram 0` in **10.3 seconds** — no call takes 5 seconds, so nothing
  was asked and two stories were marked as answered badly.

* **A latched provider reopens by itself.** `_refresh_stale_state()` runs at the top of `_provider_gate`,
  before the database lock, for a queued or unchecked `ollama` row older than `retry_in_minutes`: it re-derives
  the state from a real probe and applies it through `registry.apply_check`, so one interval buys one probe
  rather than one probe per call. The default probe is `checks.check_provider(..., allow_network=False)` —
  loopback and a RAM read. Live on a copy of this machine's database, with `socket.socket.connect` wrapped to
  record every host: the latch cleared and hosts touched were `['127.0.0.1', '::1']`.
  `FREE_BUT_QUEUED @ 12:42:10` became `FREE_AND_AVAILABLE @ 14:06:50`, detail
  *"http://localhost:11434 is answering with 1 model(s) installed; 2613 MB free. One call at a time, ₹0."*
  A probe that cannot answer changes nothing, which is tested with a probe that raises. (That measurement called
  the refresh directly, over a row the test had stamped by hand — which is precisely the shape that hid the
  fifth defect recorded below.)

* **"Could not try" and "the model answered badly" were the same row.** `generate_pending` had one generic
  exception branch, so a deferral wrote an `error` brief and marked the event `failed` — and since
  `pending_events` selects `status='pending'`, a busy laptop retired the story permanently. `GatewayDeferred`
  now has its own branch: no brief, no event status change, a `deferred` counter, and the pass stops there,
  because the cause is the machine and the next event would meet it again. `scripts\maintenance.cmd` carries
  the repair for the history already written: on the copy it returned `evt_d4a6609417f0` and
  `evt_86729b02c284` to `pending` and removed their placeholder briefs `brf_c00bcc3b45d9` /
  `brf_8c78e4c5c847`, while leaving the four genuine `InvalidModelOutput` failures untouched — and a second
  pass found nothing, which is what idempotent means.

* **38 parked rows for 3 requests.** A queue job is now keyed by `(kind, item, prompt)` through
  `queue_job_id()`, and `jobs.create`'s conflict clause keeps the backoff a caller was given
  (`run_after = CASE WHEN excluded.run_after = '' THEN jobs.run_after ELSE excluded.run_after END`) instead of
  resetting it to now. Grouping the live `model.*` rows on the copy by that key: 19 + 18 + 1 = **38 rows,
  3 distinct requests**. Enqueuing one sample twice produced **one row**, `job_model_5df66e50d615723a7a88c696`,
  equal to the id the pure function predicts.

* **A `failed` run row that says nothing.** **38** `runs` rows had a bad status and an empty `error` — 22 with
  `status='failed'`, of which 20 are `run-journalist` and 2 `generate-briefs` (the two rows the plan had
  already noticed), plus 16 `run-journalist` rows at `partial`. `orchestrator` now fills `runs.error` from the
  per-event reasons, and an invariant guard
  writes *"status=X with no reason recorded (requested …, failed …)"* if a stage ever loses its message again;
  `deferred` became a run status of its own so a busy laptop no longer reads as a broken generator. Passing the
  38 silent rows back through the guard on the copy produced, e.g.,
  *`scrape: status=partial with no reason recorded — the stage kept its numbers and lost its message`*, and the
  CLI line that a failed pass now prints reads
  *`2 event(s) stayed pending — the model was not asked: ollama is FREE_BUT_QUEUED | 1 event(s) failed — evt_demo_b: ValueError: bad json`*.

* **A render killed between the first byte and the rename leaves no card.** The PNG goes to
  `<name>.part` and is `os.replace`d only after `image_facts_from_bytes` proves it is a PNG of the size the
  template asked for — so a half-written file measures `0x0`, is skipped by `library.untracked_files`, and
  raises `LibraryError` if anything tries to register it. `scripts\creative.cmd` refuses a wrong-size render
  (*"measures 7x7"*) and non-PNG bytes (*"not a PNG"*) *before* the write, and an exhausted laptop defers
  (*"below the 256 MB floor"*) rather than starting a browser it cannot feed.

* **A ledger write killed halfway is healed by the same call.** `verify_claim` links, then updates the claim,
  on an autocommit connection; killed in between, the claim stays `unverified` with its links present, and
  re-running the verb reaches the same status without doubling the ledger (links dedupe on claim + citation +
  locator). Tested by patching `link` to do its work and then raise `OSError`.

**The repair then ran itself, unattended, on the live database.** `data\reports\journalist\20261212T135253623034Z.json`
— the hourly pass at 13:52:53Z, with the fixed tree in place — carries:

```
"events": { "checked": 2, "requeued": 2, "briefs_removed": 2,
  "notes": [ "evt_86729b02c284: returned to pending at 2026-12-12T13:52:53+00:00 — its only brief
             (brf_8c78e4c5c847) said GatewayDeferred, which means the model was never asked", … ] }
```

Both faces of `scripts\maintenance.cmd` were then driven against a proper (backup-API) copy of that same live
content with one candidate put back into it. `--dry-run` printed *"events: 1 event(s) would return to pending —
their only brief records a deferral, not a failure"* and changed nothing; the applying run printed *"events: 1 of
1 deferral-retired rows back to pending, 1 placeholder brief(s) removed"* behind its own
`lexbrief-20261212T142917006690Z.db`; the next `--dry-run` had no events line at all, and the event read
`pending` with zero brief rows. That is the promise working without anyone pressing anything, and it produced
the last finding of this entry, which is about the *verification* rather than the code. `.scratch\phase8-verify\lexbrief.db` had been made by
copying `data\lexbrief.db` — and **a file copy of a WAL-mode database is a copy of the last checkpoint, not of
the database.** The live main file was last written at 18:12 local, which is 12:42:10Z — the exact minute the
pass *before* that one ended and checkpointed — while the 13:52:53Z writes went to `lexbrief.db-wal` (144,232
bytes, mtime 19:22 local), which the bare copy never saw. So
the first copy honestly showed two burned events and a latched provider, the repair was applied to it, and a
second copy taken through the SQLite backup API showed both events already `pending` with no briefs at all — the
same question, two different "current" answers. `lexbrief/backup.py` and `restore.py` have always gone through
`backup()` for exactly this reason; measuring the difference turned it from a rule into a fact. Current live
residue, read off that folded copy: 2,511 `pending` events, 4 `failed` (all four genuine `InvalidModelOutput`,
correctly left alone), 34 briefs, **38** parked `model.*` jobs grouping to 3 requests, and **38** `runs` rows
with a bad status and an empty `error` — 22 `failed` (20 `run-journalist`, 2 `generate-briefs`) plus 16
`partial`. The 13:52:53Z row is itself still `running` against a PID that no longer exists; its own maintenance
pass found 0 stuck rows because `run_grace_minutes` is 180, so the next one marks it `abandoned` and gives it a
sentence.

**The fifth defect was found by driving the repair the way a pass does, and it made the second promise inert.**
The live row still read `FREE_BUT_QUEUED @ 12:42:10Z` after the `reached` fix, and that part was honest —
`agent_runs` stops at 12:42:10Z for the same reason, because no pass had reached the AI stage since: the
13:52:53Z scheduled pass was terminated in its opening seconds (report written 19:22:53 local, all three stages
still `pending`) and the 14:34:56Z one during its briefs stage, both with the same Task Scheduler
`Last Result` recorded below. What was not honest was what happened when `.scratch\phase8-cli\reopen_latch.py` drove the reopen on a
copy: re-stamp the row to `FREE_BUT_QUEUED @ 12:42:10Z`, build the gateway, ask — and **nothing probed**. The row
read `updated_at = 14:32:30Z`, which is the minute the gateway was built, obtained **without a single socket being
opened**. A latch that ages 0 minutes cannot expire, so `_refresh_stale_state()` — the thing written to expire it
— was unreachable in production while passing every test that exercised it. The culprit was
`ProviderRegistry.sync()`: its `UPDATE` branch stamped `updated_at = now` on **every** existing row
unconditionally, and `gateway_for()` calls `sync()` on a process's first gateway
(`lexbrief\ai\gateway.py:765`), which is exactly once per pass, at its start. Every pass therefore re-aged the
whole catalogue to its own start time and then read that as a fresh observation of a route it had never probed.
The unit tests could not see it because they call `sync()` once on a fresh database and then probe; nothing built
a gateway over a row that already carried history.

`sync()` now reads the stored row first and skips the write whole when nothing it owns has changed — label,
capability, cost model, `manual_only`, `setup_hint`, and the declared `state`/`detail` when the catalogue
declares one. A bookkeeping sync is not an observation, and `updated_at` keeps meaning "the last time anything
real happened to this route"; `updated` now counts rows whose *declaration* changed, not rows it touched.
`tests\test_providers.py::test_sync_is_idempotent_and_keeps_observations` changed from asserting
`updated == len(CATALOGUE)` to asserting `updated == 0`, because the old expectation was the bug written down as
a spec, and `test_a_resync_does_not_make_a_latched_provider_look_fresh` plus
`test_building_a_gateway_does_not_make_a_latched_provider_look_fresh` (which drives it through the gateway, the
way production does) hold the new behaviour. Re-measured on the same folded copy, restamped to
`FREE_BUT_QUEUED @ 12:42:10Z`: the probe fires, `socket.socket.connect` records
`hosts = ['127.0.0.1', '::1']` and nothing else, the row reads
`FREE_AND_AVAILABLE @ 14:35:08` — *"http://localhost:11434 is answering with 1 model(s) installed; 4071 MB free.
One call at a time, ₹0."* — and the call that then goes through **does** reach the model, so it is allowed to
move the state again: 55.2 s, `reached: True`, status `invalid`,
`TEMPORARILY_UNAVAILABLE @ 14:36:08`. Latch opens on a real probe; state moves on a real call. Both halves, on
the machine's own data.

**Two scheduled passes ended mid-stage, and the code they left behind is not a LexBrief bug.**
`schtasks /query /tn "LexBrief Journalist" /fo list /v` reads `Last Result: -1073741510` —
`0xC000013A`, `STATUS_CONTROL_C_EXIT`, the same value §7's table already calls "the process was terminated
(Ctrl+C/logoff)". The task is registered `Logon Mode: Interactive only` and runs
`cmd /c C:\LexBrief\scripts\run_journalist.cmd` in the owner's own session, so a console event in that session
ends a pass wherever it happens to stand: the 13:52:53Z one was killed in its opening seconds (report written
19:22:53 local, all three stages still `pending`) and the 14:34:56Z one at 14:43:17Z, seconds after it took
`generate.lock`, with `scrape: partial` (13 sources, 189 stored, 401 s) and `process: ok` (15 new, 14 events)
already written and `briefs: pending` forever. Both left the residue this task is about, and both are handled by
it rather than by a person: the 14:34 pass's own maintenance reclaimed the 13:52 pass's scraper lock (`locks+1`,
*"recorded process is gone or the PID has been recycled"*), and the stale `generate.lock` plus the two `running`
rows go the same way — the lock on the next pass, the rows at the 180-minute grace. What this does *not* buy is a
second concurrent model call: the lock is the only thing standing between a killed pass and two calls, which is
why an aborted pass must be left to the schedule rather than restarted by hand. The fix for the exposure is
#103's, not #102's: a pass that can be ended by a console event should not be the production path.

**Nothing in this task wrote to the live database.** `data\lexbrief.db`'s main file stayed
`2d56788e35298b48125da23b9a9fe9f8d1b8e789fa957376db8bb8b1c2ca3e99` through every command here — stated with its
limit now attached, because the two paragraphs above are precisely the case where that hash does *not* mean the
database is unchanged: the 14:34:56Z scheduled pass really did write (15 articles, 14 events, in WAL), and this
task did not. The copy also got one
**unmocked** brief, because a suite that only injects failures proves nothing about the case it was written to
protect: `evt_ba4dcdc09b34`, 783.4 s, `OllamaError: prediction aborted, token repeat limit reached` — the model
was reached, so the event went `failed`, `brf_3982a53fa84f` was stored with status `error`, one `provider_calls`
row was written and the provider state moved. `deferred: 0, failed: 1, aborted: ""`. That is the distinction
the whole task exists to keep, in both directions, on real output.

Documented as [RUNBOOK §7, *What a failure leaves behind*](docs/RUNBOOK.md), with four changed rows in the
recovery table — a `deferred` brief stage, a provider that has read `FREE_BUT_QUEUED` for hours, a `failed`
run row that says nothing, and a pass whose `Last Result` is `0xC000013A` — plus §5.16's maintenance repair
spelled out with the ids it moved.

## 2026-12-12 — Phase 8: sixteen backups, no way back, and a read-only open that still wrote to the folder (#101)

`data\backups` held sixteen SQLite copies — 566,759,424 bytes, ~35 MB each — and nothing in this platform
had ever read one back. A backup nobody has restored is a file whose only proven property is that it exists.
Three findings, in order of how much they would have cost:

* **`lexbrief/restore.py` — the recovery path, and `scripts\restore.cmd` on top of it.** `describe` reads the
  folder; `inspect_copy` opens one copy and reports `quick_check`, its tables and its row counts; `rehearse`
  is the one that matters — rebuild a copy through the online backup API into a temp file, `quick_check` it,
  open it through the app's own `connect()` so the real schema initialisation runs, and read two panel counts
  out of it; `restore` plans the swap and refuses to perform it before it has copied what it is replacing.
  `snapshot_credentials` / `verify_snapshot` cover the second gap: `data\admin\admin.json` — the file from
  #100 — had no second copy anywhere, on or off the machine. Four rules, each because the obvious
  implementation breaks something: nothing is overwritten before it is copied; a copy is read before it is
  restored; the database must be *closed*, proved rather than hoped; and an off-disk copy of a secret is an
  off-machine copy of a secret, so a OneDrive target is refused until `--cloud-acknowledged` says otherwise.

* **`file:?mode=ro` does not make an open read-only on a WAL database.** Found while writing the test that
  was supposed to prove the drill leaves the folder alone: `show` created `-shm` and `-wal` beside the copy it
  was inspecting. Probed directly (`.scratch/probe_ro.py`): a `mode=ro` open of a WAL-mode file creates both
  sidecars; `mode=ro&immutable=1` reads the same rows, answers `journal_mode = delete`, changes no mtime and
  leaves the directory untouched. But `immutable=1` is a *lie* when a log still holds pages, so
  `_open_for_reading` now splits: immutable when the copy is self-contained, a staged copy of main file +
  `-wal` + `-shm` into a temp folder when it is not — complete *and* harmless, which is the combination the
  first two attempts each got half of. The same route reads the source of a `drill` and of a `restore`, so
  proving a copy no longer dirties it. On the live install: `list`, `show` and `drill` as separate processes
  changed exactly one file in `data\backups` — `last_drill.txt`, which is the documented record — across an
  eighteen-entry hash-and-mtime diff.

* **A written-to `-wal` is a trigger, not a verdict.** The first version refused to swap while one existed,
  which is wrong twice over: a process that dies leaves a log behind with nobody holding it, and the refusal
  then fires on the healthy case. `restore` now asks the database itself — `BEGIN IMMEDIATE`, refuse only on
  *"database is locked"*, name the panel or the scheduled task to stop — and a dry run never probes at all,
  because the probe is a write-capable open that can fold a `-wal` into the main file on last close. Two
  tests hold the line: a same-process `BEGIN IMMEDIATE` holder (dry run describes, `--apply` refuses) and a
  child process that commits, writes a sentinel and is then killed, leaving its log behind (no refusal, and
  the swap is safe).

* **The copies were twelve hours behind the database, by design.** Every `backup` call in this platform hangs
  off an action that might destroy something — approve, reject, a CLI write — and the journalist pass does
  none of those, so a day of events, briefs and claim rows lived in one file. `lexbrief/backup.py` gained
  `backup_if_stale` (`STALE_AFTER_HOURS = 20`, `MIN_FREE_MARGIN_BYTES = 32 MiB`) and `scripts\run_journalist.py`
  calls it before the pass, wrapped so that a copy which will not fit on the volume can never fail the day's
  journalism. Age rather than event, because an unconditional copy per run at hourly cadence would burn the
  `KEEP = 14` rotation through fourteen hours and call that a week of history. `_prune` also deletes a copy's
  `-wal`/`-shm` with it: on this install the newest copy had a pair left by an earlier script that opened a
  backup through `Repository` (which turns WAL on), and a pruned database that leaves its log behind is a file
  no listing shows and no restore reads.

* **Two things the command line taught about its own tests.** `argparse._print_message` ends in
  `file = file or sys.stderr`, so a fake stdout that happens to be an *empty list* is falsy and `--help`
  silently lands on the other stream — the capture helper now defines `__bool__`. And the aligned label field
  is 22 wide, while `restore`'s step *"write and check the staging copy"* is 32, which printed
  `…staging copyC:\LexBrief\…`; that was visible on the real screen, not in any assertion, and `_say` now
  buys an overlong label a space instead of a collision.

* **Verified against this machine's own data, and against a copy of it.** `data\lexbrief.db` stayed
  `2d56788e35298b48125da23b9a9fe9f8d1b8e789fa957376db8bb8b1c2ca3e99` (36,970,496 bytes) through every command
  in this entry. `status` reported `gap a restore loses 48,131 s (13 h 22 m)`; `show` of the newest rotating
  copy reported `quick_check ok`, 26 tables, `events=2429 … media_assets=5` and `absent tables publications,
  analytics_observations` — that copy predates Phase 6 and 7, which is the sentence an owner needs *before*
  agreeing it is the right Tuesday. `drill` took 1.6 s: rebuilt 33.9 MiB, `quick_check ok`, and the app read
  **2392 pending events and 28 pending publications** out of the rebuilt file. Then the swap was rehearsed for
  real against a **copy** of the live database with the CLI redirected through `LEXBRIEF_DATA_ROOT` /
  `LEXBRIEF_DB_FILE` / `LEXBRIEF_BACKUPS_ROOT`: safety copy taken first, staging file verified, live file
  replaced 36,970,496 → 35,569,664 bytes with `events` 2546 → 2429 exactly as the dry run predicted, previous
  kept as `lexbrief.db.before-restore-…`, no sidecar left, and the app opened the result. One orphan `-wal`/
  `-shm` pair from the pre-fix script was deleted, with the copy's own SHA256 re-checked as unchanged
  (`2f540e2f92a0e995…`) — a 0-byte log holds no page, and Windows refusing an in-use delete was the lock test.
  Pressing `restore --apply` on the owner's real file is deliberately still unwritten.

`tests\test_restore.py` (42) and `tests\test_restore_cli.py` (46) cover it — the new suite asserts the eight
verbs' exit codes one by one, whole-tree hashes before and after each of the three write verbs, `--json` as
one object with the refusal sentence repeated on stderr, a transport bomb armed across all eight verbs, and
the authenticator seed searched for in both streams in text and in JSON. Documented as
[RUNBOOK §5.16](docs/RUNBOOK.md); `admin.json`'s "no backup anywhere" line in §5.2 and §7 is now a route
rather than an apology.

## 2026-12-12 — Phase 8: the credential file was readable by everyone, and the fix then locked the owner out (#100)

The security pass started as a read-through of the panel and ended with the only copy of this
machine's authenticator secret. `data\admin\admin.json` — admin id, PBKDF2 hash, and the TOTP
secret that is printed exactly once, ever — carried an NTFS access list that gave
`BUILTIN\Users` and `NT AUTHORITY\Authenticated Users` read access. Not a hypothetical exposure:
`icacls` said so, and any local account or any service running as one could open it.

* **`lexbrief/privatefile.py` — new, and the single writer for every secret-shaped file.**
  `os.chmod(path, 0o600)` was the protection three writers believed they had applied. On Windows
  that call sets or clears the *read-only attribute* and discards the rest; the file keeps whatever
  access list its directory grants. The honest summary of the old code was already in
  `distribute/credentials.py` as a comment — *"Windows ignores the mode bit; the gitignored data
  directory is the real protection"* — and ignoring a directory in version control is a publishing
  choice, not an access control. The module now does the thing that works: `icacls <path> /grant:r
  *<SID>:F`, then `/inheritance:r`, then a read-back, then `/remove:g` for anyone still named,
  with the grant made to the security identifier (no shell quoting, survives a rename) and the
  check accepting the resolved account name `icacls` prints back. POSIX keeps the mode bit, which
  is real there, but sets it *before* the bytes: create with 0600, write, atomic replace. All of
  `admin/auth.py`, `distribute/credentials.py` and `analytics/searchconsole.py` now go through it,
  so no writer has to remember.

* **Then this module became the outage, and that is the more useful half of the entry.** The first
  version's `write_private` did `temporary.write_text("")`, `protect(temporary)`,
  `temporary.write_text(secret)` — and on this machine the second write raised `PermissionError`,
  leaving an unreadable `admin.json.part` inside the credential directory. The cause is a rule
  `icacls`'s own output does not advertise: **inside a directory whose inheritance has already been
  stripped, a new file arrives with *explicit* entries** for the owner, `BUILTIN\Administrators`
  and `NT AUTHORITY\SYSTEM`. `/inheritance:r` therefore finds nothing to drop, the old code
  concluded the tightening had failed, and called `/reset` — which, with no inheritable entry above
  it, produced an **empty DACL**. An empty DACL is not "no other principal"; it is *nobody*, owner
  included, and `icacls` prints the path with nothing under it, which an `all(... for ... in [])`
  reads as a clean bill of health. Reproduced with `.scratch/phase8-security/probe_acl.py`, the
  machine repaired first, then rewritten: `[]` and `None` are now different facts (`unreachable
  (its access list holds no entry at all)` is a state `is_protected` refuses), extra principals are
  removed **by name** rather than reset away, every `_reset` re-grants the owner *before* switching
  inheritance back on, and a protection step that fails leaves the caller's file intact and no
  `.part` behind. `protect` can still end with the file *inherited* — a weaker permission, and
  better than a credential nobody can open.

* **The grant reaches the directory too.** A file nobody else can read is still a file anybody in
  `BUILTIN\Users` can *delete* if the folder accepts writes, and deleting `admin.json` is its own
  outage. So a directory `write_private` has to create is narrowed before the first secret lands in
  it, with `(OI)(CI)F` rather than `F` — and on POSIX a directory takes `0700`, not `0600`, because
  a directory at 0600 cannot be entered. A directory that already exists is left as its owner set
  it; that change belongs to a named command, not to a write.

* **And `status` now names the level this module cannot reach, which is where it found one bug.**
  The same reasoning applies one floor up: `C:\LexBrief\data` carries
  `NT AUTHORITY\Authenticated Users:(I)(M)`, and `(M)` includes *delete child* — any local account can
  remove `data\admin` whole no matter how tight that folder's own list is. So `status` prints a third
  line for the parent, whose advice is `protect --parent` rather than `protect` (telling an owner to
  run a command that would not change the reported line is how advice stops being read), and
  `protect --parent` narrows `data` when asked and never otherwise, because that folder also holds the
  database and all fourteen backups. Wiring the flag surfaced the defect in the sweep that already
  existed: `_cmd_protect` called `privatefile.protect()` on the credential **directory**, which on
  POSIX is `chmod 0600` — a mode that keeps others out by keeping everyone out, since a directory
  needs the traverse bit to be entered. The sweep now dispatches on `is_dir()` to
  `protect_directory()`, and the test asserts the pair per path rather than a list of names, so a
  folder routed through the file rules fails with its own name in the message.

* **`lexbrief-admin protect` — new verb, and `status` now reports what protects each path.**
  `status` prints `access` for `admin.json`, `directory` for `data\admin` and `parent` for `data`,
  taken from `acl_state()` — which only ever *reads*, because task #48's diagnosis was a status
  check that quietly rewrote things — and appends the advice line naming the verb that would change
  each one (`protect`, or `protect --parent` for the level above), so a line an owner cannot act on
  never appears. `protect` sweeps the directory and every `*.json` in it, prints one line per path,
  and exits non-zero if anything it was asked to tighten is left broad. Neither prints a value from a
  credential file. The
  exposure that started this was closed on the live install before any of the code landed, and the
  file's SHA256 (`a9117714708a4281c9e4b2361d636b5e637a189fa5edb3da8ca948e17d9b6dfa`) is unchanged
  across `protect` running twice.

* **`admin/auth.py` — a TOTP code now counts as spent.** `totp_step()` returns the counter it
  matched, `record_totp_step()` keeps the last accepted one in `data\admin\totp_seen.json`, and a
  replay raises `ReplayedCode`: refused, explained on the login page as a code that was *already
  accepted*, and deliberately **not** tallied against the five-failure lockout. A wrong answer and
  a spent answer are different mistakes, and only one of them is a guess.

* **`admin/panel.py` + templates — a pack that cannot be opened is a 404-shaped answer, not a 500.**
  `SocialError` from the pack readers becomes a redirect to the list page carrying `?msg=&level=`,
  which is where the flash came from; so the three cases that used to render a stack trace or loop
  are pinned: an anonymous visitor gets `/login` with no error text attached, a same-endpoint
  redirect answers a plain-text 404 instead of looping, and `?level=` cannot name a class or open
  an attribute (`level=%22 onload%3Dalert(1)…` renders `class="flash ok"`), with the message cut at
  400 characters. `@app.errorhandler` has to *return* a response — `abort(404, …)` inside one still
  produced a 500, which is how a missing pack file reached the owner as a traceback.

* **`deploy.py` — the brief id is validated before it reaches a shell.** `LEXBRIEF_DEPLOY_MODE=git`
  and `custom` interpolate `{brief_id}` into a string run with `shell=True`, and nothing checked
  the id on its way in: `SAFE_BRIEF_ID` now rejects anything outside letters, digits, dot,
  underscore and dash, for **every** mode that builds a command rather than only the two that
  interpolate today, and the check runs after the `none` short-circuit so an unusable id with
  nothing configured stays an anomaly to notice rather than a deployment failure to report.

* **Swept the rest of the tree, and it was clean enough to say so.** No secret-shaped literal
  anywhere in `lexbrief/` or `scripts/` (the one match was a throwaway password in
  `scripts/smoke_test.py`); `data/`, `.scratch/` and `.sandbox/` are all gitignored; the TOTP
  secret reaches stdout at `setup` and nowhere else, never the action log; and `shell=True` exists
  at exactly two call sites, both of which now take only owner-configured text plus a validated id.
  What the diagnosis left behind in `.scratch/phase8-security` is two named scripts — `probe_acl.py`
  and `probe_child_acl.py`, which reproduce the two NTFS facts this entry rests on — and nothing else;
  the throwaway data root, the `.part` orphans and the intermediate scratch are deleted, and
  `find . -name "*.part"` over the tree returns empty.

* **`tests/`** — `test_privatefile.py` (26) grew a stateful `FakeIcacls` that applies the switches to
  an access list per path rather than replying to each call from a script, because the state this
  module exists to avoid is one a canned reply would have to remember by hand; plus two live
  Windows tests that replay the failure against real NTFS, including the hostile-parent
  precondition asserted rather than assumed. `test_deploy.py` (40, new) parametrises 10 hostile ids
  across 3 modes. `test_admin_cli.py` (17) covers `protect`'s sweep order and its directory/file
  routing, `protect --parent`'s opt-in boundary, `status`'s read-only promise and the advice lines. `test_admin_panel.py` and `test_admin_auth.py` carry the flash and
  replay cases. `.scratch/phase8-security/live_panel_check.py` drives the real panel over
  `127.0.0.1` against a throwaway data root: 23 checks, all passing, ending with a credential
  rotation inside an already-tightened directory.

* **Written down where a panicking owner will read it.** `docs/RUNBOOK.md` §5.2 carries the ordering
  rule, the `protect`/`status` verbs and a recovery block for a file whose access list went empty —
  starting with *do not run `setup`*, because the file still holds the only copy of the secret; two
  new rows in the §7 table for `access unreachable` and a `PermissionError` on a credential write;
  the §9 tree names `totp_seen.json` and `search_console_oauth.json` and says plainly that being
  gitignored is not an access control.

## 2026-12-12 — a login refusal that belonged to the clock, not the password (#48)

*Diagnose and fix admin login* turned out to be three different things wearing one symptom. One
of them is a step on the machine and stays the owner's: `sc query w32time` still reports
**STOPPED** here, `docs/HARDWARE_AUDIT.md` §3.1 measured this clock up to 30 days behind real
time, and `data\admin\admin.json` holds a TOTP secret — so while the clock is wrong, RFC 6238
(±1 step of 30 seconds) refuses every correct code and no change to this repository can fix
that. The other two were code. The visible one: the lockout is a wall-clock span stored in
`data\admin\login_state.json` and was honoured **without any ceiling**. A lock written before a
clock correction read back as a wait of about 43,200 minutes — the number a 30-day skew produces,
which is the arithmetic `HARDWARE_AUDIT.md` §3.1 measured on this machine — so the login page
would print "Try again in 43201 minute(s)" and leave no way in that did not begin with a password
reset. Today's install happens to hold no lockout file at all, so this is the defect as it would behave
rather than a screenshot of it; the new tests construct the 30-day record instead of waiting for one.
The worse one was found while reading the lockout code: a credential file that exists but cannot be
parsed was indistinguishable from a missing one, and every surface then told the owner to run
`setup` — which overwrites `admin.json`, and its TOTP secret is shown exactly once, ever.

* **`lexbrief/admin/auth.py`** — `lock_status()` now separates the wait that is enforceable from
  the wait that cannot be. Anything up to `LOCK_SECONDS` (15 min) is honoured; a stored
  `locked_until` further out than `LOCK_CEILING_SECONDS` (twice the lock, the new constant) can
  only be the residue of a clock jump, so it is dismissed and reported as `discarded` instead of
  enforced — and since five failures can never produce a longer lock than the lock itself, the
  cap cannot hide a real one. `lock_remaining()` is capped at `LOCK_SECONDS` on the way out, so
  the panel, the CLI and `LockedOut` can no longer quote a number the policy never issued. The
  impossible record is deliberately **left on disk**: ignoring it already neutralises it, and a
  page that rewrote it could only apologise once for a clock that is still wrong.
  `register_failure()` reads the same rule, so a bogus lock no longer swallows the attempt that
  arrives under it — the failure is tallied against a fresh count and the fifth one still locks.
  New `machine_clock()` returns the UTC reading the login page prints, because the clock is now
  the first thing to check rather than the last thing anyone thinks of.
* **`_load_state()`** — a state file that is truncated, hand-edited, a JSON list, or holds
  `"failures": "many"` / `"locked_until": "NaN"` used to raise `ValueError` **from the read path
  on `GET /login`**, which is the same failure class as the ceiling bug: a broken counter turning
  into an unreachable panel. Unparseable and non-finite values are now a clean slate, and a
  negative failure count is clamped rather than trusted.
* **`lexbrief/admin/panel.py` + `templates\login.html`** — the login page states the machine's
  clock in its own words under the heading, and shows a warning naming a dismissed lockout with
  the hours it asked for and the reason it was ignored. The "too many failed attempts" line still
  appears for a lock that is real, and now cannot exceed the lock's own length.
* **`lexbrief/admin_cli.py status`** — prints `clock reads <UTC>` always, and a `skew` block when
  a lockout was dismissed, so the one command that is safe to run while locked out says whether
  the next thing to fix is the clock or the password.
* **`credential_problem()` — the second login trap, and the nastier one.** `load_credentials`
  answers "give me usable credentials" with `None` for a *missing* file and for a *damaged* one, and
  everything downstream read that as "no admin is configured": the login page told the owner to run
  `scripts\admin.cmd setup`, `serve` refused to start with the same advice, and `setup` guarded only
  on `load_credentials() is not None`. So following the panel's own instruction **replaced
  `admin.json`** — new admin id, new authenticator secret, old secret unrecoverable because it is
  printed once, at creation — and a truncated write or a stray hand-edit is enough to trigger it.
  `credential_problem()` now names the damage ("it is not valid JSON", "it holds a JSON list, not an
  object", "it names no admin id", "it holds no PBKDF2-SHA256 password hash", "it cannot be read
  (Permission denied)") **without quoting the file**, so the phrase is safe to print and to append to
  `actions.jsonl`. The page separates the two states, `setup` refuses without `--force`, `serve`
  refuses, `status` says *exists but*, `reset-password` no longer hints that a reset can rescue it,
  and `authenticate` reports the damage instead of borrowing the generic message.
* **`load_credentials()` itself** — stopped accepting an `admin_id` of spaces, which the new
  distinction exposed. `create_admin` forbids such an id and the login form strips what it is typed,
  so a whitespace id can never be signed in with; the loader and the diagnosis now use one rule
  instead of disagreeing about what a usable credential is.
* **`tests/test_admin_cli.py`** — new, because `lexbrief-admin` had no suite of its own at all: the
  setup guard, the reset path and the exit codes were reachable only through the panel's tests. Eight
  cases pin them, including that each refusal leaves the damaged file byte-identical on disk and
  starts no server.
* **A documentation claim that was false.** `TODO.md` said the elevated clock commands were
  "in `docs/RUNBOOK.md`". They were not — `grep w32tm docs/RUNBOOK.md` found nothing, and only
  `HARDWARE_AUDIT.md` named the stopped service. §5.2 now carries `w32tm /query /status`,
  `net start w32time` and `w32tm /resync /force` with the elevation note, and §7 gained an
  **Authenticator code refused** row that says explicitly: do not reset the password for a clock
  problem.

Tests: **21 new** — 10 in `tests\test_admin_auth.py` (a real lock honoured and capped; a 30-day
record dismissed, stable across reads and still on disk; a new failure counted under an impossible
lock; six malformed state files, each still signable; the clock string; the exact `LOCK_SECONDS` a
fifth failure reports; and the credential-file set — absent/usable report nothing, six damaged files
each named without echoing their contents, a directory where a file belongs, and neither
`authenticate` nor `set_password` rewriting or counting anything), 3 in `tests\test_admin_panel.py`
(the page names the clock and the hours and logs in under a 30-day record; five real failures still
produce the 15-minute refusal and a 401; a damaged `admin.json` shows *cannot be used*, never the
`setup` instruction, and never the hash) and 8 in the new `tests\test_admin_cli.py`. The three files
now hold 16, 25 and 8 tests; whole platform **2388 passing**.

What was checked live, on the running panel and on a copy of nothing. Before the restart nothing
listened on 127.0.0.1:8790 and no `login_state.json` existed, so this install was not actually
locked — it was unreachable-by-clock and stale-by-docs. The panel was then started and asked over
HTTP: `/healthz` 200 with the CSP, `nosniff`, `DENY`, `no-referrer` and `COOP` headers intact;
`GET /login` printed `This machine's clock reads 2026-12-12 11:00:54 UTC`; a `Host: evil.example`
request still got 403; the login cookie stayed `HttpOnly … SameSite=Strict`; and the GETs wrote no
state file. The 30-day scenario was exercised in a **scratch** admin root rather than the real one,
because testing a lockout against `data\admin` means failing real passwords: with such a record the
page showed the dismissed-lockout warning and `POST /login` with the correct password returned 302.
The owner's usual entry point needed no rebuild — `C:\LexBrief\LexBrief.exe` (28 KB, built by
`scripts\build_desktop.cmd` from `scripts\LexBriefDesktop.cs`) is a stub that runs
`.venv\Scripts\python.exe -X utf8 <repo helper> --serve` from the repo root, so the desktop window
serves this same `auth.py` and this same template. `scripts\admin.cmd status` was then run against
the **real** install — it reads only, writes nothing — and answered `admin Mohith`, `TOTP enabled`,
`locked no`, `clock reads 2026-12-12 11:15:06 UTC`, the same second the restarted login page printed.
No credential, token or code was read out of `data\admin\admin.json` beyond its shape — id, scheme,
whether a TOTP secret is present.

One thing this fix deliberately does **not** do: make the credential file safe. Nothing in this
platform ever copies `admin.json` — the verified backup path snapshots the database, and searching
the tree for that filename finds only its reader and its writer — so the file is the only copy of the
authenticator secret on this machine, and losing it means re-enrolling the app. `TODO.md` now carries
that as a Phase 8 item rather than pretending a refusal is a backup.

Still the owner's step: `net start w32time` and `w32tm /resync /force` from an elevated prompt,
then sign in and check the code against the clock the page now names.

## 2026-12-12 — Phase 7: the number layer, and a learner that may only propose (#92–#99)

Phase 7 asked for analytics that collects *only* what a connected API returns, daily and weekly editorial
reports with the sample size beside every claim, §19's "a single post proves nothing" enforced by a
minimum-n threshold before any recommendation appears, and an Editorial Learning Agent that proposes profile
diffs which the owner approves or reverses — with approved articles never rewritten. Most of this phase is
therefore code that declines to say something. The install it landed on has 36 content items, 2 published
pieces, 36 stored versions and **zero owner rewrites**, so the honest output on this machine today is a
learner that files nothing and explains why in the same words as its tests.

* **`lexbrief/analytics/store.py`** — the observation table as four refusals. `source` is one of `api` /
  `manual` / `imported` *in the schema* (`CHECK`), so a hand-typed number cannot be entered as a platform
  answer even by a caller who forgot; a metric must exist in `METRICS` (13 of them, each with its unit,
  direction, admissible platforms and — where a bound is definition rather than judgement — its range), so
  "CTR 3.4%" without an origin is unstorable; a re-rollup of the same day updates the row *and its
  provenance*; and a count of distinct queries counts the blank string zero times. A whole-database rollup
  is deliberately kept out of this table and written to `analytics_snapshots` as `local-db` instead, because
  our own row counts summed with a platform's answer would read like the platform's answer.
* **`lexbrief/analytics/sources.py`** — source health read out of what this machine already wrote: the crawl
  reports under `data/reports/scraper/`, the `articles.json` / `failed.json` pairs under `data/raw/<name>/`,
  and the `articles` rows. **No socket is opened here**, and that is load-bearing rather than stylistic: a
  probe fired while you ask reports its own network failure as the source's, and a health panel must not
  load the feeds it is meant to be describing. A source nobody has crawled is `unobserved`, not healthy; a
  gap in history is `stale` with the number of days named.
* **`lexbrief/analytics/searchconsole.py`** — the only route in the platform that can answer what search did
  with a page, and it writes *observations*, never `seo_records`, because the SEO studio's `keyword_data`
  and `ranking_data` are the literal string `not_connected` by design and a rebuild would reset anything
  written there. The write path decides the provenance word (`collect` → `api`, `import_file` → `imported`,
  neither takes a `source` argument); a number Google did not state is not stored, so a row with clicks and
  impressions yields no `ctr` and the omission is reported. The offline route — `import <export.csv>`, and
  `import --manual` for a dashboard reading — is what actually fills the table on an unconnected machine,
  and the OAuth device flow ships with a local consent listener and no stored token to leak.
* **`lexbrief/analytics/reports.py`** — four sections (`Best topics`, `Best formats`, `Underperformers`,
  `SEO refresh candidates`) over three windows (`daily`, `weekly`, `window`), each with its `considered /
  shown / withheld` counts and the metric and basis it ranked on. Only a number that can be added is added:
  two pages' `ctr` summed is not the site's `ctr`, so rates are **derived** from summed clicks over summed
  impressions and labelled derived here, and `position` is averaged and never summed. An entry needs
  `--minimum-n` stored rows *and* `MINIMUM_UNITS` (2) of the thing being compared behind it, because one
  article measured twice is that article, not a sample — and a section that fails is withheld and named in
  `withheld_json` with the count it was short, rather than printed as advice.
* **`lexbrief/analytics/learning.py`** — the Editorial Learning Agent, and it stops at a proposal. It reads
  the gap between what the model wrote and what the owner left the piece at, turns it into one field at a
  time across the nine profile bands (`headline_words` … `caveats`), takes the middle four fifths of those
  rewrites as the proposed range, and writes `status='proposed'` with the evidence, the sample size and the
  threshold beside it. `decide` is the only path to `approved`, it requires a human name, and it moves the
  band in `editorial_profiles` and nothing else: **no code path in this module rewrites a brief, moves an
  item's state, calls a model, or touches the network.** `reverse` reads `from_value` back rather than
  recomputing what it thinks it changed.
* **`lexbrief/content/feedback.py`** — the door for a table that arrived in schema v5 with nothing in front
  of it. `measured_versions` turns an owner's overwrite into numbers (the most honest signal in the system:
  he did the work rather than describing it), `from_verdicts` copies the *words* of an approve/reject reason
  beside them without making `content_states` mean two things, and `record` is the only place a free
  standing note exists. Captured rows keep the speaker's own name, so "who said this" survives into the
  diff's evidence list.
* **`lexbrief/storage/migrations.py`** — `analytics_observations`, `analytics_reports` and
  `profile_proposals` appended to the v5 DDL on the additive-only rule (a new table asks nothing of an older
  build), with `term` and `page` on the observation table so an import that cannot be attached to a stored
  piece still keeps its number and is counted as unattached. The recorded version stays `5`.
* **`lexbrief/analytics_cli.py` + `scripts\analytics.cmd`** — 14 verbs (`status`, `health`, `list`, `show`,
  `snapshot`, `import`, `search-console`, `report`, `propose`, `diffs`, `approve`, `reject`, `reverse`,
  `log`) over four rules that are refusals rather than habits: **nothing writes until `--apply`** — and
  `--apply` is *offered* by the five read-only verbs so the answer is our sentence naming `WRITE_COMMANDS`
  at exit 2, not argparse's `unrecognized arguments`; **every write is preceded by a verified backup**
  (copied, reopened read-only, `PRAGMA quick_check`, every live table name present) and a copy that fails
  any of those exits 1 having written nothing; **only a person decides**, where the machine names *and a
  blank `--actor`* are refused, because a scheduled task with an unset variable must not file an approval
  under your name; and **§19 is a number in the code**, so `--minimum-n 0` or `-3` is refused as the rule
  switched off instead of being clamped. Exit codes are 0 done / 1 refused by the state / 2 the command as
  typed was wrong, and `main()` converts argparse's own `SystemExit` to the same number so a caller
  branches on a value. Nothing here imports the orchestrator, the gateway or the model lock: the ₹0 on
  every row is an architectural fact, and a scheduled brief never queues behind a report.

Eight real defects surfaced while verifying this phase, which is what the tests are for:

* **A rollup could keep a lie about where it came from.** `ON CONFLICT(day, scope) DO UPDATE` rewrote
  `metrics_json` but not `source`, so a day first rolled up locally and later answered by a platform stayed
  tagged `local-db` — the exact confusion the column exists to prevent.
* **A blank counted as a query.** `COUNT(DISTINCT term)` treated the empty string as one of the distinct
  search terms, so every import reported at least one term it had never seen; now `COUNT(DISTINCT CASE WHEN
  term <> '' THEN term END)`.
* **A blank `--actor` was accepted.** `_owner_name` treated `--actor ""` as "flag absent" and fell back to
  `LEXBRIEF_OWNER`, so an unset shell variable filed an approval under the owner's name — which is the one
  thing this phase's central promise forbids. A flag that was *typed* is now answered verbatim, and `''` is
  in `AUTOMATION_ACTORS`, so it is refused like `agent`.
* **The CLI raised instead of returning.** A mistyped verb or a missing `--metric` value propagated
  argparse's `SystemExit` out of `main()`, so a scheduled caller crashed rather than branching on `2`.
* **`--minimum-n -3` silently clamped to 1.** A threshold that can be typed as zero is a rule with a typo in
  it, so `_minimum_n` now refuses below 1 for both `report` and `propose`.
* **A screen reported a truncated list as the total.** `status` and `report --list` counted the rows they
  printed, so ten filed reports read as "5 reports filed"; both now print the true `COUNT(*)` and say how
  many of them they are showing.
* **A refusal that named the wrong reason.** An import whose rows were rejected for an unreadable date was
  told "stated no known metric", which sends an owner to the wrong column of their own CSV. `_why_nothing`
  now tallies the refusal kinds actually recorded and quotes the first real one.
* **A test that could not fail.** The backup-incompleteness case wrote a zero-byte file, so it hit the
  earlier `backup_empty` branch and never exercised the table comparison; it now writes a valid unrelated
  database, which is the case the branch exists for.

Seven places where the build departs from the written plans, each deliberately and recorded here rather than
discovered later: the plan's §Analytics specifies the long shape (one row per item, platform, metric) on
`analytics_snapshots`, but that table already existed in schema v5 as a day rollup and the additive-only rule
forbids reshaping a table that exists — so the rollup keeps the name and the per-metric facts live in
`analytics_observations`, which is where a report's rows actually come from; `analytics_snapshots` gains a
fourth provenance tag, `local-db`, because the plan's three (`api` / `manual` / `imported`) left no honest
word for a count of our own rows summed with a platform's; the observation table carries `term` and `page`
beyond the plan's column list, because a Search Console export is per query *and* per page and a rollup that
dropped them could not answer the one question the table exists for; `reject` exists beside the plan's
`approve` / `reverse`, because an owner who disagrees with a diff today should be able to say so rather than
leave it waiting forever; `--apply` gates every write, which the plan did not ask for and every other CLI in
this repo already does; `import --manual` is a fourth way in, for a number read off a dashboard with no export
behind it, tagged `manual` for exactly that reason; and `AUTOMATION_ACTORS` grew `pipeline`, `backfill` and
`cli`, because a scheduled job reaching the same function by a different name is the same automation.

Tests: **350** across the seven Phase 7 suites — cli 118, store 49, reports 50, searchconsole 46, learning
30, sources 35, `test_content_feedback` 22. Whole platform **2367 passing**, with the orchestrator, the
pipeline and the evaluation path untouched. Three guards keep the phase out of the live install: no suite is
given the real roots, an autouse `chdir` catches a call that forgets, and every test that could reach a
socket runs with `http.Transport.request`, `socket.connect`, `socket.create_connection` and
`urllib.request.urlopen` patched to raise — so "nothing left the machine" is an assertion rather than an
expectation. The CLI suite additionally asserts, by walking the module's own imports, that nothing in this
package pulls in the model lock.

Live verification, against a copy of `data\lexbrief.db` made through `storage.backup()` in a staging tree
with all five credential variables cleared and no `admin/` directory copied, and the original's md5 asserted
unchanged at the end: exit 0, **0 sockets attempted, 0 new `provider_calls` rows and cost ₹0.00 before and
after** (`40 → 40`, `0.0 → 0.0`), `07065f4b1e8e569d539fc3df44e3992c` on the live file both sides of the run.
Read screens first: the copy holds 32 tables and the real install reads 36 items, 2 published, 36 versions,
**0 owner rewrites**, and the learner's own sample note is the §19 sentence — *"no owner rewrite of an agent
version is stored anywhere in the database, so there is nothing measured to learn from — the agent proposes
nothing rather than guessing at the house style from the briefs it wrote itself"*. Then the writes: 1
snapshot, 13 `source_health` rows derived from the actual runs ledger (9 `ok`, 4 `stale`: inc42,
indiankanoon, sebi, yourstory), 2 filed reports, 3 `manual` observations, 0 proposals — each preceded by its
own printed `backup:` line. Two separate guards ran against the same tree: 62 CLI cases with 0 unexpected
results, and a check that a broken backup changes no row count in the database and that 16 imports touch no
lock, no orchestrator and no gateway.

**Still open, and each one is the owner's step, not this build's.** Search Console is not connected —
`search-console --collect` answers `not_connected` until a `LEXBRIEF_GSC_CREDENTIALS` file and a
Google-registered Desktop OAuth client exist, so the table fills from `import` until then. The learning
agent stays silent until briefs are *edited* rather than accepted as written: the evidence is your
rewrites, so the panel's editor is what gives this layer anything to say. No platform numbers exist because
nothing has been published from a connected channel (Phase 6's `out 0`), so every report currently ranks on
local counts or on rows you imported yourself. `TODO.md` carries that list, and `docs/RUNBOOK.md` §5.15
documents the 14 verbs, the four gates and the provenance table.

## 2026-12-12 — Phase 6: a ledger of what actually went out, and a pause nothing can walk past (#80–#91)

§Phase 6 asked for five channels, each with its own status, every path recording a `publications` row with
state, external id, URL, attempts and verification — approval-based by default, with a master pause, and
automatic publishing only ever an opt-in the owner turns on per platform. Two of those five cannot be
automated on this machine for reasons outside this repo's control: LinkedIn's Community Management API is
reviewed only for registered legal entities, and Instagram's Content Publishing takes a *URL*, so it can only
run after the website deploy has put the card somewhere public. The phase was therefore built to the same
standard the video phase used: where a route is closed, the deliverable is a package that verifiably exists
plus the exact step that would open the route — and never a row that reads as a send.

* **`lexbrief/distribute/store.py`** — `publications`, one row per `(platform, brief_id)`. The id is *derived*
  from that natural key rather than minted, so a retry updates the same row instead of hiding its failure
  count, which is the one number that tells an owner a channel is broken. `url` and `external_id` are filled
  only from a platform's own answer; `marked_posted` is kept apart from `published` and stays unverified,
  because the owner's word and a read-back are not the same claim. Every row's `cost_inr` is pinned to zero.
* **`lexbrief/distribute/controls.py`** — the switchboard: a master pause and a per-platform opt-in that
  defaults to off, both in the database, both read by the one function every outbound call passes through.
  Turning unattended publishing on takes a written confirmation *and* a reason in the same call, so a
  mistyped flag cannot put the owner's name on an autopilot. A pause stops bytes leaving the machine, not
  local work: exporting, packaging, drawing and verifying all still run, which is what makes releasing it
  a decision rather than a scramble.
* **`lexbrief/distribute/http.py`** — the only socket this package opens. `policy.guard` runs before the
  connection and again on every redirect, so a platform answering with a `Location:` at a metered host is
  refused rather than followed; every attempt lands in `provider_calls` at ₹0, including refused and failed
  ones, because a ledger that records only successes is marketing. Credentials live in one request header
  and nowhere else, and `redact` is what stops a platform's own error text from pasting a token into the
  audit trail.
* **`lexbrief/distribute/credentials.py`** — readiness as *presence*, never as value: set / not set, which
  JSON wrapper a file has, how many redirect URIs are registered. Every failing requirement carries its own
  `setup` string — the variable name and where the value comes from — so "what is missing" is answerable
  without anybody printing a secret. `DEPENDS_ON` records instagram under website, which is the honest
  dependency rather than an optimisation.
* **Adapters** — `website.py` runs the owner's own configured push and then *reads the deployed page back*,
  since Cloudflare publishes no REST API for Pages Direct Upload and reverse-engineering one is forbidden;
  `youtube.py` uploads a file that is really on this disk under the owner's own OAuth client, treats
  `308 Resume Incomplete` as "keep going", and reports only the quota numbers the provider's own
  `X-YouTube-Quota-*` headers gave it; `instagram.py` refuses a card it cannot fetch over the public URL
  before it creates a container, so a `published` row means the platform saw the picture;
  `pieces.py` composes the address from the same filename the RSS feed writes — imported, not restated — and
  never invents a slug or a domain.
* **`lexbrief/distribute/carousel.py` and `packages.py`** — the manual half, built as artifacts. The LinkedIn
  deck is a real PDF (one page per swipe, PNGs decoded and re-encoded with the standard library, no Pillow or
  reportlab on this machine) that the module then *parses back* before calling it uploadable. Packages are
  measured from `Path.stat` — file count, byte total, which required names exist — and a row that disagrees
  with its folder is flagged rather than trusted.
* **`lexbrief/distribute/ship.py`** — one brief, taken as far as this machine is allowed, in dependency order
  rather than enthusiasm: the website deploy first because it is the only thing that puts bytes where a
  remote service can reach them. `reached` means *asked*, not *sent*, so a paused channel still leaves a
  `held` row — the ledger telling the truth about what the owner asked for. `ensure_packages` touches only
  the ticked channels; `mark_posted` refuses to overwrite a row the platform answered for unless `force`;
  `after_approval` is the approve hook (files the deploy row, builds packages, reaches only channels that are
  configured, opted in and automatic) and is written so it cannot raise, because publishing must never be
  able to break reviewing.
* **`lexbrief/distribute_cli.py` + `scripts\distribute.cmd`** — 12 verbs: `status`, `check`, `plan`,
  `package`, `push`, `ship`, `mark-posted`, `pause`, `resume`, `auto`, `log`, `youtube-authorize`, exiting
  0/1/2 for done / refused / broken. Documented in `docs/RUNBOOK.md` §5.14.
* **The **Channels** page** — 8 routes (one read, seven presses) on the same functions the CLI calls, so a
  press and a command cannot describe the state two ways. The panel never re-implements "may this send": it
  forwards the checkbox and the reason and prints the module's own refusal words, with a browser-local hint.
  Ship and package builds queue as the one running job, which is what a laptop with 8 GB needs when a deck
  means up to eight Chromium launches.

Eight real defects surfaced while verifying this phase, which is what the tests are for:

* **A retry crashed the ledger.** `store.record` iterated `_COLUMNS` on the UPDATE path, but only the INSERT
  branch set `cost_inr` and `created_at` — so the second attempt on a channel that failed its first one hit a
  `KeyError` instead of writing the row that records the failure — which is precisely the case the row exists
  for.
* **One retry looked like two.** `attempts` was bumped both when an upload started and when it settled, so the
  number the panel shows as "how many times did this fail" counted a single try twice. The starting row is the
  attempt now; the settle only records the outcome.
* **The git route could never push.** For `readiness.route == "existing-deploy"`, `command_for` resolved a mode
  that `resolve_command` refused, returning an empty command, so `push` *always* deferred with "no deploy
  command could be resolved" — the netlify/custom/git paths were dead through the new entry point while the
  old deploy hook worked fine.
* **A resumable upload that stopped at the first chunk.** YouTube answers intermediate chunks with
  `308 Resume Incomplete`; the transport's success test was `2xx`, so a working upload was reported as a
  failure and the file never finished sending. 308 is now "keep going", and the final 200/201 is the only
  thing that settles the row.
* **A ledger that could double-count through a test seam.** When a caller injected its own transport, the
  chunk phase wrote a row per chunk *and* the summary row. The byte phase now uses a ledger-free transport
  even through the injected path, so `ledger_upload` is the single row whatever the test does.
* **A package check that found nothing it could see.** `packages` read `pack["ready_dir"]`, a key `load_pack`
  computes but `list_packs` never set — so an Instagram pack found by listing looked like a pack with no
  ready folder.
* **A PDF that would not open.** The hand-written page tree emitted `/Kids [7 9]` where the format needs
  object references (`/Kids [7 0 R 9 0 R]`), and one object body was written without its `<<` wrapper.
  `inspect_pdf` — which counts `N 0 R` patterns — reported 0 kids and the file was refused as unopenable.
  This is the fault a stdlib PDF writer actually makes, and it is the reason the writer parses its own output.
* **Slides that printed over themselves.** `text()` ignored the line index, so every wrapped line of a block
  landed on the same baseline: one page of overlapping ink instead of a paragraph.

Tests: **564** across the twelve Phase 6 suites — carousel 93, youtube 91, instagram 73, cli 50, credentials 49,
website 48, packages 45, http 27, ship 26, `test_admin_distribute` 26, store 22, pieces 14. Whole platform
**2011 passing**, with the orchestrator and the evaluation path untouched. Three guards keep the phase out of
the live install: no suite is given the real roots, an autouse `chdir` catches a call that forgets, and every
Phase 6 test that could reach a socket runs with both `http.Transport.request` and `socket.connect` patched to
raise — so "nothing left the machine" is an assertion rather than an expectation.

Live verification, against a copy of `data\lexbrief.db` in a staging tree with `LEXBRIEF_DEPLOY_MODE=none` and
no `admin/` directory copied (so no real credential was reachable), and the original's md5 asserted unchanged at
the end: **52 checks, all passing**. The **Channels** page rendered the five channels over real brief rows in
32 KB; the panel's four stat cards, `store.counts` and `scripts\distribute.cmd status`'s own
`ledger: 0 row(s), out 0, held 0, failed 0, checked 0` line agreed to the number. With the master pause ON, a
ship press queued a job that sent nothing and wrote the truth — `website`/`youtube` `held`, `instagram`/`linkedin`
`deferred` with the missing files named, `rss` `package_ready` — and left `out` at 0. A package build produced
36 files on disk, `ready=website,rss`, `outstanding=instagram,youtube,linkedin`, `nothing was sent`. **Mark as
posted** on LinkedIn stored `marked_posted` with `verified=0`, `attempts=0` and the address kept, and the CLI
printed the same row. Four refusals were exercised rather than assumed: hold one channel, opt in without the
box (`needs confirmation`), opt in without a reason (`needs a written reason`, `Nothing was changed.`), and an
unknown platform (`unknown platform 'mastodon'; this build ships website, youtube, instagram, linkedin, rss`)
— each changing nothing it should not. Every cost row in the copy is still zero, and
`54a7b6558bcf…` was the live database before and after.

**Still open, and each one is the owner's step, not this build's.** No platform credential exists on this
machine, so nothing has ever left it: the ledger's real `published` count is 0, and `youtube-authorize` needs a
browser and a Google-registered Desktop client; the Cloudflare/wrangler route needs `LEXBRIEF_DEPLOY_MODE` set and
the vendor CLI installed; Instagram needs a professional account plus app review *and* a deployed site to read
its card from; LinkedIn is manual until a legal entity holds the API. `TODO.md` carries that list. The phase's
deliverable today is honest rather than thin: five channels each with a status, packages that are measured, and
a pause that a schedule cannot walk past.

## 2026-12-12 — Phase 5: the video engine, and the encoder this machine does not have (#73–#79)

§13 asked for videos made from the words this platform already has, at ₹0. Three of the tools a video
normally needs are absent from this laptop — FFmpeg, Piper, whisper.cpp — so the phase had to be built so
that an absence is a *state the pipeline reports* rather than a wall it stops at. It is: an article is
storyboarded, drawn, previewed and captioned today, and the one step this machine cannot take is named with
the sentence that would make it possible. Nothing was installed, nothing was downloaded, and no route is
marked available because a documentation page says it usually is.

* **`lexbrief/video/tools.py`** — measures the machine: is the executable on PATH, what does *its own* banner
  say, which encoders does *its own* list contain. A missing capability comes back as
  `routes: {assemble: False}` plus the exact owner step, not as an exception, because a studio has to be able
  to plan around it. `encode_check` is opt-in and real — it asks FFmpeg to encode a tenth of a second of black,
  since a build can *list* `h264_qsv` and still fail on a driver that will not open the Media SDK. A Piper
  voice found on disk is reported as found with its licence blank: rights are the owner's call, recorded in
  the library like every other asset's.
* **`lexbrief/video/storyboard.py`** — pure arithmetic, no tool, no model, no file. Three shapes
  (`explainer-90s` 16:9 1280×720, `cards-60s` 1:1 1080², `shorts-45s` 9:16 1080×1920) cut the stored fields
  into timed scenes, each carrying the `source_field` its words came from; the only prose this module writes
  is three lines of joinery (a chart's lead-in, `Speaker said:`, and the end-card source line). A scene that
  would need an invented bridge is left out and named in `omitted`. `pace_wpm` is a declared assumption, not
  measured speech; a long field splits across scenes; a quote never splits, and when it overruns
  `spillover_seconds` says by how much. Subtitles, chapters and the assembly plan all read one timing source.
* **`lexbrief/video/frames.py`** — one PNG per scene through the creative studio's own templates and headless
  Chromium, each registered as a `scene` asset at its addressed path; the first deferred or unavailable result
  stops the batch instead of launching a second browser on an 8 GB host; and `preview.html`, one file with no
  server and nothing fetched, which plays the cut on the board's timings, names a scene that has no picture
  instead of blacking it out, and says on screen that there is no audio yet and that it cost ₹0.00.
* **`lexbrief/video/assembly.py`** — the FFmpeg command, and a film only when the file proves it is one: the
  output is measured out of its own container header and compared with what the command asked for, so a zero
  exit code is not the claim. One encode at a time behind `logs\video\assemble.lock` and a free-RAM floor; a
  frame of the wrong shape is scaled and padded rather than stretched; `--encoder` is honoured only if this
  FFmpeg lists it; and a refusal still writes the cue file, because that part needs no encoder at all.
* **`lexbrief/video/studio.py`** — the memory the other three do not keep. `video_projects` is keyed on
  `(item_id, template)`, so asking for the same cut twice lands on the same row and the same media ids;
  `video_scenes` holds what is true *now* while the words stay in the article, so a scene row cannot drift
  into being a second source of text. The four stages, `plan_run` answering can/cannot per stage with the
  owner's step, `run` walking the stages and keeping what already succeeded, `manifest.json` per project, and
  a readable screen for every kind of answer.
* **`scripts\video.cmd`** — 14 commands: `tools`, `formats`, `list`, `show`, `scenes`, `script`, `open`,
  `storyboard`, `frames`, `preview`, `subtitles`, `assemble`, `plan`, `run`. The seven that write are dry runs
  unless `--apply` and take a verified backup before they touch anything; the seven that only read refuse
  `--apply` rather than quietly ignoring it. Documented in `docs/RUNBOOK.md` §5.13.

Seven real defects surfaced while verifying this against a copy of the live database, which is what the copy
is for:

* **A subset render that erased the rest of the film.** The frames engine stamps `not_requested` and
  `not_attempted` on positions a batch never touched — words about the *batch*, not the scene — and the studio
  folded them in anyway, so drawing scene 3 rewrote scenes 1, 2 and 4 as though they had no frames, and the
  next assemble planned a cut out of the holes it had just been told about. `BATCH_ONLY_STATUSES` keeps them
  out of the write, and the live check runs `--positions 3` to prove the other nine keep their status and
  their asset id.
* **A preview that called its own pictures failures.** Every drawn scene's payload carried
  `"error": "this scene was not drawn"`: a successful draw returns an empty error, and the default label was
  applied to it anyway. Ten ready frames, ten complaints.
* **A run that reported finishing with no film.** `stopped_at` is empty when no stage *refused* — which on this
  machine means the walk ran every stage and the encoder said no — and the screen printed "stopped at: nowhere,
  it finished". The exit code was already 1; the sentence was the false part. It now reads
  `stopped at: assemble — no film (unavailable)`, and prints `the cut is on disk` only when a verified file is.
* **A player whose clock ran while the owner was reading.** Film time is `performance.now() - anchor`, and
  stepping to a scene did not move the anchor: step to scene 5, spend four seconds reading its caption, press
  Play, and the readout jumped 16s forward. One `seek()` owns the clock now, and every way of moving — button,
  arrow key, scene row, restart — goes through it.
* **A cue file that did not say what its times are.** The subtitles screen printed a path and a cue count and
  nothing about the 150-words-per-minute assumption underneath them. It now states the pace, the per-scene pad,
  the total, and that the narration track sets the real lengths once it is recorded.
* **An error type that escaped its own module.** `open_project` promises to refuse an unknown shape and let
  `storyboard.StoryboardError` through, so every caller of the studio had to know about the storyboard too.
* **A plan with no next step.** `plan_run` answered `cannot` for the encode of a project that had no board and
  left `owner_step` empty — the one field that tells the owner what to type next. It names the storyboard
  command now.

Tests: 368 across `test_video_tools.py` (33), `test_video_storyboard.py` (44), `test_video_frames.py` (62),
`test_video_assembly.py` (127) and `test_video_studio.py` (102 — the store, the stages, the plan, the screens,
and the CLI's own dispatch, flags, write guard and exit codes). Suite **1447 passing**; the platform's other
1079 tests are untouched and green. Two guards keep this phase out of the live install: every stage call in
the suite passes its own roots, and an autouse `chdir` means a call that forgets cannot land in
`data\reports` — proved by the video folder still being empty after a full run.

Live verification, against a read-only snapshot of `data\lexbrief.db`, with the original's size and mtime
asserted unchanged at the end: the real 588-word brief `itm_f79dfdcebf1f` cut `explainer-90s` into 10 scenes
over 67.8s across six kinds, including a quote scene in the subject's own words; 10/10 frames drawn at
1280×720 by `chromium-headless` and filed as `scene` assets that resolve to real PNGs; a re-cut producing the
same 10 rows and the same length; a preview page whose payload resolves all ten frames — then opened in a real
browser, where the frame painted at 1280×720, Play advanced, stepping and the scene list worked, and no
`http` request appears anywhere in the file; 19 cues ending exactly on 67.8s, as `.srt` and as `.vtt`; `plan`,
`show`, `assemble --apply` and `run --apply` each refusing at the encoder and naming FFmpeg, with no `.mp4`
left in the media tree; the same article in `shorts-45s` as its own project, 6 scenes over 43.0s, in its own
folder; no row claiming `scheduled` or `published`; no token or secret in any video row; and the article byte
for byte what it was.

**Still open, and the decision is the owner's.** With FFmpeg, Piper and whisper.cpp absent this install has no
MP4, no narration and no transcription — recorded in `TODO.md` rather than worked around. The route line
`tools` prints today is `storyboard=yes, draw=yes, captions=yes, narrate=no, assemble=no, transcribe=no`.

## 2026-12-12 — Phase 4: the local graphics engine, the media library, and the driver that had to go (#65)

§12 asked for a creative studio that produces real pictures at ₹0. One route to pictures already
existed and produced none: `social/images.py` drove a Chromium session against Perchance, hid
`navigator.webdriver` and injected a `Referer` to get past a Cloudflare Turnstile check. It is
deleted rather than disabled, for two reasons that stand on their own. The platform brief forbids
bypassing the controls a site puts up on purpose, and a scripted human check is that; and it had
never once worked here — six attempts on one Instagram pack, all stopped at the challenge, every
pack saved as `image_failed` while the panel advertised the feature.

What draws pictures now is this machine.

* **`lexbrief/creative/templates.py`** — five SVG card templates (square 1080², wide 1280×720,
  story 1080×1920, quote 1080², chart 1080²), three palettes, one brand wordmark, a size ladder per
  template. Every card returns `used`, `omitted` and `fit`, so a card that shortened a headline says
  so in its own record. The chart draws bars only from `(label, number)` pairs the piece states: a
  non-numeric or absent value is dropped and counted, and with nothing usable it raises rather than
  drawing an axis around a guess.
* **`lexbrief/creative/render.py`** — SVG to PNG through the headless Chromium already installed, at
  exactly the pixel size asked for. A render is *refused*, not faked, when the browser is missing,
  when free RAM is under `min_free_ram_mb`, when another render holds the lock, or when the bytes
  that come back are not a PNG of the requested size. `image_facts()` reads PNG/JPEG/WebP/GIF
  dimensions out of the file's own header, so no imaging library is required.
* **`lexbrief/creative/library.py`** — the media library on `media_assets`: `data\media\<item_id>\
  <asset_id>.<ext>`, with sha256, kind, dimensions and bytes measured from the file rather than from
  the intent, 13 roles, 5 statuses, and provider / prompt / licence / attribution / rights-review on
  every row. `verify()` compares each row with the disk under six findings; `prune()` protects
  selected rows and refuses a path outside the media root; `adopt_incoming()` registers pictures the
  owner made by hand.
* **`lexbrief/creative/studio.py`** — the join: `values_for_item()` (headline, deck, figures falling
  back to key points that actually contain a digit, quotes with their stored speakers, and a source
  line read from event sources rather than guessed), `plan_cards()`, `make_cards()`, `pack_images()`
  — which *copies* images into a social pack so the folder is self-contained, leading with whatever the
  owner selected in the library (`chosen_images()`) and following with the cards — `register_existing()`,
  `render_report()` and `render_gallery()`.
* **`lexbrief/providers/flux.py`** — the one remote image route, against the FLUX.1 Schnell Space,
  with the wire shape read from `/gradio_api/info` on 2026-12-12 instead of assumed,
  `policy.guard()` in front of every request, the token read from the environment at call time and
  written to no row, log or report, and a spent daily allocation recorded as `rate_limited` so the
  queue retries tomorrow rather than burning a second attempt today.
* **`scripts\creative.cmd`** — 15 commands: `probe`, `templates`, `plan`, `make`, `gallery`,
  `library`, `show`, `select`, `review`, `incoming`, `note`, `verify`, `prune`, `flux-probe`, `flux`.
  The four that touch the disk are dry runs unless told `--apply`, and every writing command takes a
  verified database backup first. None of them calls the language model. Documented in
  `docs/RUNBOOK.md` §5.12, alongside §5.3's pack layout and §1's quick reference.
* **The pack seam** — `social/images.py` now draws through the local engine. `generate_images()`
  refuses without a database or without the piece the images belong to, and refuses for a brief the
  content mirror has not reached rather than filing its cards under `data\media\unnamed\`.

Seven real defects surfaced here — six under the suite and against the rendered PNGs, two while
checking that the manual route the panel advertises actually exists end to end:

* **A banner that printed its deck over its own source line.** The wide card allowed three body
  lines by rule of thumb, and a three-line 84px headline leaves room for one. The body budget is now
  computed from the space actually left above the footer, with the truncation reported. On the live
  card: two overlapping lines became one line and a `shortened` flag.
* **A chart card that claimed a slot it never drew.** `card()` drew a footer band and appended
  `footer` to `used`, then handed the chart branch a fresh part list and threw the first one away.
  The chart now dispatches before the band exists, so its record matches its SVG.
* **A re-render that undid a rights review.** `register_asset()` carried the *selection reason*
  across a re-register but not the review: drawing a card twice reset `rights_reviewed` to 0 and
  replaced a licence the owner had stated with the caller's default. `_preserved_decisions()` keeps a
  human decision on the row; `mark_reviewed` and `update_note` stay the only ways to record or
  withdraw one.
* **A headline that stranded a single word.** "Stay applications disposed / of". The ladder stopped
  at the first size that *fit* rather than the first that read well; it now steps down one rung when
  the last line is under 28% of the line and the smaller size loses nothing.
* **A 9:16 story frame scored as defective.** Pack images carry the shape their template declared
  (`expected`), so the technical check compares a story card with a story slot instead of calling it
  "not square".
* **A CLI that promised an HTML contact sheet and wrote Markdown.** The help text and the docstring
  example now say what `render_gallery()` returns.
* **A manual image route that ended in a row nobody read.** The panel, the pack error and the RUNBOOK all
  told the owner to adopt a picture, review it and choose it for a slot — and `pack_images()` then
  copied only the cards it had just drawn, so the chosen photograph never reached the folder. Selected
  library assets that the studio did not draw now go to the front of the pack, with their licence and
  rights state travelling with them and a note when the review is still open; a choice whose file has
  gone is reported instead of vanishing. The five places that named a nonexistent
  `creative.cmd adopt` command now name the real sequence (`incoming --apply`, `review`, `select`).
* **Two ids for one adopted file.** `adopt_incoming()` hashed the *incoming* path to pick the address,
  moved the file there, and then let `register_asset()` hash the *destination* path — so the row got a
  second id, the filename named a row that did not exist, and the id printed by a dry run was never the
  one to pass to `review`. Adoption now passes the planned id through, so plan, row and filename agree.
  Found by running the route once for real, which is what §28's "verify on the live install" is for.

Tests: 160 across `test_creative_render.py` (35 — capability, header-level measurement, the four
render guarantees, the one-browser lock, and the drawn layout measured out of the SVG),
`test_creative_library.py` (36), `test_creative_studio.py` (32 — including nine pack tests, five of them
the owner's own picture), `test_providers_flux.py` (37) and `test_social.py` (20 — the pack seam, and
each of the six local failure messages the owner is shown). Suite 928 → **1072 passing**.

Live install: `creative probe` reports chromium-headless available, 4,645 MB free against a 1,500 MB
floor, ₹0.00. `creative make --item itm_4b3ed9dce94d --apply` drew four cards for the published Tamil
Nadu brief — square 1080×1080 (92,865 B), wide 1280×720 (72,167 B), story 1080×1920 (106,254 B),
quote 1080×1080 (63,641 B) — and skipped the chart with *"the chart card has no usable numbers …
Nothing is drawn rather than drawing an axis around a guess"*. `creative verify` over 5 rows: no
findings. The cards were then looked at as images, which is how the overlap above was found. The
FLUX row from the earlier attempt is filed `unavailable` / `ProviderDeferred` with no file and no
bytes — which is what a refusal is supposed to look like in the table, not a missing row.

The adopted-picture route was then run **once for real, against a copy of the live database** in a
temp directory (`sqlite3` backup API out, `LEXBRIEF_DATA_ROOT` in, so nothing touched
`C:\LexBrief\data`): a 1200×800 PNG dropped in `incoming\`, `adopt_incoming` → `ast_d2bc9ba1f4fbccc0`
with `provider="manual"` and the review open, `mark_reviewed` with a stated licence, `select_asset`,
then `pack_images` on the real headless Chromium. The pack came out as `01.png` the owner's photograph
(1200×800, reviewed, licence carried), then `02.png` wide, `03.png` story, `04.png` quote, with the
note *"square: slot 'square' is filled by a chosen library image"* and ₹0.00. It was that run which
showed the two-id defect above.

Three limits stay open and are recorded as limits, not as done: no live FLUX image exists because
`HF_TOKEN` is not set, so that adapter is proven offline only; no live item carries figures, so the
chart template is proven by its tests and one rendered demo rather than by a published brief; and a
card render needs ~1.5 GB free, so a pack generated straight after a model call can legitimately
report `deferred` — the message says so and **Regenerate images** is the retry.

## 2026-12-12 — Phase 3: the SEO studio, and the fields this machine cannot measure (#64)

§13 asked for on-page SEO, technical audits, structured data, internal linking and cannibalisation
detection. It also asked — in one sentence that is easier to violate than to keep — to *never
fabricate keyword volumes or ranking positions*. This phase is built from that sentence outward:
the module is what it can prove, and it says out loud what it cannot.

There is no keyword tool on this machine and no paid API is allowed to supply one. So `seo_records`
carries `keyword_data`, `ranking_data` and `measured_with` as columns whose only legal value here is
`not_connected` / `local-deterministic`, and **no command in the CLI prints a volume, a difficulty
score or a position** — not even as an example. `demand` exists purely to say that in as many words,
and `summary` repeats it under its own heading.

* **`lexbrief/seo/onpage.py`** — the record. Title tag and meta description fitted to character and
  byte budgets with the truncation reported instead of hidden, focus terms extracted from the piece's
  own text (phrase counting with a stop-word skipper and singular folding, *occurrences in this page*,
  never demand), headings and links parsed out of the shipped Markdown, `measure()` for the
  char/byte/over-budget triple, `canonical_url()` in the same form the RSS feed already uses, and
  `audit_of()` / `score_of()` — a review ordering over findings, not a grade.
* **`lexbrief/seo/structured.py`** — the `NewsArticle` block, built only from fields this build can
  support: no author, no image, no publisher logo, no word count invented to satisfy a validator, and
  a date the piece does not have is left out rather than filled in with today. `render_jsonld` escapes
  so a quote in a headline cannot break out of the `<script>` block. `sitemap()` is byte-stable, so a
  rebuild of unchanged exports produces no deploy. `export_bundle()` is the seam the exporter calls.
* **`lexbrief/seo/audit.py`** — the technical pass over files: front matter, H1, heading skips, alt
  text, relative link targets against what is on disk, the JSON-LD block, and `sitemap.xml` /
  `feed.xml` compared with the files that exist — plus duplicate slugs, orphan exports and stale
  exports when the caller supplies the published rows. Six codes are blocking; warnings never change
  the exit code, because a warning that stops a build is a warning nobody reads after the third time.
* **`lexbrief/seo/studio.py`** — records in and out of SQLite, `overlaps()` (shared focus terms with
  a Jaccard coefficient, offered as *a candidate list, not a verdict*), `links_for()` (shared source
  articles first, then shared terms), `mark_ready()` through the lifecycle, and `summary()`.
* **`scripts\seo.cmd`** — `summary`, `build`, `show`, `audit`, `sitemap`, `jsonld`, `overlaps`,
  `links`, `ready`, `demand`. Documented in `docs/RUNBOOK.md` §5.11.
* **The export ships it.** `approve` and `export-briefs` build the bundle themselves — `seo_*` front
  matter, exactly one JSON-LD block, and a `sitemap.xml` rendered from the *same* list the feed is
  built from, so the two documents cannot disagree about which pages exist. Building it is wrapped in
  a broad `except` for the same reason the verification gate is: a defect in a module added this week
  must not stop a brief being written.

Four real defects surfaced while testing this, which is the point of testing it:

* **A third write path nobody had told anyone about.** `show --write` stored rows with no backup and
  no documentation, while `build --write` and `ready` both backed up first and refused to write
  otherwise. There is now one `_backup_or_refuse()` used by all three, so no command can store rows
  without a way back, and the docstring names all three.
* **A blocker that did not exist.** A fresh install writes an empty `sitemap.xml` before it writes
  its first brief; the audit reported `sitemap_unreadable` for that empty-and-correct state and sent
  the owner looking for a problem that was not there. An empty sitemap is now only a contradiction
  when there are files to compare it against.
* **A summary that could not tell two rows apart.** Six untitled failed briefs render as six
  identical `| 55 | 2 | 1 | | brief |` lines. The lowest-scores table now carries the piece
  (`item_id` as fallback when there is no title) beside the slug, so a table is a table.
* **`--feed-url` beat the environment.** The argparse default was a literal `http://127.0.0.1:8765`,
  so `LEXBRIEF_FEED_URL` was ignored by `export-briefs` while the approve path honoured it — two
  export paths writing two different canonical URLs into what is meant to be one site. The default is
  now `None`, resolved against `settings.feed_url`.

Tests: 181 across `test_seo_onpage.py` (40), `test_seo_structured.py` (23), `test_seo_audit.py` (36),
`test_seo_studio.py` (38), `test_seo_cli.py` (34 — the commands, their exit codes and their write
guard, driven through the real `scripts/seo.py`) and `test_seo_export.py` (10 — including the one this
phase is judged by: a shipped page carries only the nine front-matter fields this build can support,
and `python -c` cannot find a demand number anywhere in them). `test_review_export.py` was tightened
rather than relaxed: each source URL now appears three times in a page, and the assertion says what
each copy is for (static-site generator, reader, crawler). Suite 747 → **928 passing**.

Smoke test: 61 → **73/73**, with the sandbox given a configured site origin so the canonical-URL
checks cannot pass by matching a hardcoded default. The new twelve prove the seam rather than the
arithmetic: the approved page carries its front matter and exactly one readable `NewsArticle` at its
own canonical URL, the demand fields say `not_connected`, the sitemap lists every exported page and
nothing from the rejected brief, the audit finds zero blockers and zero orphan findings, `build
--write` stores a record per piece behind a backup whose recorded reason is `before-seo-build`, no
stored row claims demand data, and `seo ready` refuses a published piece — exit 1, state still
`published`, no `seo_ready` row added to its history.

Live install, after `seo build --write`: **36 records for 36 content items**, average **88.1/100**,
12 blockers / 38 warnings / 8 info, one duplicate-slug group, 3 cannibalisation candidates. All 12
blockers sit on the same six rows — six *failed* briefs whose model call produced no headline, so
they have no title tag and no description to measure. Over the exported files: **2 files, 0 blockers,
0 warnings**. Before the re-export that followed, the same audit correctly reported 7 blockers with
the remediation line beside each; a diff of a re-exported page against a saved copy showed the
approved article text byte-identical apart from `exported_at`. Nothing published was rewritten.

## 2026-12-12 — Phase 2: the evidence ledger, and a gate in front of every approval (#63)

§11 asked for a verification report generated *before* approval is possible, with approval on an
unverified material claim needing an explicit, logged override. That is now code, and it sits in
the publish path.

The schema for this has existed since v5 (`dossiers`, `citations`, `evidence_claims`,
`evidence_links`, `verification_reports`) with nothing writing to four of them. This phase is the
code that fills them, and the rule it is built on is one sentence: **a claim may only be as strong
as the check that supports it.**

* **`lexbrief/evidence/text.py`** — the folding both the ledger and the identifier validator
  compare through: case, whitespace, hyphens and the four quote families normalise, digits and
  words never do. `fold()` turns `“The Creditor cannot be made to WAIT.”` and
  `the creditor cannot be made to wait` into the same string. It is why a quotation check can be
  strict about wording and lenient about typography — and why a quote whose closing mark falls
  after the full stop scores `partial`, not `verified`: the source did not say that sentence, it
  said that clause.
* **`lexbrief/evidence/identifiers.py`** — extracts seven kinds from prose (`case_name`,
  `reported_citation`, `statutory_provision`, `law_name`, `court`, `quote`, `url`), grounds each
  against a `Corpus` built from the stored articles, and returns one of four honest states:
  `grounded`, `weak`, `unmatched`, `unchecked`. The third is the one that matters — a case name or
  reporter citation that appears in the piece and nowhere in its sources is a fabrication risk, not
  a gap. `unchecked` exists so that an absent corpus reports *ignorance* rather than clearing the
  text; `corpus_empty` is a separate flag in `derive_status` for exactly that reason.
* **`lexbrief/evidence/ledger.py`** — `EvidenceLedger` over `evidence_claims` / `citations` /
  `evidence_links`, holding the six §11 statuses and `derive_status()`, which is a pure function so
  a status can be reasoned about without a database. Two rules give it its shape. The worst
  evidence wins: one unmatched hard identifier outranks twenty grounded ones. And **the owner's
  word outranks the machine**: `status` writes a rationale prefixed `owner:`, and from then on
  `verify_claim` returns `skipped` and `recompute` reports `held_for_owner`. A checker does not get
  to un-decide a decision.
* **`lexbrief/evidence/report.py`** — `build_report(conn, brief_id=… | item_id=…)` reads the piece
  and its ledger, checks every field *except `body`* (the body is the longest text and the one
  most likely to restate a source in different words; grading it would produce noise dressed up as
  rigour), and returns a verdict, `blockers`, `warnings`, `ready_for_approval` and
  `override_for ∈ {fabrication_risk, unverified_claims, ""}`. `store_report` writes it with
  `cost_inr = 0`, which the table's `CHECK` enforces: this is local text work, and nothing in it
  can quietly become a paid call.
* **`scripts\evidence.cmd`** — `summary`, `claims`, `show`, `backfill`, `verify`, `status`,
  `report`, `identifiers`. `backfill` and `verify` take a timestamped backup before writing;
  `--dry-run` prints the plan the real pass performs; `identifiers --file` checks a draft that was
  never briefed. Documented in `docs/RUNBOOK.md` §5.10.
* **The gate itself**, in `lexbrief/publishing.py::_verification_gate`: `approve_brief` builds and
  stores the report *before* the brief changes state, so the record shows what was in front of the
  owner at the moment of approval rather than what the ledger says afterwards. A blocked report
  with no `--override-reason` raises, the brief stays `pending`, nothing is exported, no deploy
  runs, and `verification_blocked` is logged beside the report id. With a reason it publishes and
  logs `verification_overridden` carrying that sentence. `scripts\publish.cmd approve` gained
  `--override-reason`; the panel gained **Run verification** (`/cms/<brief>/verify`, stores + flashes the
  verdict), **full report** (`/cms/<brief>/report.md`, plain text, computes fresh, stores nothing)
  and an *Override reason* box on the approve card, and a pending card now shows its last verdict.

Three asymmetries were chosen deliberately, because a gate that is wrong in these directions stops
a working newsroom instead of protecting one. Each has a test saying so:

* **An empty ledger does not block.** A brief written before these tables existed has no claims;
  "nothing here has been checked" is a warning. Otherwise the ledger would hold the site hostage
  until backfill caught up.
* **`partially_verified` is outside the gate.** It is a real finding with a narrower scope, and
  treating "true for the Delhi bench" as "unverified" would train the owner to override on sight —
  which is worse than no gate at all.
* **A report that cannot be built does not block.** It is logged as `verification_failed`, the
  result says *"nothing was checked"*, and the publish proceeds. Writing this suite found the
  first version only caught `sqlite3.Error` and `EvidenceError`, so an unexpected bug — a
  `MemoryError` on an 8 GB host, a `TypeError` from a null field three briefs deep — still escaped
  as a traceback in front of someone trying to publish. The catch is now broad, and the comment
  says why.

`PublishError` gained a `kind`. A gate refusal arriving at the panel used to be logged as
`publish/failed`, duplicating the `verification_blocked` entry the gate had already written and
putting a red row on the dashboard for the one outcome the button is supposed to produce when a
piece is not ready. The panel now logs `failed` for everything *except* a refusal.

Tests: 154 across `test_evidence_text.py` (15), `test_evidence_identifiers.py` (35),
`test_evidence_ledger.py` (39), `test_evidence_report.py` (31), `test_evidence_cli.py` (21) and
`test_evidence_gate.py` (13 — the gate exercised at the publishing layer, through the panel's
routes and through the CLI).

Smoke test: 48 → **61/61**. The isolated loop now proves the gate on a real database rather than
only in unit tests: the first approval stores its report before the brief changes, clears across an
empty ledger, and costs ₹0; `backfill` lifts the pipeline's own extraction context into claims; a
lead rewritten to name an invented cause title and reporter citation is *refused* — the brief stays
`pending`, no export is written, the stored report says `blocked / fabrication_risk`, and the
refusal appears once in the log and not as a failure; the same approval with an override reason
publishes, flashes that the report said no, and logs the sentence it was given.

Live install: `scripts\evidence.cmd verify --all` over 30 items → **496 claims · 91 citations · 546
links**, statuses `verified 88 / partially_verified 272 / unverified 134 / requires_human_review 2`,
3 stored reports, ₹0.

Then the gate was run, read-only, across all 36 content items to find out what tomorrow morning
actually looks like: **3 clear, 27 needing an `unverified_claims` override, 0 fabrication blocks,
6 with no ledger yet.** Nothing in this install looks invented; a great deal of it is a single
source's article plus what the extractor inferred from it, and those inferences are exactly what
"unverified" means. That is the honest reading, not a defect to tune away — and it is the owner's
decision to make, so it is recorded in `TODO.md` rather than fixed by loosening the rule. It did
surface one real problem in the artefact itself: `Verdict: clean` printed above `Ready for approval:
no` reads as a contradiction to a person who has not read the code, so the Markdown verdict line now
says which question it answered — *"nothing looks invented here; the refusal below is about claims
the ledger cannot tie to a stored source"* — with a test for the pair (`docs/evidence-report-example.md`
is that report from the live database). Suite 746 → **747 passing**.

## 2026-12-12 — Phase 2: a publish now moves the item (#71)

Green unit tests hid the one case that matters. `sync.py` was tested against states it was
handed; production hands it `published`.

Probing the real write path (`generate` → the panel's approve button → `publish_status`
becomes `published`) showed every mirrored item sitting in `drafting` behind a published
brief. `drafting → published` is not an edge, the mirror reported "state left at drafting:
… is not an allowed move", and the record went quietly wrong at exactly the moment the owner
cares most. The mirror was honest about failing; the failure was still a failure.

* **`lifecycle.route(current, target, *, max_stops=1)`** — the shortest strictly-forward
  run of mainline states between two states, or `None`. Forward only, mainline only, no
  exception states, and capped at one intermediate hop. The cap is the point: an outcome
  proves the gate it implies (`published` proves the owner said yes) and nothing beyond it,
  so a route may not invent editorial history the brief did not earn. Too-far-behind items
  stay reported instead of reconstructed.
* **`sync_brief` walks the route** rather than attempting the impossible single edge, via
  `_walk()` — which stops at the first refusal, so a half-walked route stays real history
  instead of a lie. Each intermediate hop gets its own reason (`_hop_reason`) naming the
  final state it was recorded on the way to, so the history explains itself when read later.
  The report gained a `hops` key; `preview_sync` and `scripts\content.py sync --dry-run` now
  name the same route they will write.
* **`lexbrief/publishing.py` deliberately untouched.** `approve_brief()` sets
  `publish_status` and never `review_status`; that pre-existing disagreement is why `gaps`
  still reports two published-while-`review_status='draft'` briefs. Changing it is the
  owner's record to make, not a side effect of a mirror fix.

Tests: 5 new route tests in `test_content_lifecycle.py` (one is a generic BFS-vs-`TRANSITIONS`
proof that every hop of every offered route is already a legal edge), 3 rewritten in
`test_content_sync.py` — including an item pinned at `idea` behind a published brief, asserting
it is *reported* and left alone. Suite 585 → **592**, verified by a full run.

Smoke test: 45 → **48/48**. Six checks added to the isolated end-to-end loop — every generated
brief mirrored, an approved brief's item followed to `published`, its history passing through
the owner gate, approval writing no second version, and (after the reject) a published story's
item surviving as `archived` rather than retroactively rejected, with a history reason that
says why, and no brief left without an item. The reject checks had to capture the item id
first: `content_items.brief_id` is `ON DELETE SET NULL` by design, so the link goes and the
record does not.

## 2026-12-12 — Phase 2: the content lifecycle is load-bearing (#62)

The lifecycle stopped being a correct, tested museum exhibit and became the thing the
pipeline writes through.

* **`lexbrief/content/lifecycle.py`** — 17 states, one mainline, explicit exception edges,
  `check()` demanding a reason where a decision needs explaining, and
  `is_protected()` / `is_terminal()`. `TRANSITIONS` was rewritten against how the system
  actually runs today: `approval` is reachable from every state that holds a draft, because
  the owner's flow is *generation → the approve button* and the SEO and creative stages are
  phases 3 and 4 which do not exist yet. Refusing `drafting → approval` would not have
  protected anything; it would have meant every real approval logged itself as an illegal
  move. `published` still cannot reach `approval` or `rejected` — the asymmetry is
  deliberate and documented: rejection is a pre-gate decision, and nothing unsays a
  publication.
* **`lexbrief/content/items.py`** — `ContentStore`: create, current version, insert-only
  `add_version`, `transition`, lock/unlock, `counts`, `history`. Two guards earn their keep.
  A **lock** survives every pipeline write and is only overridable by a caller who passes
  `force` *with a reason*. A **protected state** (`approval · scheduled · published ·
  analysing`) refuses a new version without `force`, because content that has left the
  private part of its life should not be revised quietly. The first version is not an
  overwrite: the guard requires a stored version to exist, so a brief generated as published
  can still get its initial text written.
* **`lexbrief/content/backfill.py`** — `STATE_FROM_BRIEF` maps the three brief columns that
  record decisions onto a lifecycle state, ordered by what the outside world already knows.
  Source ids come from `event_sources` rows, not from `source_count`, so a version points at
  articles that exist. `brief_link_gaps()` reports briefs whose item disagrees with their own
  row and repairs nothing.
* **`lexbrief/content/sync.py`** — the mirror. One rule shaped it: **a content-sync failure
  must never lose or break a brief.** A brief row is the only copy of work that cost an
  eight-minute model call, so `sync_brief` degrades and reports instead of throwing into the
  pipeline, and `Repository._sync_content` swallows only this module's exceptions while
  keeping the last 20 outcomes on `repo.content_sync` where the panel can show them. The
  text-signature comparison runs both sides through the same JSON normalisation, so an
  unchanged brief never manufactures a second draft; a changed one appends a version and
  keeps the old. A state the machine will not allow is *reported* ("state left at drafting:
  … is not an allowed move"), never forced. `retire_item()` handles the case `sync_brief`
  cannot, where the brief row is already gone: not-yet-out becomes `rejected`, already-out
  becomes `archived`, because moving a published story to `rejected` would be a false record.
* **Wired into `lexbrief/storage/repo.py`** at the only four places brief state changes —
  `upsert_brief`, `set_review_status`, `set_publish_status`, `delete_brief`. `upsert_brief`
  now returns `False` when its statement wrote no row, so a refused overwrite of a
  successful brief cannot append a version — the immutability rule and the mirror had to be
  made consistent with each other, and this is the fix.
* **`migrations.backfill_items()` is now a shim over `backfill_from_briefs`, and that is a
  bug fix.** The second implementation hardcoded `state='approval'` for every brief it
  touched and read source ids out of `context_json`. Run against the live database it would
  have recorded 34 drafts the owner never reviewed as approved content. Two definitions of
  "backfilled" is how records start disagreeing with themselves.
* **`scripts\content.py`** gained `sync` (`--brief`, `--dry-run`, `--reason`, `--json`).
  Two honesty fixes came out of testing it: a `sync` with nothing to do no longer takes a
  database backup it does not need, and `--json` sends the `backup: …` line to stderr so the
  payload stays parseable. `backfill --dry-run` stopped counting already-backfilled briefs
  as "would create" — a report whose numbers change depending on whether it is a report is
  worthless, and `--dry-run` exists precisely to be read before the real pass.

Tests: 114 across `tests/test_content_lifecycle.py` (59), `tests/test_content_sync.py` (26,
new) and `tests/test_content_cli.py` (29). Several exist to break the content side on
purpose and assert the brief survives. Two tests were rewritten while doing this: they had
reached a protected state with a raw `UPDATE content_items SET state = …`, which passed
against a broken state machine — they now walk legal edges. Suite 468 → **585**, verified by
a full run.

Live verification on the production install, in order: `sync --dry-run` found exactly one
brief with no item (`brf_401c303fc334`, generated 2026-12-11 18:41, before the wiring
landed) and wrote nothing; `sync` took `data/backups/lexbrief-20261211T192715137952Z.db`
first, then created `itm_25bbf0be7828` in `drafting` with version 1 whose source ids match
its three `event_sources` rows exactly; a second `sync` reported "nothing to sync";
`gaps` went from 3 inconsistencies to 2, and the two that remain are the published-while-
`review_status='draft'` briefs — reported, not normalised, because who approved them is the
owner's record to make. Totals now 35 briefs · 35 items · 35 versions · 37 state rows,
2,681 articles and 2,417 events untouched. No model call was made for any of it.

## 2026-12-12 — Phase 1: local model gateway (#61)

One entry point for every local model call, and it is enforced rather than hoped for.

* **`lexbrief/ai/gateway.py`** — `ModelGateway.generate()` runs, in this order: provider
  gate (registry state), one-call-in-process gate (a `threading.Lock` held across the
  whole attempt loop, not just the socket), RAM gate, transport, schema validation, then
  one `agent_runs` row and one `provider_calls` row. Two locks, deliberately: the queue
  lock covers inference, the other covers the ledger, so a status read never waits
  behind a 70-second generation.
* **Nothing is lost when inference cannot run.** Low RAM, an unreachable server, a gate
  timeout and a provider-state deferral each park a `jobs` row carrying the full prompt
  payload with `run_after` in the future; `drain()` picks it up later. A model that is
  simply not installed, and a policy refusal, deliberately do **not** requeue — retrying
  either is the same failure forever.
* **₹0 is enforced in four places**, so it survives a careless future adapter: the
  policy guard before the socket opens, `policy.assert_free()` before the insert,
  `CHECK (cost_inr = 0)` in both ledger tables, and `registry.require()`/`unusable()`
  which can only ever yield proceed / deferred / manual / unsupported — never a paid
  substitution.
* **`GatewayClient`** is a drop-in façade for `OllamaClient`: same
  `generate_json(prompt, *, system, num_predict, attempts, **labels)` shape, and
  `result.payload` still works at all seven former call sites. Failure types are restored
  from `error_type` through `RE_RAISE`, so callers that caught `OllamaUnavailable` or
  `InsufficientMemory` still catch them rather than a flattened gateway error.
* **`agent_runs` gained `attempts` and `repairs`** through `ensure_ledger_columns()`, an
  idempotent additive pass inside `migrate_v5`. The recorded schema version stays `5`.
* **All seven construction sites migrated** to `model_client()`, each labelling its work:
  `generator.py` (extraction, brief, brief-length-repair), `evaluation.py`,
  `orchestrator.py`, `social/instagram.py` (caption, caption-rewrite, pack-review),
  `social/youtube.py`, `pipeline_cli.py`.
* **`lexbrief-pipeline status`** now prints a second line —
  `model <state> | queued <n> | depth <n> | cost ₹0` — read from stored rows only. It
  probes nothing, so the morning check cannot itself trigger network work.
* **Fixed while verifying**: `scripts/providers.py` raised `UnicodeEncodeError` on the
  ₹ in its own table when run as documented (`python scripts\providers.py`, without the
  `-X utf8` that `providers.cmd` adds) — *after* it had already written, so a successful
  run looked like a failed one. It now reconfigures the console like the other entry
  points. Three tests cover it, including one asserting the hazard is still real.

Tests: `tests/test_ai_gateway.py`, 48 new, including two that read the pipeline modules'
source and fail if any of them builds a transport directly or stops calling
`model_client`, plus 3 for the console fix. Suite 417 → 468, verified by a full run.

Live verification on the production install, in order: verified backup
(`data/backups/lexbrief-20261211T182953369386Z.db`, `integrity_check` → `ok`); additive
migration applied, `agent_runs` columns confirmed, 2491 articles / 2239 events / 34 briefs
untouched; `providers.cmd --provider ollama` re-probed to `FREE_AND_AVAILABLE`; one real
call through `model_client()` — 74.0 s, `attempts=1 repairs=0`, tokens 35/17,
`cost_inr = 0.0` in both tables, `jobs` left empty.

## 2026-12-11 — Phase 1: provider registry (#60)

* `lexbrief/providers/` — `catalogue.py` (16 declared providers across 9 capabilities,
  each with a source for its quota claim), `checks.py` (real probes: port checks, `shutil
  .which`, an importable-module test, optional unauthenticated Space HEAD), `registry.py`
  (states, `sync`, `apply_checks`, `record_call`, `require`, `unusable`, `panel_view`,
  `summary`).
* States are `unchecked · FREE_AND_AVAILABLE · FREE_BUT_QUEUED · FREE_QUOTA_EXHAUSTED ·
  TEMPORARILY_UNAVAILABLE · MANUAL_BROWSER_REQUIRED · UNSUPPORTED_OR_PAID`. A route with
  no probe and no call stays `unchecked` — it is never shown as available.
* `require()` returns proceed / deferred / manual / unsupported and nothing else, so no
  caller can be routed to a paid host by exhaustion or by failure.
* Quota figures come from documentation only and are labelled as documented, never
  measured; `NOT_EXPOSED` is stated when a provider does not report usage.
* `scripts\providers.cmd` prints the table with the observation behind each state.
* The Perchance driver was declared manual-only and policy-refused on any automatic call; the
  Playwright code was still present at this point. Phase 4 deleted it — see the Phase 4 entry.

## 2026-12-11 — Phase 1: zero-cost policy engine (#59)

* `lexbrief/policy.py` — the eight ₹0 flags as code, a capability model
  (`news, model, image, video, tts, asr, publish, analytics, manual`), a host allow-list
  with `model` restricted to loopback, and `guard() / assert_free() / report() /
  automatic_generation_allowed()`. Deny-by-default.
* 23 tests. A paid-shaped inference host is refused before a socket opens.

## 2026-11 — Phase 0.5: stabilise what already ran

* `lexbrief/locks.py` — locks validated by PID **and** process start time / executable;
  it reclaimed three orphaned locks on the live install.
* 78 `runs` rows stuck at `running` reconciled to `abandoned` with a note; reports are now
  checkpointed at run start and after each stage, so a killed run is still visible.
* The panel's in-memory job dict moved into the persistent `jobs` table.
* `data/raw_backups` retention capped (312 MB → 75 MB, enforced as each copy arrives).

## Still open, recorded so it does not read as finished

* The clock skew is unresolved, so admin-panel TOTP login is still blocked and stored
  timestamps inherit it. Starting the Windows Time service needs an owner-side elevated
  run.
* Scheduled runs die on sleep or logoff (`WakeToRun=False`,
  `LastTaskResult=0xC000013A`) — unfixed, recorded honestly instead.
* There is no `restore` command; backups are taken and verified but restoring is untested.
* `data\admin\admin.json` has no copy anywhere. The verified backup path snapshots the database and
  nothing else, so one bad write — or one directory whose access list went empty, which is the shape
  this pass found — takes the authenticator secret with it, and the secret is printed once, ever.
  Task #101 is the restore drill plus an off-disk target; until then `admin status`/`protect` and the
  read-only `acl_state` rule in §5.2 are the only thing standing between a defensive fix and an
  outage.
* `docs/MODEL_MATRIX.md` does not exist: the ten-suite model matrix has never been run,
  so every brief is still written by `deepseek-r1:latest` and no per-suite routing exists.
* Phase 4's image routes are live for the local engine only: the FLUX adapter has never produced a
  picture on this install because `HF_TOKEN` is not set, and no stored item carries figures, so the
  chart template is proven by tests and one rendered demo rather than by a published brief.
* The creative layer has a CLI and no panel page. Choosing, reviewing rights and pruning assets all
  work through `scripts\creative.cmd`; a dashboard view of the media library is Phase 8 work.
* After any model call, `llama-server` holds roughly 4.2 GB for `OLLAMA_KEEP_ALIVE=5m`,
  which drops free RAM near 400 MB. A caller in that window is deferred by design — the
  gateway parks the job rather than failing it.
* Two live briefs are `publish_status='published'` while still `review_status='draft'`
  (`brf_2d98b705f17c`, `brf_4a43bfd2cf26`) — the deploy path set one column and not the
  other. Their items say `published`, `content.py gaps` reports the disagreement, and
  nothing repairs it, because recording who approved them is the owner's call.
* Live Instagram pack `brf_2d98b705f17c / 20261108T125616Z` is still `image_failed`. Its piece now
  has four locally drawn cards in the media library, so one **Regenerate images** press copies them
  into the pack — social generation stays the owner's action, not this agent's.
