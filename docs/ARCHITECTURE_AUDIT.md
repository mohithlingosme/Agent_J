# Architecture audit — LexBrief as the foundation of Mohith's Brief (Phase 0)

Measured from the repository at `C:\LexBrief` on **2026-12-11**. This is the
"inspect before modifying" deliverable required by §9 and §25 of the platform
brief. Companion documents:
[`HARDWARE_AUDIT.md`](HARDWARE_AUDIT.md),
[`DATABASE_MIGRATION_PLAN.md`](DATABASE_MIGRATION_PLAN.md),
[`ZERO_COST_PROVIDER_PLAN.md`](ZERO_COST_PROVIDER_PLAN.md),
[`IMPLEMENTATION_PLAN.md`](IMPLEMENTATION_PLAN.md).

## 1. What is actually there

| Measure | Value |
| --- | --- |
| Python modules | 70 files, **14,629 lines** under `lexbrief/` |
| Tests | 30 files, **6,122 lines**, **268 test functions**, all passing at last run |
| Admin panel | `lexbrief/admin/panel.py` (803 lines), **28 routes**, 10 templates |
| Database | SQLite schema **v4**, 6 tables, 30 MB + 4 MB WAL |
| Corpus | **2,491 articles**, **2,239 events**, **131 multi-article events** |
| Briefs | **34 rows** (29 `ok`, 5 `error`); **32 pending, 2 published** |
| Domains | business 1,238 · law 466 · technology 330 · finance 280 · ai 177 |
| Sources | 13 modules in `lexbrief/scraper/sources/`, auto-registered in `registry.py` |
| Config | `lexbrief/config.py`, **29 `LEXBRIEF_*`/`OLLAMA_*` variables**, `Settings.from_env()` |
| Hard limits | `MODEL` and `MAX_CONCURRENT_JOBS = 1` are code constants, deliberately not settings |
| Desktop | `LexBrief.exe` (C# WinForms) + `lexbrief/admin/desktop.py` lifecycle, 7 tests |
| Docs | `README.md`, `docs/RUNBOOK.md` (9 sections), `docs/pipeline.md`, `docs/scrapers.md`, `docs/OVERVIEW.md` |

Content state worth noting: only **34 of 2,239 events have ever been briefed**, and
109 multi-article events have no successful brief. The bottleneck is not discovery,
it is model throughput at one call per event on 2 cores. Any plan that adds more
model-consuming stages without queueing and prioritising them will make this worse.

## 2. The brief's §9 "preserve" list, verified

| Required to preserve | Exists | Where |
| --- | --- | --- |
| RSS ingestion, HTML extraction | yes | `scraper/rss.py`, `scraper/html.py`, `scraper/extract.py` |
| Source allow-list | yes | `scraper/registry.py` (`SOURCES`, `DOMAIN_SOURCES`) |
| Cleaning, boilerplate removal | yes | `processing/text.py` |
| Deduplication | yes | unique `url` and `content_hash` in `storage/schema.py` |
| Event clustering | yes | `processing/events.py` (deterministic, documented thresholds) |
| Two-stage AI, fact extraction, brief generation | yes | `ai/prompts.py` (`extract-v3`, `brief-v3`), `ai/generator.py` |
| Pending approval workflow | yes | `briefs.publish_status`, `publishing.py`, panel `/cms/<id>/approve` |
| SQLite database, Markdown exports, daily index, RSS feed | yes | `data/lexbrief.db`, `pipeline_cli.py`, `feed.py` |
| Social content folders | yes | `data/social/instagram/.../ready`, `data/social/youtube/<week>/ready` |
| Audit logs | yes | `actionlog.py` → `data/logs/actions.jsonl` |
| Run reports | yes | `data/reports/{journalist,pipeline,scraper,evaluation}/` |
| Backups and recovery | yes | `backup.py` (last 14), `scripts\publish.cmd backup` |

Nothing in that list needs to be rewritten. It needs to be **relabelled and
extended**: the same `briefs` row becomes one content type inside a larger
`content_items` lifecycle.

## 3. Reuse map — the 25 requested modules against what exists

Legend: **E** = exists and works · **P** = partial, extend · **N** = new build ·
**X** = blocked on something the brief must decide.

| # | Requested module | Existing base | Status | Gap |
| --- | --- | --- | --- | --- |
| 1 | Central Control Room | `admin/panel.py` dashboard | P | needs lifecycle columns, queue view, provider status |
| 2 | Source Intelligence | `scraper/registry.py` + `docs/scrapers.md` | P | no per-source health/reliability record |
| 3 | News Intelligence | `processing/`, `storage/repo.py` | E | corpus already ingested and clustered |
| 4 | Research Workspace | nothing | N | dossiers, source lists, documents — new tables + pages |
| 5 | Evidence / Fact-Checking | `context_json` + caveats in briefs | P | claims are inside one JSON blob, not a queryable ledger |
| 6 | Editorial Studio | `pipeline_cli.py`, `publishing.py`, panel | P | brief only; no long-form, no versions, no alternatives |
| 7 | Editorial Memory | nothing | N | needs versioned profile + feedback capture |
| 8 | SEO Studio | nothing | N | slugs/meta are absent; exports carry no SEO fields |
| 9 | Image / Creative Studio | `social/images.py`, `social/instagram.py` | P | one provider (Perchance), blocked by Turnstile, no registry |
| 10 | Thumbnail Studio | YouTube pack text ideas | N | no real image composition yet |
| 11 | Infographic / Visualisation | nothing | N | needs Pillow/matplotlib chart + diagram renderer |
| 12 | Video Production Studio | `social/youtube.py` (script only) | N | needs storyboard, assets, narration, FFmpeg assembly |
| 13 | Social Media Studio | instagram + youtube packs | P | no LinkedIn, no carousel, no reel adaptation |
| 14 | Publishing Management | `publishing.py`, `deploy.py` | P | website deploy only; platform uploads are manual |
| 15 | Content Calendar | nothing | N | needs schedule model |
| 16 | Analytics and Intelligence | nothing | N | no platform data collection |
| 17 | Audience / Community | nothing | N | depends on 16 |
| 18 | Media and Asset Library | `social/` folders | P | files exist but are unindexed, not by content ID |
| 19 | Content Knowledge Base | `articles.raw_json`, exports | P | queryable but not curated |
| 20 | Automation / Job Queue | `admin/jobs.py` `JobManager` | P | in-memory only — jobs do not survive a restart |
| 21 | Model and Provider Manager | `ai/client.py`, `config.py` | P | one fixed model, no registry, no provider table |
| 22 | Evaluation and Quality Centre | `evaluation.py` + golden set (10 cases) | P | briefs only, needs article/video criteria |
| 23 | Security and Audit Centre | `admin/auth.py`, `actionlog.py` | P | strong auth; no cost policy, no rights register |
| 24 | Backup and Recovery Centre | `backup.py` | P | DB only, same disk, no restore command |
| 25 | Cost and Resource Manager | RAM gate in `ai/client.py` | N | no ₹0 policy object, no provider spend ledger |

**Read of this table.** Nine of twenty-five modules already exist in usable form and
another ten are extensions of working code. Only about six are genuinely new. The
expensive new capabilities are all in rows 9–18 and they are gated on things the
hardware audit says are not yet on the machine (FFmpeg) or on services the ₹0 rule
may not allow (hosted video).

## 4. The 79 agents, honestly

§7 of the brief already gives the answer: *"Implement these as logical skills, not
79 separate applications or processes."* On 2 cores with one model slot, 79 agents
would be 79 sequential model calls per story — roughly 3–7 hours of CPU per article
at measured brief-generation rates, which is worse than the current 2-briefs-per-day
throughput.

The right shape is **stage families** that share one prompt-versioned contract and
run through the existing `ai/client.py` lock:

| Family | Absorbs | Realistic call count per story |
| --- | --- | --- |
| Discovery | topics 1–9 | 0 (deterministic clustering + rules) |
| Research | 10–19 | 1 (extraction, already exists as `extract-v3`) |
| Verification | 20–29 | 0–1 (mostly deterministic checks; model only for conflicts) |
| Writing | 30–44 | 1–2 (brief-v3 exists; long-form is a new version) |
| SEO | 45–52 | 0–1 (deterministic slugs/meta first, model only for titles) |
| Creative | 53–61 | 1 (prompt/alt-text; graphics are code, not model) |
| Video | 62–71 | 1 (script/storyboard in one structured call) |
| Distribution & learning | 72–79 | 0–1 (feedback summariser) |

That is **4–7 model calls per story instead of 79**, and most of them are the same
call the pipeline already makes. Several requested "agents" should be plain
validators with no model at all — word budgets, slug rules, broken links, duplicate
headlines, licence presence — which is what `evaluation.py` already does for style.

## 5. Conflicts to resolve before Phase 1

These are contradictions between the platform brief and the system as it runs today.
They need an owner decision, not an assumption from me.

**5.1 Automatic publishing vs the standing rule.** The brief's §18 asks for
scheduling, automatic upload and auto-publish for "routine content" once enabled.
Your repeated instruction on this project has been *"nothing is published until I
explicitly approve it"* and *"no automatic posting to social platforms"*, and the
current code has no upload path at all — only `ready` folders and a manual
"mark as posted". Recommendation: keep explicit approval as the default and, if
automation is wanted later, add it as an opt-in per platform with a master pause,
never enabled by default.

**5.2 Renaming.** `LexBrief` is a package name (`import lexbrief`), a CLI name, an
exe, a scheduled task and a database file. "Mohith's Brief" is the *publication*,
not the code. Recommendation: keep the `lexbrief` package and DB, add a display
name setting, and only rename UI headings and docs.

**5.3 Where the ₹0 policy lives.** The brief wants a config block
(`AI_BUDGET_INR=0`, `ALLOW_PAID_*=false`). Today the model is a non-configurable
constant. Recommendation: a single `policy.py` module read by *every* outbound
adapter (Ollama, image, video, publishing) that refuses non-allow-listed hosts,
with a test that a paid-shaped endpoint raises. This is enforceable; a `.env` flag
alone is not.

**5.4 Free hosted video is the weakest link.** The named Spaces are third-party or
queue-limited, and the ₹0 rule forbids card-based fallbacks. Until the provider
research returns, treat video as: **script + storyboard + locally rendered graphics
and narration**, with cloud clips as an opportunistic add-on that the system queues
rather than fakes. If verification shows no legitimate card-free API, the honest
deliverable is a ready-to-upload package plus a documented manual generation step —
which is exactly what §18 already permits.

**5.5 Scale of the UI.** §20 asks for ten dashboard areas with no placeholders.
Rendering that in Flask on this machine is fine (templates are cheap); the cost is
in **data collection**, and much of §19's analytics requires platform APIs with app
review. Recommendation: build the pages against real local data only, and show an
explicit *needs connection* state instead of invented numbers — the brief itself
demands that (§14 "never fabricate", §28 rule 10).

**5.6 Database.** Schema v4 has no concept of a dossier, claim, asset, revision or
publication. §21 requires controlled migrations and preserving the existing DB.
Migration plan is in [`DATABASE_MIGRATION_PLAN.md`](DATABASE_MIGRATION_PLAN.md); it
is additive only, no table is rebuilt, and `briefs` keeps its immutability guard.

## 6. Defects that should be fixed before any new feature

Carried from the hardware audit, ordered by damage:

1. **Start the Windows Time service.** A skewed clock silently breaks TOTP login —
   which is the login problem you hit today — and corrupts every timestamp.
2. **Make locks survive PID reuse** (`locks.py`), and reconcile `running` rows whose
   process is gone, so the pipeline and the dashboard tell the truth.
3. **Stop killing the scheduled run.** `WakeToRun=False` plus a console `cmd.exe`
   task on a laptop that sleeps explains 78 dead runs and LastTaskResult
   `0xC000013A`. Options: run detached, or accept and mark the row `abandoned`.
4. **Persist the job queue.** `JobManager` is in-memory, so a panel restart loses
   queued image/video jobs — incompatible with the brief's "persistent pending jobs".
5. **Trim `data/raw_backups` (312 MB) and add a restore command.**

Items 1–3 touch the running system and are small, testable changes; they are the
natural first implementation step after this audit.

## 7. Untouchable constraints

Carried forward from every previous phase, unchanged by this brief:

- One model call at a time. `MAX_CONCURRENT_JOBS = 1` stays.
- 8 GB RAM. Free-RAM check before every model call; defer, never crash.
- Briefs start `pending`; publishing happens only on explicit owner action.
- Rejected briefs are deleted and their event is tombstoned, not regenerated.
- The admin panel stays localhost-only, single super-admin, PBKDF2 + TOTP + CSRF +
  strict CSP.
- No cloud AI API, no paid endpoint, no invented quota figures, no fake success.
- Stdlib-first, offline-first; new dependencies only when a phase genuinely needs
  them (FFmpeg for video is the only near-certain one).
- Existing tests keep passing at the end of every phase.
