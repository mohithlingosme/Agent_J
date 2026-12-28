# Corrected backlog — manifest V1 against as-built reality

MEASURED_AT_COMMIT `0d68f3b952ba2ad7fa3fb4aa354d81ecfbb3a72c` · generated 2026-12-27T19:04:28+00:00 · source `docs/manifest_v1/MANIFEST_TRACEABILITY_MATRIX.csv` (sha256 `3eee5d8233674257…`).

This document is a **projection of the matrix CSV**, not an independent measurement: statuses come from `_generate_manifest_matrix.py`, which read `git ls-files`, the gate-critical test list, and the live database in `mode=ro`. Do not edit statuses here; re-run the generator.

Manifest IDs are namespaced `M-…` in prose. The retired, colliding IDs in `docs/phase0/IMPLEMENTATION_BACKLOG.md` are `B-…`.

## 1. Headline

| measure | value |
| --- | --- |
| manifest task rows | 38 |
| tasks at `verified` | **4** |
| …of those, with gate-critical tests / live production rows | 3 tested · 0 exercised |
| tasks with `production_exercised = false` | **38 of 38** |
| tasks remaining | **34** |
| remaining by status | `implemented` 25, `blocked_by_owner` 4, `partial` 3, `not_started` 2 |
| non-task rows still open | 171 of 180 |
| ordering waves | 16 |
| dangling `depends_on` in the input | 0 |
| dependency cycles among open rows | 0 |

The manifest declares all 38 tasks `not_started`. Measured, 4 are verified and 34 are open — and of those, 25 already have their modules and gate-critical tests in the tree; what they lack is **production data**, not code.

Note on the word `verified`. No task row in the matrix reaches it through the full present → tested → exercised chain: `production_exercised` is `false` for all 38. The 4 rows at `verified` are `P0-01`, `P0-02`, `P0-03`, `P0-04` and the matrix earns that status on a documentation basis — the P0 audit pack resolves on disk and GATE-0 is asserted in `P0_GATE_SUMMARY.md` — which is the correct gate for an audit deliverable but not the gate for a running feature. Treat them as **verified-as-audit-pack**, not verified-as-working-code.

## 2. The remaining work, in dependency order

Wave N depends only on waves < N. `verified` predecessors are treated as satisfied and are not repeated.

### Wave 0 — 3 task(s)

| manifest ID | title | phase | priority | status | what is actually missing | blocking decision |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P1-01` | Implement coherent application shell and navigation | P1 | P1 | implemented | exercise in production state: produce rows in `analytics_events`, `audit_logs`, `brand_pillars`, `brand_profiles`, `experiments`… | — |
| `M-P1-02` | Implement canonical provider and integration registry | P1 | P1 | implemented | exercise in production state: produce rows in `budget_ledger`, `channel_connectors`, `hosting_costs`, `research_sources`, `secret_refs`… | — |
| `M-P2-01` | Consolidate source registry and source health | P2 | P1 | implemented | exercise in production state: produce rows in `editorial_briefs`, `research_sources`, `source_registry`, `video_projects` | — |

### Wave 1 — 3 task(s)

| manifest ID | title | phase | priority | status | what is actually missing | blocking decision |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P1-03` | Implement secure credential vault and lifecycle | P1 | P1 | implemented | exercise in production state: produce rows in `audit_logs`, `channel_connectors`, `secret_refs` | — |
| `M-P2-02` | Integrate source acquisition and document ingestion | P2 | P1 | implemented | exercise in production state: produce rows in `brand_pillars`, `brand_profiles`, `document_versions`, `documents`, `fetch_state`… | — |
| `M-P5-01` | Implement owner-approved Brand Studio | P5 | P1 | blocked_by_owner | await owner decision `OD-01..OD-08 open set (see OWNER_DECISION_LIST.md); execution_mode names an owner gate` | OD-01..OD-08 open set (see OWNER_DECISION_LIST.md); execution_mode names an owner gate |

### Wave 2 — 4 task(s)

