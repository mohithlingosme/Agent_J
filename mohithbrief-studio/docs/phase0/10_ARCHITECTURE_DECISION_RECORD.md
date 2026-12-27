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
