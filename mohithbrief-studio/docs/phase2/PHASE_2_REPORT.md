# Phase 2 report — Research intelligence

Date: 2026-12-16. Status: implemented and tested on temporary databases; live database not migrated by this work; no commits made (owner commits).

## What was implemented

- **MB2-01 Research sources DB-backed** (`lexbrief/studio/research.py`): `research_sources` table with add/edit/disable, category, pillar, reliability (`primary`/`high`/`medium`/`low`/`unrated`), active flag. `seed_sources()` imports the 13 existing scraper-registry sources once (kind `rss` kept, `html` kept as `html`), marking them `is_default = 1` and mapping their domain to a pillar; re-seeding is a no-op and never overwrites owner edits. URLs are canonicalised (utm/fbclid/gclid/etc. removed, fragment stripped) and must pass the netguard syntax check. Duplicate URLs are refused.
- **MB2-02 SSRF-safe URL guard** (`lexbrief/studio/netguard.py`): `check_url()` restricts to http/https, rejects userinfo, non-80/443 ports, localhost/`.internal`/`.local`/`.localdomain`/`.lan`/`.home.arpa` names, and any literal or DNS-resolved address that is not globally routable (loopback, RFC1918, link-local, CGNAT, multicast, reserved, unspecified; IPv4-mapped IPv6 is unmapped first). `fetch()` follows redirects manually (max 3) and re-checks every hop, caps response size (default 1,000,000 bytes) and timeout (default 5 s), and refuses non-text content types. Injectable resolver and session for tests.
- **MB2-03 Discovery intake** (`record_discovered`, `parse_feed`, `collect_from_source`): stores `discovered_topics` with `published_at` and `event_date` kept separate (event date is never copied from publication date), canonical URL and `url_hash`, `content_hash`; dedupes by URL hash (`duplicate_url`), content hash (`duplicate_content`) and topic id. Entity extraction fills `topic_entities` for organization, person, case, statute and location (heuristic gazetteer/pattern extraction, canonical names, deduplicated). RSS 2.0 and Atom feeds are parsed with stdlib ElementTree (namespaces ignored, malformed XML refused). `collect_from_source()` fetches through the netguard, records items, counts created/duplicates/skipped, updates `last_fetched_at` only after a successful fetch, and audits `research.source.fetched`. HTML sources are manual-only (honest refusal message for automatic fetch).
- **MB2-04 Explainable scoring** (`lexbrief/studio/scoring.py`): weights v1 — brand_fit 0.20, source_quality 0.20, timeliness 0.15, audience_interest 0.15, originality 0.15, platform_suitability 0.10, production_feasibility 0.05 (sum 1.00). Each component stores `{value, explanation, basis}`; breakdown stores weight, value, weighted, basis, explanation. Timeliness uses `published_at` only (never retrieved time or event date); no publication date yields a low score with the explanation "no usable publication date recorded". Source quality follows source reliability (primary 95, high 90, medium 70, low 40, unrated 50). Owner overrides are recorded with basis `owner_override` and audited. **Editorial risk (`unrated`/`low`/`medium`/`high`) is stored separately and never changes the total** (tested: same total for low and high risk). Score/override/risk changes write audit rows (`research.topic.scored`, `research.topic.rescored`).
- **MB2-05 Research page** (`/studio/research`, `studio_research.html`): source list with enable/disable and "Fetch now" (RSS, active), add/edit source form, "Load default sources" empty-state action; topic filters by pillar, status, minimum relevance, source quality, publication date range; per-topic score total, editorial risk badge, expandable score breakdown, rescore form, and decision form (Save / Send to research / Hold / Reject) with reason; reject and hold require a reason; decisions persist actor, reason and timestamp in `detail_json.decisions` (last 50) and are audited. Empty-state text present when no sources or no topics. Every control labelled; no inline style/script; no positive tabindex.
- **Studio JSON API additions** (`/studio/api`): `GET /research/sources?active_only=`, `POST /research/sources/seed`, `POST /research/sources`, `POST /research/sources/<id>/toggle`, `GET /research/topics` (same filters), `POST /research/topics/<id>/decision`, `POST /research/topics/<id>/score`, `POST /research/sources/<id>/fetch`. Contract tests cover success, validation errors (400/422), missing resource 404, no-CSRF 400, and forbidden extra fields.
- **Nav**: Research link added to `base.html` between Newsroom and Brand.

## Files and database changes

- New: `lexbrief/studio/netguard.py`, `lexbrief/studio/research.py`, `lexbrief/studio/scoring.py`, `lexbrief/admin/templates/studio_research.html`.
- Edited: `lexbrief/studio/web.py` (research routes), `lexbrief/studio/api.py` (research models + routes), `lexbrief/admin/templates/base.html` (nav link), `lexbrief/studio/__init__.py` (docstring), `tests/test_studio_panel.py` (Phase 2 panel test + accessible-controls test).
- New tests: `tests/test_studio_netguard.py` (8 test functions, heavily parametrized), `tests/test_studio_research.py` (14 test functions).
- Database: uses existing v7 tables (`research_sources`, `discovered_topics`, `topic_entities`, `topic_scores`, `audit_logs`). No schema change in Phase 2. No live database touched.

