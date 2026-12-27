# Legal Intelligence Specification — LexBrief

Status: R4 implemented (2026-12-17); contract sections below are the design text and §13 records what was built and what remains. Source: spec §8, §17.3, §23.4, §23.5, §24 FR-021…FR-031, §25.

This is a core LexBrief subsystem. It monitors Indian legal and regulatory change, records actual lifecycle, links decisions/instruments to affected Acts and sections, produces verifiable legal briefs and triggers deduplicated watchlist alerts. It is **not** a generic news category and must not claim comprehensive national coverage where sources are unavailable (FR-031).

## 1. Monitored developments (§8.2)

Supreme Court judgments and orders; High Court judgments and orders; tribunal and appellate tribunal decisions; Bills introduced and their progress; assent and reservation events; Gazette publication; commencement notifications (full and partial/phased); amendments, substitutions, insertions, omissions; repeals and supersession; rules, regulations, schemes, notifications, circulars; regulatory directions and official orders; corrigenda and clarifications; subsequent judicial treatment (stay, review, appeal, modification, reversal, overruling, reference, following, distinguishing).

## 2. Legislation lifecycle (§8.3, FR-023/024)

Never conflate Bill, passed Bill, assented Act, Gazette publication and law in force.

```
BILL_INTRODUCED → HOUSE_PASSED → REQUIRED_HOUSES_PASSED → ASSENT_PENDING
→ ASSENT_RECEIVED → GAZETTE_PUBLISHED → COMMENCEMENT_SPECIFIED
→ PARTIALLY_IN_FORCE / FULLY_IN_FORCE
```

Other valid outcomes: `RESERVED, RETURNED, WITHDRAWN, LAPSED, AMENDED, REPEALED, SUPERSEDED, CORRIGENDUM_ISSUED`.

The exact transition depends on constitutional/statutory process and instrument type — do not apply a central-Bill state machine to every State instrument. Store these dates separately (never overwrite): introduction; passage by each House; assent; Gazette publication; appointed/commencement; section-specific commencement; repeal/effective; source retrieval date. **An Act without a verified commencement date is not "fully in force".** A part-commenced Act exposes commencement state per provision where the source permits (FR-024).

## 3. Judgment extraction contract (§8.4, FR-026/027)

Fields when available: case title, case number, neutral/reporter citation; court and jurisdiction; bench strength and judge names; **decision date separate from upload/publication date (FR-022)**; case type and procedural stage; parties and facts; issues/questions of law; statutes and sections considered; arguments if identifiable; holding and ratio; obiter if identifiable; operative directions and relief; concurring/dissenting opinions; earlier authorities considered; paragraph/page references; subsequent treatment status and verification date.

Missing fields use `unknown`, `not stated` or `not extracted` — never invented. OCR-derived text retains confidence and the original PDF (raw store sha256). Holding/paragraph refs carry passage offsets so a reader can open the source.

## 4. Precedential significance (§8.5, FR-028)

Assess: court and territorial jurisdiction; bench strength; decided vs merely discussed; holding vs obiter; majority vs dissent; final vs interim/procedural; follows/distinguishes/overrules/refers earlier authority; verified subsequent stay/review/appeal/modification/reversal.

Language and state rules enforced by tests: do not call every new judgment a landmark; **an appeal does not automatically stay a judgment**; **a High Court judgment does not bind all India**; a reference to a larger Bench is not a final ruling on the referred issue.

## 5. Statutory versioning and section diffs (§8.6, FR-025)

Each Act and subordinate instrument has a version timeline: original plus each amended version with exact source and commencement. Section-level diff classes: insertion, substitution, omission, repeal, definition change, schedule change, renumbering, consequential amendment, commencement-only change, corrigendum/correction. A comparison shows previous text, new text, amendment source, effective date and verification status. Old text is never silently overwritten; versions from different dates are never mixed.

## 6. Processing algorithm (§23.4)

