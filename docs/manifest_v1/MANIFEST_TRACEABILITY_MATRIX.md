# Manifest traceability matrix - readable projection

Generated at 2026-12-27T19:04:26+00:00. The CSV is authoritative; this file is derived from it.
Rows: **218** (expected 218). Pending rows: **17**.

## Status vocabulary

`verified` = present + gate-critical test + non-zero production rows. `implemented` = present + tested, production rows still zero. `implemented_not_verified` = present only. `partial` = part of the declared scope resolves. `blocked_by_owner` = an open owner decision gates it. `pending` = no probe was run for it in this session.

## Status census

| Assigned status | Rows |
| --- | --- |
| `missing` | 91 |
| `implemented` | 47 |
| `partial` | 34 |
| `pending` | 17 |
| `verified` | 13 |
| `blocked` | 7 |
| `blocked_by_owner` | 4 |
| `not_started` | 3 |
| `implemented_not_verified` | 2 |

## Row census

| Record type | Rows |
| --- | --- |
| `task` | 38 |
| `engine` | 34 |
| `core_agent` | 13 |
| `specialist_profile` | 30 |
| `skill` | 24 |
| `workspace` | 17 |
| `user_workflow` | 9 |
| `release_gate` | 9 |
| `owner_decision` | 8 |
| `required_documentation` | 36 |

## Engines

Matrix status tally from `docs/reconciliation/IMPLEMENTATION_STATUS_MATRIX.csv`: `implemented_and_verified` 28, `implemented_not_verified` 2, `missing` 1, `partial` 3

## Tasks by phase

### P0 Repository and safety baseline

| Manifest id | Title | Priority | Assigned | Engine link | Gate-critical tests | Live rows |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P0-01` | Establish authoritative repository baseline | P0 | **verified** | - (none) | 0 | - |
| `M-P0-02` | Reconcile historical Studio reports with current source code | P0 | **verified** | ENG-34 (manifest_text_overlap) | 2 | - |
| `M-P0-03` | Run isolated test and runtime baseline | P0 | **verified** | ENG-33;ENG-34;ENG-07;ENG-05 (manifest_text_overlap) | 11 | - |
| `M-P0-04` | Create architecture and source-of-truth decisions | P0 | **verified** | ENG-20;ENG-34;ENG-21;ENG-06 (manifest_text_overlap) | 31 | brand_pillars=0;brand_profiles=0;briefs=108;editorial_briefs=0 |

### P1 Application and Settings foundation

| Manifest id | Title | Priority | Assigned | Engine link | Gate-critical tests | Live rows |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P1-01` | Implement coherent application shell and navigation | P1 | **implemented** | ENG-08;ENG-29;ENG-26;ENG-20 (manifest_text_overlap) | 55 | analytics_events=0;audit_logs=0;brand_pillars=0;brand_profiles=0;experiments=0;goals=0;knowledge_entries=0 |
| `M-P1-02` | Implement canonical provider and integration registry | P1 | **implemented** | ENG-27;ENG-31;ENG-10 (manifest_text_overlap) | 48 | budget_ledger=0;channel_connectors=0;hosting_costs=0;providers=19;research_sources=0;secret_refs=0;source_registry=0 |
| `M-P1-03` | Implement secure credential vault and lifecycle | P1 | **implemented** | ENG-27;ENG-32 (manifest_text_overlap) | 43 | audit_logs=0;channel_connectors=0;providers=19;secret_refs=0 |
| `M-P1-04` | Build frontend API and integrations Settings | P1 | **not_started** | ENG-05 (repo_declared) | 0 | - |
| `M-P1-05` | Unify AI gateway and model routing | P1 | **implemented** | ENG-02;ENG-01;ENG-32;ENG-18 (manifest_text_overlap) | 40 | audit_logs=0;expert_conflicts=0;expert_reports=0;model_prices=3;provider_calls=306;providers=19 |
| `M-P1-06` | Unify budget, resource and provider-health controls | P1 | **implemented** | ENG-31;ENG-34;ENG-01;ENG-30 (manifest_text_overlap) | 46 | budget_ledger=0;campaign_approvals=0;hosting_costs=0;provider_calls=306;providers=19;publish_controls=6 |

### P2 Source and research intelligence

