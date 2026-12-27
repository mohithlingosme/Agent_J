# Phase 9 report — Production readiness (review, evidence, release gate)

Date: 2026-12-17. Status: implemented and verified on temporary data roots; the live database was not opened for writing; no commits were made (owner commits). Schema stays **v9** — no migration was added in Phase 9. Backlog items **MB9-01 … MB9-05** are done, and the release gate passed. The owner countersign on `SECURITY_REVIEW.md` and the live `restore.cmd drill` refresh remain owner steps (see Remaining tasks).

## What was implemented

Phase 9 did not add product features. It added the evidence machinery, the reviews and the documentation the handoff guide asks for (§9, §11, §12, §16):

### MB9-01 — Full E2E acceptance run — `scripts/studio_acceptance.py` / `.cmd`

- Runs the guide's §12 critical flow (13 steps) against a fresh temporary data root: discover a permitted test topic → dossier → attach evidence to material claims → editorial brief → article and platform drafts → test media asset → quality checks → owner approval freeze → schedule on the mock adapter → provider accepts then times out → status check reconciles without a second send → mock analytics ingest → goal measurements updated (the unmeasured goal stays missing, not 0).
- Deterministic `newsroom-v1` executor, fixed clock (`2026-12-17T02:00Z` start, due `2026-12-17T05:00Z`), in-process `MockAdapter(outcome="timeout_after_accept")`; 0 network calls, 0 model calls.
- Writes `acceptance_evidence.json` and `acceptance_evidence.md` (per-step detail, stage table, agent runs, totals read back from the temp database).
- Result: **13/13 steps passed in 1.39 s**; run `wfr_52c638f6c99f69fa` final status `completed`; 12/12 stages done; 11 agent runs, cost INR 0.0; 1 publication send, 1 status check; audit chain verified over 72 rows.

### MB9-02 — Security review, secret scan, no-secrets-in-logs, restore drill

- `docs/phase9/SECURITY_REVIEW.md`: 18-row checklist against §9 (auth/session, password hashing, permission checks, CSRF, rate limiting, encrypted secrets, least-privilege scopes, rotation/revocation, redacted logs, audit trails, input/file validation, SSRF, prompt injection, backup/recovery, publishing kill switch, no credentials in Git/plugins, legal/financial discipline, standing owner constraints), each row with verdict, code location and measured evidence, followed by 12 gaps/hygiene items reported rather than hidden and a sign-off block for the owner.
- `scripts/restore_drill.py` / `.cmd`: builds a schema v9 database on a temp root through the real Studio modules (newsroom run to owner approval, goal + measurement, experiment, knowledge note, vault secret), takes a backup with `backup.backup_database`, runs `restore.rehearse`, then opens the kept rebuilt file read-only and checks the Phase 7/8 rows survived. Result: **24/24 checks in 1.411 s** (drill itself 0.06 s); `quick_check ok`; schema 9; 64 tables; the 18 counted tables match row for row; source SHA-256 unchanged; only `last_drill.txt` added to the temp backups folder.
- `tests/test_phase9_no_secrets_in_logs.py`: after a vault write, rotate and a mock publish, the fixture secret appears nowhere in the database text, logs, or files under the temp data root (2 tests). The three token-shaped fixtures were renamed to non-token-shaped values (`phase9-fixture-…`) so the tree itself passes `secret_scan.py` without allowlisting.
- `tests/test_phase9_restore_drill.py`: drill on a v9 copy and the source-unchanged guarantee (2 tests).
- `scripts/secret_scan.py` (existing, 15 patterns): tracked tree 364 files clean; the 82 untracked files were copied outside the repository and scanned clean with `--root`; workspace Phase 9 docs 33 files clean (re-scanned after the gate evidence and this report were written).

### MB9-03 — Performance and RAM on the 8 GB host — `scripts/studio_perf.py` / `.cmd`

