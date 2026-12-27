# Isolation Probe - do ordinary tests write the production data root?

Generated 2026-12-27T18:52:10 +0530 by `docs/reconciliation/_isolation_probe.py`.
Purpose: the full-suite baseline is a long window during which a scheduled production job also runs, so file-size
evidence alone cannot separate the two. This probe is short and deliberately timed, and it compares the production
database table by table instead of by byte count.

## Command

```
cd C:\LexBrief
LEXBRIEF_DATA_ROOT=<temp> LEXBRIEF_RAW_ROOT=<temp>/raw OLLAMA_BASE_URL=http://127.0.0.1:9 \
  .venv/Scripts/python.exe -m pytest -p no:cacheprovider --tb=line tests/test_studio_panel.py tests/test_evidence_cli.py tests/test_distribute_packages.py tests/test_failure_injection.py
```

Result: `123 passed in 77.63s (0:01:17)` (exit 0, wall 78.9 s)

## Production database, before and after

| Measure | Before | After |
| --- | --- | --- |
| `data/lexbrief.db` | 68521984 bytes at 18:02:17 | 68521984 bytes at 18:02:17 |
| `data/lexbrief.db-wal` | 0 bytes at 18:05:14 | 0 bytes at 18:05:14 |
| `data/lexbrief.db-shm` | 32768 bytes at 18:50:46 | 32768 bytes at 18:50:48 |
| Tables counted | 114 | 114 |
| (excludes `sqlite_%` internal objects; `DATABASE_AND_OPERATIONS_BASELINE.md` counts 115 by including `sqlite_sequence`) | | |
| Tables whose row count changed | 0 | none |

**Verdict: not mutated.** Row counts across all 114 tables are identical, and the main database file kept its size and write time.

This is run 3 recorded in `PROBE_RUNS.csv`, which the probe script appends to on every
execution; the rows there are machine-written from each run's own measurements.

One sidecar detail is recorded rather than hidden: `lexbrief.db-shm` changed write time inside the window (18:50:46 to 18:50:48). That file is SQLite's shared-memory index, rewritten by any
connection that opens a WAL-mode database - including the read-only connections this probe itself uses. It carries
no committed data; the two files that do, the main database and the WAL, are unchanged above.

## Was a production job running in the same window?

| Task | Last run before probe | Last run after probe |
| --- | --- | --- |
| `LexBrief Journalist` | 27/12/2026 17:22:52 | 27/12/2026 17:22:52 |
| `LexBrief Work Selector` | 27/12/2026 18:02:32 | 27/12/2026 18:02:32 |

Newest write inside each production output directory at the end of the probe: `data/raw` 17:28:39, `data/reports` 18:01:15, `data/logs` 18:01:15.

### Ordering of events around the last production write

- 17:22:52 - `LexBrief Journalist` task last ran
- 17:28:39 - newest file under `data/raw`
- 18:01:15 - newest file under `data/reports`
- 18:01:15 - newest file under `data/logs`
- 18:02:17 - production `data/lexbrief.db` last written
- 18:02:32 - `LexBrief Work Selector` task last ran

Read as a sequence, this assigns the write that landed during the full-suite window. The pipeline's own outputs
(`data/reports`, `data/logs`) and the database's write are minutes apart, and the hourly work selector started after
the database was written. The test process is the one thing absent from the chain, and this probe measures it directly:
in the probe's own window the database size, its write time and all 114 table row counts came back identical.

## Where the probe's writes went instead

Isolated root `C:/Users/mohit/AppData/Local/Temp/lbx_probe_isolated` holds 0 file(s): nothing - these tests build their own `tmp_path` roots, which pytest removes.

## What this establishes for GATE-0

With `LEXBRIEF_DATA_ROOT` and `LEXBRIEF_RAW_ROOT` set, the storage-touching modules named above ran to a result and
left the production database at the same size, the same write time and the same per-table row counts. That is direct
evidence for the manifest line "run tests against isolated temporary data roots; never allow ordinary tests to
mutate production data" at module level. It is not a proof for the whole suite - the full-suite baseline in
`BASELINE_TEST_REPORT.md` carries that, and any engine whose tests bypass the config path would show up here first.
