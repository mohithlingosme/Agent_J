# LexBrief Personal Brand & PR System V1 — Gap and Risk Register

Audit date **2026-12-19**. Every entry cites a measurement from
[`AS_BUILT_BASELINE.md`](./AS_BUILT_BASELINE.md), a live probe, a code location, or the
machine-derived [`GOAL_DEPENDENCY_GRAPH.md`](./GOAL_DEPENDENCY_GRAPH.md). Nothing here is inferred
from the brochure. Where a gap is only a *documentation* conflict it is marked as such, because the
register (GOV-002) requires conflicts between documents and live code to be surfaced.

Severity: **S1** blocks dependable V1 use now · **S2** blocks a P0 acceptance criterion ·
**S3** degrades a P1 experience · **S4** hygiene.

---

## 1. Operational blockers (these are live today)

### R-01 — 185 uncommitted paths hold the entire R0–R11 implementation · **S1**

Evidence: HEAD is `6ba7850` dated 2026-12-13; 37 tracked files modified and 148 untracked, including
`lexbrief/storage/migrations.py`, `lexbrief/storage/schema.py`, `lexbrief/ai/gateway.py`,
`lexbrief/jobs.py`, `lexbrief/policy.py`, `lexbrief/publishing.py`, `lexbrief/restore.py`,
`lexbrief/admin/panel.py` and 12 test files. `docs/evidence/r0…r11` are untracked.

Why it matters beyond "tidy up": with no commit boundary there is no way to bisect, review, revert or
attribute any V1 change, and the acceptance wording *"Production deployment can be rolled back"*
(WEB-005) and *"Recovery steps do not overwrite live data"* (OPS-005) cannot be honestly claimed for
the application itself — only for the database. A single `git checkout -- .` or disk fault deletes
roughly two weeks of engineering.

Owner action: **D-01** (authorise the commit split). Not performed in this audit because writing
commits is a repository-mutating action and the audit was declared read-only.

### R-02 — Job queue objective breached and worsening; no worker running · **S1**

Evidence: fresh `hardening slo` at 2026-12-19T17:01Z — `queue_backlog` **breached**, oldest open job
189.74 h, 50 open jobs (49 `deferred`, 1 `queued`), `stalled_leases: 0`; `workers` table 0 rows; no
LexBrief process was running. Job messages record the cause: *"only 241.2 MB free, below the 256 MB
inference headroom"* and *"ollama is FREE_BUT_QUEUED"*. Deterioration between snapshots is measured,
not asserted: 165.60 h → 189.74 h.

Missing for GOV-004: reconciliation of every stale/deferred job, a drained or explicitly
dispositioned backlog, and one controlled newsroom cycle with a report.

Owner action: **D-02** (existing `OWNER_ACTIONS.md` gate #14 — run the worker or cancel stale jobs,
then re-measure).

### R-03 — Backup freshness degraded to at_risk; no off-disk copy · **S1**

Evidence: SLO `backup_freshness` **at_risk** — newest `lexbrief-20261218T095252535158Z.db` is
**31.14 h** old against a ≤26 h target (it was 7.00 h and `met` one day earlier). SLO `offsite_copy`
**unmeasured** — *"no off-disk copy target is configured"*; posture `offsite_backup` **warning**.
Restore drill is 7.16 days old and was rehearsed against `schema_version: 5` material while live is
v17.

Consequence: GOV-004's *"Create a fresh backup and prove restoration to a temporary location"* and
OPS-005's *"Backup set includes all required data classes"* are both open — the drill covers the
database only, not `data/raw`, `data/media`, `data/exports`, `data/social`, `data/admin` or the site
source.

Owner action: **D-03** (choose and secure an off-machine destination — `offsite.py` exists, so this
is a target decision, not new code).

### R-04 — `data/` directory ACL is inherited and world-writable to the user's other accounts · **S2**

Evidence: `python -m lexbrief.admin_cli status` → `parent: inherited from its directory … C:\LexBrief\data
accepts writes from other accounts, and a folder that accepts writes can be deleted however tight its
own list is. The same folder holds the database and the backups`. The tool names its own remedy:
`scripts\admin.cmd protect --parent`. `admin.json` itself is owner-only and holds the PBKDF2 hash and
the TOTP seed in plaintext-by-design (`lexbrief/admin/auth.py:4-7`, written via
`lexbrief/privatefile.py`).

