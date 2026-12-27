# 03 — Broken-feature inventory and defect log

**Phase 0 deliverable 3 of 13.** Conditions observed on the live machine and
repository on 2026-12-16. Severity: **High** blocks a spec requirement or data
integrity; **Medium** degrades reliability or process; **Low** cosmetic/process;
**Info** expected behaviour worth recording.

Nothing here was fixed during Phase 0; several items were already known and some
are owner decisions, not bugs.

| ID | Severity | Finding | Evidence | Impact | Proposed disposition |
| --- | --- | --- | --- | --- | --- |
| B-01 | Medium | Evidence claims are not auto-backfilled when a brief is generated. A fresh brief has 0 claims until `evidence.cmd backfill` is run, so the first verification report can read "clean" with a warning while the ledger is empty | Observed in owner session 2026-12-16: backfill created 189 claims across 42 briefs; the gate only blocked after backfill | Approval gate under-reports on brand-new briefs; relies on owner habit | Phase 1/3: call backfill (or claim extraction) inside the generate pipeline or as a hard pre-approval step; tests for "brief → claims exist" |
| B-02 | Medium | Most recent scheduled journalist run reported `partial`: one event's model reply failed JSON parsing | Observed in run reports during owner session | One event stalled; model retry path exercised | Phase 2/8: structured-output validation with bounded retry and an `agent_runs` failure reason; already partly handled — verify coverage |
| B-03 | Medium | `C:\LexBrief` working tree has uncommitted v6 budget-spine work (16 modified files, 5 untracked incl. `budget.py`, `test_migrations_v6.py`, tests) on top of commit `6ba7850` | `git status --short` 2026-12-16 | History does not match the tested/running state; risky rollback | Owner decision to commit when ready (not committed in Phase 0) |
| B-04 | Medium | Workspace `Agent_j` holds a stale Nov-7 LexBrief 0.1.0 copy with no git | Workspace inventory | Editing the wrong copy would silently diverge | Treat `C:\LexBrief` as the only codebase of record (ADR-001); optionally archive the stale copy |
| B-05 | High (for spec scope) | Recommended toolchain absent: no Node/npm (Next.js ≥ 16 needs Node ≥ 20.9), no Docker, no PostgreSQL/psql, no Redis, no FFmpeg; no FastAPI/SQLAlchemy/Alembic/uvicorn/psycopg/redis/temporalio/pgvector installed in `.venv` | `where`/`which` probes; `pip` probe; `requirements.txt` | The literal §5 stack and MP4 export cannot run here without installs (owner decision) | ADR-001/002/003/004: evolve existing Python/SQLite monolith; make installs explicit owner-gated steps |
| B-06 | Info | Video assembly cannot produce an MP4 on this machine because FFmpeg is absent; `assemble` prints the command it could not run and files an `unavailable` row | README; `video/tools.py`; probe | Spec §4.6 video render/export unmeetable until FFmpeg exists | Phase 5: owner installs FFmpeg (static build) or approves download; keep honest `unavailable` until then |
| B-07 | Info (blocking real publishing) | No platform credentials on this machine: distribution status reports `out 0` and every channel prints its setup step; Instagram/YouTube rows are `deferred needs_setup`, LinkedIn/RSS `package_ready`, website held | Owner-session distribution status after approval | Spec §4.8 real publishing requires owner OAuth/app approval per platform | Phase 6 + owner: connect accounts with least-privilege scopes; manual fallback until then |
| B-08 | Info | Website channel has been held/paused since 13 Dec (master pause / per-channel control state) | `distribute.cmd status` in owner session | Approved briefs do not reach the site automatically | Owner decides when to release; not a fault |
| B-09 | Info | 39 pending briefs awaiting review after the owner session approved one | DB count in owner session | Review backlog | Operational; dashboard banner already shows it |
| B-10 | Info | Model provider latch `TEMPORARILY_UNAVAILABLE` was observed earlier in the day and had returned to `FREE_AND_AVAILABLE` by session end | Live `providers` state during owner session | Gate refuses calls instead of oversubscribing 8 GB RAM — working as designed | None; monitor |
| B-11 | Low | `lexbrief.__version__` reports `0.1.0` though the package is far past that | Python probe 2026-12-16 | Misleading version strings in logs | Bump at next release/phase close |
| B-12 | Process | Full test suite not re-run in this Phase 0 pass (last recorded: 2,888 passed, ~923 s on an idle machine) | README / prior session; not re-measured now | Phase 0 baseline uses the last recorded figure, clearly dated | Run before first code change (Phase 1 acceptance gate) |
| B-13 | Scope | The "supplied UI collage" referenced by spec §4 was not part of the attachment (only the 912-line text brief was attached); workspace has one cover image `vibe_images/lexbrief-cover_*.png`, not verified as the collage | Attachment directory listing | Visual direction cannot be matched pixel-for-pixel | Recorded as an open input. Proceeding from the textual direction (dark interface, violet accents, compact navigation, editorial workspace) and flagged in README; ask owner to supply the collage before UI polish |
| B-14 | Low | Panel rate limiting: only login lockout (5 fails / 15 min) was found; no general request rate limit in `admin/` | grep of `lexbrief/admin`, `lexbrief/distribute` | Low risk on loopback-only panel; matters if ever exposed | Security phase: add simple per-address rate limit middleware |
| B-15 | Medium (design gap) | Agents have no enforced permission boundaries; tools are called by ordinary code paths | Inventory of §6 mapping | Spec §6 requires scoped contracts and "never give every agent unrestricted access" | Phase 3/4: agent registry + scope checks in workflow service before each stage runs |
| B-16 | Low | `metric_observations` table name used informally does not exist; the real table is `analytics_observations` | Read-only schema query | Naming confusion in docs/tests only | Use real names everywhere in Studio docs |
| B-17 | Info | Backups and DB are unencrypted at rest; protection relies on Windows account ACL (`privatefile.py`) | Code inspection (`privatefile.py`, README) | Acceptable for single-owner local machine; changes if DB leaves the box | Keep local-only; revisit for any cloud move |

## Not broken (confirmed working during the owner session)

- `evidence.cmd backfill`, `status`, `report`, `identifiers` ran with backups and
  produced the expected gate decision (blocked on 3 unverified material claims,
  cleared after owner verification with recorded reasons).
- `publish.cmd approve` exported Markdown, rebuilt `feed.xml`/`sitemap.xml`/indexes,
  stored the verification report, moved the content item to `published`, wrote
  `publications` rows, and logged the action.
- Read-only SQLite inspection did not alter the database.