`process_legal_instrument(document)`: classify instrument type → extract separate legal dates → extract lifecycle events → verify against primary source → for each event validate transition against jurisdiction rules → persist event **without overwriting history** → extract affected provisions → link provisions to Act versions → compute section diffs if source text sufficient → if material, trigger watchlist match and legal brief; else record non-material update.

## 7. Legal impact brief — 14 fields (§8.7, FR-030)

1. What happened? 2. Primary source and exact link. 3. Decision/publication/assent/commencement dates as applicable. 4. Instrument or case status. 5. Relevant Acts, rules and sections. 6. Earlier legal position, with source. 7. Exact change or clarification. 8. Judicial reasoning and operative effect. 9. Persons/industries affected. 10. Practical implications and compliance steps, where supported. 11. Pending commencement, implementing rules, appeals or unresolved issues. 12. Jurisdiction and precedential limitations. 13. Source citations and paragraph/page references. 14. Verification timestamp and human-review status.

Every field segment is labelled: **official text**, **extracted fact**, **AI explanation**, **editorial opinion**, **unresolved question**. Rendering and schema tests assert the labels exist.

## 8. Alerts (§8.8, FR-029)

Priority: **Critical** (commencement/compliance deadline, binding order with immediate operational consequence, verified urgent regulatory direction); **High** (significant SC/tribunal/regulatory development on a watched subject); **Normal** (relevant new judgment/amendment, no immediate action); **Informational** (Bill progress, consultation, draft rules, unconfirmed reporting). Dedup: a Bill passing another House is a new lifecycle event, not a duplicate; unchanged copies of a judgment are duplicates. New event triggers once; material lifecycle change triggers an update.

## 9. Time-aware retrieval (§23.5, FR-017)

`retrieve_law(question, requested_date, jurisdiction)` filters by authority tier, jurisdiction, validity interval containing the requested date, status not in `[SUPERSEDED_WITHOUT_HISTORY, INVALID_EXTRACTION]` and user permissions; combines lexical + semantic retrieval; expands statutory/precedent relations; reranks by authority, temporal fit, passage support, exactness; returns passages with offsets and versions. See `docs/knowledge/RAG_AND_RETRIEVAL_SPEC.md` §5.

## 10. Sources and cadence (§8.9, FR-021)

Per-source cadence configuration, suggested starting points (subject to source terms): SC official indexes 4–6 h where permitted; Gazette/central legislative 4–6 h; HC indexes 6–12 h; tribunals daily/source-specific; State legislation daily; saved Act/section comparison on new instrument + daily check. A failed source is a visible monitoring gap, never "no new law".

R3 registered 5 legal sources (`ecourts`, `egazette`, `indiacode`, `sansad`, `supreme_court_india`) in `source_registry`; all are `manual_only` and `rights_status = "unreviewed"`, so none is fetched live. R4 did not add new official connectors and no live legal source was fetched — the R4 pipeline runs on documents ingested through the R3 `ingest_url` path (mock fetchers in tests and evaluation).

## 11. Data (schema v12, R4)

Created by `lexbrief/storage/migrations_v12.py` (11 tables, 11 indexes): `legal_instruments`, `legal_dates`, `legal_instrument_versions`, `legal_provisions`, `section_diffs`, `judgment_extractions`, `precedent_treatments`, `watchlists`, `legal_alerts`, `legal_lifecycle_events` (append-only), `legal_briefs`. See `docs/requirements/DATA_AND_EVENT_CONTRACTS.md` §4 and §11. Unverifiable legal status is stored as `UNVERIFIED` (default) and watchlist classification keeps unverified events at Informational (stop condition §27.5).

## 12. R4 implementation state

