# Implementation backlog

> **⚠ Namespace collision — superseded as a task register.** The `P<n>-<nn>` IDs in
> this document are **not** the IDs in the master manifest
> (`C:\Users\mohit\Downloads\tasks.json`, `document_type:
> qoder_development_task_manifest`). 31 of the manifest's 38 task IDs reuse this shape
> with different meanings — `P1-01` is "private repo + baseline tag" here and
> "coherent application shell" there; `P4-02` is "dossier service" here and "skill
> registry" there; `P9-02` is "PySide6 shell" here and "final handover" there. Commits
> `6ba7850` and `f29eb2a` use the meaning given here. Only `P0-01`…`P0-04` and
> `P2-04`…`P2-06` mean the same thing in both.
>
> **The authoritative register is [`docs/manifest_v1/`](../manifest_v1/)** —
> `MANIFEST_TRACEABILITY_MATRIX.csv` for the crosswalk, `CORRECTED_BACKLOG.md` for the
> remaining work, `OWNER_DECISION_LIST.md` for what is gated on the owner. Manifest
> tasks are written `M-P1-01` in prose and this document's own IDs as `B-P1-01`.
>
> This file is **retained for history** as a Phase 0 deliverable (11 of 13). Its
> content is not deleted or rewritten; nothing in it is a current status source.

**Phase 0 deliverable 11 of 13.** A separate backlog for the cloud product. It is
**not** the hourly `docs\DESKTOP_MIGRATION_BACKLOG.md`; nothing here is read by
`scripts\work.cmd tick`, and no task starts until the owner approves Phase 1.

Sizes: **S** ≈ half a day, **M** ≈ 1–2 days, **L** ≈ 3–5 days, **XL** = split
before starting. Each task names the evidence that closes it. "Owner" means the
owner must act or decide; "—" means no owner action is needed to start.

Dependency shorthand: `→` means "blocked by".

---

## Phase 1 — Cloud foundation and job engine

### P1-01 — Private repository and baseline tag (M)
**Why:** no version control exists; every later change must be provable.
**Method:** `git init`, commit the current tree, tag `phase0-baseline`, create a
private GitHub repo, push, enable branch protection.
**Deps:** owner's GitHub account. **Touches:** whole tree; `.gitignore` already
excludes `data/`, `.venv/`, `.scratch/`, `.sandbox/`, `*.db`.
**Owner:** create/authorise the private repo. **Cost:** ₹0.
**Done when:** a clean clone runs `pytest` and the commit hash matches the tag.
**Rollback:** delete the remote; the local tree is untouched.

### P1-02 — CI with the real suite and a secret scan (M)
**Why:** 92 test files exist but nothing runs them automatically.
**Method:** GitHub Actions on push/PR; copy `data/lexbrief.db` to a temp root;
run `pytest`; scan for secret-shaped strings; cache the venv.
**Deps:** P1-01. **Touches:** `.github/workflows/ci.yml` (new).
**Owner:** —. **Cost:** within GitHub's included minutes.
**Done when:** CI is green on `phase0-baseline` and records the exact test count
and duration. **Rollback:** disable the workflow.

### P1-03 — Cloud accounts and guardrails, no purchases (S)
**Why:** nothing can be deployed without accounts, and no account may auto-charge.
**Method:** Cloudflare account, D1, R2, Pages project, Workers; GitHub secrets;
billing alerts; **no card auto-recharge**.
**Deps:** P1-01. **Touches:** external accounts only.
**Owner:** create accounts, approve the free plans, confirm no paid upgrade.
**Cost:** ₹0 on free tiers; record any card requirement.
**Done when:** a screenshot-free JSON status from the provider APIs lists the
resources; billing shows $0 due.
**Rollback:** delete resources; secrets revoked.

