# Current database and migration report

**Phase 0 deliverable 5 of 13.** Read-only inspection of
`data\lexbrief.db` on 2026-12-13 at about 17:35 UTC. The file was opened with
`?mode=ro`; no row was written. The live file is 38 MiB plus a 4 MiB WAL and a
32 KiB shared-memory file.

---

## 1. Shape

| Item | Value |
|---|---|
| Engine | SQLite 3, WAL mode, foreign keys on, `busy_timeout` 5 s |
| Schema version | `5` (`meta.schema_version`) |
| Tables | 32 |
| Base tables | 5: `meta`, `articles`, `events`, `event_sources`, `briefs`, `runs` (the base SQL creates six; `runs` is also extended by v5 columns) |
| v5 tables | 27, created by `MIGRATION_V5_SQL` |
| Application | `lexbrief\storage\schema.py` + `migrations.py`; `repo.connect()` calls `initialize_schema()` on **every** connection |

## 2. Tables and row counts (measured)

| Table | Rows | Table | Rows |
|---|---|---|---|
| `articles` | 2,997 | `jobs` | 55 |
| `event_sources` | 2,997 | `media_assets` | 10 |
| `events` | 2,707 | `provider_calls` | 84 |
| `evidence_links` | 546 | `providers` | 16 |
| `evidence_claims` | 496 | `publications` | **0** |
| `runs` | 153 | `publish_controls` | 6 |
| `citations` | 91 | `seo_records` | 36 |
| `agent_runs` | 88 | `source_health` | 0 |
| `content_states` | 52 | `verification_reports` | 4 |
| `content_versions` | 47 | `analytics_observations` | 0 |
| `content_items` | 44 | `analytics_snapshots` | 0 |
| `briefs` | 44 | `analytics_reports` | 0 |
| `dossiers` | **0** | `editorial_feedback` | 0 |
| `editorial_profiles` | 0 | `profile_proposals` | 0 |
| `video_projects` | 0 | `video_scenes` | 0 |
| `meta` | 1 | `sqlite_sequence` | — |

## 3. Tables that matter to the new platform

### 3.1 Publishing ledger

```sql
CREATE TABLE publications (
    publication_id  TEXT PRIMARY KEY,
    platform        TEXT NOT NULL,
    brief_id        TEXT NOT NULL DEFAULT '',
    event_id        TEXT NOT NULL DEFAULT '',
    item_id         TEXT NOT NULL DEFAULT '',
    provider_id     TEXT NOT NULL DEFAULT '',
    state           TEXT NOT NULL,
    url             TEXT NOT NULL DEFAULT '',
    external_id     TEXT NOT NULL DEFAULT '',
    package_path    TEXT NOT NULL DEFAULT '',
    scheduled_at    TEXT NOT NULL DEFAULT '',
    published_at    TEXT NOT NULL DEFAULT '',
    attempts        INTEGER NOT NULL DEFAULT 0,
    last_attempt_at TEXT NOT NULL DEFAULT '',
    verified        INTEGER NOT NULL DEFAULT 0,
    verify_detail   TEXT NOT NULL DEFAULT '',
    automatic       INTEGER NOT NULL DEFAULT 0,
    cost_inr        REAL NOT NULL DEFAULT 0 CHECK (cost_inr = 0),
    error           TEXT NOT NULL DEFAULT '',
    detail_json     TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    UNIQUE (platform, brief_id)
)
```

Two observations:

- `UNIQUE (platform, brief_id)` prevents a second publication for the same
  brief on the same platform. That is the current duplicate guard, but it has no
  concept of a **parent content ID** or of multiple variants (X post + X thread
  for one article). v6 must add `parent_id` and `variant` without losing this
  guard.
- `cost_inr` cannot be non-zero. A metered X row cannot be written today.

### 3.2 Controls

`publish_controls(platform PK, paused, automatic, reason, actor, changed_at)`.
Live rows: `*`, `instagram`, `linkedin`, `rss`, `website`, `youtube`. The
website row is paused; automatic is 0 everywhere. A read must not create rows —
that regression was fixed in #122 and has a test.

### 3.3 Provider evidence

`providers(provider_id, label, capability, cost_model, state, detail,
quota_reported, manual_only, setup_hint, checked_at, updated_at)`;
`provider_calls(call_id, provider_id, capability, item_id, status,
requested_at, duration_seconds, cost_inr CHECK = 0, detail)`.

This is the right foundation for the new pricing registry, but the constraint
must move from "always zero" to "zero unless a metered ledger row says
otherwise", with the ledger carrying currency, unit and exchange basis.

### 3.4 Evidence

`evidence_claims` (claim text, kind, status, confidence, rationale) and
`evidence_links` (claim → citation, support relation, exact quote, locator,
method). 496 claims, 546 links. This is the asset most worth preserving
verbatim.

### 3.5 Content lifecycle

