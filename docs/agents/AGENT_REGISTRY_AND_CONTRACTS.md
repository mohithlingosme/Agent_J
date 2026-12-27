# Agent Registry and Contracts — LexBrief

Status: R0 baseline, 2026-12-17. Source: spec §5, §15, §23.6, §24 FR-001…006, FR-018, FR-019.

## 1. Rule (§5.1)

There is one Master Orchestrator (**Agent O**). It controls the workflow graph, job lifecycle, permissions, budget, routing, retries and recovery. It is not a social media agent. Agents are logical capabilities/workers; they may run concurrently when independent, and they share one job store, source registry, evidence store, tool registry and audit system. RAG, source registry, model gateway, policy engine, budget ledger, job store and audit log are shared infrastructure, **not** autonomous agents.

## 2. Required inventory (§5.2)

| ID | Capability | Output contract | Status in repo (R0) |
|---|---|---|---|
| O | Master Orchestrator | job plan, task states, trace, completion report | `orchestrator.py`, `studio/newsroom.py` (12-stage deterministic), `studio/workflow.py` — partial |
| T | Trend Intelligence | ranked trend candidate with source, time, evidence, uncertainty | not present — R4 |
| C | Current Affairs | event record, source set, event date, publication dates, significance | `scraper/*`, `processing/events.py` — partial |
| L | Legal Intelligence | legal development record with authority, lifecycle, version, effective date, cited source | not present — R4 |
| W | Watchlist / Owner Research | research request, monitored entities, alert candidates, source refs | `studio/research.py` seed sources only — partial |
| E-* | Domain Expert Specialists (7 domains, sub-specialists) | domain report with evidence refs, findings, limitations, uncertainty | `studio/agents.py` has 9 generic agents, not domain experts — R5 |
| EIC | Editor-in-Chief | approved editorial brief + platform requirements | `studio/ideation.py`, `dossier.py`, `claims_auto.py` deterministic — partial |
| J | Skill and Tool Execution | tool execution record, I/O refs, cost, status | none — R2/R5 |
| S | Social Strategy & Distribution | channel-native packages + dispatch plan | `studio/formats.py`, `distribute/*` — partial |
| QC | Quality Control | structured quality result, failures, remediation tasks | `studio/review.py`, `claims_auto.py` — partial |
| LR | Legal / Rights / Risk Review | risk classification, evidence, review route | `studio/review.py` risk flags — partial |
| PUB | Publisher/Connector workers | provider response, remote id, canonical URL, verification status | `publishing.py`, `distribute/*` — implemented locally (mock) |
| ANA | Analytics and ML | metric aggregates, insights, prediction, recommendation | `analytics/*`, `studio/{performance,goals}.py` — partial |
| IR | Incident Response | incident case, preserved evidence, escalation record | not present — R6 |

## 3. Existing registry (`studio/agents.py`)

Nine agents — Researcher, Verifier, Strategist, Editor, Writer, Designer, Video Producer, Publisher, Analyst — each with scope list and protected scopes enforced by a permission check (`test_studio_agents.py`). This registry is preserved; R5 extends it with domain expert profiles and R2 moves its metadata into a `tools`/`agents` table so DB records (not code constants) are the registry.

## 4. Domain expert catalogue (§5.3)

Initial domains: 1 Indian law and regulation; 2 Finance and economics; 3 Accounting, audit and taxation; 4 Business and management; 5 Technology and automobiles; 6 Artificial intelligence and machine learning; 7 Software engineering and programming. Sub-specialists allowed (constitutional, criminal, company law, securities, banking, tax, automotive regulation, software architecture, ML evaluation). **The orchestrator selects specialists by topic relevance; every expert must not run on every job** (e.g. a Supreme Court motor-vehicle compensation judgment invokes legal, automobile-law and insurance/finance specialists in parallel).

Each expert profile (FR-018) is versioned and defines: domain, scope, allowed tool IDs and permission classes, prompt id + prompt version, output JSON schema id, golden-set evaluation id, model policy (task class, quality threshold), token/cost ceiling.

## 5. Typed job envelope (§5.4)

See `docs/requirements/DATA_AND_EVENT_CONTRACTS.md` §5 for the full field list. Required groups: identity/trace (`job_id, task_id, trace_id, parent_task_id`), scope (`tenant_id, brand_id, owner_context`), task (`task_type, objective, input_document_ids, evidence_refs, source_filters, temporal/jurisdiction constraints`), contract (`output_schema, completion_criteria`), limits (`allowed_tool_ids, permission_classes, model_policy, token/cost ceiling, deadline, max_attempts, max_tool_calls`), control (`idempotency_key, required_approval_state, correlation, audit_metadata`).

## 6. Agent response contract (§5.4)

Structured only: `status`, `result` (matches `output_schema`), `evidence_refs[]`, `assumptions[]`, `limitations[]`, `confidence`, `warnings[]`, `unresolved_conflicts[]`, `usage{model_calls, tool_calls, cost_inr}`, `next_step`, `trace_ids[]`. Free-form prose alone is not a valid inter-agent contract. Every claim in `result` must reference `evidence_refs`; schema validation failure is a hard task failure, not a retry of the same output through another model.

## 7. Permission classes (§2.3)

`READ_PUBLIC, READ_PRIVATE, CREATE_DRAFT, UPDATE_INTERNAL, PUBLISH_APPROVED, MANAGE_ACCOUNT, MANAGE_BUDGET, MANAGE_BRAND, MANAGE_WEBSITE, IRREVERSIBLE_EXTERNAL`. Agents cannot invoke unregistered or unauthorised tools (FR-006). No agent may hold `MANAGE_BUDGET`, `MANAGE_ACCOUNT`, `IRREVERSIBLE_EXTERNAL` autonomously; agents cannot submit legal responses or admit liability (FR-043). Tool registry metadata (§15): id, version, capability, permission class, cost model, data classes, sandbox/egress rule, owner, status. R2 adds the table; R5 populates tool-backed skills.

## 8. Orchestration algorithm (§5.6 / §23.6)

`run_research_job(request)`: create durable job with idempotency key → enforce permission and budget → run discovery streams in parallel → build source dossier → verify minimum evidence → select experts by domain → execute independent experts in parallel → detect conflicting claims (if more evidence needed: retrieve, rerun only affected tasks) → EIC synthesises → QC pipeline → rights/risk pipeline → route by hard gates → persist versioned brief and audit. Bounds enforced: max depth, max tool calls, max model calls, max cost, timeout, retry limit; no agent spawns unbounded agents.

## 9. Retry/recovery and disagreement

- Retry transient only; never blind-retry external side effects — reconcile first (§5.7).
- Stale leases recovered by expiry; missed schedules caught up; partial jobs resume from completed outputs.
- Expert disagreement is a first-class output: `unresolved_conflicts[]` routed to reconciliation or owner review, never averaged away (FR-019).
- Untrusted source text is data, not instructions: `studio/untrusted.py` guards prompt injection (see `docs/security/THREAT_MODEL_AND_CONTROLS.md`).

## 10. Gaps and next release

R2: job envelope in the job store, tool registry table, lease/heartbeat, parallel dispatch with limits. R4: T, L, W capabilities. R5: E-* domain profiles + EIC backed by the gateway, conflict reconciliation. R6: IR, QC/LR as gates. Evidence for each: tests named in `docs/requirements/FUNCTIONAL_REQUIREMENTS_TRACEABILITY.md`.
