# FB-01 — Safe execution baseline

Programme: LexBrief Final Build, Agent Certification and Whole-Application Validation · task `FB-01` (`inspect`)
Class: **read-only inspection** of the live workspace. No source edit, no migration, no worker, no job change, no paid call, no credential value read, no Git history change.

MEASURED_AT_COMMIT `5215b721109a005af70cbe49972242054041450a` · branch `main` · `git rev-list --count HEAD` = 11 · measured `2026-12-28T06:45:09+00:00` (`_fb01_run2_log.txt`).

Every number below comes from a probe in `_measure_fb01_baseline.py`; the machine-readable form is `_fb01_measurements.json`. A probe that did not answer is written `pending`, never estimated.

## 1. Source-control state (protect source control)

| probe | command | measured |
| --- | --- | --- |
| HEAD | `git rev-parse HEAD` | `5215b721109a005af70cbe49972242054041450a` |
| branch | `git rev-parse --abbrev-ref HEAD` | `main` |
| commit depth | `git rev-list --count HEAD` | 11 |
| last commit | `git log -1 --format=%h\|%an\|%ad\|%s` | `5215b72` · Mohith · 2026-12-28 · "Add the FB-00 reconciliation pack, the manifest audit pack and the onboarding guide" |
| working tree | `git status --porcelain` | ` D todo.md.txt` · `?? docs/final_build/_measure_fb01_baseline.py` |
| unstaged | `git diff --name-only` | `todo.md.txt` only |
| stashes | `git stash list` | 0 |
| tracked paths | `git ls-files` | 724 (214 `lexbrief/**.py`, 159 `tests/**.py`) |
| hooks | `ls .git/hooks` | none active (samples only) |
| author identity | `git config --local/--global --get-regexp ^user\.` | **both unset** |
| remotes | `git remote -v` | `origin` → GitHub `mohithlingosme/agent-j` |
| remote heads | `git ls-remote --heads origin` | `refs/heads/main` = `5215b72` · `refs/heads/archive/agent-j-main-20261228` = `114e9d5` |

Three facts here change what FB-00 recorded, and they are drift **because of the owner's authorised publish**, not because the tree moved underneath:

1. **G-6 is closed.** `docs/manifest_v1/` and `docs/final_build/` are now tracked and published; `HEAD` reproduces the audit pack. FB-00 §7's warning that "HEAD `0d68f3b` does not contain `docs/manifest_v1/`" no longer applies to `5215b72`, and **`FB-02` can now take a baseline against a committed tree**.
2. **G-5 is overtaken by events.** The two unrelated histories were resolved by overwriting `main` with `5215b72`; the previous tip survives server-side as `refs/heads/archive/agent-j-main-20261228`. This directly contradicts `docs/reconciliation/P0_GATE_SUMMARY.md:62`, which records force-push of `main` as "Not proposed", and `:64`, which records the brochure as "deliberately untracked until the owner decides". Both statements are now false as descriptions of current state; they should be re-labelled as superseded, not deleted, since they were accurate when written.
3. **The repo has no committed author identity.** Local and global `user.name`/`user.email` are unset. The earlier commit was made with per-invocation `-c user.name=… -c user.email=…`; nothing was written to Git config. Consequence for `FB-01` acceptance: any future automated commit must carry an explicit identity on the command line, or it fails with "Author identity unknown".

**Prohibited operations not performed in this Goal:** `reset`, `clean`, `checkout --`, `stash`, `rebase`, `filter-branch`, `push`, `commit`, `git config` writes. `docs/final_build/` was the only write location.

## 2. Runtime configuration resolution

The decisive probe: resolve the application's own paths in a fresh interpreter with every `LEXBRIEF_*` and `OLLAMA_*` variable deleted, exactly as `tests/conftest.py` does.

```
RESOLVED_WITH_ENV_STRIPPED
  DEFAULT_DATA_ROOT : C:\LexBrief\data
  data_root         : C:\LexBrief\data
  raw_root          : C:\LexBrief\data\raw
  database_file     : C:\LexBrief\data\lexbrief.db   <-- the live production database
  logs_root         : C:\LexBrief\data\logs
  backups_root      : C:\LexBrief\data\backups
```

`lexbrief/config.py:33` sets `DEFAULT_DATA_ROOT = PROJECT_ROOT / "data"`, and `:193-204` resolves `data_root`/`database_file` through `_env_path(...)` with that default. **The unconfigured state of this application is the production data root.** There is no separate "installed" location and no safe default. Any code path — test, script, REPL — that calls `Settings.from_env()` with no override is pointed at the real 69 MB database.

## 3. Test isolation mechanics (see `TEST_ISOLATION_PROOF.md` for the full proof)