This is not in the brochure and directly qualifies OPS-001's *"verify all credentials remain in the
vault"*: panel secrets are ACL-file based, not DPAPI; `secret_refs` has **0 rows**, so no provider
secret exists in the vault yet at all.

Owner action: **D-04** (approve the `protect --parent` ACL change — it touches permissions).

### R-05 — Audit hash chain is vacuously passing · **S2**

Evidence: posture `audit_chain: ok` with detail *"verified over 0 entry(ies)"*; `audit_logs` table 0
rows; `data/logs/actions.jsonl` exists (4,788 bytes) as the desktop action record.

Consequence: GOV-006's acceptance criterion *"Approval records identify the exact version, target and
actor"* and RES-002's *"reviewer overrides are audited"* have no chain protecting real events yet. Any
V1 approval or publishing action must be made to write into the chain before it can be presented as
auditable.

### R-06 — Two schedulers exist and the application does not see one of them; cadence is daily-only · **S2**

Evidence: Windows Task Scheduler reports `\LexBrief Journalist` and `\LexBrief Work Selector` both
**Ready** with next-run times on 2026-12-19; the in-app registry reports **0 schedules**
(SLO `schedule_overdue` unmeasured). `lexbrief/studio/schedules.py` defines `TASKS = ("discovery",
"research", "production")` and **`EVERY = ("daily",)`** only, `DEFAULT_TZ = "Asia/Kolkata"`.

Consequence: EDT-001 *"allow cadence by channel and content pillar"*, MON-005 *"daily and weekly
settings in Asia/Kolkata"* and REL-004's weekly/monthly maintenance reminders cannot be expressed.
"Missed schedules are reported, not silently skipped" (MON-005) is untestable while the two schedulers
are unreconciled.

### R-07 — Last newsroom run was `partial` with a lost failure reason, and the one before was abandoned · **S2**

Evidence: `runs` — `20261219T055253654804Z` `run-journalist` → **partial**, error *"scrape:
status=partial with no reason recorded — the stage kept its numbers and lost its message"*;
`20261219T015253131220Z` → **abandoned** by `console-guard` on console close, releasing
`journalist.lock`.

Consequence: GOV-004's *"verify one controlled newsroom cycle"* cannot be signed off while a run can
end partial without a reason. This is a small, well-scoped observability defect (stage status without
reason propagation) and a good first engineering item.

## 2. Personal-brand capability gaps (the substance of V1)

### R-08 — The entire personal-identity layer is empty · **S1**

Evidence: `brand_profiles` 0, `brand_pillars` 0, `brand_templates` 0, `audience_segments` 0.
The register's BRAND-001..004 baselines ("Brand Studio already stores a brand profile, pillars, voice
rules, audiences, series and templates") describe the **schema and services**, which exist, not this
installation's data.

Consequence: no generated biography, brief, script or caption has anything to be grounded in. This is
the cheapest unblock in the programme (owner facts, no code) and it gates the 61 tasks that transitively
block REL-003. Owner action **D-07/D-08/D-09/D-10**.

### R-09 — No personal-brand evidence register · **S1**

Evidence: BRAND-005's requirement — records for qualifications, education, roles, projects,
publications with evidence source, visibility, approved wording and recheck dates — has **no table and
no service**. `verification_reports` (5 rows) covers article claims, not biographical facts; the
`evidence_claims` state machine (`unverified/partially_verified/verified/conflicting/outdated/
requires_human_review`) is claim-shaped. `media_assets` has licence fields but not credential fields.

Consequence: *"No public profile fact lacks an approved status"* and *"a correction can identify every
profile and content item using the fact"* (BRAND-005) are unimplementable today, and WEB-003/CNT-005/
PR-004 all depend on it. This is the clearest genuine new-build in the P0 set.

### R-10 — First-person and milestone content has no home at all · **S1**

Evidence: **CNT-005 absent** — grep for `build.in.public|buildlog|milestone|project_update` across
`lexbrief/` returns nothing; there is no `projects` table, so WEB-003's project portfolio has no
record type either. `content_items.kind` values do not include a personal-update kind.

