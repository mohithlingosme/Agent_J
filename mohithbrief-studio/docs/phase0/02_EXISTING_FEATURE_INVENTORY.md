# 02 — Existing-feature inventory

**Phase 0 deliverable 2 of 13.** What LexBrief can already do today, mapped to the
MohithBrief Studio specification (§4 pages, §6 agents, §7 state machine, §8 data
model). Status values: **Working** (implemented and documented/tested), **Partial**
(some capability exists, spec needs more), **Missing** (no implementation found).

Method: read `README.md`, `docs/OVERVIEW.md`, `docs/RUNBOOK.md`, module names and
docstrings in `C:\LexBrief\lexbrief\`, live DB table list (read-only), and the
owner-session observations recorded 2026-12-16. No claim below is based on an
unread file where a gap is asserted.

## 1. Spec §4 pages

| Spec page | Existing LexBrief assets | Status | Gap to close |
| --- | --- | --- | --- |
| 4.1 Dashboard / Home | Morning dashboard in `lexbrief/admin/panel.py` (pending review, Instagram packs, YouTube packs, published, free RAM, last backup, banners, jobs, logs) | **Partial** | No newsroom status summary, discovery-today, campaigns in production, awaiting approval, scheduled publications, provider health summary, budget/usage panel, goal progress, workflow failure roll-up, or **Start Newsroom Run** control. Live-vs-demo labelling absent |
| 4.2 Research and Intelligence | 13 registered scrapers (RSS/HTML, date extraction, raw-store, backups, health); processing cleans/dedupes/clusters into events; `dossiers` table exists; source registry in `scraper/registry.py`; `source_health` table | **Partial** | Sources configurable in DB (add/edit/disable, category, reliability)? Not present — registry is code. No explainable 7-factor topic score with weights; no editorial-risk independent field; no hold/reject/save workflow on topics; no entity extraction table; no UI page |
| 4.3 Ideation and Editorial Planning | Prompt templates mention angles? Not found as a stored entity; no `ideas` table | **Missing** | Multiple angles per topic with all listed fields; editor selection → campaign creation |
| 4.4 Research Dossier | `dossiers` table; evidence ledger (`evidence_claims`, `citations`, `evidence_links`, `verification_reports`); identifier validator (case names, sections, citations, quotes, URLs must exist in stored sources); CLI `evidence.cmd report/identifiers/claims/status` | **Partial → strong core** | Dossier fields per spec (publisher, doc type, retrieval ts, publication vs event date, reliability, contradictions, unresolved questions, legal provisions) not all modelled; no dossier UI; evidence backfill is manual (`evidence.cmd backfill`) after brief generation |
| 4.5 Script Studio | Brief generation (headline, lead, what happened, why it matters, key points, caveats, sources); Instagram pack (caption, hashtags, alt text, 4 card types); YouTube weekly/on-demand outline (titles, hook, chapters, outro, description, tags); content versions + owner feedback tables | **Partial** | No website-article long form, YouTube documentary script, Shorts script, LinkedIn post/carousel, Reel script, IG carousel outline, Facebook adaptation, X thread, Threads post, newsletter draft; no side-by-side version diff UI; no per-claim supported/review/omitted view |
| 4.6 Documentary Production Studio | `video/` package: storyboard into 3 shapes, scene frames via local renderer, WebVTT/SRT subtitles, FFmpeg plan/assembly (reports `unavailable`), preview page, project store, local tool detection | **Partial** | No voice-over/TTS provider abstraction, no licensed footage/music libraries, no maps/timelines/charts beyond local cards, no thumbnails pipeline integrated to video, no Remotion renderer, no dedicated render worker process, no QC report, no working MP4 export (FFmpeg absent) |
| 4.7 Assets and Media Library | `media_assets` table, `creative/library.py`, provenance/licence metadata, local SVG→PNG studio, templates; creative CLI `library`, `incoming` | **Working → Partial** | Needs visual Studio page (panel has a studio card surface), campaign association, search/filter/preview UI parity; video exports and voice-overs not yet asset types |
| 4.8 Publishing and Scheduling | `distribute/` ledger (`publications`), `publish_controls` (master pause + per-channel unattended opt-in with reason), policy-guarded HTTP transport, advisories for timeouts/rate limits/quotas, adapters for website (Cloudflare Pages Direct Upload), YouTube, Instagram, ready packages for LinkedIn/RSS, idempotency keys, mark-as-posted, CLI + Channels panel page | **Working → Partial** | Content-version freeze reference on approval is partial (verification report stored; no content hash freeze record). No scheduler for future publication times beyond manual/opt-in ship; LinkedIn/Threads/X/Facebook adapters are package-only/manual; no official credentials on this machine (`out 0`); retry-policy checks on timeout exist in transport — verify coverage per adapter in Phase 6 |
| 4.9 Analytics and Growth | `analytics_observations` with `source` CHECK (`api`/`manual`/`imported`), snapshots, reports with minimum-n gate, source health, Search Console adapter, editorial learning proposals with owner approve/reverse, CLI + panel page | **Working → Partial** | No per-metric source timestamp/formula display UI per spec; no campaign/format/pillar comparison page in Studio; goal integration absent; missing metrics rule is already honoured (`not_connected` rather than zero) |
| 4.10 Goals and KPI | — | **Missing** | Whole module: goals, measurements, history, outcome vs operational split, seeded unset/demo values only |
| 4.11 Brand Studio | `editorial_profiles` / `editorial_feedback` / `profile_proposals` exist for the learning loop; brand data is currently in prompt config/code | **Missing** | Brand profile, pillars + allocations, series, audience segments, rules, templates, tokens, logo assets, per-platform rules — DB-backed and editable |
| 4.12 AI Agent Management | `providers` registry with honest states, `agent_runs`, `provider_calls`, `budget_ledger`, model prices, policy engine, evaluation harness | **Partial** | No agent registry (name/role/enabled/model/prompt version/tools/permission scope), no per-agent permission boundary enforcement, no UI page, no evaluation results linked per agent |
| 4.13 Knowledge Base | Dossiers, evidence claims, citations, verification reports, content versions, editorial profiles stored in SQLite | **Partial** | No unified knowledge store, no semantic retrieval (no pgvector / embeddings), no access controls, no links back to evidence in a KB UI |
| 4.14 Settings and Integrations | `.env`-driven config (`config.py`), provider registry/catalogue + `providers.cmd`, credentials readiness (`distribute/credentials.py`), admin panel pages for providers/policy | **Partial** | No form-based settings for all provider classes; secrets come from env / ACL-protected files — not encrypted in DB nor Credential Manager/DPAPI; no server-side `.env` import with masked display, no "test connection" per integration, no safe `.env.example` export UI |
| Login / auth | PBKDF2-SHA256 600k, TOTP, lockout (5 fails/15 min), 30-min idle/8-h max sessions bound to client address, CSRF tokens, `127.0.0.1:8790` only, single super-admin | **Working** | Single-user only; no roles/workspaces |
| Backup / restore | `backup.py`, `restore.py`, restore drill/ensure, off-disk snapshot of admin secret (`restore.cmd snapshot/verify`) | **Working** | — |

## 2. Spec §6 agents (as scoped services)

| Agent | Nearest existing code | Status |
| --- | --- | --- |
| Researcher | `scraper/`, `processing/pipeline.py` | Partial — deterministic fetching, no scoped contract or permission boundary |
| Verifier | `evidence/` ledger, `identifiers.py`, `report.py` | Strong core; not packaged as an agent with validated I/O contract |
| Strategist | none (clustering only) | Missing |
| Editor | brief generation prompt (`ai/prompts.py`), review flow | Partial |
| Writer | `ai/generator.py`, `social/instagram.py`, `social/youtube.py` | Partial — no multi-format content contracts |
| Designer | `creative/` local renderer, templates | Partial |
| Video Producer | `video/` storyboard/frames/assembly | Partial — no TTS, no render worker |
| Publisher | `distribute/ship.py`, adapters, controls | Working core, approval-bound via publish flow |
| Analyst | `analytics/` store, reports, learning | Partial — no agent-level permission scoping |

None of these currently return *validated structured contracts* uniformly, and no
agent has an enforced permission scope beyond what the surrounding module does.
Prompt versioning exists in `ai/prompts.py`; cost/model tracking exists in
`provider_calls`, `agent_runs`, `budget_ledger`.

## 3. Spec §7 campaign state machine vs existing lifecycle

Existing: `lexbrief/content/lifecycle.py` defines **17 states**:
mainline `idea → researching → verified → drafting → editing → seo_ready →
creative_ready → approval → scheduled → published → analysing` and exceptions
`failed`, `deferred`, `rejected`, `correction_required`, `cancelled`, `archived`,
with an explicit transition table asserted at import.

Spec: campaign-level `DISCOVERED → SCORED → RESEARCHING → RESEARCH_VERIFIED →
EDITORIAL_READY → DRAFTING → CONTENT_GENERATED → MEDIA_PRODUCTION →
QUALITY_CHECK → CAMPAIGN_READY → AWAITING_CAMPAIGN_APPROVAL → APPROVED →
SCHEDULED → PUBLISHING → PUBLISHED → ANALYTICS_COLLECTION → COMPLETED` plus
`ON_HOLD, REJECTED, NEEDS_CORRECTION, RETRY_PENDING, FAILED, CANCELLED, ARCHIVED`.

**Finding:** they are different machines at different granularities. The existing
machine governs a *content item*; the spec machine governs a *campaign* (a bundle
of items, media, platforms, schedule). Phase 1 should introduce a `campaigns`
state machine as specified (pure module, explicit edges, audit trail, approval
freeze/token), and keep the item lifecycle as the execution detail beneath it,
with a documented mapping. Do not rename/break the existing 17-state machine — it
is heavily tested and referenced by the evidence and distribution layers.

## 4. Spec §8 core data model vs existing tables

| Spec entity | Existing table | Note |
| --- | --- | --- |
| research_sources | — (code registry) | create |
| discovered_topics / topic_entities | events / articles (partial) | extend / create |
| research_dossiers | `dossiers` | extend |
| source_documents | `articles` (partial), raw store on disk | extend or link |
| claims / claim_evidence | `evidence_claims`, `citations`, `evidence_links` | reuse |
| counterarguments | — | create |
| campaigns / campaign_approvals | — | create |
| content_items / content_versions | `content_items`, `content_versions`, `content_states` | reuse; add approval freeze hash |
| scripts / scenes | `video_projects`, `video_scenes` (scenes only) | add scripts table for multi-format drafts |
| media_assets / asset_licenses | `media_assets` (+ licence fields) | extend |
| brand_templates / brand_profiles / pillars / series / rules / audience_segments | — | create |
| social_accounts | — | create (credential refs only) |
| provider_credentials / secret refs | env + ACL files | create DPAPI-backed store; DB holds reference only |
| publish_jobs / publication_records | `publications` | extend or map |
| analytics_snapshots | `analytics_snapshots`, `analytics_observations` | reuse |
| goals / goal_measurements | — | create |
| experiments | — | create (or defer) |
| provider_usage | `provider_calls`, `budget_ledger`, `model_prices` | reuse |
| audit_logs | `data/logs/actions.jsonl`, `actionlog.py` | reuse, consider DB mirror for queryable trail |
| workflow_runs | `runs`, `jobs`, `agent_runs` | reuse + add studio workflow run wrapper |

Existing tables that have no spec counterpart but must be preserved: `articles`,
`events`, `event_sources`, `briefs`, `runs`, `jobs`, `providers`, `provider_calls`,
`seo_records`, `source_health`, `editorial_feedback`, `editorial_profiles`,
`profile_proposals`, `video_projects`, `video_scenes`, `media_assets`,
`publish_controls`, `budget_ledger`, `model_prices`, `schema_migrations`, `meta`.

## 5. Summary

- **Working cores to reuse without rewrite:** evidence ledger + identifier
  verification; content item lifecycle; distribution ledger + master pause +
  unattended opt-in; analytics provenance store + reports + learning loop; backup /
  restore / drill; admin auth; budget ledger v6; policy engine; provider registry.
- **Needs extension:** dossiers, media library, video engine (TTS, worker, FFmpeg),
  analytics presentation, settings/integrations, agent registry, dashboard.
- **Needs to be built:** brand studio data, explainable topic scoring, ideation,
  campaign aggregate + approval freeze, multi-format Script Studio, goals/KPIs,
  knowledge base with retrieval, secrets vault, Studio UI pages, **Start Newsroom
  Run** workflow orchestrator.
