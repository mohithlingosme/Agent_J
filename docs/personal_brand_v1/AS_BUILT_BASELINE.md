# LexBrief As-Built Baseline — Personal Brand & PR System V1

Baseline audit performed **2026-12-19, 22:23–22:40 IST (16:53–17:08 UTC)** against the live
installation at `C:\LexBrief`, read-only. This is the Part C deliverable for task **GOV-002**
("Inspect the actual repository and live installation") and supplies the current-state evidence for
**GOV-004** ("Resolve R11 operational blockers").

Two rules were followed throughout:

1. **No mutation.** Every probe used a read-only SQLite URI (`file:...?mode=ro`), `--json --out` to a
   scratch directory outside the repository, and OS queries. No production row, credential,
   publishing setting, schedule, DNS record or external account was changed. `data/lexbrief.db`
   md5 `99a999761e391b05c953371b10d6a017` was recorded at 22:26 IST and re-checked at the end of the
   probe sequence (~22:40 IST) — identical, so the audit wrote nothing. The file hash **did** later change
   to `49a4bc8e1828466478e2e0b75394f5c3` at 22:51 IST: the owner's `LexBrief Journalist` scheduled task
   fired and ran a normal production scrape-and-brief cycle. That drift is attributed and row-counted in
   `BASELINE_TEST_REPORT.md` §5; the snapshot tables below are deliberately left as measured at 22:26
   rather than restated.
2. **No paid inference.** The cloud route was not invoked. `python -m lexbrief.hardening slo`
   reports `model_calls: 0, network_calls: 0` for its own measurements, and no probe in this
   audit called a provider.

Status vocabulary is the one fixed in the goal document (Part B2): *verified working · working with
limitations · partially implemented · broken · configuration-dependent · not implemented · unknown ·
proposed · deferred*. A UI screen, a table, a registered agent or a passing unit test is **not**
evidence of a working workflow.

---

## 1. Host and runtime

| Item | Measured value | How it was measured |
|---|---|---|
| Repository root | `C:\LexBrief` — **outside** the Qoder workspace (`C:\Users\mohit\OneDrive\Desktop\Agent_j`) | `ls` |
| Python | 3.11.9 (matches the documented baseline) | `.venv/Scripts/python.exe -V` |
| Virtual environment | `C:\LexBrief\.venv`, used for every probe | path |
| Installed dependencies | requests 2.32.3, pydantic 2.12.5, beautifulsoup4 4.14.3, lxml 6.0.2, feedparser 6.0.11, Flask 3.1.3, playwright 1.64.1, PySide6-Essentials 6.12.1, pytest 8.4.2 | `pip list` |
| Not installed | Pillow (`PIL` import fails — recorded in the `local-graphics` provider row), FFmpeg, Piper, whisper.cpp | provider probe `lexbrief/providers/checks.py` surfaced through `hardening posture` |
| Physical RAM | 7.88 GB total, **2.47 GB free** at audit time | `Win32_OperatingSystem` |
| Local model | Ollama reachable on `127.0.0.1:11434`, one model `deepseek-r1:latest` (8.2B Q4_K_M, 5.23 GB, family qwen3) | `GET /api/tags`, PID 3844 |
| Application processes | **None.** No `LexBrief.exe`, no Python process of the app, no listener on the panel port. Two Ollama-related/pytest interpreters were started by this audit only | `Get-Process`, `netstat -ano` |
| Configuration file | **No `.env` file exists.** Runtime configuration comes from `LEXBRIEF_*` / `OLLAMA_*` process environment, whose 15 accepted names are documented in `.env.example` | `Test-Path C:\LexBrief\.env` |

Consequence for the programme: the desktop app and the Flask panel were **not running** during this
audit, so every desktop/panel statement below is code-and-data evidence, not live UI verification.
Those statuses are labelled *implemented but unverified*, which is exactly the distinction GOV-002
demands.

## 2. Repository state

