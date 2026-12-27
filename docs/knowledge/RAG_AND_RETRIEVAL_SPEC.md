# RAG and Retrieval Specification — LexBrief

Status: R0 baseline 2026-12-17; R3 implementation notes added 2026-12-17. Source: spec §6, §7, §8, §16.6, §23.1, §23.2, §23.5, §24 FR-009…FR-020, FR-025, §25.

R3 implementation (schema v11): `lexbrief/source_registry.py` (catalog of 18 sources with stream/tier/rights/method), `lexbrief/passages.py` (passage extraction with character offsets and page/paragraph anchors), `lexbrief/ingest.py` (conditional fetch, write-once raw store, document/version rows, fetch state), `lexbrief/retrieval.py` (hybrid context builder, traces, claim validation), `lexbrief/retrieval_eval.py` (deterministic offline evaluation). Tables: `source_registry`, `documents`, `document_versions`, `passages`, `fetch_state`, `retrieval_traces`. Evidence: `docs/evidence/r3/retrieval_eval.json`, `docs/evidence/r3/live_db_v11_migration.json`.

## 1. RAG is retrieval grounding, not training (§6.1, FR-020)

Adding judgments, statutes, articles or documentation adds retrievable documents to the corpus. It does not retrain or fine-tune the foundation model. No product text, UI or doc may claim training from ingestion.

## 2. Shared knowledge store (§6, FR-015)

One store serves all experts: `documents → document_versions → passages` with evidence claims linked to passages. Domain-scoped retrieval is a filter (domain, source tier, jurisdiction, date), not a second index. Existing base: `studio/knowledge.py` FTS5 over `knowledge_entries` (kinds dossier/claim/article/script/decision/lesson/note) with campaign/topic/kind filters; `articles` (3,551), `events` (3,190), `evidence_claims` (842). R3 adds the passage layer with character offsets and page/paragraph anchors. **R3 state:** `lexbrief/passages.py::extract_passages` emits paragraphs (and blank-line-separated headings such as "CHAPTER II", "Article 21", "12. Definitions") with 0-based `char_start`/`char_end` into the normalised text, `text_sha256`, 1-based `page_no` (form-feed pages) and `paragraph_no`; `verify_passage` re-checks bounds, slice equality and hash. Passages are stored in `passages` (schema v11) against `document_versions`.

## 3. Ingestion and change detection (§23.1)

`ingest_due_sources(now)`:
1. `registry.get_due_sources(now)`; policy check (`policy.can_fetch`) else `BLOCKED_POLICY`.
2. Fetch with conditional headers (`If-None-Match` from last ETag, `If-Modified-Since` from last modified), per-source timeout.
3. `304 / unchanged` → `record_success_without_ai` — **no model call** (FR-011).
4. transient failure → bounded retry with `Retry-After`; permanent failure → `mark_source_health(DEGRADED, error)` (FR-014 — a failed source never appears as healthy or no-updates).
5. Success → store raw bytes immutably keyed by `sha256` (`scraper/raw_store.py`) → parse metadata/text → if parser confidence < `source.minimum_confidence` route to manual extraction.
6. Canonicalise → exact/near-duplicate check → unchanged links observation; changed persists a new document version and emits `DOCUMENT_NEW_OR_CHANGED`.

Existing: 13 publisher connectors (`scraper/sources/*`), `raw_store` hash store, `analytics/sources.py` health. **R3 state (`lexbrief/ingest.py`):** `ingest_url(conn, *, source_id, url=None, stream=None, fetcher=None, …)` blocks sources that are inactive, restricted, manual_only or manual (`status="blocked"`, no fetch performed, no model call, audited once on status change). When fetchable it sends `If-None-Match`/`If-Modified-Since` from `fetch_state`; `304` or identical bytes → `status="unchanged"` with no new version and no model call. New/changed content stores raw bytes write-once under `<raw_root>/docs/<sha[:2]>/<sha>.bin`, writes `documents` + a new `document_versions` row (previous active version marked `superseded`), extracts passages, updates `fetch_state` (`next_check_at` via `backoff_seconds`: base max(60, poll), doubling per consecutive failure, capped at 604800 s) and audits `document.new`/`document.changed`/`document.status`. Extraction confidence is recorded (`plain` 1.0, `html_text` 0.75, `json_text`/xml 0.6); content types without an extractor (e.g. `application/pdf`) return `status="manual_required"` with `extraction_method` starting `unsupported:` and confidence 0.0, and write no document rows. `due_entries(conn, now)` lists sources due for the next check. Not yet wired: the original `ingest_due_sources(now)` sweep over the legacy connectors, `Retry-After` compliance per header, and stream tags on the legacy connectors (open; see roadmap).

