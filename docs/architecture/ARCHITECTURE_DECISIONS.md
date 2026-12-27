# 10 — Architecture Decision Record

**Phase 0 deliverable 10 of 13.** Every decision below has: status, date, context,
decision, consequences, sources. Status is **Proposed** (effective for Phase 1
unless the owner objects) or **Open** (owner must decide before the named phase).
Sources were read 2026-12-16 unless dated otherwise. Registry versions are latest
as of that date, not promises about future installs.

---

## ADR-001 — `C:\LexBrief` is the codebase of record; evolve it, do not rewrite

**Status:** Proposed. **Date:** 2026-12-16.

**Context.** The Qoder workspace holds a stale LexBrief 0.1.0 copy with no git;
`C:\LexBrief` holds the current system (134 Python files, 94 test files, schema v6
live DB, git repo with baseline/CI commits). The brief's master instruction says
audit first and "do not rewrite a working module without identifying why it needs
replacement"; it also recommends a Next.js/FastAPI/PostgreSQL stack.

**Decision.** All implementation changes target `C:\LexBrief`. Phase 0 documents
live in the workspace under `mohithbrief-studio/docs/phase0/`. Existing tested
modules (evidence, lifecycle, distribution, analytics, backup/restore, auth,
policy, budget) are extended, not replaced.

**Consequences.** No toolchain install is required to begin; existing guarantees
remain covered by their tests. Studio docs and code live in two places by design
(workspace docs, repo code) until the owner decides where the Studio code root is
tracked.

**Sources.** `git log`/`git status` in `C:\LexBrief`; workspace inventory; brief
§11 Phase 0, §14, §16.

---

## ADR-002 — Frontend: extend the Flask panel with a Studio section; Next.js deferred

**Status:** Proposed (revisit trigger below). **Date:** 2026-12-16.

**Context.** Brief recommends Next.js + React + TypeScript + Tailwind. This
machine has no Node.js; Next.js 16 requires Node ≥ 20.9. The panel is Flask
3.1.3 server-rendered Jinja on `127.0.0.1:8790`, with auth/CSRF already wired.
8 GB RAM must keep ≥1,500 MB free for model calls.

**Decision.** Build the Studio UI inside the existing Flask panel with CSS custom
properties for the dark/violet tokens, a compact sidebar, responsive layout and
accessible form components. Expose a Pydantic-validated JSON API (Flask
blueprints) so a future Next.js frontend can be added without touching services.

**Revisit trigger.** Owner installs Node ≥ 20.9 and wants a richer SPA, or the
API surface needs OpenAPI clients.

**Consequences.** No build step, no Node RAM cost, immediate integration with
existing auth/CSRF. Deviation from the recommended stack is documented here.

**Sources.** `nextjs.org/docs/app/getting-started/installation` (snippet dated
2026-12-04: "Minimum Node.js version: 20.9"); npm registry: `next@16.5.2`
`engines.node >=20.9.0`; `C:\LexBrief\lexbrief\admin\panel.py`; brief §5, §15.

---

## ADR-003 — Data: stay on SQLite with numbered migrations (v7 next); no PostgreSQL/pgvector/Redis/S3 now

**Status:** Proposed. **Date:** 2026-12-16.

**Context.** Live DB is SQLite WAL at schema v6 with 35 tables, idempotent
migrations and 94 test files depending on it. Brief says PostgreSQL primary,
pgvector "if justified", Redis, S3-compatible storage. None of these are
installed; data is single-owner local.

**Decision.** Add Studio tables through a new additive migration v7 in the
existing `lexbrief/storage/migrations.py` mechanism, with tests on a DB copy and
a verified backup before live migration. Keep raw `sqlite3` repositories and the
existing prefixed-ID scheme. Revisit PostgreSQL/pgvector when semantic retrieval
or multi-user concurrency is actually needed; Redis/S3 only when a second
process or public media URL requirement appears (Instagram API does need public
media URLs — the website host can serve them meanwhile).

**Consequences.** SQLite's single-writer limit is acceptable for one owner and
serialized jobs. Full-text search via SQLite FTS is the first knowledge-base
retrieval step. ID deviation from brief §8 (UUIDs) is deliberate.

