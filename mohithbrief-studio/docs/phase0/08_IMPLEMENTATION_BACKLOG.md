# 08 — Ordered implementation backlog

**Phase 0 deliverable 8 of 13.** Proposed order follows brief §11 (Phases 1–9).
Sizes: S ≈ half a day, M ≈ 1–2 days, L ≈ 3–5 days on this 2-core laptop. Every
task names the evidence that closes it. No task starts until Phase 1 is
confirmed, and no task touches live data without a verified backup.

## Phase 1 — Foundation and Studio shell

| ID | Task | Size | Depends on | Done when |
| --- | --- | --- | --- | --- |
| MB1-01 | Baseline hygiene: owner commits v6 working tree (or confirms it), full suite run recorded with count and duration | S | owner | `git status` clean; suite summary line recorded in docs |
| MB1-02 | Schema v7 migration (additive): `brand_profiles`, `brand_pillars`, `editorial_series`, `editorial_rules`, `audience_segments`, `research_sources`, `discovered_topics`, `topic_entities`, `topic_scores`, `ideas`, `campaigns`, `campaign_approvals`, `workflow_runs`, `workflow_stages`, `agents`, `goals`, `goal_measurements`, `social_accounts`, `secret_refs`, `audit_logs`, `knowledge_entries` (+ FTS) | M | MB1-01 | migration idempotent, tested on a DB copy, `schema_migrations` = 7, existing tests unchanged |
| MB1-03 | Secrets vault (DPAPI via ctypes + `privatefile` ACL) with masked read, set, delete, rotate; DB stores references only | M | MB1-02 | unit tests; ciphertext file protected; no plaintext in logs/responses/tests |
| MB1-04 | Settings service + page: recognised-key `.env` import/export on server, masked display, "test connection" for each provider class, never overwrites unknown vars; regression test that env never reaches templates/JS | M | MB1-03 | tests for import/export/masking/unknown-key preservation |
| MB1-05 | Studio JSON API layer (Flask blueprints + Pydantic schemas + CSRF/auth reuse), `{ok,data,error}` envelope | M | MB1-02 | contract tests for success/validation/permission/error |
| MB1-06 | Studio UI shell: `/studio/*`, dark + violet design tokens, compact nav, responsive breakpoints, keyboard focus, empty/loading/error/disabled/success states, every control wired or visibly disabled with reason | L | MB1-05 | route tests + a11y check (labels, focus order) + screenshot |
| MB1-07 | Brand Studio data + CRUD: default brand, pillars 35/30/20/15 marked soft, voice rules, audiences, series, template registry | M | MB1-02, MB1-06 | seeds editable; tests assert soft-quota (no rejection by quota) |
| MB1-08 | Audit log mirror: hash-chained `audit_logs` table alongside JSONL | S | MB1-02 | tamper test detects edited row chain |
| MB1-09 | Dashboard Studio cards + **Start Newsroom Run** button that creates a workflow run row (stages registered, no fake progress) | M | MB1-05, MB1-06 | dashboard query tests; button test; live vs demo badge |

## Phase 2 — Research intelligence

| ID | Task | Size | Depends on | Done when |
| --- | --- | --- | --- | --- |
| MB2-01 | Research sources DB-backed (add/edit/disable, category, reliability, active flag) with code defaults seeded once; scraper registry reads DB | M | MB1-02 | tests; existing 13 sources preserved |
| MB2-02 | SSRF-safe URL guard (scheme allow-list, resolve-reject private/loopback/link-local, redirect recheck, size/time caps) used before fetching any user-supplied source URL | M | MB2-01 | adversarial URL tests |
| MB2-03 | Discovery feed: fetched articles → `discovered_topics` with publication date and event date kept separate; dedupe via existing hashes/clusters; entity extraction (org, person, case, statute, location) into `topic_entities` | L | MB2-01 | fixture tests; date separation test |
| MB2-04 | Explainable scoring: 7 weights (20/20/15/15/15/10/5) stored per topic with component explanations; editorial risk stored as independent field | M | MB2-03 | score arithmetic test; risk independence test |
| MB2-05 | Research page: filters (pillar, date, relevance, source quality, status), actions save / reject / hold / send-to-research, each persisted with actor + reason | M | MB2-04, MB1-06 | route + store tests, empty state text |