## 4. Event clustering and dedup (§23.2, FR-012)

`cluster_document(document)`: candidates by exact identifier, normalised title, entities, ±date window → filter by document type and lifecycle → score similarity + shared evidence → attach to best candidate when ≥ `AUTO_LINK_THRESHOLD` and no conflict; create merge/split review when ≥ `REVIEW_THRESHOLD`; else new event. **An amendment, corrigendum, distinct court order or new legislative lifecycle event must never be collapsed as a duplicate** — legal document type and lifecycle are part of the filter. Existing: `processing/events.py`. R3 state: `documents.doc_type` and `document_versions.effective_from`/`effective_to` (superseded versions keep their row) exist and dedup in retrieval only collapses identical/contained passage text with `also_found_in`; legal type/lifecycle-aware clustering is not yet implemented (R4).

## 5. Hybrid retrieval and ranking (§6, §23.5, FR-016/017)

`retrieve_law(question, requested_date, jurisdiction)`:
1. Parse entities, sections and issue intent.
2. Allowed set: authority tier ≥ required, jurisdiction, validity interval contains `requested_date` (point-in-time), status not in `[SUPERSEDED_WITHOUT_HISTORY, INVALID_EXTRACTION]`, user permissions.
3. Lexical (full-text on exact terms/citations) + semantic (vector on concepts) over the allowed set.
4. Expand statutory and precedent relations from the hit set.
5. Rerank by authority, temporal fit, passage support, exactness.
6. Return source passages **with offsets and versions**.

Rules: FTS before vectors (§4.4); vectors and `pgvector`-equivalent index only when evaluation proves benefit; never return a passage without document version id, char offsets and retrieval trace (R3 `retrieval_traces`). The answer must cite retrieved passages only; unsupported claims are dropped or flagged.

**R3 state (`lexbrief/retrieval.py`):** `build_context(conn, query, *, requested_date=None, jurisdiction=None, min_tier=None, stream=None, doc_type=None, source_id=None, allowed_sources=None, k=8, max_chars=6000, embedder=None, trace=True)` (alias `search`). Hard filters: authority tier, jurisdiction, stream, doc_type, source_id, allowed set (`allowed_sources=[]` abstains), and point-in-time validity (version windows `effective_from`/`effective_to` containing `requested_date`; without a date only the current version is searched). Lexical scoring runs on the SQLite FTS5 index `passage_fts`, created on demand by `rebuild_fts`/`sync_fts`; semantic scoring is disabled unless an embedder is injected (default 0.0). Score = 0.45 lexical + 0.15 semantic + 0.20 authority + 0.10 temporal + 0.10 exactness, with `score_breakdown` per result. Near-duplicate passages are collapsed with `also_found_in` provenance. Context is packed to `max_chars` (`context_truncated`, `truncated`). Each result carries passage/document/version ids, version number, document sha256, offsets, hashes, URLs and a `citation` string. Each call with `trace=True` writes a `retrieval_traces` row (`rtv_…`, filters, result ids, semantic flag); `get_trace`/`latest_traces` read them. `validate_claims(conn, claims)` rejects claims with no passage, an unknown passage, a quote not found verbatim in the passage, a passage not returned by the named trace, or an unknown trace. No match → `abstain=True`, `evidence_sufficient=False`, `insufficient_reason` and `ANSWER_POLICY` returned. CLI: `python -m lexbrief.retrieval --query … [--requested-date --jurisdiction --min-tier --stream --doc-type --source --k --max-chars --json]`, exit 3 on abstain. Not yet implemented: query parsing of citations/entities, relation expansion (statutory/precedent graph), default semantic vectors (evaluation-gated).

## 6. Retrieval evaluation (§25)