Consequence: the register's central authenticity rule — *"every first-person factual statement comes
from owner input or verified records"* — currently has no enforcement point, only a prompt convention.

### R-11 — Personal PR is effectively unimplemented · **S1**

Evidence: **PR-001** policy exists only as editor/QC gates and agent scopes, not as a PR permission
surface; **PR-002** mention monitoring — `ai_visibility_events` 0 rows and no external mention
ingestion; **PR-003** opportunity discovery — no code; **PR-004** milestone announcements — blocked by
R-10; **PR-005** reputation incidents — the strongest of the five: `lexbrief/incidents.py` with
`incident_cases` (10 categories incl. `brand_reputation_concern`, `copyright_claim`,
`platform_warning_or_takedown`), `incident_actions`, `incident_evidence` — but **0 rows**, so the
workflow has never run.

### R-12 — Public website does not exist anywhere · **S1**

Evidence: `site_pages`/`site_page_revisions`/`site_deploys`/`site_redirects` all **0**; posture
`deploy_mode none`; `mohithbrief.in` measured 2026-12-13 (`docs/PERSONAL_BRAND_PLATFORM_PLAN.md` §1.1)
returns the BigRock placeholder error page with a mismatched certificate (`CN=*.bigrock.com`),
`robots.txt` = `Disallow: /` and a non-XML `sitemap.xml`.

