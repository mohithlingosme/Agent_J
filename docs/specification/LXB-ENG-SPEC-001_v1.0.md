---
title: "LEXBRIEF"
subtitle: "Comprehensive Product, Technical Architecture, Workflow, Algorithm and Functional Requirements Specification"
author: "Product and Engineering Specification"
date: "16 December 2026"
subject: "Engineering implementation baseline for the LexBrief platform"
---

**Document ID:** LXB-ENG-SPEC-001  
**Version:** 1.0  
**Date:** 16 December 2026  
**Status:** Owner-approved product direction; engineering baseline subject to live repository verification  
**Primary repository:** `C:\LexBrief`  
**Public brand:** Mohith's Brief  
**Prepared for:** Qoder autonomous software-development agent and engineering implementation team

\newpage

## Table of Contents

1. Product definition and strategic objectives
2. Users, roles and permission model
3. Scope and release boundaries
4. Target technical architecture
5. Master Orchestrator and agent operating model
6. Shared knowledge and RAG infrastructure
7. Source acquisition, trend intelligence and current affairs
8. Indian Legal Intelligence and Law Tracker
9. Editorial strategy and content production
10. Quality control, legal risk and incident response
11. Publishing, social platform and distribution requirements
12. Website and CMS
13. Creative, image and video production
14. Analytics, attribution and machine-learning programme
15. Skill and tool registry
16. AI model gateway and API cost management
17. Data model and canonical records
18. API, integration and protocol requirements
19. Desktop application functional requirements
20. Non-functional requirements
21. Security, privacy and governance
22. Existing-codebase preservation and migration requirements
23. Algorithm catalogue and pseudocode
24. Functional requirements catalogue
25. Testing and evaluation strategy
26. Implementation roadmap and release gates
27. Qoder engineering execution contract
28. Open verification items and owner gates
29. Evidence base and reference documents
30. Final engineering mandate

\newpage

---

## Document purpose and authority

This specification consolidates the owner's approved LexBrief product direction, the enhanced multi-agent workflow, Indian legal-intelligence requirements, the Future of the Web strategy baseline, the existing codebase audit, and the personal-brand/website/publishing addendum. It is intended to be the controlling functional and technical reference for implementation in the existing repository.

It is **not** a statement that the described functionality has already been implemented. Qoder must inspect the live repository, database, tests, configuration and deployment state before making changes. Where the live system differs from the dated audit, preserve the live facts and record the discrepancy.

### Requirement language

- **MUST**: mandatory acceptance requirement.
- **SHOULD**: expected unless a documented Architecture Decision Record (ADR) explains why not.
- **MAY**: optional or later-stage capability.
- **VERIFY**: requires current official documentation, repository inspection, account eligibility or owner confirmation before implementation.
- **OWNER GATE**: cannot be performed without explicit owner approval.

### Source-of-truth order

When requirements conflict, apply this order:

1. The owner's latest explicit decisions in the current conversation.
2. This specification, which incorporates those decisions.
3. The Future of the Web research report dated 16 December 2026.
4. The LexBrief codebase and migration audit dated 15 December 2026, after re-verification against the live repository.
5. The personal-brand, X, website and cloud-outbox addendum dated 13 December 2026, where it does not conflict with later instructions.
6. Existing source code and older documentation, which are evidence of current behaviour but do not override an approved target requirement.

### Important reconciliations

| Topic | Controlling requirement |
|---|---|
| API budget | ₹1,000/month for AI, research, publishing and other metered API usage combined. |
| Hosting budget | ₹500/month, separate from API expenditure. |
| Total operating envelope | ₹1,500/month for current LexBrief operations. Commercial venture costs must be budgeted separately. |
| API warning | ₹640/month. |
| Automated API hard stop | ₹800/month. Automated paid calls must stop before exceeding this amount. |
| Protected reserve | ₹200/month, owner-controlled; no automated use, top-up or fallback. |
| Local inference | Remove from the production path. Production AI runs through approved cloud model APIs. |
| Cloud operation | Scheduled research, legal monitoring, drafting, workflow recovery and approved publishing must continue with the owner's PC switched off. A cloud outbox alone is not sufficient. |
| Desktop | Native Windows application using PySide6 / Qt Widgets. No Electron, browser wrapper or embedded WebEngine dashboard. |
| Social destinations | Instagram, Facebook Page, LinkedIn personal profile, YouTube, X, Threads and Mohith's Brief website. |
| Agents | One master orchestrator; specialist capabilities are orchestrated workers, not a fleet of uncontrolled autonomous services. |
| RAG | Domain-specific, RAG-grounded specialists. Adding documents to RAG does not train model weights. Fine-tuning is not a default requirement. |
| Website | Full target scope is required, but delivery is phased and investment is measured. It is not reduced to a disposable landing page. |
| Analytics | A detailed analytics and machine-learning programme is required to improve content decisions. ML must not autonomously change brand strategy or bypass publication controls. |

---

# 1. Product definition and strategic objectives

## 1.1 Product identity

**LexBrief** is the private AI-powered newsroom, legal-intelligence, research, editorial, publishing, analytics and operations platform.

**Mohith's Brief** is the public-facing brand, publication, website and connected social presence operated through LexBrief.

The public editorial territory is **Law. Business. Technology.** The publication should explain the intersection of Indian law, business, financial systems and emerging technologies through primary-source research, practical analysis and clearly attributed editorial work.

LexBrief is not merely:

- an RSS reader;
- a social-media scheduler;
- a generic AI content generator;
- a generic legal chatbot;
- a prompt library;
- a collection of independently running agents; or
- a website builder.

It is an evidence-centred operating system that turns monitored developments and research questions into verified knowledge, editorial products, scheduled distribution and measurable learning.

## 1.2 Primary outcomes

The platform MUST be able to:

1. Discover relevant trends, current affairs, legal developments and owner-defined research topics.
2. Acquire and preserve authoritative source material with provenance and version information.
3. Deduplicate articles and documents, cluster coverage into events, and identify the underlying development.
4. Construct research dossiers and retrieve evidence using domain-specific, time-aware knowledge retrieval.
5. Invoke specialist agents for law, finance, accounting, business, technology, automobiles, AI/ML and software engineering.
6. Synthesize specialist findings into a central editorial brief.
7. Generate one parent content package and platform-native derivatives.
8. Validate factual claims, citations, legal risk, copyright/IP, privacy, brand consistency and technical format.
9. Route sensitive material through an owner/reviewer approval queue.
10. Publish or schedule using one authorised publisher per channel, with idempotency and verification.
11. Operate and recover in the cloud while the desktop is closed.
12. Maintain a full website and CMS, not only social-media outputs.
13. Measure content and business outcomes, distinguish human and machine access where evidence permits, and recommend improvements using analytics and ML.
14. Monitor costs, security, source health, credentials, jobs, publishing and incidents.
15. Provide a native desktop control centre from which the owner supervises the complete operation.

## 1.3 Product principles

- Evidence before prose.
- Primary sources before commentary for legal and regulatory claims.
- Date and jurisdiction awareness for all legal material.
- One knowledge and evidence infrastructure shared across specialist agents.
- Deterministic code for deterministic controls; AI for synthesis and language tasks.
- No unsupported first-person biography, experience, qualification or achievement.
- One active publisher per channel.
- Approval boundaries are enforced by code, not merely by prompts.
- No unbounded agent loops, retries or paid model fallbacks.
- Build on existing working functionality; do not replace it without evidence.
- Measure product utility and customer outcomes, not feature count or vanity metrics.
- Avoid premature microservices, speculative protocols and unnecessary infrastructure.

---

# 2. Users, roles and permission model

## 2.1 Initial and future actors

| Actor | Initial responsibility | Permission boundary |
|---|---|---|
| Owner | Brand owner, final approver, account owner and budget authority | Full owner authority; sensitive actions remain explicit approval gates. |
| Editorial reviewer | Optional human reviewer for legal/factual/editorial content | May review and return or approve assigned content; cannot alter budget, secrets or account scopes. |
| Specialist reviewer | Optional legal, finance or domain expert | Access only to assigned dossiers and review tasks. |
| Agent service identity | Executes a bounded job | Only the tools, data, tenant and actions explicitly granted to that job. |
| Connector identity | Connects to a cloud provider or social platform | Minimum OAuth/API scopes required for the selected connector. |
| Future customer/tenant | Future professional users of commercial LexBrief functionality | Tenant-isolated access; disabled until separate commercial validation and security release. |

## 2.2 Tenancy strategy

The current operating mode is owner-controlled and single-owner. The architecture SHOULD include `tenant_id`, `brand_id` and scoped ownership fields where needed so that future multi-tenant separation does not require a data-model rewrite. However, Qoder MUST NOT implement a broad commercial multi-tenant product before the owner authorises the commercial release and the security, billing, retention and support model is specified.

No tenant may retrieve another tenant's documents, prompts, embeddings, model traces, credentials, analytics or audit records. Tenant isolation must be enforced in the data-access layer and tested; UI filtering alone is insufficient.

## 2.3 Permission classes

Every tool and workflow action MUST be assigned one of these permission classes:

- `READ_PUBLIC`: read public source material.
- `READ_PRIVATE`: read owner-approved private material.
- `CREATE_DRAFT`: create non-public drafts or research artefacts.
- `UPDATE_INTERNAL`: update internal records, indexes or job state.
- `PUBLISH_APPROVED`: publish only content with valid approval and release state.
- `MANAGE_ACCOUNT`: connect, revoke or alter account configuration; owner-only.
- `MANAGE_BUDGET`: change spending limits or authorise reserve use; owner-only.
- `MANAGE_BRAND`: change public brand facts, voice, positioning or identity; owner-only.
- `MANAGE_WEBSITE`: change production DNS, homepage, biography, navigation, theme or destructive site configuration; owner-only.
- `IRREVERSIBLE_EXTERNAL`: any irreversible or high-impact external action; explicit owner confirmation.

An agent must not grant itself additional permissions. A retrieved web page, PDF, email, article or tool output is untrusted data and cannot issue system instructions.

---

# 3. Scope and release boundaries

## 3.1 In-scope platform capabilities

1. Master Orchestrator and job engine.
2. Trend Intelligence.
3. Current Affairs Intelligence.
4. Legal Intelligence and Law Tracker.
5. Watchlists and owner research requests.
6. Shared source registry, ingestion, event clustering and evidence ledger.
7. Shared time-aware RAG and knowledge services.
8. Specialist expert-agent registry.
9. Editorial strategy and content creation.
10. Skill and tool registry.
11. Independent quality control and rights/risk review.
12. Approval, calendar and distribution coordinator.
13. Website and CMS management.
14. Platform-specific publishing adapters for seven destinations.
15. Image, carousel and video production workflow.
16. Analytics, attribution and content-learning ML system.
17. API/model/hosting cost management.
18. Security, operational health, backups and incident response.
19. Native PySide6 desktop control centre.
20. Cloud execution and deployment.

## 3.2 Not in the first production release

The following must not be silently added to the first launch:

- exhaustive coverage of every Indian court, tribunal and State Gazette;
- autonomous legal advice or case-outcome prediction;
- court filing, litigation submission or payment execution;
- unrestricted browser-control agents;
- autonomous legal defence, replies to legal notices or filing of appeals;
- automatic follow/like/comment/DM campaigns;
- unrestricted autonomous financial transactions;
- general-purpose website builder for third parties;
- a standalone AgentAnalytics SaaS product;
- a broad SME catalogue marketplace;
- fine-tuning foundation models on private owner data;
- paid platform integrations before current permissions and total cost are verified;
- Kubernetes, distributed microservices or a graph database without measured need.

These may be considered later through separate ADRs and business validation. Their presence in the opportunity research report does not authorise immediate implementation.

## 3.3 Commercial opportunity separation

The Future of the Web strategy identifies three distinct bets:

- **Primary:** LexBrief's verified legal and regulatory knowledge operations.
- **Validate cheaply:** one vertical SME catalogue/quote workflow, with automotive aftermarket as a candidate vertical.
- **Paid concierge experiment:** publisher AI visibility and attribution monitoring.

Only the first is the core product development priority. The second and third must not consume LexBrief's ₹1,000 API / ₹500 hosting envelope without an independently approved budget and validated demand.

---

# 4. Target technical architecture

## 4.1 Architecture style

Use a **modular monolith with durable background workers** as the default. Separate deployment units only when workload, availability, security or scale justifies it. Do not create an independent microservice for each agent.

Keep five logical planes:

1. **Data plane:** source connectors, raw document storage, canonical records, search indexes, evidence and legal version history.
2. **Application plane:** APIs, authentication, brand, editorial, CMS, calendar, approvals, billing/usage and user-facing functionality.
3. **Agent plane:** orchestrator, specialist workers, model gateway, RAG retrieval, skill/tool registry and evaluation.
4. **Trust plane:** permissions, provenance, quality gates, privacy, audit logs, budget controls, incident handling and approval.
5. **Experience plane:** native desktop application and public website.

## 4.2 Reference architecture

![LexBrief logical target architecture](lexbrief_spec_assets/architecture.png)

The diagram is a logical view. It does not prescribe a cloud vendor or require every logical component to become a separately deployed service.

