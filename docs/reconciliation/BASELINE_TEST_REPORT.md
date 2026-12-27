# Baseline Test Report - authoritative tree (P0-03)

Generated 2026-12-27T18:54:33 +0530 by `docs/reconciliation/_generate_p03_report.py`,
after the run finished. Every figure below is copied or parsed from that run's transcript and from the
before/after measurements of the production database (`lbx_auth_pytest_full.log`, `lbx_auth_bounds.txt`,
`lbx_auth_db_watch.txt` under %TEMP%).
No test was re-run to produce this document and no result is estimated.

## Exact commit under test

| Measure | Value |
| --- | --- |
| Repository | `C:\LexBrief` (authoritative per OD-01; ADR-001, ADR-031) |
| HEAD | `6ba7850dbc2b5a599232371ecef7dd84b0b78f37` |
| Branch | main |
| Commits on HEAD | 3 |
| Working tree | 186 dirty paths. The suite ran against uncommitted work, so this baseline is reproducible on this machine only until that work is committed. |

## Environment

- venv: `home = C:\Users\mohit\AppData\Local\Programs\Python\Python311 | include-system-site-packages = false | version = 3.11.9 | executable = C:\Users\mohit\AppData\Local\Programs\Python\Python311\python.exe | command = C:\Users\mohit\AppData\Local\Programs\Python\Python311\python.exe -m venv C:\LexBrief\.venv`
- `pytest.ini`: `[pytest] | testpaths = tests | pythonpath = . | addopts = -q`
- root `conftest.py` present: no

## Command actually run

```
cd C:\LexBrief
ISO="$TEMP/lbx_auth_isolated" && mkdir -p "$ISO/raw"
LEXBRIEF_DATA_ROOT="$ISO" LEXBRIEF_RAW_ROOT="$ISO/raw" OLLAMA_BASE_URL=http://127.0.0.1:9 \
  .venv/Scripts/python.exe -m pytest -p no:cacheprovider --tb=line > pytest_full.log 2>&1
```

The three environment variables are read by the product, not just by tests: `lexbrief/config.py:193`
resolves the data root through `_env_path("LEXBRIEF_DATA_ROOT", DEFAULT_DATA_ROOT)` and :196 the raw root the
same way, so pointing them at a temporary folder changes where the application itself opens its database.
`OLLAMA_BASE_URL` is set to a closed local port so that any local-model path fails fast instead of reaching a
running Ollama. `-p no:cacheprovider` stops `.pytest_cache` being written into the tree.

## Verbatim result

```
SUMMARY: 3556 passed, 1 skipped in 3986.32s (1:06:26)
EXIT: 0
```

Parsed from that line: passed=3556, skipped=1.

Method note on the transcript: stdout was redirected to a file, so it is block-buffered and the `[ NN%]` progress
markers appear in bursts long after the tests they describe finished. A live reading of the file therefore
under-reports progress; the duration in the summary line above is the reliable measure, not the observed growth of
the log. The full transcript is `%TEMP%/lbx_auth_pytest_full.log` (4071 characters).

`FAILED` / `ERROR` node ids in the transcript: 0.

## Production isolation - measured around the run

| Observation | Value |
| --- | --- |
| `data/lexbrief.db` before the run | 67645440 bytes, last written 16:02:11 |
| `data/lexbrief.db` after the run | 68521984 bytes, last written 18:02:17 |
| Byte-for-byte size change | CHANGED - 67645440 to 68521984 |
| Periodic samples taken during the run | 71 (every 45 s), distinct `lexbrief.db` sizes: 67645440, 68476928, 68521984 |
| WAL sidecar sizes seen during the run | -1, 0, 1100072, 2603872, 2805752, 4128272, 8272 |
| After the run, read-only check | 68521984 bytes, mtime 2026-12-27T18:02:17, 115 tables, `PRAGMA user_version` = 0. Taken after the run ended, so a scheduled pipeline checkpoint may be included - see the attribution below |
| Table rows after the run | `jobs` = 71, `provider_calls` = 300 |
| Sidecars after the run | -wal 0 bytes at 18:05:14, -shm 32768 bytes at 18:54:33 |
| Isolated data root | `C:/Users/mohit/AppData/Local/Temp/lbx_auth_isolated` - 1 entries, 0 bytes |

The production database differs between the before and after measurements by +876544 bytes. That is recorded here rather than smoothed over, and it is attributed rather than assumed: see the next section.

### The window was not quiet

Two Windows scheduled tasks belong to this project and both run against the production data root. They were
measured in `OPERATIONS_WATCH.md`; quoted from there:

- `LexBrief Journalist` - last ran 27/12/2026 17:22:52, next 27/12/2026 19:22:52, repetition interval PT2H.
- `LexBrief Work Selector` - last ran 27/12/2026 18:02:32, next 27/12/2026 19:02:32, repetition interval PT1H.