| Manifest id | Title | Priority | Assigned | Engine link | Gate-critical tests | Live rows |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P2-01` | Consolidate source registry and source health | P1 | **implemented** | ENG-21;ENG-10;ENG-23 (manifest_text_overlap) | 50 | briefs=108;editorial_briefs=0;media_assets=15;research_sources=0;source_registry=0;video_projects=0 |
| `M-P2-02` | Integrate source acquisition and document ingestion | P1 | **implemented** | ENG-11;ENG-08;ENG-12;ENG-20 (manifest_text_overlap) | 48 | brand_pillars=0;brand_profiles=0;document_versions=0;documents=0;fetch_state=0;knowledge_entries=0;passages=0;source_health=0 |
| `M-P2-03` | Improve document processing and structural extraction | P1 | **implemented** | ENG-12;ENG-14;ENG-15;ENG-11 (manifest_text_overlap) | 67 | citations=268;document_versions=0;documents=0;evidence_claims=1734;evidence_links=1955;fetch_state=0;knowledge_fts=0;passages=0;retrieval_traces=0;source_health=0 |
| `M-P2-04` | Implement research planning and specialist routing | P1 | **implemented** | ENG-13;ENG-34;ENG-02;ENG-32 (manifest_text_overlap) | 35 | audit_logs=0;dossiers=0;model_prices=3;providers=19 |
| `M-P2-05` | Automate claim extraction and evidence linking before review | P0 | **implemented** | ENG-15;ENG-12;ENG-21;ENG-07 (manifest_text_overlap) | 62 | briefs=108;citations=268;document_versions=0;documents=0;editorial_briefs=0;evidence_claims=1734;evidence_links=1955;passages=0 |
| `M-P2-06` | Complete research dossier and source chronology | P1 | **implemented** | ENG-26;ENG-21;ENG-15;ENG-13 (manifest_text_overlap) | 66 | analytics_events=0;briefs=108;citations=268;dossiers=0;editorial_briefs=0;evidence_claims=1734;evidence_links=1955;experiments=0;goals=0 |

### P3 Knowledge and RAG

| Manifest id | Title | Priority | Assigned | Engine link | Gate-critical tests | Live rows |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P3-01` | Implement canonical knowledge collections and document versioning | P1 | **implemented** | ENG-29;ENG-12;ENG-14;ENG-11 (manifest_text_overlap) | 62 | audit_logs=0;document_versions=0;documents=0;fetch_state=0;knowledge_fts=0;passages=0;retrieval_traces=0;source_health=0 |
| `M-P3-02` | Implement full-text and hybrid retrieval baseline | P1 | **implemented** | ENG-14;ENG-31;ENG-21;ENG-15 (manifest_text_overlap) | 66 | briefs=108;budget_ledger=0;citations=268;editorial_briefs=0;evidence_claims=1734;evidence_links=1955;hosting_costs=0;knowledge_fts=0;retrieval_traces=0 |
| `M-P3-03` | Evaluate and optionally implement semantic retrieval | P2 | **blocked_by_owner** | ENG-02;ENG-14;ENG-31;ENG-01 (manifest_text_overlap) | 49 | budget_ledger=0;hosting_costs=0;knowledge_fts=0;model_prices=3;provider_calls=306;providers=19;retrieval_traces=0 |
| `M-P3-04` | Implement RAG evaluation, temporal and permission-aware retrieval | P1 | **implemented** | ENG-14;ENG-07;ENG-15;ENG-09 (manifest_text_overlap) | 65 | citations=268;evidence_claims=1734;evidence_links=1955;knowledge_fts=0;ml_evaluations=0;retrieval_traces=0 |

### P4 Agent, skill and prompt runtime

