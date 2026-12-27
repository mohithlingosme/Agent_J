# Phase P0 Gate Summary - GATE-0 Repository Safety

Generated 2026-12-27T18:54:38 +0530 by `docs/reconciliation/_generate_gate_summary.py`.
Every figure quoted here is read back out of the artefact named beside it; this file adds no new measurement.

## What P0 was asked to produce

| Task | Required deliverable | Present | Figure from the deliverable |
| --- | --- | --- | --- |
| P0-01 | `REPOSITORY_BASELINE.md`, `FILE_AND_MODULE_INVENTORY.csv` | yes | HEAD `6ba7850dbc2b`, 364 tracked, 55 untracked `lexbrief/` modules |
| P0-02 | `IMPLEMENTATION_STATUS_MATRIX.csv`, `HISTORICAL_EVIDENCE_RECONCILIATION.md` | yes | 34 engines: 28 verified, 2 unverified, 3 partial, 1 missing; reports cite 214 resolvable module paths |
| P0-03 | `BASELINE_TEST_REPORT.md`, `DATABASE_AND_OPERATIONS_BASELINE.md` | yes | 3556 passed, 1 skipped in 3986.32s (1:06:26); 115 database tables; isolation re-measured in `ISOLATION_PROBE.md` + `PROBE_RUNS.csv` + `OPERATIONS_WATCH.md` |
| P0-04 | `ARCHITECTURE_RECONCILIATION.md`, `ARCHITECTURE_DECISIONS.md`, `SOURCE_CATALOGUE_RECONCILIATION.csv` | yes | 16 outbound call sites, 18 canonical source ids, ADR-031 appended |

## GATE-0 requirements, each against its evidence

**1. Authoritative tree confirmed.** Owner decision OD-01 on 2026-12-27 selected `C:\LexBrief`; recorded as ADR-031 in `docs/architecture/ARCHITECTURE_DECISIONS.md`, consistent with ADR-001. Measured basis: 214 modules here against 49 in the published Agent_j workspace, `ONLY_IN_AGENT_J 0`.

**2. Git state protected.** 186 dirty paths exist and all were left in place: 55 untracked modules and 36 modified files were listed and counted, never staged, reset, stashed or committed. `git remote -v` returns 0 - no push was possible from this tree without an owner-authorised config change.

**3. Current tests and schema measured.** Test baseline: `3556 passed, 1 skipped in 3986.32s (1:06:26)` on HEAD `6ba7850dbc2b`, with the production-database measurements taken around it in `BASELINE_TEST_REPORT.md` and the concurrent-writer evidence in `OPERATIONS_WATCH.md`. Isolation was then measured directly: 3 logged runs in `PROBE_RUNS.csv` of the storage-touching probe modules, 3 of them reporting zero changed tables and the database byte-identical. Schema: 115 tables, three version ledgers that disagree - `schema_migrations` 12 rows spanning versions 6-17, `PRAGMA user_version` = 0, and the `version` column is TEXT so a naive `max()` returns 9.

**4. Historical documentation reconciled.** `HISTORICAL_EVIDENCE_RECONCILIATION.md` resolves documentation citations against files on disk rather than accepting them as proof, and names the 4 cited paths that do not exist today. `DOCUMENTATION_GAP_MAP.csv` maps the manifest's 36 required documentation paths to what exists: 1 exact, 28 with an equivalent under a different name or folder, 7 genuinely absent.

## Findings that constrain P1

- **Untracked work is the largest single risk.** 66 of the test files and the module count above have no commit behind them, and no off-site copy exists. No publish step can proceed until the owner authorises committing them.
- **The project runs unattended and writes production data on a schedule.** `OPERATIONS_WATCH.md` finds two Windows scheduled tasks (`LexBrief Journalist`, repeating every PT2H; `LexBrief Work Selector`, hourly), both executing from `C:\LexBrief`. The production database grew +876544 to 68,521,984 bytes inside the test window, in checkpoint steps whose seconds the watch places next to that pipeline's own report, log and notification writes; the watch also records the one step it cannot attribute. `ISOLATION_PROBE.md` measures the alternative directly and finds the tests leave the database untouched. Migrations, backups, budget caps and the isolation guarantee in every later phase have to hold with that job running, and no P0 step changed either task.
- **One engine has no implementation.** ENG-05 Skill Execution: no module filename under `lexbrief/` contains `skill`, the substring `skill` occurring 0 times across module sources, and no skill-named table. SKL-001..SKL-024 need a carrier.
- **Two engines are thin.** ENG-07 Prompt Engineering and ENG-08 Memory each resolve to a single module. Prompt versioning exists only as a stamped column - `agent_runs`, `agents`, `ai_visibility_events`, `briefs`, `content_features`, `content_versions`, `editorial_briefs`, `media_assets` - with no prompt table among the 115 measured, so changing a prompt means changing code. `knowledge_entries` measures 0 rows: the structure is present, the store is unused.
- **Model egress is genuinely single-path.** 16 outbound call sites in 9 modules, and only `ai/client.py`, `ai/cloud.py` (both under the gateway) plus `bench.py` name a model endpoint. Provider SDK constructors: 0.
- **Two source catalogues coexist.** `source_registry.py` declares the canonical 18-id list; `scraper/registry.py` answers a different question (what has an adapter: 13) and neither imports the other. The `source_registry` table is empty, so the database is not a third opinion, it is an unimplemented mirror.