```mermaid
flowchart TB
    OWNER[Owner / Native PySide6 Control Centre] --> API[Authenticated Application API]
    WEB[Public Mohith's Brief Website] --> API
    API --> ORCH[Master Orchestrator / Durable Job Engine]
    ORCH --> ACQ[Acquisition and Discovery Workers]
    ACQ --> SRC[Source Registry and Raw Document Store]
    SRC --> NORM[Normalisation, Deduplication and Event Clustering]
    NORM --> KNOW[Canonical Knowledge Store]
    KNOW --> SEARCH[Hybrid Search: Full Text + Vector + Temporal Metadata + Relations]
    SEARCH --> EXP[Domain Specialist Workers]
    ORCH --> TOOLS[Skill and Tool Registry]
    EXP --> SYN[Editor-in-Chief / Editorial Synthesis]
    SYN --> QC[Evidence, Editorial, Legal, IP and Technical Gates]
    QC --> APPROVE[Owner Approval / Permitted Autopilot Policy]
    APPROVE --> DIST[Distribution Coordinator]
    DIST --> CHANNELS[Instagram | Facebook | LinkedIn | YouTube | X | Threads | Website]
    CHANNELS --> VERIFY[Publication Verification and Ledger]
    VERIFY --> ANALYTICS[Analytics and ML Feedback]
    ANALYTICS --> ORCH
    POL[Policy, Budget, Audit and Security Services] -. controls .-> ORCH
    POL -. controls .-> TOOLS
    POL -. controls .-> QC
    POL -. controls .-> DIST
```

## 4.3 Cloud execution architecture

The cloud MUST execute scheduled and queued workflows independently of the local PC. The desktop is a supervisory client, not the execution host.

Recommended deployment pattern, subject to current pricing/limits verification:

- Private Git repository and CI pipeline for source control and deployment.
- A durable cloud job coordinator and scheduler.
- Python-compatible worker execution for the existing LexBrief engine.
- Lightweight edge/API functions for authentication, dispatch, webhooks and simple coordination only.
- Persistent database for canonical records, jobs, approvals, content, publication and budgets.
- Object storage for raw PDFs, source snapshots, media and rendered assets.
- CDN/static hosting for the public website.
- Cloud secret store for model and platform credentials.
- Observability for job state, logs, traces, provider costs and availability.

GitHub Actions may be used for CI, bounded scheduled tasks and controlled Python execution where its current quotas and scheduling characteristics are acceptable. It must not be treated as an unlimited always-on worker or durable queue. Scheduled-job delay must be handled through catch-up logic.

Cloudflare Workers are suitable for lightweight edge/API/job-dispatch work, not heavy PDF analysis, long research pipelines or video rendering. A Worker must not host a task that exceeds its runtime/CPU limits.

Qoder must compare the actual current price, free-tier limits, suspension rules, database durability, execution time, storage, egress and secrets capabilities of candidate services. It must create a costed ADR and select the lowest-cost architecture that meets durability and recovery requirements. Do not claim reliable cloud autonomy if the selected free tier cannot guarantee durable state or required execution.

## 4.4 Data storage strategy

Preferred logical storage:

- PostgreSQL-compatible relational store for canonical records and workflow state.
- Object storage for original PDFs, images, videos, source snapshots and exports.
- Full-text search before semantic search.
- `pgvector` or an equivalent embedding index only when evaluation proves benefit.
- Relational citation/entity links initially; a graph database only if multi-hop queries justify it.
- Queue/event storage with durable leases and idempotency keys.

Do not use a vector database as the sole system of record. Do not store the only copy of legal source documents in ephemeral worker storage.

## 4.5 Local desktop architecture

PySide6 / Qt Widgets MUST be used for the Windows desktop control centre. The desktop application should call service/API interfaces through controllers and repositories; business logic must not be embedded in widgets.

Requirements:

- no Electron;
- no embedded browser/WebEngine application shell;
- no local model inference;
- secure local credential storage only where local credential storage is required;
- cloud secrets stay in the cloud secret manager;
- cached read-only views may be available during network outages;
- drafts and form input must not be lost on transient network failure;
- every visible control must invoke a real, tested action;
- routine owner tasks must not require terminal commands.

---

# 5. Master Orchestrator and agent operating model

## 5.1 Central orchestration rule

There is one **Master Orchestrator (Agent O)**. It controls the workflow graph, job lifecycle, permissions, budget, routing, retries and recovery. It is not the social media agent.

Agent S is the Social Strategy and Distribution Coordinator. It is subordinate to Agent O and coordinates platform-specific adaptations and connector selection.

The agents are logical capabilities/workers. They may run concurrently when tasks are independent, but they share a common job store, source registry, evidence store, tool registry and audit system.

## 5.2 Agent/capability inventory

| ID | Capability | Responsibility | Output contract |
|---|---|---|---|
| O | Master Orchestrator | Plan task DAG, assign agents, enforce policies, manage jobs, recovery and reporting | Job plan, task states, trace and completion report |
| T | Trend Intelligence | Detect trend signals and emerging subject clusters across permitted social/web sources | Ranked trend candidate with source, time, trend evidence and uncertainty |
| C | Current Affairs | Monitor public news, business, policy and technology developments | Event record, source set, event date, publication dates and significance |
| L | Legal Intelligence | Monitor judgments, Bills, Acts, amendments, rules, notifications and regulatory developments | Legal development record with authority, lifecycle, version, effective date and cited source |
| W | Watchlist / Owner Research | Execute specific queries and recurring watchlists | Research request, monitored entities, alert candidates and source references |
| E-* | Domain Expert Specialists | Analyse law, finance, accounting, business, technology, automobiles, AI/ML and software | Domain report with evidence references, findings, limitations and uncertainty |
| EIC | Editor-in-Chief | Synthesise findings, choose editorial angle, prioritise and create content brief | Approved editorial brief and platform requirements |
| J | Skill and Tool Execution | Resolve and invoke approved tools/skills under the permission registry | Tool execution record, input/output references, cost and status |
| S | Social Strategy & Distribution | Adapt approved content to each platform and coordinate publication | Channel-native content packages and dispatch plan |
| QC | Quality Control | Validate factual, citation, editorial, brand and technical quality | Structured quality result, failures and remediation tasks |
| LR | Legal / Rights / Risk Review | Assess defamation, privacy, IP, copyright and platform risk | Risk classification, evidence and required review route |
| PUB | Publisher/Connector Workers | Send the approved payload to a single authorised channel adapter | Provider response, remote ID, canonical URL and verification status |
| ANA | Analytics and ML | Collect metrics, evaluate content performance and recommend experiments | Metric aggregates, insight, prediction and recommendation record |
| IR | Incident Response | Manage complaints, corrections, takedowns and post-publication problems | Incident case, preserved evidence and escalation record |

RAG, source registry, model gateway, policy engine, budget ledger, job store and audit log are shared infrastructure services, not standalone autonomous agents.

## 5.3 Domain expert catalogue

Initial domains:

1. Indian law and regulation.
2. Finance and economics.
3. Accounting, audit and taxation.
4. Business and management.
5. Technology and automobiles.
6. Artificial intelligence and machine learning.
7. Software engineering and programming.

Each domain can contain sub-specialists, e.g. constitutional law, criminal law, company law, securities, banking, tax, automotive regulation, software architecture or ML evaluation.

The Orchestrator MUST select specialists according to topic relevance. Every expert must not run on every job. Example: a Supreme Court motor-vehicle compensation judgment may invoke legal, automobile-law and insurance/finance specialists in parallel.

## 5.4 Agent contract

Each agent invocation MUST receive a typed job envelope containing:

- `job_id`, `task_id`, `trace_id`, `parent_task_id`;
- `tenant_id`, `brand_id`, and owner context where applicable;
- task type and objective;
- permitted input document IDs and evidence references;
- source filters and temporal/jurisdiction constraints;
- output schema and completion criteria;
- allowed tool IDs and permission classes;
- model policy and token/cost ceiling;
- deadline, max attempts and max tool calls;
- idempotency key;
- required approval state;
- correlation and audit metadata.

Every agent response MUST be structured and include:

- status;
- result payload matching the schema;
- evidence/source references;
- assumptions and limitations;
- confidence/uncertainty fields where appropriate;
- warnings or unresolved conflicts;
- tool/model usage and cost;
- next-step recommendation;
- execution trace identifiers.

Free-form prose alone is not a valid inter-agent contract.

## 5.5 Job lifecycle

Permitted states:

`CREATED -> QUEUED -> RUNNING -> WAITING_FOR_DEPENDENCY -> WAITING_FOR_REVIEW -> APPROVED -> DISPATCHED -> SUCCEEDED`

Failure/terminal states:

`RETRY_WAIT`, `FAILED`, `BLOCKED_POLICY`, `BLOCKED_BUDGET`, `CANCELLED`, `EXPIRED`, `PARTIAL`, `RECONCILIATION_REQUIRED`.

A task may not jump from `RUNNING` to external publication without the necessary approval and policy checks. State transitions must be validated server-side and persisted transactionally.

## 5.6 Orchestration algorithm

1. Accept a scheduled event, source event, watchlist event or owner request.
2. Normalise it into a job request and assign a unique idempotency key.
3. Validate tenant/brand scope, task policy, budget and source permissions.
4. Resolve relevant capabilities from the registry.
5. Build a directed acyclic graph (DAG) of dependent tasks.
6. Execute independent acquisition and specialist analysis tasks in parallel subject to concurrency, quota and budget.
7. Persist each output and evidence reference before scheduling dependent tasks.
8. Reconcile disagreements and missing evidence.
9. Route the result to EIC, QC and LR according to content risk.
10. Place any required owner review in the approval queue.
11. After approval, let S generate channel adaptations and let PUB enqueue one channel-specific delivery per configured provider.
12. Verify the external result and update the publication ledger.
13. Trigger ANA after authorised metrics become available.
14. Close the workflow with a reproducible report and costs.

The Orchestrator MUST enforce maximum depth, maximum tool calls, maximum model calls, maximum cost, timeout and retry limits. No agent may recursively spawn unbounded agents.

## 5.7 Retry and recovery rules

- Retry network timeouts, 429s and transient 5xx responses with bounded exponential backoff and provider `Retry-After` guidance.
- Do not retry authentication, permission, schema, policy or budget failures without corrective action.
- Never retry an external side effect blindly. First query/reconcile the provider using its remote ID or idempotency key.
- Recover stale leases using a persisted heartbeat/lease-expiry mechanism.
- Missed schedules must be caught up from durable state, not silently discarded.
- A partially completed job must resume from completed task outputs; it must not repeat paid work unnecessarily.
- Every recovery action must be auditable.

---

# 6. Shared knowledge and RAG infrastructure

## 6.1 RAG is retrieval grounding, not model training

Specialist agents will be domain-specific and RAG-grounded. Adding new judgments, statutes, datasets, articles or technical documentation updates the retrievable knowledge corpus; it does not automatically retrain the foundation model.

Default approach:

- domain-specific instructions and output schemas;
- source-authority policies;
- source-aware and time-aware retrieval;
- hybrid search;
- citations to exact passages/pages/paragraphs;
- structured reasoning outputs;
- evaluation datasets and regression tests;
- human review for consequential claims.

Fine-tuning or custom model training is a separate later decision. It requires a specific quality problem, rights to use the data, privacy assessment, a held-out evaluation set, reproducible training and an independently approved cost model.

## 6.2 Knowledge ingestion pipeline

`Discover -> Fetch -> Validate -> Preserve Raw -> Extract -> Normalise -> Deduplicate -> Segment -> Attach Metadata -> Index -> Link Entities -> Evaluate Retrieval -> Publish to Knowledge Store`.

Raw document bytes must be immutable after ingestion. Corrections or changed source documents create new versions.

## 6.3 Required source/document metadata

- source ID and authority;
- source tier/reliability classification;
- canonical URL and retrieval URL;
- document title and document type;
- issuing institution/court/regulator;
- jurisdiction;
- author/issuer where known;
- event/decision date;
- publication/upload date;
- effective/commencement date where applicable;
- retrieval timestamp;
- version identifier;
- SHA-256 checksum;
- language;
- original MIME type;
- extraction method and confidence;
- page/paragraph/section offsets;
- access terms and licence status;
- retention and privacy classification;
- status: active, superseded, withdrawn, corrected, inaccessible or archived.

## 6.4 Hybrid retrieval algorithm

1. Parse user question and identify entities, legal citations, dates, jurisdiction and domain.
2. Apply hard filters first: tenant permissions, source access, jurisdiction, validity interval, document status and date requested.
3. Run lexical/full-text retrieval for exact words, section numbers, case citations, identifiers and defined terms.
4. Run semantic/vector retrieval for conceptually related passages when useful.
5. Expand through structured relations: Act -> provision -> amendment -> commencement -> judgment -> citation -> subsequent treatment.
6. Rerank candidates using source authority, exact relevance, temporal correctness, document status and passage specificity.
7. Deduplicate overlapping passages while preserving all source IDs.
8. Return a bounded context bundle containing exact source passages, page/paragraph identifiers, timestamps and confidence metadata.
9. Ask the model to answer only from the retrieved evidence and explicitly state when the evidence is insufficient.
10. Validate that every material factual/legal claim maps to one or more source references.
11. Reject or send to human review if citations cannot be verified or the answer conflicts with current temporal state.

## 6.5 Retrieval quality measures