| Item | Measured value |
|---|---|
| Branch | `main` |
| HEAD | `6ba7850dbc2b5a599232371ecef7dd84b0b78f37` — "P1-01/P1-02 evidence: baseline tag and the clean-clone run", dated **2026-12-13 23:42 IST** |
| Total commits on `main` | 3 (`4c8f99b` Phase-0 baseline, `f29eb2a` CI + secret scan, `6ba7850` evidence) |
| Working tree | **185 dirty paths**, of which **37 modified** tracked files and **148 untracked** |
| Modified tracked files include | `lexbrief/ai/gateway.py`, `lexbrief/ai/generator.py`, `lexbrief/config.py`, `lexbrief/jobs.py`, `lexbrief/policy.py`, `lexbrief/publishing.py`, `lexbrief/storage/migrations.py`, `lexbrief/storage/schema.py`, `lexbrief/restore.py`, `lexbrief/admin/panel.py`, `requirements.txt`, and 12 test files |
| Untracked include | `docs/agents/`, the whole `docs/evidence/r*` series, `DEEP_RESEARCH_*.md` |

**This is the single largest delivery risk found by the audit.** Six releases of engineering work
(R0–R11, per `docs/implementation/MASTER_ROADMAP.md`) exist only in the working tree. `git stash`,
an accidental `git checkout -- .`, a disk fault or a bad merge would destroy it with nothing to roll
back to, and no commit boundary lets any later change be bisected or reverted. The V1 programme
cannot use "production deployment can be rolled back" (WEB-005 acceptance) or "restore does not
overwrite live data" (OPS-005 acceptance) honestly while the source of the application is
uncommitted. Recommendation is recorded as risk **R-01** in `GAP_AND_RISK_REGISTER.md` and as owner
decision **D-01**; the commit is an owner-authorised action and was **not** performed during this
read-only audit.

Documentation that already exists and remains authoritative (this audit updates rather than replaces
them): `docs/implementation/MASTER_ROADMAP.md`, `docs/implementation/IMPLEMENTATION_LOG.md`,
`docs/implementation/R0_BASELINE_AUDIT.md`, `docs/operations/OWNER_ACTIONS.md`,
`docs/operations/SLO_AND_ALERTING.md`, `docs/operations/RELEASE_RUNBOOK.md`,
`docs/operations/BUDGET_AND_COST_CONTROLS.md`, `docs/architecture/ARCHITECTURE_DECISIONS.md`,
`docs/requirements/FUNCTIONAL_REQUIREMENTS_TRACEABILITY.md` (FR-001…FR-075 — a different requirement
ID space from the 89-task register), the eleven `docs/*_SPEC.md` files, and `docs/RUNBOOK.md`.

## 3. Database

| Item | Measured value | How |
|---|---|---|
| Path | `C:\LexBrief\data\lexbrief.db` | `LEXBRIEF_DB_FILE` default in `lexbrief/config.py:197` |
| Size | 55,812,096 bytes | `ls -l` |
| Journal mode | `wal` | `PRAGMA journal_mode` |
| Integrity | `ok` (`PRAGMA integrity_check`), and the posture check reports `PRAGMA quick_check: ok` | read-only pragma |
| Foreign keys | `PRAGMA foreign_key_check` returned no violation | read-only pragma |
| Schema version | **17** — `meta.schema_version = 17`; `PRAGMA user_version` is unused (0); `schema_migrations` holds 12 rows, versions 6→17 | read query |
| `schema_migrations` timestamps | rows 7–17 applied `2026-12-19T05:05:54–05:05:55Z`, row 6 applied `2026-12-19T02:03:46Z` | read query |
| Tables | **114** live tables (`sqlite_master`), plus 6 FTS5 shadow tables counted separately by the code grep (119 `CREATE TABLE` statements across `lexbrief/`) | read query + grep |

Note the timestamps: the live schema was (re)applied **today**, 2026-12-19, and the row-6 entry
records `previous_version: 17`, i.e. the migration ledger observed a version-17 database before
replaying 6→17. The audit reports this as an unexplained migration-ledger anomaly for OPS/GOV-002
follow-up rather than as a fault; integrity and the schema version itself are consistent.

