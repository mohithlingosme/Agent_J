# 01 — Repository map

**Phase 0 deliverable 1 of 13.** Read-only audit performed 2026-12-16. No file in
`C:\LexBrief` or in the live database was modified while collecting this.

## 1. Two copies of LexBrief exist, and they are not the same

| Location | What it is | Version control | Status |
| --- | --- | --- | --- |
| `C:\LexBrief` | The live, authoritative project (panel, database, scheduled task, `.venv`) | Git repo, 3 commits, detached-free local history (`6ba7850`, `f29eb2a`, `4c8f99b`) | Current. Working tree has **uncommitted** v6 budget-spine changes and untracked files |
| `C:\Users\mohit\OneDrive\Desktop\Agent_j` | The Qoder workspace. Holds an older copy of LexBrief (module layout of v0.1.0: `LexBrief.exe`, `approve_live_example.py`, `diagnose_perchance*.py`, `make_instagram_pack.py`, `vibe_images/`, `.edge-perchance-profile/`) | **No `.git`** (`git status` → fatal: not a git repository) | Stale. Not the system of record. Contains a browser profile — not inspected |

The new Studio deliverables therefore live in the workspace under
`mohithbrief-studio/`, while code changes during implementation must target the
authoritative tree (`C:\LexBrief`) unless the owner decides otherwise (see ADR-001).

## 2. Authoritative tree — `C:\LexBrief`

Top level: `lexbrief/`, `scripts/`, `tests/`, `docs/`, `evaluation/`, `data/`,
`requirements.txt`, `pytest.ini`, `README.md`, `CHANGELOG.md`, `TODO.md`,
`LexBrief.exe`, `DEEP_RESEARCH_AI_MODEL_MIGRATION.md`,
`DEEP_RESEARCH_TARGET_PLATFORM_GOALS.md`.

### 2.1 Python package (`lexbrief/`, 134 `.py` files)

| Package / module | Files | Role (from names, docstrings and README) |
| --- | --- | --- |
| `lexbrief/admin` | `auth.py`, `panel.py`, `jobs.py`, `desktop.py` | Localhost-only Flask panel; PBKDF2/TOTP auth; background job runner; desktop helper |
| `lexbrief/ai` | `client.py`, `gateway.py`, `generator.py`, `prompts.py` | Local Ollama client, single-call gateway with RAM gate and lock, brief generation, versioned prompts |
| `lexbrief/analytics` | `store.py`, `sources.py`, `reports.py`, `searchconsole.py`, `learning.py` | Provenance-tagged metric observations, source health, editorial reports, Search Console adapter, editorial-learning diffs |
| `lexbrief/content` | `items.py`, `lifecycle.py`, `sync.py`, `backfill.py`, `feedback.py`, `profiles.py` | Content items, 17-state lifecycle machine, brief→item sync, backfill, owner feedback, editorial profiles |
| `lexbrief/creative` | `studio.py`, `render.py`, `library.py`, `templates.py` | Local SVG→PNG card rendering (Playwright), media library and licence/provenance records, templates |
| `lexbrief/distribute` | `store.py`, `controls.py`, `http.py`, `credentials.py`, `ship.py`, `packages.py`, `pieces.py`, `website.py`, `youtube.py`, `instagram.py`, `carousel.py` | Publication ledger, master pause + per-channel opt-in, policy-guarded HTTP transport, credential readiness, ship orchestration, platform adapters and ready-to-post packages |
| `lexbrief/evidence` | `ledger.py`, `identifiers.py`, `report.py`, `text.py` | Claim-level evidence ledger, identifier/quote/citation validator, verification report and blockers |
| `lexbrief/power` | `audit.py`, `keep_awake.py` | Windows power audit and keep-awake |
| `lexbrief/processing` | `pipeline.py`, `events.py`, `tags.py`, `text.py` | Article cleaning, dedupe, event clustering, domain tagging |
| `lexbrief/providers` | `registry.py`, `catalogue.py`, `checks.py`, `flux.py` | Provider capability registry with honest states, checks, image provider adapter |
| `lexbrief/scraper` | `base.py`, `controller.py`, `extract.py`, `html.py`, `rss.py`, `http.py`, `raw_store.py`, `registry.py`, `dates.py` | Allow-listed RSS/HTML scrapers for registered sources |
| `lexbrief/seo` | `audit.py`, `onpage.py`, `structured.py`, `studio.py` | Deterministic SEO bundle, JSON-LD, sitemap consistency, studio records |
| `lexbrief/social` | `instagram.py`, `youtube.py`, `images.py`, `common.py` | Legacy social packs (Instagram caption/cards, YouTube weekly outline) |
| `lexbrief/storage` | `schema.py`, `migrations.py`, `repo.py` | SQLite schema, numbered migrations (now v6), repository helpers |
| `lexbrief/video` | `storyboard.py`, `frames.py`, `assembly.py`, `tools.py`, `studio.py` | Text→scenes storyboard, frame rendering, FFmpeg plan/assembly with honest `unavailable`, project store |
| `lexbrief/*.py` (top level) | 38 modules incl. `budget.py`, `policy.py`, `orchestrator.py`, `jobs.py`, `workqueue.py`, `backup.py`, `restore.py`, `evaluation.py`, `config.py`, `publish_cli.py`, `distribute_cli.py`, `analytics_cli.py`, `admin_cli.py`, `maintenance.py`, `privatefile.py`, `actionlog.py`, `runlog.py`, `locks.py`, `notifications.py`, `resources.py`, `deploy.py`, `feed.py`, `publishing.py`, `console_guard.py`, `startup.py`, `sysinfo.py`, `viewer.py`, `bench.py` | Orchestration, job queue, policy, zero-cost budget envelope, backup/restore/drill, golden-set evaluation, CLI verbs |