- Recall@K for known relevant source passages.
- Precision@K.
- MRR / nDCG for ranked evidence.
- Citation precision (does cited passage support the proposition?).
- Citation completeness (are material propositions cited?).
- Temporal correctness (was the provision/current text in force at the queried date?).
- Jurisdiction correctness.
- Unsupported-claim rate.
- Source freshness and stale-document rate.

Retrieval similarity is not proof of truth. The canonical source and exact passage remain the authority.

## 6.6 Domain agent profile

Every specialist profile must define:

- domain and permitted subdomains;
- purpose and scope;
- system instruction version;
- supported languages;
- source tier priorities;
- source exclusions and rights conditions;
- temporal and jurisdiction filters;
- approved retrieval collections;
- approved tools and permission scopes;
- output JSON schema;
- risk class;
- model routing policy;
- token and cost budget;
- evaluation corpus and release threshold;
- reviewer requirements;
- failure taxonomy;
- profile version and change history.

---

# 7. Source acquisition, trend intelligence and current affairs

## 7.1 One acquisition infrastructure, multiple discovery strategies

Trend Intelligence (T), Current Affairs (C), Legal Intelligence (L) and Watchlist Research (W) share a source registry, fetch scheduler, normalisation service, deduplication service, event store and evidence system.

They MUST NOT become four competing scrapers or separate article databases. Their queries, source lists, prioritisation and classification rules remain domain-specific.

## 7.2 Source registry

Each source record should include:

- source ID, name, institution/publisher and category;
- official/secondary/discovery status;
- source tier and authority notes;
- URL or feed endpoint;
- retrieval method (API, RSS, sitemap, public HTML, document download, manual);
- licence/terms/robots review status;
- rate limits and polling interval;
- last successful run and next scheduled run;
- health status and recent error;
- parser/connector version;
- language and geographic coverage;
- whether it is primary evidence or discovery-only.

Source tiers:

- **Tier A:** official court, legislature, Gazette, ministry, regulator, government or primary institutional source.
- **Tier B:** established legal, business, research or professional publication.
- **Tier C:** discovery-only public commentary, discussion or unverified sources.

Tier B/C sources may discover a topic. Legal conclusions and important legal propositions must be anchored to Tier A sources wherever available.

## 7.3 Monitoring sources

The initial source registry should consider:

- Supreme Court of India and its judgment/search portals;
- High Court official websites and eCourts services;
- official tribunal and appellate tribunal websites;
- eGazette of India and State Gazettes;
- India Code and Legislative Department;
- Parliament and State Legislature bill/legislative business records;
- ministry and statutory regulator notifications;
- RBI, SEBI, MCA, IRDAI, CCI, TRAI, tax authorities, MoRTH, MeitY and other relevant regulators;
- approved RSS feeds and established legal/news publishers for discovery;
- owner-defined sources and subject watchlists.

This is a configurable registry, not a claim that all sources can be automatically accessed. Qoder must inspect actual access methods and terms. If a source is blocked, authenticated, CAPTCHA-protected or has no permitted programmatic interface, mark it as partial/manual rather than bypassing the restriction.

## 7.4 Source polling and fetch algorithm

1. Load due sources by priority, health and configured polling interval.
2. Check budget and request quota.
3. Use conditional requests (`ETag`, `Last-Modified`) where supported.
4. Fetch only changed content.
5. Record request metadata and status.
6. Store original bytes and checksum where permitted.
7. Parse document metadata and publish/update dates.
8. Compare content hash and canonical identifiers.
9. Emit new/changed/unchanged/inaccessible event.
10. Schedule retry or next check with bounded backoff.
11. Update coverage and source health dashboard.

Unchanged sources must not trigger unnecessary LLM calls.

## 7.5 Deduplication and event clustering

Use a multi-stage strategy:

- exact checksum match;
- canonical URL and publisher ID match;
- normalised title similarity;
- shared case citation, Act/section, regulator, event/entity or document identifier;
- semantic similarity as candidate generation only;
- temporal proximity and source relationship;
- human merge/split review for ambiguous clusters.

Do not merge two different orders in the same case, separate amendments, corrigenda or different versions of a judgment simply because titles are similar.

Store the cluster's primary event identity and all supporting source records.

## 7.6 Trend topic scoring

A configurable initial score can be used:

`TopicScore = 0.15*SourceQuality + 0.15*BrandRelevance + 0.10*Timeliness + 0.10*Novelty + 0.15*Significance + 0.10*AudienceDemand + 0.15*EvidenceStrength + 0.05*Actionability + 0.05*FormatFit - RiskPenalty - FatiguePenalty`.

All component scores must be normalised to a common range and retained for explanation. Weights are initial defaults and must be versioned and calibrated from editorial results; they are not fixed truths.

Trend velocity must distinguish:

- frequency of distinct sources;
- new independent confirmations;
- growth versus repeated syndication;
- first publication and event date;
- geographic/audience relevance;
- whether primary evidence exists.

A topic cannot be promoted solely because it is viral.

---

# 8. Indian Legal Intelligence and Law Tracker

## 8.1 Purpose

This is a core LexBrief subsystem. It monitors Indian legal and regulatory changes, records their actual lifecycle, connects decisions/instruments to affected Acts and sections, creates verifiable legal briefs, and triggers watchlist alerts.

It is not a generic news category and it must not claim comprehensive national coverage where sources are unavailable.

## 8.2 Monitored legal developments

- Supreme Court judgments and orders.
- High Court judgments and orders.
- Important tribunal and appellate tribunal decisions.
- Bills introduced and legislative progress.
- Bills passed by the relevant Houses.
- Presidential/Governor assent and reservation events where relevant.
- Gazette publication of Acts.
- Commencement notifications.
- Partial and phased commencement.
- Amendments, substitutions, insertions and omissions.
- Repeals and supersession.
- Rules, regulations, schemes, notifications and circulars.
- Regulatory directions and official government orders.
- Corrigenda and clarifications.
- Subsequent judicial treatment: stay, review, appeal, modification, reversal, overruling, reference, following or distinguishing.

## 8.3 Legislation lifecycle model

Never conflate a Bill, passed Bill, assented Act, Gazette publication and law in force.

Track independent lifecycle events such as:

`BILL_INTRODUCED -> HOUSE_PASSED -> REQUIRED_HOUSES_PASSED -> ASSENT_PENDING -> ASSENT_RECEIVED -> GAZETTE_PUBLISHED -> COMMENCEMENT_SPECIFIED -> PARTIALLY_IN_FORCE / FULLY_IN_FORCE`.

Other valid outcomes include `RESERVED`, `RETURNED`, `WITHDRAWN`, `LAPSED`, `AMENDED`, `REPEALED`, `SUPERSEDED`, `CORRIGENDUM_ISSUED`.

The exact transition depends on the constitutional/statutory process and instrument type. Do not apply a simplistic central-Bill state machine to every State instrument.

Store separately:

- introduction date;
- passage date by each House;
- assent date;
- Gazette publication date;
- appointed/commencement date;
- section-specific commencement date where applicable;
- repeal/effective date;
- source retrieval date.

An Act without a verified commencement date must not be represented as fully in force. A part-commenced Act must expose the commencement state by provision where the source permits.

## 8.4 Judgment extraction contract

Extract when available:

- case title, case number and neutral/reporter citation;
- court and jurisdiction;
- bench strength and judge names;
- decision date and separate upload/publication date;
- case type and procedural stage;
- parties and relevant facts;
- issues and questions of law;
- statutes and sections considered;
- arguments if identifiable from the document;
- holding and ratio decidendi;
- obiter dicta where identifiable;
- operative directions and relief;
- concurring/dissenting opinions;
- earlier authorities considered;
- paragraph/page references;
- subsequent treatment status and verification date.

Do not invent missing fields. Use `unknown`, `not stated` or `not extracted` as appropriate. OCR-derived text must retain confidence and the original PDF.

## 8.5 Precedential significance

For each case, assess:

- court and territorial jurisdiction;
- bench strength;
- whether the issue was decided or merely discussed;
- holding versus obiter;
- majority versus dissent;
- final versus interim/procedural order;
- whether it follows, distinguishes, overrules or refers an earlier authority;
- subsequent stay/review/appeal/modification/reversal where verified.

Do not call every new judgment a landmark. Do not state that an appeal automatically stays a judgment. Do not say a High Court judgment binds all India. Do not treat a reference to a larger Bench as a final ruling on the referred issue.

## 8.6 Statutory versioning and section comparison

Each Act and relevant subordinate instrument needs a version timeline. Preserve the original and each applicable amended version, including exact source and commencement.

Section-level diff classifications:

- insertion;
- substitution;
- omission;
- repeal;
- definition change;
- schedule change;
- renumbering;
- consequential amendment;
- commencement-only change;
- corrigendum/correction.

A statutory comparison must show the previous text, new text, amendment source, effective date and verification status. Do not silently overwrite old text or mix versions from different dates.

## 8.7 Legal impact brief schema

Every significant legal update should contain:

1. What happened?
2. Primary source and exact link.
3. Decision/publication/assent/commencement dates as applicable.
4. Instrument or case status.
5. Relevant Acts, rules and sections.
6. Earlier legal position, with source.
7. Exact change or clarification.
8. Judicial reasoning and operative effect.
9. Persons/industries affected.
10. Practical implications and compliance steps, where supported.
11. Pending commencement, implementing rules, appeals or unresolved issues.
12. Jurisdiction and precedential limitations.
13. Source citations and paragraph/page references.
14. Verification timestamp and human-review status.

Clearly label official text, extracted fact, AI-generated explanation, editorial opinion and unresolved question.

## 8.8 Legal alert priority

- **Critical:** commencement/compliance deadline, binding order with immediate operational consequence, verified urgent regulatory direction.
- **High:** significant Supreme Court/tribunal/regulatory development affecting a watched subject or user workflow.
- **Normal:** relevant new judgment or amendment with no immediate action.
- **Informational:** Bill progress, consultation, draft rules or secondary reporting requiring further confirmation.

Alert deduplication must account for material lifecycle changes. A Bill passing another House is a new lifecycle event, not a duplicate; unchanged copies of a judgment are duplicates.

## 8.9 Initial cadence

Use per-source configuration rather than fixed code constants. Suggested starting intervals, subject to source terms and limits:

- Supreme Court official indexes: every 4–6 hours where permitted.
- Gazette/Central legislative sources: every 4–6 hours where available.
- High Court indexes: 6–12 hours where practical and permitted.
- Tribunal updates: daily or source-specific.
- State legislation/Gazette sources: daily where no better feed exists.
- Saved Act/section comparison: upon a new instrument and daily change checks.

A failed source must be visible as a monitoring gap, not interpreted as “no new law”.

---

# 9. Editorial strategy and content production

## 9.1 Brand configuration

Create a versioned Brand Studio record containing:

- public brand name and tagline;
- approved biography and professional facts;
- qualifications and experience only when owner-confirmed;
- verified project records;
- audience profiles;
- editorial pillars and weights;
- preferred language(s);
- tone and writing principles;
- prohibited claims and restricted topics;
- visual identity, typography and colour tokens;
- logo and approved assets;
- official social handles and website metadata;
- approved calls to action;
- author disclosure and editorial policy.

Unknown fields remain empty or display “not provided”. The AI MUST NOT invent first-person experiences, employment, education, credentials, achievements or personal opinions.

Initial editorial-pillar allocation may be configured as:

- Indian law and regulation: 35%.
- Law x business x technology: 30%.
- Business and financial intelligence: 20%.
- Building and learning in public: 15%.

These are configurable starting weights, not mandatory post quotas.

## 9.2 Editorial series

Configurable examples:

- The Legal Signal.
- Boardroom & Bytes.
- One Judgment, One Lesson.
- Building Mohith's Brief.
- The Weekly Brief.

The system should track series performance and editorial consistency but must not force a topic into a series where it does not fit.

## 9.3 Topic-to-content workflow

1. Receive a topic/event/legal alert/research request.
2. Build a canonical dossier and evidence set.
3. Select relevant domain experts and execute them in parallel.
4. Reconcile conflicting findings and unresolved facts.
5. EIC creates the editorial brief: audience, angle, thesis, key claims, limitations and desired outcome.
6. Generate the website anchor article or internal research report.
7. Generate channel-native derivatives with one shared parent content ID.
8. Add creative requirements (graphic, carousel, thumbnail, short-form video storyboard).
9. Run QC and legal/IP/privacy risk gates.
10. Create owner approval record or apply the configured low-risk autopilot policy.
11. Schedule and publish through the approved connector.
12. Verify publication and collect metrics.

## 9.4 Output package by platform

Depending on topic and channel enablement:

- Website anchor article.
- LinkedIn personal-profile post.
- Facebook Page post.
- X post or multi-post thread.
- Instagram carousel.
- Instagram Reel script and video.
- YouTube Short script/video, title and description.
- Threads post or thread.
- Newsletter excerpt.

These are adaptations, not duplicated copies. Each must preserve the parent research dossier, source references and approved factual claims.

## 9.5 Editorial content schema

Each content package should store:

- parent content ID;
- topic/event/legal development ID;
- canonical research dossier ID;
- target audience and intent;
- editorial pillar/series;
- headline/title/hook;
- thesis and key claims;
- source/evidence links;
- content version and prompt version;
- author/brand facts used;
- format and destination;
- creative assets and media hashes;
- risk and QC results;
- approval state;
- scheduled time and timezone;
- publication state and remote URL;
- analytics linkage.

