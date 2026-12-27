# Baseline Test Report — LexBrief Personal Brand & PR System V1

Status: audit deliverable, V1 baseline (Part C3 item 7).
Measured: 2026-12-19, 22:26 IST → 23:36 IST (16:56Z → 17:36Z).
Host: `Latitude`, Windows 10 22631, Python 3.11.9, 8,073 MB RAM, 4 CPUs.
Repository: `C:\LexBrief`, HEAD `6ba7850` ("P1-01/P1-02 evidence: baseline tag and the clean-clone run"),
**185 dirty paths** — the R0–R11 programme is present only in the working tree, not committed.
Nothing in this report is inferred from documentation; every number below was produced by a command run in
this session or is quoted with the evidence file it came from.

## 1. What was run

A full-suite run of the repository's own test gate, started against the working tree as found, with no
source, test, configuration or database edits made to influence the result.

| Item | Value | Source |
|---|---|---|
| Interpreter | `C:\LexBrief\.venv\Scripts\python.exe` (`.venv`, Python 3.11.9) | process table |
| Runner | pytest 8.4.2, repo config `pytest.ini` (`testpaths = tests`, `pythonpath = .`, `addopts = -q`) | read file |
| Collection | **3,557** test cases across **158** `tests/test_*.py` files | JUnit XML + `ls` |
| Result | **3,556 passed · 1 skipped · 0 failed · 0 errors** | JUnit XML tally |
| Exit code | **0** | run log tail |
| Wall time | **4,192.002 s** (69.87 min) | JUnit XML `time` |
| Started | 2026-12-19T22:26:57.29+05:30 | JUnit XML `timestamp` |
| Artifacts | `C:\Users\mohit\.qoder\tmp\lexbrief_audit\pytest_baseline.xml` (452,407 B), `pytest_baseline.log` (4,192 B) | `ls` |