`lexbrief.__version__` still reports `0.1.0` (observed 2026-12-16).

### 2.2 CLI entry points (`scripts/`)

~50 wrapper files: `admin`, `analytics`, `bench_deepseek`, `build_desktop`,
`check_power`, `content`, `creative`, `desktop_app`, `distribute`, `eval`,
`evidence`, `maintenance`, `pipeline`, `providers`, `publish`, `resources`,
`restore`, `run_journalist`, `scrape`, `seo`, `startup`, `status`, `video`,
`view_briefs`, `work` / `work_tick`, plus `secret_scan.py` and `smoke_test.py`,
PowerShell/C# helpers and `.cmd` shims. These are the verbs documented in the
RUNBOOK quick-reference table.

### 2.3 Tests (`tests/`, 94 `test_*.py` files)

Recorded full-suite result from the last measured run (README / prior session):
**2,888 tests passed, ~923 s on an idle machine**; the suite must not run beside a
model job because the RAM gate defers Playwright renders. The suite was **not**
re-run during this Phase 0 pass (documented as an open verification item B-12).

### 2.4 Docs

- `README.md`, `docs/OVERVIEW.md`, `docs/RUNBOOK.md` (operating procedures §1–§6).
- `docs/phase0/` — 13 deliverables from the earlier LexBrief Phase 0 (baseline,
  feature inventory, technical debt, database/migration report, publishing adapter
  report, cloud migration architecture, cost forecast, API & credential
  requirements, website audit, code reuse map, risks & rollback, backlog,
  acceptance test matrix).
- `docs/phase1/P1_EVIDENCE.md` — evidence for the committed P1-01/P1-02 baseline/CI.

### 2.5 Data and runtime state (inspected read-only)

- Live DB `data/lexbrief.db` — SQLite in WAL mode, `schema_migrations` max version
  **6**, **35 tables**: `agent_runs`, `analytics_observations`, `analytics_reports`,
  `analytics_snapshots`, `articles`, `briefs`, `budget_ledger`, `citations`,
  `content_items`, `content_states`, `content_versions`, `dossiers`,
  `editorial_feedback`, `editorial_profiles`, `event_sources`, `events`,
  `evidence_claims`, `evidence_links`, `jobs`, `media_assets`, `meta`,
  `model_prices`, `profile_proposals`, `provider_calls`, `providers`,
  `publications`, `publish_controls`, `runs`, `schema_migrations`, `seo_records`,
  `source_health`, `sqlite_sequence`, `verification_reports`, `video_projects`,
  `video_scenes`.