- `lexbrief/legal.py` (2140 lines, 32 exports): instrument registration, date extraction (`extract_dates_from_text`, `parse_date`, `legal_dates`), lifecycle transition validation (`validate_transition`, 25 event types, separate legislative and judicial transition tables; unknown-event ValueError; duplicate same-House passage invalid; second distinct House → `REQUIRED_HOUSES_PASSED`), lifecycle events and current state, statute section extraction (`extract_statute_sections`), versions and section diffs (`classify_diff_class`, `compute_section_diffs`), judgment extraction (`extract_judgment`), precedent treatments (`record_treatment`, `list_treatments`), significance assessment (`assess_precedential_significance`; High Court `binds_nationwide=False`), and the end-to-end `process_legal_instrument(connection, document_id, …)` which returns `model_calls: 0` and is idempotent on reprocessing (unchanged judgment: `new_events=0`, `alerts=[]`, `brief=None`).
- `lexbrief/watchlists.py` (663 lines, 11 exports): idempotent watchlist create/update, stream/jurisdiction/keyword matching, priority classification (`classify_priority`, 4 priorities; unverified → Informational; commencement/deadline and stay → Critical), deduplicated alert emission (`emit_alerts_for_instrument`: `new` then `update` with `update_of`; sibling alerts in one batch never chain; same event re-emitted is skipped), `list_alerts`, `acknowledge_alert` (audited `legal.alert_acknowledged`), `alert_counts`.
- `lexbrief/legal_brief.py` (1020 lines, 10 exports): `build_legal_brief` (14 fields, five segment labels OFFICIAL TEXT / EXTRACTED FACT / AI EXPLANATION / EDITORIAL OPINION / UNRESOLVED QUESTION; a field with no grounded segment falls back to an UNRESOLVED QUESTION "Not established from the recorded source…"), idempotent per (instrument, event), `validate_legal_brief_fields`, `render_legal_brief` (Markdown, labelled segments), review workflow `set_brief_review` (unreviewed → in_review → reviewed/approved/rejected; status draft/needs_review/ready/withdrawn; audited `legal.brief_review`).
- `lexbrief/legal_eval.py` (1481 lines): deterministic offline evaluation, 9 scenarios (new_judgment, judgment_idempotency, high_court, appeal_and_stay, larger_bench_reference, legislative_change, full_commencement, bill_lifecycle, unverified_tier_b) with 82 checks and 6 metrics at threshold 1.0 (`judgment_field_accuracy`, `legal_state_accuracy`, `alert_accuracy`, `dedupe_accuracy`, `brief_schema_compliance`, `brief_label_compliance`). Evidence `docs/evidence/r4/legal_eval.json`: passed, `failed_metrics=[]`, all six metrics 1.0, `model_calls=0`, `network_calls=0`, `fetcher_calls=10`, `db_quick_check=ok`; corpus 8 instruments, 5 versions, 9 provisions, 3 section diffs, 3 judgment extractions, 3 treatments, 15 dates, 19 lifecycle events, 4 watchlists, 10 alerts, 11 briefs.
- Tests: `tests/test_migrations_v12.py`, `tests/test_r4_legal.py`, `tests/test_r4_watchlists.py`, `tests/test_r4_legal_brief.py`, `tests/test_r4_legal_eval.py` (32 tests); `scripts/release_gate.py` gate-critical globs include them.

## 13. Remaining limits

- No live official legal source is fetched: the 5 legal entries in `source_registry` are `manual_only` and `unreviewed`; official SC/HC/tribunal/Gazette/legislature connectors are not yet added (FR-021 stays Partial).
- Retrieval (`lexbrief/retrieval.py`) still applies point-in-time filtering on document version windows, not on `legal_dates`; wiring legal dates into `build_context` remains open (FR-017 stays Partial).
- The evaluation is a synthetic offline corpus; no real official judgment/Act PDFs are in the corpus (PDF extraction remains `manual_required` in `ingest.py`).
- Coverage limitations are carried in brief field 12 (`jurisdiction_and_limits`) and in `source_registry.coverage_report`; surfacing them in the panel/website UI is R7 (FR-031 stays Partial).
- FR-013 topic score: §7.6's 9-term formula is optional ("can be used"); `studio/scoring.py` keeps its 7-component v1 and is not aligned. `legal.process_legal_instrument` makes no model call (`model_calls: 0`).

## 14. R0 gap (historical)

At R0: FR-021 partial; FR-022…FR-031 gap. R4 closed FR-022…FR-030.