The invocation was the stored gate's command (`.venv\Scripts\python.exe -m pytest -o addopts= -q -rs
--no-header`, recorded in `docs/evidence/r11/release_gate_evidence.json` → `command`) with a
`--junitxml` target added, run in the background from `C:\LexBrief`. This report deliberately does not
claim byte-level identity of flags beyond what the produced artifacts show: the progress log is `-q`
shaped and carries no skip summary, so `-rs` did not take effect in this run; the skip was instead
identified from the XML.

## 2. Comparison with the stored R11 release gate

The R11 gate evidence on record (`docs/evidence/r11/release_gate_evidence.json`, generated
2026-12-18T17:02:00Z) was **reproduced exactly in counts** and is therefore still a valid claim:

| Metric | Stored R11 gate | This baseline run | Delta |
|---|---|---|---|
| Collected | 3,557 | 3,557 | 0 |
| Passed | 3,556 | 3,556 | 0 |
| Skipped | 1 | 1 | 0 |
| Failed / errored | 0 / 0 | 0 / 0 | 0 |
| Exit code | 0 | 0 | — |
| Duration | 1,881.04 s | 4,192.002 s | **+2,310.96 s (2.23×)** |
| Gate checks | 9/9 pass | not re-run through the gate wrapper | see §6 |
| Gate-critical files | 73 | n/a (all 158 files ran) | — |

**The duration difference is not a regression in the tests.** The owner's `LexBrief Journalist`
scheduled task fired at 22:51:21 IST, mid-suite, and ran a real local-model pipeline on the same 8 GB
host (`scripts/run_journalist.py`, PIDs 17568 and 10496, created 22:51:56). Two `deepseek-r1:latest`
calls in that window took 1,531.9 s and 518.1 s of wall time by themselves
(`agent_runs` 207 and 208). The suite still finished green while contending with production work, which
is itself a measured observation about the throughput constraint (gap R-21).

The stored gate additionally records host telemetry (`memory_before.total_mb` 8,073.1,
`available_mb` 3,696.4, `load_percent` 54; `memory_after.available_mb` 3,593.9). This baseline run did
not capture memory telemetry — the JUnit XML does not carry it — so those figures are quoted, not
re-measured.

## 3. The one skip

| Field | Value |
|---|---|
| Test | `tests/test_studio_secrets.py::test_off_windows_the_vault_refuses_rather_than_falling_back` (line 191) |
| Reason string | "the non-Windows refusal is what is under test here" |
| Allow-listed? | **Yes** — it is the single entry in `critical_skip_allowlist` in `release_gate_evidence.json` |
| Gate effect | `critical_skipped_unexpected = []`, `critical_failed = []` — so it does not fail the gate |
| Why it is benign | The test asserts the *non-Windows* refusal branch. The Windows DPAPI path (read, write, rotation, revocation) runs and passes elsewhere in the same file, on this Windows host. |

This is the same skip the stored gate allowed; no new skip appeared in this run.

## 4. Slowest cases (all passing)

| Time | Test |
|---|---|
| 87.9 s | `test_studio_phase8_api::test_knowledge_api_stats_notes_search_and_rebuild` |
| 76.7 s | `test_studio_phase8_ui::test_operations_page_registers_lists_and_toggles_agents` |
| 76.1 s | `test_studio_phase8_api::test_schedules_api_creates_toggles_and_runs_due_to_approval` |
| 65.4 s | `test_studio_panel::test_api_secrets_never_echo_values` |
| 55.5 s | `test_studio_phase7_ui::test_phase7_ui_performance_gate_comparison_and_read_only` |
| 52.9 s | `test_studio_scripts::test_scripts_page_generate_regenerate_edit_and_diff_flow` |
| 49.4 s | `test_studio_publishing::test_publishing_api_auth_csrf_validation_and_flow` |
| 43.7 s | `test_studio_panel::test_api_brand_and_settings_contracts` |

These are Flask/`test_client` and Playwright-HTML cases, not PySide6 cases; they are the practical lower
bound on any future "run the suite" owner action on this host (see OPS-002 throughput context).

## 5. Live-data integrity during the audit window

**This section exists because the live database hash moved, and the reason is material to Part K
condition 12.**

### 5.1 Observation

| Checkpoint | `data/lexbrief.db` md5 | Size |
|---|---|---|
| Baseline snapshot, 22:26 IST | `99a999761e391b05c953371b10d6a017` | 55,812,096 B |
| Re-checked after every audit probe | `99a999761e391b05c953371b10d6a017` (unchanged) | — |
| 23:36 IST, after the suite and the scheduled run | `49a4bc8e1828466478e2e0b75394f5c3` | 56,504,320 B |

Filesystem evidence at 23:35: `lexbrief.db` mtime 23:01:19 (a WAL checkpoint into the main file),
`lexbrief.db-wal` 4,124,152 B mtime 23:35:42, `lexbrief.db-shm` mtime **22:51:59**.

### 5.2 Attribution — the writer was the owner's own scheduled production run

| Evidence | Value |
|---|---|
| Scheduled task | `LexBrief Journalist`, `LastRunTime` 19/12/2026 22:51:21 |
| Process | `"…python.exe" -X utf8 "scripts\run_journalist.py"` PIDs 17568, 10496 — CreationDate 19/12/2026 22:51:56 |
| Ledger row | `runs.run_id = 20261219T172159472783Z`, `command = run-journalist`, `status = running` |
| Pre-run backup it created | `data/backups/lexbrief-20261219T172156951858Z.db` (+ `-wal`, `-shm`) and `last_backup.txt` |
| Its raw fetch dumps | `data/raw/{barandbench,businessstandard,googleai,huggingface,inc42,indiankanoon,livelaw,…}/articles.json`, `failed.json` |
| Its model calls | `agent_runs` 207/208 and `provider_calls` 192/193 for `evt_9aaadc068cc8`, provider `ollama`, model `deepseek-r1:latest`, `cost_inr 0.0` |
| Second task | `LexBrief Work Selector`, `LastRunTime` 19/12/2026 23:02:32 |

No pytest process and no `run_journalist` process other than the above pair existed at 23:36, and the
only files under `data/` touched in 22:26–23:40 are the 35 listed pipeline artifacts.

### 5.3 Row-count differential, baseline → 23:36

| Table | 22:26 | 23:36 | Δ | Explanation |
|---|---|---|---|---|
| `articles` | 4,089 | 4,153 | +64 | scheduled scrape stage |
| `event_sources` | 4,089 | 4,153 | +64 | scheduled scrape stage |
| `events` | 3,656 | 3,715 | +59 | scheduled process stage |
| `runs` | 205 | 206 | +1 | the running row above |
| `agent_runs` | 206 | 208 | +2 | extraction + brief for one event |
| `provider_calls` | 191 | 194 | +3 | same, plus one more local call |
| `content_items` | 77 | 78 | +1 | brief output for the new event |
| `content_versions` | 87 | 88 | +1 | its version row |
| `content_states` | 101 | 102 | +1 | its state row |
| `briefs` | 77 | 78 | +1 | its brief row |
| `evidence_claims` / `evidence_links` / `citations` | 1,213 / 1,366 / 202 | 1,235 / 1,395 / 205 | +22 / +29 / +3 | evidence capture for the same item |
| `jobs` | 66 (49 deferred · 11 ok · 5 error · 1 queued) | **66, same split** | 0 | queue untouched — owner gate #14 still open |
| `publications` / `publication_records` | 5 / 0 | 5 / **0** | 0 | nothing published |
| `media_assets` / `seo_records` | 15 / 36 | 15 / 36 | 0 | untouched |
| `providers` / `model_prices` / `publish_controls` / `verification_reports` | 19 / 3 / 6 / 5 | identical | 0 | untouched |
| `schema_migrations` | 12 | 12 | 0 | no migration ran |
| `meta.schema_version` | 17 | **17** | 0 | no schema change |
| Table census | 114 (excl. `sqlite_sequence`) | 114 (excl. `sqlite_sequence`) | 0 | `sqlite_master` rows are 115 including that internal table — the recorded "114" is the non-internal count and needs no correction |
| `knowledge_fts` / `passages` | (not built) | **0 rows** | 0 | retrieval index still never populated on live data |

### 5.4 Conclusion on condition 12

Every change in the live data root during the audit window is attributable to the installation's own
scheduled production run. The audit itself used read-only access throughout
(`sqlite3.connect('file:data/lexbrief.db?mode=ro', uri=True)`, `python -m lexbrief.hardening slo|posture|checklist`),
made no writes, made no cloud/paid model call (`provider_calls` contains **0** non-`ollama` rows ever,
and `cost_inr` sums to 0.0), touched no credential, secret, publishing control, DNS record or external
account, and changed no source file to influence a result. The `AS_BUILT_BASELINE.md` §3.1 snapshot is
therefore still a correct record **as of 22:26 IST**; §5.3 above is the drift record, and the snapshot is
kept unedited rather than quietly restated.

One caveat is recorded rather than hidden: `tests/conftest.py` is an `autouse` fixture that deletes every
`LEXBRIEF_*` and `OLLAMA_*` variable before each test, and `lexbrief/config.py:193` falls back to
`DEFAULT_DATA_ROOT = PROJECT_ROOT / "data"` when `LEXBRIEF_DATA_ROOT` is absent. Isolation therefore
depends on each test re-pointing the environment itself — the repo's convention is a
`_settings(monkeypatch, tmp_path)` helper that sets the roots before calling `Settings.from_env()`
(138 `Settings.from_env()` call sites across 69 test files, e.g. `tests/test_admin_panel.py:36-47`).
This run left no test-owned rows in the live database, so the convention held — but it holds by
convention, not by construction, and there is no automated assertion that a test never resolves to the
live root. Logged as risk **R-28**.

## 6. What the suite does *not* prove

Recorded so that no downstream goal mistakes a green suite for a verified product.

1. **It does not re-establish the R11 gate.** This was a bare pytest run, not
   `python -m lexbrief.hardening gate`, so the 9 gate checks, the 73-file critical set classification and
   the evidence JSON were not regenerated. The stored gate file remains the authority, and it is
   consistent with this run.
2. **The release checklist still fails on SLO state.** Fresh `python -m lexbrief.hardening checklist`
   (this session, 22:31 IST, `docs/../fresh_checklist.json`, digest
   `bfe7c6bcd58d18e8061f9cffd13c4af6658460555206f7c3a3edbd3e6a4aa311`): 7 pass · **1 fail** · 1
   pending_owner · 0 unmeasured, `engineering_ready: false`, `ready_for_owner_signoff: false`. The failing
   item is `slo_state` — "overall breached: met=2, at_risk=1, breached=1, unmeasured=4" — caused by the
   49 deferred `model.extraction` jobs (oldest `job_EdiaWWJ_3s3c`, created 2026-12-11T19:16:49Z), i.e.
   owner gate #14. **A passing test suite does not clear it.** `security_posture` is ok=10 · warning=2 ·
   fail=0.
3. **Desktop behaviour is partially covered, not uncovered.** Correction to the first draft of the
   baseline: `tests/test_r10_desktop.py` contributes **32 passing cases** that construct real PySide6
   widgets under `QT_QPA_PLATFORM=offscreen` (17 publishing destinations, 14 control-room sections,
   FR-008 states, action handlers, "reads do not write"). What remains unproven is the *on-screen*
   application: no packaged/`desktop.cmd` session was launched, no live-data UI was observed, and no
   screenshots exist. Verification gap **V-01** is narrowed to that.
4. **No rendering or media proof.** 12 test files use Playwright against Flask HTML, but no rendered
   screenshot or video proof was captured in this baseline. `ffmpeg`, `piper` and `whisper.cpp` are not on
   PATH (`TEMPORARILY_UNAVAILABLE`), so video/TTS/ASR paths cannot be exercised end-to-end at all until
   the owner installs them.
5. **External connectors stayed mocked.** No social, search-console, hosting or DNS call was made;
   connector tests run against stand-ins. Nothing in this report evidences a live post.
6. **No dependency vulnerability scan.** `pip-audit` is not installed in `.venv` and was not run; the
   security posture warnings are the app's own checks, not a supply-chain scan.
7. **TOTP recovery-code handling was not inspected** against a live account, and the empty-table findings
   (`qc_*`, `campaigns`, `site_*`, `analytics_*`, `legal_*`, `brand_*`, `documents`, `dossiers`,
   `social_accounts`, `channel_connectors`, `source_registry`, `fetch_state`, `source_health`) mean large
   parts of the V1 register describe schemas that hold no records yet — green tests for those modules
   prove code paths, not content.

## 7. Reproduction

```powershell
cd C:\LexBrief
.\.venv\Scripts\python.exe -m pytest -o addopts= -q -rs --no-header `
  --junitxml=C:\Users\mohit\.qoder\tmp\lexbrief_audit\pytest_baseline.xml
```

Expect ~70 minutes while a scheduled journalist run is active, ~31 minutes on an idle host. To avoid
contending with production work, pause `LexBrief Journalist` and `LexBrief Work Selector` first —
that is an owner action, not an audit action, and was not done here.

## 8. Verdict

The repository's own test gate is **reproducible and green on the as-found working tree**: 3,557
collected, 3,556 passed, 1 allow-listed skip, 0 failures, exit 0, matching the stored R11 gate exactly.
That is the strongest single fact in the baseline: the R0–R11 platform code is not merely present, it is
regression-covered. It is **not** evidence that V1 is complete — the release checklist still fails on
SLO state, the identity/content/website/PR/analytics layers are empty tables, and the production
behaviour those layers need is gated on owner decisions. The gap between "suite green" and "V1 live" is
what `GAP_AND_RISK_REGISTER.md` and `V1_IMPLEMENTATION_ROADMAP.md` quantify.
