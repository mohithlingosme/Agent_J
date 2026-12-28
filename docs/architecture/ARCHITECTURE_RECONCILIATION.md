# Architecture Reconciliation - manifest engines against the authoritative tree (P0-04)

Generated 2026-12-27T21:35:36 +0530. Companion to `IMPLEMENTATION_STATUS_MATRIX.csv`.

## Method and its limits

Each of the 34 manifest engines was matched against module paths by pattern, then checked for a test reference and for persistence tables in the live schema. A match means a module with that name exists and is exercised by a test that imports it; it does **not** prove the engine satisfies every manifest clause. Engines marked below still need code-level review before P1 acceptance.

## Tally

- `implemented_and_verified`: 28 engines
- `implemented_not_verified`: 2 engines
- `missing`: 1 engines
- `partial`: 3 engines

### Engines with no implementation found

- **ENG-05 Skill Execution** - no module under `lexbrief/` matched and no persistence table exists. Confirmed three ways in this run: module filenames containing `skill` = none, the substring `skill` occurs 0 times across the 214 module sources, and tables whose name contains `skill` = none.

### Implemented but without a test reference

- ENG-16 Legal Intelligence: `lexbrief/legal.py`, `lexbrief/legal_brief.py`, `lexbrief/legal_eval.py`
- ENG-34 Notification: `lexbrief/notifications.py`

### Partial

- ENG-09 Agent Evaluation: 3 of 10 candidate modules test-referenced
- ENG-21 Content Generation: 1 of 3 candidate modules test-referenced
- ENG-31 Budget and Resource: 1 of 3 candidate modules test-referenced

## Owner module per engine (P0-04 acceptance)

Acceptance requires each engine to have one owner module or a documented gap. Owner is assigned as the largest test-referenced candidate by measured lines, so it is derived from the tree rather than declared. Full column is in `IMPLEMENTATION_STATUS_MATRIX.csv`; the cases that need attention are these.

**No owner module - documented gap:** ENG-05 (Skill Execution).

ENG-05 is the only unimplemented engine. The manifest's SKL-001..SKL-024 skill library, their versioning and their execution contract therefore have no carrier in this tree; that is **`M-P4-02` work** (the manifest's "skill registry" task), not a naming variation of existing code. *Citation corrected 2026-12-27: this line previously read "P1-04 work", which is wrong under both readings — `M-P1-04` in the master manifest is the frontend Settings surface, and `P1-04` in the retired `docs/phase0/IMPLEMENTATION_BACKLOG.md` is a different task again. See `docs/manifest_v1/MANIFEST_TRACEABILITY_MATRIX.csv`. The gap itself is unchanged.*

**Engineered but narrow - exactly one candidate module:** ENG-07 (Prompt Engineering, `ai/prompts.py`), ENG-08 (Memory, `studio/knowledge.py`), ENG-18 (Cross-domain Synthesis, `studio/research.py`), ENG-34 (Notification, `notifications.py`).

These pass the name-and-test check but carry the whole engine in one file, so the manifest's sub-requirements for them are the first thing to test in P1. Measured detail behind two of them:

- **ENG-07 Prompt Engineering** - `lexbrief/ai/prompts.py` is the only candidate module. Prompt versioning is real but only as a stamp: `prompt_version` occurs 103 times in 27 modules and is a column on `agent_runs`, `agents`, `ai_visibility_events`, `briefs`, `content_features`, `content_versions`, `editorial_briefs`, `media_assets`. There is **no table whose name contains `prompt`** in the 115 measured tables, so the prompt text itself lives in source behind a version string with no registry behind it - editing, approving or A/B-testing a prompt without a code change is not implemented.
- **ENG-08 Memory** - `lexbrief/studio/knowledge.py` is the only candidate module. `knowledge_entries` and the `knowledge_fts` FTS5 group exist in the schema but `knowledge_entries` is measured at 0 rows, and no table has a column whose name contains `memory`. The structure is present, the store is unused.

## Single model egress - measured, not asserted

P0-04 acceptance requires one canonical gateway. Instead of trusting module names, every Python module under `lexbrief/` was scanned for outbound-socket expressions (`requests.get/post/...`, `httpx...`, `urlopen(`, an injected `_http.post`, provider SDK constructors) and separately for model-endpoint literals (`/api/generate`, `/api/chat`, `/v1/messages`, `/chat/completions`, `/v1beta/models`).