`content_items` (44), `content_versions` (47), `content_states` (52) implement
draft → review → approval → published with a full state trail. `dossiers` is
empty: research dossiers are a table without a service.

## 4. Cost constraints in the live schema

Seven live tables carry `cost_inr REAL NOT NULL DEFAULT 0 CHECK (cost_inr = 0)`:

`provider_calls`, `agent_runs`, `verification_reports`, `publications`,
`analytics_reports`, `profile_proposals`, `analytics_observations`.

`MIGRATION_V5_SQL` contains eight such checks; the extra one belongs to a table
statement that the live database does not currently contain. The live count is
seven and is the number that matters.

## 5. Migration mechanics

`repo.connect()` → `initialize_schema()`:

1. `executescript(SCHEMA_SQL)` — base tables, `CREATE TABLE IF NOT EXISTS`.
2. `_migrate_briefs()` — adds columns to `briefs` if absent.
3. `migrate_v5()` — `executescript(MIGRATION_V5_SQL)`, `ensure_ledger_columns()`,
   then upserts `meta.schema_version = '5'`.
4. Commits.

Characteristics and limits:

- **Idempotent by construction**, not by version ledger: every connect re-runs
  the scripts. `CREATE TABLE IF NOT EXISTS` and column checks make that safe.
- **No down migrations.** No per-version history table.
- **A `CHECK` cannot be altered** in SQLite. Budget v2 therefore needs a
  table-rebuild (`CREATE new`, `INSERT … SELECT`, `DROP old`, `RENAME`), inside
  one transaction, with foreign keys temporarily deferred, after a verified
  backup.
- **A read can write.** Any process that calls `connect()` upserts
  `schema_version`, so "read-only" code paths must use a plain `sqlite3`
  connection as this audit did.

## 6. Data quality signals

| Signal | Count | Meaning |
|---|---|---|
| `runs.status = abandoned` | 92 / 153 | console-close and maintenance; the dominant failure mode |
| `runs.status = partial` | 27 | stages that kept numbers but lost a reason (one named explicitly) |
| `briefs.status = error` | 4 | model output failures |
| `jobs.status = error` | 4 | all Instagram, all the 1,479 MB RAM floor |
| `jobs.status = deferred` | 44 | mostly `model.extraction`; queue working as designed |
| `publications` | 0 | no platform-confirmed publish ever recorded |
| `dossiers` | 0 | research workspace is schema-only |

## 7. Backup and recovery (as installed)

- Automatic copies: 19 × ~34 MiB in `data\backups\` (543 MiB), pruned by
  `backup._prune`.
- `backup_if_stale`, `copy_is_readable`, `restore.inspect_copy`,
  `restore.rehearse`, `restore.restore`, `restore.verify_snapshot`.
- Drill record `data\backups\last_drill.txt`, 2026-12-12.
- Pre-migration snapshot outside the tree: `C:\LexBrief-backups\…103008Z.db`
  (36.7 MiB, integrity `ok`) and a 2.7 MiB source archive.

## 8. Proposed v6 (design only — not applied)

| Change | Why |
|---|---|
| `brand_profile`, `brand_facts`, `brand_versions` | Part E identity record with source fields and versioning |
| `site_pages`, `site_revisions`, `site_media`, `site_navigation` | website CMS model, pages and revisions independent of the platform |
| `content_parents` | one ID across website, LinkedIn, X, thread, Instagram, YouTube, newsletter |
| `channel_accounts`, `provider_switch` | one publisher per channel; Buffer/direct choice |
| `cost_ledger` (provider, model, endpoint, unit, quantity, currency, fx, inr, date, workflow) | metered publishing and AI without hardcoding prices |
| `cloud_jobs`, `job_leases`, `idempotency_keys` | catch-up, retry, duplicate prevention |
| `publications` rebuild | drop `CHECK (cost_inr = 0)`, add `parent_id`, `variant`, `provider`, keep the duplicate guard |
| `provider_calls` rebuild | same constraint change, plus `endpoint` and `unit_count` |
| `research_dossiers` service tables (or use `dossiers`) | research workspace completion |

Migration rules:

1. Take a verified snapshot and record its SHA-256 before touching anything.
2. Rebuild cost-bearing tables inside one transaction; defer foreign keys;
   verify row counts and foreign-key check afterwards.
3. Keep old values: a legacy zero cost stays zero; only new ledger rows may be
   non-zero.
4. Write a `schema_migrations` row per version so future migrations stop
   relying on "run everything every connect".
5. Rollback = restore the snapshot; there is no down migration to trust.

## 9. Verdict

The schema is clean, documented and unusually well constrained for a personal
project. The constraints that make it safe today (zero cost, one publication
per brief) are exactly the ones the new brief must relax. That is a controlled
schema migration with a backup and a test, not a configuration change — and it
must not be rushed into the same commit as the cloud job engine.