| manifest ID | title | phase | priority | status | what is actually missing | blocking decision |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P1-04` | Build frontend API and integrations Settings | P1 | P1 | not_started | build: functional_settings_ui, settings_api_contracts, tests_for_secret_masking_and_connection_flows | — |
| `M-P1-05` | Unify AI gateway and model routing | P1 | P1 | implemented | exercise in production state: produce rows in `audit_logs`, `expert_conflicts`, `expert_reports` | — |
| `M-P2-03` | Improve document processing and structural extraction | P2 | P1 | implemented | exercise in production state: produce rows in `document_versions`, `documents`, `fetch_state`, `knowledge_fts`, `passages`… | — |
| `M-P7-02` | Implement PR, mention and opportunity intelligence | P7 | P2 | blocked_by_owner | await owner decision `OD-01..OD-08 open set (see OWNER_DECISION_LIST.md); execution_mode names an owner gate` | OD-01..OD-08 open set (see OWNER_DECISION_LIST.md); execution_mode names an owner gate |

### Wave 3 — 4 task(s)

| manifest ID | title | phase | priority | status | what is actually missing | blocking decision |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P1-06` | Unify budget, resource and provider-health controls | P1 | P1 | implemented | exercise in production state: produce rows in `budget_ledger`, `campaign_approvals`, `hosting_costs` | — |
| `M-P2-04` | Implement research planning and specialist routing | P2 | P1 | implemented | exercise in production state: produce rows in `audit_logs`, `dossiers` | — |
| `M-P2-05` | Automate claim extraction and evidence linking before review | P2 | P0 | implemented | exercise in production state: produce rows in `document_versions`, `documents`, `editorial_briefs`, `passages` | — |
| `M-P3-01` | Implement canonical knowledge collections and document versioning | P3 | P1 | implemented | exercise in production state: produce rows in `audit_logs`, `document_versions`, `documents`, `fetch_state`, `knowledge_fts`… | — |

### Wave 4 — 3 task(s)

| manifest ID | title | phase | priority | status | what is actually missing | blocking decision |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P2-06` | Complete research dossier and source chronology | P2 | P1 | implemented | exercise in production state: produce rows in `analytics_events`, `dossiers`, `editorial_briefs`, `experiments`, `goals` | — |
| `M-P3-02` | Implement full-text and hybrid retrieval baseline | P3 | P1 | implemented | exercise in production state: produce rows in `budget_ledger`, `editorial_briefs`, `hosting_costs`, `knowledge_fts`, `retrieval_traces` | — |
| `M-P4-01` | Implement canonical agent registry and typed contracts | P4 | P1 | partial | complete the missing scope: modules present and 47 gate-critical test file(s)  but no live rows: agent_runs=332;agents=0;audit_logs=0;expe | — |

### Wave 5 — 3 task(s)

| manifest ID | title | phase | priority | status | what is actually missing | blocking decision |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P3-03` | Evaluate and optionally implement semantic retrieval | P3 | P2 | blocked_by_owner | await owner decision `OD-01..OD-08 open set (see OWNER_DECISION_LIST.md); execution_mode names an owner gate` | OD-01..OD-08 open set (see OWNER_DECISION_LIST.md); execution_mode names an owner gate |
| `M-P3-04` | Implement RAG evaluation, temporal and permission-aware retrieval | P3 | P1 | implemented | exercise in production state: produce rows in `knowledge_fts`, `ml_evaluations`, `retrieval_traces` | — |
| `M-P4-02` | Implement versioned skill registry and execution | P4 | P1 | not_started | build: skill_registry_and_runtime, docs/agents/SKILL_REGISTRY.md | — |

### Wave 6 — 1 task(s)

| manifest ID | title | phase | priority | status | what is actually missing | blocking decision |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P4-03` | Implement Prompt Registry and Prompt Studio | P4 | P1 | partial | complete the missing scope: modules present and 19 gate-critical test file(s)  but no live rows: agent_runs=332;agents=0;expert_profiles=0 | — |

### Wave 7 — 1 task(s)

| manifest ID | title | phase | priority | status | what is actually missing | blocking decision |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P4-04` | Implement bounded orchestration, memory and recovery | P4 | P1 | implemented | exercise in production state: produce rows in `agents`, `budget_ledger`, `expert_profiles`, `hosting_costs`, `workers`… | — |

### Wave 8 — 3 task(s)