- Row counts observed 2026-12-16: `briefs` 47, `content_items` 47,
  `evidence_claims` 685, `citations` 132, `evidence_links` 798,
  `verification_reports` 5, `publications` 5, `publish_controls` 6.
- `data/exports/briefs/`, `data/social/`, `data/reports/`, `data/logs/`,
  `data/backups/` (per README; backup copies seen during the owner session).
- Git working tree: modified `CHANGELOG.md`, `README.md`,
  `lexbrief/ai/gateway.py`, `lexbrief/policy.py`,
  `lexbrief/providers/registry.py`, `lexbrief/storage/migrations.py`,
  `lexbrief/storage/schema.py` and 10 test files; deleted `todo.md.txt`;
  untracked `lexbrief/budget.py`, `tests/test_budget.py`,
  `tests/test_migrations_v6.py`, `DEEP_RESEARCH_AI_MODEL_MIGRATION.md`,
  `DEEP_RESEARCH_TARGET_PLATFORM_GOALS.md`.

### 2.6 Evaluation

`evaluation/golden_set.json` with frozen article snapshots (10 real events across
five domains) and `scripts/eval.cmd`. Scored on structure, expected facts,
grounding, forbidden claims and tone.

## 3. Workspace copy — `Agent_j` (stale)

`lexbrief/` here is the November lineage: `ai/`, `bench.py`, `cli.py`, `config.py`,
`locks.py`, `orchestrator.py`, `pipeline_cli.py`, `power/`, `processing/`,
`runlog.py`, `scraper/`, `storage/`, `sysinfo.py` — no evidence ledger, no
distribution, no analytics, no creative/video packages. `docs/` holds the old
runbook/pipeline/scrapers/benchmarks. `scripts/` holds the old power/bench/scrape
tools. The root holds one research cover image in `vibe_images/` and several
ad-hoc Perl/Perchance-era scripts. **Nothing here should be treated as the current
product**, and no file here was used as evidence except this inventory.

## 4. What this machine can run today

| Toolchain | Present? | Evidence |
| --- | --- | --- |
| Python 3.11.9 (system and `C:\LexBrief\.venv`) | Yes | version probe |
| Flask 3.1.3, pydantic 2.12.5, requests, bs4, lxml, feedparser, Playwright 1.64.1, pytest 8.4.2 | Yes | installed in `.venv` |
| FastAPI, SQLAlchemy, Alembic, Uvicorn, psycopg, redis, temporalio, pgvector-python, httpx | **No** | import/`pip` probe, `requirements.txt` |
| Node.js / npm (Next.js needs Node ≥ 20.9) | **No** | `where`/`which` probe |
| Docker | **No** | `where` probe |
| PostgreSQL / psql / pg_ctl | **No** | `where` probe |
| FFmpeg | **No** | `where` probe; video `assemble` reports `unavailable` by design |

Hardware (from `docs/phase0/PROJECT_BASELINE.md`, unchanged): Dell Latitude 5280,
i5-7300U (2 cores / 4 threads), 8 GB RAM, no discrete GPU, Windows 11 22631.

## 5. Implications for the Studio build

1. Any plan that assumes the recommended stack runs `npm install` or `docker
   compose up` today cannot be executed on this machine without installing
   toolchains (owner decision — none were installed in Phase 0).
2. The authoritative tree already contains most of the *hard* verifiable pieces
   (evidence ledger, identifier checks, lifecycle, distribution ledger, pause
   switch, analytics provenance, backup/restore). The Studio work is mostly
   additive: brand, research scoring, ideation, campaign aggregate + approval
   freeze, script studio, goals, agent registry/permissions, knowledge base,
   settings/secret vault, and the Studio UI shell.
3. The workspace (`Agent_j`) is a deliverable location, not a codebase. The live
   app is `C:\LexBrief`.
