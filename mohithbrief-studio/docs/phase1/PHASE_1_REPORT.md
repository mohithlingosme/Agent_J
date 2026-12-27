# Phase 1 report — Foundation and Studio shell

Date: 2026-12-16. Status: implemented and tested on temporary databases; live database not migrated by this work; no commits made (owner commits).

## What was implemented

- **MB1-02 Schema v7 (additive)**: 23 Studio tables added on top of schema v6 (`brand_profiles`, `brand_pillars`, `editorial_series`, `editorial_rules`, `audience_segments`, `brand_templates`, `research_sources`, `discovered_topics`, `topic_entities`, `topic_scores`, `ideas`, `campaigns`, `campaign_approvals`, `workflow_runs`, `workflow_stages`, `agents`, `goals`, `goal_measurements`, `social_accounts`, `secret_refs`, `audit_logs`, `knowledge_entries` + FTS index). Migration is idempotent (`CREATE TABLE IF NOT EXISTS`), `schema_migrations` reaches 7, v5/v6 tests unchanged.
- **MB1-03 Secrets vault** (`lexbrief/studio/secrets.py`): DPAPI (ctypes CryptProtectData) ciphertext file under `privatefile` ACL, DB stores references only (`secret_refs`), masked read, set, delete, rotate; refuses on non-Windows with an honest error. No plaintext in logs, API responses or tests.
- **MB1-04 Settings service + page** (`lexbrief/studio/envsettings.py`, `/studio/settings`): recognised-key `.env` import/export on the server, masked display, "test connection" per provider class, never overwrites unknown variables; env values never reach templates/JS.
- **MB1-05 Studio JSON API** (`lexbrief/studio/api.py`, mounted at `/studio/api`): `{ok, data, error}` envelope, Pydantic v2 schemas (`extra="forbid"`), validation errors returned as 422 `validation_error` with `{loc, msg, type}` only (no input echo); CSRF required on POST (400 without token).
- **MB1-06 Studio UI shell** (`lexbrief/studio/web.py`, `studio_newsroom.html`, `base.html`, `panel.css`): `/studio/newsroom`, `/studio/brand`, `/studio/settings` (+ `/studio/research` added in Phase 2); dark/violet tokens, compact nav, CSP `default-src 'self'` (no inline script or style), labelled controls, no positive `tabindex`, empty/error/disabled/success states.
- **MB1-07 Brand Studio** (`lexbrief/studio/brand.py`, `/studio/brand`): default brand "MohithBrief — Law. Technology. Business. Explained.", pillars Law and public policy 35% / AI and technology 30% / Business and finance 20% / Automobiles and mobility 15%, voice rules, audiences, series, template registry. Shares are soft: over-allocation shows a warning badge, never rejects.
- **MB1-08 Audit log mirror** (`lexbrief/studio/audit.py`): hash-chained `audit_logs` rows alongside the JSONL log; tamper test detects an edited row in the chain.
- **MB1-09 Dashboard Studio cards + Start Newsroom Run** (`lexbrief/studio/workflow.py`, `/studio/newsroom`): creates a `workflow_runs` row with registered stages, no fake progress; live vs demo badge.
- **MB1-01** remains open for the owner: the v6 working tree and this work are uncommitted (`git status` not clean).

## Files and database changes

- `lexbrief/storage/migrations.py`, `lexbrief/storage/schema.py` — schema v7.
- `lexbrief/studio/__init__.py`, `audit.py`, `secrets.py`, `brand.py`, `workflow.py`, `envsettings.py`, `web.py`, `api.py` (new package).
- `lexbrief/admin/panel.py` — register `studio_bp` and `studio_api_bp`.
- `lexbrief/admin/templates/base.html`, `panel.css`, `studio_newsroom.html`, `studio_brand.html`, `studio_settings.html`.
- Tests: `tests/test_migrations_v7.py` (16 tests), `tests/test_studio_audit.py` (9), `tests/test_studio_secrets.py` (10), `tests/test_studio_envsettings.py` (8), `tests/test_studio_brand.py` (7), `tests/test_studio_workflow.py` (5), `tests/test_studio_panel.py` (Phase 1 cases; later extended in Phase 2).
- Database: no live database touched; all tests used temp data roots. `schema_migrations` = 7 on a migrated copy.

## Tests executed and results

- At the close of Phase 1: `tests/test_migrations_v5.py test_migrations_v6.py test_migrations_v7.py test_studio_audit.py test_studio_secrets.py test_studio_brand.py test_studio_workflow.py test_studio_envsettings.py test_studio_panel.py` → **105 passed, 1 skipped**. The skip is the non-Windows DPAPI refusal test running on this Windows host.
- Admin regression suites (`test_admin_auth.py test_admin_panel.py test_admin_studio.py test_admin_providers.py test_admin_distribute.py test_admin_cli.py`) passed at that point (~207 tests).
- Panel page GETs assert row counts in every table are unchanged (no write on read).

## Integrations actually connected and verified

- None externally. No social accounts, publishing endpoints, paid APIs or TTS providers were connected or claimed connected. Provider "test connection" exists for the local provider classes only through the settings service; no new integration was verified against an external service in this phase.

## Known limitations

- No browser screenshot/visual review of the Studio pages was captured; visual verification is limited to HTML assertions (no inline style/script, labelled controls, no positive tabindex).
- MB1-01 owner commit is pending; working tree is not clean.
- The live database will auto-migrate to v7 the next time any panel/CLI entry point runs `initialize_schema`; take a verified backup first (see security below).
- Secrets vault DPAPI branch is Windows-only by design; the non-Windows refusal path is the skipped test.

## Security and operational concerns

- Before the next live run, back up the live SQLite database (verified backup) because entry points auto-migrate v6 → v7.
- Live DB untouched in tests; all tests use temp dirs and temp env.
- No API credentials were placed in UI source, logs, Git, or unprotected SQLite fields; only `secret_refs` references are stored.
- No commits were made; no git config changes.

## Remaining tasks for the next phase (Phase 2 — Research intelligence)

- MB2-01 DB-backed research sources seeded once from the 13 code sources; add/edit/disable, category, reliability, active flag.
- MB2-02 SSRF-safe URL guard with redirect recheck and size/time caps.
- MB2-03 Discovery intake with separate publication and event dates, dedupe via hashes, entity extraction into `topic_entities`.
- MB2-04 Explainable 7-component scoring (20/20/15/15/15/10/5) with editorial risk as an independent field.
- MB2-05 Research page with filters and persisted save / reject / hold / send-to-research actions with actor and reason.
