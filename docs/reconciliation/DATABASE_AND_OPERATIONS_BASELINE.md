# Database and Operations Baseline - authoritative tree (P0-03)

Measured read-only at 2026-12-27T21:35:36 +0530 with `sqlite3` URI `mode=ro`. No write, migration, vacuum, backup or restore operation was performed.

## Schema and its three disagreeing version ledgers

- `schema_migrations` rows: 12, versions ['6', '7', '8', '9', '10', '11', '12', '13', '14', '15', '16', '17']
- Migration modules present: migrations.py, migrations_v12.py, migrations_v13.py, migrations_v14.py, migrations_v15.py, migrations_v16.py, migrations_v17.py
- `PRAGMA user_version`: 0
- Prose reports elsewhere assert "schema version 17".

Measured explanation for a historical puzzle: the `version` column is TEXT, so `max(version)` returns `'9'` by string ordering rather than `17`. Any tool that reported the highest migration as 9 was reading the column correctly but with the wrong comparison. Authoritative mechanism must be chosen in P0-04; this audit records the disagreement and does not choose.

## Table count and populated state

Tables: 115. FTS5 present: knowledge_fts, knowledge_fts_config, knowledge_fts_content, knowledge_fts_data, knowledge_fts_docsize, knowledge_fts_idx.

| Table | Rows |
| --- | --- |
| `agent_runs` | 330 |
| `agents` | 0 |
| `audit_logs` | 0 |
| `budget_ledger` | 0 |
| `documents` | 0 |
| `dossiers` | 0 |
| `evidence_claims` | 1716 |
| `evidence_links` | 1936 |
| `jobs` | 71 |
| `knowledge_entries` | 0 |
| `provider_calls` | 304 |
| `providers` | 19 |
| `publications` | 5 |
| `publish_controls` | 6 |
| `review_queue` | 0 |
| `secret_refs` | 0 |
| `source_registry` | 0 |
| `watchlists` | 0 |
| `workers` | 0 |
| `workflow_runs` | 0 |

`source_registry` is **empty** while `lexbrief/source_registry.py` declares 18 CATALOG entries. The canonical catalogue therefore currently lives in code, not in the database. This is the P2-01 reconciliation target.

## Operations surface

- `lexbrief/jobs.py` present, 621 lines, test-referenced
- `lexbrief/worker.py` present, 559 lines, test-referenced
- `lexbrief/workqueue.py` present, 488 lines, test-referenced
- `lexbrief/maintenance.py` present, 585 lines, test-referenced
- `lexbrief/backup.py` present, 238 lines, test-referenced
- `lexbrief/restore.py` present, 1181 lines, test-referenced
- `lexbrief/budget.py` present, 305 lines, test-referenced
- `lexbrief/policy.py` present, 416 lines, NO test reference
- `lexbrief/observability.py` present, 534 lines, NO test reference
- `lexbrief/incidents.py` present, 1227 lines, NO test reference
- `lexbrief/notifications.py` present, 154 lines, NO test reference
- `lexbrief/console_guard.py` present, 443 lines, test-referenced
- `lexbrief/studio/secrets.py` present, 452 lines, test-referenced
- `lexbrief/ai/gateway.py` present, 1173 lines, test-referenced
- `lexbrief/evidence/ledger.py` present, 1136 lines, test-referenced
- `lexbrief/source_registry.py` present, 940 lines, NO test reference
- `lexbrief/studio/approval.py` present, 438 lines, test-referenced
- `lexbrief/publishing.py` present, 646 lines, test-referenced

## Owner data protected

The live database was opened read-only and closed. No backup was copied or created. No scheduled task was modified or
triggered by this generator; the tasks that exist on this machine are listed read-only in `OPERATIONS_WATCH.md`.
No provider call was made and no network request was issued.