### P1-04 — Schema v6 and the migration tool (L)
**Why:** brand, site, parents, cost ledger and cloud leases have no tables; seven
live tables forbid non-zero cost.
**Method:** numbered SQL files; `schema_migrations` table; rebuild cost-bearing
tables in one transaction; import old rows as zero; checksum per table.
**Deps:** P1-01, P1-02. **Touches:** `lexbrief\storage\*`, new `cloud\schema\*`.
**Owner:** approve the v6 design (`CURRENT_DATABASE_AND_MIGRATION_REPORT.md` §8).
**Cost:** ₹0.
**Done when:** a copy of the live DB migrates with row counts preserved,
`PRAGMA foreign_key_check` clean, and the old tests still pass.
**Rollback:** restore the pre-migration snapshot.

### P1-05 — Control API skeleton (L)
**Why:** the desktop needs one authenticated endpoint for status and actions.
**Method:** Worker + D1 binding; bearer/HMAC auth; `/health`, `/jobs`, `/status`,
`/approvals`; structured errors; rate limit.
**Deps:** P1-03, P1-04. **Touches:** `cloud\worker\*` (new).
**Owner:** —. **Cost:** free tier.
**Done when:** a signed request from this laptop reads live D1 state and an
unsigned one gets 401; logs contain no secret.
**Rollback:** `wrangler rollback` to the previous Worker version.

### P1-06 — Job engine with leases, idempotency, catch-up (XL → split)
**Why:** the 92/153 abandoned-run rate is the core reliability defect.
**Method:** `cloud_jobs` + leases + `idempotency_key`; compare-and-set claim;
retry with backoff; dead-letter; heartbeat.
**Deps:** P1-04, P1-05. **Touches:** `cloud\worker\jobs.ts` (or Python in
Actions + D1 API), `lexbrief\jobs.py` adapter.
**Owner:** —. **Cost:** ₹0.
**Done when:** a job killed mid-run is reclaimed after its lease and completes
once; a duplicate dispatch produces one row.
**Rollback:** disable the cron; queued rows remain.

### P1-07 — Cron dispatch and failure alerts (M)
**Why:** GitHub schedules can be delayed or dropped.
**Method:** Cloudflare cron every 15 min → due jobs → `workflow_dispatch`;
alert on repeated failures; a daily digest.
**Deps:** P1-06. **Touches:** Worker cron, Actions workflow, notification hook.
**Owner:** —. **Cost:** free tier (5 cron triggers).
**Done when:** a deliberately paused workflow is re-dispatched at the next tick
and the alert appears once, not in a loop.
**Rollback:** remove the cron trigger.

### P1-08 — Proof: one pass with the laptop off (S)
**Why:** acceptance criterion 2 is binary.
**Method:** schedule a harmless job, shut the laptop, verify completion and D1
rows from a phone.
**Deps:** P1-06, P1-07. **Owner:** shut the laptop for the test window.
**Done when:** job state `done`, timestamp, result in D1, laptop was off.
**Rollback:** pause the cron.

---

## Phase 2 — Brand identity and facts

### P2-01 — Brand record service and schema (M)
**Why:** Part E identity must be one versioned record, not prose in prompts.
**Method:** `brand_profile`, `brand_facts`, `brand_versions`; API + admin surface;
approval before use; empty fields render as "not provided".
**Deps:** P1-04. **Owner:** supply the real biography, tagline, pillars, audience,
tone, restricted topics. **Cost:** ₹0.
**Done when:** every fact has a source field; a fact without a source is refused
by a test; a change writes a version row.
**Rollback:** version rows allow restoring the prior record.

### P2-02 — Facts approval workflow (M)
**Why:** "never invent" needs a gate, not a guideline.
**Method:** draft → owner approves → current; unapproved facts are invisible to
generation.
**Deps:** P2-01. **Owner:** approve each fact once.
**Done when:** a draft containing an unapproved fact is blocked with the field
named.
**Rollback:** revert to the previous approved version.