**Sources.** read-only schema query 2026-12-16 (35 tables, v6); brief §5 ("if
justified"), §8; `lexbrief/storage/migrations.py`.

---

## ADR-004 — Workflow engine: SQLite job queue now; Temporal only on a trigger

**Status:** Proposed. **Date:** 2026-12-16.

**Context.** Brief says evaluate Temporal against a simpler queue-based worker
design and "do not add Temporal solely because it appears". Existing `jobs`
table, `workqueue.py`, locks and single model-call gateway already provide durable
rows, leases and retry. Temporal is not installed (`temporalio` 1.38.0 on PyPI).

**Decision.** Implement campaign workflow runs on the existing queue with new
`workflow_runs` / `workflow_stages` tables; each stage records start/end/outcome/
error/attempts and is idempotent. Rendering and model stages run in queued jobs,
never inside web requests.

**Revisit trigger.** Workflows must span hosts/processes or need durable timers
at multi-tenant volume.

**Sources.** PyPI `temporalio` 1.38.0; `lexbrief/workqueue.py`, `lexbrief/jobs.py`;
brief §5, §7.

---

## ADR-005 — Two state machines: add the campaign machine beside the item lifecycle

**Status:** Proposed. **Date:** 2026-12-16.

**Context.** Spec §7 defines campaign states `DISCOVERED … COMPLETED` + 7
exceptions. Existing `lexbrief/content/lifecycle.py` defines 17 item states
(`idea … analysing` + 6 exceptions) with an asserted transition table.

**Decision.** Build `lexbrief/campaigns/lifecycle.py` as a pure module with the
spec's states/edges, audit rows, and the approval-freeze hash. Keep the item
lifecycle untouched; document the mapping (e.g. campaign `DRAFTING` drives item
`drafting→editing`; campaign `QUALITY_CHECK` uses verification report + QC;
campaign `PUBLISHED` aggregates item `published` and publication rows).

**Consequences.** Both machines are tested. No exporter or evidence test breaks.

**Sources.** `lexbrief/content/lifecycle.py` (17 states); brief §7.

---

## ADR-006 — Secrets: Windows DPAPI vault + `privatefile` ACL; DB stores references only

**Status:** Proposed. **Date:** 2026-12-16.

**Context.** Standing constraint: no credentials in UI source, logs, git or
unprotected SQLite fields; use Windows Credential Manager or DPAPI. Current
credentials come from env vars, client files and an ACL-protected token file.

**Decision.** New `lexbrief/studio/secrets.py` encrypts secret values with
DPAPI (`CryptProtectData` via `ctypes`) and writes ciphertext to an ACL-protected
file; DB stores only `secret_refs` names. Settings page shows masked values,
supports server-side `.env` import (validate known keys, mask, never overwrite
unknown), connection tests and safe `.env.example` export.

**Consequences.** No new dependency. Tests must prove plaintext never appears in
responses/logs and that DPAPI round-trip works for the current Windows user.

**Sources.** brief §9, §4.14; `lexbrief/privatefile.py`;
`lexbrief/distribute/credentials.py` (env/client-file/token-file paths).

---

## ADR-007 — Media: keep the local renderer + FFmpeg plan; Remotion/FFmpeg are owner-gated installs

**Status:** Proposed. **Date:** 2026-12-16.

**Context.** Remotion Free License covers individuals and companies of up to 3
people with unlimited commercial use (verified from remotion.dev pricing page);
Company License starts with paid tiers (Automators min $100/month, Creators
$25/seat/month, Enterprise from $500/month). Node and FFmpeg are absent on this
machine.

**Decision.** Keep Playwright frame rendering + FFmpeg plan with honest
`unavailable`. Add TTS provider abstraction, QC report, worker job path and
16:9/9:16 export profiles. Install FFmpeg (static build) only on owner approval,
recording the build's licence in docs. Consider Remotion only after Node is
installed and the licence position is re-checked.

**Consequences.** No MP4 today (honest). No licence exposure now; a future paid
tier is flagged before use.

**Sources.** `remotion.dev/docs/license/pricing` (read 2026-12-16); npm
`remotion@4.0.550`; toolchain probe; brief §4.6, §9.

---

## ADR-008 — Publishing: honest capability matrix + manual fallback; X stays manual under ₹0 policy

**Status:** Proposed (X status Open for owner). **Date:** 2026-12-16.

**Context.** Verified: YouTube Data API default 10,000 units/day incl. 100
`videos.insert`/day per project (Google quota page snippet 2026-12-03);
Instagram content publishing requires professional account + FB Page, public
media URL, container→publish, 100 posts/24 h, carousels ≤20 (Meta official doc);
LinkedIn member posting self-serve with `w_member_social` (secondary sources).
X API is paid per use in 2026 per secondary sources, with an official
pay-per-use pilot announcement dated 2025-10-20 (Free $0 / Basic $200 / Pro
$5,000 tiers before). Zero-cost policy is code.

**Decision.** Implement the six spec statuses from real checks. Adapters must
verify an external publication id before reporting success; on timeout they
query the platform before any retry. Every channel has a manual fallback (ready
package + mark-as-posted). X and any paid-tier platform remain manual unless the
owner explicitly approves paid access within the AI budget envelope.

**Sources.** developers.google.com/youtube/data/determine_quota_cost (snippet
2026-12-03); developers.facebook.com/documentation/instagram-platform/content-publishing;
devcommunity.x.com/t/announcing-the-x-api-pay-per-use-pricing-pilot/250253;
brief §3, §4.8.

---

## ADR-009 — Qoder development extensions: inventory now, install nothing without selection

**Status:** Proposed. **Date:** 2026-12-16.

**Context.** Brief §13 requires inspecting available Qoder extensions, recording
an inventory, and installing only materially supporting ones, with no production
secrets and no broad write access.

**Decision.** Inventory recorded (`11_QODER_EXTENSION_INVENTORY.md`). No
extension installed in Phase 0. Local project skills (12) and the
`mohithbrief-engineering-toolkit` plugin are authored in-repo; any marketplace
install is proposed to the owner with candidate details and requires explicit
selection first.

**Sources.** `find-extensions` skill rules; `mcp__qoder-settings__search_extensions`
results 2026-12-16; local `~/.qoder/skills`, `installed_plugins_v2.json`.

---

## ADR-010 — Qoder plugin packaging follows the documented manifest

**Status:** Proposed. **Date:** 2026-12-16.

**Context.** Need a valid package for `mohithbrief-engineering-toolkit`.

**Decision.** Plugin directory with `.qoder-plugin/plugin.json` (only `name`
required; optional `version`, `displayName`, `description`, `author`,
`homepage`, `license`, `keywords`, `dependencies`; component fields `commands`,
`agents`, `skills`, `outputStyles`, `workflowsPath(s)`, `hooks`, `mcpServers`,
`settings`). Conventional folders: `commands/*.md`, `agents/*.md`,
`skills/<name>/SKILL.md`, `hooks/hooks.json`, `.mcp.json` (fallback `mcp.json`).
Validate with the documented `validate` subcommand before delivery. No real
secrets in the package.

**Sources.** `docs.qoder.com/cli/plugins-reference` (fetched 2026-12-16);
`docs.qoder.com/developers/plugins/quickstart`.

---

## ADR-011 — Brand naming and starter values

**Status:** Open (owner). **Date:** 2026-12-16.

**Context.** Brief names product "MohithBrief Studio" and brand "MohithBrief —
Law. Technology. Business. Explained." with pillar allocations 35/30/20/15 and
audience segments. Existing product/docs/exports say LexBrief / "Mohith's Brief".

**Decision (proposed).** Store the brief's brand profile as editable seed data
in Brand Studio (pillars soft, audience segments), but do not rename existing
exports, feed titles, slugs or published pages until the owner confirms.

**Sources.** brief §2, §3; existing `README.md`, exports.

---

## ADR-012 — Missing UI collage

**Status:** Open (owner). **Date:** 2026-12-16.

**Context.** Brief §4 refers to a "supplied UI collage" for visual direction; it
was not attached (only the text attachment exists; workspace has a single cover
image, not verified as the collage).

**Decision (proposed).** Proceed with the textual direction (dark interface,
violet accents, compact navigation, editorial workspace) expressed as design
tokens; request the collage before final UI polish instead of inventing fidelity
to it.

**Sources.** attachment directory listing 2026-12-16.

---

## ADR-013 — Studio data lives in schema v7–v9, additive only

**Status:** Accepted (implemented 2026-12-16). **Date:** 2026-12-17.

**Context.** MB1-02 (Phase 1) needed storage for brand, research, campaigns,
workflow runs, agents, goals and audit rows; Phase 6 added the publication
ledger; Phase 7 added experiments. The legacy journalist tables must keep
working and the live database is upgraded by the owner, not by tests.

**Decision.** Three additive migrations, one per phase that needed storage:
v7 (23 Studio tables incl. `brand_profiles`, `workflow_runs`, `workflow_stages`,
`agents`, `goals`, `campaigns`, `campaign_approvals`, `secret_refs`,
`audit_logs`), v8 (`publication_records`), v9 (`experiments`). Each migration
is idempotent, leaves every existing table and row untouched, stamps
`schema_migrations` and `meta('schema_version')`, and is covered by
`tests/test_migrations_v7.py`, `v8.py`, `v9.py`. Phase 8 added no migration.
`restore.TABLES_TO_COUNT` names the 18 tables a restore drill checks.

**Sources.** `lexbrief/storage/migrations.py`, `schema.py`, `lexbrief/restore.py`,
`docs/phase1/PHASE_1_REPORT.md` … `docs/phase7/PHASE_7_REPORT.md`.

---

## ADR-014 — Single-owner admin session, CSRF and a no-echo JSON API

**Status:** Accepted (implemented 2026-12-16). **Date:** 2026-12-17.

**Context.** §9 requires secure auth, strong hashing, permission checks, CSRF
and input validation. The product has one owner and no user table.

**Decision.** One admin credential in `data/admin/admin.json` (owner-only ACL
via `privatefile`), PBKDF2-HMAC-SHA256 at 600,000 iterations, 5 failures →
15-minute lock (ceiling 30 min), 30-minute idle / 8-hour absolute session,
`hmac.compare_digest` comparisons. Every state-changing request is a POST with
a `csrf` form field or `X-CSRF-Token` header (`admin/panel.py` guard, 400 on
mismatch) or JSON through `lexbrief/studio/api.py`, which uses Pydantic models
with `extra="forbid"` and returns a 422 `validation_error` that never echoes
the submitted value. Studio POSTs are form routes checked by the same guard.
There is no role model beyond "owner"; agent scopes (ADR-018) are the only
permission layer. Rate limiting is login lockout only — see
`docs/phase9/SECURITY_REVIEW.md` gaps 2–3.

**Sources.** `lexbrief/admin/auth.py`, `lexbrief/admin/panel.py`,
`lexbrief/studio/api.py`, `docs/phase9/SECURITY_REVIEW.md`.

---

## ADR-015 — Secrets: DPAPI vault, never in the database

**Status:** Accepted (implemented 2026-12-16). **Date:** 2026-12-17.

**Context.** §9 requires encrypted secrets, rotation/revocation and no
credentials in Git, logs or unprotected SQLite fields.

**Decision.** `lexbrief/studio/secrets.py` stores each secret as a DPAPI
(`CryptProtectData`, current-user scope, app entropy) blob at
`<data_root>/secrets/<ref_id>.json` with an owner-only ACL; the
`secret_refs` table holds only name, provider, purpose, scopes and a SHA-256
of the ciphertext. Values are never returned to templates, logs, audit
summaries or job payloads (tests cover the web form, rotation, revocation and
`tests/test_phase9_no_secrets_in_logs.py`). Non-Windows hosts refuse with
`SecretVaultUnavailable` rather than degrade to plaintext. Rotation and
revocation are explicit owner actions on `/studio/settings`. `studio.env`
stays a plaintext config file for non-secret settings and is flagged as
hygiene gap 4 in `SECURITY_REVIEW.md`.

**Sources.** `lexbrief/studio/secrets.py`, `lexbrief/studio/envsettings.py`,
`tests/test_studio_secrets.py`, `tests/test_phase9_no_secrets_in_logs.py`.

---

## ADR-016 — Hash-chained audit log with a JSONL mirror

**Status:** Accepted (implemented 2026-12-16). **Date:** 2026-12-17.

**Context.** §9 requires an audit trail; the legacy app already logged actions
as JSONL.

**Decision.** `lexbrief/studio/audit.py` writes `audit_logs` rows that each
carry `prev_hash` and `entry_hash` so any edit or deletion breaks the chain;
`verify_chain()` is surfaced on `/studio/operations` and checked after the
Phase 9 acceptance and performance runs. Every audited action is mirrored to
`<logs_root>/actions.jsonl` through `record_and_mirror`, with the same
redaction rules as the legacy log. The Phase 9 no-secrets-in-logs test walks
the database text and every file under the temp data root for the fixture
value.

**Sources.** `lexbrief/studio/audit.py`, `tests/test_studio_audit.py`,
`tests/test_phase9_no_secrets_in_logs.py`.

---

## ADR-017 — Publishing: kill switch, per-platform opt-in, frozen disclosures

**Status:** Accepted (implemented 2026-12-16). **Date:** 2026-12-17.

**Context.** §9 requires a global publishing kill switch and platform
disclosures per current rules; §12 forbids destructive tests on real
accounts.

**Decision.** Studio publishing reuses the legacy `publish_controls` master
pause. No platform publishes automatically unless the owner calls
`set_automatic(platform, enabled=True, confirm=True, reason=…)`; the pause
stops every dispatch. Disclosures are frozen into the approval and re-checked
at dispatch (`publishing.py` lines ~1538–1546, 1730–1732); account readiness
reports `missing_scopes` against each platform's `required_scopes` /
`optional_scopes` (least privilege). Real platforms have no adapter connected
and report `publishing_unavailable`; Phase 9 exercises only `MockAdapter`
(`publishing.MockAdapter`) against a temporary database. The owner's real
sites and accounts are not touched.

**Sources.** `lexbrief/studio/publishing.py`, `lexbrief/studio/approval.py`,
`tests/test_studio_publishing.py`, `docs/phase6/PHASE_6_REPORT.md`.

---

## ADR-018 — Newsroom Run: deterministic offline executor with agent scopes

**Status:** Accepted (implemented 2026-12-16). **Date:** 2026-12-17.

**Context.** The brief's primary action is **Start Newsroom Run**; every stage
must be recorded, observable, retryable and auditable, and the system must
never pretend success from model text. The 8 GB host allows one model call at
a time; Phase 8 had to work offline.

**Decision.** `lexbrief/studio/newsroom.py` runs a fixed 12-stage pipeline
(`EXECUTOR_VERSION = "newsroom-v1"`), records every stage in `workflow_stages`
and every agent step in `agent_runs`, and stops at `awaiting_approval` for the
owner's frozen approval before executing. It is deterministic and makes no
model call; copy comes from the deterministic format contracts and media from
the Phase 5 pipeline. Nine agents in `lexbrief/studio/agents.py` hold explicit
scopes; `approval.approve` is protected — no agent holds it, so only the owner
can approve. Failures are recorded as failed rows, not successes. Schedules
(`newsroom.schedule`) exist and are tested; no background tick is wired (the
owner's `scripts\work.cmd tick` is not modified). The Newsroom and Settings
pages call `envsettings.connection_checks`, which issues a live
`GET <OLLAMA_BASE_URL>/api/tags` with a 2.0 s timeout; on this host `localhost`
took ~2,048 ms against ~31 ms for `127.0.0.1` (MB9-03), so `.env.example` now
sets `127.0.0.1`.

**Sources.** `lexbrief/studio/newsroom.py`, `lexbrief/studio/agents.py`,
`lexbrief/studio/schedules.py`, `docs/phase8/PHASE_8_REPORT.md`,
`docs/phase9/studio_perf_evidence.md`.

---

## ADR-019 — Phase 9 evidence is produced on temporary data roots

**Status:** Accepted (implemented 2026-12-17). **Date:** 2026-12-17.

**Context.** The standing rule is never to touch the live database when
testing, and evidence files may only contain measured values.

**Decision.** The Phase 9 scripts (`scripts/studio_acceptance.py`,
`scripts/restore_drill.py`, `scripts/studio_perf.py`,
`scripts/secret_scan.py`) each create a fresh temporary data root, set the
`LEXBRIEF_*` path variables to it, refuse to run if the resolved root equals
the configured live root, and write a JSON evidence file plus a Markdown
transcript under the Qoder workspace
(`mohithbrief-studio/docs/phase9/`). The live root `C:\LexBrief\data` is only
read for comparison (`Settings.from_env()`), never written. Live-data refresh
(`restore.cmd drill` against `data\backups`) is left to the owner as a hygiene
step. Rollback is by restoring the pre-migration backup kept by `backup.py`
and the documented `scripts\restore.cmd` procedure (see MB9-05 gate evidence).

**Sources.** `scripts/studio_acceptance.py`, `scripts/restore_drill.py`,
`scripts/studio_perf.py`, `docs/phase9/*.md`.

---

The ADRs below implement §27.1 item 8 and §4.3–4.4 of
`docs/specification/LXB-ENG-SPEC-001_v1.0.md` (LXB-ENG-SPEC-001 v1.0).
They are recorded 2026-12-17 in R0. Where a provider price or limit is
quoted it is marked **unverified** and MUST be re-checked live before any
paid plan or account is created (§28).

## ADR-020 — Cloud hosting and execution plane

**Status:** Proposed (owner gate above ₹500/month). **Date:** 2026-12-17.

**Context.** §4.3 requires scheduled and queued workflows to run without the
owner's PC, using a durable job coordinator, Python-compatible workers for the
existing engine, lightweight edge functions, a persistent database, object
storage, CDN for the website, a cloud secret store and observability. The
hosting budget is ₹500/month separate from the ₹1,000 API budget (FR-070).
`.github/workflows/ci.yml` notes that GitHub-hosted private-repo minutes are
billed beyond the free allowance — roughly $12/month at 15 min/day of Windows
runs, **unverified**, which alone would exceed ₹500.

**Options considered.**

| Option | Fits §4.3 | Cost risk | Notes |
|---|---|---|---|
| A. GitHub Actions as scheduler + worker (scheduled `workflow_dispatch`/cron, commit or artifact as state) | Partial | Free minutes for public repos; private Windows minutes metered | §4.3 says Actions must not be treated as an unlimited durable queue; delayed schedules need catch-up; state must live outside the runner |
| B. Cloudflare Workers + Cron Triggers + D1 + R2 (+ Queues) for coordination/edge, with heavy Python work (PDF, research, video) kept out of the Worker runtime | Partial (edge + durable DB/object storage + secrets yes; Python engine no) | Free tier limits and CPU/time caps must be verified live | §4.3: Workers are for lightweight edge/API/dispatch, not heavy PDF or long pipelines |
| C. Small always-on VPS running the Python worker + SQLite/Postgres copy | Yes for Python engine | **Unverified**; likely at or above ₹500/month for a Windows-capable or Linux 1–2 GB instance | Would need owner approval if >₹500 |
| D. Managed job platform (e.g. container cron/scheduler PaaS) | Yes | **Unverified**, typically per-seat/usage priced | Same owner gate |

**Decision (provisional, R2).** Build the R2 execution layer so the engine is
host-agnostic first: every cloud job is a typed envelope in the existing job
store with lease, idempotency key, catch-up window and a worker entry point
(`python -m lexbrief...`) that behaves identically locally and in CI. Use
option A for bounded scheduled runs with catch-up logic as the first
verifiable execution plane (it needs no new account), and design the
store boundary so option B (Workers + D1 + R2) can host dispatch and state
later. Do not create any paid plan, account or upgrade in this release;
the price/limit comparison for A–D is an R2 deliverable with live-verified
numbers in `docs/operations/CLOUD_DEPLOYMENT_AND_RECOVERY.md`. If the
lowest-cost option that meets durability exceeds ₹500/month, stop and raise
an owner gate (§27.5).

**Consequences.** No always-on cloud autonomy is claimed until the selected
plane has durable state, tested catch-up and a restart-without-duplicate
test. The desktop stays a supervisory client.

**Sources.** Spec §4.3, §16.5, FR-070/072; `.github/workflows/ci.yml`;
`docs/operations/CLOUD_DEPLOYMENT_AND_RECOVERY.md`.

## ADR-021 — Database and storage during migration

**Status:** Accepted for R0–R2; revisit at R3/R4 with measurements.
**Date:** 2026-12-17.

**Context.** ADR-003 chose SQLite with numbered migrations (now v9, 64
tables). §4.4 prefers a PostgreSQL-compatible relational store, object
storage, full-text search before semantic search, `pgvector` only when
evaluation proves benefit, relational links first, and durable queues with
leases and idempotency keys. It also says not to use a vector database as the
system of record or keep the only copy of legal sources in ephemeral storage.

**Decision.** Keep the existing SQLite database (schema v9, additive numbered
migrations) as the system of record while execution stays local and while a
cloud worker has not been selected. In R1–R2 make every new table and query
portable to PostgreSQL (no SQLite-only syntax in new migrations, ISO-8601 UTC
timestamps, explicit ids, FTS behind the existing knowledge interface).
Switch to a PostgreSQL-compatible cloud store only when (a) the selected
cloud execution plane cannot durably reach local SQLite, or (b) a measured
size/latency/concurrency limit is hit. Raw documents and media are stored by
content hash (`scraper/raw_store.py`, `media/assets.py`) so an
object-storage backend is a storage adapter, not a schema change.
`pgvector` waits for the R3 retrieval evaluation; FTS5 remains the lexical
index in the meantime.

**Consequences.** No destructive migration now; backup and restore evidence
(FR-074) stays valid. The DB migration plan is re-evaluated in R2 with the
cloud decision.

**Sources.** Spec §4.4, §17.9, FR-015/016/025; ADR-003, ADR-013; R0 audit §3.

## ADR-022 — Model/provider abstraction and production inference

**Status:** Accepted (direction); provider choice after R1 golden-set gate.
**Date:** 2026-12-17.

**Context.** Production currently calls local Ollama through
`lexbrief/ai/gateway.py` (`MODEL_PROVIDER = "ollama"`). `lexbrief/policy.py`
forces ₹0 and blocks paid calls; `lexbrief/budget.py` already implements the
₹1,000 / ₹640 / ₹800 / ₹200 policy and a `budget_ledger`. The spec requires
cloud model APIs in production through one gateway (§16.1), no local
inference in production (§2, §20), and a real cost ledger (FR-068/069).

**Decision.** Extend the existing `ModelGateway` — do not create a second
gateway. Add a provider adapter interface beside `OllamaClient` with an
HTTP adapter for chat-completions-style JSON APIs (configurable base URL,
model id, headers from the secret store, structured-output request, usage
tokens, request id, typed errors, timeout, bounded retry). The adapter is
tested with a mock transport; no live key is required to land it. Provider
candidates named in §16.2 (Claude Haiku 5.5, GPT-6 Luna, Gemini 3.5
Flash-Lite) and their identifiers/prices/terms are **unverified** and must be
re-checked at implementation time; selection is by the frozen golden set in
R1, not by preference. Pricing is read from `model_prices` (refuse unknown
price), every call writes a `budget_ledger` row through `record_usage`, and
`budget.decide` gates automated calls at ₹800 with a warning at ₹640.
`policy.FLAGS` keeps auto-top-up, auto-upgrade, paid fallback and credit
purchase `False`. Local Ollama stays as the offline development/test
provider until the R1 golden-set gate passes and the owner supplies keys;
then the production path stops depending on it.

**Consequences.** R1 exit gate: non-zero cost rows, correct blocking, tests
for ₹640/₹800/₹200 and no-bypass, regression pass. No live paid call is made
in this repository without an owner-provided key.

**Sources.** Spec §2, §16, §23.8, FR-068/069/071; `lexbrief/ai/gateway.py`,
`lexbrief/budget.py`, `lexbrief/policy.py`, `docs/DEEP_RESEARCH_AI_MODEL_MIGRATION.md`.

## ADR-023 — Website and CMS stack

**Status:** Proposed (R7). **Date:** 2026-12-17.

**Context.** §12 requires the full Mohith's Brief page set, a CMS workflow
(draft, edit, preview, approve, publish, update, archive, restore), SEO
metadata/JSON-LD/sitemap/robots/canonical/redirects and an owner-approved
deploy with rollback. The repo already has `seo/structured.py` (JSON-LD,
sitemap, front-matter), `seo/onpage.py`, `deploy.py` and
`distribute/website.py` (Cloudflare Pages Direct Upload). ADR-002 deferred
Next.js.

**Decision.** Keep content in the existing SQLite/CMS tables as the source of
record; render the public site as a static build from that store using a
lightweight static-site pipeline (Astro or an equivalent static generator;
choice to be confirmed by measured build feasibility inside the hosting
budget in R7 — no framework lock-in in storage). Deploy through the existing
Cloudflare Pages Direct Upload adapter behind the approval gate; preview
builds and rollback use Pages deployments. The existing SEO modules are kept
and extended for robots/canonical/redirects. No DNS or mail-record change is
automated; any DNS change needs explicit owner approval and a pre-change
zone export (§28, FR-050).

**Consequences.** The CMS is independent of the generator. R7 must produce
staging deployment and rollback evidence before any production publish.

**Sources.** Spec §12, FR-044…050; `lexbrief/distribute/website.py`,
`lexbrief/deploy.py`, `lexbrief/seo/*`; ADR-002.

## ADR-024 — Social connector routing

**Status:** Accepted. **Date:** 2026-12-17.

**Context.** §11 lists seven destinations: Instagram Creator, Facebook Page,
LinkedIn personal, YouTube, X, Threads and the mohithbrief.in website, with
one active publisher per channel, a stable idempotency key
(`parent_content_id + channel + content_version + connector_id +
media_manifest_hash`) and a publication state machine. The repo has working
(mock/local) adapters for Instagram, YouTube and the website plus a
capability matrix and ready-to-post packages. ADR-008 kept unsupported
channels manual under the ₹0 policy.

**Decision.** One connector contract (§18: `health_check`, `connect`,
`refresh_credentials`, `get_capabilities`, `prepare_payload`,
`validate_payload`, `publish_or_dispatch`, `get_remote_status`,
`get_metrics`, `revoke`, `estimate_cost`, `record_cost`) implemented on the
existing `distribute/` base. Routing is by `channel → connector` with a
single active connector per channel; conflicting configuration is rejected.
Capability gaps return a ready-to-publish package, never a fake success.
Facebook Page, LinkedIn personal, X and Threads adapters are added in R8 as
mock/tested connectors against official API permissions only, and stay
labelled **mocked** until the owner authorises the account and a live test
is recorded. Instagram and YouTube adapters are preserved and regression
tested. No autonomous posting outside the approved publication state
machine; high-risk content and budgets follow the existing gates.

**Consequences.** No new external account or credential is needed for R8;
owner authorisation is listed in `docs/operations/OWNER_ACTIONS.md`.

**Sources.** Spec §11, §18, FR-051…058; `lexbrief/distribute/*`,
`lexbrief/studio/publishing.py`; ADR-008, ADR-017.

## ADR-025 — Costed cloud execution plane (R2, live-verified prices)

**Status:** Proposed — selection made on live-verified prices; **nothing is
activated**: no cloud account, bucket, paid plan or paid call exists. The owner
must create the account/payment method before activation (OWNER_ACTIONS gate
#2). **Date:** 2026-12-17.

**Context.** ADR-020 deferred the price comparison to R2. §4.3 requires a
comparison of current price, free-tier limits, suspension rules, database
durability, execution time, storage, egress and secret capabilities, and a
costed ADR selecting the lowest-cost architecture that meets durability and
recovery. §16.5/§27.5 require a transparent warning where the qualifying option
exceeds ₹500/month or relies on a non-durable free tier.

**Prices retrieved live on 2026-12-17** from the official pages below. FX used:
USD→INR **92.213571** and EUR→INR **98.439989** (open.er-api.com, response
timestamp 2026-12-17T00:02:32Z). INR figures are arithmetic on the quoted price
at that FX; they are not bills and do not include GST or card fees.

| Option | Verified price (source, 2026-12-17) | INR/month at live FX | Python engine + durable state? |
|---|---|---|---|
| A. GitHub Actions, Free plan private repo (`docs.github.com/en/billing/concepts/product-billing/github-actions`) | **$12 USD/month included compute** (a monetary amount, not fixed minutes); beyond it Linux 1-core $0.002/min, Linux 2-core $0.006/min, Windows 2-core $0.010/min, macOS $0.062/min; artifacts 500 MB, cache 10 GB, storage $0.25/GB-month | included $12 = ₹1,106.56 of compute; 15 min/day Windows = 450 min × $0.010 = $4.50 (₹414.96), absorbed inside the included $12 → $0 marginal | **No** as a durable queue: scheduled runs "can be delayed during periods of high loads" (start of every hour) and queued jobs "may be dropped"; public-repo schedules disabled after 60 days of inactivity; state must live outside the runner. Usable for CI and bounded scheduled runs with catch-up only |
| B. Cloudflare Workers + Cron + D1 + R2 (+ Queues) (`developers.cloudflare.com/workers/platform/pricing/`, `/d1/platform/pricing/`, `/r2/pricing/`, `/queues/platform/pricing/`) | Workers Free: 100,000 req/day, 10 ms CPU/invocation; Paid $5/month (10M req, 30M CPU-ms). Cron triggers included; cron ≥1 h interval max 15 min CPU/invocation (5 min otherwise). D1 Free: 5M rows read/day, 100k rows written/day, 5 GB, 10 databases. R2 Free: 10 GB-month storage, 1M Class A + 10M Class B ops/month, free egress; overage $0.0185/GB-month (changing from $0.015 on 2027-01-01 for new subscriptions), $4.50/M Class A, $0.36/M Class B. Queues page: Workers Paid $5/month includes 1M operations/month, $0.40/M overage; free-tier line lists 10,000 ops/day, 24 h retention | Free tiers ₹0; Workers Paid $5 = ₹461.07 | Edge dispatch/state/object storage **yes**; the existing Python engine **no** (§4.3: Workers are for lightweight edge/API/dispatch, not heavy PDF or long pipelines). Selected for off-disk storage + optional dispatch |
| C1. Fly.io `shared-cpu-1x` 512 MB + volume (`docs.fly.io/about/pricing`) | $3.69/month machine; 1 GB volume $0.15/GB-month; 256 MB $2.19, 1 GB $6.70; egress $0.02/GB (lowest-cost regions) and $0.12/GB (Africa & India); free plan: $1 credit without card, $5 usage/month once a card is added, up to 3 shared-CPU machines, 5 GB volumes, auto-moves to Developer above $5 usage | $3.84 = **₹354.10** (256 MB + 1 GB: $2.34 = ₹215.78; 512 MB + 10 GB: $5.19 = ₹478.59; 1 GB RAM alone $6.70 = ₹617.83) | **Yes** — always-on Linux, unchanged Python worker, SQLite + raw store on the volume; durably recoverable only together with the off-disk copy below |
| C2. DigitalOcean Basic Droplet (`digitalocean.com/pricing/droplets`) | $4.00/month: 512 MiB RAM, 1 vCPU, 10 GiB SSD, 500 GiB transfer ($0.00595/hour) | ₹368.85 | **Yes** — runner-up; 10 GiB disk included, ₹14.75/month more than C1 |
| C3. Hetzner CX23 (`hetzner.com/cloud/cost-optimized/`) | €5.99/month excl. VAT incl. IPv4: 2 vCPU, 4 GB, 40 GB NVMe, 20 TB traffic; page snapshot showed every plan "not available" | ₹589.66 | **Yes** on capability but **over ₹500** → owner gate. Not selected |
| C4. Oracle Cloud Always Free Ampere A1 (`docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm`) | ₹0: 2 OCPU / 12 GB total, 200 GB block storage, 10 TB/month egress, home region only | ₹0 | Technically yes, but **non-durable free tier**: Oracle may reclaim idle instances when 7-day 95th-percentile CPU, network **and** memory are all under 20 %, and creation can fail with "out of host capacity". Warning recorded; not selected as the sole worker |
| D. Render cron job (`render.com/pricing`, `render.com/docs/cronjobs`) | $0.00016/min (<1 CPU, 512 MB), **minimum $1/month per cron service**, max 12 h per run, overlapping triggers delayed, billed per second; Postgres free 256 MB / paid $6/month | minimum $1 = ₹92.21; with paid Postgres $6 = ₹553.28 | Bounded scheduled execution yes; **not always-on**; durable DB external (free-tier durability unverified). Not selected |

**Selection (§4.3 lowest-cost option that meets durability and recovery).**
Option **C1 on Fly.io**: one `shared-cpu-1x` 512 MB machine ($3.69) with a
1 GiB volume ($0.15) running `python -m lexbrief.worker` on a timer, plus
**Cloudflare R2 free tier** ($0, 10 GB-month, free egress) as the off-disk
destination for the tested backup/restore drill, plus the **GitHub Actions Free
plan** for CI ($0 marginal inside included compute). Expected list cost
**$3.84/month ≈ ₹354.10/month**, leaving **₹145.90/month** of the ₹500 hosting
line (FR-070). Measured live data to size the volume (read-only, 2026-12-17):
`data/lexbrief.db` 47,403,008 bytes, `data/raw` 20 MB, `data/media` 748 KB —
the 1 GiB volume holds today's data with room; if the raw store outgrows it a
10 GiB volume raises the total to $5.19 = ₹478.59, still under ₹500.
Runner-up C2 (DigitalOcean, ₹368.85) is the fallback if Fly.io capacity,
region or the auto-Developer move (usage above $5/month) is unacceptable.

**Honest warnings and limits.** (1) Prices and free allowances are fetched
snapshots, not contracts: this ADR records the source URL and date for each;
re-verify before signup and in each budget report. (2) Cloudflare R2's free
tier is not a durability SLA; the warning stands that free tiers can change or
be withdrawn, so the off-disk copy is a second copy, never the only copy, and
the local off-disk target stays. (3) 512 MiB RAM is adequate only because model inference is remote
(R1 gateway); that the worker fits in 512 MiB is **unverified until measured
on the host**. (4) The Fly.io free plan's automatic move to Developer above
$5 usage is a billing auto-change; the budget is computed at list price, not
at the allowance. (5) Oracle Always Free is non-durable (reclamation rule)
and Hetzner CX23 is ₹589.66 (>₹500, owner gate) — neither is selected.
(6) Nothing is activated today: `offsite.py` uses the local-directory
stand-in (`offsite_status.object_storage` is `false`, note "no cloud bucket"),
`hosting_costs` has no recorded spend, and no cloud account or paid plan was
created. A Cloudflare R2 (S3-compatible) backend for `offsite.py` is not yet
implemented; it is scheduled with activation/R11, and until then the off-disk
target remains a second local directory.

**Consequences.** Activation steps (owner gate #2): owner creates the Fly.io
account and payment method and the Cloudflare account (R2 free bucket) — no
paid upgrade is required by this ADR; engineering then deploys the worker and
the off-disk copy adapter and records the first hosting ledger entries. If the
owner prefers C2 or approves a >₹500 option (C3, Workers Paid on top of the
machine), that needs the §28 owner gate before any plan is created.

**Sources.** Spec §4.3, §16.5, §26 (R2), §27.5, FR-070; ADR-020, ADR-021;
pricing pages listed in the table (retrieved 2026-12-17); FX open.er-api.com
(2026-12-17T00:02:32Z); `docs/operations/CLOUD_DEPLOYMENT_AND_RECOVERY.md`.

## ADR-026 — Website and CMS implementation (R7)

**Status:** Implemented (R7). **Date:** 2026-12-18.

**Context.** ADR-023 deferred the static-generator choice to measured build
feasibility inside R7 and required a CMS that is independent of the generator,
staging deployment and rollback evidence, and an owner gate on any DNS or
mail-record change. Spec §12 requires the full page set, the CMS workflow,
SEO/machine surfaces, newsletter consent (only if enabled) and an approval-gated
deploy with rollback.

**Decision.** Content and workflow live in SQLite schema v15
(`lexbrief/storage/migrations_v15.py`: `site_pages`, `site_page_revisions`,
`site_redirects`, `site_deploys`, `newsletter_subscribers`, `newsletter_events`,
`dns_zone_backups`, `dns_change_requests`; 8 tables, 9 indexes, 0 triggers,
additive and idempotent) and are managed only through `lexbrief/website.py`,
`lexbrief/newsletter.py` and `lexbrief/dns_gate.py`. The public site is built
by the stdlib builder `website.build_site` (semantic HTML from
`render_page_html` plus `sitemap.xml`, `robots.txt`, `feed.xml`,
`manifest.json`) — Astro or an equivalent generator was not installed; the
storage stays neutral so a different generator can replace the builder without
touching the CMS. Deploys are recorded in `site_deploys` with environments
`preview`/`staging`/`production` and statuses `built`/`deployed`/`verified`/
`failed`/`rolled_back`; `publish_release` takes pluggable `publisher` and
`verifier` callables, sends nothing when no publisher is supplied, and treats
the local `site_audit` as the default verifier; production needs an approval
reference from `approve_release`; `rollback_to` accepts a verified target and
republishes its stored build directory. The Phase 6 Cloudflare Pages Direct
Upload adapter stays the candidate live publisher behind the owner gate (ADR-023).
The newsletter stores only a token hash, requires double opt-in and has no mail
provider (`newsletter.DELIVERY_NOTE`). DNS is gated, not automated: a change
request starts `blocked_no_backup`, needs a same-zone zone export
(`dns_zone_backups`) and an owner approval reference before `record_applied`
(each mail record type MX/SPF/DKIM/DMARC is flagged); no code writes DNS.

**Consequences.** R7 exit evidence: `lexbrief/website_eval.py` evaluation
`website_cms` passed (7/7 metrics 1.0, 7 scenarios / 50 checks, `model_calls=0`,
`network_calls=0`; `docs/evidence/r7/website_eval.json`); live DB verified
read-only at v15 (`docs/evidence/r7/live_db_v15_migration.json`); 44 R7 tests
pass; release gate 9/9 checks, 3,460 passed, 1 allow-listed skip, 0 failed
(`docs/evidence/r7/gate/release_gate_evidence.json`). Before any live use the
owner must choose and authorise a real publisher (Cloudflare Pages account and
token) and a mail provider; no public launch, DNS, domain or branding change
happens without explicit owner approval (§12.6). No Studio/panel UI exists for
these tables yet; the live v15 tables are empty until first use.

**Sources.** Spec §12, §17.6, FR-044…FR-050; ADR-023, ADR-024; `lexbrief/website.py`,
`lexbrief/newsletter.py`, `lexbrief/dns_gate.py`, `lexbrief/website_eval.py`,
`lexbrief/storage/migrations_v15.py`, `docs/website/WEBSITE_AND_CMS_SPEC.md`.

## ADR-027 — Distribution connector layer (R8)

**Status:** Implemented (R8), mock adapters only. **Date:** 2026-12-18.

**Context.** ADR-024 fixed the connector contract and the single-publisher rule
for R8 (FR-051, FR-053, FR-054, FR-058; spec §11, §18). R0–R7 left FR-051 and
FR-058 partial and FR-054 a gap: no connector configuration store, no
single-publisher conflict rejection, no rate-limit hold or revocation handling
in the Studio dispatcher, and no adapters for Facebook Page, LinkedIn personal,
X or Threads. There is no authorised live account and no paid API budget, so
everything built here must be mocked, offline and owner-gated before any real
call.

**Decision.** Add schema v16 (`lexbrief/storage/migrations_v16.py`):
`channel_connectors` (channel, account identity, provider, API version,
permission scopes JSON, connected status, credential reference into the DPAPI
`secret_refs` vault — never a raw secret, cost model, fallback mode, publisher
enablement, live-verified flag, timestamps) and `connector_health_checks`
(append-only probe history, cascade on connector delete), with a **partial
unique index** `idx_channel_connectors_active ON channel_connectors (channel)
WHERE publisher_enabled = 1` so the single-publisher rule holds in the database
itself, plus `UNIQUE(channel, provider)` and CHECK-constrained enums. The
connector layer (`lexbrief/connectors.py`) owns the official-only
`PROVIDER_CATALOG` for all seven channels (api_version `unrecorded` where not
verified; retrieval date recorded), refuses unknown providers and any scope not
in the channel's official list (`scope_not_official`), requires an owner actor
for publisher changes/revocation/reconnect/live verification, and records an
audit action for each change. `ChannelMockAdapter(channel)` implements the full
§18 contract for every channel with zero network calls; unsupported methods
answer `unsupported`, metered X pricing is reported as `amount None` and any
non-zero cost is refused (`paid_capability_blocked`). `dispatch_gate(conn,
channel)` is consulted by `lexbrief.studio.publishing.dispatch_publication`
before any send when the channel has connector rows (channels without rows and
the test-only `mock` platform keep the legacy path unchanged): a rate-limit
hold blocks sending and moves a scheduled publication to the retry-after
instant; an adapter 401 (`token_revoked`) fails the publication, revokes the
connector and leaves publisher enablement for the owner to reconnect. The R0
Instagram/YouTube/website adapters in `lexbrief/distribute/` are preserved
untouched. `lexbrief/connector_eval.py` is the deterministic exit gate.

**Consequences.** Measured R8 exit evidence: `connector_eval.run_evaluation()`
evaluation `distribution_connectors` passed — 7/7 metrics 1.0, 7 scenarios /
28 checks, corpus `channel_connectors` 5, `connector_health_checks` 14,
`social_accounts` 4, `publication_records` 9, `audit_logs` 203,
`model_calls=0`, `network_calls=0`, DB quick check ok
(`docs/evidence/r8/distribution_eval.json`). Honest limits: every connector is
a mock adapter; no OAuth app, credential or live API call exists, and an
authorised live test runs only after explicit owner approval
(`connectors.record_live_verification` requires owner approval reference;
`docs/operations/OWNER_ACTIONS.md`). No Studio/panel UI exists for the
connector tables yet; the live v16 tables are empty until first use.

**Sources.** Spec §11, §18, §23.7, FR-051, FR-053, FR-054, FR-058; ADR-008,
ADR-024; `lexbrief/connectors.py`, `lexbrief/connector_eval.py`,
`lexbrief/storage/migrations_v16.py`, `lexbrief/studio/publishing.py`;
`docs/publishing/CONNECTOR_AND_PUBLICATION_SPEC.md`.

## ADR-028 — Analytics and ML stage 0–2 on append-only events and versioned models (R9)

**Status:** Implemented (R9), offline and deterministic. **Date:** 2026-12-18.

**Context.** R0 fixed the analytics and ML specification (`docs/analytics/ANALYTICS_AND_ML_SPEC.md`, spec §14, §23.9, FR-059…FR-067): four-level metric hierarchy, explicit unavailable state, within-cohort comparison, traceable reports, chronological ML splits with leakage checks, predictions carrying confidence/sample size/version, separate AI-visibility event kinds and no universal AI visibility score. The Phase 7 store (`analytics/store.py`) held only flat `analytics_observations`; there was no topic-to-publication event model, no cohort baseline, no ML training/evaluation store, no AI-visibility separation and no audit of metric definitions. The host is an 8 GB Windows laptop with no paid budget, so every part must run offline on stdlib Python and SQLite.

**Decision.** Add schema v17 (`lexbrief/storage/migrations_v17.py`): eight additive tables — `analytics_events` (append-only via `trg_analytics_events_no_update` / `trg_analytics_events_no_delete`), `content_features` (`UNIQUE(content_id, content_version)`), `metric_definitions` (`UNIQUE(name, version)`), `analytics_recommendations`, `ml_models`, `ml_evaluations`, `ml_predictions`, `ai_visibility_events` — with seven indexes and two triggers; no `ALTER`, no existing row touched. Build the R9 layer on it:

- `lexbrief/analytics/events.py` — 31 CHECK-constrained event types, 8 workflow stages, ISO-offset timestamp requirement, per-type content/channel/detail requirements, forbidden personal-data keys, deterministic ids (`aev…`) so replays are `duplicate_event`; `event_completeness` (funnel, drop-offs, missing fields), `cost_for_content` (reconciles `budget_ledger` and `agent_runs`; `None` + `no_ledger_row_for_content` when unmeasured), `record_cost_event` (refuses negative cost).
- `lexbrief/analytics/visibility.py` — five separate kinds (`crawler_request`, `verified_crawler_identity`, `synthetic_citation_test`, `ai_referral_visit`, `conversion_repeat`) with per-kind validation; crawler requests can never be conversions; `visibility_summary` exposes `combined_score: None` with a reason and `dashboard_labels()`/`audit_separation()` keep the kinds distinct (no universal AI visibility score).
- `lexbrief/analytics/cohorts.py` — versioned metric definitions (ten §14.5 defaults, `definition_audit`), cohort baselines within channel/format only (`MIN_COHORT_N = 5`; below it `available: False`, `insufficient_sample`, never zero), mid-rank percentiles, `SHRINK_K = 5.0` small-sample shrinkage, `compare_within_cohort` refusing `incomparable_cohorts`, `score_content` with versioned weights, per-component availability and `None` when reach is missing, owner-only `set_weights`.
- `lexbrief/analytics/ml.py` — stdlib `mean_baseline` and `ridge_regression`; `chronological_split` (60/20/20, a `day` field required, ≥ 5 rows), `split_checks`, `leakage_checks` with an allow-list of pre-publication features and a forbidden-feature list of outcome metrics; `train_model` refuses on leakage, evaluates validation and test against the baseline, stores `chronological` split policy and metrics (MAE, SMAPE, precision/recall, calibration ECE, NDCG@k) in `ml_evaluations`; `activate_model`/`rollback_model` are owner-only; `predict` requires an active model and returns interval, **confidence = n/(n+20)** (halved on > 3σ feature), sample size and model version; deterministic ids; `drift_report`.
- `lexbrief/analytics/review.py` — `weekly_review`/`monthly_review` structured sections (topics, formats, cost, outcomes, funnel, ai_visibility) each with a `{formula, sources, n}` calculation; `render_review`/`write_review`; `generate_recommendations` with three explainable rules, minimum-n withholding, `advisory_only`, deterministic ids; `decide_recommendation` (accepted/dismissed, actor required, single decision).
- `lexbrief/analytics_eval.py` — deterministic offline evaluation `analytics_ml`: 7 metrics at threshold 1.0 across 7 scenarios (97 checks), 0 model calls, 0 network calls.

**Consequences.** FR-059, FR-061, FR-063, FR-064, FR-066 and FR-067 move to Implemented and FR-062 gains traceable R9 cost rows; the full release gate passes (9/9, 3,506 passed, 1 allow-listed skip, exit 0) and the evaluation passes with `failed_metrics=[]` (`docs/evidence/r9/analytics_ml_eval.json`). The live DB migrated automatically to v17 at 2026-12-18T11:32:14+00:00 (additive only; nearest prior backup `data/backups/lexbrief-20261218T095252535158Z.db`, schema v16, quick_check ok; verified read-only in `docs/evidence/r9/live_db_v17_migration.json`, all eight tables 0 rows). Honest limits: the evaluation is synthetic and offline (`model_calls=0`, `network_calls=0`); no live crawler-log or AI-referral ingestion, no live Search Console pull in R9; models are stdlib baseline/ridge only and stages 3–4 are not implemented; no Studio/panel UI for the v17 tables; live v17 tables remain empty until first use.

**Sources.** Spec §14, §17.7, §23.9, §26 R9, FR-059…FR-067; ADR-008; `lexbrief/analytics/events.py`, `visibility.py`, `cohorts.py`, `ml.py`, `review.py`, `lexbrief/analytics_eval.py`, `lexbrief/storage/migrations_v17.py`; `docs/analytics/ANALYTICS_AND_ML_SPEC.md`; `docs/evidence/r9/analytics_ml_eval.json`, `docs/evidence/r9/live_db_v17_migration.json`, `docs/evidence/r9/gate/release_gate_evidence.json`.

## ADR-029 — Native PySide6 desktop control centre over a headless controller layer (R10)

**Status:** Implemented (R10), local single-owner client. **Date:** 2026-12-18.

**Context.** Spec §4.5 requires PySide6 / Qt Widgets for the Windows desktop control centre (no Electron, no embedded browser/WebEngine), §19.1 fixes 17 top-level destinations with exact titles, §19.2 lists the 14 areas the control room must show, and §19.3 requires list/detail/action states, search, filters, sorting, loading/empty/warning/error states, confirmation plus audit for destructive actions, shared application services (no reimplemented business rules, desktop and CLI/API use the same services), and routine UI actions that never wait synchronously for long AI jobs. FR-008 requires failed, blocked, partial and stale tasks to be visible in the control room; the R10 exit gate is "owner can supervise routine tasks without terminal use".

**Decision.** Split the desktop into a **headless controller** and a **thin Qt view**:

- `lexbrief/desktop/controllers.py` (no Qt import, no SQL of its own) — `DESTINATIONS` (17 dicts, spec order), `CONTROL_ROOM_SECTIONS` (14), `ACTION_SPECS` (8), `DesktopController(conn, settings, actor="owner", clock=None)` with `destinations()`, `destination(id)` (unknown → `KeyError`; service failures never raise — each of the 14 control-room sections and every workspace section is built under its own guard and becomes an `error` section carrying the exception text), `audit_tail(limit)`, `perform_action(action_id, payload, reason="")`, and the pure helpers `filter_items`, `apply_view`, `loading_view`. View models are JSON-shaped dicts with `state` in `ok/warning/empty/error/loading` (`STATE_LABELS`). Reads issue SELECTs only.
- `lexbrief/desktop/app.py` (PySide6 Qt Widgets only) — `WorkspacePage` (title, state badge, banner, search box, filter combos, sort/order combos, refresh, scrollable section boxes with tables, detail pane with item actions), `MainWindow` (left navigation of the 17 destinations, `QStackedWidget`, one page per visited destination cached in memory, File → Refresh F5/Quit, status bar), `confirm_action()` (`QMessageBox.question`, default No; destructive text states the audit trail), and `main()` with `--workspace`, `--check`, `--sync`. Module-level imports are `lexbrief.desktop.controllers` and PySide6 only; `Settings.from_env()`/`repo.connect()` are imported inside `main()`. Controller calls are submitted to a single-thread `QThreadPool` (`_CallTask`) so loading a workspace never blocks the GUI thread; a loading view is shown immediately. Every control is built from `ACTION_SPECS`; no button exists without a dispatch branch.
- **Actions reuse the owning services**: `publishing.pause_control`/`resume_control` (master and per channel), `JobStore.cancel`, `watchlists.acknowledge_alert`, `publishing.cancel_publication`, `schedules.set_enabled`. On success `perform_action` appends one audit row `desktop.<action_id>` with `source="desktop"` through `studio.audit.record`; refusals and unknown actions write no audit row. Destructive actions (`emergency.pause`, `channel.pause`, `job.cancel`, `publication.cancel`) and any action with `requires_confirm` are confirmed in the UI before dispatch.
- Dependency: `PySide6-Essentials==6.12.1` (+ `shiboken6==6.12.1`) pinned in `requirements.txt`; no schema change (live DB stays at v17).
- `lexbrief/desktop_eval.py` — deterministic offline evaluation `desktop_control_centre` (offscreen Qt, temp data roots, `model_calls=0`, `network_calls=0`, `live_database_opened=false`) with 6 categories / 86 checks (navigation, control_room, actions, view, architecture, ui), thresholds 1.0.

**Consequences.** FR-008 moves from Partial to Implemented; FR-075 gains the native health destination and control-room spend/health sections; counts at R10: Implemented 63 · Partial 11 · Gap 0 · By absence 1 — total 75. Measured R10 evidence: `tests/test_r10_desktop.py` 25 tests passed in 17.65 s (offscreen; `docs/evidence/r10/r10_targeted_tests.log`); regression subset `test_r2_observability.py` + `test_secret_scan.py` 19 passed in 13.83 s (`docs/evidence/r10/regression_r10_subset.log`); evaluation 86/86 checks, 6/6 metrics 1.0 (`docs/evidence/r10/desktop_eval.json`); live DB read-only check 17 destinations, 0 error sections, 0 writes, `quick_check` ok, schema v17 (`docs/evidence/r10/live_db_readonly_control_room.json`); full release gate passed (9/9 checks, 3,532 collected, 3,531 passed, 1 allow-listed skip, 0 failed, exit 0, 1,694.35 s; `docs/evidence/r10/gate/release_gate_evidence.json`, recorded in the R10 entry of `docs/implementation/IMPLEMENTATION_LOG.md`). Honest limits: GUI tests run under `QT_QPA_PLATFORM=offscreen` and no interactive session on the physical desktop was recorded; the desktop's own mutations are the 8 actions (editing workflows stay in the Flask Studio/CLI); no background polling (refresh on open and F5); cached views are in-memory for the session only; no multi-user auth or remote transport; no Qt WebEngine, Electron, network call or model inference.

**Sources.** Spec §4.5, §19.1–19.3, §20.2, §26 R10, FR-008, FR-075; ADR-008; `lexbrief/desktop/controllers.py`, `lexbrief/desktop/app.py`, `lexbrief/desktop/__main__.py`, `lexbrief/desktop_eval.py`, `tests/test_r10_desktop.py`; `docs/desktop/DESKTOP_CONTROL_CENTRE_SPEC.md`; `docs/evidence/r10/desktop_eval.json`, `docs/evidence/r10/live_db_readonly_control_room.json`, `docs/evidence/r10/gate/release_gate_evidence.json`.

## ADR-030 — Production hardening as a read-only report layer with an owner-only sign-off (R11)

**Status:** Implemented (R11), offline and read-only. **Date:** 2026-12-18.

**Context.** Spec §26 R11 requires "Security, observability, restore drills, SLO and release runbooks" with the exit gate "End-to-end and failure tests pass; release checklist signed." §20.3 forbids promising 99.99 % uptime on a ₹500 hosting allocation or free-tier services and requires an achievable SLO after current provider limits are verified. §25.2–§25.5 name the test layers, the two mandatory end-to-end scenarios (A 15 stages, B 14 stages) and 20 mandatory failure tests. §27.5 makes the sign-off an owner decision. `observability.health_snapshot` (R2) already reports queue, provider, sources, connectors, cost and security with immediate alerts, and its contract is pinned by 14 tests and panel/desktop consumers; adding time-based objectives and a release gate to it would put release-blocking policy inside a live health read.

**Decision.** Add `lexbrief/hardening.py` as a separate **read-only, offline, stdlib-only** report layer. It opens the database only through a `mode=ro` URI, writes nothing to the database, never reads or returns a secret value, and makes no network or model call (`model_calls: 0`, `network_calls: 0` in every payload). No schema migration; the database stays at v17.

- **SLOs (§20.3).** `evaluate_slos(conn, settings, now=None)` judges eight objectives from stored state (`hardening.SLO_SPECS`): `backup_freshness` (≤26 h met, ≤48 h at_risk, no backup breached), `restore_drill` (no record unmeasured, failed breached, ≤35 d met, ≤42 d at_risk), `queue_backlog` (oldest open job ≤24 h met, ≤48 h at_risk, a stalled lease raises met to at_risk), `schedule_overdue` (0 due met, 1–2 at_risk, ≥3 breached, none unmeasured), `source_freshness` (fresh share ≥0.8 met, ≥0.6 at_risk, none recorded unmeasured), `ai_budget` (`ALLOW` met, `WARN` ₹640 at_risk, `REFUSE` ₹800 breached), `hosting_budget` (recorded within ₹500 met, over breached, unrecorded unmeasured), `offsite_copy` (no target unmeasured, failed breached, ≤7 d met, ≤14 d at_risk). States are `met / at_risk / breached / unmeasured`; overall is breached if any breached, else at_risk, else met, else unmeasured. "Missing is not zero" — an unmeasured objective never reports met. Facts come from one `observability.health_snapshot` call plus `backup.last_backup`, `restore.last_drill` and `offsite.offsite_status`; a snapshot failure is reported under `snapshot_errors`, not raised.
- **Security posture (§21).** `security_posture(conn, settings)` runs 12 named checks — `policy_flags_locked`, `publish_controls`, `secrets`, `panel_auth`, `audit_chain`, `single_tenant`, `connectors_live_verified`, `offsite_backup`, `backup_and_drill`, `db_integrity`, `schema_version`, `deploy_mode` — each `ok / warning / fail`; a reader exception becomes `fail` ("check could not run: …"). Overall is `fail` if any fails, else `warning` if any warns, else `ok`. Reports carry `secret_values_included: false`.
- **Traceability (§25.3–§25.5).** `FAILURE_TEST_MAP` maps all 20 failure items to real test node ids and `E2E_SCENARIO_MAP` maps every stage of scenario A (15) and B (14); `failure_traceability()` / `e2e_traceability()` verify the file exists and the test function is defined in it. A renamed or removed test turns the checklist item `fail` — the mapping cannot rot silently.
- **Release checklist (§26 R11, §25.6).** `release_checklist()` builds 9 items: `full_suite_gate`, `secret_scan_in_critical`, `hardening_evaluation`, `restore_drill_proof`, `failure_traceability`, `end_to_end_traceability`, `slo_state`, `security_posture`, `owner_signoff`. Evidence is read from `docs/evidence/r11/` (`release_gate_evidence.json`, `hardening_eval.json`, `restore_drill.json`) or `--evidence-dir`. `engineering_ready` is true only when all eight engineering items pass; a missing evidence file is `unmeasured` and fails readiness. `checklist_digest` is the sha256 of the canonical JSON of `[{id, state}]` for the eight engineering items only.
- **Owner sign-off — never fabricated.** The owner records it with `python -m lexbrief.hardening signoff --signer … --statement … --i-am-the-owner`; without `--i-am-the-owner` the CLI refuses (exit 2) before opening the database; while `engineering_ready` is false it refuses (exit 1) listing open items. The record is a JSON file `admin_root/release_signoff.json` (`schema: lexbrief-release-signoff-v1`) holding `signer`, `statement`, `signed_at`, `checklist_digest` — chosen over a DB table to avoid a schema migration and to keep the acceptance artefact beside the owner's admin files. Any change that flips an engineering item's state changes the digest; the owner item then reports `fail` ("digest mismatch") until the owner signs again. Engineering never writes a sign-off against live settings.
- **CLI.** `python -m lexbrief.hardening slo|posture|checklist|status|signoff` with `--json`, `--out`, `--evidence-dir`, `--now`; exit 1 on a breached SLO, a failing posture check or a not-ready checklist (and status when any of those), 2 on a refused sign-off.
- **Evaluation.** `lexbrief/hardening_eval.py` — deterministic, offline, temp roots: 5 metrics at threshold 1.0 (`slo_accuracy`, `security_posture_accuracy`, `release_checklist_accuracy`, `traceability_accuracy`, `offline_hygiene_accuracy`) across 5 scenarios / 39 checks (slo 12, posture 9, checklist 12, traceability 4, offline 2), `model_calls=0`, `network_calls=0`.
- **Gate.** `scripts/release_gate.py` `CRITICAL_GLOBS` adds `tests/test_r11_*.py`, so `tests/test_r11_hardening.py` cannot be skipped or fail silently in the release gate.
- **Documentation.** `docs/operations/SLO_AND_ALERTING.md` (objectives, thresholds, alert surfaces, response by state, explicit non-promise of 99.9 %/99.99 %), `docs/operations/RELEASE_RUNBOOK.md` (procedure, evidence layout, sign-off rules, restore-drill cadence, rollback, stop conditions), `docs/security/THREAT_MODEL_AND_CONTROLS.md` (R11 status, 12 posture checks, corrected prompt-injection test reference, single-tenant closure, media sandbox note), `docs/operations/OWNER_ACTIONS.md` gate #13.

**Consequences.** FR-074 and FR-075 gain hardening evidence and stay Implemented; counts stay Implemented 63 · Partial 11 · Gap 0 · By absence 1. Measured R11 evidence so far: `tests/test_r11_hardening.py` 25 passed and `tests/test_secret_scan.py` 5 passed (30 passed together; `docs/evidence/r11/r11_targeted_tests.log`); `hardening_eval.py` passed with 5/5 metrics 1.0000, 39 checks, 0 model calls, 0 network calls (`docs/evidence/r11/hardening_eval.json`); restore-drill, live read-only SLO/posture reports and the full release gate are recorded in `docs/evidence/r11/` and the R11 entry of `docs/implementation/IMPLEMENTATION_LOG.md`. The read-only connection sets `row_factory = sqlite3.Row` like the application connection so a real `publish_controls` row does not break mapping-access readers; `tests/test_r11_hardening.py::test_cli_posture_sees_publish_controls_rows_on_a_readonly_connection` pins that. On the live database the posture report is `warning` (10 ok, 2 warning — `connectors_live_verified`, `offsite_backup` — 0 fail) and the SLO report is `breached` because `queue_backlog` finds an oldest open job 165.60 h old (49 deferred `model.extraction` jobs parked for low free RAM since 2026-12-11 plus 1 queued); the checklist therefore reports `slo_state` `fail` and `engineering_ready: false` until the owner clears or drains that queue (owner gate #14). Full release gate: `result: pass`, 9/9 checks, 3,557 collected, 3,556 passed, 1 allow-listed skip, 0 failed, exit 0, 1,881.04 s, 73 gate-critical files (`docs/evidence/r11/gate/release_gate_evidence.json`); repo secret scan clean (364 files). Honest limits: SLOs are local-file/SQLite measurements with no external heartbeat or paging; `offsite_copy` and `hosting_budget` stay unmeasured until the owner activates a bucket and records hosting costs (owner gate #2); the release checklist remains `pending_owner` (`signed: false`) until the owner signs; the evaluation is synthetic and offline.

**Sources.** Spec §20.1, §20.3, §20.5, §21, §25.2–§25.6, §26 R11, §27.3–§27.5, FR-074, FR-075; `lexbrief/hardening.py`, `lexbrief/hardening_eval.py`, `tests/test_r11_hardening.py`, `scripts/release_gate.py`; `docs/operations/SLO_AND_ALERTING.md`, `docs/operations/RELEASE_RUNBOOK.md`, `docs/security/THREAT_MODEL_AND_CONTROLS.md`; `docs/evidence/r11/`.

---

## ADR-031 - Agent_J on GitHub is the publishing target; C:\LexBrief stays the working tree

**Status:** Accepted by the owner. **Date:** 2026-12-27.

**Context.** OD-01 asked which tree is authoritative because the manifest names
`https://github.com/mohithlingosme/Agent_J` while the product lives in
`C:\LexBrief`. Measured on 2026-12-27: Agent_j workspace has 49 `lexbrief/`
modules, 20 test files and a 6-table database last written 2026-11-06;
`C:\LexBrief` has 214 modules, 159 test files and a 115-table
database last written the same day. Set difference measured as `ONLY_IN_AGENT_J 0`,
`ONLY_IN_C_LEXBRIEF 165` - a strict subset. ADR-001 had already called the workspace
copy stale; this audit re-measured and confirmed it. `C:\LexBrief` had no remote.

**Decision.** All implementation continues in `C:\LexBrief`, which remains the
codebase of record and the only tree holding the live data root. `Agent_J` is the
publishing target: it receives source, tests and documentation from `C:\LexBrief`
in reviewed commits, and never receives `data/`, databases, credentials or the
generated `lexbrief_doc_build/` output. The existing Agent_J commits are kept as the
Phase-0 baseline of record rather than rewritten or force-pushed over.

**Consequences.** Publishing requires adding a remote here, which is a git config
change and therefore owner-gated per commit, not blanket. Because 55 modules and
66 test files are currently untracked, the first publish is blocked until the owner
authorises committing that work. The published repository will start claiming the
capability its own Studio phase reports describe, so phase reports become
verifiable against shipped code only after that import.

**Sources.** Measured 2026-12-27 by `docs/reconciliation/_generate_p04.py` and
`docs/reconciliation/REPOSITORY_BASELINE.md`; `git status --porcelain`, `git ls-files`,
read-only `sqlite3` URIs, and the module set diff in
`docs/reconciliation/FILE_AND_MODULE_INVENTORY.csv`.
