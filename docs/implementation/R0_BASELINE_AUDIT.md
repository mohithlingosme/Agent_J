# R0 Baseline Audit — LXB-ENG-SPEC-001 v1.0

Recorded: 2026-12-17 (UTC 03:06–03:15). Project root `C:\LexBrief`. Host: Windows 11, 4 CPUs, 8,073 MB RAM, Python 3.11.9 (`.venv`).

This file answers §27.1 items 1–9 of the controlling specification and records the R0 evidence. No production data or source file was modified to produce it; the database was read through a temporary copy.

## 1. Repository state (§27.1.1)

| Item | Measured value |
|---|---|
| Branch | `main` |
| Tag | `phase0-baseline` → `4c8f99b` |
| HEAD | `6ba7850 P1-01/P1-02 evidence: baseline tag and the clean-clone run` |
| Commits in history | 4c8f99b (Baseline), f29eb2a (P1-02: CI), 6ba7850 (P1-01/P1-02 evidence) |
| Git remote | none |
| Working tree | 79 dirty entries: 25 modified, 1 deleted, 53 untracked (76 paths before this R0 documentation set) |
| Untracked owner work | `lexbrief/studio/*` modules and their tests, `tests/test_phase9_*`, `lexbrief/admin/*`, `docs/phase0`, `docs/phase1`, `docs/evidence/`, `.github/workflows/ci.yml` |

The uncommitted tree is the owner's completed Phase 0–9 work. It was preserved untouched. No commit was made (not requested).

## 2. Code inventory (§27.1.2, §27.1.6)

| Measure | Value |
|---|---|
| Python files under `lexbrief/` | 168 |
| Lines under `lexbrief/` | 96,934 |
| Functions / methods (AST) | 2,790 |
| Tracked test files under `tests/` | 93 (120 `tests/test_*.py` on disk) |
| CLI verbs (`add_parser` in `lexbrief/**`) | 50 |
| argparse scripts under `scripts/` | 14 |
| Flask panel routes (`lexbrief/admin/panel.py`) | 66 (21 GET, 43 POST, 2 `.route`) |
| Studio API routes (`lexbrief/studio/api.py`) | 97 decorators, 86 unique paths |
| Studio web routes (`lexbrief/studio/web.py`) | 54 (43 POST, 11 GET) |
| CI | `.github/workflows/ci.yml` — Windows runner, 45-minute timeout, secret scan + full pytest |

Existing services inspected before creating new modules: `orchestrator.py`, `jobs.py`, `workqueue.py`, `budget.py`, `policy.py`, `publishing.py`, `backup.py`, `restore.py`, `restore_cli.py`, `ai/gateway.py`, `ai/client.py`, `providers/registry.py`, `providers/catalogue.py`, `distribute/*`, `studio/{agents,brand,approval,review,publishing,knowledge,newsroom,workflow,schedules,secrets,formats,scripts,scoring,research,claims_auto,ideation,dossier,untrusted,experiments,goals,performance}.py`, `analytics/{store,sources,reports,learning}.py`, `seo/{audit,onpage,structured,studio}.py`, `scraper/*`.

## 3. Database state (§27.1.4)

Live file `data/lexbrief.db` 47,403,008 bytes + WAL 4,169,472 bytes. Inspected on a temporary copy only.

| Item | Value |
|---|---|
| `schema_version` | 9 (`schema_migrations` rows 6, 7, 8, 9) |
| Tables | 64 |
| `PRAGMA quick_check` | ok |
| Tables carrying `CHECK(cost_inr = 0)` | 0 (seven were rebuilt in v6: verification_reports, provider_calls, agent_runs, publications, analytics_observations, analytics_reports, profile_proposals) |
| `model_prices` rows | 3 |
| `budget_ledger` rows | 0 (columns: entry_id, month, provider, model, endpoint, workflow, parent_id, input_tokens, output_tokens, cached_tokens, usd, fx_rate, inr, price_id, created_at, detail_json) |

Key row counts: events 3,190 · articles 3,551 · event_sources 3,551 · content_items 54 (drafting 47, failed 4, published 3) · content_versions 60 · briefs 54 · evidence_claims 842 · citations 155 · publications 5 (legacy table, no `status` column) · publication_records 0 · analytics_observations 0 · analytics_snapshots 0 · goals 0 · experiments 0 · workflow_runs 0 · agent_runs 136 · agents 0 · knowledge_entries 0 · jobs 61 · secret_refs 0 · provider_calls 124 · media_assets 15 · content_states 70 · research_sources 0 · source_health 0 · dossiers 0 · campaigns 0 · brand_profiles 0.

## 4. Backup (R0 requirement, §22.4)

Protected backup taken before any R1 work through `backup.backup_database(Settings.from_env(), reason="R0 baseline before LXB-ENG-SPEC-001 implementation")`:

- `data/backups/lexbrief-20261217T030601266408Z.db` — 47,464,448 bytes
- `last_backup.txt` now names this file.

## 5. Test baseline (§27.1.3)