| Manifest id | Title | Priority | Assigned | Engine link | Gate-critical tests | Live rows |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P4-01` | Implement canonical agent registry and typed contracts | P1 | **partial** | ENG-04;ENG-29;ENG-03;ENG-09 (manifest_text_overlap) | 47 | agent_runs=332;agents=0;audit_logs=0;expert_profiles=0;ml_evaluations=0;workflow_runs=0;workflow_stages=0 |
| `M-P4-02` | Implement versioned skill registry and execution | P1 | **not_started** | ENG-05 (repo_declared) | 0 | agents=0 |
| `M-P4-03` | Implement Prompt Registry and Prompt Studio | P1 | **partial** | ENG-07;ENG-05;ENG-04;ENG-09 (manifest_text_overlap) | 19 | agent_runs=332;agents=0;expert_profiles=0;ml_evaluations=0 |
| `M-P4-04` | Implement bounded orchestration, memory and recovery | P1 | **implemented** | ENG-03;ENG-04;ENG-31;ENG-28 (manifest_text_overlap) | 31 | agent_runs=332;agents=0;budget_ledger=0;expert_profiles=0;hosting_costs=0;jobs=71;workers=0;workflow_runs=0;workflow_stages=0 |
| `M-P4-05` | Implement agent and model evaluation dashboard | P1 | **partial** | ENG-07;ENG-09;ENG-04;ENG-32 (manifest_text_overlap) | 31 | agent_runs=332;agents=0;audit_logs=0;expert_profiles=0;ml_evaluations=0 |

### P5 Brand and editorial

| Manifest id | Title | Priority | Assigned | Engine link | Gate-critical tests | Live rows |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P5-01` | Implement owner-approved Brand Studio | P1 | **blocked_by_owner** | ENG-20;ENG-19;ENG-08;ENG-22 (manifest_text_overlap) | 54 | brand_pillars=0;brand_profiles=0;content_items=108;discovered_topics=0;editorial_adaptations=0;ideas=0;knowledge_entries=0 |
| `M-P5-02` | Implement content strategy and editorial lifecycle | P1 | **implemented** | ENG-21;ENG-19;ENG-22 (manifest_text_overlap) | 53 | briefs=108;content_items=108;discovered_topics=0;editorial_adaptations=0;editorial_briefs=0;ideas=0 |
| `M-P5-03` | Implement platform adaptation and creative/media workflow | P2 | **implemented** | ENG-23;ENG-22;ENG-21;ENG-29 (manifest_text_overlap) | 55 | audit_logs=0;briefs=108;editorial_adaptations=0;editorial_briefs=0;media_assets=15;providers=19;video_projects=0 |
| `M-P5-04` | Implement independent editorial and risk review | P1 | **implemented** | ENG-24;ENG-15;ENG-30;ENG-21 (manifest_text_overlap) | 63 | briefs=108;campaign_approvals=0;citations=268;editorial_briefs=0;evidence_claims=1734;evidence_links=1955;publish_controls=6;qc_gates=0;qc_runs=0;qc_scores=0;review_queue=0 |

### P6 Approval and distribution

| Manifest id | Title | Priority | Assigned | Engine link | Gate-critical tests | Live rows |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P6-01` | Implement owner approval queue and immutable approval binding | P1 | **implemented** | ENG-30;ENG-25;ENG-07;ENG-32 (manifest_text_overlap) | 46 | audit_logs=0;campaign_approvals=0;publication_records=0;publications=5;publish_controls=6 |
| `M-P6-02` | Verify platform API feasibility and OAuth connectors | P1 | **implemented** | ENG-27;ENG-22;ENG-25;ENG-08 (manifest_text_overlap) | 46 | channel_connectors=0;editorial_adaptations=0;knowledge_entries=0;providers=19;publication_records=0;publications=5;secret_refs=0 |
| `M-P6-03` | Implement deterministic publishing, schedule and remote verification | P1 | **implemented** | ENG-25;ENG-30;ENG-21 (manifest_text_overlap) | 47 | briefs=108;campaign_approvals=0;editorial_briefs=0;publication_records=0;publications=5;publish_controls=6 |

### P7 Analytics, PR and opportunities

| Manifest id | Title | Priority | Assigned | Engine link | Gate-critical tests | Live rows |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P7-01` | Implement provenance-aware analytics and goals | P2 | **implemented** | ENG-26;ENG-14;ENG-13;ENG-32 (manifest_text_overlap) | 60 | analytics_events=0;audit_logs=0;dossiers=0;experiments=0;goals=0;knowledge_fts=0;retrieval_traces=0 |
| `M-P7-02` | Implement PR, mention and opportunity intelligence | P2 | **blocked_by_owner** | ENG-20;ENG-08;ENG-29;ENG-34 (manifest_text_overlap) | 37 | audit_logs=0;brand_pillars=0;brand_profiles=0;knowledge_entries=0 |

### P8 Cloud and operations