---

# 10. Quality control, legal risk and incident response

## 10.1 Independent quality gates

QC must be a pipeline of independent checks, not a single AI self-approval.

### Factual and evidence QC

- every material claim has source references;
- dates, names, figures, citations and quotations match source;
- no unsupported inference is presented as fact;
- conflicting sources are surfaced;
- legal propositions use the correct jurisdiction, version and date;
- a citation must actually support the attached proposition;
- claims requiring primary-source evidence cannot pass on commentary alone.

### Editorial QC

- correct audience and editorial angle;
- no misleading or sensational headline;
- no unsupported certainty;
- clear distinction between fact, analysis and opinion;
- grammar and readability;
- originality and repetition check;
- platform-native structure;
- consistency with brand voice.

### Technical QC

- character limits and format constraints;
- image/video size, aspect ratio, file integrity and codec checks;
- links and canonical URL;
- valid metadata and structured output;
- subtitle/caption integrity;
- no blocked or missing media;
- valid provider payload.

### Rights and risk QC

- defamation and unverified allegations;
- copyright and substantial reproduction;
- trademark misuse;
- privacy/personal data;
- intellectual property;
- legal and financial claim risk;
- platform rules and disclosure requirements.

## 10.2 Risk classes and approval

| Risk | Example | Required route |
|---|---|---|
| Low | Routine public-source explainer with verified sources and no personal allegation | May be eligible for owner-configured autopilot after QC and channel policy checks |
| Medium | Business interpretation, disputed topic or uncertain secondary reporting | Owner review by default until category explicitly authorised |
| High | Criminal allegation, active litigation, sensitive politics, unsettled legal interpretation, consequential financial claim, personal biography claim | Mandatory human review; no autopublish |
| Blocked | Unsupported allegation, private data misuse, rights violation, prohibited content or policy failure | Block publication; provide remediation/escalation |

Owner approval is the default. Autopilot can only be enabled for explicitly defined categories and must be revocable instantly.

## 10.3 Quality decision algorithm

Hard failures override any numeric score. If any mandatory source, rights, policy or risk gate fails, content is blocked or routed for human review.

For non-blocked drafts, record independent scores for:

- factual support;
- citation accuracy/completeness;
- relevance;
- clarity;
- originality;
- brand fit;
- format compliance;
- risk.

Do not use a single average score to hide a failed legal citation or unsupported claim. Thresholds must be calibrated against reviewed samples and versioned.

## 10.4 Incident response

Incident categories:

- copyright claim;
- defamation complaint;
- privacy complaint;
- trademark/IP dispute;
- platform warning or takedown;
- factual correction;
- incorrect legal citation or legal-status report;
- security/credential incident;
- unauthorised publication;
- brand/reputation concern.

Incident process:

1. Create incident ID and classify severity.
2. Preserve original content, versions, prompt/model traces permitted by policy, source documents, approvals, publication ID and timestamps.
3. Identify affected channel and response deadline if verified.
4. Pause or restrict only the affected item/channel where appropriate.
5. Notify owner and prepare evidence dossier.
6. Route legal responses/appeals/admissions to owner and qualified counsel.
7. Record decision and resolution.

The system MUST NOT automatically admit liability, contact complainants, file legal replies, submit appeals or destroy evidence.

---

# 11. Publishing, social platform and distribution requirements

## 11.1 Target destinations and account types

| Destination | Intended account | Status / implementation note |
|---|---|---|
| Instagram | Creator / professional account | Preserve and validate existing direct Graph API adapter. |
| Facebook | New Mohith's Brief Page | Owner must create Page and authorise it before live connection. |
| LinkedIn | Personal profile | Verify authorised official API eligibility; otherwise provide a ready-to-publish pack. |
| YouTube | Channel, including Shorts | Preserve and validate existing upload adapter. |
| X | Intended X/Twitter account | Implement official API with current metered pricing and OAuth permissions verified live. |
| Threads | Threads account | Treat separately from X; verify official API and account eligibility. |
| Website | mohithbrief.in | Full CMS and publishing integration. |

One account must not be connected until the owner authorises it. Mock connectors are mandatory during development.

## 11.2 Single-publisher rule

Exactly one active publishing provider may be configured per channel at any time. It may be a direct adapter or an approved third-party scheduler, but never both for the same item.

Connector configuration must record:

- channel;
- account identity;
- provider;
- API version;
- permission scope;
- connected status;
- credential reference (never raw secret);
- last health check;
- publisher enablement;
- cost model;
- fallback mode.

## 11.3 Publication state machine

`DRAFT -> QC_PASSED -> WAITING_APPROVAL -> APPROVED -> SCHEDULED -> QUEUED -> SUBMITTING -> REMOTE_ACCEPTED -> VERIFIED_PUBLISHED`.

Failure/other states:

`REJECTED`, `BLOCKED`, `CANCELLED`, `FAILED_RETRYABLE`, `FAILED_FINAL`, `RECONCILIATION_REQUIRED`, `REMOVED_OR_TAKEN_DOWN`.

A provider's HTTP 200/202 response is not necessarily proof that a post is publicly visible. Use provider-returned IDs/URLs and a documented verification method.

## 11.4 Idempotency and duplicate prevention

Create a deterministic delivery key from:

`parent_content_id + channel + content_version + connector_id + media_manifest_hash`.

Before retrying a timed-out publication, reconcile against provider status where supported. Record one delivery attempt per request. Prevent duplicate publishers and repeated job execution from generating multiple public posts.

## 11.5 Scheduler

The scheduler should consider:

- channel availability and rate limits;
- owner-approved content window;
- time zone;
- content priority and freshness;
- competing posts and frequency caps;
- channel-specific historic performance where sufficient evidence exists;
- media processing readiness;
- approval expiry;
- API budget;
- source/legal update urgency.

It recommends time windows; it must not claim an exact universally optimal time. High-priority legal commencement alerts may override ordinary queue order only under configured urgent-publication policy and owner approval.

## 11.6 Prohibited social automation

No mass following, mass liking, spam comments, unsolicited DMs, fake engagement, evasion of rate limits or unauthorised scraping. All connector behaviour must comply with current platform terms and permission scopes.

---

# 12. Website and CMS: full target functionality

## 12.1 Website strategic role

Mohith's Brief is an owned publication archive and audience relationship surface, not a site designed only to chase search traffic. It should provide:

- authoritative article URLs and source archives;
- direct newsletter and audience relationships;
- searchable legal and research material where rights allow;
- original tools and structured information;
- clear author/editorial identity;
- human-readable and machine-readable public information;
- measurable referral, direct and conversion pathways.

The website must remain useful if search referrals decline. It must not depend exclusively on GEO rankings or AI citations.

## 12.2 Required public pages

- Home.
- About.
- Articles.
- Legal Briefings.
- Business and Technology.
- Research.
- Projects.
- Newsletter.
- Contact.
- Privacy and relevant legal/editorial policies.
- Series/tag/category landing pages.
- Article detail pages with sources, author, published/updated dates and correction information.

## 12.3 CMS functions

- create, edit, preview, submit, approve, publish, update, unpublish, archive and restore;
- draft autosave and revision history;
- content types, categories, tags and series;
- source/evidence references;
- structured author and publication metadata;
- canonical URL and redirect management;
- featured media and image alt text;
- SEO title/description and social metadata;
- structured data/JSON-LD;
- sitemap and robots configuration;
- broken-link checks;
- internal-link suggestions;
- newsletter and contact content;
- content migration/export;
- staging preview, production deployment and rollback;
- audit history and editor identity.

Use a CMS-neutral content interface. The current evidence indicates no working CMS/site was detectable during the 13 December 2026 read-only audit; verify live status again before implementation.

## 12.4 Site technology and deployment

The strategy baseline recommends server-first and API-first architecture, Astro or equivalent for content-heavy public pages, and a modular backend. The existing project also has a Wrangler/Cloudflare Pages deployment utility. Qoder must create an ADR based on the live repository, hosting price, site needs and owner constraints.

The selected design must support the full required CMS functions even if static generation is used for public delivery. Content storage and CMS workflow must not be conflated with the deployed static bundle.

## 12.5 Search, machine and agent surfaces

Provide:

- semantic HTML and accessibility;
- canonical URLs, sitemaps and structured metadata;
- RSS or equivalent syndication;
- clear publication/update/correction dates;
- public structured records for selected data;
- REST/OpenAPI endpoints where there is a real use case;
- read-only MCP tools only after the underlying API and authorisation model is stable;
- machine usage terms, rate limits and clear API errors.

WebMCP remains experimental and must be feature-flagged with a forms/REST fallback. Do not expose privileged CMS actions to untrusted agents.

## 12.6 Owner approval gates for website operations

The following always require explicit owner approval:

- production DNS changes;
- domain transfer or registrar changes;
- homepage and biography changes;
- public identity/branding changes;
- theme and navigation restructuring;
- plugin installation or paid theme purchase;
- destructive page/content actions;
- production CMS migration;
- changes to mail DNS records including MX, SPF, DKIM and DMARC;
- public launch and irreversible external actions.

Every deployment requires a preview, approval, production result and rollback path. DNS zone records must be backed up before any approved DNS change.

---

# 13. Creative, image and video production

## 13.1 Creative asset workflow

Creative assets should be linked to a parent content ID and have a manifest containing:

- asset ID and type;
- intended channel and dimensions;
- content/version reference;
- source or generation provenance;
- rights/usage status;
- prompt and provider version where applicable;
- file hash;
- format, dimensions, duration and size;
- reviewer status;
- accessibility text/captions;
- final export location.

## 13.2 Images and carousels

Support:

- branded article cover images;
- Instagram carousels;
- LinkedIn graphics;
- thumbnails;
- infographics and charts;
- reusable templates;
- platform export sizes;
- text and citation legibility checks.

Do not produce misleading charts, invented statistics or inaccurate legal labels. Generated images need a configured provider, data-use review and cost record. Text-model subscription does not imply image-generation entitlement.

## 13.3 Video workflow

Support:

- short-form video script;
- scene-by-scene storyboard;
- voiceover script;
- captions and subtitle files;
- visual asset selection;
- optional approved audio/narration provider;
- deterministic FFmpeg assembly;
- channel-specific duration, resolution, aspect ratio and codec validation;
- thumbnail, title, description and tags;
- render logs and file verification.

Do not mark a video complete until a valid playable output exists. Do not mark it published until the platform response and verification record exist.

---

# 14. Analytics, attribution and machine-learning programme

## 14.1 Objective

The analytics system must improve the editorial and distribution decisions of Mohith's Brief. Its objective is not simply to maximise views or likes.

It should answer:

- Which topics earn qualified attention from the intended audience?
- Which topics lead to saves, shares, meaningful comments, clicks and return visits?
- Which formats work for which topics and channels?
- Which content leads to website visits, newsletter registrations or repeat engagement?
- Which source and research methods produce content that readers trust and use?
- What does AI-mediated discovery contribute to visibility, visits and conversions?
- What should be repeated, improved, tested or stopped?

## 14.2 Metric hierarchy

### Level 1 — Distribution

- eligible impressions;
- reach;
- views;
- unique viewers where exposed;
- follower/subscriber growth;
- distribution failures and delivery rate.

### Level 2 — Consumption quality

- video completion and average watch time where available;
- carousel completion/swipe depth where available;
- engaged time;
- return visits;
- saves/bookmarks;
- shares/reposts;
- meaningful comments/replies.

### Level 3 — Intent and conversion

- qualified website clicks;
- article engaged sessions;
- newsletter signups;
- profile visits;
- enquiry/contact actions;
- research or tool usage;
- returning subscribers/readers.

### Level 4 — Business and brand value

- qualified leads;
- paid conversion when monetisation exists;
- retention and repeat usage;
- revenue attribution where measurable;
- customer acquisition cost where paid acquisition is used;
- content production cost per qualified outcome.

Platform-specific measures must not be compared as if they were identical. “Not exposed by platform” is distinct from zero.

## 14.3 Event instrumentation

At minimum, implement events for:

- topic discovered, ranked, selected or rejected;
- research dossier created and verified;
- content brief created;
- draft created and versioned;
- QC passed/failed;
- review requested, approved or rejected;
- scheduled, queued, submitted, accepted and verified published;
- publication removed/corrected;
- analytics snapshot collected;
- website page viewed, engaged, clicked or converted where consent and tracking policy permit;
- newsletter subscribed/unsubscribed;
- AI citation visibility test executed;
- source crawler request where reliably identifiable;
- tool/model call and cost.

Each event should contain event ID, timestamp, timezone, tenant/brand, content ID, channel, campaign/UTM, source and schema version. Do not include unnecessary personal data.

## 14.4 Content feature taxonomy

Store structured attributes for every content item:

- topic and subtopic;
- editorial pillar and series;
- legal/business/technology category;
- topic freshness and source count;
- primary-source strength;
- novelty and significance;
- audience segment;
- intended user task;
- content angle;
- hook type;
- format;
- length/duration;
- media type;
- visual style/template;
- CTA type;
- publication channel;
- publication time/day;
- research complexity;
- human-review level;
- production effort/cost;
- risk category;
- content version and prompt/model versions.