## Tests executed and results

- Targeted Phase 2 run: `tests/test_studio_research.py tests/test_studio_netguard.py tests/test_studio_panel.py` → **61 passed** (before the final accessible-controls panel test was appended).
- After appending `test_studio_pages_have_accessible_controls` and updating the package docstring, combined Studio + migration + admin regression run (17 files: 8 Studio, `test_migrations_v5/v6/v7`, 6 admin suites) completed with **0 failures and 1 skip** (the non-Windows DPAPI refusal skip).
- Netguard adversarial cases include: ftp/file/javascript/gopher schemes, userinfo URLs, ports 8080/22, localhost variants, `.internal`/`.local`, 127.0.0.1 and `127.0.0.1:8790`, 10.0.0.1, 172.16.0.1, 192.168.1.1, 169.254.169.254, 100.64.0.1, 0.0.0.0, `[::1]`, `[::ffff:127.0.0.1]`, `[fe80::1]`, metadata.google.internal, empty/oversized URLs, mixed public/private DNS answers; redirect to a private address refused; redirect cap; byte-cap truncation; binary content-type refusal.
- Research tests cover: seed idempotence and owner-edit preservation, source validation, duplicates, discovery date separation, dedupe reasons, entity extraction for all five types, score arithmetic (weights sum 1.0), override/rescore, risk independence, timeliness from publication date only, filter validation, decision reasons/history/audits, feed parsing (RSS + Atom + malformed), fetch success/duplicate/refusal/failure without touching `last_fetched_at`.
- A scratch accessibility audit script (`_a11y_check.py`) used during development was deleted; its checks live in `tests/test_studio_panel.py`.

## Integrations actually connected and verified

- None external. Automatic fetching was exercised only with injected fake fetchers in tests. No real network fetch against a live source was performed as part of the automated tests, and no social/publishing/TTS provider was connected.
- Default research sources (13) exist as DB rows only after the owner presses "Load default sources" or calls the seed endpoint; seeding does not fetch anything.

## Known limitations

- Entity extraction is heuristic (gazetteers + regex patterns); it is intentionally conservative but will miss unusual names and may include partial organisation names. No NER model is used (offline/stdlib constraint).
- HTML-kind sources (e.g. Live Law, Bar and Bench) are listed and toggleable but automatic fetch refuses them with a message; discovering from HTML listings is still a manual path (`record_discovered` via API) until a later phase.
- Only RSS 2.0 and Atom are parsed; other feed dialects (RDF/RSS 1.0) are not handled.
- Timeliness needs a recorded publication date; undated items score low by design and explain why.
- No screenshot/visual check of `/studio/research`; verification is HTML-level (labelled controls, no inline style/script, no positive tabindex).
- `test_studio_pages_have_accessible_controls` verifies the four Studio pages in this phase; later Studio pages must be added to it as they are built.

## Security and operational concerns

- Fetching user-supplied source URLs goes through `netguard.check_url` on save (syntax) and `netguard.fetch` at fetch time (DNS resolution + per-redirect recheck + byte/time caps).
- Feed content is untrusted text: titles/summaries are stored as plain text and rendered escaped by Jinja; summaries are length-limited in UI display.
- Decisions and scoring require the authenticated Studio session and CSRF token; API rejects missing CSRF with 400.
- Live DB still untouched; it will auto-migrate v6 → v7 on the next live entry point, so a verified backup should be taken before any live run.
- No commits made; working tree includes Phase 1 and Phase 2 changes awaiting owner commit (MB1-01).

## Remaining tasks for the next phase (Phase 3 — Verification and editorial)

- MB3-01 Auto claim backfill inside generation/approval path (closes B-01).
- MB3-02 Dossier extension: publisher, document type, retrieval timestamp, publication/event dates, reliability, contradictions, unresolved questions, legal provisions/case references, primary-source priority ordering for the legal pillar.
- MB3-03 Ideation: ≥3 angles per topic with the 12 required fields, Pydantic-validated, stored; selection creates a campaign.
- MB3-04 Campaign state machine (brief §7) as a pure module with explicit edges, audit per transition, exceptions incl. ON_HOLD, NEEDS_CORRECTION, RETRY_PENDING.
- MB3-05 Approval freeze: content version IDs + SHA-256 content hash + media refs + platform targets + disclosures + schedule; material edit invalidates approval.
- MB3-06 Enhanced-review hold on risk flags (legal, financial, criminal allegation, breaking, synthetic media).
- MB3-07 Prompt-injection hardening: external text wrapped as untrusted data, adversarial fixtures.
