# 04 — Architecture assessment

**Phase 0 deliverable 4 of 13.** Compares the LexBrief architecture as it exists
with the MohithBrief Studio recommended architecture (§5 of the brief), under the
real constraints of this machine, and proposes the target design for Phase 1.

## 1. What exists today (observed)

- **Shape:** modular monolith in Python 3.11, package-per-domain
  (`scraper`, `processing`, `ai`, `evidence`, `content`, `seo`, `creative`,
  `video`, `distribute`, `analytics`, `admin`, `providers`, `storage`) with thin
  CLI wrappers in `scripts/` and a single-process Flask panel on `127.0.0.1:8790`.
- **Data:** one SQLite database (`data/lexbrief.db`, WAL) at schema v6 with 35
  tables, in-code numbered migrations (`lexbrief/storage/migrations.py`,
  `schema.py`), asserted idempotent and tested.
- **Jobs:** `jobs` table, `workqueue.py`, background job runner in the panel
  (`admin/jobs.py`), single model-call lock (`locks.py`), RAM gate before model
  calls, scheduled Windows task (`run_journalist`), `agent_runs` / `provider_calls`
  / `budget_ledger` usage records.
- **Validation:** Pydantic 2.12.5 is installed and already a dependency; request
  shapes at the CLI/panel boundary are hand-checked in places.
- **External I/O:** `requests` for scrapers and policy-guarded platform HTTP;
  Playwright is used offline as the local SVG→PNG renderer.
- **Ops:** backup, restore, restore drill, off-disk snapshot, action log JSONL,
  `secret_scan.py`, `smoke_test.py`, golden-set evaluation.

This is already a modular monolith with service/repository boundaries in most
domains. It is not an accidental pile of scripts.

## 2. What the brief recommends, and its own escape hatches

| Brief §5 item | Position in the brief itself | Fit on this machine |
| --- | --- | --- |
| Next.js + React + TypeScript + Tailwind | "Frontend" recommended | Node not installed; Next 16 requires Node ≥ 20.9. A Next build/dev server on 8 GB alongside the model is a real RAM cost |
| FastAPI + Pydantic + SQLAlchemy + Alembic | "Backend" recommended; "modular monolith initially" | FastAPI/SQLAlchemy/Alembic not installed; existing backend is Flask + sqlite3 + Pydantic already present |
| PostgreSQL + pgvector | "if justified by search requirements" | Not installed; SQLite v6 holds all live data and tests |
| Redis | "for cache and short-lived coordination" | Not installed; single-process local app has no coordination need yet |
| S3-compatible storage | for media/documents | Local disk works for single owner; object storage is a cloud-phase item (see `docs/phase0/CLOUD_MIGRATION_ARCHITECTURE.md` in the LexBrief repo) |
| Dedicated media-rendering workers | required by §4.6 | The job/worker pattern exists; the current video CLI runs in-process. Can move to the existing job queue as a dedicated worker command without Docker |
| Temporal vs queue-based worker | "Evaluate Temporal against a simpler queue-based worker design… Do not add Temporal solely because it appears" | SQLite `jobs` + `workqueue.py` already provides leases/attempts; Temporal is not installed and not justified at single-owner scale |
| Remotion + FFmpeg | Remotion "subject to current licence and deployment requirements"; FFmpeg for processing | Remotion Free License covers individuals and companies up to 3 people (verified 2026-12-16, remotion.dev) — owner qualifies today. But Node and FFmpeg are absent; existing video path already uses Playwright frames + FFmpeg plan |
| Docker + Compose, GitHub Actions, dev/staging/prod | Deployment/ops recommended | Docker absent; git repo exists; a CI workflow was committed under P1-02 (`.github/workflows`, per git log `f29eb2a`) — I did not re-open it in this pass |

## 3. Constraint analysis

1. **Hardware:** 8 GB RAM, 2C/4T, no GPU, with an explicit product rule of one
   model call at a time and a 1,500 MB free-RAM floor. Adding a Node dev server,
   a Postgres service, a Redis service and Docker Desktop to the same box directly
   competes with that floor.
2. **Continuity:** ~134 source files and 94 test files encode rules the owner
   relies on (never publish without approval, identifier grounding, ₹0 policy,
   provenance-tagged analytics, honest unavailable states). A rewrite to a new
   stack would have to re-prove all of that, violating "do not rewrite a working
   module without identifying why it needs replacement".
3. **No installs were authorised in this phase.** Every missing toolchain is an
   owner-gated step, not something to assume.
4. **Spec phase order:** §11 says do not attempt everything in one pass and §15
   says the first usable release is the text-based research-to-campaign workflow
   with a mock publishing adapter. That workflow needs none of PostgreSQL, Redis,
   Node or Docker.

## 4. Options considered