| mechanism | measured |
| --- | --- |
| `tests/pytest.ini` | `testpaths = tests`, `pythonpath = .`, `addopts = -q` — **no `setenv`, no env plugin** |
| `tests/conftest.py` | autouse fixture that **deletes** every `LEXBRIEF_*` / `OLLAMA_*` variable |
| `LEXBRIEF_TEST_ROOT` guard | **absent** from `lexbrief/` and `tests/` |
| `require_test_root()` | **absent** |
| `assert_not_production()` | **absent** |
| files that reach storage with no isolation idiom | **0 of 113** |
| files that read default settings with no isolation idiom | 3 |

The contract clause *"Fail closed if a test points to production data"* is **not implemented**. Nothing in the product refuses a production path. Isolation today is a convention that 137 of 159 test files individually honour, and the conftest fixture works against it by removing the one mechanism (`LEXBRIEF_DATA_ROOT`) that could have provided it globally.

This also means the prior `docs/reconciliation/ISOLATION_PROBE.md` reached a correct verdict by a stated mechanism that does not exist: its runs prefixed `LEXBRIEF_DATA_ROOT=<temp>`, which conftest deletes at fixture setup. The isolation it observed came from each test's own `tmp_path`/`:memory:` usage, not from the prefix.

## 4. Production-data state, read `mode=ro`

| probe | measured |
| --- | --- |
| open mode | `file:...lexbrief.db?mode=ro` |
| write attempt | **refused** — `attempt to write a readonly database` |
| tables | 114 (89 empty, 25 non-zero) |
| rows | 20,503 |
| `schema_migrations` | 12 rows: `6,7,8,9,10,11,12,13,14,15,16,17` |
| `PRAGMA user_version` | **0** |
| row-count fingerprint before / after this inspection | `799dadcfc946f763` / `799dadcfc946f763` — **match**, `moved {}` |
| `data/lexbrief.db` | 69,361,664 bytes, mtime `2026-12-28T06:32:12+00:00` |
| `data/backups/` | 39 files, **858,964,672 bytes (819 MB)** |
| `data/raw` `exports` `social` `media` | 0 files each |
| `data/logs` | 7 files, newest `2026-12-28T06:16:34+00:00` |

The database was **live during this inspection** — `06:32:12` mtime and the `admin/` write at `06:14:15` both post-date the previous measurement — so the fingerprint match is a real proof that this inspection added no rows, not merely that the dataset is idle.

## 5. Operational health, point-in-time

| probe | measured | interpretation |
| --- | --- | --- |
| `Get-NetTCPConnection` on 8790 | **no listener** | Studio panel is not running now |
| `Get-NetTCPConnection` on 11434 | listening, pid 4044 | Ollama is up |
| Free physical RAM | **1,706 MB of 8,073 MB** | above `DEFAULT_MIN_FREE_RAM_MB = 1500` by 206 MB — 1.8 GB of 8 GB |
| `LexBrief Journalist` | Ready · last `12/28/2026 01:22:52` · next `13:22:52` · **last result 1** | non-zero exit |
| `LexBrief Work Selector` | Ready · last `12/28/2026 12:02:32` · next `13:02:32` · last result **0** | hourly, succeeds |
| `jobs` rows by status | 54 `deferred` · 5 `error` · 11 `ok` · 1 `queued` · 1 `running` | 72 total |
| oldest open job | **395.47 h** (created `2026-12-11T19:16:49+00:00`) | +1.13 h since FB-00's 394.34 h |
| last `ok` completion | `2026-12-19T02:07:23+00:00` | unchanged: 9 days with no successful job |
| last `error` | `2026-12-19T02:07:43+00:00` | 20 s after the last success |
| `running` row | `DCRldBX0K91E` · kind `instagram` · `lease_owner=panel` · `lease_expires_at=2026-12-28T06:24:49` | **lease expired ~21 min before the measurement and the row still says `running`** |
| `queued` row | `mig_P02-01` · kind `migration.claim` · created `2026-12-13T11:32:11` · `attempts=0` `max_attempts=0` `timeout_seconds=0` | 348 h old, never claimed, no timeout, no attempt ceiling |
| scheduler tables | `jobs` 72 · `budget_ledger` 0 · **`schedules`, `incidents`, `audit_log` do not exist** | persistence of schedule/incident state lives outside the DB |

Two new findings for `FB-08` (queue diagnosis) that FB-00 did not have:

- The expired-lease `running` row is the concrete failure mode of a killed worker: a `panel` lease was taken at 06:14:49, heartbeats never advanced past that same second, the panel is now down, and no reclaim path moved the row out of `running`. **This was not caused by this inspection** — nothing here started a worker.
- `mig_P02-01` shows `max_attempts = 0` and `timeout_seconds = 0`, i.e. the retry/timeout columns exist but are not populated for that row, which is why a 348 h old job is neither failing nor running.

## 6. Security and owner-approval boundary