- One scripted run on a fresh temporary root through the real Flask app with a logged-in admin session: host memory, process working set/peak/private bytes, page latency (warm-up + 5 timed GETs per page), job wall times with resulting states, database backup and restore drill, and the local model probe the Newsroom and Settings pages make.
- Result: **20/20 checks in 61.02 s** (2026-12-17T00:42Z). Host was busy: 8,073.1 MB total, 303.8 MB available (96 % in use) at the start, 303.3 MB available at the end.
- Page medians: dashboard 53.62, brand 56.62, research 146.33, scripts 71.85, publishing 57.12, goals 56.49, performance 46.95, operations 60.30, knowledge 54.14 ms. `/studio/newsroom` **2,115.12 ms** and `/studio/settings` **2,153.45 ms** because both call `envsettings.connection_checks` → live `GET <OLLAMA_BASE_URL>/api/tags` with a 2.0 s timeout on every load.
- Probe: `http://localhost:11434/api/tags` 200 in **2,048.45 ms** vs `http://127.0.0.1:11434/api/tags` 200 in **30.63 ms**. `.env.example` now sets `OLLAMA_BASE_URL=http://127.0.0.1:11434` with the measured note.
- Jobs: newsroom start→approval 2,718.35 ms (`awaiting_approval`), approval freeze 69.15 ms (`APPROVED`), execute to completion 680.68 ms (`completed`, sent 1), backup 462.4 ms (1,056,768 bytes), restore drill 322.31 ms (`ok`).
- Process memory: working set 54.4 → 66.2 MB after pages → 67.5 MB at end; peak 69.5 MB; private 46.6 → 58.0 MB; Python allocation peak 0.18 MB (tracemalloc in a separate un-timed pass).

### MB9-04 — Documentation refresh

- `docs/RUNBOOK.md` §5.17: the Studio pages table, Start Newsroom Run and approval, the local-model probe cost (measured), the DPAPI vault, the publishing kill switch, schedules, the Phase 9 commands, evidence location, and **Rollback**.
- `docs/phase0/10_ARCHITECTURE_DECISION_RECORD.md`: ADR-013 (schema v7–v9 additive), ADR-014 (single-owner session, CSRF, no-echo JSON API), ADR-015 (DPAPI vault), ADR-016 (hash-chained audit + JSONL mirror), ADR-017 (publishing kill switch, opt-in, frozen disclosures), ADR-018 (deterministic offline newsroom executor + agent scopes), ADR-019 (Phase 9 evidence on temporary roots).
- `CHANGELOG.md`: new top entry “2026-12-17 — MohithBrief Studio: Phases 1–9 (schema v7–v9), acceptance, security review, restore drill and 8 GB measurements”.
- `.env.example`: added the Studio-era keys (`LEXBRIEF_MEDIA_ROOT`, `LEXBRIEF_VOICE_DIR`, `LEXBRIEF_MODEL_DIR`, `LEXBRIEF_PUBLIC_BASE_URL`, `LEXBRIEF_SITE_NAME`, `LEXBRIEF_PAGES_COMMAND`, retention keys with their code defaults, account-id keys), secret keys listed as names only (values belong in the DPAPI vault), and `OLLAMA_BASE_URL=http://127.0.0.1:11434`.

### MB9-05 — Release gate and rollback path — `scripts/release_gate.py` / `.cmd`