### 3.1 Row counts — what the installation actually contains

Populated tables (selected):

| Table | Rows | Table | Rows |
|---|---|---|---|
| `articles` | 4,089 | `evidence_claims` | 1,213 |
| `event_sources` | 4,089 | `evidence_links` | 1,366 |
| `events` | 3,656 | `citations` | 202 |
| `jobs` | 66 | `content_versions` | 87 |
| `runs` | 205 | `content_items` | 77 |
| `agent_runs` | 206 | `briefs` | 77 |
| `provider_calls` | 191 | `content_states` | 101 |
| `providers` | 19 | `seo_records` | 36 |
| `model_prices` | 3 | `media_assets` | 15 |
| `publications` | 5 | `publish_controls` | 6 |
| `verification_reports` | 5 | `fetch_state` / `source_health` | **0** |

**Empty tables that the V1 register assumes contain data.** This is the most important as-built
finding, because it converts several "already exists" baseline claims into "exists as a schema and a
service, holds no records":

`brand_profiles` 0 · `brand_pillars` 0 · `brand_templates` 0 · `audience_segments` 0 ·
`source_registry` 0 · `watchlists` 0 · `passages` 0 · `documents` 0 · `document_versions` 0 ·
`retrieval_traces` 0 · `dossiers` 0 · `legal_instruments` 0 · `legal_provisions` 0 · `legal_dates` 0 ·
`legal_alerts` 0 · `legal_briefs` 0 · `judgment_extractions` 0 · `precedent_treatments` 0 ·
`section_diffs` 0 · `editorial_briefs` 0 · `editorial_series` 0 · `editorial_adaptations` 0 ·
`editorial_rules` 0 · `editorial_profiles` 0 · `expert_profiles` 0 · `expert_reports` 0 ·
`qc_runs` 0 · `qc_scores` 0 · `qc_gates` 0 · `qc_policies` 0 · `review_queue` 0 ·
`campaigns` 0 · `campaign_approvals` 0 · `ideas` 0 · `discovered_topics` 0 · `topic_scores` 0 ·
`topic_entities` 0 · `knowledge_entries` 0 · `site_pages` 0 · `site_page_revisions` 0 ·
`site_deploys` 0 · `site_redirects` 0 · `dns_change_requests` 0 · `dns_zone_backups` 0 ·
`publication_records` 0 · `social_accounts` 0 · `channel_connectors` 0 · `connector_health_checks` 0 ·
`video_projects` 0 · `video_scenes` 0 · `analytics_events` 0 · `analytics_observations` 0 ·
`analytics_reports` 0 · `analytics_snapshots` 0 · `analytics_recommendations` 0 ·
`ai_visibility_events` 0 · `ml_models` 0 · `ml_evaluations` 0 · `ml_predictions` 0 ·
`metric_definitions` 0 · `goals` 0 · `goal_measurements` 0 · `experiments` 0 · `profile_proposals` 0 ·
`incidents` families: `incident_cases` 0 · `incident_actions` 0 · `incident_evidence` 0 ·
`budget_ledger` 0 · `hosting_costs` 0 · `secret_refs` 0 · `audit_logs` 0 · `agents` 0 · `workers` 0 ·
`workflow_runs` 0 · `workflow_stages` 0 · `newsletter_subscribers` 0 · `newsletter_events` 0 ·
`content_features` 0 · `media` (fetch_state) 0.

Reading of this evidence, stated carefully:

- The **newsroom ingestion path is the only part of the system with substantial real data** —
  4,089 articles, 3,656 events, 1,213 evidence claims, 202 citations, 77 briefs, 77 content items.
- **`passages` = 0 while `evidence_claims` = 1,213.** Claim↔passage grounding therefore cannot be
  resolving to stored passages today. RES-001/RES-002 must start by building the passage layer on the
  live corpus, not by tuning ranking.
- **`audit_logs` = 0 and `agents` = 0.** The posture check reports `audit_chain: ok` with the detail
  *"audit chain verified over 0 entry(ies)"* — a vacuously true pass. Any acceptance criterion of the
  form "approval records identify the exact version, target and actor" (GOV-006) is currently
  satisfied only by campaign-level tables, and the hash chain has never protected a real event.
