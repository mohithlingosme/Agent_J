# FB-01 — Test isolation proof

Programme: LexBrief Final Build · task `FB-01` deliverable 2 of 2 · class **static inspection, no test executed**.

MEASURED_AT_COMMIT `5215b72` · measured `2026-12-28T06:45:09+00:00` · 159 files under `tests/` · per-file flags in `_fb01_test_isolation_matrix.json` · transcript `_fb01_run2_log.txt`.

## Verdict

**Isolation is a per-file convention, not an enforced property of the environment.** Today every test file that reaches storage carries at least one isolation idiom of its own, so the suite is clean *by discipline*. Nothing in `lexbrief/` or `tests/` would stop a single new test from writing the production database, and the shared fixture actively removes the one override that could have stopped it.

Two of the three clauses of the FB-01 execution contract therefore fail as *design* while passing as *current fact*:

| contract clause | status | evidence |
| --- | --- | --- |
| "run tests only against isolated temporary data roots" | **true by convention, unenforced** | 113 of 113 storage-touching files carry an idiom (§2); no mechanism imposes it |
| "Fail closed if a test points to production data" | **not implemented** | `LEXBRIEF_TEST_ROOT`, `require_test_root`, `assert_not_production` all `absent` |
| "the live database must be opened `mode=ro` only" | **holds for inspection code** | write refused; `repo.connect()` always takes an explicit path (`lexbrief/storage/repo.py:32`) |

## 1. The mechanism chain, measured

```
pytest.ini          testpaths = tests · pythonpath = . · addopts = -q
                    -> no setenv directive, no env-plugin line
conftest.py:9-14    @pytest.fixture(autouse=True) def clean_lexbrief_env(monkeypatch)
                        for name in os.environ:
                            if name.startswith(("LEXBRIEF_", "OLLAMA_")):
                                monkeypatch.delenv(name, raising=False)
                    -> every LEXBRIEF_* override is REMOVED before each test
config.py:33        DEFAULT_DATA_ROOT = PROJECT_ROOT / "data"
config.py:193-204   data_root   = _env_path("LEXBRIEF_DATA_ROOT", DEFAULT_DATA_ROOT)
                    database_file = _env_path("LEXBRIEF_DB_FILE", data_root/"lexbrief.db")
                    -> with the env stripped, resolution lands on the live file
```

Subprocess proof, run with `-I` and the same stripping conftest applies:

```
RESOLVED_WITH_ENV_STRIPPED  database_file = C:\LexBrief\data\lexbrief.db
                            data_root     = C:\LexBrief\data      (69,361,664 bytes, 20,503 rows)
```

So the chain is: conftest deletes the override → `Settings.from_env()` returns the production root → `Repository`/`connect()` receives that path → the write succeeds, because no guard stands between them. **The prefix `LEXBRIEF_DATA_ROOT=<temp>` that `docs/reconciliation/ISOLATION_PROBE.md` recorded on its three runs was a no-op**; it was deleted at fixture setup. That pack's conclusion (no production rows moved) was right, and its stated mechanism was wrong. Worth knowing before `FB-05` builds a harness on the same assumption.

## 2. Per-file census, all 159 test files

Idiom definitions are the ones the probe uses verbatim, so this table is reproducible:

| flag | rule | files |
| --- | --- | --- |
| `mem` | literal `":memory:"` / `':memory:'` | 63 |
| `tmp` | `tmp_path` or `tmpdir` | 105 |
| `tmpf` | `NamedTemporaryFile` / `mkdtemp` / `TemporaryDirectory` | 0 |
| `root` | `LEXBRIEF_DATA_ROOT` / `data_root` / `database_file` mentioned | 81 |
| `iso` | any of `mem` `tmp` `tmpf` `root` | **137** |
| `settings` | `Settings.from_env()` or `get_settings(` | 69 |
| `storage` | `Repository(` / `connect(` / `get_conn` / `storage import` | 113 |

| exposure question | count | files |
| --- | --- | --- |
| reaches storage, **no** isolation idiom | **0** | — |
| reads default settings, **no** isolation idiom | 3 | `test_ai_prompts_client.py`, `test_evaluation.py`, `test_policy.py` |

The three were then read, not inferred:

- `tests/test_policy.py:29,46` — `settings = Settings.from_env()` then `pytest.raises(policy.PolicyViolation, match="only http")` around `policy.guard("file:///C:/LexBrief/data/lexbrief.db", capability="news")`. **The production path here is the string being refused.** It is a guardrail *assertion*, and it is the closest thing in the suite to a production-safety test.
- `tests/test_ai_prompts_client.py:129,191,192,226` — reads `ollama_max_ctx` / `ollama_keep_alive` and builds `OllamaClient(Settings.from_env(), http=http, memory_probe=memory)` with injected fakes. No storage call.
- `tests/test_evaluation.py:169,198,217` — `Settings.from_env(), golden, limit=0, dry_run=True`. Depends on the callee honouring `dry_run`; that coupling is unverified here.

**A correction, stated plainly because it supersedes a number raised earlier in this Goal.** An interim pass of this census used only `tmp_path` plus a narrow root check and reported *"31 files touch storage with no isolation"*. That figure was wrong — it ignored the `":memory:"` idiom, which `tests/test_storage_repo.py` and 62 others actually use. The published figure is **0**, and the 31 must not be quoted. The list of 31 was: `test_analytics_learning`, `test_analytics_store`, `test_budget`, `test_content_feedback`, `test_content_lifecycle`, `test_content_sync`, `test_distribute_http`, `test_distribute_store`, `test_evidence_ledger`, `test_evidence_report`, `test_jobs`, `test_migrations_v5`…`v17`, `test_r4_legal_brief`, `test_r4_watchlists`, `test_r5_eic`, `test_r5_experts`, `test_r6_incidents`, `test_r6_qc`, `test_r7_newsletter_dns`, `test_r8_connectors`, `test_r9_analytics`, `test_storage_repo`, `test_studio_goals` — every one of which resolves `connect(` against a temp root or `:memory:`.

## 3. The residual risk is structural, and it is cheap to close

Nothing found in the suite today writes production. What is missing is the property that would keep that true:

1. No sentinel: no `LEXBRIEF_TEST_ROOT` marker, no `require_test_root()` in `lexbrief/storage/`, no `assert_not_production()`.
2. `Repository(connect(path))` accepts any path, including the resolved default, silently.
3. conftest removes the global override instead of setting one. An autouse fixture that *set* `LEXBRIEF_DATA_ROOT` to a `tmp_path_factory` root — or a `pytest.ini` `setenv` — would make isolation a property of the harness rather than of each author's memory.
4. 16 modules outside `lexbrief/storage/` call `sqlite3.connect` directly (`admin/panel.py`, `startup.py` ×4, `backup.py` ×3, `restore.py` ×5, plus the 10 `*_eval.py` harnesses). Each is an independent place that would need its own guard.

None of these are test-execution findings; they are the reason `FB-02`'s result needs a fingerprint check around it, exactly as this Goal did: pre-run and post-run row-count fingerprints both `799dadcfc946f763`, `moved {}`.

## 4. How to run `FB-02` safely on this baseline

Recorded as a reviewable plan only — **not executed, not authorised in this Goal**:

1. Snapshot the fingerprint and `data/lexbrief.db` size/mtime (`mode=ro`).
2. Run with an explicit override **and** verify it survived: `LEXBRIEF_DATA_ROOT=<temp>` plus a one-off test that asserts `Settings.from_env().data_root != DEFAULT_DATA_ROOT` — the assertion is what conftest currently defeats.
3. Re-fingerprint the live DB; require `moved {}` and unchanged bytes/mtime. Any moved table means the run touched production and the baseline is void.
4. Do not run `*_eval.py` harnesses in the same pass; they hold their own `sqlite3.connect` calls.

## 5. Posture of this Goal, self-proved

- `data/lexbrief.db` opened `mode=ro` three times; `create table` refused each time.
- Row-count fingerprint identical before and after, `moved {}` — while the database was concurrently live (mtime `06:32:12`), so this is not an idle-dataset artefact.
- Writes: `_fb01_measurements.json`, `_fb01_test_isolation_matrix.json`, `_fb01_run2_log.txt`, `SAFE_EXECUTION_BASELINE.md`, this file — all under `docs/final_build/`.
- No worker invoked, no job read-modified (all `jobs` queries were `select`), no provider called, no credential value read, no test executed, no migration run, no Git history change.