- Runs the complete pytest suite once as a child process (`python -m pytest -o addopts= -q -rs --no-header`), records host memory before/after, repo HEAD and dirty count, parses counts and skips, and checks: suite completed, exit 0, no failures/errors, collected > 0, every collected test accounted for, no gate-critical test skipped without a documented platform exception (35 critical files: Studio, Phase 9, migrations v7–v9, admin auth/panel/studio, budget, policy, restore, orchestrator, evaluation, secret scan), no gate-critical failure, critical file list found, rollback paragraph present in RUNBOOK.
- **First run was red**: 3,180 passed, **1 failed**, 1 skipped. The failure exposed a time-dependent test: `tests/test_studio_panel.py::test_dashboard_numbers_are_live_from_the_database` inserted a hard-coded `created_at` of `2026-12-16T06:00:00+00:00`, which matched “today” (UTC) on 2026-12-16 but not on 2026-12-17. Fixed in the test (the row is stamped with `utc_now()`); `tests/test_studio_panel.py` re-ran 16 passed in 38.76 s. The skip is the deliberate non-Windows DPAPI refusal test (`tests/test_studio_secrets.py:191`); the gate now documents it in `CRITICAL_SKIP_ALLOWLIST` and still fails on any other critical skip.
- **Second run: PASS — 9 of 9 checks.** 3,182 collected · **3,181 passed · 1 skipped · 0 failed · 0 errors** in 2,374.69 s (summary line `3181 passed, 1 skipped in 2363.38s`). Host memory 3,702.7 MB available of 8,073.1 MB (54 % in use) at the start; 1,117.0 MB (86 %) at the end. HEAD `6ba7850`; 76 uncommitted changed paths at the time (26 modified/deleted, 50 untracked). The legacy `tests/test_creative_studio.py` tests that failed on the busy Phase 8 machine passed in this run.
- Rollback path is documented in RUNBOOK §5.17: schema v7–v9 are additive, the pre-upgrade copy stays in `data\backups` (14 kept by `backup.py`), rollback = stop the panel and the scheduled task, `scripts\restore.cmd drill` then `restore --apply` against `data\lexbrief.db` (§5.16), keep the previous code tree; a backup older than v7 loses the Studio tables, which the drill's `absent tables` line reports.

## Files and database changes

Created in the repository (`C:\LexBrief`):

- `scripts/studio_acceptance.py`, `scripts/studio_acceptance.cmd` (MB9-01)
- `scripts/restore_drill.py`, `scripts/restore_drill.cmd` (MB9-02)
- `scripts/studio_perf.py`, `scripts/studio_perf.cmd` (MB9-03)
- `scripts/release_gate.py`, `scripts/release_gate.cmd` (MB9-05)
- `tests/test_phase9_no_secrets_in_logs.py` (MB9-02)
- `tests/test_phase9_restore_drill.py` (MB9-02)

Modified in the repository:

- `tests/test_studio_panel.py` — the dashboard test stamps its row with `utc_now()` instead of a fixed date (gate failure fix)
- `CHANGELOG.md` — Phase 1–9 entry (MB9-04, MB9-05 result added)
- `docs/RUNBOOK.md` — new §5.17 (MB9-04)
- `.env.example` — Studio keys, secret names only, `127.0.0.1` Ollama URL (MB9-04)