- **Everything that the personal-brand half of the register needs is empty.** Brand profile, pillars,
  audiences, source registry, watchlists, legal instruments, editorial series, site pages, social
  accounts, analytics observations, goals, incidents. These are *implemented but unpopulated and
  unexercised*, not working features.

### 3.2 Content state distribution (live)

`content_items` by state: **drafting 68, failed 6, published 3**. Three published items in a
55 MB database whose oldest articles are from 2026-11-05.

## 4. Queue, scheduler and workers

| Item | Measured value | How |
|---|---|---|
| Jobs by status | **deferred 49, error 5, ok 11, queued 1** (66 rows) | read query |
| Jobs by kind | `model.extraction` 44, `instagram` 10, `migration.claim` 7, `model.brief` 2, `model.brief-length-repair` 1, `model.caption` 1, `model.pack-review` 1 | read query |
| Oldest open job | `job_EdiaWWJ_3s3c` (`model.extraction`), created **2026-12-11T19:16:49Z** → **189.74 h** old at 17:01 UTC on 2026-12-19 | `hardening slo` |
| Stalled leases | 0 | `hardening slo` |
| Deferral reason recorded on the jobs | *"only 241.2 MB free, below the 256 MB inference headroom"* and *"ollama is FREE_BUT_QUEUED…"* | `jobs.message` |
| `workers` table | 0 rows — no worker registration observed | read query |
| Windows scheduled tasks | `\LexBrief Journalist` (Next Run Time 2026-12-19 23:22:49, State **Ready**) and `\LexBrief Work Selector` (23:02:09, **Ready**) | `schtasks /query` |
| Application schedule registry | **0 schedules registered** — SLO `schedule_overdue` is `unmeasured`: *"no schedules are registered; nothing is overdue and nothing is proven timely"* | `hardening slo` |
| Last newsroom run | `run-journalist` `2026-12-19T05:52:53Z → 06:43:53Z` — status **partial**, error *"scrape: status=partial with no reason recorded — the stage kept its numbers and lost its message"* | `runs` |
| Run before that | `2026-12-19T01:52:53Z` — status **abandoned**, `abandoned_by: console-guard`, locks released `journalist.lock` on console close | `runs` |
| Stage latency (local model) | `agent_runs` 205/206: extraction **612.5 s**, brief **539.1 s**, `deepseek-r1:latest`, `cost_inr 0.0`, prompt versions `extract-v3` / `brief-v3` | `agent_runs` |

Two blockers are established by live measurement, not by the R11 snapshot:

1. **The queue is still broken and got worse.** GOV-004 was open in the brochure; today's read-only
   measurement shows the oldest open job moved from 165.60 h (2026-12-18T16:52Z) to **189.74 h**
   (2026-12-19T17:01Z) and the backlog is unchanged at 50 open jobs. Nothing is draining it because
   no worker process is running.
2. **The scheduler exists twice, and the application does not know about one of them.** Windows
   Task Scheduler has two ready LexBrief tasks, while `studio/schedules.py` reports zero registered
   schedules. `EVERY` in `lexbrief/studio/schedules.py` supports **`("daily",)` only**, so the
   "durable newsroom schedules" the register relies on for EDT-001/MON-005 cannot express a weekly
   cadence, and `schedule_overdue` can never become measurable. Any V1 automation added before this is
   reconciled amplifies the existing failure — which is precisely why GOV-004 precedes the feature
   programmes.

Throughput reality: at ~540–612 s per stage per item on the local model, with 2.47 GB free RAM and a
256 MB inference floor that is being breached today, a "daily personal-brand intelligence digest"
(MON-005) or a five-pillar monitoring load (MON-001/002) is **not** achievable on the local route
alone. This is the operational case for AI-002/AI-004 — and the reason they remain owner-gated
(provider credentials, FX rate, budget approval).

## 5. AI gateway, providers and cost