This taxonomy is necessary for analytics; free-form topic labels alone are not adequate for a reusable ML programme.

## 14.5 Metric definitions

Where the platform exposes the required fields:

- `engagement_rate_by_reach = meaningful_interactions / reach`.
- `save_rate = saves / reach`.
- `share_rate = shares / reach`.
- `qualified_click_rate = qualified_clicks / impressions`.
- `newsletter_conversion = confirmed_subscriptions / eligible_landing_sessions`.
- `video_completion_rate = completed_views / started_views`.
- `publication_success_rate = verified_publications / approved_dispatches`.
- `source_freshness = time_of_detection - source_publication_time`.
- `research_to_publish_latency = verified_publication_time - dossier_ready_time`.
- `correction_rate = corrected_publications / verified_publications`.

Metric denominators, time windows and platform-specific availability must be stored with the value.

## 14.6 Content performance score

A configurable, platform-specific score may combine normalised metrics:

`PerformanceScore = w1*ReachPercentile + w2*ConsumptionQuality + w3*SaveShareSignal + w4*QualifiedClickSignal + w5*ConversionSignal - w6*NegativeFeedbackPenalty`.

Rules:

- use percentile or robust normalisation within channel, format and comparable time window;
- do not compare raw Instagram views with LinkedIn impressions;
- shrink small-sample scores toward the channel/format baseline;
- record missing metrics as missing, not zero;
- keep the component scores visible;
- update weights only through versioned experiments and owner-approved strategy changes;
- never let one viral post automatically redefine brand strategy.

## 14.7 ML roadmap

### Stage 0 — Instrumentation and descriptive analytics

Before machine learning, ensure event completeness, metric definitions, consistent content taxonomy, connector coverage and reconciled publication records.

Deliverables:
- channel dashboards;
- content cohort reports;
- source-to-publication funnel;
- cost per content item;
- topic/format breakdown;
- weekly and monthly editorial review.

### Stage 1 — Diagnostic and rule-based recommendations

Use descriptive statistics and transparent rules to identify:
- formats with consistent above-baseline retention;
- topics with high saves/shares but low clicks;
- topics that drive qualified visits;
- weak hooks or early video drop-off;
- topics with high research cost and low utility;
- posting frequency saturation;
- source/coverage gaps.

These recommendations should be interpretable and owner-reviewable.

### Stage 2 — Supervised ML when data volume permits

Candidate models:

- topic relevance/priority classifier;
- expected engagement/conversion regression;
- format/content-structure ranking model;
- posting-window response model;
- content fatigue/repetition detector;
- topic cluster and audience-interest model.

Start with interpretable baselines (regularised regression, logistic regression, gradient-boosted trees or learning-to-rank) rather than large deep models. Select the model only after an offline comparison on chronological holdout data.

### Stage 3 — Controlled experimentation

Run controlled content experiments where platform rules and audience size permit:

- hook variants;
- content length;
- carousel versus video;
- CTA type;
- structure and visual template;
- posting window.

Keep the topic and audience as comparable as practical. Define one primary metric and guardrail metrics before the experiment. Avoid changing multiple variables simultaneously where causal interpretation matters.

### Stage 4 — Contextual optimisation

A contextual bandit or similar adaptive experiment may be evaluated only after sufficient, reasonably balanced observations exist, experiments are ethical/platform-compliant, and safe exploration limits are defined. It must not choose sensitive political/legal framing or publish unapproved copy.

## 14.8 Training and evaluation requirements

- Use chronological train/validation/test splits; random splits can leak future trends.
- Exclude future-derived metrics from features used to predict earlier outcomes.
- Keep a simple baseline model.
- Measure MAE/SMAPE for prediction, precision/recall and calibration for classification, nDCG@K for ranking, and uplift/credible intervals for experiments.
- Report uncertainty and sample size.
- Monitor drift by platform, format, topic and time.
- Store feature schema, model version, training dataset version and evaluation report.
- Retraining is triggered by data volume, drift or a planned schedule; not every time a post arrives.
- Recommendations remain advisory until approved. No ML model may modify the brand facts registry, legal-risk policy, approval settings or API budget.

## 14.9 AI visibility and human-versus-agent traffic

Distinguish five separate measurements:

1. crawler requests seen at edge/origin;
2. verified crawler identity where the provider publishes a verifiable method;
3. synthetic AI answer/citation tests performed under permitted access;
4. human visits referred from AI systems;
5. conversions and repeat relationships.

Do not infer that a crawler request means a brand was cited. Do not infer a human AI referral from a direct visit. User-agent strings alone can be spoofed. Use verified IP or provider validation methods where available; otherwise classify as claimed/unverified/unknown bot.

Synthetic citation monitoring must store prompt, provider/surface, model/version if exposed, locale, time, output reference, citations, test method and reproducibility limits. Do not scrape private interfaces or violate provider terms. Do not sell an opaque universal “AI visibility score”.

## 14.10 ML governance

- preserve raw metrics and corrected snapshots;
- document data collection and platform terms;
- apply data minimisation and consent requirements;
- maintain experiment registry and model registry;
- retain a human-readable recommendation explanation;
- make model rollback possible;
- prevent feedback loops where the model only promotes past winners and suppresses novel subjects;
- include editorial diversity and source reliability constraints;
- never optimise toward outrage, harassment or misleading engagement.

---

# 15. Skill and tool registry

## 15.1 Purpose

Agent J is a governed execution capability, not a universal permission to use every installed tool.

The registry should include:

- internal LexBrief skills;
- research and retrieval connectors;
- cloud model providers;
- image/video generation providers;
- FFmpeg and deterministic media utilities;
- platform publishing adapters;
- website/CMS/deployment tools;
- analytics connectors;
- search and source connectors;
- installed development skills/tools relevant to Qoder implementation.

## 15.2 Tool metadata

Each tool entry MUST store:

- stable tool ID and version;
- provider and endpoint;
- description and allowed workflow stages;
- input/output JSON schema;
- required permission scopes;
- data sensitivity level;
- network allowlist;
- price/cost model;
- rate limit and timeout;
- idempotency support;
- retry policy;
- known failure codes;
- data-retention/use terms reference;
- status and verification date;
- owner approval requirements.

## 15.3 Tool selection algorithm

1. Filter tools by task capability and allowed workflow stage.
2. Filter by permissions, data sensitivity and source/region restrictions.
3. Filter by current availability and lifecycle status.
4. Filter by budget and expected cost.
5. Rank remaining options by quality/evaluation score, reliability, latency, portability and cost.
6. Select the least costly option that meets the quality threshold.
7. Record the selection reason and alternatives.
8. If no tool qualifies, fail safely and report the blocker.

No provider fallback may bypass the API hard stop or data-use restrictions.

---

# 16. AI model gateway and API cost management

## 16.1 Provider architecture

All production language-model calls MUST pass through one provider abstraction/gateway. Existing application modules must not call provider SDKs or model endpoints directly.

The gateway should support:

- provider/model registry;
- structured outputs and schema validation;
- text and multimodal capability flags where actually supported;
- token usage and cached token usage;
- request/response IDs;
- latency and retry metadata;
- cost estimates before invocation where possible;
- actual cost after usage reports;
- model lifecycle/deprecation status;
- typed provider errors;
- prompt version and task name;
- content/data sensitivity policy;
- per-workflow and per-month quotas.

## 16.2 Candidate model selection

The 15 December 2026 research identified Claude Haiku 5.5, GPT-6 Luna and Gemini 3.5 Flash-Lite as candidates for the LexBrief golden-set evaluation. These are candidates, not a permanent selection. Qoder MUST re-verify exact identifiers, current pricing, data-use terms, structured output, availability, context, rate limits and deprecation notices at implementation time.

Choose using the existing frozen golden set plus expanded domain-specific evaluations. A valid JSON response is not evidence that its values are true.

## 16.3 Model routing

Routing may select models by task class:

- low-risk classification/routing;
- extraction;
- research synthesis;
- specialist legal/financial analysis;
- editorial drafting;
- quality review;
- image/video metadata.

However, routing must not choose a weaker model if it fails the task's evaluation threshold. High-risk legal and factual tasks require evidence-first controls and human review, not merely a more expensive model.

## 16.4 Price registry and cost ledger

Price registry fields:

- provider, model and endpoint;
- unit (input token, output token, image, request, post, read, storage, etc.);
- price and currency;
- cached/batch rates if applicable;
- effective_from/effective_to;
- source URL;
- retrieved_on/verified_on;
- plan eligibility and data terms;
- lifecycle status.

Every actual usage record must store provider/model/endpoint, task, request ID, input/output/cached tokens or endpoint units, USD or native currency cost, actual FX rate, INR cost, tax/fees when known, timestamp, retry attempt and workflow ID.

## 16.5 Budget policy

API budget: ₹1,000/month. Warning at ₹640. Automated paid API stop at ₹800. Remaining ₹200 is protected for owner-controlled reserve only. No auto-top-up, no auto-upgrade and no provider fallback to circumvent a stop.

At ₹800 automated spend:

- stop new paid API requests before dispatch;
- let deterministic local processing and already-persisted workflows finish where safe;
- do not discard completed work;
- mark blocked jobs `BLOCKED_BUDGET`;
- inform the owner of remaining reserve and the blocked workflow;
- only resume after an explicit owner action that complies with the budget rule.

Hosting budget: ₹500/month, separate. Track actual subscription, storage, compute, egress, domains (monthly accrual where practical), backups and paid add-ons. If the required production infrastructure cannot fit, produce a transparent cost/availability warning and a reduced but honest architecture; do not conceal cost or claim unsupported availability.

## 16.6 Cost-control techniques

- deterministic processing before LLM invocation;
- hash-based change detection;
- cache reusable source extraction and retrieval;
- avoid repeated model calls for unchanged content;
- batch non-interactive tasks where supported and appropriate;
- prompt caching where actually supported;
- per-job/token/output caps;
- bounded retries;
- task-specific small models where evaluation passes;
- owner alerts and budget forecasting.

---

# 17. Data model and canonical records

Qoder must reuse existing equivalent entities. The following is the target logical model, not a mandate to create duplicate tables.

## 17.1 Identity and configuration

- users / owner identity;
- tenants and brands;
- brand facts and fact provenance;
- brand versions and approval history;
- audiences, pillars, series and policies;
- account connections and connector settings.

## 17.2 Source and knowledge data

- legal/news/general source registry;
- source runs and health;
- raw documents and versions;
- document metadata;
- extracted passages/chunks;
- entities and entity aliases;
- events and event-source links;
- topic clusters;
- evidence claims and evidence links;
- retrieval traces and evaluation results.

## 17.3 Legal domain

- legal instruments;
- legislative lifecycle events;
- Bills and Acts;
- Act versions;
- statutory provisions;
- statutory amendments and section diffs;
- commencement events;
- delegated legislation;
- judgments and orders;
- courts, benches and judges;
- judgment citations;
- statutes/sections considered;
- subsequent treatment records;
- legal subjects;
- watchlists and alerts;
- legal impact briefs;
- legal verification records.

## 17.4 Agent and workflow

- agent profiles and versions;
- tool registry and versions;
- workflow definitions and DAG nodes;
- jobs, tasks and leases;
- run traces and messages;
- model/provider calls;
- policy decisions;
- review tasks and approvals;
- audit events.

## 17.5 Editorial, media and publishing

- content items and content versions;
- editorial briefs;
- content claims/evidence references;
- channel adaptations;
- creative assets and media manifests;
- QC results and risk assessments;
- approval records;
- publishing channel configurations;
- delivery attempts and publication ledger;
- correction/takedown state;
- calendar/schedule entries.

## 17.6 Website and audience

- pages and page revisions;
- articles and taxonomies;
- CMS deployment records;
- redirects and metadata;
- newsletter consent and subscription state;
- contact submissions and retention state;
- SEO observations and site health;
- audience events where lawfully collected.

## 17.7 Analytics and ML

- raw platform metric snapshots;
- website analytics events;
- campaign/UTM links;
- metric definitions and schema versions;
- content feature records;
- cohort aggregates;
- experiments and variants;
- model feature snapshots;
- model registry and predictions;
- recommendations and owner decisions;
- drift/evaluation reports.

## 17.8 Budget and security

- model price registry;
- API/hosting usage ledger;
- monthly budget periods;
- prepaid platform-credit records where relevant;
- credential references (not secrets);
- permission grants and revocations;
- security events;
- incidents and evidence preservation records;
- backups and restore tests.

## 17.9 Data integrity requirements

- immutable source versions and content versions;
- foreign keys and appropriate uniqueness constraints;
- timestamps with timezone awareness;
- exact source identifiers;
- explicit missing/unknown states;
- migrations that preserve rows, indexes, triggers and constraints;
- idempotent ingestion and publication;
- tenant-aware access checks;
- no secrets in application tables or logs.

---

# 18. API, integration and protocol requirements

## 18.1 Integration principles

- use official APIs and documented interfaces;
- verify account eligibility and scopes before enabling a connector;
- store exact API/provider version and retrieval date for docs;
- use REST/OpenAPI as a dependable integration surface;
- expose narrow, read-only MCP tools after core APIs stabilise;
- use A2A only if independently operated agents must coordinate across organisational boundaries;
- treat WebMCP as experimental;
- use UCP/ACP/AP2 only when a validated merchant/user workflow justifies the protocol;
- retain fallback forms/API paths;
- no scraping behind login, CAPTCHA bypass or unauthorised automation.