Metrics: recall@k on a labelled query set, exact-citation accuracy (citation text matches source passage), temporal correctness (law-as-at-date cases), jurisdiction purity, and "no-source → no-claim" rate. Golden set includes historical law-as-at-date cases (FR-017) and conflicting-source cases. Evaluation is deterministic and offline; it runs in the suite gate once built (R3). Passing threshold is recorded in R3 evidence and re-checked after any embedding/rerank change.

**R3 state (`lexbrief/retrieval_eval.py`):** `run_evaluation(write_evidence=None)` builds an in-memory corpus (mock fetcher, no network) and runs 12 labelled cases with k=4 plus one claim-validation case. Measured (`docs/evidence/r3/retrieval_eval.json`, 2026-12-17): `passed=True`, `failed_metrics=[]`; recall@4 0.975 (threshold 0.95), precision@4 0.9 (0.85), MRR 1.0 (0.95), nDCG@4 1.0 (0.95), citation_exactness 1.0, temporal_correctness 1.0, jurisdiction_correctness 1.0, tier_compliance 1.0, no_source_abstain_rate 1.0, answer_coverage 1.0, claim_validation_accuracy 1.0 (all thresholds 1.0); corpus: 19 sources, 5 documents, 6 versions, 25 passages, 13 traces, 2 unchanged events, 8 fetcher calls; `model_calls=0`, `network_calls=0`. Claim validation: 4 checked, 1 supported, 3 unsupported (rate 0.75). CLI `python -m lexbrief.retrieval_eval --out <file>` writes the report and exits 0 only when passed. Coverage note: the 12 cases are a synthetic golden set; a real-document labelled set is not yet built.

## 7. Source registry metadata (§7, FR-010)

Per source: id, name, base URL, stream (T/C/L/W), authority tier A/B/C, retrieval method (RSS/API/HTML/PDF/manual), rights/licence and robots status, cadence, timeout, `minimum_confidence`, health. Existing: `research_sources`, `source_health`, `scraper/registry.py`; tier and rights fields are added in R3. Coverage limitations are surfaced in the UI and never overclaimed (FR-031).

**R3 state (`lexbrief/source_registry.py`, table `source_registry`):** catalog of 18 sources — Tier A 7, B 8, C 3; by stream T 10, C 5, L 10, W 0; rights unreviewed 13, manual_only 5; methods RSS 10, manual 5, HTML 3. `sync_registry(conn, overwrite=False)` is additive and never resets owner rights unless `overwrite=True`; `set_rights(...)` records audited `source.rights` changes; `registry_report(conn)` measures total 18, active 18, fetchable 13, rights_pending_review 13, manual_only 5 (`ecourts`, `egazette`, `indiacode`, `sansad`, `supreme_court_india`), and joins the latest `source_health` row per source when present; `coverage_report(conn)` reports per stream and lists gaps (C: no Tier A primary-evidence source; W: no sources registered). CLI `python -m lexbrief.source_registry sync|list|report|coverage [--overwrite --stream --tier --json]`. The 5 manual-only sources need manual extraction into the store; rights review of the 13 unreviewed sources is owner action.

## 8. Gap summary (R0 baseline → R3 state)

| Capability | R0 status | R3 status |
|---|---|---|
| Shared store + FTS | partial (`studio/knowledge.py`) | `passages` + `passage_fts` (FTS5, built on demand); `studio/knowledge.py` unchanged |
| Passage offsets/anchors | gap (R3) | done (`lexbrief/passages.py`, `passages` table) |
| Vector/semantic retrieval | gap (R3, evaluation-gated) | hook only: semantic component active when an embedder is injected, default 0.0; no vector index |
| Conditional fetch / unchanged no-model | gap (R3) | done (`lexbrief/ingest.py`: `If-None-Match`/`If-Modified-Since`, 304/identical bytes → unchanged, 0 model calls); legacy connector sweep not wired |
| Tier/rights metadata | gap (R3) | done (`lexbrief/source_registry.py`, `source_registry` table, audited `set_rights`, coverage gaps) |
| Time-aware legal retrieval | gap (R3/R4) | point-in-time version windows in `build_context(requested_date=…)`; legal-type/lifecycle clustering open (R4) |
| Retrieval eval harness | gap (R3) | done (`lexbrief/retrieval_eval.py`, `docs/evidence/r3/retrieval_eval.json`, 11 metrics all above thresholds) |