## Phase 3 — Verification and editorial

| ID | Task | Size | Depends on | Done when |
| --- | --- | --- | --- | --- |
| MB3-01 | Auto claim backfill inside generation/approval path (closes B-01) | S | MB1-01 | test: fresh brief has claims before first report |
| MB3-02 | Dossier extension: publisher, document type, retrieval ts, pub/event dates, reliability, contradictions, unresolved questions, legal provisions/case refs, primary-source priority ordering for legal pillar | M | MB2-03 | schema + service + UI read view tests |
| MB3-03 | Ideation: generate ≥3 angles per topic with the 12 required fields, Pydantic-validated; store; select → create campaign | M | MB2-04, MB1-02 | validation rejects missing fields; selection test |
| MB3-04 | Campaign state machine (brief §7, pure module, explicit edges, audit on each transition, exceptions incl. ON_HOLD, NEEDS_CORRECTION, RETRY_PENDING) + item-lifecycle mapping doc | L | MB3-03 | edge-refusal tests; audit rows |
| MB3-05 | Approval freeze: `campaign_approvals` stores content version IDs + SHA-256 content hash + media refs + platform targets + disclosures + schedule; any material edit changes hash → approval invalid, re-check + re-approval required | M | MB3-04 | tests: edit invalidates; approval cannot be reused |
| MB3-06 | Enhanced-review hold: risk flags (legal, financial, criminal allegation, breaking, synthetic media) require checklist completion before approval | M | MB3-05 | tests per risk class |
| MB3-07 | Prompt-injection hardening: external text wrapped as untrusted data, instruction-stripping in extraction path, adversarial fixtures in evaluation/tests | M | MB3-01 | fixture tests show injected instructions do not change outputs |

## Phase 4 — Writing and content packages

| ID | Task | Size | Depends on | Done when |
| --- | --- | --- | --- | --- |
| MB4-01 | Format contracts (Pydantic) + generation for website article, YouTube documentary script, Shorts script, LinkedIn post, LinkedIn carousel outline, IG Reel script, IG carousel outline, Facebook adaptation, X thread, Threads post, newsletter draft | L | MB3-04 | schema tests; generation uses dossier + brief only |
| MB4-02 | Version history + side-by-side diff view; claim coverage map (supported / requires review / omitted for inadequate evidence) from evidence ledger | M | MB4-01 | diff tests; coverage matches ledger |
| MB4-03 | Script Studio page with editor actions (regenerate version = new version, never overwrite frozen) | M | MB4-01, MB1-06 | route tests; immutability test |

## Phase 5 — Media production

| ID | Task | Size | Depends on | Done when |
| --- | --- | --- | --- | --- |
| MB5-01 | TTS provider abstraction with honest states (no provider → `unconfigured`, never fake audio), local voice option documented | M | MB1-03 | provider state tests |
| MB5-02 | Asset provenance completion (source, licence basis, restrictions, acquisition date, permitted uses) + new asset types (voice-over, captions, video export) + campaign association + search/filter/preview | M | MB1-02 | store tests; provenance required for external assets |
| MB5-03 | Dedicated render worker path through `jobs` queue (render job leased, attempts, idempotency, never inside web request); QC report (duration, loudness target, caption sync, missing assets) | L | MB5-01 | job tests; QC report stored |
| MB5-04 | Export profiles 16:9 / 9:16 with configurable resolution/bitrate/fps/audio level/caption style; thumbnail generation via existing renderer | M | MB5-03 | profile validation tests |
| MB5-05 | FFmpeg integration check + honest refusal; owner installs FFmpeg → real MP4 export verified | M | owner install | a rendered file is probed and reported; without FFmpeg stays `unavailable` |
| MB5-06 | Remotion adapter (only if Node installed and owner confirms Free License eligibility) | L | owner install | documented decision, licence note, render test |

## Phase 6 — Publishing and scheduling