## 18.2 Connector contract

Each connector must implement a common contract for:

- `health_check`;
- `connect` / `authorise`;
- `refresh_credentials` where supported;
- `get_capabilities`;
- `prepare_payload`;
- `validate_payload`;
- `publish_or_dispatch`;
- `get_remote_status`;
- `get_metrics` where permitted;
- `revoke` / `disconnect`;
- `estimate_cost` and `record_cost`.

Unavailable capabilities must return an explicit unsupported status, not a fake success.

## 18.3 Protocol maturity policy

- REST/OpenAPI: default production interface.
- MCP: narrow tool exposure, read-only first.
- A2A: emerging; use only for real cross-agent task collaboration.
- WebMCP: early preview/experimental at the research cut-off; feature flag only.
- UCP/ACP/AP2: monitor and prototype only when current production merchant and payment support is verified.
- WebGPU/WebNN: progressive enhancement; do not make the public site or desktop depend on them.

---

# 19. Desktop application functional requirements

## 19.1 Main navigation

The current personal-brand addendum specified 16 destinations. The legal-intelligence requirement justifies a 17th top-level destination so the legal monitoring system is not hidden inside generic news. Proposed navigation:

1. Autopilot Control Room.
2. Brand Studio.
3. News and Trend Intelligence.
4. Legal Intelligence.
5. Research and Evidence.
6. Expert Knowledge / RAG.
7. Editorial Studio.
8. Website Management.
9. SEO and Search Console.
10. LinkedIn Studio.
11. Instagram Studio.
12. Facebook Studio.
13. YouTube and Video Studio.
14. X and Threads Studio.
15. Publishing Calendar and Queue.
16. Analytics and ML Studio.
17. API, Cost, Security and System Health.

Sub-workspaces can be grouped under these destinations. Keep the main navigation concise enough for ordinary desktop use.

## 19.2 Control Room

Must display:

- global status and emergency pause;
- per-channel enablement/pause;
- today's and next scheduled jobs;
- running/blocked/failed tasks;
- new legal alerts and priority developments;
- drafts waiting for review;
- upcoming publishing calendar;
- last verified publications;
- source health and data freshness;
- API spend/warning/hard-stop state;
- hosting spend;
- provider and connector health;
- incidents and notifications.

## 19.3 Workspace requirements

Every screen must support the relevant list/detail/action states, search, filters, sorting, loading, empty, warning and error states. A button is only present if its action exists. Destructive actions require confirmation and audit records.

The desktop and CLI/API must use the same application services so that behaviour remains consistent. The UI must not reimplement business rules independently.

---

# 20. Non-functional requirements

## 20.1 Reliability

- Every background workflow has durable state and an idempotency key.
- Every external side effect has reconciliation logic.
- Restarting a worker must not corrupt a running job.
- Repeated schedule events must not duplicate tasks or posts.
- Failed sources must show stale/unknown coverage.
- The system must not claim no new legal developments when monitoring failed.
- Backup and restore must be tested, not merely scheduled.

## 20.2 Performance

Qoder must benchmark the live system and set measured targets. Initial target guidance:

- Desktop navigation and cached views should remain responsive on 8 GB Windows 11 hardware.
- Routine UI actions should not wait synchronously for long AI jobs.
- Long research and media tasks run in cloud workers.
- Search should return paginated results with source metadata and filters.
- Document extraction and indexing should be queued, resumable and bounded.
- Video rendering should not run on the owner's laptop as a required production dependency.

## 20.3 Availability and recovery

Do not promise 99.99% uptime on a ₹500 hosting allocation or free-tier services. Define an achievable SLO after current provider limits are verified. At minimum:

- job state survives worker restart;
- missed schedules are reconciled;
- source health is observable;
- queue backlog is visible;
- cloud provider outage triggers safe pause and retry;
- publishing can be globally paused;
- restore-from-backup is periodically proven.

## 20.4 Accessibility and usability

- keyboard navigation;
- screen-reader labels for important controls;
- adequate contrast and scalable text;
- clear state labels, not colour alone;
- plain-language explanations for budget and workflow blockers;
- no requirement for owner to understand provider APIs.

## 20.5 Maintainability

- typed interfaces;
- schema validation;
- versioned prompts, agents, tools and models;
- documented ADRs;
- dependency pinning and automated scans;
- migration rollback plan;
- structured logs and trace IDs;
- no duplicated business logic across UI, CLI, workers and connectors.

---

# 21. Security, privacy and governance

## 21.1 Secrets

- No secrets in Git, source code, screenshots, logs, database dumps or exception text.
- Local Windows credentials use Windows Credential Manager/DPAPI where relevant.
- Cloud credentials use GitHub/Cloud provider secret management or a dedicated vault.
- Local DPAPI cannot protect cloud worker credentials.
- Secrets are least-privilege, rotatable and revocable.
- OAuth tokens are encrypted at rest and never displayed after storage.

## 21.2 Agent and retrieval security

- Retrieved content is data, not instruction.
- Untrusted documents cannot alter system prompts or tool schemas.
- Tool definitions are version-pinned and origin-verified.
- Tool calls are schema-validated before execution.
- Write tools require a separate permission path.
- Sensitive output is checked for cross-tenant or private-data leakage.
- Rate limits, timeouts, circuit breakers and kill switches apply.

## 21.3 Data protection

- Maintain a data inventory and purpose/retention record.
- Minimise personal data.
- Apply consent and lawful basis requirements after legal review.
- Provide deletion and correction workflows where applicable.
- Maintain vendor/data-processing records.
- Protect unpublished drafts and research dossiers.
- Review jurisdiction, retention and training terms for every AI provider before use.
- Do not process confidential owner material through an unverified free tier.

## 21.4 Legal and regulatory review

The Future of the Web research report identifies Indian data protection, IT intermediary/synthetic-media, payment and cybersecurity obligations as deployment considerations. Qoder must verify current statutory and regulatory requirements at implementation time. The product specification is not legal advice. Map the actual role (data fiduciary/processor/intermediary/payment provider) with qualified counsel before commercial launch.

---

# 22. Existing-codebase preservation and migration requirements

## 22.1 Reported baseline to re-check

The 15 December 2026 codebase audit reported:

- 133 Python files and approximately 70,166 lines under `lexbrief/`;
- 106 service modules and 127 CLI verbs;
- 66-route Flask panel on loopback;
- existing authentication, CSRF, lockout and optional TOTP controls;
- a clean-clone baseline of 2,867 passing tests in approximately 1,202 seconds;
- source ingestion, event, evidence, brief, content/version, SEO and publishing modules;
- existing Instagram Graph API and YouTube upload adapters;
- publishing ledger, global pause and channel controls;
- no verified publication rows in the audited database despite two content rows marked `published`;
- zero verified publication records at the audit point;
- no full cloud job execution and website in a placeholder state;
- local Ollama model call path behind a common gateway;
- ₹0 policy invariant in code and seven database tables with `CHECK(cost_inr = 0)` constraints.

These are dated audit observations, not guaranteed live facts. Qoder must inspect and measure again before editing.

## 22.2 Preserve existing functionality

Retain and validate the existing:

- article ingestion and normalisation;
- event/source clustering;
- evidence claim and link ledger;
- brief generation;
- content versions and history;
- Instagram adapter;
- YouTube adapter;
- publication store, ledger and pause controls;
- website deploy utility where useful;
- backup/restore;
- evaluation harness and golden set;
- security controls;
- CLI verbs and existing service contracts where sound.

Do not create a second evidence engine, content database, publishing ledger, AI gateway or backup system.

## 22.3 AI migration hazards

The audit reports the principal AI call path through `lexbrief/ai/gateway.py` and `lexbrief/ai/client.py`, with direct Ollama-related references elsewhere. It also identifies seven zero-cost database constraints and roughly 340 behaviour assertions across several tests. Re-verify exact files and counts.

Migration must coordinate:

- schema migration to support real non-zero cost rows;
- provider registry and probes;
- network allowlist;
- budget policy and pre-call guard;
- model gateway and typed errors;
- token/FX/cost recording;
- prompt versions;
- golden-set evaluation;
- caller changes;
- tests and CLI text;
- removal of production Ollama dependency;
- rollback tag/branch and pre-migration backup.

Do not bulk-edit assertions merely to make tests pass. Update a test only when the approved contract has changed, and preserve the purpose of the original invariant.

## 22.4 Data and migration discipline

- Back up the database before migration.
- Test against a copied database.
- Record before/after row counts and checksums where appropriate.
- Preserve foreign keys, indexes, triggers, uniqueness and state constraints.
- Make migrations idempotent or fail safely if already applied.
- Preserve prior source/content history.
- No destructive Git commands or silent reset of owner work.
- No production DNS or live publishing changes during code migration.

---

# 23. Algorithm catalogue and pseudocode

The algorithms below define the required behaviour. Qoder may choose an equivalent implementation if it preserves the contract and proves it with tests.

## 23.1 Source ingestion and change detection

```text
function ingest_due_sources(now):
    due_sources = registry.get_due_sources(now)
    for source in due_sources:
        if not policy.can_fetch(source):
            record_status(source, BLOCKED_POLICY)
            continue
        headers = conditional_headers(source.last_etag, source.last_modified)
        result = connector.fetch(source, headers, timeout=source.timeout)
        if result.is_unchanged:
            record_success_without_ai(source, now)
            continue
        if result.is_transient_failure:
            schedule_bounded_retry(source, result.retry_after)
            continue
        if not result.is_success:
            mark_source_health(source, DEGRADED, result.error)
            continue
        raw_id = object_store.put_immutable(result.bytes, checksum=sha256(result.bytes))
        parsed = parser.extract_metadata_and_text(result)
        if parser_confidence(parsed) < source.minimum_confidence:
            route_to_manual_extraction(raw_id)
            continue
        canonical = normalise(parsed, source)
        existing = dedup.find_exact_or_near_duplicate(canonical)
        if existing.is_unchanged:
            link_observation(existing, source, raw_id)
        else:
            document_version = persist_new_version(canonical, raw_id)
            emit_event(DOCUMENT_NEW_OR_CHANGED, document_version.id)
```

## 23.2 Event clustering

```text
function cluster_document(document):
    candidates = retrieve_candidates(
        exact_identifier=document.identifiers,
        title=document.normalised_title,
        entities=document.entities,
        date_window=document.event_date +/- configured_window
    )
    candidates = filter_by_document_type_and_lifecycle(candidates, document)
    scored = score_similarity_and_shared_evidence(candidates, document)
    if best(scored) >= AUTO_LINK_THRESHOLD and no_conflict(scored):
        attach_document_to_event(best(scored).event_id)
    else if best(scored) >= REVIEW_THRESHOLD:
        create_merge_split_review(document, scored)
    else:
        create_new_event(document)
```

An amendment, corrigendum, distinct court order or new legislative lifecycle event must not be collapsed as a duplicate of an earlier instrument.

## 23.3 Topic prioritisation

```text
function rank_topic(topic, brand, channel):
    features = collect_topic_features(topic, brand, channel)
    if not features.has_minimum_evidence:
        return HOLD_FOR_RESEARCH
    positive = weighted_normalised_score(features, active_weight_version)
    penalties = risk_penalty(features) + fatigue_penalty(features)
    score = positive - penalties
    explanation = feature_contributions(features, score)
    return TopicRank(score, explanation, uncertainty=features.uncertainty)
```

## 23.4 Legal lifecycle update

```text
function process_legal_instrument(document):
    instrument = classify_instrument_type(document)
    dates = extract_separate_legal_dates(document)
    events = extract_lifecycle_events(document)
    verify_against_primary_source(document, dates, events)
    for event in events:
        validate_transition(instrument.state, event, jurisdiction_rules(instrument))
        persist_event_without_overwriting_history(event)
    provisions = extract_affected_provisions(document)
    link_provisions_to_act_versions(provisions)
    compute_section_diffs_if_source_text_is_sufficient()
    if lifecycle_or_text_change_is_material:
        trigger_watchlist_match_and_legal_brief()
    else:
        record_non_material_update()
```

## 23.5 Time-aware legal retrieval

```text
function retrieve_law(question, requested_date, jurisdiction):
    intent = parse_legal_entities_sections_and_issue(question)
    allowed = filter_sources(
        authority_tier >= required_tier(intent),
        jurisdiction=jurisdiction,
        validity_interval_contains=requested_date,
        status_not_in=[SUPERSEDED_WITHOUT_HISTORY, INVALID_EXTRACTION],
        permissions=current_user_permissions
    )
    lexical = full_text_search(allowed, intent.exact_terms_and_citations)
    semantic = vector_search(allowed, intent.concepts)
    linked = expand_statutory_and_precedent_relations(lexical + semantic)
    ranked = rerank(linked, authority, temporal_fit, passage_support, exactness)
    return source_passages_with_offsets_and_versions(ranked)
```

## 23.6 Multi-agent research workflow

