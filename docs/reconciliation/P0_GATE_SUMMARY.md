# Phase P0 Gate Summary - GATE-0 Repository Safety

Generated 2026-12-27T21:41:41 +0530 by `docs/reconciliation/_generate_gate_summary.py`.
Every figure quoted here is read back out of the artefact named beside it; this file adds no new measurement.

## What P0 was asked to produce

| Task | Required deliverable | Present | Figure from the deliverable |
| --- | --- | --- | --- |
| P0-01 | `REPOSITORY_BASELINE.md`, `FILE_AND_MODULE_INVENTORY.csv` | yes | HEAD `30389d4eeb13`, 9 commits, 214 `lexbrief/` modules and 159 test modules tracked, 0 modules and 0 tests still untracked |
| P0-02 | `IMPLEMENTATION_STATUS_MATRIX.csv`, `HISTORICAL_EVIDENCE_RECONCILIATION.md` | yes | 34 engines: 28 verified, 2 unverified, 3 partial, 1 missing; reports cite 214 resolvable module paths |
| P0-03 | `BASELINE_TEST_REPORT.md`, `DATABASE_AND_OPERATIONS_BASELINE.md` | yes | 3556 passed, 1 skipped in 3986.32s (1:06:26); 115 database tables; isolation re-measured in `ISOLATION_PROBE.md` + `PROBE_RUNS.csv` + `OPERATIONS_WATCH.md` |
| P0-04 | `ARCHITECTURE_RECONCILIATION.md`, `ARCHITECTURE_DECISIONS.md`, `SOURCE_CATALOGUE_RECONCILIATION.csv` | yes | 16 outbound call sites, 18 canonical source ids, ADR-031 appended |

## GATE-0 requirements, each against its evidence

**1. Authoritative tree confirmed.** Owner decision OD-01 on 2026-12-27 selected `C:\LexBrief`; recorded as ADR-031 in `docs/architecture/ARCHITECTURE_DECISIONS.md`, consistent with ADR-001. Measured basis: 214 modules here against 49 in the published Agent_j workspace, `ONLY_IN_AGENT_J 0`.

**2. Git state protected, then committed on instruction.** During the audit the working set was measured and left exactly as found - no reset, no stash, no checkout-overwrite, no discard of owner edits. The owner then authorised committing it, and `main` now carries 9 commits with 214 `lexbrief/` modules and 159 test modules tracked. Nothing was deleted or reverted to achieve that: the one tracked file the owner had deleted on disk (`todo.md.txt`) is still an unstaged deletion, and `git status` shows 16 remaining paths. `git remote -v` returns 2 line(s), so no push has occurred from this tree and no git config was written by the audit - identity came from `-c user.name` / `-c user.email` overrides on the commit commands.

**3. Current tests and schema measured.** Test baseline: `3556 passed, 1 skipped in 3986.32s (1:06:26)` on HEAD `30389d4eeb13`, with the production-database measurements taken around it in `BASELINE_TEST_REPORT.md` and the concurrent-writer evidence in `OPERATIONS_WATCH.md`. Isolation was then measured directly: 3 logged runs in `PROBE_RUNS.csv` of the storage-touching probe modules, 3 of them reporting zero changed tables and the database byte-identical. Schema: 115 tables, three version ledgers that disagree - `schema_migrations` 12 rows spanning versions 6-17, `PRAGMA user_version` = 0, and the `version` column is TEXT so a naive `max()` returns 9.

**4. Historical documentation reconciled.** `HISTORICAL_EVIDENCE_RECONCILIATION.md` resolves documentation citations against files on disk rather than accepting them as proof, and names the 4 cited paths that do not exist today. `DOCUMENTATION_GAP_MAP.csv` maps the manifest's 36 required documentation paths to what exists: 1 exact, 28 with an equivalent under a different name or folder, 7 genuinely absent.

## Findings that constrain P1

- **Untracked work is now committed; copies are the remaining risk.** 0 modules and 0 test files remain untracked, and with 2 remote(s) the 9-commit history exists on one disk only. Off-site protection needs the publish decision below.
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

## The authorisation sequence, with its state as measured

| Step | What it was | State | Evidence |
| --- | --- | --- | --- |
| 1 | Commit the untracked source and tests locally | **Done on owner instruction 2026-12-27** | 6 of 9 commits listed below; `git ls-files` now tracks 214 modules and 159 tests |
| 2 | Reshape the credential-shaped fixture | **Done** | `tests/test_studio_secrets.py` constant rewritten to keep the token shape but break the `ghp_` + 36 pattern; that module and `tests/test_r1_cloud_model.py` re-run: 40 passed, 1 skipped |
| 3 | Add `origin` for `Agent_J` | **Done** | `git remote -v` returns 2 line(s) |
| 4 | Publish | **Open - and it cannot be a plain push** | See the history conflict immediately below |

### The publish step has a history problem the owner must decide

Measured locally, not assumed: `C:\LexBrief` has 9 commits, the workspace that was published to `github.com/mohithlingosme/Agent_J` has 2, and the two sets share 0 commit objects. They are unrelated histories. The published `main` therefore cannot accept this one by fast-forward, and the only ways to connect them are:

- **Push this history to a new branch** (for example `lexbrief-v1`) and leave `main` alone. Nothing published is rewritten; the owner can then make the new branch default or merge it in the GitHub UI.
- **Merge with `--allow-unrelated-histories`** into `main` here, then push normally. Honest, but the 49 module paths that exist in both trees will conflict and each conflict is a decision about which implementation survives.
- **Force-push `main`**, which discards the two published commits. Not proposed: it is the history-rewrite the constraints forbid, and it would remove the only off-site copy of the earlier snapshot.

`docs/onboarding/LexBrief-Onboarding-Brochure.pdf` (5.9 MiB, 6209280 bytes) is deliberately untracked until the owner decides whether it belongs in the repository or in a release. The index already carries 4 binary document(s) or executable(s) - largest: `docs/LexBrief-User-Guide.pdf` at 5.3 MiB, `docs/dashboard-smoke-preview.png` at 106 KiB, `LexBrief.exe` at 28 KiB, `docs/desktop-launcher-preview.png` at 14 KiB - so a binary in this repository is precedent, not a new question; only the size is. `todo.md.txt` remains an unstaged deletion.

What would be published has been checked, not assumed. `SECRET_SCAN.md` ran the 19-rule credential detector over 698 tracked paths, scanned 693 of them (5 skipped: binary-extension, non-utf8, not-a-file), and found 0 match(es) needing a human and 10 that are self-labelled test fixtures. The scanner writes rule name, line number and match length only, so the audit trail cannot itself carry a credential.

### Commits on this branch, separated by who made them

Authored by `mohithlingosme0218@gmail.com` on 2026-12-27, in this session, under the owner's commit instruction:

- `30389d4` (2026-12-27) - Add the Phase 0 audit pack: baseline, isolation, operations and the secret scan
- `eede86b` (2026-12-27) - Add the installer scripts, project files and the two deep-research notes
- `887a377` (2026-12-27) - Add the round-by-round gate evidence trail (r0-r11, 104 files)
- `5eae20c` (2026-12-27) - Add the specification set and the reconciled architecture record
- `24a564a` (2026-12-27) - Add the 66 untracked test modules, plus edits to 13 tracked ones
- `bf0bafa` (2026-12-27) - Add the 91 untracked product modules, plus edits to 18 tracked ones

Already on `main` before this audit, untouched by it:

- `6ba7850` (2026-12-13, author `<mohit@localhost>`) - P1-01/P1-02 evidence: baseline tag and the clean-clone run
- `f29eb2a` (2026-12-13, author `<mohit@localhost>`) - P1-02: CI with the real suite and a secret scan
- `4c8f99b` (2026-12-13, author `<mohit@localhost>`) - Baseline: local-first LexBrief at the end of Phase 0

No commit here rewrote, reverted or removed any of the pre-existing ones.

## Artefacts in this pack

- `docs/reconciliation/BASELINE_TEST_REPORT.md` - 10140 bytes
- `docs/reconciliation/DATABASE_AND_OPERATIONS_BASELINE.md` - 3368 bytes
- `docs/reconciliation/DOCUMENTATION_GAP_MAP.csv` - 4063 bytes
- `docs/reconciliation/FILE_AND_MODULE_INVENTORY.csv` - 8563 bytes
- `docs/reconciliation/HISTORICAL_EVIDENCE_RECONCILIATION.md` - 6298 bytes
- `docs/reconciliation/IMPLEMENTATION_STATUS_MATRIX.csv` - 6020 bytes
- `docs/reconciliation/ISOLATION_PROBE.md` - 4078 bytes
- `docs/reconciliation/OPERATIONS_WATCH.md` - 13014 bytes
- `docs/reconciliation/P0_GATE_SUMMARY.md` - 12198 bytes
- `docs/reconciliation/PROBE_RUNS.csv` - 360 bytes
- `docs/reconciliation/REPOSITORY_BASELINE.md` - 2307 bytes
- `docs/reconciliation/SCHEDULED_JOBS.csv` - 534 bytes
- `docs/reconciliation/SECRET_SCAN.csv` - 785 bytes
- `docs/reconciliation/SECRET_SCAN.md` - 2278 bytes
- `docs/reconciliation/SOURCE_CATALOGUE_RECONCILIATION.csv` - 722 bytes
- `docs/reconciliation/UNTRACKED_WORK_SCAN.md` - 2931 bytes
- `docs/reconciliation/_generate_gate_summary.py` - 21073 bytes
- `docs/reconciliation/_generate_log.txt` - 2544 bytes
- `docs/reconciliation/_generate_ops_watch.py` - 28121 bytes
- `docs/reconciliation/_generate_p03_report.py` - 22229 bytes
- `docs/reconciliation/_generate_p04.py` - 62955 bytes
- `docs/reconciliation/_isolation_probe.py` - 11416 bytes
- `docs/reconciliation/_secret_scan.py` - 7764 bytes
- `docs/architecture/ARCHITECTURE_RECONCILIATION.md` - 11697 bytes
- `docs/architecture/ARCHITECTURE_DECISIONS.md` - 68092 bytes, ADR-001..ADR-031

Sizes are read before this file is written, so `P0_GATE_SUMMARY.md` is listed at its previous length.