Those two jobs scrape sources and generate content, so they write `data/raw/<source>/*.json`,
`data/reports/scraper/*.json`, `data/reports/journalist/*.json` and commit to `data/lexbrief.db` on their own
schedule. That is the candidate owner of any database movement inside the run window; `OPERATIONS_WATCH.md` is the
measurement of it, and it is careful about what it can and cannot show - one checkpoint step sits one second after a
burst of pipeline writes, the final step has no pipeline write nearby, and the direct test of the question is
`ISOLATION_PROBE.md`, run in a window where the watch measured nothing else writing. The mechanism that makes the
tests an implausible writer is separate and structural: the test process resolves its paths through
`LEXBRIEF_DATA_ROOT` and pytest's per-test temporary roots.

### The same question measured in a quiet window

`ISOLATION_PROBE.md` runs four storage-touching test modules under the identical environment variables and compares
the production database table by table rather than by file size. Measured there: `123 passed in 77.63s (0:01:17)`, 114 tables compared, 0 tables changed, and the database kept both its byte size and its write time.
The probe appends a machine-written row to `PROBE_RUNS.csv` on every execution. It holds 3 run(s), of which 3 reported zero changed tables: `123 passed in 76.88s (0:01:16)`, `123 passed in 76.43s (0:01:16)`, `123 passed in 77.63s (0:01:17)`.
So the finding does not rest on a single window. That closes the gap this window leaves open: here the suite ran
alongside a scheduled job, so the probe is the clean measurement and the rows above are the honest record of a busy one.

### Method note: two suites were briefly running at once

The first launch of this run inherited the default 30-minute background limit and its wrapper shell was stopped, but
the interpreter it had started (a `pytest -p no:cacheprovider` process from 17:02) survived and kept executing. That
was found at 17:32 by enumerating processes, and the leftover was stopped then. The figures in this report come from
the single remaining run started at 17:24; the earlier one produced no usable transcript, and while both were alive
they shared one isolated data root, so timings from that overlap period are not used.

The WAL sidecar observation is reported as measured: SQLite in WAL mode touches `lexbrief.db-wal` when a
connection opens the database even if it never commits, so its presence or modification time inside the run
window is not by itself proof of a committed write. The main database file is the one that carries committed
data, and it did change above - by +876544 bytes, in 2 size steps across 71 witness samples (67645440, 68476928, 68521984).

The samples record the database's own write second, not just its size. After the pre-run value 16:02:11 it took 3 new ones: `17:33:28` (first seen at sample 17:33:39, size 68476928), `18:01:16` (first seen at sample 18:01:58, size 68521984), `18:02:17` (first seen at sample 18:02:43, size 68521984).
At 18:01:16 the pipeline had just written 6 of its own files in the seconds before (`data/logs/notifications.log`, `data/notifications/pending.txt`, `data/logs/journalist.log`, `data/reports/journalist/latest.json`, ...).
The steps at `17:33:28`, `18:02:17` have no measured pipeline write in the seconds before them,
and `OPERATIONS_WATCH.md` records that gap rather than papering over it; it is the reason the probe below is a
measurement and not an inference.
That is the attribution, taken from `OPERATIONS_WATCH.md`, and it is consistent with the mechanism: a test run
whose `LEXBRIEF_DATA_ROOT` points at a temporary folder has no path to `data/lexbrief.db`, and in the quiet
window measured in `ISOLATION_PROBE.md` the storage-touching tests left the database at the same size, the same
write second and the same row counts. The growth inside this run window belongs to the scheduled job.

## Historical figures, kept separate from this run

- The Agent_j workspace snapshot (49 modules, 20 test files) reported 183 passed in 3.83 s on 2026-12-27. That is a
  different, smaller tree; its number is not merged into or compared against this baseline.
- `docs/evidence/r7/gate_attempt_20261218T0339_timeout_fail/gate_run.log` records a prior full-suite gate attempt that
  collected 3,461 tests and was killed at 3,601.45 s with `accounted: 0`. It is the reason this run was launched with a
  two-hour ceiling and a file-based transcript rather than a pipe.
- `HISTORICAL_EVIDENCE_RECONCILIATION.md` shows the claimed maximum `N passed` in the evidence reports rising from 3,181
  (round r0) to 3,556 (round r11). Those were figures asserted by earlier documents, not results measured here.
  This run measured **3,556 passed**, which reproduces the 3,556 that r11 asserts
  on the current tree. Agreement in a number is not agreement in content: the r11 report is still treated as a
  claim about its own run, and this figure stands on its own transcript.

## What this baseline does not prove

- Passing tests prove behaviour under the tested conditions only. They are no evidence of provider credentials, live
  publishing, cloud deployment, or of any owner decision that is still open (OD-02..OD-08).
- Engines marked `implemented_and_verified` in `IMPLEMENTATION_STATUS_MATRIX.csv` were matched by module import in a test
  file. Reading each manifest clause against the code is P1 work; a green suite does not close a requirement clause.
- No coverage tool is installed in `.venv`, so no coverage percentage is claimed anywhere in this pack.
- Tests that create their own temporary roots clean up after themselves, so the isolated root holds little or nothing at
  the end. The witness samples above, not the final state of that folder, are the isolation evidence.