| ID | Task | Size | Depends on | Done when |
| --- | --- | --- | --- | --- |
| MB6-01 | Migration of `publications` to full record (campaign, content version, account, scheduled_at+tz, disclosures, validation, approval ref, external id, URL, attempts, error/recovery, idempotency key unique) | M | MB3-05 | migration tests on copy |
| MB6-02 | Capability matrix with the six statuses (Not configured / Connected / Permission missing / Publishing unavailable / Error / Disabled) from real checks only | M | MB6-01 | tests per status; no placeholder counts as connected |
| MB6-03 | Mock publishing adapter for tests/E2E (accepts, times out after accept, reports status lookup) | M | MB6-01 | E2E uses it; timeout test proves check-before-retry |
| MB6-04 | Shared timeout reconciliation in adapters: on timeout/5xx, query platform for existing publication (by idempotency key/external id) before any retry | M | MB6-03 | unit tests for accepted-then-timeout path |
| MB6-05 | Scheduler job: timezone-aware due publications via queue; paused when master pause on; unattended only per-channel opt-in | M | MB6-01 | time-travel tests with fake clock |
| MB6-06 | Manual fallback UI per platform (download package, mark as posted with actor) and platform adapters behind verified official API docs (LinkedIn member first; others as docs confirm) | L | MB6-02 | each adapter's docs link + scope recorded; no success unless platform id returned |

## Phase 7 — Analytics and goals

| ID | Task | Size | Depends on | Done when |
| --- | --- | --- | --- | --- |
| MB7-01 | Goals module: outcome vs operational, owner, description, metric, baseline, target, deadline, measurement source, current value, status, update history; ships unset/demo-labelled | L | MB1-02 | tests; goal without measurement source rejected; no default arbitrary numbers |
| MB7-02 | Measurement recording (api/manual/imported) with formula text, retrieval timestamp, period; missing stays missing | M | MB7-01 | tests for missing≠0 |
| MB7-03 | Studio analytics pages: campaign comparisons, format comparisons, pillar performance, recommendations tied to observed data with sample size | M | MB7-02 | min-n gate tests |
| MB7-04 | Experiments record (minimal) | S | MB7-01 | table + CRUD + tests |

## Phase 8 — Autonomous operations and agents

| ID | Task | Size | Depends on | Done when |
| --- | --- | --- | --- | --- |
| MB8-01 | Agent registry (9 agents: name, role, enabled, model/provider, prompt version, tools, permission scope, runs, success/fail, cost, evaluation) + scope enforcement in workflow service | L | MB1-02, MB3-04 | tests: an agent cannot call outside its scope; disabled agent refuses |
| MB8-02 | **Start Newsroom Run** full workflow across stages with per-stage records, retries, resumability, budget checks before each model call, honest outcome verification | L | MB8-01, MB4-01, MB6-03 | E2E matrix file 13 passes with mock adapter |
| MB8-03 | Knowledge base query layer (FTS over dossiers, claims, articles, scripts, decisions, lessons) with links back to evidence; access scoped to owner | M | MB1-02 | search tests; evidence links present |
| MB8-04 | Schedules for newsroom runs (daily discovery, research, production) through existing scheduler mechanisms | M | MB8-02 | scheduled run records; no silent publishing |

## Phase 9 — Production readiness

| ID | Task | Size | Depends on | Done when |
| --- | --- | --- | --- | --- |
| MB9-01 | Full E2E acceptance run (mock publishing) incl. timeout-after-accept, analytics ingest, goal update | M | MB8-02, MB7-04 | recorded evidence file |
| MB9-02 | Security review vs §9 and standing constraints; secret scan; no-secrets-in-logs test; restore drill with new tables | M | all | checklist signed in docs |
| MB9-03 | Performance/RAM check on 8 GB with Studio pages and jobs | S | all | measurements recorded |
| MB9-04 | Docs: RUNBOOK studio section, CHANGELOG, ADR updates, `.env.example` refresh | S | all | docs committed (when owner asks) |
| MB9-05 | Release gate: full suite green on idle machine, no skipped critical tests, rollback path documented | M | all | gate evidence |