Consequence: WEB-001's *"review existing pages before changing routes"* has nothing to review; WEB-005
is a from-zero deployment including a DNS/registrar engagement that is owner-only (gate #8). Owner
actions **D-33/D-34/D-35/D-56**.

### R-13 — No channel connector is live-verified; publishing is manual by fact, not by design failure · **S2**

Evidence: posture `connectors_live_verified` **warning** (*"no channel connector is live-verified;
publishing stays manual/ready-package"*); `social_accounts` 0, `channel_connectors` 0,
`connector_health_checks` 0, `publication_records` 0; provider states for `instagram-graph`
(MANUAL_BROWSER_REQUIRED), `linkedin` (UNSUPPORTED_OR_PAID — the Community Management API needs a
registered legal entity), `youtube-upload` (needs OAuth file), `newsletter` (beehiiv API access
**unverified**), plus `data/social/*` packages existing on disk for 3 briefs.

Reading: SOC-005/SOC-006's "package-first + owner-marked-as-posted" model is already the correct
design for LinkedIn and probably X; the register's own acceptance wording (*"manual posts are labelled
as owner-reported"*, *"no scraping or automated engagement workaround"*) matches what exists. The gaps
are the ledger (`publication_records` empty), the account inventory, and the live verification of
Instagram/YouTube — all credential-gated (**D-26…D-32**).

### R-14 — Measurement has no data and no metric definitions · **S2**

Evidence: `analytics_observations` 0, `analytics_events` 0, `metric_definitions` 0, `goals` 0,
`goal_measurements` 0, `experiments` 0, `profile_proposals` 0, `analytics_reports` 0;
`search-console` provider TEMPORARILY_UNAVAILABLE; `ml_models` 0.

Consequence: AN-001's *"unmeasured is never displayed as zero"* is honoured by the code (the SLO
report itself distinguishes `unmeasured` from `met`), but AN-002/AN-003 cannot produce a weekly review
until either an official API or a validated manual import path carries data. Existing machinery is
real: `analytics/review.py:weekly_review` / `monthly_review`, `analytics/reports.py`
`KINDS = ("daily","weekly","window")`, minimum-sample gating in Performance Studio.

### R-15 — Retention and deletion are unimplemented · **S2**

Evidence: **RES-006 / OPS-004 / GOV-007** — grep for `retention_days`, retention or purge functions
across `maintenance.py`, `hardening.py`, `backup.py`, `offsite.py`, `privatefile.py` returns nothing;
the only prune path is `studio/knowledge.py:_prune(conn, kind, keep)` for index rows.
`newsletter_subscribers` 0 and `newsletter_events` 0 with the beehiiv route unverified, so the
register's own condition holds: the newsletter must stay **disabled**, not "live but undelivered".
Rights fields exist on `source_registry` (`rights_status` CHECK `unreviewed/permitted/restricted/
manual_only`) and on `media_assets` (`licence`, `licence_url`, `attribution`, `rights_reviewed`), but
not on the `citations`/`passages` rows actually reproduced at publish time.

### R-16 — Monitoring is unpopulated and source health has never been recorded · **S2**

Evidence: `source_registry` 0 rows against an 18-source catalogue in `lexbrief/source_registry.py`
(`docs/implementation/MASTER_ROADMAP.md` R3: 13 `unreviewed`, 5 `manual_only`); `source_health` 0 and
SLO `source_freshness` **unmeasured**; `watchlists` 0; `ideas` 0; `discovered_topics` 0; `topic_scores`
0; `documents`/`passages` 0.

Consequence: MON-001's *"every source has a purpose, rights status and owner"* and MON-003's *"every
enabled source has a measured state"* are configuration + first-run work, and the pillar coverage
question cannot even be answered until the registry is synced (`python -m lexbrief.source_registry
report --json`).

### R-17 — Legal citation validation is not wired to stored authority · **S2 (integrity-critical)**

Evidence: **RES-004** — `lexbrief/legal.py` (2,140 lines) genuinely models instruments, provisions,
dates, lifecycle events, versions, `section_diffs` (11 diff classes) and precedent treatments, but
grep proves `lexbrief/evidence/*.py` and `lexbrief/qc.py` never reference `legal_instruments`,
`legal_provisions`, `judgment_extractions`, `precedent_treatments` or `section_diffs`. Identifier
grounding (`evidence/identifiers.py:build_corpus/_ground`) works against an ephemeral fetched-text
corpus only. All legal tables are **0 rows**.

Consequence: RES-004's acceptance *"no fabricated case citations or statutory sections"* and
*"check that a legal provision is in force for the relevant date"* are **not** met by the current
pipeline — a statutory reference is not resolved against the instrument/version/provision rows, and
there is no overruling check during citation validation. For a law-first personal brand this is the
highest-severity integrity gap in the register and should be scheduled ahead of content-volume work.

### R-18 — Approval is campaign-bound, not content-version-bound · **S2 (authority-critical)**

Evidence: **EDT-005/CNT-001** — the only hash-bound approval is `studio/approval.py`:
`content_hash()` = `sha256(_canonical(frozen))`, written to `campaign_approvals.content_hash` by
`freeze_campaign`, and `verify_approval` recomputes `snapshot_campaign()` and refuses with
"content or campaign details changed since approval". `content_versions` has **no hash column**,
`qc._content_digest` is computed but never persisted, and no approval references a version hash.
Downstream, `publication_records.approval_id` + `approval_hash` + `content_item_id` +
`content_version` do exist (schema + writes in `studio/publishing.py`).

Consequence: the register's *"approval must bind to the content hash/version; edits after approval
revoke the approval"* is met **only for items inside a campaign snapshot**. An item edited outside a
campaign cannot be detected as changed. Also no published-correction artefact exists: there is no
`corrections` table, and `website.py` renders a static corrections policy page while asserting
"corrections are noted on the article with the date" — a claim no code implements (EDT-005/WEB-004/
PR-005). Owner action **D-25**.

### R-19 — Originality/duplication checking is intra-draft only · **S3**

Evidence: **CNT-006** — the sole originality computation is `qc.py:1004-1014`: score 0.4 when a
>25-character sentence repeats inside the same version, else 1.0 (threshold 0.7). Related but
differently-purposed code exists: `retrieval._dedup` (passage containment),
`processing/events.title_similarity` (event clustering), `seo/studio.py:duplicate_report` and
`seo/audit.py:duplicate_slugs` (site slug duplication), and an `originality` weight in
`studio/scoring.py`.

Consequence: *"compare drafts against source passages and previously published owner content"*,
*"flag repeated openings and repeated calls to action"*, and *"store the originality check result with
the draft"* are unmet. With only 3 published items today, the check would be weak anyway — build it as
part of the content programme, not before it.

### R-20 — Explainer and series templates are visual, not editorial · **S3**

Evidence: **CNT-004/EDT-003** — `creative/templates.py` defines 5 card templates (`square`, `wide`,
`story`, `quote`, `chart`), 3 palettes and `WORDMARK = "MOHITH'S BRIEF"`; the eleven real format
contracts live in `studio/formats.py` (`FORMATS`, `FORMAT_LABELS`, `PLATFORM_FOR_FORMAT` across 8
platforms, 11 pydantic `DRAFT_MODELS`). `editorial_series` exists (0 rows) with `cadence TEXT DEFAULT
''` as free text, and nothing consumes it — no scheduler or brief generator reads a series, and there
is no episode/occurrence table.

Consequence: *"each series has purpose, target reader, cadence, template and quality criteria"* and
*"the calendar can report series coverage"* need a thin editorial layer over existing structures —
reuse, do not rebuild the format engine.

## 3. Throughput and hardware constraints

### R-21 — Local-model throughput cannot carry a five-pillar daily operation · **S2**

Evidence: `agent_runs` 205/206 — extraction **612.5 s**, brief **539.1 s** for a single item; Ollama
holds a 5.23 GB `deepseek-r1` model on a 7.88 GB host with **2.47 GB free** and a documented 256 MB
inference floor that is currently breached; one heavy-model lock serialises calls; 49 extraction jobs
are deferred on RAM alone.

Consequence: MON-005 (daily digest), MON-001/002 (five-pillar monitoring) and REL-001 (ten end-to-end
scenarios) all exceed what the local route delivers today. The register's answer is task-based cloud
routing (AI-002) behind the existing budget gate — which is owner-gated (**D-37**). Until then, V1
planning must assume **a few items per day, not continuous publishing**, and the roadmap says so
explicitly rather than optimistically.

Re-measured during the baseline window: the 22:51 IST scheduled run took **1,531.9 s for extraction** and
518.1 s for the brief on one event (`agent_runs` 207/208, `provider_calls` 192/193, `cost_inr 0.0`) — worse
than the 06:34 sample, because a full pytest suite was competing for the same host. One item per
~34 minutes is the observed local-route cost under load.

## 4. Documentation-versus-live conflicts (GOV-002 requires these be recorded)

### R-22 — "13 registered sources" · **S4**
Actual: 18 in the `source_registry.py` catalogue, **0 rows synced into the live DB** (§9 of the
baseline). MON-001's baseline text needs correcting.

### R-23 — "The captured posture had TOTP off" · **S4**
Actual: **TOTP enabled** (`admin_cli status`, posture `panel_auth: ok — TOTP on`), and
`data/admin/totp_seen.json` was updated 2026-12-19. OPS-001's remaining work is recovery-code
documentation, an end-to-end login proof and the `data/` ACL — not enabling TOTP.

### R-24 — Migration ledger shows a replay dated 2026-12-19 · **S4**
`schema_migrations` rows 7–17 applied 2026-12-19T05:05:5xZ while row 6 records
`previous_version: 17`. Integrity and `meta.schema_version = 17` are consistent, so this is recorded
as an unexplained-but-benign-looking anomaly needing an explanation before anyone relies on
"the database has not been rebuilt since the brochure".

### R-25 — "12 required pages, page revisions and approval states" · **S4**
Structurally true in code, empty in data, and the public domain is parked (§9, R-12).

### R-26 — Two requirement ID systems now coexist · **S4**
`docs/requirements/FUNCTIONAL_REQUIREMENTS_TRACEABILITY.md` uses **FR-001…FR-075**; the new register
uses **GOV/BRAND/MON/RES/EDT/CNT/MED/WEB/SOC/PR/AN/AI/OPS/REL/FUT-###**. The V1 matrix must link FR
IDs where a register task maps onto an existing FR, or future readers will conclude capability was
built twice. Cross-references are carried in `TASK_TRACEABILITY_MATRIX.md`.

### R-27 — `docs/PERSONAL_BRAND_PLATFORM_PLAN.md` is an unreconciled predecessor · **S4**
It is explicitly marked *"proposal. Nothing in this document has been implemented"* and derives from
the owner's 2026-12-13 MASTER ADDENDUM (X platform + website management). Its §8 owner questions
overlap GOV-001/WEB-005/SOC-006. Reconcile (owner decision **D-56**), do not duplicate.

### R-28 — The suite claims live-DB isolation it does not structurally guarantee · **S2**
Doc/live conflict. `tests/test_r10_desktop.py:3-4` states *"Every test runs on a temporary data root and
temporary database; the live database is never opened"*, and that file does honour it. The mechanism,
however, is not enforced anywhere: `tests/conftest.py` is an `autouse` fixture that deletes every
`LEXBRIEF_*`/`OLLAMA_*` variable before each test, and `lexbrief/config.py:193` then resolves
`Settings.from_env()` to `DEFAULT_DATA_ROOT = PROJECT_ROOT / "data"` — the **live** root. Correct
behaviour depends on each test re-pointing the environment through a `_settings(monkeypatch, tmp_path)`
helper (138 `Settings.from_env()` call sites across 69 test files). The 2026-12-19 baseline run left no
test-owned rows in the live database (`BASELINE_TEST_REPORT.md` §5.3), so the convention held — but nothing
asserts it, and a single test that forgets the helper can write to production while the suite still reports
green. Remediate in G1 (OPS-001/OPS-006): add a gate-critical `autouse` sentinel that raises if any code
path resolves to `DEFAULT_DATA_ROOT`, and record the live-DB hash before/after in the gate evidence.

## 5. Verification gaps — things this audit could not prove

Honesty about what remains *unknown* rather than *verified*:

| ID | What could not be proven | Why | How to close it |
|---|---|---|---|
| V-01 | **On-screen** desktop behaviour (Brand destination, review queue, autopilot, job cancel) against live data, with visual proof | 32 cases in `tests/test_r10_desktop.py` do construct real PySide6 widgets and actions under `QT_QPA_PLATFORM=offscreen` and all pass, and the panel had no listener on `127.0.0.1:8790` during the audit — so what is unproven is the rendered, live-data session, not widget construction | Owner launches the desktop app and panel; run the smoke script and capture screenshots labelled "live" |
| V-02 | Flask Studio 98 API routes + 54 server-rendered pages behave as their tests claim | Tests exercise them in a temp data root, not this installation | Run the panel against a **copy** of the live DB in a temp root and probe read routes |
| V-03 | Any external platform behaviour (Meta, YouTube, LinkedIn, X, beehiiv, Search Console) | No credentials, no live verification, and LinkedIn is documented as unobtainable for an individual | Owner gates D-27…D-32, D-36; each closes with a controlled test post and a read-back |
| V-04 | Whether the Ollama route still fails under the RAM guard during a real run | The 49 deferrals are historical evidence; the audit made no model call | Owner authorises one controlled newsroom cycle (GOV-004) while this audit's method is repeated |
| V-05 | Dependency vulnerability state | `pip list` was read; no vulnerability database was contacted (offline host, and GOV-002 forbids paid/external calls) | `pip-audit` with owner approval for network use |
| V-06 | Rendering quality of carousels/video | FFmpeg, Piper and whisper.cpp are **not installed**; `local-graphics` works via Chromium, Pillow does not | Owner approves installs (D-41/D-42) then a 1-carousel + 1-storyboard kit proof |
| V-07 | Recovery codes for TOTP | Not inspected (would require reading credential material) | Owner records them in approved secure storage as part of OPS-001 |

## 6. Priority summary

Blocking V1 as a dependable daily system (**S1**): R-01 uncommitted tree · R-02 queue breach ·
R-03 backup/offsite · R-08 empty identity layer · R-09 no evidence register · R-10 no first-person
record · R-11 PR unimplemented · R-12 no website.

Blocking a specific P0 acceptance criterion (**S2**): R-04 ACL · R-05 empty audit chain · R-06 dual
scheduler / daily-only cadence · R-07 unexplained partial run · R-13 unverified connectors ·
R-14 no measurement data · R-15 no retention · R-16 unpopulated monitoring · R-17 legal citation
validation · R-18 approval not version-bound · R-21 throughput · R-28 unenforced test-data isolation.

P1 experience quality (**S3**): R-19 originality checks · R-20 series layer.

Hygiene/doc-conflict (**S4**): R-22 … R-27.

Named owners and remediation dates are recorded in
[`OWNER_DECISIONS_REGISTER.md`](./OWNER_DECISIONS_REGISTER.md); the sequence that respects them is in
[`V1_IMPLEMENTATION_ROADMAP.md`](./V1_IMPLEMENTATION_ROADMAP.md).