The full suite is run through `scripts/release_gate.py` (which runs pytest on a temporary data root and records counts, skips, runtime and host state in `release_gate_evidence.json`).

- Last completed run before R0: `docs/phase9/release_gate_evidence.json` — 3,182 collected, 3,181 passed, 1 skipped (allow-listed non-Windows refusal in `tests/test_studio_secrets.py`), 2,363.38 s pytest, 2,374.69 s gate, 9/9 checks, exit 0, at `2026-12-17T01:42:28Z`.
- R0 re-run: launched 2026-12-17T03:07Z with `--out docs/evidence/r0/gate`; completed `2026-12-17T03:08:01Z` (gate-generated timestamp) with 3,182 collected, 3,181 passed, 1 skipped (the same allow-listed non-Windows refusal in `tests/test_studio_secrets.py`), 1,471.57 s pytest, 1,480.9 s gate, 9/9 checks, exit 0. Evidence: `docs/evidence/r0/gate/release_gate_evidence.json`, `.md`, `gate_pytest.log` (3,870 bytes). Repo dirty entries before/after: 77 / 90.

## 6. Re-check of the 15 December audit claims (§27.1.5, §22.2)

Source: `LexBrief_Deep_Research_and_Migration_Audit_2026-12-15.txt` (package `04_LEXBRIEF_BASELINE`).

| Claim (15 Dec) | Live value (17 Dec) | Verdict |
|---|---|---|
| 133 Python files / 70,166 lines | 168 files / 96,934 lines | Grown by Phases 1–9; no regression |
| 106 service modules | superseded by the file/line count | Informational |
| 127 CLI verbs | 50 `add_parser` in `lexbrief/**` + 14 argparse scripts = 64 entry points | Counting method differs; re-counted and recorded |
| 66-route Flask panel | 66 routes in `panel.py` (+ 97 Studio API, 54 Studio web) | Confirmed |
| 2,867 tests in 1,202.00 s | 3,182 collected in ~2,360 s | Grown with Phases 1–9 |
| Zero verified publication rows | `publication_records` 0 rows | Confirmed |
| Seven `CHECK(cost_inr = 0)` tables | 7 tables have `cost_inr`, 0 CHECK constraints remain (v6) | Resolved in v6 |
| ~340 behavioural assertions | not re-measured; 48 test hits for cost/policy symbols | Not re-measured — recorded as open |

## 7. Contradictions between existing code and the specification

1. **Budget**: `lexbrief/budget.py` implements ₹1,000 / ₹640 / ₹800 / ₹200 correctly, but `lexbrief/policy.py` `FLAGS` are all `False`, `AI_BUDGET_INR = 0.0`, and the gateway records ₹0 (`MODEL_PROVIDER = "ollama"`). The spec requires cloud model APIs in production with a real ledger (R1).
2. **Local inference**: production currently depends on local Ollama. Spec §2/§16 removes local inference from production; `DEEP_RESEARCH_AI_MODEL_MIGRATION.md` (Steps 2–6) maps the cut-over.
3. **Database**: ADR-003 says "stay on SQLite now"; spec §4.4 prefers PostgreSQL/pgvector only when proven. Resolution: ADR-021 (SQLite remains system of record until a cloud worker or measured need forces PostgreSQL-compatible).
4. **Hosting**: `.github/workflows/ci.yml` comment notes private-repo included minutes cost ≈ $12/month, which would exceed the ₹500 hosting budget if used as the execution plane. Resolution: ADR-020 (hosting comparison + owner gate above ₹500).
5. **ADR-018 / deterministic newsroom** vs spec §5/§23.6 model-backed experts: the deterministic executor remains as the offline test path; model-backed agents come behind the gateway.

## 8. Requirements impossible under current budget or permissions (§27.1.9)

- **Live social publishing** to Instagram Creator, Facebook Page, LinkedIn personal, X, Threads: needs owner account authorisation. Facebook Page must be created by the owner. X may require prepaid credit purchase (owner gate). Until then: mock adapters + ready-to-publish packages only.
- **Always-on cloud execution** within ₹500/month hosting: unverified until provider prices are re-checked live; any plan above ₹500 needs owner approval (stop condition §27.5).
- **Paid model APIs** cannot be called until the owner supplies provider keys (cloud secret manager) — implementation proceeds with mocked HTTP and the ledger/hard-stop tested offline.
- **Commercial multi-tenant launch**: separate owner release decision (§26.1, §28).

## 9. Deliverables produced by R0

- This file.
- `docs/specification/LXB-ENG-SPEC-001_v1.0.md` (controlling spec, sha256 `94c51e62…f036`, matches package manifest).
- `docs/architecture/ARCHITECTURE_DECISIONS.md` (ADR-001…ADR-024).
- `docs/requirements/FUNCTIONAL_REQUIREMENTS_TRACEABILITY.md` (FR-001…FR-075).
- The remaining documents listed in §27.3 (see `docs/implementation/IMPLEMENTATION_LOG.md`).
- `docs/evidence/r0/gate/` release-gate evidence.