| Option | Description | Verdict |
| --- | --- | --- |
| A. Literal stack replacement | New Next.js frontend + FastAPI/SQLAlchemy/Alembic backend on PostgreSQL/pgvector + Redis + Docker + Remotion | Reject for now. Installs missing; high RAM pressure; would orphan tested behaviour; no user-facing capability gained in Phases 1–4 that Option B cannot deliver |
| B. **Evolve the existing monolith (recommended)** | Keep Python 3.11 + SQLite v6 + Flask localhost panel. Add Studio domains as new packages/tables/migrations; expose a typed JSON API (Pydantic-validated Flask blueprints) consumed by the panel pages; keep CLI parity. Introduce new infrastructure only when a trigger is met | **Recommended** |
| C. Hybrid frontend now | Option B plus a separate React/Next frontend once Node is installed | Defer. Needs owner to install Node LTS; interface boundary from Option B (typed JSON API) keeps this a drop-in later |

## 5. Recommended target design (for Phase 1 onward)

**Backend / services**
- Keep the modular monolith. New packages:
  - `lexbrief/studio/` — brand profile, pillars, series, rules, audiences,
    settings, secret vault (DPAPI), agent registry, knowledge entries.
  - `lexbrief/campaigns/` — the §7 campaign state machine (pure module with
    explicit edges, mirroring the discipline of `content/lifecycle.py`),
    campaign store, approval + content-hash freeze, workflow runs for
    **Start Newsroom Run**.
  - `lexbrief/research/` — configurable sources, discovery feed, dedupe reuse,
    entity extraction, explainable 7-factor scoring, editorial risk field.
  - `lexbrief/scripting/` (or extend `content/`) — multi-format script/content
    generation contracts (validated Pydantic outputs per format).
- Extend existing: `evidence` (dossier records, contradictions, unresolved
  questions), `creative` (templates, thumbnails), `video` (TTS provider
  abstraction, QC report, worker command), `distribute` (content-version freeze
  reference, scheduler, statuses per spec §3), `analytics` (goals), `admin`
  (Studio pages, CSRF-protected JSON endpoints).
- **API contract layer:** a small `lexbrief/studio/api.py` (or per-domain
  blueprints) returning Pydantic-validated JSON with consistent
  `{ok, data, error}` envelopes, auth/CSRF reusing `admin/auth.py`. The panel
  templates call it; CLIs call the same services. This is the typed boundary the
  brief asks for without adding FastAPI yet.
- **Workers:** keep `jobs`/`workqueue` as the durable queue (lease, attempts,
  idempotency key). Rendering and any long generation runs as queued jobs /
  dedicated CLI worker invocation, never inside a page request. Reassess Temporal
  only if multi-tenant concurrency appears.

**Data**
- Stay on SQLite v6 → v7 migrations (new numbered migration, additive tables,
  `schema_migrations` bump, idempotent, tested on a copy and then live with
  backup). Map spec §8 entities onto existing tables where they exist (see
  `02_EXISTING_FEATURE_INVENTORY.md` §4) and create only what is missing.
- Keep raw `sqlite3` repository style to avoid rewriting well-tested data access;
  validate all external input with Pydantic. Revisit SQLAlchemy/Alembic only if a
  PostgreSQL move is approved (the earlier cloud-migration design in the LexBrief
  repo keeps SQLite-family semantics via D1).

**Frontend**
- Extend the existing Flask panel with a Studio section: dark theme, violet
  accent tokens (CSS custom properties), compact left navigation, responsive
  grid, accessible forms (labels, focus states, keyboard order, error text),
  explicit loading/empty/error/disabled/success states on every page. No build
  step required.
- Record the missing UI collage as an open input; the textual direction is enough
  to define design tokens in Phase 1 without inventing screenshots.

**Media**
- Remotion: eligible for Free License today (≤ 3 people) but not installable now
  (no Node). Keep FFmpeg-plan assembly with honest `unavailable`; add a Remotion
  adapter only after Node + FFmpeg are installed and the owner confirms.
- Add provider abstractions for TTS/image per the existing `providers/registry.py`
  pattern (honest states; no paid fallback).

**Secrets**
- `lexbrief/studio/secrets.py`: DPAPI (`CryptProtectData`) via `ctypes` or Windows
  Credential Manager; store ciphertext in an ACL-protected file (reuse
  `privatefile.py`), DB stores only a reference/name. Settings UI shows masked
  values; `.env` import parses on the server and never returns raw values.

## 6. Trigger table — when to revisit deferred infrastructure

| Deferred item | Revisit when |
| --- | --- |
| PostgreSQL + pgvector | Multi-user/SaaS, >1 concurrent writer, or semantic retrieval needs embeddings beyond SQLite FTS |
| Redis | More than one process needs shared short-lived state or rate-limit coordination |
| S3-compatible storage | Media must be served to platforms by public URL from cloud, or disk backups/restores exceed local capacity |
| FastAPI | The JSON API surface outgrows Flask blueprints or an OpenAPI contract is needed by external clients |
| Next.js/React | Owner installs Node ≥ 20.9 and wants a richer SPA; the typed JSON boundary makes this additive |
| Docker / Compose | A second environment (staging/cloud) actually exists |
| Temporal | Workflows span processes/hosts or need durable timers at volume beyond the SQLite job queue |
| Remotion | Node + FFmpeg installed and programmatic motion graphics are needed beyond the current frame renderer |