## Owner decisions

| ID | Decision | Status after P0 |
| --- | --- | --- |
| OD-01 | Confirm authoritative codebase when workspace and public GitHub tree differ | **Decided 2026-12-27**: develop in `C:\LexBrief`, publish to `Agent_J`; recorded as ADR-031 |
| OD-02 | Approve actual provider credentials and live external API connections | Open. Default holds: mock adapters, integrations unconfigured, nothing requested in chat |
| OD-03 | Approve paid provider use or changes to the documented budget envelope | Open. The manifest figures (monthly cap, warn and hard-stop levels) remain documented constraints pending revalidation, not measured balances |
| OD-04 | Approve public deployment, DNS/domain and public identity changes | Open. Default holds: local and preview outputs only |
| OD-05 | Approve social publishing permissions and authority | Open. Default holds: draft or owner-approved publishing, no autonomous interaction |
| OD-06 | Confirm biography, qualifications, projects, photos, positioning | Open. Default holds: only already owner-approved facts, uncertain fields unset |
| OD-07 | Approve cloud host, region and any data transfer out of the local environment | Open. Default holds: no external transfer or deployment |
| OD-08 | Approve production database migrations or destructive data operations | Open. Default holds: isolated copies and rollback evidence first. The production database (68,521,984 at the time of writing) was opened read-only throughout P0, and it is being written by a scheduled job that P0 did not touch |

## The sequence the owner needs to authorise, in order

1. Commit the untracked source and tests in `C:\LexBrief` (a local commit; the working tree is the only copy of this work).
2. Reshape the one credential-shaped test fixture so GitHub secret scanning does not raise a false alert on push (documented in `UNTRACKED_WORK_SCAN.md`).
3. Add `origin = https://github.com/mohithlingosme/Agent_J.git` to this repository (a git config change).
4. Publish in reviewed commits after a fresh secret scan of exactly the paths being added; `data/`, databases and credentials stay out, as already agreed for the Agent_j pushes.

Steps 1-4 are not performed by this audit. Nothing was staged, committed or pushed; no remote was added; no file outside `docs/reconciliation/` and the ADR append was modified.

## Artefacts in this pack

- `docs/reconciliation/BASELINE_TEST_REPORT.md` - 10140 bytes
- `docs/reconciliation/DATABASE_AND_OPERATIONS_BASELINE.md` - 3368 bytes
- `docs/reconciliation/DOCUMENTATION_GAP_MAP.csv` - 4038 bytes
- `docs/reconciliation/FILE_AND_MODULE_INVENTORY.csv` - 8482 bytes
- `docs/reconciliation/HISTORICAL_EVIDENCE_RECONCILIATION.md` - 6298 bytes
- `docs/reconciliation/IMPLEMENTATION_STATUS_MATRIX.csv` - 6020 bytes
- `docs/reconciliation/ISOLATION_PROBE.md` - 4078 bytes
- `docs/reconciliation/OPERATIONS_WATCH.md` - 13014 bytes
- `docs/reconciliation/P0_GATE_SUMMARY.md` - 8979 bytes
- `docs/reconciliation/PROBE_RUNS.csv` - 360 bytes
- `docs/reconciliation/REPOSITORY_BASELINE.md` - 2251 bytes
- `docs/reconciliation/SCHEDULED_JOBS.csv` - 534 bytes
- `docs/reconciliation/SOURCE_CATALOGUE_RECONCILIATION.csv` - 722 bytes
- `docs/reconciliation/UNTRACKED_WORK_SCAN.md` - 4590 bytes
- `docs/reconciliation/_generate_gate_summary.py` - 14228 bytes
- `docs/reconciliation/_generate_log.txt` - 2338 bytes
- `docs/reconciliation/_generate_ops_watch.py` - 28121 bytes
- `docs/reconciliation/_generate_p03_report.py` - 22229 bytes
- `docs/reconciliation/_generate_p04.py` - 60630 bytes
- `docs/reconciliation/_isolation_probe.py` - 11416 bytes
- `docs/architecture/ARCHITECTURE_RECONCILIATION.md` - 11697 bytes
- `docs/architecture/ARCHITECTURE_DECISIONS.md` - 68092 bytes, ADR-001..ADR-031

Sizes are read before this file is written, so `P0_GATE_SUMMARY.md` is listed at its previous length.
