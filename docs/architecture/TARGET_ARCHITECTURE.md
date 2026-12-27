# Target Architecture — LexBrief (LXB-ENG-SPEC-001 v1.0)

Status: R0 baseline, 2026-12-17. Source of truth: `docs/specification/LXB-ENG-SPEC-001_v1.0.md` (§4, §5, §6, §15–§21). Decisions: `docs/architecture/ARCHITECTURE_DECISIONS.md` (ADR-001…ADR-024).

## 1. Shape

A modular monolith with durable workers: one codebase (`C:\LexBrief`), one database as system of record, one Master Orchestrator, shared infrastructure planes, and specialist workers executed by a worker process (locally now, cloud in R2).

```
                    ┌──────────────────────────────────────────────┐
  PySide6 desktop ──┤ Control/API plane (Flask panel + Studio API) ├── owner approvals
  (supervisory)     └──────────────────────────────────────────────┘
                              │ typed job envelope
                    ┌─────────▼─────────┐
                    │ Master Orchestrator│  Agent O: DAG, policy, budget,
                    │  (one instance)    │  routing, retry, recovery, audit
                    └─────────┬─────────┘
     ┌──────────┬─────────────┼─────────────┬───────────────┐
  Discovery  Knowledge/RAG  Expert/Editorial  QC/Rights/Risk  Distribution  Analytics
  T  C  L  W   sources,      E-*  EIC  J  S   QC  LR  IR       PUB           ANA
               evidence,     content, media  gates, approvals ledger        metrics, ML
               retrieval
     └──────────┴─────────────┴─────────────┴───────────────┘
        Shared planes: policy engine · budget ledger · model gateway ·
        tool registry · job store · source registry · audit log ·
        secret store · observability
```

## 2. Planes (§4.2)

| Plane | Responsibility | Existing code | Target change |
|---|---|---|---|
| Control/API | Owner-authenticated panel, Studio API/web, health | `admin/panel.py` (66 routes), `studio/api.py` (97), `studio/web.py` (54) | PySide6 control centre on service/API controllers (R10); no business logic in widgets |
| Orchestration | DAG, job lifecycle, leases, retries, recovery | `orchestrator.py`, `jobs.py`, `workqueue.py`, `studio/newsroom.py` | Agent O over a typed job envelope (`job_id`, `task_id`, `trace_id`, …), server-validated state machine (§5.5), parallel independent tasks with limits (R2) |
| Knowledge | Source registry, immutable raw docs, passages, evidence, retrieval | `scraper/*`, `scraper/raw_store.py`, `processing/*`, `evidence/*`, `studio/knowledge.py` (FTS5) | Shared registry with authority tier/rights/health, conditional fetch, hybrid retrieval with offsets and time awareness (R3) |
| Production | Experts, EIC, editorial brief, channel adaptations, media | `studio/{ideation,dossier,claims_auto,formats,scripts,review,approval,brand,scoring}.py`, `creative/*`, `media/*`, `video/*` | Domain expert profiles, conflict reconciliation, model-backed EIC behind gateway (R4/R5) |
| Distribution | Publication ledger, connectors, verification | `publishing.py`, `distribute/*` (instagram, youtube, website, packages, controls, http) | Connector contract §18 for Facebook Page, LinkedIn personal, X, Threads as mocks; single active publisher; provider verification (R8) |

Cross-cutting: policy (`policy.py`), budget (`budget.py` + `budget_ledger`), model gateway (`ai/gateway.py`), tool registry (§15, to add), audit (`studio/audit.py` hash-chained), secrets (`studio/secrets.py` DPAPI now; cloud secret manager in R2), health (`analytics/sources.py`, panel `/healthz`).

## 3. Execution model

- **Local now:** scheduler pass + persistent `jobs` queue + worker drain; panel job queue persisted in `jobs`.
- **Cloud target (R2):** jobs in durable state with lease/heartbeat/lease-expiry; schedule catch-up from durable state; a worker entry point runnable in GitHub Actions (bounded) or a small always-on worker; no reliance on the owner's PC. Hosting choice is ADR-020 and needs live-verified prices; above ₹500/month is an owner gate.
- **Job lifecycle (§5.5):** `CREATED → QUEUED → RUNNING → WAITING_FOR_DEPENDENCY → WAITING_FOR_REVIEW → APPROVED → DISPATCHED → SUCCEEDED`; terminals/failures `RETRY_WAIT, FAILED, BLOCKED_POLICY, BLOCKED_BUDGET, CANCELLED, EXPIRED, PARTIAL, RECONCILIATION_REQUIRED`. No jump from `RUNNING` to external publication without approval and policy checks.
- **Retry rules (§5.7):** retry transient network/429/5xx with bounded backoff and `Retry-After`; never blind-retry an external side effect (reconcile by remote ID or idempotency key first); recover stale leases by expiry; catch up missed schedules; resume from completed task outputs.

## 4. Model and tool routing (§16, §23.8)

`select_model_or_tool(task)`: registry capabilities → data terms/permissions/region filter → lifecycle/health → quality threshold → remaining automated budget → lowest total cost option, else `BLOCKED_WITH_EXPLANATION`. Deterministic code for validation, accounting, citations, dates, dedup, permissions, idempotency and budget; models only where language reasoning is needed. Production inference is cloud API through one gateway; local Ollama is development/test only (ADR-022).

## 5. Data (ADR-021)

SQLite schema v9 is the system of record in R0–R2 (64 tables); new migrations additive and PostgreSQL-portable. Raw documents and media keyed by content hash. FTS5 first; embeddings/`pgvector` only after R3 evaluation. No duplicate evidence, publishing, content or model gateway (§27.2).

## 6. Security and operations (§20–§21)

Owner-authenticated localhost panel with CSRF; DPAPI secret vault (DB stores refs only); policy guard on outbound URLs; hash-chained audit log; backups with restore drill (FR-074); budget ledger with ₹640/₹800/₹200 (FR-069). Target adds: cloud secret manager, per-tenant isolation tests, incident escalation, hosting cost ledger, observability.

## 7. Roadmap mapping

See `docs/implementation/MASTER_ROADMAP.md` (R0–R11 with exit gates). Each release updates `docs/implementation/IMPLEMENTATION_LOG.md` and `docs/requirements/FUNCTIONAL_REQUIREMENTS_TRACEABILITY.md`.

## 8. Current gaps (R0)

Counted in `docs/requirements/FUNCTIONAL_REQUIREMENTS_TRACEABILITY.md`: 20 implemented, 29 partial, 24 gap, 2 satisfied by absence. Highest-dependency gaps: R1 real cost ledger + cloud model adapter + hard-stop enforcement; R2 durable cloud execution; R3 shared source/evidence/RAG with passages and offsets.