| manifest ID | title | phase | priority | status | what is actually missing | blocking decision |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P4-05` | Implement agent and model evaluation dashboard | P4 | P1 | partial | complete the missing scope: modules present and 31 gate-critical test file(s)  but no live rows: agent_runs=332;agents=0;audit_logs=0;expe | — |
| `M-P5-02` | Implement content strategy and editorial lifecycle | P5 | P1 | implemented | exercise in production state: produce rows in `discovered_topics`, `editorial_adaptations`, `editorial_briefs`, `ideas` | — |
| `M-P8-01` | Harden durable scheduling, worker health and PC-off execution | P8 | P1 | implemented | exercise in production state: produce rows in `budget_ledger`, `hosting_costs`, `knowledge_entries`, `workers`, `workflow_runs`… | — |

### Wave 9 — 3 task(s)

| manifest ID | title | phase | priority | status | what is actually missing | blocking decision |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P5-03` | Implement platform adaptation and creative/media workflow | P5 | P2 | implemented | exercise in production state: produce rows in `audit_logs`, `editorial_adaptations`, `editorial_briefs`, `video_projects` | — |
| `M-P5-04` | Implement independent editorial and risk review | P5 | P1 | implemented | exercise in production state: produce rows in `campaign_approvals`, `editorial_briefs`, `qc_gates`, `qc_runs`, `qc_scores`… | — |
| `M-P8-02` | Complete audit, monitoring, backup and incident response | P8 | P1 | implemented | exercise in production state: produce rows in `audit_logs` | — |

### Wave 10 — 1 task(s)

| manifest ID | title | phase | priority | status | what is actually missing | blocking decision |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P6-01` | Implement owner approval queue and immutable approval binding | P6 | P1 | implemented | exercise in production state: produce rows in `audit_logs`, `campaign_approvals`, `publication_records` | — |

### Wave 11 — 1 task(s)

| manifest ID | title | phase | priority | status | what is actually missing | blocking decision |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P6-02` | Verify platform API feasibility and OAuth connectors | P6 | P1 | implemented | exercise in production state: produce rows in `channel_connectors`, `editorial_adaptations`, `knowledge_entries`, `publication_records`, `secret_refs` | — |

### Wave 12 — 1 task(s)

| manifest ID | title | phase | priority | status | what is actually missing | blocking decision |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P6-03` | Implement deterministic publishing, schedule and remote verification | P6 | P1 | implemented | exercise in production state: produce rows in `campaign_approvals`, `editorial_briefs`, `publication_records` | — |

### Wave 13 — 1 task(s)

| manifest ID | title | phase | priority | status | what is actually missing | blocking decision |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P7-01` | Implement provenance-aware analytics and goals | P7 | P2 | implemented | exercise in production state: produce rows in `analytics_events`, `audit_logs`, `dossiers`, `experiments`, `goals`… | — |

### Wave 14 — 1 task(s)