### P2-03 — Visual identity tokens (S)
**Why:** consistent cards, site and thumbnails.
**Method:** colours, fonts, logo, spacing as tokens; the existing SVG/template
engine reads them.
**Deps:** P2-01. **Owner:** approve colours/logo (or say "none yet").
**Done when:** a card and a site header render from the same tokens.
**Rollback:** previous token version.

---

## Phase 3 — Website

### P3-01 — Architecture decision record and domain facts (S)
**Why:** the audit found no site; the route must be recorded.
**Method:** ADR with Astro + Pages, cost, rollback, and the registrar facts the
owner supplies.
**Deps:** owner decision. **Owner:** confirm registrar control, renewal, and
whether BigRock hosting may be cancelled.
**Done when:** ADR signed off; registrar and renewal recorded.
**Rollback:** none needed (document only).

### P3-02 — Astro skeleton and eight pages (L)
**Why:** Home, About, Articles, Legal Briefings, Projects, Research, Newsletter,
Contact must exist.
**Method:** Astro + Markdown/MDX; content collections; no invented biography.
**Deps:** P3-01, P2-01. **Touches:** `site\` (new).
**Owner:** approve page structure. **Cost:** ₹0.
**Done when:** every page builds locally from a named content source.
**Rollback:** the site is new; no production impact.

### P3-03 — Content model and SEO fields (M)
**Why:** article CMS fields from Part B.
**Method:** schema for title, slug, SEO title, description, excerpt, body, author,
categories, tags, image/alt, canonical, schema type, dossier, citations,
revisions, status.
**Deps:** P3-02. **Done when:** a draft article round-trips with every field and a
revision history.
**Rollback:** schema file revert.

### P3-04 — Preview deployment (M)
**Why:** changes must be reviewable before production.
**Method:** Pages project; branch preview; owner-visible URL.
**Deps:** P3-02, P1-03. **Owner:** approve the preview once.
**Done when:** a PR produces a preview URL that renders the changed page.
**Rollback:** delete the preview deployment.

### P3-05 — Production deploy and DNS plan (M)
**Why:** the domain must serve the site with a valid certificate.
**Method:** custom domain attach; DNS records documented; owner approves; verify
HTTPS, robots, sitemap, canonicals, 404.
**Deps:** P3-04, owner registrar access. **Owner:** approve DNS change.
**Done when:** outside fetch shows a valid cert, crawlable robots, XML sitemap.
**Rollback:** restore the previous DNS record and deployment.

### P3-06 — Backup and rollback drill (S)
**Why:** launch without a tested rollback is not launchable.
**Method:** export the site build and content; redeploy the previous commit.
**Deps:** P3-05. **Done when:** rollback restores the prior page, timestamped.
**Rollback:** n/a (this is the drill).

---

## Phase 4 — Research and evidence in the cloud

### P4-01 — Port ingestion to Actions (L)
**Why:** scraping is local-only today.
**Method:** run the existing scraper modules in a scheduled workflow; store raw
pages in R2, rows in D1; keep canonical URL and hash dedupe.
**Deps:** P1-06. **Touches:** `lexbrief\scraper\*` (unchanged logic), new runner.
**Done when:** a scheduled run stores N articles with no duplicates and a source
health row.
**Rollback:** disable the workflow; D1 rows remain.

### P4-02 — Dossier service (L)
**Why:** `dossiers` is a table with no service; Part 6 requires a structured
dossier.
**Method:** question, background, developments, primary/secondary sources,
legislation, judgments, disclosures, financials, quotes, timeline, conflicts,
open questions, findings, bibliography.
**Deps:** P4-01, P1-04. **Done when:** a dossier is generated from real sources
and every section either has content or says "not found".
**Rollback:** dossier is additive.

### P4-03 — Evidence ledger in D1 (L)
**Why:** the strongest existing asset must survive the move.
**Method:** port claim/link tables and exact-text matching; statuses unchanged.
**Deps:** P4-02. **Done when:** the existing evidence tests pass against D1; a
fabricated quote is refused.
**Rollback:** keep SQLite mirror until verified.

### P4-04 — Verification gate and exception queue (M)
**Why:** an AI must not certify its own unsupported claim.
**Method:** verification states; human-review queue; publish blocked on
unverified claims for sensitive categories.
**Deps:** P4-03. **Done when:** a draft with an unsupported claim cannot be
approved without an owner decision, and the decision is logged.
**Rollback:** gate stays on; nothing else changes.

### P4-05 — Source health and event clustering (M)
**Why:** reliability and dedupe.
**Method:** reuse `analytics.sources`; cluster by canonical event; record crawl
outcomes only.
**Deps:** P4-01. **Done when:** a failed source shows as failed with a reason;
duplicate stories collapse to one event.
**Rollback:** previous clustering remains.

---

## Phase 5 — Cloud content production

### P5-01 — Gemini adapter and model registry (M)
**Why:** cloud inference is now the primary brain.
**Method:** provider registry rows (model, endpoint, price, read date); a gateway
that refuses unknown models; no hardcoded model id in workflows.
**Deps:** P1-06, owner's API key. **Owner:** Gemini key; approve paid vs free
tier for drafts.
**Done when:** switching the registry row changes the model with no code edit.
**Rollback:** point the registry at the previous model.

### P5-02 — Budget v2 ledger and hard stop (L)
**Why:** ₹0 is no longer the rule; the ₹640/₹800 limits must be real.
**Method:** `cost_ledger`; pre-call estimate, post-call actual; warning at ₹640;
refusal at ₹800 for automation; owner-only band to ₹1,000.
**Deps:** P1-04. **Done when:** tests prove warn, stop, and refusal; a refused
call writes no content and names the remaining balance.
**Rollback:** restore the pre-v2 snapshot.

### P5-03 — Drafting and adaptation workflow (L)
**Why:** DISCOVER → … → IMPROVE must run without the laptop.
**Method:** port prompts; one job per stage; artefacts in D1/R2; every output
carries parent id and evidence links.
**Deps:** P4-03, P5-01, P5-02. **Owner:** approve tone and first outputs.
**Done when:** one topic produces a website draft, LinkedIn text, X text, thread,
Instagram carousel script, YouTube script and newsletter excerpt, each valid.
**Rollback:** drafts are additive; publish stays off.

### P5-04 — Golden-set evaluation gate (M)
**Why:** model changes must not lower quality silently.
**Method:** run the 10-case set in CI; record scores; block promotion on a drop.
**Deps:** P5-01. **Done when:** the cloud model's score is recorded next to the
local baseline and the gate fails a deliberately worse model.
**Rollback:** keep the prior model.

### P5-05 — Editorial review and exception queue (M)
**Why:** sensitive content needs a human.
**Method:** categories from Part 11; exception list; owner approve/reject/edits;
audit rows.
**Deps:** P5-03. **Done when:** a criminal-allegation draft is blocked from
auto-publish and appears in the queue.
**Rollback:** keep review-only mode.

### P5-06 — Cost and usage report (S)
**Why:** the owner must see spend without asking.
**Method:** daily and monthly rollups by provider, workflow and model.
**Deps:** P5-02. **Done when:** the report reconciles with the provider console
for one full week.
**Rollback:** report is read-only.

---

## Phase 6 — Channels

### P6-01 — Instagram validation on the real account (M)
**Why:** the adapter exists but has never published from this build.
**Method:** verify token and creator eligibility; one image post; carousel if
supported; store URL and id.
**Deps:** P1-06, owner's Meta app. **Owner:** create the app/token.
**Done when:** one real post is verified in `publications` with URL.
**Rollback:** delete the post manually; ledger records it.

### P6-02 — YouTube validation (M)
**Why:** adapter exists, credential absent.
**Method:** OAuth consent, upload one Shorts-length video, thumbnail, metadata.
**Deps:** owner's Google project. **Done when:** video is public/unlisted as
chosen, URL stored, thumbnail verified.
**Rollback:** delete the video in Studio.

### P6-03 — Buffer eligibility probe and fallback (S)
**Why:** Part D routes three channels through Buffer; Free eligibility is
undocumented.
**Method:** read the owner's Buffer settings; attempt a key; one scheduled test
post to a private/draft target if possible.
**Deps:** owner's Buffer account. **Owner:** check Settings → API.
**Done when:** a written yes/no with evidence; if no, LinkedIn stays manual.
**Rollback:** remove the key.

### P6-04 — Buffer adapter and provider switch (L)
**Why:** one publisher per channel, switchable.
**Method:** adapter behind the same interface; `provider_switch` row; duplicate
key `(parent_id, channel, variant)`.
**Deps:** P6-03. **Done when:** enabling Buffer disables the direct adapter for
that channel and a second publisher attempt is refused.
**Rollback:** switch back to direct; no data loss.

### P6-05 — X OAuth 2.0 with PKCE (M)
**Why:** Part A requires official auth.
**Method:** authorisation code + PKCE; callback; token refresh; handle and user
id stored; token in secret store.
**Deps:** owner's X app. **Owner:** create the app and approve scopes.
**Done when:** a real sign-in stores identity without any token in logs.
**Rollback:** revoke the app token.

### P6-06 — X posts, threads and URL posts (L)
**Why:** core publishing.
**Method:** create text post; thread chain; URL variant with its own price;
post id/URL stored; retry after timeout reads owned posts first.
**Deps:** P6-05. **Done when:** one text post, one thread and one link post exist
with URLs; a simulated retry does not duplicate.
**Rollback:** delete posts manually if needed; ledger remains.

### P6-07 — X metrics and cost rows (M)
**Why:** measure own posts only, within budget.
**Method:** owned reads for impressions/likes/reposts/replies/clicks where the
plan exposes them; "not exposed" otherwise; per-request cost rows.
**Deps:** P6-06. **Done when:** a month-to-date total matches a manual recount of
the X console.
**Rollback:** stop reads; no publishing impact.

### P6-08 — Cross-channel duplicate prevention (M)
**Why:** acceptance 18.
**Method:** idempotency keys; ledger lookup before send; one publisher flag.
**Deps:** P6-01, P6-02, P6-04, P6-06. **Done when:** a forced double dispatch
produces one post and one ledger row.
**Rollback:** none; this is the guard.

---

## Phase 7 — Unified distribution and calendar

### P7-01 — Parent content model (M)
**Why:** Part 9 requires one parent ID across seven artefacts.
**Method:** `content_parents`, `variants`; dossier and evidence references.
**Deps:** P5-03. **Done when:** seven artefacts share one parent id and each has
channel, format, revision, approval, schedule, URL.
**Rollback:** additive.

### P7-02 — Platform adaptation templates (M)
**Why:** the same text everywhere fails the brief.
**Method:** per-platform rules (length, hook, hashtags, link policy); tests that
reject a verbatim copy.
**Deps:** P7-01, P2-01. **Done when:** a copy-paste variant is rejected by test.
**Rollback:** templates versioned.

### P7-03 — Publishing calendar and approval gates (L)
**Why:** Part G item 12 and Part 11 modes.
**Method:** review-only / auto-schedule / full autopilot; per-channel pause;
sensitive list requires approval; global pause.
**Deps:** P1-06, P6-06. **Done when:** a sensitive item is blocked and logged; a
global pause stops every sender.
**Rollback:** default review-only.

### P7-04 — End-to-end parent proof (S)
**Why:** integrated acceptance test.
**Method:** one topic → site article → LinkedIn scheduled → X published →
Instagram scheduled → YouTube queued → newsletter excerpt → all linked.
**Deps:** P3-05, P6-06, P7-01. **Done when:** every destination link resolves and
points to the canonical URL.
**Rollback:** unpublish individually; parent row remains.

---

## Phase 8 — Creative and video

### P8-01 — Rendering in Actions (M)
**Why:** local Playwright/ffmpeg is RAM-bound and absent on the host.
**Method:** pinned render job; assets to R2; checksum; preview URL.
**Deps:** P1-06. **Done when:** a card and a carousel render headless and match
the local golden image dimensions.
**Rollback:** keep local renderer for preview.

### P8-02 — Thumbnail and infographic templates (M)
**Why:** workspaces 10 and 11 are partial/new.
**Method:** template gallery; per-platform sizes; chart/diagram primitives.
**Deps:** P2-03, P8-01. **Done when:** a YouTube thumbnail and one infographic
render from data.
**Rollback:** templates additive.

### P8-03 — Shorts video assembly (L)
**Why:** one video/week is in the cadence.
**Method:** storyboard → frames → ffmpeg → subtitles; 30–90 s; no paid clips.
**Deps:** P8-01. **Done when:** a 45 s video with captions and a verified output
file exists.
**Rollback:** delete the render; source assets remain.

---

## Phase 9 — Native desktop

### P9-01 — Extract route bodies into services (L)
**Why:** 3,878-line panel and 66 routes cannot be ported twice.
**Method:** finish the claimed P02-01; one service per route family; panel
becomes a thin client.
**Deps:** P1-02. **Done when:** every route body is a service call; parity tests
pass.
**Rollback:** panel routes remain callable.

### P9-02 — PySide6 shell and 16 destinations (L)
**Why:** the product is a native Windows app.
**Method:** Qt 6 Widgets; nav; no WebEngine; lazy screens; low memory.
**Deps:** P9-01, owner approves the nav map. **Done when:** the app launches
without a browser and shows live API status.
**Rollback:** the Flask panel still runs.

### P9-03 — Screens with real actions (XL → split)
**Why:** "no decorative screens".
**Method:** Brand, Website, SEO, LinkedIn, Instagram, YouTube, X, Calendar,
Media, Analytics, Cost, Security.
**Deps:** P9-02 and the relevant service. **Done when:** every visible control
performs a real call and the parity test proves it.
**Rollback:** disable a screen; services remain.

### P9-04 — Offline read-only cache (M)
**Why:** Part 15 requires usefulness offline.
**Method:** local SQLite cache of recent records; explicit "cached at" timestamp;
no writes offline.
**Deps:** P9-02. **Done when:** pulling the network cable leaves the app readable
and clearly marked stale.
**Rollback:** delete the cache.

### P9-05 — Packaging and launcher (M)
**Why:** the current launcher is a console helper.
**Method:** PyInstaller or equivalent; code signing decision; low-RAM startup.
**Deps:** P9-02. **Owner:** accept the unsigned-binary trade-off or provide a
certificate.
**Done when:** the exe launches on this 8 GB machine under the measured memory
budget.
**Rollback:** old launcher retained.

---

## Phase 10 — SEO, analytics, learning

### P10-01 — Search Console in the cloud (M)
**Why:** Part B requires it.
**Method:** OAuth/service account; read-only queries; sitemap status; URL
inspection; no indexing claims.
**Deps:** P3-05, owner verification. **Done when:** real clicks/impressions for a
date range are displayed with the query timestamp.
**Rollback:** read-only; disable the job.

### P10-02 — Site SEO and schema (M)
**Why:** sitemap, robots, canonicals, redirects, broken links.
**Method:** deterministic checks; Article/Person/WebSite schema; redirect map.
**Deps:** P3-03. **Done when:** every page has a title, description, canonical
and valid schema; a broken link is reported with the URL.
**Rollback:** previous build.

### P10-03 — Channel analytics ingestion (M)
**Why:** Part 12.
**Method:** authorised metrics only; per-provider allow-list; "not exposed"
where absent.
**Deps:** P6-07, P6-01, P6-02. **Done when:** a weekly snapshot shows actual
provider values or an explicit not-exposed status.
**Rollback:** stop ingestion.

### P10-04 — Weekly and monthly brand report (S)
**Why:** acceptance 20.
**Method:** generated from D1; cost, reach, posts, failures, queue health.
**Deps:** P10-03, P5-06. **Done when:** one report is produced with no fabricated
number and a clear "no data" where data is missing.
**Rollback:** read-only.

### P10-05 — Learning loop with approval (M)
**Why:** improve from edits and audience without changing facts.
**Method:** diff proposals; owner approves/reverses; facts and voice changes
require explicit approval.
**Deps:** P10-03, P2-02. **Done when:** a proposed style change is rejected by
default and only applies after approval.
**Rollback:** reverse the proposal.

---

## Phase 11 — Autopilot reliability and release

### P11-01 — Seven-day soak (M)
**Why:** reliability is the product.
**Method:** run the schedule for 7 days; log every job, retry, cost row and
failure.
**Deps:** P1-08, P5-03, P7-03. **Done when:** no unexplained failure, no
duplicate post, cost within forecast.
**Rollback:** pause the schedule.

### P11-02 — Failure and revocation drills (M)
**Why:** acceptance 17 and 19.
**Method:** kill a job, expire a token, revoke a key, exhaust a quota; verify
fail-closed and alert.
**Deps:** P11-01. **Done when:** each drill has a timestamped result and the
system recovers without duplicate output.
**Rollback:** n/a.

### P11-03 — Acceptance matrix execution (M)
**Why:** the 20 final criteria need evidence, not assertions.
**Method:** run `ACCEPTANCE_TEST_MATRIX.md`; attach URLs, timestamps, screenshots
where appropriate.
**Deps:** all phases. **Done when:** every criterion has a pass/fail with
evidence; failures are listed, not hidden.
**Rollback:** n/a.

### P11-04 — Runbook and release (S)
**Why:** the owner must operate it.
**Method:** setup, credentials, pause, restore, cost, incident and rollback.
**Deps:** P11-03. **Done when:** a fresh reader can run the system from the
runbook without asking the author.
**Rollback:** docs are versioned.

---

## Owner inputs (blocking)

| Input | Blocks | Why |
|---|---|---|
| GitHub account and approval for a private repo | P1-01 | baseline |
| Cloudflare account and token | P1-03, P3-04 | hosting |
| Gemini key; paid-vs-free tier decision for drafts | P5-01 | content |
| X developer app, scopes, prepaid credit amount | P6-05 | X |
| Buffer Settings → API check | P6-03 | LinkedIn routing |
| Meta app + Instagram token | P6-01 | Instagram |
| Google Cloud project + YouTube OAuth | P6-02 | YouTube |
| Search Console verification | P10-01 | SEO |
| Registrar control and renewal status | P3-05 | domain |
| Newsletter provider choice | P6, P10 | digest |
| Real biography/education/experience/skills | P2-01 | About page and voice |
| Approval of the ₹640/₹800 limits and X allocation split | P5-02 | budget |

## Dependency spine

```
P1-01 → P1-02 → P1-04 → P1-06 → P1-07 → P1-08
P1-03 → P1-05 ─┘
P1-04 → P1-05
P2-01 → P2-02 → P2-03
P3-01 → P3-02 → P3-03 → P3-04 → P3-05 → P3-06
P1-06 → P4-01 → P4-02 → P4-03 → P4-04
P4-03 + P5-01 + P5-02 → P5-03 → P5-04/P5-05
P5-03 + P6-* → P7-01 → P7-02 → P7-03 → P7-04
P8-01 → P8-02/P8-03
P9-01 → P9-02 → P9-03/P9-04/P9-05
P3-05 + P10-01 → P10-02; P6-* → P10-03 → P10-04 → P10-05
all → P11-01 → P11-02 → P11-03 → P11-04
```

## What this backlog deliberately does not do

- It does not add tasks to the hourly migration backlog.
- It does not assume 79 agents. Roles are configurations and services; one
  workflow runs one job at a time.
- It does not schedule a purchase. Every paid step is an owner action.
- It does not promise a date. Sizes are effort, not calendar.