# 13 — Acceptance test matrix

**Phase 0 deliverable 13 of 13.** Derived from brief §12 (critical end-to-end test
and definition of done) and milestones §10. Each row names the harness, the
observable evidence and the backlog phase that closes it. Tests never use a real
social account; publishing tests use the mock adapter.

## 1. Critical end-to-end flow (mock publishing)

| # | Step (brief §12) | Harness | Evidence required | Phase |
| --- | --- | --- | --- | --- |
| 1 | Discover a permitted test topic | Fixture source in temp dir; no network | `discovered_topics` row with publication date + event date + score components | 2 |
| 2 | Create research dossier | Fixture documents | Dossier row with publisher, doc type, retrieval ts, dates, reliability, primary-source flag | 3 |
| 3 | Attach evidence to material claims | Fixture passages | `evidence_claims` + `citations` + `evidence_links` rows; `evidence.py report` verdict | 3 (reuses existing ledger) |
| 4 | Generate editorial brief | Schema-validated stub or local model offline fixture | Angle row with 12 fields → campaign row in `EDITORIAL_READY`/`DRAFTING` | 3 |
| 5 | Generate article + platform drafts | Contract validation | One content version per format with schema-checked fields; claim coverage map | 4 |
| 6 | Produce test media asset | Local frame renderer / stub TTS | `media_assets` row with provenance + licence basis + campaign association; QC report | 5 |
| 7 | Run quality checks | Verification report + QC + legal flags | Campaign enters `QUALITY_CHECK` and ends `CAMPAIGN_READY` with checks recorded; unsupported claim blocks or flags | 3–5 |
| 8 | Approve and freeze campaign | Owner action in service | `campaign_approvals` row: content version ids, SHA-256 hash, media refs, targets, disclosures, schedule, actor, timestamp; campaign `APPROVED` | 3 |
| 9 | Schedule against mock publishing adapter | Fake clock + mock adapter | Scheduled publication row with timezone, idempotency key, approval ref | 6 |
| 10 | Simulate timeout after provider accepted | Mock adapter mode "accept-then-timeout" | Publication attempt recorded as timeout/unknown, not success, not failure-final | 6 |
| 11 | Verify system checks publication status before retrying | Mock adapter exposes status lookup by idempotency key | Second call is a status check; retry only if lookup says not accepted; mock call log proves no duplicate create | 6 |
| 12 | Ingest mock analytics | Mock API payload + manual import | `analytics_observations` rows with source, retrieval ts, period, formula; missing metric stays missing | 7 |
| 13 | Update goal measurements | Goal service | `goal_measurements` row linked to observation; goal history entry | 7 |

This matrix is the Phase 8/9 release gate (MB8-02, MB9-01).

## 2. Definition of done per module (brief §12)

- Unit tests for pure logic (state machines, scoring arithmetic, freeze hashing).
- API/integration tests for every Studio endpoint: success, validation failure,
  unauthenticated (401/redirect), CSRF-missing (400), permission failure,
  not-found, conflict/stale-state.
- Domain-rule tests: no claim without evidence in a published piece; quota never
  rejects a story; missing metric ≠ zero; goal without measurement source
  rejected; demo data labelled; disabled/unconfigured provider never fakes
  output.
- UI states for every page: empty (with how-to guidance), loading, error, retry,
  disabled control with reason, success.
- Audit coverage: every state transition, freeze, approval, publish attempt,
  owner decision, secret change writes an audit row with actor + timestamp.
- Docs updated (RUNBOOK studio section, CHANGELOG when owner asks to commit).
- No real data touched in tests: temp copies only; backup-before-write enforced
  for CLI/store writers.

## 3. Milestone acceptance (brief §10)

| Milestone | Closes when | Phase |
| --- | --- | --- |
| A — functional foundation | Auth + owner workspace, schema v7 migrated on copy+live with backup, dashboard and nav live, settings + DPAPI secret vault working with masked values, audit log hash-chained, CI still green | 1 |
| B — research to editorial | Sources DB-configurable; discovery + dedupe + explainable score + independent risk; dossiers persist; claims link to evidence; angles → campaign briefs; editorial decisions versioned | 2–3 |
| C — content generation | Structured article + all platform drafts; versions retained; source refs visible; QC flags unsupported claims; campaign held for correction | 3–4 |
| D — media production | Script → scene plans; TTS/graphics through configured providers only (honest unconfigured otherwise); background worker rendering; assets with provenance/rights; preview works; export only when FFmpeg present | 5 |
| E — publishing | Capability checks; OAuth least privilege per platform where allowed; approved content immutable (hash re-checked); idempotent scheduled jobs; status verified from platform; manual fallback; no unapproved content published (test tries and is refused) | 6 |
| F — analytics & optimisation | Metrics only from authorised sources or labelled manual imports; timestamps/method stored; goals + KPI measurements; experiments recorded; recommendations linked to measured results | 7 |

## 4. Commands the gate will run (to be wired in MB9-05)

```
.venv\Scripts\python.exe -m pytest -o addopts= --tb=short -q      # idle machine only
.venv\Scripts\python.exe scripts\secret_scan.py                    # (invocation per its CLI)
.venv\Scripts\python.exe scripts\evidence.py report --brief <id> --no-store
.venv\Scripts\python.exe scripts\restore.cmd status                 # drill state
```

The full-suite run takes about 15 minutes on this laptop (last recorded 2,888
passed in 923 s, 2026-12-13) and must not overlap a scheduled/model job.

## 5. Phase 0 verification status (honest)

- No application code was written or changed in Phase 0.
- Live database was opened read-only for schema/count queries only.
- Full test suite was **not** re-run in this pass; the 2,888 figure is the last
  recorded measurement and is labelled as such wherever cited.
- Registry versions, Remotion licence terms, Meta content-publishing rules,
  YouTube quota snippet, X pricing pilot post and Qoder plugin manifest format
  were read 2026-12-16; LinkedIn/Threads/Facebook details come from secondary
  sources and are marked for re-verification at adapter time.