| manifest ID | title | phase | priority | status | what is actually missing | blocking decision |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P9-01` | Build integrated golden journeys and acceptance suite | P9 | P0 | implemented | exercise in production state: produce rows in `analytics_events`, `audit_logs`, `brand_pillars`, `brand_profiles`, `experiments`… | — |

### Wave 15 — 1 task(s)

| manifest ID | title | phase | priority | status | what is actually missing | blocking decision |
| --- | --- | --- | --- | --- | --- | --- |
| `M-P9-02` | Prepare final documentation, inventory and owner handover | P9 | P1 | blocked_by_owner | await owner decision `OD-01..OD-08 open set (see OWNER_DECISION_LIST.md); execution_mode names an owner gate` | OD-01..OD-08 open set (see OWNER_DECISION_LIST.md); execution_mode names an owner gate |

## 3. Non-task open items

171 of 180 non-task manifest rows are not closed. Grouped by the manifest's own `record_type`, largest first; these are catalogues, engines, documents and gates rather than buildable features, and each carries the matrix rationale verbatim so the gap is checkable:

| record type | open |
| --- | --- |
| `required_documentation` | 35 |
| `specialist_profile` | 30 |
| `engine` | 28 |
| `skill` | 24 |
| `workspace` | 17 |
| `core_agent` | 13 |
| `user_workflow` | 9 |
| `release_gate` | 8 |
| `owner_decision` | 7 |

### required_documentation — 35 open

| ID | name | status | gap |
| --- | --- | --- | --- |
| `docs/AGENT_INTERACTION_MATRIX.md` | AGENT_INTERACTION_MATRIX.md | partial | exists_at_required_path=False; candidates_on_disk=5 |
| `docs/AGENT_REGISTRY.md` | AGENT_REGISTRY.md | partial | exists_at_required_path=False; candidates_on_disk=1 |
| `docs/API_CONTRACTS.md` | API_CONTRACTS.md | partial | exists_at_required_path=False; candidates_on_disk=3 |
| `docs/APPROVAL_AND_AUTONOMY.md` | APPROVAL_AND_AUTONOMY.md | partial | exists_at_required_path=False; candidates_on_disk=3 |
| `docs/BACKUP_RESTORE.md` | BACKUP_RESTORE.md | missing | exists_at_required_path=False; candidates_on_disk=0 |
| `docs/CHANGELOG.md` | CHANGELOG.md | partial | exists_at_required_path=False; candidates_on_disk=1 |
| `docs/CLOUD_DEPLOYMENT.md` | CLOUD_DEPLOYMENT.md | partial | exists_at_required_path=False; candidates_on_disk=2 |
| `docs/CORPUS_CATALOGUE.csv` | CORPUS_CATALOGUE.csv | partial | exists_at_required_path=False; candidates_on_disk=3 |
| `docs/COST_AND_USAGE.md` | COST_AND_USAGE.md | partial | exists_at_required_path=False; candidates_on_disk=3 |
| `docs/DATA_MODEL.md` | DATA_MODEL.md | partial | exists_at_required_path=False; candidates_on_disk=3 |
| `docs/DEPENDENCY_GRAPH.md` | DEPENDENCY_GRAPH.md | partial | exists_at_required_path=False; candidates_on_disk=1 |
| `docs/FUNCTIONAL_REQUIREMENTS.md` | FUNCTIONAL_REQUIREMENTS.md | partial | exists_at_required_path=False; candidates_on_disk=3 |
| `docs/IMPLEMENTATION_BACKLOG.csv` | IMPLEMENTATION_BACKLOG.csv | partial | exists_at_required_path=False; candidates_on_disk=12 |
| `docs/INGESTION_SPEC.md` | INGESTION_SPEC.md | partial | exists_at_required_path=False; candidates_on_disk=3 |
| `docs/KNOWN_LIMITATIONS.md` | KNOWN_LIMITATIONS.md | partial | exists_at_required_path=False; candidates_on_disk=2 |
| `docs/OWNER_DECISIONS.md` | OWNER_DECISIONS.md | partial | exists_at_required_path=False; candidates_on_disk=3 |
| `docs/PLATFORM_CONNECTOR_MATRIX.md` | PLATFORM_CONNECTOR_MATRIX.md | partial | exists_at_required_path=False; candidates_on_disk=2 |
| `docs/PRODUCT_REQUIREMENTS.md` | PRODUCT_REQUIREMENTS.md | partial | exists_at_required_path=False; candidates_on_disk=3 |
| `docs/PROJECT_CHARTER.md` | PROJECT_CHARTER.md | missing | exists_at_required_path=False; candidates_on_disk=0 |
| `docs/PROMPT_EVALUATION.md` | PROMPT_EVALUATION.md | partial | exists_at_required_path=False; candidates_on_disk=1 |
| `docs/PROMPT_SCHEMA_REGISTRY.md` | PROMPT_SCHEMA_REGISTRY.md | missing | exists_at_required_path=False; candidates_on_disk=0 |
| `docs/PROVIDER_AND_CREDENTIALS.md` | PROVIDER_AND_CREDENTIALS.md | partial | exists_at_required_path=False; candidates_on_disk=4 |
| `docs/RAG_ARCHITECTURE.md` | RAG_ARCHITECTURE.md | partial | exists_at_required_path=False; candidates_on_disk=1 |
| `docs/RELEASE_EVIDENCE_INDEX.md` | RELEASE_EVIDENCE_INDEX.md | partial | exists_at_required_path=False; candidates_on_disk=26 |
| `docs/RETRIEVAL_EVALUATION.md` | RETRIEVAL_EVALUATION.md | partial | exists_at_required_path=False; candidates_on_disk=1 |
| `docs/RISK_REGISTER.md` | RISK_REGISTER.md | partial | exists_at_required_path=False; candidates_on_disk=4 |
| `docs/RUNBOOKS/` | RUNBOOKS | partial | exists_at_required_path=False; candidates_on_disk=8 |
| `docs/SECURITY_THREAT_MODEL.md` | SECURITY_THREAT_MODEL.md | partial | exists_at_required_path=False; candidates_on_disk=1 |
| `docs/SKILL_REGISTRY.md` | SKILL_REGISTRY.md | missing | exists_at_required_path=False; candidates_on_disk=0 |
| `docs/SPECIALIST_PROFILE_CATALOGUE.md` | SPECIALIST_PROFILE_CATALOGUE.md | missing | exists_at_required_path=False; candidates_on_disk=0 |
| `docs/SYSTEM_ARCHITECTURE.md` | SYSTEM_ARCHITECTURE.md | partial | exists_at_required_path=False; candidates_on_disk=5 |
| `docs/TOOL_REGISTRY.md` | TOOL_REGISTRY.md | missing | exists_at_required_path=False; candidates_on_disk=0 |
| `docs/UI_UX_SPECIFICATION.md` | UI_UX_SPECIFICATION.md | partial | exists_at_required_path=False; candidates_on_disk=6 |
| `docs/USER_FLOWS.md` | USER_FLOWS.md | partial | exists_at_required_path=False; candidates_on_disk=1 |
| `docs/WIREFRAMES.md` | WIREFRAMES.md | missing | exists_at_required_path=False; candidates_on_disk=0 |

### specialist_profile — 30 open

| ID | name | status | gap |
| --- | --- | --- | --- |
| `AGT-ACC-01` | Financial Accounting and Reporting | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-ACC-02` | Corporate Accounting and Company Accounts | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-ACC-03` | Audit, Assurance and Governance | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-ACC-04` | Direct Taxation | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-ACC-05` | GST and Indirect Taxation | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-AI-01` | LLM, RAG and Agent Systems | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-AI-02` | Machine Learning and Data Science | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-AI-03` | AI Governance, Safety and Model Risk | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-AUTO-01` | Vehicle Engineering and Powertrain | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-AUTO-02` | EVs, Batteries and Charging | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-AUTO-03` | Automotive Industry, Market and Ownership | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-AUTO-04` | Automotive Regulation, Safety and Standards | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-BIZ-01` | Strategy and Management | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-BIZ-02` | Entrepreneurship, Product and Market Research | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-BIZ-03` | Operations, Process and Organisation | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-FIN-01` | Macroeconomics and Public Finance | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-FIN-02` | Financial Institutions and Banking | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-FIN-03` | Markets, Securities and Investment Systems | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-FIN-04` | Corporate Finance and Valuation | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-LAW-01` | Constitutional, Public and Administrative Law | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-LAW-02` | Criminal Law and Procedure | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-LAW-03` | Company Law, Corporate Governance and Insolvency | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-LAW-04` | Securities and Capital Markets Law | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-LAW-05` | Banking, Financial Regulation and Insurance Law | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-LAW-06` | Civil Law, Property, Contract and Civil Procedure | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-LAW-07` | Technology, Intellectual Property, Cyber and Data Law | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-LAW-08` | Tax Law and Statutory Interpretation | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-TECH-01` | Software Architecture and Product Engineering | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-TECH-02` | Cloud, Platform and DevOps Engineering | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |
| `AGT-TECH-03` | Cybersecurity, Privacy and Data Engineering | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=analyst_profile_key; nearest=7 profile_key values in lexbri |

### engine — 28 open

| ID | name | status | gap |
| --- | --- | --- | --- |
| `ENG-03` | Agent Orchestration Engine | implemented | matrix status=implemented_and_verified breadth=multi-module owner_module=orchestrator.py live=workflow_runs=0;workflow_s |
| `ENG-04` | Agent Runtime Engine | implemented | matrix status=implemented_and_verified breadth=multi-module owner_module=experts.py live=agent_runs=332;agents=0;expert_ |
| `ENG-05` | Skill Execution Engine | not_started | matrix status=missing breadth=none owner_module=none live=no_table_named gate_critical_tests=0 |
| `ENG-08` | Memory Engine | implemented | matrix status=implemented_and_verified breadth=single-module owner_module=studio/knowledge.py live=knowledge_entries=0 g |
| `ENG-09` | Agent Evaluation Engine | partial | matrix status=partial breadth=wide owner_module=evaluation.py live=ml_evaluations=0 gate_critical_tests=11 |
| `ENG-10` | Source Discovery Engine | implemented | matrix status=implemented_and_verified breadth=multi-module owner_module=scraper/registry.py live=research_sources=0;sou |
| `ENG-11` | Data Acquisition Engine | implemented | matrix status=implemented_and_verified breadth=multi-module owner_module=scraper/controller.py live=fetch_state=0;source |
| `ENG-12` | Document Processing Engine | implemented | matrix status=implemented_and_verified breadth=multi-module owner_module=processing/tags.py live=passages=0;documents=0; |
| `ENG-13` | Research Planning Engine | implemented | matrix status=implemented_and_verified breadth=multi-module owner_module=studio/research.py live=dossiers=0 gate_critica |
| `ENG-14` | Knowledge and RAG Engine | implemented | matrix status=implemented_and_verified breadth=multi-module owner_module=studio/knowledge.py live=knowledge_fts=0;retrie |
| `ENG-16` | Legal Intelligence Engine | implemented_not_verified | matrix status=implemented_not_verified breadth=multi-module owner_module=legal.py live=judgment_extractions=0;legal_prov |
| `ENG-17` | Event and Entity Intelligence Engine | implemented | matrix status=implemented_and_verified breadth=multi-module owner_module=watchlists.py live=events=4591;topic_entities=0 |
| `ENG-18` | Cross-domain Synthesis Engine | implemented | matrix status=implemented_and_verified breadth=single-module owner_module=studio/research.py live=expert_conflicts=0;exp |
| `ENG-19` | Content Strategy Engine | implemented | matrix status=implemented_and_verified breadth=wide owner_module=studio/formats.py live=discovered_topics=0;content_item |
| `ENG-20` | Brand Intelligence Engine | implemented | matrix status=implemented_and_verified breadth=multi-module owner_module=studio/brand.py live=brand_pillars=0;brand_prof |
| `ENG-21` | Content Generation Engine | partial | matrix status=partial breadth=multi-module owner_module=ai/generator.py live=editorial_briefs=0;briefs=108 gate_critical |
| `ENG-22` | Platform Adaptation Engine | implemented | matrix status=implemented_and_verified breadth=wide owner_module=distribute/ship.py live=editorial_adaptations=0 gate_cr |
| `ENG-23` | Creative and Media Engine | implemented | matrix status=implemented_and_verified breadth=wide owner_module=video/studio.py live=video_projects=0;media_assets=15 g |
| `ENG-24` | Editorial Quality Engine | implemented | matrix status=implemented_and_verified breadth=multi-module owner_module=studio/review.py live=qc_runs=0;qc_scores=0;rev |
| `ENG-25` | Publishing and Distribution Engine | implemented | matrix status=implemented_and_verified breadth=wide owner_module=studio/publishing.py live=publication_records=0;publica |
| `ENG-26` | Analytics and Growth Engine | implemented | matrix status=implemented_and_verified breadth=wide owner_module=analytics/searchconsole.py live=experiments=0;analytics |
| `ENG-27` | API and Integration Management Engine | implemented | matrix status=implemented_and_verified breadth=wide owner_module=connectors.py live=secret_refs=0;channel_connectors=0;p |
| `ENG-28` | Workflow and Scheduling Engine | implemented | matrix status=implemented_and_verified breadth=multi-module owner_module=jobs.py live=jobs=71;workers=0 gate_critical_te |
| `ENG-29` | Security and Permission Engine | implemented | matrix status=implemented_and_verified breadth=multi-module owner_module=admin/auth.py live=audit_logs=0 gate_critical_t |
| `ENG-30` | Approval and Policy Engine | implemented | matrix status=implemented_and_verified breadth=multi-module owner_module=studio/approval.py live=publish_controls=6;camp |
| `ENG-31` | Budget and Resource Engine | partial | matrix status=partial breadth=multi-module owner_module=budget.py live=budget_ledger=0;hosting_costs=0 gate_critical_tes |
| `ENG-32` | Audit and Observability Engine | implemented | matrix status=implemented_and_verified breadth=multi-module owner_module=studio/audit.py live=audit_logs=0 gate_critical |
| `ENG-34` | Notification Engine | implemented_not_verified | matrix status=implemented_not_verified breadth=single-module owner_module=notifications.py live=no_table_named gate_crit |

### skill — 24 open

| ID | name | status | gap |
| --- | --- | --- | --- |
| `SKL-001` | Skill Taxonomy and Registry | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-002` | Agent-versus-Skill Decision Framework | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-003` | Research Planning | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-004` | Source Discovery and Rights | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-005` | Legal Judgment Analysis | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-006` | Legislation Lifecycle | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-007` | Statutory Comparison | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-008` | Citation Validation | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-009` | Financial Filing Analysis | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-010` | Accounting Standard Interpretation | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-011` | Financial Calculation | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-012` | Academic Paper Review | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-013` | Technical Documentation Analysis | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-014` | Automotive Specification Comparison | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-015` | Cross-domain Synthesis | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-016` | Editorial Brief | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-017` | Platform Adaptation | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-018` | Visual and Infographic Specification | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-019` | Video Storyboard | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-020` | Quality Evaluation | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-021` | Incident and Correction | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-022` | Opportunity Assessment | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-023` | Profile and Portfolio Evidence | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `SKL-024` | Data Export and Handover | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |

### workspace — 17 open

| ID | name | status | gap |
| --- | --- | --- | --- |
| `UI-01` | Command Centre | missing | workspace_id literal in DESTINATIONS=False; UI-nn occurrences in source=0 |
| `UI-02` | Newsroom and Discovery | missing | workspace_id literal in DESTINATIONS=False; UI-nn occurrences in source=0 |
| `UI-03` | Research Workbench | missing | workspace_id literal in DESTINATIONS=False; UI-nn occurrences in source=0 |
| `UI-04` | Legal Intelligence | missing | workspace_id literal in DESTINATIONS=False; UI-nn occurrences in source=0 |
| `UI-05` | Finance and Business Intelligence | missing | workspace_id literal in DESTINATIONS=False; UI-nn occurrences in source=0 |
| `UI-06` | Technology and AI Intelligence | missing | workspace_id literal in DESTINATIONS=False; UI-nn occurrences in source=0 |
| `UI-07` | Knowledge Base and RAG | missing | workspace_id literal in DESTINATIONS=False; UI-nn occurrences in source=0 |
| `UI-08` | Agent Studio | missing | workspace_id literal in DESTINATIONS=False; UI-nn occurrences in source=0 |
| `UI-09` | Skills and Tools Studio | missing | workspace_id literal in DESTINATIONS=False; UI-nn occurrences in source=0 |
| `UI-10` | Prompt Studio | missing | workspace_id literal in DESTINATIONS=False; UI-nn occurrences in source=0 |
| `UI-11` | Editorial Studio | missing | workspace_id literal in DESTINATIONS=False; UI-nn occurrences in source=0 |
| `UI-12` | Creative Studio | missing | workspace_id literal in DESTINATIONS=False; UI-nn occurrences in source=0 |
| `UI-13` | Brand Studio | missing | workspace_id literal in DESTINATIONS=False; UI-nn occurrences in source=0 |
| `UI-14` | Publishing Centre | missing | workspace_id literal in DESTINATIONS=False; UI-nn occurrences in source=0 |
| `UI-15` | Analytics and Goals | missing | workspace_id literal in DESTINATIONS=False; UI-nn occurrences in source=0 |
| `UI-16` | PR and Opportunities | missing | workspace_id literal in DESTINATIONS=False; UI-nn occurrences in source=0 |
| `UI-17` | Settings and Operations | missing | workspace_id literal in DESTINATIONS=False; UI-nn occurrences in source=0 |

### core_agent — 13 open

| ID | name | status | gap |
| --- | --- | --- | --- |
| `AGT-CORE-01` | Master Orchestrator | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `AGT-CORE-02` | Trend Intelligence | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `AGT-CORE-03` | Current Affairs Intelligence | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `AGT-CORE-04` | Legal Intelligence Lead | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `AGT-CORE-05` | Watchlist and Owner Research | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `AGT-CORE-06` | Editor-in-Chief | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `AGT-CORE-07` | Skill and Tool Execution | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `AGT-CORE-08` | Social Strategy and Distribution | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `AGT-CORE-09` | Independent Quality Control | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `AGT-CORE-10` | Legal, Rights and Risk Review | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `AGT-CORE-11` | Publisher and Connector Workers | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `AGT-CORE-12` | Analytics and Learning | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |
| `AGT-CORE-13` | Incident Response | missing | identifier literal appears 0 times in lexbrief/*.py; carrier=none |

### user_workflow — 9 open

| ID | name | status | gap |
| --- | --- | --- | --- |
| `UJ-01` | First-time setup | pending | 11 declared steps; UJ-nn occurrences in source=0; no per-step probe run - pending |
| `UJ-02` | Add API provider | pending | 8 declared steps; UJ-nn occurrences in source=0; no per-step probe run - pending |
| `UJ-03` | Research a question | pending | 10 declared steps; UJ-nn occurrences in source=0; no per-step probe run - pending |
| `UJ-04` | Scheduled intelligence monitoring | pending | 8 declared steps; UJ-nn occurrences in source=0; no per-step probe run - pending |
| `UJ-05` | Research to editorial | pending | 10 declared steps; UJ-nn occurrences in source=0; no per-step probe run - pending |
| `UJ-06` | Approve and publish | pending | 11 declared steps; UJ-nn occurrences in source=0; no per-step probe run - pending |
| `UJ-07` | Configure agent | pending | 9 declared steps; UJ-nn occurrences in source=0; no per-step probe run - pending |
| `UJ-08` | Ingest into RAG | pending | 12 declared steps; UJ-nn occurrences in source=0; no per-step probe run - pending |
| `UJ-09` | Change model provider | pending | 8 declared steps; UJ-nn occurrences in source=0; no per-step probe run - pending |

### release_gate — 8 open

| ID | name | status | gap |
| --- | --- | --- | --- |
| `GATE-1` | Settings and Provider Security | pending | 4 requirements; gate appears only in docs/reconciliation/*; no dedicated evidence document |
| `GATE-2` | Research and Evidence | pending | 4 requirements; gate appears only in docs/reconciliation/*; no dedicated evidence document |
| `GATE-3` | Agent, Skill and Prompt Runtime | pending | 6 requirements; gate appears only in docs/reconciliation/*; no dedicated evidence document |
| `GATE-4` | RAG and Knowledge | pending | 5 requirements; gate appears only in docs/reconciliation/*; no dedicated evidence document |
| `GATE-5` | Editorial and Brand | pending | 5 requirements; gate appears only in docs/reconciliation/*; no dedicated evidence document |
| `GATE-6` | Publishing | pending | 5 requirements; gate appears only in docs/reconciliation/*; no dedicated evidence document |
| `GATE-7` | Operations and Cloud | pending | 4 requirements; gate appears only in docs/reconciliation/*; no dedicated evidence document |
| `GATE-8` | Production Handover | pending | 4 requirements; gate appears only in docs/reconciliation/*; no dedicated evidence document |

### owner_decision — 7 open

| ID | name | status | gap |
| --- | --- | --- | --- |
| `OD-02` | Approve actual provider credentials and live external AP | blocked | open; default constraint holds |
| `OD-03` | Approve paid provider use or changes to documented budge | blocked | open; default constraint holds |
| `OD-04` | Approve public deployment  DNS/domain changes and public | blocked | open; default constraint holds |
| `OD-05` | Approve social publishing permissions and authority. | blocked | open; default constraint holds |
| `OD-06` | Confirm personal biography  qualifications  projects  ac | blocked | open; default constraint holds |
| `OD-07` | Approve cloud host  region and any data transfer outside | blocked | open; default constraint holds |
| `OD-08` | Approve production database migrations or destructive da | blocked | open; default constraint holds |

## 4. Two registers claim governance — overlap measured, not merged

The manifest has 38 tasks in the `M-P<n>-<nn>` shape. `docs/personal_brand_v1/TASK_TRACEABILITY_MATRIX.csv` has **89** tasks in `GOV-…` style namespaces (15 prefixes: AI, AN, BRAND, CNT, EDT, FUT, GOV, MED, MON, OPS, PR, REL, RES, SOC, WEB).

| relation | count |
| --- | --- |
| exact task-ID collisions between the two registers | 0 |
| task-ID collisions with `docs/phase0/IMPLEMENTATION_BACKLOG.md` (measured: 62 IDs in that document) | **35 of 38** |
| manifest tasks with a topical match in the brand register (Jaccard >= 0.18 on title+gap tokens) | 1 |
| of those, strong matches (>= 0.30) | 0 |

They **do not collide by ID** — the namespaces differ — so the collision problem is with `docs/phase0/IMPLEMENTATION_BACKLOG.md`, not with the brand programme. Neither document cross-references the other. The measured topical overlap is **1** task pairs at Jaccard >= 0.18 and 0 at >= 0.30, which is thin — so these are largely **different work described in similar vocabulary**, not the same 127 tasks wearing two names. The programme that owns the roadmap is still an owner question, but it is a governance question, not a duplication problem. The best match is:

| manifest task | brand task | similarity |
| --- | --- | --- |
| `M-P5-01` | `CNT-005` | 0.21 |

Not merged here. **Which register governs future delivery is an owner decision** — recorded in `OWNER_DECISION_LIST.md`.

## 5. What the corrected backlog is really asking for

Sorted by the shape of the work rather than by ID:

| class | tasks | first action |
| --- | --- | --- |
| code + tests exist, live tables empty | 25 | run the feature against the live database so rows exist (the `verified` gate is `production_exercised`) |
| scope partly built (catalogue carriers absent) | 3 | give `AGT-CORE-*`, the 30 specialist profiles and `SKL-001…024` a real ID carrier in source |
| owner-blocked | 4 | see `OWNER_DECISION_LIST.md`; no engineering step unblocks these |
| genuinely unbuilt | 2 | build |

Sequenced differently from the manifest: the manifest ordered P0→P9 by feature area; measured, the binding constraint is that **38 of 38** task rows have `production_exercised = false` — not one feature in the manifest has an evidenced run against the live database. (`briefs` holds 108 and `evidence_claims` holds 1734, so the product has been driven; what has not been done is recording which task drove which table) A single exercise pass over wave 0–15 would move 25 rows from `implemented` to `verified` without writing new code.

---

Generated by `docs/manifest_v1/_generate_backlog.py`. Transcript: `_generate_backlog_log.txt`. Re-run after `_generate_manifest_matrix.py` so this projection cannot drift from its input.