Result: **16 call sites in 9 modules**, of which **3 modules name a model endpoint**.

| Module | Sites | Expressions | Model endpoints named |
| --- | --- | --- | --- |
| `lexbrief/ai/client.py` | 3 | _http.post x1, requests.get x2 | `/api/generate` |
| `lexbrief/ai/cloud.py` | 1 | _http.post x1 | `/chat/completions`, `/v1/messages`, `/v1beta/models` |
| `lexbrief/bench.py` | 4 | requests.get x2, requests.post x2 | `/api/generate` |
| `lexbrief/distribute/http.py` | 2 | urlopen( x2 | - |
| `lexbrief/power/audit.py` | 1 | requests.get x1 | - |
| `lexbrief/providers/checks.py` | 1 | requests.get x1 | - |
| `lexbrief/startup.py` | 2 | urlopen( x2 | - |
| `lexbrief/studio/envsettings.py` | 1 | requests.get x1 | - |
| `lexbrief/studio/netguard.py` | 1 | requests.get x1 | - |

Model-capable egress inside the gateway package: `lexbrief/ai/client.py`, `lexbrief/ai/cloud.py`. Outside it: `lexbrief/bench.py`.

Conclusion for P0-04: inference traffic is funnelled through `lexbrief/ai/client.py` (local) and `lexbrief/ai/cloud.py` (paid providers), both imported by `lexbrief/ai/gateway.py`. Provider SDK constructors were searched for explicitly and appear **0** times in the tree, so the HTTP layer is owned by these two modules. The exception the audit will not gloss over is `lexbrief/bench.py`, which posts to a model endpoint directly. It is a benchmark harness, so it bypasses gateway accounting for local runs; local inference carries no token cost, but any budget figure read from the gateway excludes those calls, and P1 should route them through the gateway or declare them out of scope.

## Canonical services to reuse, not duplicate

Measured single implementations, so P1 can bind to them:

| Concern | Canonical module | Lines | Test-referenced |
| --- | --- | --- | --- |
| `model gateway` | `lexbrief/ai/gateway.py` | 1173 | yes |
| `job queue` | `lexbrief/jobs.py` | 621 | yes |
| `queue worker` | `lexbrief/worker.py` | 559 | yes |
| `source catalogue` | `lexbrief/source_registry.py` | 940 | NO |
| `evidence ledger` | `lexbrief/evidence/ledger.py` | 1136 | yes |
| `approval service` | `lexbrief/studio/approval.py` | 438 | yes |
| `publisher` | `lexbrief/publishing.py` | 646 | yes |
| `budget engine` | `lexbrief/budget.py` | 305 | yes |
| `policy engine` | `lexbrief/policy.py` | 416 | NO |
| `secret vault` | `lexbrief/studio/secrets.py` | 452 | yes |
| `backup` | `lexbrief/backup.py` | 238 | yes |
| `restore` | `lexbrief/restore.py` | 1181 | yes |
| `observability` | `lexbrief/observability.py` | 534 | NO |

Secondary modules with overlapping names were found and are listed in the CSV; they are not automatically duplicates. `distribute/`, `social/` and `studio/publishing.py` sit at different layers (adapters, derivatives, service) around `publishing.py`.

## Budget envelope - present in code, dormant at runtime

The manifest's money figures were checked against the source rather than accepted as prose. Measured this run:

- `AUTOMATION_STOP_INR = 800.0` in `lexbrief/budget.py`
- `BUDGET_INR = 1000.0` in `lexbrief/budget.py`
- `HOSTING_INR = 500.0` in `lexbrief/budget.py`
- `OWNER_RESERVE_INR = 200.0` in `lexbrief/budget.py`
- `WARN_INR = 640.0` in `lexbrief/budget.py`
- a **₹200 owner-only reserve** is documented in `lexbrief/policy.py`
- the metering decision is one line - `lexbrief/ai/gateway.py:322`: `self.metered = self.vendor != "ollama"`
- a ledger row is written only inside the metered branch, from `lexbrief/ai/gateway.py:942`

Against the live database in the same run: `provider_calls` = **304 rows**, `budget_ledger` = **0 rows**.

Those two facts together explain each other rather than contradicting each other. The envelope is implemented and
wired into the gateway, but this machine's configured vendor is local Ollama, which the gateway treats as unmetered,
so the enforcement path has never had to record a priced call. The correct reading for P1 is not "budget is missing"
and not "budget works": it is that the caps are **unexercised**. Acceptance for ENG-31 should therefore include a
metered-provider run against a stubbed price table and a refused-over-cap call - no real spend - because nothing in
the current evidence shows what happens when `budget_ledger` stops being empty.

## Source catalogue discrepancy resolved

Historical reports disagreed on 13 versus 18 sources. Measured in this run:

- `lexbrief/source_registry.py` `CATALOG` is built from **18 `_entry(` calls**
- `lexbrief/scraper/sources/` contains **13 adapter modules**
- Every adapter has a catalogue entry; the **5 catalogue entries without an adapter** are `ecourts`, `egazette`, `indiacode`, `sansad`, `supreme_court_india` - the Indian primary-law portals, which are document or manual retrieval rather than scrapers
- `source_registry` table in the live database: **0 rows**, so the code catalogue is not synced to the database

Both numbers were correct and measured different things. `SOURCE_CATALOGUE_RECONCILIATION.csv` is the single list.

## Required documentation set - named paths versus what exists

The manifest lists 36 documentation paths for this programme. Measured against `C:\LexBrief` on disk, across 114 documentation files found under `docs/` plus root markdown:

- **1 of 36** exist at the exact required path.
- **28 of 36** do not exist as named but have a keyword-matched equivalent elsewhere in the tree.
- **7 of 36** have no candidate at all: `docs/PROJECT_CHARTER.md`, `docs/WIREFRAMES.md`, `docs/SPECIALIST_PROFILE_CATALOGUE.md`, `docs/SKILL_REGISTRY.md`, `docs/TOOL_REGISTRY.md`, `docs/PROMPT_SCHEMA_REGISTRY.md`, `docs/BACKUP_RESTORE.md`.

`DOCUMENTATION_GAP_MAP.csv` carries the full per-path mapping with candidate counts. The three figures above are
mutually exclusive and add to 36 of 36 required paths.

This is not 35 missing documents, it is a differently organised corpus: `docs/PRODUCT_REQUIREMENTS.md` is absent as named while the tree has `docs/requirements/DATA_AND_EVENT_CONTRACTS.md`.

3 of the genuinely absent ones coincide with engine gaps found above: `SKILL_REGISTRY`, `TOOL_REGISTRY`, `PROMPT_SCHEMA_REGISTRY` - there is no registry document because there is no registry behind it (`ENG-05`). `docs/BACKUP_RESTORE.md` is the reverse case: `lexbrief/backup.py` and `lexbrief/restore.py` exist and are test-referenced, but no runbook for them does. P0 does not rename owner files to satisfy a checklist; the mapping is recorded so P1 can write the missing content in the tree's existing structure.

## Manifest architecture policy versus existing ADRs

The manifest's `technology_adoption_rule`, `database_policy`, `deployment_policy` and `preserve_if_present_and_verified` list are already decided in this repository, so no new ADR is needed for them:

- **ADR-001** - C:\LexBrief is the codebase of record; matches OD-01 as decided on 2026-12-27
- **ADR-002** - Flask panel extended, Next.js deferred - matches the adoption rule
- **ADR-003** - SQLite with numbered migrations, no PostgreSQL/pgvector/Redis/S3
- **ADR-004** - SQLite job queue now, Temporal only on a trigger
- **ADR-006** - DPAPI secret vault, database stores references only
- **ADR-015** - Secrets never in the database
- **ADR-019** - Phase 9 evidence produced on temporary data roots - the isolation the manifest requires
- **ADR-020** - Cloud hosting and execution plane
- **ADR-022** - Model and provider abstraction
- **ADR-029** - Native PySide6 desktop over a headless controller layer
- **ADR-030** - Production hardening as a read-only report layer with owner-only sign-off

One new decision was required and is recorded as ADR-031: the relationship between this tree and the published `Agent_J` repository. It was not previously decided because no remote existed here (measured: 0 remotes).