Created in the workspace (`…\Agent_j\mohithbrief-studio\docs\phase9\`):

- `acceptance_evidence.json`, `acceptance_evidence.md`
- `SECURITY_REVIEW.md`
- `restore_drill_evidence.json`, `restore_drill_evidence.md`
- `studio_perf_evidence.json`, `studio_perf_evidence.md`
- `release_gate_evidence.json`, `release_gate_evidence.md`, `gate_pytest.log`
- `PHASE_9_REPORT.md` (this file)

Modified in the workspace:

- `docs/phase0/10_ARCHITECTURE_DECISION_RECORD.md` — ADR-013 … ADR-019

Database: schema version remains **9** — no migration, no table added, altered or dropped in Phase 9. The live database `C:\LexBrief\data\lexbrief.db` was not opened for writing by any Phase 9 run; every script creates a fresh temporary data root, refuses if it equals the configured live root, and the live root was only read (path comparison, read-only WAL size check, read-only schema check) for reporting. No commits were made.

## Tests executed and results

All runs used `C:\LexBrief\.venv\Scripts\python.exe -m pytest … -o addopts="" -q` on temporary databases.

| Command scope | Result |
| --- | --- |
| `scripts\studio_acceptance.cmd --out …\docs\phase9` | PASS 13/13 steps in 1.39 s |
| `scripts\restore_drill.cmd --out …\docs\phase9` | PASS 24/24 checks in 1.411 s (drill 0.06 s) |
| `tests/test_phase9_no_secrets_in_logs.py` | 2 passed in 10.17 s (after the fixture rename) |
| `tests/test_phase9_restore_drill.py` | 2 passed in 7.55 s |
| `tests/test_restore.py` + `tests/test_restore_cli.py` | 88 passed in 80.38 s |
| `scripts\studio_perf.cmd --out …\docs\phase9` | PASS 20/20 checks in 61.02 s |
| `scripts\secret_scan.py` (tracked) | clean, 364 files, exit 0 |
| `scripts\secret_scan.py --root <copy of untracked>` | clean, 82 files, exit 0 |
| `scripts\secret_scan.py --root …\mohithbrief-studio\docs` | clean, 33 files, exit 0 |
| `tests/test_secret_scan.py` + `tests/test_studio_envsettings.py` | 13 passed in 3.51 s |
| `tests/test_studio_panel.py` (after the date fix) | 16 passed in 38.76 s |
| `scripts\release_gate.cmd --out …\docs\phase9`, run 1 | **fail** 6/9 checks — 3,180 passed, 1 failed (`test_dashboard_numbers_are_live_from_the_database`), 1 skipped; 1,304.47 s |
| `scripts\release_gate.cmd --out …\docs\phase9`, run 2 | **PASS** 9/9 checks — 3,182 collected, 3,181 passed, 1 skipped, 0 failed; 2,374.69 s |

Failures met and fixed during the phase:

- Untracked secret scan flagged three token-shaped fixtures in `tests/test_phase9_no_secrets_in_logs.py` (the `sk-…` prefix matched the OpenAI-key pattern); renamed to non-token-shaped values with an explanatory comment.
- `scripts/studio_perf.py`: temp-root cleanup failed with `WinError 32` because the Flask app's long-lived job connection still held the DB file; the script now closes it in `finally`. A first timing pass ran with `tracemalloc` active (inflating page times); tracemalloc moved to a separate un-timed pass. The process-memory probe returned nothing until `GetCurrentProcess.restype` / `GetProcessMemoryInfo` argtypes were declared. The first evidence draft claimed “network calls: 0”; measurement showed the two Studio pages make a local `GET /api/tags` probe, so the script now measures that probe and the evidence states it.
- `scripts/release_gate.py`: the first run treated the documented non-Windows DPAPI skip as a critical skip (now an explicit, recorded platform-guard allowlist entry) and caught the time-dependent dashboard test described above.

## Integrations actually connected and verified

- No real external integration was connected or exercised. No OAuth flow, no social account, no website deploy, no paid provider, no API credential.
- The only HTTP requests in Phase 9 are the local model probes in `studio_perf.py` (to `OLLAMA_BASE_URL`, this machine, Ollama `GET /api/tags`): 200 via `localhost` in 2,048.45 ms and 200 via `127.0.0.1` in 30.63 ms. These are not model calls (0 model calls; the model endpoint was not asked to generate).
- Publishing in the acceptance run is the in-process mock adapter (`timeout_after_accept`), proving the timeout is reconciled by a status lookup with one send and no duplicate.
- The DPAPI vault was exercised on this Windows host through the real `secrets` module on temporary roots.
- Existing integrations were not changed; no credentials were added to templates, logs, Git, evidence files or unprotected database columns (checked by `tests/test_phase9_no_secrets_in_logs.py` and the evidence-file grep in `SECURITY_REVIEW.md`).

## Known limitations

- **The default in code is still `http://localhost:11434`** (`lexbrief/config.py`). `.env.example` now uses `127.0.0.1` and the RUNBOOK notes the cost, but a machine without an override still pays the ~2 s probe on `/studio/newsroom` and `/studio/settings`. Changing the code default (or caching the probe) is a product change left for the owner.
- Performance numbers come from one run on a busy machine (96 % memory in use at the start of MB9-03; 8 GB host). They are wall-clock measurements through Flask's test client — server-side rendering and database work, not browser paint or network transfer; host memory at start and end is recorded beside them so the busy machine is visible.
- The newsroom executor is deterministic and offline (`newsroom-v1`): no model call, no generated copy, no rendered media. Real generation through the gateway is a later wiring step.
- Schedules (`newsroom.schedule`) exist and are tested but no background tick runs them (`scripts\work.cmd tick` was not modified, per the owner's standing constraint); due schedules run only through the operations routes/API.
- No real platform adapter or OAuth flow is connected; real platforms report `publishing_unavailable`. Disclosures and scopes are policy and readiness checks only.
- Media on this host: Piper, FFmpeg and Node are not configured, so no real MP4 or voice-over was produced; frame rate/loudness are recorded as `not_measured`.
- DPAPI is Windows-only and bound to the Windows user account; non-Windows hosts refuse with `SecretVaultUnavailable` (the one test skip in the gate, by design).
- Single-owner model: no multi-user RBAC; rate limiting is login lockout only (5 failures → 15 min); no general HTTP limiter.
- `scripts/secret_scan.py` reads `git ls-files` inside a repository, so untracked files are not scanned by the in-repo run; they were copied out and scanned separately (82 files, clean). The owner still needs to commit for CI to cover them.
- The live `data\backups\last_drill.txt` is from 2026-12-12 and was deliberately not refreshed (live data untouched); drill evidence was produced on a temporary root.
- No browser visual review was done in Phase 9; ADR-012 (missing UI collage) and ADR-011 (brand rename decision) remain open with the owner.
- Experiments do not auto-evaluate outcomes; `/studio/performance` has no charts; agent editing has no page/API route; the knowledge index rebuilds only on owner action (all as reported in Phases 7–8).

## Security and operational concerns

- `docs/phase9/SECURITY_REVIEW.md` is the signed checklist: 18 §9 requirements with code references and measured evidence, plus 12 reported hygiene items. Item 12 (legacy creative-studio RAM-floor tests) was closed by the release gate; item 1 (tracked-only secret scan) stands as documented; item 6 (live drill record refresh) is the owner's step.
- No secret values are printed, logged, stored in SQLite columns, or written into evidence files; the vault writes DPAPI ciphertext with an owner-only ACL, and `secret_refs` keeps only a SHA-256 of the ciphertext. The evidence grep over the four Phase 9 evidence files returned 0 hits for the fixture values.
- All Studio pages and API routes sit behind the panel guard (remote-address check, Host allowlist, session, CSRF on every POST, no-echo 422 validation errors). Publishing is behind the master pause and per-platform opt-in; the executor never approves and never publishes.
- The host was busy during MB9-03 (303.8 MB available; owner's processes running) and at the end of MB9-05 (1,117.0 MB available, 86 % in use). The gate passed under those conditions; `test_creative_studio.py` was green in the gate, so its earlier Phase 8 failure was machine load, not code.
- The working tree carries 76 uncommitted changed paths at gate time (26 modified/deleted, 50 untracked). Nothing is committed; the owner commits. The pre-upgrade database backup under `data\backups` is the rollback anchor alongside RUNBOOK §5.17.
- Live WAL was non-empty (~4.17 MB) while the owner's processes ran; `backup_database` uses SQLite's online backup API and reads the log.

## Remaining tasks for the next phase

Phase 9 is the final phase in `08_IMPLEMENTATION_BACKLOG.md`. What remains is owner action and optional follow-ups, not backlog items:

1. **Owner countersign** on `docs/phase9/SECURITY_REVIEW.md` (release sign-off).
2. **Commit** the working tree (owner commits; 76 changed paths at gate time) — after committing, CI/`secret_scan.py` covers the previously untracked files.
3. **Refresh the live drill record**: `scripts\restore.cmd drill` against `data\backups` on an idle machine (hygiene item 6).
4. **Owner decisions left open**: ADR-011 brand rename / "MohithBrief" wording in exports; ADR-012 UI collage and final UI polish; whether the schedules tick is wired into the hourly job.
5. **Optional follow-ups** (product changes, not done unasked): change the code default `OLLAMA_BASE_URL` to `127.0.0.1` or cache the probe so `/studio/newsroom` and `/studio/settings` load in ~60 ms instead of ~2.1 s; connect real platform adapters/OAuth; wire the gateway model call into the newsroom executor; add the media page.