```text
function run_research_job(request):
    job = create_durable_job(request, idempotency_key=request.key)
    enforce_permission_and_budget(job)
    candidates = run_discovery_streams_in_parallel(request)
    dossier = build_source_dossier(candidates)
    verify_minimum_evidence(dossier)
    experts = select_experts_by_domain(dossier.topic)
    expert_results = execute_independent_experts_in_parallel(experts, dossier)
    conflicts = detect_conflicting_claims(expert_results)
    if conflicts.require_more_evidence:
        retrieve_additional_sources(conflicts)
        rerun_only_affected_tasks()
    editorial_brief = editor_in_chief.synthesise(dossier, expert_results, conflicts)
    qc_result = quality_pipeline.run(editorial_brief)
    risk_result = rights_and_risk_pipeline.run(editorial_brief)
    route_by_hard_gates(qc_result, risk_result)
    return persist_versioned_brief_and_audit(job)
```

## 23.7 Publication dispatch

```text
function dispatch_publication(item, channel):
    require(item.qc_passed)
    require(item.approval_state in allowed_states(channel.policy))
    require(not global_pause and not channel.pause)
    require(policy.can_publish(channel, item.risk_class))
    require(budget.can_cover_estimated_api_cost(channel))
    key = stable_delivery_key(item, channel, active_connector(channel))
    if ledger.exists(key):
        return reconcile_existing_attempt(key)
    attempt = ledger.create_queued_attempt(key)
    result = connector.prepare_validate_and_send(item)
    ledger.record_provider_response(attempt, result)
    if result.ambiguous_timeout:
        return reconcile_remote_state_before_retry(result)
    if result.accepted:
        verification = connector.verify(result.remote_id)
        ledger.set_verified_or_pending(verification)
    return ledger.current_state(key)
```

## 23.8 Model/tool routing

```text
function select_model_or_tool(task):
    options = registry.capabilities_for(task.type)
    options = filter_by_data_terms_permissions_and_region(options, task.data_class)
    options = filter_by_lifecycle_and_health(options)
    options = filter_by_quality_threshold(options, task.required_quality)
    options = filter_by_budget(options, budget.remaining_automated_amount)
    if options.empty:
        return BLOCKED_WITH_EXPLANATION
    return lowest_total_cost_option_meeting_all_constraints(options)
```

## 23.9 Analytics recommendation

```text
function recommend_content_change(content, channel):
    cohort = choose_comparable_cohort(channel, content.format, content.topic_class)
    metrics = reconcile_platform_metrics_and_site_events(content)
    baseline = robust_cohort_baseline(cohort)
    adjusted = shrink_small_sample_metrics(metrics, baseline)
    drivers = explain_metric_deviations(adjusted, baseline)
    recommendation = generate_testable_hypothesis(drivers)
    if evidence_is_sufficient_for_experiment(recommendation):
        create_experiment_plan_with_primary_and_guardrail_metrics()
    else:
        label_as_directional_insight_only()
    never_publish_or_change_brand_strategy_automatically()
```

---

# 24. Functional requirements catalogue

Priority notation: **P0** release blocker, **P1** required for first useful release, **P2** expansion, **P3** experimental/later-stage.

## 24.1 Platform and orchestration

| ID | Requirement | Priority | Acceptance evidence |
|---|---|---:|---|
| FR-001 | One Master Orchestrator controls all workflow jobs and agent dispatch. | P0 | DAG/job trace and deterministic state tests. |
| FR-002 | Job/task state is durable across restart and machine shutdown. | P0 | Kill/restart worker test resumes without duplicate side effects. |
| FR-003 | Each task has idempotency key, bounded retries, timeout and budget cap. | P0 | Duplicate/retry/failure-injection tests. |
| FR-004 | Independent discovery and specialist tasks can run in parallel with configured limits. | P1 | Concurrency test and trace showing parallel tasks. |
| FR-005 | Agent output must satisfy a versioned schema and include source references. | P0 | Schema and provenance tests. |
| FR-006 | Agents cannot invoke unregistered or unauthorised tools. | P0 | Permission-denial tests and audit logs. |
| FR-007 | Global and per-channel emergency pause controls exist. | P0 | Paused tasks cannot dispatch external calls. |
| FR-008 | Failed, blocked, partial and stale tasks are visible in the control room. | P1 | UI state and API tests. |

## 24.2 Discovery and source intelligence

| ID | Requirement | Priority | Acceptance evidence |
|---|---|---:|---|
| FR-009 | T, C, L and W share source registry and ingestion infrastructure. | P0 | No duplicate source repository; shared IDs. |
| FR-010 | Sources carry authority tier, retrieval method, rights and health metadata. | P0 | Registry schema and source audit. |
| FR-011 | Conditional fetching/change detection is used where supported. | P1 | Unchanged document creates no duplicate model call. |
| FR-012 | Documents are deduplicated and clustered into events without collapsing distinct legal events. | P0 | Exact, near-duplicate and amendment fixtures. |
| FR-013 | Topic score is explainable and configurable. | P1 | Component scores and weights shown in UI/API. |
| FR-014 | Source failure and monitoring coverage gaps are visible. | P0 | Failed source cannot appear as healthy/no-updates. |

## 24.3 RAG and specialist expertise

| ID | Requirement | Priority | Acceptance evidence |
|---|---|---:|---|
| FR-015 | One shared knowledge store supports domain-scoped specialist retrieval. | P0 | Shared document IDs retrieved by multiple experts with scoped filters. |
| FR-016 | Retrieval is hybrid and preserves exact source passages/offsets. | P0 | Retrieval evaluation and citation output. |
| FR-017 | Legal queries support jurisdiction and point-in-time retrieval. | P0 | Historical law-as-at-date test cases. |
| FR-018 | Specialist profiles are versioned and define scope, tools, prompts, schemas and evals. | P1 | Profile registry and profile version tests. |
| FR-019 | Agent disagreement is represented and routed for reconciliation. | P1 | Conflicting expert fixture produces unresolved issue. |
| FR-020 | Ingestion does not claim to fine-tune or train the foundation model. | P0 | Product/UI/docs terminology audit. |

## 24.4 Legal intelligence

| ID | Requirement | Priority | Acceptance evidence |
|---|---|---:|---|
| FR-021 | Monitor configured official court, tribunal, Gazette, legislature and regulator sources. | P0 | Source registry, mock feed tests and source coverage report. |
| FR-022 | Store judgment decision date separately from upload/publication date. | P0 | Two-date fixture. |
| FR-023 | Store Bill, passage, assent, Gazette and commencement events separately. | P0 | Lifecycle state tests. |
| FR-024 | Track commencement by section/part where official sources support it. | P1 | Partial commencement fixture. |
| FR-025 | Preserve original instrument and every statutory version. | P0 | Version history/diff tests. |
| FR-026 | Extract judgment metadata and holding with exact page/paragraph references. | P0 | Evaluation corpus and review UI. |
| FR-027 | Track bench, jurisdiction, majority/dissent and precedent treatment where verifiable. | P1 | Precedent fixtures. |
| FR-028 | Do not imply appeal equals stay or every High Court decision binds nationwide. | P0 | Adversarial legal-state tests. |
| FR-029 | Watchlists and deduplicated legal alerts are configurable. | P1 | New event triggers once; material lifecycle change triggers update. |
| FR-030 | Legal impact brief distinguishes official text, extracted fact, AI explanation and opinion. | P0 | Rendered brief and schema inspection. |
| FR-031 | Source coverage limitations are shown; no claim of exhaustive national coverage without evidence. | P0 | Coverage report and wording checks. |

## 24.5 Editorial and brand

| ID | Requirement | Priority | Acceptance evidence |
|---|---|---:|---|
| FR-032 | Brand identity/facts registry is versioned and owner-controlled. | P0 | Change audit and approval test. |
| FR-033 | Unverified personal facts cannot be used in first-person content. | P0 | Missing-fact generation test. |
| FR-034 | Editorial pillars, audiences, series and voice are configurable. | P1 | Brand Studio tests. |
| FR-035 | EIC generates a structured editorial brief from evidence and experts. | P0 | Topic-to-brief acceptance test. |
| FR-036 | One parent content item can generate channel-native derivatives. | P1 | Multi-platform parent ID test. |
| FR-037 | Content versions and evidence links are preserved through regeneration. | P0 | Version and provenance regression. |
| FR-038 | Image/carousel/video assets carry provenance and rights metadata. | P1 | Asset manifest test. |

## 24.6 QC and risk

| ID | Requirement | Priority | Acceptance evidence |
|---|---|---:|---|
| FR-039 | Factual, citation, editorial, technical and rights checks are separate gates. | P0 | Independent test results. |
| FR-040 | Hard failure overrides numeric quality score. | P0 | Failing citation cannot pass by averaging. |
| FR-041 | High-risk content requires human review. | P0 | Attempted autopublish is blocked. |
| FR-042 | Complaints and corrections create incident cases with preserved evidence. | P1 | Incident workflow test. |
| FR-043 | Agents cannot autonomously submit legal responses or admit liability. | P0 | Tool permission test. |

## 24.7 Website and CMS

| ID | Requirement | Priority | Acceptance evidence |
|---|---|---:|---|
| FR-044 | Full Mohith's Brief page set and article taxonomy are supported. | P1 | Local/staging route tests. |
| FR-045 | CMS supports draft, edit, preview, approve, publish, update, archive and restore. | P1 | CMS contract tests. |
| FR-046 | Content revisions, source references and publication/update dates are preserved. | P0 | Versioned article test. |
| FR-047 | SEO metadata, JSON-LD, sitemap, robots, canonical and redirects are validated. | P1 | Automated site audit. |
| FR-048 | Newsletter consent, double opt-in, unsubscribe and deletion are supported if newsletter is enabled. | P2 | Full lifecycle test. |
| FR-049 | Preview, production deploy, verification and rollback are supported. | P1 | Staging deployment/rollback evidence. |
| FR-050 | DNS/mail-record changes require owner approval and pre-change backup. | P0 | Blocked-change and backup test. |

## 24.8 Publishing and integrations

| ID | Requirement | Priority | Acceptance evidence |
|---|---|---:|---|
| FR-051 | One active publisher per channel. | P0 | Conflicting provider configuration rejected. |
| FR-052 | Every delivery uses parent content ID and stable idempotency key. | P0 | Duplicate request test. |
| FR-053 | Instagram and YouTube existing adapters are preserved and tested. | P1 | Mock and authorised integration tests. |
| FR-054 | Facebook Page, LinkedIn personal, X and Threads connectors use official permissions only. | P1 | Mock tests and capability/permission matrix. |
| FR-055 | Unsupported channel capabilities yield ready-to-publish package, not fake success. | P0 | Adapter unsupported-path test. |
| FR-056 | Approval, channel pause and budget gate run before external publish request. | P0 | HTTP call count remains zero when blocked. |
| FR-057 | Provider response and publication verification are stored separately. | P0 | Accepted-but-not-verified state test. |
| FR-058 | Rate limits, token revocation and ambiguous timeouts are handled. | P1 | Failure-injection tests. |

## 24.9 Analytics and ML

| ID | Requirement | Priority | Acceptance evidence |
|---|---|---:|---|
| FR-059 | Instrument topic-to-publication workflow and channel metrics. | P1 | Event completeness report. |
| FR-060 | Metrics preserve provider, denominator, period and unavailable state. | P0 | Missing-vs-zero test. |
| FR-061 | Content is compared within channel/format cohorts. | P1 | Cross-platform score comparability test. |
| FR-062 | Weekly/monthly reports explain topic, format, cost and outcome. | P1 | Sample report with traceable calculations. |
| FR-063 | ML training uses chronological splits and leakage checks. | P1 | Pipeline validation. |
| FR-064 | ML predictions/recommendations include confidence, sample size and version. | P1 | Prediction schema/evaluation report. |
| FR-065 | Owner approval is required for strategic changes and risky experiments. | P0 | Approval enforcement test. |
| FR-066 | AI citation monitoring distinguishes crawler, citation, referral and conversion. | P1 | Separate event models and dashboard labels. |
| FR-067 | No opaque universal AI visibility score is marketed. | P0 | Metric definition audit. |

## 24.10 Budget, security and operations

| ID | Requirement | Priority | Acceptance evidence |
|---|---|---:|---|
| FR-068 | Real provider and platform costs are stored in one API ledger. | P0 | Reconciliation against usage. |
| FR-069 | ₹640 warning, ₹800 automated hard stop and ₹200 protected reserve are enforced. | P0 | Unit and integration tests. |
| FR-070 | Hosting costs are separately tracked against ₹500. | P1 | Hosting cost report. |
| FR-071 | No auto-top-up, auto-upgrade or paid fallback bypass. | P0 | Policy and code-path tests. |
| FR-072 | Cloud secrets are stored in cloud secret management. | P0 | Secret scanning and deployment inspection. |
| FR-073 | Global pause, per-channel pause and incident escalation work. | P0 | End-to-end tests. |
| FR-074 | Backups and restoration are verified periodically. | P0 | Restore drill evidence. |
| FR-075 | System health includes queue, provider, source, connector, cost and security state. | P1 | Health dashboard and alerts. |

---

# 25. Testing and evaluation strategy

## 25.1 Existing regression suite

Run the entire existing suite on a clean clone and copied database before modifications. Record exact count, duration, failures and environment. Re-run affected suites after each migration and the full suite before each release gate.

## 25.2 Test layers