`python -m lexbrief.hardening posture` (read-only, 2026-12-19T17:01:12Z) and the `providers` table:

| Provider row | Capability | Cost model | State |
|---|---|---|---|
| `ollama` | model | local | **FREE_AND_AVAILABLE** — last real attempt 2026-12-19T06:43:52Z, `ok — brief — ok` |
| `local-graphics` | image | local | **FREE_AND_AVAILABLE** — Chromium headless shell found under the Playwright cache; Pillow absent |
| `local-analytics` | analytics | local | **FREE_AND_AVAILABLE** — row counts from this database |
| `anthropic-cloud` / `openai-cloud` / `google-cloud` | cloud_model | paid | **unchecked** — no credential, setup hint names the DPAPI secret + `LEXBRIEF_MODEL_PROVIDER` / `LEXBRIEF_CLOUD_MODEL` / `LEXBRIEF_CLOUD_CREDENTIAL` / `LEXBRIEF_FX_INR_PER_USD` chain |
| `instagram-graph` | publish | free_account | **MANUAL_BROWSER_REQUIRED** — needs professional account, Advanced Access, and publicly reachable media URL (i.e. after website deploy) |
| `linkedin` | publish | none | **UNSUPPORTED_OR_PAID** — Community Management API review requires a registered legal entity; output stays a ready-to-post package |
| `youtube-upload` | publish | free_account | **TEMPORARILY_UNAVAILABLE** — `LEXBRIEF_YT_CREDENTIALS` unset |
| `website-deploy` | publish | free | **TEMPORARILY_UNAVAILABLE** — `LEXBRIEF_DEPLOY_MODE` unset; posture reports **`deploy_mode none`** |
| `newsletter` (beehiiv) | publish | unverified | **UNSUPPORTED_OR_PAID** — free-tier API access unverified, so no code is written against it |
| `search-console` | analytics | free_account | **TEMPORARILY_UNAVAILABLE** — `LEXBRIEF_GSC_CREDENTIALS` unset |
| `ffmpeg`, `piper`, `whisper-cpp` | video/tts/asr | local | **TEMPORARILY_UNAVAILABLE** — executables not on PATH; install is an owner approval |
| `hf-flux-schnell`, `hf-ltx-2-3` | image/video | free_account | **TEMPORARILY_UNAVAILABLE** — `HF_TOKEN` unset |
| `local-video-model` | video | none | **UNSUPPORTED_OR_PAID** — needs 8.19 GB VRAM on an iGPU-sharing-8 GB laptop |
| `perchance` | image | free | **MANUAL_BROWSER_REQUIRED** — six automated attempts all stopped at a human check |

Cost and budget controls that were verified live:

- `model_prices` holds exactly **3** rows — `anthropic/claude-haiku-5.5` ($0.10/$0.50 per M),
  `openai/gpt-6-luna` ($0.10/$0.50), `google/gemini-3.5-flash-lite` ($0.30/$2.50), each with
  `source_url` and `retrieved_on 2026-12-15`.
- `budget_ledger` has **0 rows**; SLO `ai_budget` measures **INR 0.0 spent in 2026-12**,
  state `allow`, warn 640.0, stop 800.0.
- Posture `policy_flags_locked`: **11 spending flags false, `flags_editable=False`,
  `AI_BUDGET_INR=1000.0`** — the register's ₹1,000 / ₹640 / ₹800 / ₹200 envelope is intact and is
  not agent-editable today.
- `provider_calls` has 191 rows (local usage accounting exists).
- `hosting_costs` 0 rows → SLO `hosting_budget` is **unmeasured** ("unrecorded is not free").

These provider rows are genuinely useful as-built evidence: they already record *why* each route is
not live, which is what SOC-003/004/005/006/007, WEB-005, AN-002 and AI-001 need. The V1 work is to
convert owner-gated unavailability into either verified live status or an explicitly manual,
labelled workflow — not to pretend a connector exists.

## 6. Security, privacy and operations controls