| Manifest id | Title | Priority | Assigned | Engine link | Gate-critical tests | Live rows |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P8-01` | Harden durable scheduling, worker health and PC-off execution | P1 | **implemented** | ENG-28;ENG-31;ENG-03;ENG-08 (manifest_text_overlap) | 31 | budget_ledger=0;hosting_costs=0;jobs=71;knowledge_entries=0;workers=0;workflow_runs=0;workflow_stages=0 |
| `M-P8-02` | Complete audit, monitoring, backup and incident response | P1 | **implemented** | ENG-32;ENG-33;ENG-34 (manifest_text_overlap) | 22 | audit_logs=0 |

### P9 Integrated acceptance and handover

| Manifest id | Title | Priority | Assigned | Engine link | Gate-critical tests | Live rows |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P9-01` | Build integrated golden journeys and acceptance suite | P0 | **implemented** | ENG-26;ENG-18;ENG-29;ENG-20 (manifest_text_overlap) | 55 | analytics_events=0;audit_logs=0;brand_pillars=0;brand_profiles=0;citations=268;experiments=0;expert_conflicts=0;expert_reports=0;goals=0 |
| `M-P9-02` | Prepare final documentation, inventory and owner handover | P1 | **blocked_by_owner** | ENG-29;ENG-04;ENG-09;ENG-31 (manifest_text_overlap) | 45 | agent_runs=332;agents=0;audit_logs=0;budget_ledger=0;expert_profiles=0;hosting_costs=0;ml_evaluations=0 |

## Catalogues with no identifier carrier in source

| Identifier family | Occurrences in `lexbrief/*.py` |
| --- | --- |
| `AGT-CORE-nn` | 0 |
| specialist profile ids | 0 |
| `SKL-0nn` | 0 |
| `UI-nn` | 0 |
| `UJ-nn` | 0 |
| `GATE-n` | 0 |
| `OD-nn` | 0 |
| `ENG-nn` | 0 |
| the substring `skill` | 0 |

Nearest real specialist surface: 7 `profile_key` values in `lexbrief/experts.py` against 30 declared profiles: `indian_law_regulation`, `finance_economics`, `accounting_audit_taxation`, `business_management`, `technology_automobiles`, `ai_ml`, `software_engineering`.

Desktop destinations (17) in `lexbrief/desktop/controllers.py`: `analytics`, `autopilot`, `brand`, `calendar`, `editorial`, `facebook`, `instagram`, `knowledge`, `legal`, `linkedin`, `news`, `research`, `seo`, `system`, `website`, `xthreads`, `youtube`.

## Release-gate evidence actually on disk

| Release | result | collected | exit | checks | generated_at |
| --- | --- | --- | --- | --- | --- |
| r0 | pass | 3182 | 0 | 9/9 | 2026-12-17T03:08:01+00:00 |
| r1 | pass | 3213 | 0 | 9/9 | 2026-12-17T05:12:07+00:00 |
| r2 | pass | 3277 | 0 | 9/9 | 2026-12-17T09:01:57+00:00 |
| r3 | pass | 3324 | 0 | 9/9 | 2026-12-17T12:14:35+00:00 |
| r4 | pass | 3356 | 0 | 9/9 | 2026-12-17T14:47:55+00:00 |
| r5 | pass | 3378 | 0 | 9/9 | 2026-12-17T18:42:30+00:00 |
| r6 | pass | 3417 | 0 | 9/9 | 2026-12-18T00:45:48+00:00 |
| r7 | pass | 3461 | 0 | 9/9 | 2026-12-18T05:00:52+00:00 |
| r8 | pass | 3489 | 0 | 9/9 | 2026-12-18T09:49:29+00:00 |
| r9 | pass | 3507 | 0 | 9/9 | 2026-12-18T11:53:24+00:00 |
| r10 | pass | 3532 | 0 | 9/9 | 2026-12-18T14:40:26+00:00 |
| r11 | pass | 3557 | 0 | 9/9 | 2026-12-18T17:02:00+00:00 |

R11 release checklist: `engineering_ready=False`, counts={'fail': 1, 'pass': 7, 'pending_owner': 1, 'unmeasured': 0}, generated_at=2026-12-18T17:33:40+00:00, digest=`bfe7c6bcd58d`.

## Live database

- Tables: 115, of which zero-row: 89

- `providers` = 19
- `agent_runs` = 332
- `evidence_claims` = 1734
- `jobs` = 71
- `publications` = 5
- `publish_controls` = 6
- `documents` = 0
- `passages` = 0
- `dossiers` = 0
- `source_registry` = 0
- `agents` = 0
- `expert_profiles` = 0
- `audit_logs` = 0
- `budget_ledger` = 0
- `secret_refs` = 0
- `knowledge_entries` = 0

- FR traceability rows parsed: 75
- Roadmap releases parsed: 12
