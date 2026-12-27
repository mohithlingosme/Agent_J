# MohithBrief Studio — Phase 0 deliverable set

Repository audit, requirements reconciliation, architecture validation, Qoder
extension inventory and ordered implementation backlog for the MohithBrief Studio
handoff (attachment `1afc98a9-5dce-4237-b729-19b5d63a1f73.txt`, 912 lines).

**Date:** 2026-12-16. **Scope:** Phase 0 only. No application code was written, no
extension installed, no git commit made, no live data changed (the live database
was opened read-only for schema and row counts).

## Deliverables

| # | File | Contents |
| --- | --- | --- |
| 1 | `01_REPOSITORY_MAP.md` | The two LexBrief copies, authoritative tree, package map, live DB tables/counts, toolchain probe |
| 2 | `02_EXISTING_FEATURE_INVENTORY.md` | Spec §4 pages, §6 agents, §7 state machine, §8 data model mapped to what exists (Working / Partial / Missing) |
| 3 | `03_BROKEN_FEATURE_INVENTORY.md` | Observed defects B-01…B-17 with evidence and disposition |
| 4 | `04_ARCHITECTURE_ASSESSMENT.md` | Existing vs recommended stack, constraints, options, recommended target design, deferral triggers |
| 5 | `05_SECURITY_ASSESSMENT.md` | Confirmed controls and gaps S-01…S-14 against §9 and standing constraints |
| 6 | `06_DEPENDENCY_AND_LICENCE_REVIEW.md` | Installed packages + licences, latest registry versions, Remotion/FFmpeg/licence positions, platform API facts |
| 7 | `07_REQUIREMENTS_RECONCILIATION.md` | Section-by-section reconciliation and open conflicts for the owner |
| 8 | `08_IMPLEMENTATION_BACKLOG.md` | Phases 1–9 with task IDs, sizes, dependencies, closing evidence |
| 9 | `09_RISK_REGISTER.md` | Risks R-01…R-21 and rollback positions |
| 10 | `10_ARCHITECTURE_DECISION_RECORD.md` | ADR-001…ADR-012 with sources, dates, statuses |
| 11 | `11_QODER_EXTENSION_INVENTORY.md` | Local extensions, 10-category marketplace search results, recommendations, install security rules |
| 12 | `12_PROJECT_SKILLS_AND_TOOLKIT_PLAN.md` | The 12 project skills, 5 commands, 6 agents, hooks, verified plugin manifest format |
| 13 | `13_ACCEPTANCE_TEST_MATRIX.md` | 13-step critical E2E (mock publishing), DoD, milestone acceptance |

## Key findings in one screen

1. **Codebase of record is `C:\LexBrief`** — the workspace holds a stale
   Nov LexBrief 0.1.0 copy with no git. Live code: 134 Python files, 94 test
   files, SQLite schema **v6** with 35 tables, git history with baseline + CI
   commits, but v6 budget-spine work is **uncommitted**.
2. **The machine cannot run the recommended stack as-is**: Python 3.11 + Flask +
   Pydantic + Playwright are present; Node.js (Next.js 16 needs ≥ 20.9), Docker,
   PostgreSQL, Redis, FastAPI/SQLAlchemy/Alembic and FFmpeg are **not installed**.
   On 8 GB RAM with a 1,500 MB free-memory floor, adding all of them conflicts
   with the product's own model gate.
3. **Most hard guarantees already exist** in LexBrief: evidence ledger +
   identifier verification, 17-state item lifecycle, distribution ledger + master
   pause + per-channel opt-in, provenance-tagged analytics + learning loop,
   backup/restore/drill, PBKDF2+TOTP+CSRF+lockout localhost auth, budget ledger.
   The Studio work is additive: brand, research scoring, ideation, campaign
   aggregate + approval freeze hash, multi-format Script Studio, goals, agent
   registry with scopes, knowledge base, DPAPI secret vault, Studio UI and the
   **Start Newsroom Run** workflow.
4. **Recommended path (ADRs, Proposed):** evolve the existing modular monolith
   (Python/SQLite/Flask + Pydantic JSON API), add schema v7 additively, build the
   campaign state machine beside the item lifecycle, DPAPI secrets vault, SQLite
   job queue instead of Temporal, keep Remotion/FFmpeg/Node/Postgres/etc. behind
   explicit triggers. Remotion Free License covers a single owner (≤ 3 people).
5. **Truthfulness flags:** the referenced UI collage was not attached; X API is
   paid in 2026 (conflicts with ₹0 policy → manual fallback unless owner
   approves); no platform credentials exist on the machine (`out 0`); FFmpeg is
   absent so no MP4 yet; full suite was not re-run in Phase 0 (last recorded
   2,888 passed, 2026-12-13).
6. **Qoder:** 10-category marketplace inventory recorded; nothing installed.
   Optional owner-selected candidates only (Frontend Design, Playwright, docs/GitHub
   read-only MCPs). The 12 project skills + `mohithbrief-engineering-toolkit`
   plugin design uses the documented `.qoder-plugin/plugin.json` format, with no
   MCP servers and no secrets.

## Ready next (needs owner go-ahead)

- **MB1-01**: confirm/commit the v6 working tree and record a fresh full-suite
  baseline.
- **MB1-02**: additive schema v7 migration, tested on a copy first.
- **MB1-03…09**: DPAPI secrets vault, settings service/UI, JSON API layer,
  Studio shell, Brand Studio seeds, audit-log mirror, dashboard cards + **Start
  Newsroom Run** record.

Deliverables written to this folder: `mohithbrief-studio/docs/phase0/`. The
studio code directory and whether the Studio ships inside `C:\LexBrief` are part
of the owner's Phase 1 confirmation (ADR-001).