Fresh `posture` measurement (2026-12-19T17:01:12Z): **10 ok, 2 warning, 0 fail**, state
`warning`, `secret_values_included: false`, `model_calls: 0`, `network_calls: 0`.

| Check | State | Detail (measured) |
|---|---|---|
| `panel_auth` | ok | `admin Mohith configured; TOTP on` |
| `secrets` | ok | `local backend; 0 registered, 0 active, 0 unresolved` |
| `audit_chain` | ok | `audit chain verified over 0 entry(ies)` — **vacuous, no real events yet** |
| `db_integrity` | ok | `PRAGMA quick_check: ok` |
| `schema_version` | ok | `schema_version 17` |
| `policy_flags_locked` | ok | 11 spending flags false, `flags_editable=False`, `AI_BUDGET_INR=1000.0` |
| `publish_controls` | ok | master pause **off**; held platforms: **website**; `automatic=0` on every row |
| `single_tenant` | ok | 114 tables, none tenant-scoped |
| `deploy_mode` | ok | `deploy_mode none` |
| `backup_and_drill` | ok | newest backup + last drill ok (2026-12-12T13:12:25Z) |
| `connectors_live_verified` | **warning** | *no channel connector is live-verified; publishing stays manual/ready-package* |
| `offsite_backup` | **warning** | *no off-disk copy target is configured* |

Additional live facts from direct inspection:

- `python -m lexbrief.admin_cli status`: TOTP **enabled**, account not locked, panel binds
  **`127.0.0.1:8790`**, credentials at `data/admin/admin.json`, file access **owner-only**, directory
  **owner-only**, but **parent `C:\LexBrief\data` is "inherited from its directory"** — it accepts
  writes from other accounts and holds the database and the backups. The tool itself names the fix:
  `scripts\admin.cmd protect --parent`. This is a real, actionable OPS-001 finding that the brochure
  does not carry.
- `admin.json` is **plaintext JSON** (288 bytes, first bytes `{\r\n "admin_id": "Mohith"`), written
  through `lexbrief/privatefile.py` so its NTFS ACL is tightened to the current user. It contains
  `password_hash` (PBKDF2-SHA256) and `totp_secret` in the clear. That is a deliberate design
  (documented at `lexbrief/admin/auth.py:4-7`) rather than a leak, but OPS-001's "credentials remain
  in the vault" claim needs the distinction stated: **panel secrets live in an ACL-protected file,
  provider secrets live in the DPAPI vault** (`secret_refs` 0 rows → no provider secret is registered
  at all today).
- `data/admin/totp_seen.json` last modified 2026-12-19 → the TOTP replay guard is in use.
- Logs present and fresh: `data/logs/{journalist,ai,notifications,social,pipeline,evaluation}.log`
  plus per-subsystem directories, last written 2026-12-19 12:13.
- `data/logs/actions.jsonl` (4,788 bytes) is the desktop action log; `audit_logs` in the database is
  still empty.

## 7. Operational evidence state (R11 carried forward)

`python -m lexbrief.hardening checklist --evidence-dir docs/evidence/r11` re-run read-only at
2026-12-19T17:01:15Z: **`engineering_ready: false`, `ready_for_owner_signoff: false`,
`signed: false`**, 7 pass / 1 fail / 1 pending_owner, `checklist_digest`
`bfe7c6bcd58d18e8061f9cffd13c4af6658460555206f7c3a3edbd3e6a4aa311` — identical to the stored R11
digest, so the gate inputs have not changed since 2026-12-18.

| SLO | 2026-12-18T16:52Z (stored) | **2026-12-19T17:01Z (this audit)** |
|---|---|---|
| `queue_backlog` | breached — oldest open job 165.60 h, 50 open | **breached — 189.74 h, 50 open** |
| `backup_freshness` | met — newest backup 7.00 h | **at_risk — 31.14 h** (threshold met ≤26 h) |
| `restore_drill` | met — 6.15 days | met — 7.16 days (drill of 2026-12-12, `schema_version: 5` recorded) |
| `ai_budget` | met — INR 0.0 allow | met — INR 0.0 allow |
| `schedule_overdue` | unmeasured — 0 schedules | unmeasured — 0 schedules |
| `source_freshness` | unmeasured — 0 recorded | unmeasured — 0 recorded |
| `hosting_budget` | unmeasured | unmeasured |
| `offsite_copy` | unmeasured — no target | unmeasured — no target |