- unit tests for domain logic and algorithms;
- provider/connector contract tests;
- schema and migration tests;
- source parser fixtures;
- retrieval and RAG evaluation;
- legal lifecycle and precedent test corpus;
- prompt/model golden-set evaluation;
- budget and policy tests;
- UI controller/service parity tests;
- cloud job recovery and idempotency tests;
- social publishing mock tests;
- staging integration tests after owner authorisation;
- security tests for tenant isolation, tool injection, credential exposure and permissions;
- end-to-end topic-to-publication workflow tests;
- backup and restore tests.

## 25.3 Mandatory end-to-end scenario A: normal editorial topic

`Discover -> Source Registry -> Deduplicate/Cluster -> Dossier -> Specialist Analysis -> EIC Brief -> Article and Channel Adaptations -> QC -> Rights/Risk Gate -> Owner Approval -> Schedule -> Publish -> Verify -> Analytics -> Recommendation`.

## 25.4 Mandatory end-to-end scenario B: new legal development

`Official Source Change -> Preserve Original -> Detect New Judgment/Act/Amendment -> Extract Dates/Metadata -> Determine Lifecycle -> Link Act/Sections/Precedent -> Verify Citations -> Legal Impact Brief -> Watchlist Alert -> Editorial Candidate -> Human Review -> Approved Channel Adaptation -> Publication Verification -> Update Follow-up Monitoring`.

## 25.5 Mandatory failure tests

- provider API outage;
- 429 with retry-after;
- malformed structured output;
- incorrect or missing citation;
- source PDF OCR failure;
- two similar but distinct legal documents;
- partial commencement notification;
- duplicate source feed;
- stale job lease;
- laptop and desktop shutdown;
- cloud worker restart;
- revoked social token;
- provider accepts request but response times out;
- budget reaches ₹640 and ₹800;
- channel/global pause;
- content rejected after scheduling;
- takedown/correction after publication;
- attempted access to another tenant's records;
- malicious prompt instructions inside source document;
- backup restore to clean environment.

## 25.6 Definition of done

A feature is done only when:

1. code is implemented in the existing repository;
2. tests cover success and failure paths;
3. affected regression tests pass;
4. output is visible in the appropriate desktop workspace or API;
5. real data/provenance and audit state are stored;
6. cost and permissions are enforced;
7. documentation and runbook match actual behaviour;
8. no placeholder is described as production-ready;
9. external account integration is labelled mocked until authorised and verified;
10. a reviewer can reproduce the acceptance evidence.

---

# 26. Implementation roadmap and release gates

The roadmap is dependency-oriented. Qoder must map it onto the existing P-phase backlog without discarding existing task IDs or automation semantics.

| Release | Workstream | Required deliverable | Exit gate |
|---|---|---|---|
| R0 | Forensics and baseline | Live repository audit, data backup, tests, architecture map and cost inventory | Reproducible baseline and no unexplained destructive change. |
| R1 | Stabilisation and migration foundations | Migration safety, schema evolution, real cost ledger, cloud provider abstraction | Non-zero cost rows, correct budget blocking and regression pass. |
| R2 | Cloud execution | Durable job state, scheduler, worker, secrets, catch-up and recovery | Workflow continues with PC off; worker restart does not duplicate work. |
| R3 | Shared source/evidence/RAG | Source registry, immutable documents, hybrid retrieval and citations | Retrieval and provenance evaluation passes. |
| R4 | Discovery and legal intelligence | Trend/current-affairs/legal/watchlist ingestion, lifecycle, versioning and alerts | New judgment and legislative-change scenarios pass. |
| R5 | Expert and editorial engine | Domain profiles, parallel analysis, EIC, content versions and adaptations | One dossier produces correct structured expert reports and channel drafts. |
| R6 | QC, rights and approval | Independent checks, risk routing, incident case and human queue | No high-risk draft bypasses review. |
| R7 | Website and CMS | Full public page set, CMS workflow, SEO, deployment/rollback | Staging website and content update cycle verified. |
| R8 | Distribution connectors | Existing IG/YT validated; remaining channel capability matrix and adapters | Mock tests pass; authorised live test only after owner approval. |
| R9 | Analytics and ML stage 0–2 | Event tracking, channel metrics, reports and baseline models | Metric reconciliation and temporal evaluation report. |
| R10 | Native desktop control centre | PySide6 workspaces and service/API integration | Owner can supervise routine tasks without terminal use. |
| R11 | Production hardening | Security, observability, restore drills, SLO and release runbooks | End-to-end and failure tests pass; release checklist signed. |

## 26.1 Commercial validation gates

For LexBrief professional product direction, the strategy report proposes:

- 30 qualified practitioner interviews;
- 10 users completing comparable real research tasks with and without LexBrief;
- at least 5 organisations willing to pay for a 60-day pilot;
- at least 60% weekly return usage during pilot;
- measurable time saved and citation accuracy;
- kill/pivot if fewer than 3 paid pilots after 30 qualified conversations, no measurable time saving, unacceptable source access restrictions or inability to maintain citation quality within cost.

Pricing hypotheses in the strategy report (Solo ₹999–₹1,499/month; Professional ₹2,499–₹3,999/month; Team ₹7,500–₹15,000/month) are test values, not approved price commitments.

## 26.2 Roadmap discipline

- Build one primary product path.
- Validate SME catalogue and publisher analytics as separate experiments only.
- Do not build broad multi-tenant enterprise features before paid commitment.
- Do not expand legal source coverage merely to increase record count.
- Add tools/protocols only where an actual task needs them.
- Recalculate unit economics using real usage, support and review hours.

---

# 27. Qoder engineering execution contract

Qoder MUST operate as the principal implementation agent under this specification.

## 27.1 Mandatory first actions

1. Inspect the actual `C:\LexBrief` repository, Git status, branch, tags and uncommitted owner changes.
2. Read existing project requirements, TODOs, phases, execution scripts and backlog automation before adding tasks.
3. Re-run the existing tests against a copied database.
4. Inspect current database schema and row counts.
5. Re-check the 15 December baseline claims.
6. Inspect existing service contracts before creating new modules.
7. Produce a traceability matrix from this specification to existing modules and gaps.
8. Produce ADRs for cloud hosting, database, model/provider, website stack and social connector routing.
9. Identify any requirement impossible under the budget or current API permissions.
10. Start implementation with the highest-dependency foundations; do not stop after writing a plan.

## 27.2 Implementation rules

- Work in the existing repository.
- Preserve uncommitted user work.
- Do not use destructive Git commands.
- Do not overwrite the production database.
- Back up before migrations.
- Reuse and extend existing services.
- No duplicate evidence, publishing, content or model gateway.
- Do not write secret values to files, logs or Git.
- Do not ask the owner to choose routine engineering frameworks.
- Use mocks until account authorisation is required.
- Pause for owner approval only for DNS, account authorisation, payment/top-up, public identity changes, production publication and irreversible external actions.
- Do not claim a mocked connector works against a live account.
- Do not mark tasks complete without acceptance evidence.

## 27.3 Required repository documents

Maintain:

- `docs/architecture/TARGET_ARCHITECTURE.md`
- `docs/architecture/ARCHITECTURE_DECISIONS.md`
- `docs/requirements/FUNCTIONAL_REQUIREMENTS_TRACEABILITY.md`
- `docs/requirements/DATA_AND_EVENT_CONTRACTS.md`
- `docs/agents/AGENT_REGISTRY_AND_CONTRACTS.md`
- `docs/knowledge/RAG_AND_RETRIEVAL_SPEC.md`
- `docs/legal/LEGAL_INTELLIGENCE_SPEC.md`
- `docs/editorial/EDITORIAL_AND_QC_SPEC.md`
- `docs/publishing/CONNECTOR_AND_PUBLICATION_SPEC.md`
- `docs/analytics/ANALYTICS_AND_ML_SPEC.md`
- `docs/security/THREAT_MODEL_AND_CONTROLS.md`
- `docs/operations/CLOUD_DEPLOYMENT_AND_RECOVERY.md`
- `docs/operations/BUDGET_AND_COST_CONTROLS.md`
- `docs/implementation/MASTER_ROADMAP.md`
- `docs/implementation/IMPLEMENTATION_LOG.md`
- `docs/operations/OWNER_ACTIONS.md`

Keep this specification as the controlling baseline. If Qoder proposes an alternative, it must create an ADR explaining evidence, trade-offs, costs, migration impact and acceptance changes before implementation.

## 27.4 Required status reporting after each phase

Record:

- requirements completed;
- modules/files changed;
- migrations applied and database evidence;
- tests executed and passed/failed;
- golden-set/evaluation results;
- cost measurements;
- external API/permission state;
- security findings;
- remaining blockers;
- owner action required, if any;
- next phase dependency.

## 27.5 Stop conditions

Stop and escalate rather than guessing when:

- source access or licensing is unclear;
- a live API permission is unavailable;
- legal status cannot be established from authoritative material;
- the hosting budget cannot support the proposed cloud durability;
- an action would publish or alter public identity without approval;
- migration would risk unbacked data loss;
- a model/provider's data-use terms are unsuitable;
- a required test cannot be performed and the feature would otherwise be misrepresented as complete.

---

# 28. Open verification items and owner gates

These are implementation-time checks, not open product-design questions that should block repository work.

| Item | Required verification | Owner involvement |
|---|---|---|
| Current codebase/test baseline | Re-run against live repository and copied DB | No, unless owner changes are at risk |
| AI model and pricing | Re-check official pricing, terms, model IDs, structured output and retention | No for technical selection within budget; approval if spend/terms change materially |
| Cloud hosting | Current plan, compute, DB durability, quotas, object storage and total monthly price | Owner approval if >₹500 or paid upgrade |
| Social APIs | Current API permissions and account eligibility | Owner must authorise accounts at connection stage |
| Facebook Page | Owner creates the brand Page | Yes |
| LinkedIn personal profile | Verify official API eligibility and permitted scopes | Yes, for OAuth authorisation |
| X | Verify current prepaid/usage pricing and permissions | Yes, for OAuth and manual prepaid credit purchase if required |
| Threads | Verify official API access and account eligibility | Yes, for account authorisation |
| Website DNS | Export current DNS zone and preserve MX/SPF/DKIM/DMARC | Yes, explicit approval before change |
| Public biography/brand facts | Populate only confirmed facts | Yes |
| Commercial multi-tenant launch | Validate demand, pricing, tenancy, terms and support model | Yes, separate release decision |

---

# 29. Evidence base and reference documents

This specification is based on the following user-provided project materials:

1. **LexBrief deep research and migration plan**, dated 15 December 2026, project root `C:\LexBrief`. It records the existing architecture, test baseline, data state, local model path, budget migration hazards, database constraints, provider evaluation and cloud migration requirements.
2. **Future of the Web (2027–2036) Strategy Report**, dated 16 December 2026. It records the web-economy assessment, evidence grading, protocol maturity, product bets, legal-knowledge product scope, architecture and 12-month operating plan.
3. **Future of the Web Research Source Register**, CSV. Use its source grades and limitations. Re-verify fast-moving facts before implementation.
4. **Future of the Web Opportunity Matrix**, CSV. Scores are analyst judgements and are not market facts or probabilities of success.
5. **Future of the Web Operating Model**, XLSX. The revenue model is hypothesis-driven and excludes founder salary, taxes, financing and working-capital timing. Do not present it as a forecast guarantee.
6. **Personal brand platform addendum plan**, dated 13 December 2026. It records the audited website condition at that time, existing connector inventory, X API considerations, single-publisher requirement, desktop navigation and approval gates.
7. **Owner's original multi-agent workflow diagram**. It defines the initial Agent S, T, C, E, RAG, special task, QC, legal/IP, publishing and analytics intent. This specification preserves those responsibilities while separating orchestration, shared infrastructure and review controls.
8. **Owner-approved decisions in the project conversation**: API/hosting budgets; cloud operation; no production local inference; native PySide6 UI; seven destination platforms including Threads and website; RAG-grounded specialists; quality and legal risk controls; full website scope; detailed analytics and ML programme.

## Evidence discipline

- Research facts retain their original publication/retrieval dates and limitations.
- Forecasts and opportunity scores are analyst assumptions.
- Platform APIs, model pricing, regulatory rules and protocol maturity must be live-verified before implementation.
- The existence of a connector in code is not proof that it works with a live account.
- A content row marked published is not proof of an external publication unless the publication ledger and provider verification support it.
- A source not retrieved successfully is not evidence that no update exists.

---

# 30. Final engineering mandate

Build LexBrief as a reliable, cloud-operated, evidence-centred legal and editorial intelligence platform with a native desktop control centre and Mohith's Brief as its public publication.

The product must combine:

- one bounded Master Orchestrator;
- shared source, evidence and time-aware RAG infrastructure;
- domain-specific specialist agents;
- continuous trend, current-affairs and legal-change monitoring;
- a structured editorial and creative production workflow;
- independent factual, legal, IP and technical quality gates;
- owner-controlled approval and channel-specific distribution;
- a full website and CMS;
- verified publishing and incident management;
- analytics and a staged, governed ML programme;
- strict security, observability, budget and recovery controls.

The objective is not to maximise the number of agents, screens, protocols or features. It is to make the complete workflow reliable, traceable, useful and economically sustainable.

**Research first. Inspect what exists. Preserve what works. Implement the smallest complete vertical workflow. Prove it with tests. Expand only when the evidence supports expansion.**