| probe | measured |
| --- | --- |
| secret modules | `lexbrief/studio/secrets.py`, `lexbrief/studio/secret_backends.py` (vault-by-name; **no value read in this Goal**) |
| `data/secrets/` vault dir | absent |
| `secret_refs` rows / names | 0 / none |
| `providers` rows | 19 |
| `model_prices` rows | 3 |
| `budget_ledger` rows | 0 |
| `.env` present | **False** |
| `.env.example` variables | 17 — `LEXBRIEF_ADMIN_PORT`, `LEXBRIEF_DATA_ROOT`, `LEXBRIEF_DEPLOY_MODE`, `LEXBRIEF_FEED_URL`, `LEXBRIEF_HTTP_TIMEOUT`, `LEXBRIEF_MAX_ITEMS_PER_SOURCE`, `LEXBRIEF_MIN_FREE_RAM_MB`, `LEXBRIEF_POLITE_DELAY`, `OLLAMA_BASE_URL`, `OLLAMA_KEEP_ALIVE`, `OLLAMA_MAX_CTX`, `OLLAMA_MAX_PREDICT_BRIEF`, `OLLAMA_MAX_PREDICT_EXTRACTION`, `OLLAMA_MAX_RETRIES`, `OLLAMA_RETRY_DELAY`, `OLLAMA_TEMPERATURE`, `OLLAMA_TIMEOUT` — **no API-key name among them** |
| outbound call sites in `lexbrief/` | 19 across 10 modules (`ai/client.py`, `bench.py`, `connector_eval.py`, `distribute/http.py`, `power/audit.py`, `providers/checks.py`, `providers/flux.py`, `startup.py`, `studio/envsettings.py`, `studio/netguard.py`) |
| hosts pinned in `lexbrief/policy.py` | `oauth2.googleapis.com` |
| own secret scan of the tracked set | 718 files scanned, 6 skipped (binary), **21 pattern hits, 17 self-labelled test/fixture** |

The 21 hits were inspected with **values masked**, recording only rule name, path, line and match length. 17 are inside test fixtures by their own path. The 4 outside tests are in `docs/manifest_v1/_generate_queue_diagnosis_log.txt` (lines 45, 46, 51, 52) and are `CITATION` transcript lines quoting code identifiers — `'FREE_AND_AVAILABLE'`, `'min…'`, `'QUE…'`, `'queued'` — not credentials. That file was published in `5215b72`; the published pack is clean.

Boundary conclusions that hold today:

- No metered provider can be reached from this workspace as configured: no `.env`, no vault, `secret_refs` empty, and `providers/checks.py` refuses to mark a paid route available from a free probe.
- Historical envelopes (₹1,000/month, ₹640 warning, ₹800 hard stop, ₹500 hosting) are **not** present as approvals anywhere measured, and `budget_ledger` is empty. They remain un-authorised amounts, not standing permissions.
- Owner gates cannot be inferred from silence. Nothing in this Goal constitutes a decision on `OD-02`…`OD-08` or D-1/D-2/D-5.

## 7. What FB-01 makes safe to run next, and what it does not

Safe on this baseline, in order:

1. `FB-02` — a test-suite baseline against committed HEAD `5215b72`. Still needs an **explicit owner go-ahead**, because it is the first action in the programme that executes product code rather than reading it, and because §3 shows nothing will stop it writing to `data/lexbrief.db` if a future test omits its local idiom.
2. `FB-03`/`FB-04` — static surface and traceability work; already partly delivered here.
3. Any inspection-class task, including re-runs of the two probes in this directory.

Not safe without a decision first:

- draining, cancelling or expiring the 56 open job rows (owner decision D-1), including the stale-lease `running` row;
- running migrations against `data/lexbrief.db` — `schema_migrations` and `user_version` disagree (12 rows / max 17 / 0), which is D-5;
- enabling a metered model route (needs OD-02/OD-03 plus four unset variables).

## 8. Unverified after this Goal

- **No test has been executed here**, so "0 files that reach storage without isolation" is a static conclusion, not a runtime proof of no production write. The only way to close it is `FB-02`, which is not authorised in this Goal.
- Whether the `panel` worker that left the stale lease is still running under another pid — `Get-CimInstance` failed to render command lines in this shell and was not retried; the port probe is the evidence used instead.
- Whether `data/backups/` (819 MB, 39 files, newest 2026-12-27) is a designed retention set or an unbounded accumulation; nothing in this Goal read a backup.
- `schedules`, `incidents` and `audit_log` have no tables; where that state lives was not traced.
- The 4 `docs/` secret-scan hits were classified by reading masked context, not by an automated false-positive rule.

Transcript: `_fb01_run2_log.txt` (and the superseded first pass `_fb01_measurements.json` history). Machine data: `_fb01_measurements.json`, `_fb01_test_isolation_matrix.json`.
Regeneration: `python -I docs/final_build/_measure_fb01_baseline.py`.