**Overall SLO state: breached** (met 2, at_risk 1, breached 1, unmeasured 4 — one objective worse,
one newly degraded, since the R11 snapshot). GOV-004 remains open, and the register's own rule —
*"do not clear a warning by editing evidence files or hard-coding a passing state"* — is why this
audit records the regression instead of re-running the drill to make the table look current.

Restore capability: 20+ `lexbrief-*.db` snapshots exist under `data/backups/` (37 MB → 53 MB over
December), `last_backup.txt` 2026-12-18, `last_drill.txt` 2026-12-12. The R11 drill record
(`docs/evidence/r11/restore_drill.json`) shows a temp-root rehearsal with matching sha256, integrity
ok, schema v17, zero deltas and `live_database_written: false`. That is genuine restore evidence —
for the *database*, which is the only data class the drill covers. Backups of the raw source archive,
exports, media and site source (OPS-005) are not covered by it and `offsite_copy` is unconfigured.

## 8. Artefacts on disk — demo versus live

| Area | Observed artefact | Reading |
|---|---|---|
| Website export | `data/exports/briefs/` — 3 exported brief Markdown files (2026-11-07 ×2, 2026-12-15), plus `index.md`, dated `index-YYYY-MM-DD.md`, `feed.xml`, `sitemap.xml` | The static exporter **has** produced real output; but `site_pages`/`site_deploys` are empty and `deploy_mode` is `none`, so nothing was published |
| Demo material | `data/exports/examples/` (3 briefs, all 2026-11-07), `data/exports/verify-multisource/` (1 brief) | Explicitly sample/verification output — must be labelled, not counted as production content |
| Social packs | `data/social/instagram/brf_*` (3 items), `data/social/linkedin/brf_8a839aa975d4`, `data/social/youtube/2026-W45` | Ready-to-post packages exist on disk for 3 briefs; `publication_records` is 0 rows, so no pack has been reconciled to a platform |
| Media | `data/media/itm_4b3ed9dce94d/` and `itm_e4ea8d0473a4/`, 6 PNGs each (12 files, `media_assets` 15 rows) | Local graphics rendering produced real images |
| Reports | `data/reports/{journalist,scraper,maintenance,creative,video,evaluation}/`, `chart-demo.png` | `chart-demo.png` and `creative-itm_*.md` are demo-labelled output |
| Website target | `mohithbrief.in` measured 2026-12-13 in `docs/PERSONAL_BRAND_PLATFORM_PLAN.md`: resolves to `66.116.209.249`, homepage returns the host's placeholder error page, HTTPS cert is `CN=*.bigrock.com` (name mismatch), `robots.txt` = `Disallow: /`, `sitemap.xml` returns the error page, no CMS detectable | The domain is **parked**. WEB-001…WEB-007 start from nothing public, not from an existing site to migrate |
| Benchmarks | `docs/benchmarks/bench_Latitude_*.json`, `boot_Latitude_*.json` (2026-12-12) | Hardware/model latency evidence on record |
| Evidence series | `docs/evidence/r0 … r11`, each with gate logs, eval JSONs and read-only SLO/posture captures | Per-release evidence discipline already exists and is the pattern V1 acceptance should reuse |

## 9. Conflicts between the documents and the live installation

GOV-002 requires that these be stated rather than smoothed over:

1. **"13 registered sources" (register) vs 18 in code.** `docs/implementation/MASTER_ROADMAP.md`
   R3 entry records `source_registry.py` as an **18-source catalog** with 13 `rights_status =
   "unreviewed"` and 5 `manual_only`; and the **live `source_registry` table has 0 rows** — the
   catalogue has never been synced into the installation this audit inspected. MON-001's baseline is
   therefore "a code catalogue that is not in the database", not "13 configured sources".
2. **"The captured posture had TOTP off" (register GOV-006/OPS-001 baseline) vs `TOTP enabled`**
   measured today by both `admin_cli status` and posture `panel_auth`. OPS-001 should be re-scoped
   from "enable and test TOTP" to "prove TOTP login end-to-end, document recovery codes, and close
   the `data/` ACL inheritance gap".
3. **"Schema v17" is confirmed**, but the migration ledger's row 6 records `previous_version: 17`
   with all rows applied on 2026-12-19 — the live DB was rebuilt/replayed recently. Any assumption
   that the current data is the same data the brochure measured needs care; the article corpus dates
   back to 2026-11-05, so the content survived, but the audit cannot claim the DB is untouched since
   2026-12-18.
4. **The register's baseline treats the website CMS as populated** ("12 required pages, page
   revisions and approval states"). `site_pages`, `site_page_revisions`, `site_deploys`,
   `site_redirects` are all **0 rows**, and the public domain serves a parked host placeholder.
   WEB-001's "review existing pages before changing routes" has nothing to review in the live data.
5. **The register's R11 baseline ("3,556 passed … release readiness false") is accurate**, and this
   audit's own full-suite run is recorded in `BASELINE_TEST_REPORT.md`; but `engineering_ready: false`
   has now persisted past a second day with the queue breach growing and backup freshness degraded —
   the "restore a reliable operating baseline" objective of GOV-004 is not met.
6. **`docs/PERSONAL_BRAND_PLATFORM_PLAN.md` exists and is marked "proposal. Nothing in this document
   has been implemented"**, dated from the owner's 2026-12-13 MASTER ADDENDUM (X platform + complete
   personal website management). It is the earlier personal-brand planning artefact and must be
   reconciled with this V1 register rather than duplicated; its §8 owner questions (architecture
   choice for the site, X API pay-per-use decision) are carried into `OWNER_DECISIONS_REGISTER.md`.

## 10. What this means for the V1 programme

The honest headline: **LexBrief is a mature, tested, single-tenant newsroom with a healthy database
and a disciplined evidence trail, wrapped around a personal-brand layer that is schema-complete and
data-empty, and it is currently operating with a breached queue objective, an unrefreshed backup, no
off-disk copy, no deployed website, and no live connector.**

Therefore:

- **GOV-004 first, before feature work.** Queue disposition, backup refresh + drill, `data/` ACL
  hardening, and reconciliation of Windows Task Scheduler against the in-app schedule registry.
  Owner actions already exist as gates #13/#14 in `docs/operations/OWNER_ACTIONS.md`.
- **Commit the working tree** before any V1 code change (owner decision D-01). Nothing else in the
  programme is safely reversible without it.
- **Personal identity (BRAND-001…007) is the true critical path**, because 61 of 89 tasks
  transitively block REL-003 and the first-person content tasks all hang off owner-confirmed
  biography facts. This is the cheapest, highest-leverage owner input in the whole programme.
- **Populate before optimising.** Where a table is empty (passages, source_registry,
  legal_instruments, site_pages, analytics observations), the first deliverable is real data with
  provenance, not new capability.
- **Reuse, per the register's implementation rule.** The code inventory in
  `TASK_TRACEABILITY_MATRIX.md` confirms a single AI gateway, one evidence ledger, one content
  lifecycle (17 states), 11 format contracts, one 12-stage newsroom workflow and one publish-control
  table. No parallel service is needed for any V1 requirement.

Component-level inventory and per-requirement statuses are in
[`TASK_TRACEABILITY_MATRIX.md`](./TASK_TRACEABILITY_MATRIX.md); blockers and their owners in
[`GAP_AND_RISK_REGISTER.md`](./GAP_AND_RISK_REGISTER.md); sequencing in
[`GOAL_DEPENDENCY_GRAPH.md`](./GOAL_DEPENDENCY_GRAPH.md) and
[`V1_IMPLEMENTATION_ROADMAP.md`](./V1_IMPLEMENTATION_ROADMAP.md).
