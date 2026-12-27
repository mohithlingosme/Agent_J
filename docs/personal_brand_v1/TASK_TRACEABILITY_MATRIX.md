# LexBrief Personal Brand & PR System V1 - Requirement Traceability Matrix

Generated: 2026-12-19 by the Part C baseline audit. Machine-readable twin: `TASK_TRACEABILITY_MATRIX.csv` (authoritative; this document is the readable projection).

## 1. How to read this

Scope: **all 89 task IDs** from `LexBrief_Personal_Brand_PR_System_Completion_Task_Register_v1.0.md`, IDs preserved exactly, 17 Part C4 columns per task, no merges and no removals.

Status vocabulary is Part B2 and is deliberately evidence-based: *verified working*, *working with limitations*, *partially implemented*, *broken*, *configuration-dependent*, *not implemented*, *unknown*, *proposed*, *deferred*. Starting status for an unaudited requirement is UNKNOWN; nothing here is marked verified without an evidence string.

Three rules that decide most statuses, taken from the audit findings:

- **A table is not a feature.** Where the schema and service exist but the live installation has 0 rows, the status is *partially implemented* or *configuration-dependent*, never *working*.
- **A screen is not a publisher.** Where a desktop destination or panel route exists with no backing implementation (e.g. `xthreads`, `facebook`), the status is *not implemented* with the UI noted as misleading.
- **Nothing is verified on this machine that needs a credential the owner has not supplied.** Those rows are *configuration-dependent* and name the decision (D-nn) and the existing gate (#n).

Acceptance test IDs use the scheme `AT-<TASK-ID>-<n>`, one per acceptance criterion in the register task card. They are planned test identifiers, not claims that a test already exists. Existing test coverage is recorded separately in the *Existing tests* column.

Milestones: V1-M0 baseline (this audit), V1-M1 dependable operation, V1-M2 identity live, V1-M3 editorial engine live, V1-M4 presence live, V1-M5 acceptance and handover.

## 2. Status census

| Implementation status | Tasks |
|---|---|
| verified working | 2 |
| working with limitations | 25 |
| partially implemented | 33 |
| broken | 1 |
| configuration-dependent | 11 |
| not implemented | 15 |
| deferred | 2 |
| **Total** | **89** |

### By priority

| Priority | Tasks |
|---|---|
| P0 | 44 |
| P1 | 39 |
| P2 | 4 |
| FUTURE | 2 |

## 3. Programme summary

| Programme | Tasks | Verified working | Working with limitations | Partial | Broken | Config-dependent | Not implemented | Deferred |
|---|---|---|---|---|---|---|---|---|
| GOV | 7 | 1 | 2 | 4 | 0 | 0 | 0 | 0 |
| BRAND | 7 | 0 | 0 | 4 | 1 | 1 | 1 | 0 |
| MON | 6 | 0 | 3 | 1 | 0 | 1 | 1 | 0 |
| RES | 6 | 0 | 2 | 3 | 0 | 1 | 0 | 0 |
| EDT | 6 | 0 | 2 | 3 | 0 | 1 | 0 | 0 |
| CNT | 6 | 1 | 1 | 2 | 0 | 0 | 2 | 0 |
| MED | 5 | 0 | 3 | 0 | 0 | 2 | 0 | 0 |
| WEB | 7 | 0 | 1 | 3 | 0 | 1 | 2 | 0 |
| SOC | 9 | 0 | 2 | 2 | 0 | 2 | 3 | 0 |
| PR | 5 | 0 | 0 | 1 | 0 | 0 | 4 | 0 |
| AN | 5 | 0 | 0 | 3 | 0 | 1 | 1 | 0 |
| AI | 7 | 0 | 4 | 2 | 0 | 0 | 1 | 0 |
| OPS | 6 | 0 | 4 | 2 | 0 | 0 | 0 | 0 |
| REL | 5 | 0 | 1 | 3 | 0 | 1 | 0 | 0 |
| FUT | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 2 |

## 4. Full matrix

The CSV carries the complete untruncated text of every field. This table shows the decision-relevant columns; consult the CSV for the full evidence and required-change strings.


### Programme GOV (7 tasks)

| ID | P | Title | Status | Dependencies | Owner decision | Milestone |
|---|---|---|---|---|---|---|
| GOV-001 | P0 | Freeze the V1 product objective | partially implemented | None | D-56 (ratify charter + reconcile predecessor plans) | V1-M0 Baseline (this audit) |
| GOV-002 | P0 | Inspect the actual repository and live installation | verified working | GOV-001 | D-01 (commit strategy), D-06 (ratify fresh re-measurement) | V1-M0 Baseline (this audit) |
| GOV-003 | P0 | Create a requirement-to-code traceability matrix | partially implemented | GOV-002 | D-56 | V1-M0 Baseline (this audit) |
| GOV-004 | P0 | Resolve R11 operational blockers before expansion | working with limitations | GOV-002 | D-01, D-02 (= existing gate #14), D-03, D-05 | V1-M1 Dependable operation |
| GOV-005 | P1 | Create a V1 scope and change-control register | partially implemented | GOV-001 | D-56, D-16 (each new source is a scope change) | V1-M0 Baseline (this audit) |
| GOV-006 | P0 | Define owner authority and approval boundaries | working with limitations | GOV-001, GOV-002 | D-14 (approve the action-authority matrix), D-24 (materiality rules) | V1-M1 Dependable operation |
| GOV-007 | P0 | Define personal data, privacy and consent boundaries | partially implemented | GOV-001, GOV-002 | D-40 (data classes allowed off-machine), D-47 (retention + notice wording), D-36 (newsletter enablement), D-04 (ACL) | V1-M1 Dependable operation |

### Programme BRAND (7 tasks)

| ID | P | Title | Status | Dependencies | Owner decision | Milestone |
|---|---|---|---|---|---|---|
| BRAND-001 | P0 | Create the master personal brand profile | partially implemented | GOV-001 | D-07 (existing gate #9 — confirm biography and brand facts) | V1-M2 Identity live |
| BRAND-002 | P0 | Define the V1 content pillars and their boundaries | broken | BRAND-001 | D-08 (confirm pillars, boundaries, priorities) | V1-M2 Identity live |
| BRAND-003 | P0 | Define audience segments and intended value | partially implemented | BRAND-001, BRAND-002 | D-09 (confirm which audiences matter most) | V1-M2 Identity live |
| BRAND-004 | P0 | Write the voice and tone guide | partially implemented | BRAND-001 | D-10 (approve voice guide + sample corpus) | V1-M2 Identity live |
| BRAND-005 | P0 | Create the personal brand evidence register | not implemented | BRAND-001 | D-11 (supply evidence documents/links per claim) | V1-M2 Identity live |
| BRAND-006 | P1 | Define naming, brand architecture and visual identity | configuration-dependent | BRAND-001 | D-12 (identity + assets), D-48 (persona wording boundary) | V1-M2 Identity live |
| BRAND-007 | P0 | Define editorial boundaries and sensitive-topic policy | partially implemented | BRAND-001, BRAND-004 | D-13 (approve boundaries + do-not-publish list), D-18 (platform red line) | V1-M2 Identity live |

### Programme MON (6 tasks)

| ID | P | Title | Status | Dependencies | Owner decision | Milestone |
|---|---|---|---|---|---|---|
| MON-001 | P0 | Build a source coverage map for the five pillars | working with limitations | GOV-002, BRAND-002 | D-15 (existing gate #12 — rights review), D-16 (approve each addition) | V1-M2 Identity live |
| MON-002 | P0 | Create personal-brand monitoring topics and watchlists | working with limitations | MON-001, BRAND-002 | D-08, D-15, D-16, D-20 | V1-M2 Identity live |
| MON-003 | P0 | Implement source freshness and outage monitoring | configuration-dependent | MON-001 | D-16, D-18 | V1-M3 Editorial engine live |
| MON-004 | P1 | Implement relevance scoring for potential content topics | not implemented | MON-002, BRAND-007 | D-17 (supply identity set) | V1-M4 Presence live |
| MON-005 | P1 | Create a daily/weekly personal-brand intelligence digest | working with limitations | MON-002, MON-003, MON-004 | D-19 (cadence), D-02 (clear the queue first) | V1-M3 Editorial engine live |
| MON-006 | P1 | Create a content opportunity backlog | partially implemented | MON-004 | D-18, D-20 | V1-M3 Editorial engine live |

### Programme RES (6 tasks)

| ID | P | Title | Status | Dependencies | Owner decision | Milestone |
|---|---|---|---|---|---|---|
| RES-001 | P0 | Audit and improve research retrieval | working with limitations | GOV-003, MON-001 | D-15 (rights for material kept), D-21 | V1-M3 Editorial engine live |
| RES-002 | P0 | Improve claim-level evidence and citation validation | working with limitations | RES-001, BRAND-007 | D-21, D-22 | V1-M3 Editorial engine live |
| RES-003 | P1 | Build a reusable research dossier workflow | configuration-dependent | RES-001, RES-002 | D-15, D-16, D-21 | V1-M3 Editorial engine live |
| RES-004 | P0 | Implement specialist legal/regulatory research checks | partially implemented | RES-002, RES-003 | D-15 (manual extraction for the 5 legal sources), D-21 (citation standard) | V1-M3 Editorial engine live |
| RES-005 | P1 | Create a cross-domain analysis and originality step | partially implemented | RES-003, EDT-002 | D-21, D-22, D-37 (cloud needed for the heavier synthesis) | V1-M3 Editorial engine live |
| RES-006 | P1 | Create a source rights, attribution and retention register | partially implemented | MON-001 | D-15 (= gate #12), D-47 (retention rules) | V1-M3 Editorial engine live |

### Programme EDT (6 tasks)

| ID | P | Title | Status | Dependencies | Owner decision | Milestone |
|---|---|---|---|---|---|---|
| EDT-001 | P0 | Create the editorial calendar and cadence rules | partially implemented | MON-006 | D-23, D-19, D-08, D-09 | V1-M3 Editorial engine live |
| EDT-002 | P0 | Create content briefs before drafting | working with limitations | EDT-001, RES-003 | D-09, D-08, D-10 | V1-M3 Editorial engine live |
| EDT-003 | P1 | Define editorial formats and recurring series | configuration-dependent | EDT-002 | D-08, D-10, D-23 | V1-M3 Editorial engine live |
| EDT-004 | P0 | Implement editorial quality and reputation scoring | partially implemented | EDT-002, RES-002 | D-22, D-13, D-10 | V1-M3 Editorial engine live |
| EDT-005 | P0 | Implement editorial approvals and corrections | working with limitations | EDT-004, GOV-006 | D-24 (materiality), D-25 (corrections policy), D-14 | V1-M3 Editorial engine live |
| EDT-006 | P1 | Create a weekly editorial review and planning ritual | partially implemented | AN-001, EDT-001 | D-23, D-50 | V1-M4 Presence live |

### Programme CNT (6 tasks)

| ID | P | Title | Status | Dependencies | Owner decision | Milestone |
|---|---|---|---|---|---|---|
| CNT-001 | P0 | Create the master content object and version linkage | verified working | EDT-002 | D-14, D-24 | V1-M3 Editorial engine live |
| CNT-002 | P0 | Implement platform-specific adaptation | working with limitations | CNT-001, EDT-003 | D-10, D-08, D-21 | V1-M3 Editorial engine live |
| CNT-003 | P1 | Build the content repurposing engine | partially implemented | CNT-002, MED-001 | D-10, D-37, D-39 | V1-M3 Editorial engine live |
| CNT-004 | P1 | Create explainers and educational content templates | partially implemented | CNT-002 | D-08, D-09, D-10 | V1-M3 Editorial engine live |
| CNT-005 | P1 | Create personal project and build-in-public updates | not implemented | BRAND-005, CNT-001 | D-11, D-45, D-07 | V1-M3 Editorial engine live |
| CNT-006 | P1 | Create content originality and duplication checks | not implemented | RES-006, CNT-001 | D-22 | V1-M3 Editorial engine live |

### Programme MED (5 tasks)

| ID | P | Title | Status | Dependencies | Owner decision | Milestone |
|---|---|---|---|---|---|---|
| MED-001 | P1 | Complete the approved visual asset library | working with limitations | BRAND-006, RES-006 | D-12, D-41/D-42 (host dependency installs) | V1-M3 Editorial engine live |
| MED-002 | P1 | Improve carousel generation and QA | working with limitations | MED-001, CNT-002 | D-12, D-44 | V1-M3 Editorial engine live |
| MED-003 | P1 | Complete short-video production workflow | configuration-dependent | MED-001, CNT-003 | D-41, D-42 | V1-M3 Editorial engine live |
| MED-004 | P2 | Introduce voice and narration policy | configuration-dependent | MED-003 | D-42, D-12 (likeness/voice consent) | V1-M3 Editorial engine live |
| MED-005 | P1 | Implement media quality and rights review | working with limitations | MED-001, RES-006 | D-12, D-41 | V1-M3 Editorial engine live |

### Programme WEB (7 tasks)

| ID | P | Title | Status | Dependencies | Owner decision | Milestone |
|---|---|---|---|---|---|---|
| WEB-001 | P0 | Reconfigure website information architecture for the personal brand | partially implemented | BRAND-001, BRAND-002 | D-43 (approve IA), D-07, D-08 | V1-M4 Presence live |
| WEB-002 | P0 | Create the visual website design system | not implemented | WEB-001, BRAND-006 | D-44, D-12 | V1-M4 Presence live |
| WEB-003 | P0 | Build the professional profile and portfolio | not implemented | WEB-001, BRAND-005 | D-45, D-11, D-07 | V1-M4 Presence live |
| WEB-004 | P1 | Complete article and publication templates | partially implemented | WEB-002, CNT-001 | D-46, D-25 | V1-M4 Presence live |
| WEB-005 | P0 | Complete domain and deployment configuration | configuration-dependent | WEB-002, WEB-004 | D-33, D-34, D-35 | V1-M4 Presence live |
| WEB-006 | P1 | Configure website contact, privacy and newsletter functions | partially implemented | WEB-001, GOV-007, OPS-004 | D-36, D-47, D-52 | V1-M4 Presence live |
| WEB-007 | P1 | Complete technical SEO and structured data | working with limitations | WEB-004, WEB-005 | D-32, D-33 | V1-M4 Presence live |

### Programme SOC (9 tasks)

| ID | P | Title | Status | Dependencies | Owner decision | Milestone |
|---|---|---|---|---|---|---|
| SOC-001 | P0 | Confirm the official channel inventory | partially implemented | BRAND-001 | D-26…D-31, D-12 | V1-M4 Presence live |
| SOC-002 | P0 | Create a unified social publishing ledger | working with limitations | SOC-001, CNT-001 | D-14, D-24 | V1-M4 Presence live |
| SOC-003 | P1 | Verify Instagram publishing integration | configuration-dependent | SOC-001, SOC-002, GOV-006, OPS-001 | D-26 (= gate #5) | V1-M4 Presence live |
| SOC-004 | P1 | Verify YouTube upload integration | configuration-dependent | SOC-001, SOC-002, MED-003 | D-27 (= gate #5), D-41 | V1-M4 Presence live |
| SOC-005 | P1 | Complete LinkedIn publishing workflow | partially implemented | SOC-001, SOC-002 | D-28 (= gate #4) | V1-M4 Presence live |
| SOC-006 | P1 | Complete X and Threads package workflows | not implemented | SOC-001, SOC-002 | D-29, D-30, D-18 | V1-M4 Presence live |
| SOC-007 | P1 | Verify Facebook Page workflow | not implemented | SOC-001, SOC-002 | D-31 (= gate #3) | V1-M5 Acceptance and handover |
| SOC-008 | P0 | Implement safe scheduling and channel-specific automation | working with limitations | SOC-002, SOC-003, SOC-004, SOC-006, SOC-007 | D-14, D-19, D-26, D-27 | V1-M4 Presence live |
| SOC-009 | P2 | Implement channel profile consistency monitoring | not implemented | BRAND-001, SOC-001 | D-12, D-26, D-27 | V1-M5 Acceptance and handover |

### Programme PR (5 tasks)

| ID | P | Title | Status | Dependencies | Owner decision | Milestone |
|---|---|---|---|---|---|---|
| PR-001 | P0 | Define the personal PR operating policy | not implemented | BRAND-007, GOV-005 | D-13, D-54 | V1-M4 Presence live |
| PR-002 | P1 | Build public mention and identity monitoring | not implemented | SOC-001, GOV-007 | D-17, D-53 | V1-M4 Presence live |
| PR-003 | P2 | Create professional opportunity discovery | not implemented | BRAND-005, MON-002 | D-54 | V1-M5 Acceptance and handover |
| PR-004 | P1 | Create announcements and milestone communications | not implemented | BRAND-005, CNT-005, WEB-003 | D-11, D-07 | V1-M4 Presence live |
| PR-005 | P1 | Create reputation incident and correction workflow | partially implemented | PR-001, SOC-002, WEB-004 | D-25, D-53 | V1-M4 Presence live |

### Programme AN (5 tasks)

| ID | P | Title | Status | Dependencies | Owner decision | Milestone |
|---|---|---|---|---|---|---|
| AN-001 | P0 | Define the personal-brand KPI framework | partially implemented | GOV-002, SOC-001 | D-49, D-50 | V1-M4 Presence live |
| AN-002 | P1 | Connect analytics sources and manual imports | configuration-dependent | SOC-003, SOC-004, WEB-005 | D-49, D-32 | V1-M4 Presence live |
| AN-003 | P1 | Build the weekly and monthly performance review | partially implemented | AN-001, AN-002 | D-50, D-51 | V1-M4 Presence live |
| AN-004 | P2 | Implement editorial experiments and controlled learning | not implemented | AN-003, BRAND-004 | D-50, D-10 | V1-M5 Acceptance and handover |
| AN-005 | P1 | Create a personal digital presence health report | partially implemented | SOC-002, WEB-005, AN-002 | D-49, D-50 | V1-M4 Presence live |

### Programme AI (7 tasks)

| ID | P | Title | Status | Dependencies | Owner decision | Milestone |
|---|---|---|---|---|---|---|
| AI-001 | P0 | Audit and reuse the existing AI gateway | working with limitations | GOV-002 | D-37 (keys + price rows), D-38 (budget) | V1-M1 Dependable operation |
| AI-002 | P1 | Create task-based model profiles | not implemented | AI-001 | D-37, D-39 | V1-M4 Presence live |
| AI-003 | P0 | Add privacy-aware prompt construction | partially implemented | AI-001, GOV-007 | D-40, D-37 | V1-M1 Dependable operation |
| AI-004 | P0 | Implement cost estimation and actual cost reconciliation | working with limitations | AI-001, GOV-005 | D-37, D-38 | V1-M1 Dependable operation |
| AI-005 | P1 | Implement prompt and output schema registry | partially implemented | AI-002 | D-39 | V1-M4 Presence live |
| AI-006 | P1 | Implement controlled agent orchestration | working with limitations | AI-001, AI-005, GOV-006 | D-14 (authority matrix), D-39 | V1-M1 Dependable operation |
| AI-007 | P0 | Build model and workflow evaluation tests | working with limitations | RES-002, CNT-002, AI-005 | D-10 (exemplar corpus), D-39 | V1-M4 Presence live |

### Programme OPS (6 tasks)

| ID | P | Title | Status | Dependencies | Owner decision | Milestone |
|---|---|---|---|---|---|---|
| OPS-001 | P0 | Complete security and access-control review | working with limitations | GOV-004 | D-04, D-40 | V1-M1 Dependable operation |
| OPS-002 | P0 | Implement robust queue, retry and notification operations | working with limitations | GOV-004, AI-006 | D-02 (= gate #14), D-19 | V1-M1 Dependable operation |
| OPS-003 | P1 | Define the daily and weekly operator runbooks | partially implemented | GOV-002, GOV-004 | D-19, D-23 | V1-M1 Dependable operation |
| OPS-004 | P1 | Implement privacy and data-retention controls | partially implemented | AI-003, GOV-007 | D-47, D-40 | V1-M1 Dependable operation |
| OPS-005 | P0 | Create disaster recovery and continuity procedures | working with limitations | GOV-004 | D-03, D-01 | V1-M1 Dependable operation |
| OPS-006 | P0 | Define incident response and emergency pause procedures | working with limitations | OPS-001, SOC-008 | D-53, D-14 | V1-M1 Dependable operation |

### Programme REL (5 tasks)

| ID | P | Title | Status | Dependencies | Owner decision | Milestone |
|---|---|---|---|---|---|---|
| REL-001 | P0 | Run end-to-end personal-brand acceptance scenarios | partially implemented | GOV-001, GOV-002, GOV-003, GOV-004, GOV-006, GOV-007, BRAND-001, BRAND-002, BRAND-003, BRAND-004, BRAND-005, BRAND-007, MON-001, MON-002, MON-003, RES-001, RES-002, RES-004, EDT-001, EDT-002, EDT-004, EDT-005, CNT-001, CNT-002, WEB-001, WEB-002, WEB-003, WEB-005, SOC-001, SOC-002, SOC-008, PR-001, AN-001, AI-001, AI-003, AI-004, AI-007, OPS-001, OPS-002, OPS-005, OPS-006 | D-55, D-19 | V1-M5 Acceptance and handover |
| REL-002 | P0 | Run a controlled pilot with real owner accounts | configuration-dependent | SOC-003, SOC-004, WEB-005 | D-26, D-27, D-33, D-35, D-55 (= gate #5/#13) | V1-M5 Acceptance and handover |
| REL-003 | P0 | Establish the final production acceptance gate | working with limitations | REL-001, REL-002, OPS-001, OPS-005 | D-55, D-02, D-01 | V1-M5 Acceptance and handover |
| REL-004 | P1 | Create post-launch support and maintenance schedule | partially implemented | REL-003 | D-19, D-51 | V1-M5 Acceptance and handover |
| REL-005 | P1 | Create owner onboarding and final handover pack | partially implemented | REL-003, OPS-003 | D-55, D-56 | V1-M5 Acceptance and handover |

### Programme FUT (2 tasks)

| ID | P | Title | Status | Dependencies | Owner decision | Milestone |
|---|---|---|---|---|---|---|
| FUT-001 | FUTURE | Business marketing and promotion workspaces | deferred | REL-003 | D-56 (ratify deferral) | Deferred |
| FUT-002 | FUTURE | Autonomous outreach and engagement automation | deferred | REL-003 | D-18, D-56 | Deferred |

## 5. Detailed record per task

### GOV-001 - Freeze the V1 product objective

- **Priority:** P0
- **Existing module:** Product governance (documents)
- **Relevant source files:** docs/OVERVIEW.md; docs/PERSONAL_BRAND_PLATFORM_PLAN.md; docs/requirements/FUNCTIONAL_REQUIREMENTS_TRACEABILITY.md; docs/IMPLEMENTATION_PLAN.md
- **Existing classes and functions:** none — documentary requirement, no code artifact
- **Routes / API endpoints:** n/a
- **Database tables and fields:** n/a
- **Background workers / scheduled operations:** n/a
- **Existing tests:** none (no test asserts product-purpose text)
- **Actual implementation status:** partially implemented
- **Evidence:** The repo carries a pre-personal-brand product description that is broader than the agreed V1 purpose (AS_BUILT_BASELINE §9 conflict C-1). No V1 charter exists in docs/product/ — the directory listing has no charter file.
- **Missing functionality:** No signed V1 personal-brand charter; module-to-purpose mapping table absent; business-marketing exclusion not recorded as a product statement.
- **Dependencies:** None
- **Required change:** Write docs/product/V1_PRODUCT_CHARTER.md from Part A of the master goal; map every existing module to personal-brand use / supporting infrastructure / deferred / removal candidate; add the deferral register for FUT-001/FUT-002.
- **Owner decision or credential:** D-56 (ratify charter + reconcile predecessor plans)
- **Acceptance test IDs:** AT-GOV-001-1 charter exists and is owner-ratified; AT-GOV-001-2 every module appears in the mapping table; AT-GOV-001-3 no business-marketing workflow present (grep census of new routes = 0)
- **Release milestone:** V1-M0 Baseline (this audit)

### GOV-002 - Inspect the actual repository and live installation

- **Priority:** P0
- **Existing module:** Whole repository + live installation
- **Relevant source files:** C:/LexBrief/** (28 top-level package modules, 158 test modules + conftest.py = 159 files); lexbrief/storage/migrations*.py; lexbrief/config.py; data/lexbrief.db
- **Existing classes and functions:** probe scripts used for the audit (read-only): sqlite mode=ro opens, `python -m lexbrief.hardening slo|posture|checklist`, Get-ScheduledTask
- **Routes / API endpoints:** admin panel loopback 127.0.0.1:8790; studio_bp 54 routes; studio_api_bp 98 routes; panel 66 routes (counted)
- **Database tables and fields:** 114 live tables; meta.schema_version = 17; PRAGMA user_version unused
- **Background workers / scheduled operations:** worker.py / workqueue.py / jobs.py inspected; 49 deferred + 1 queued model.extraction; 2 Windows scheduled tasks; 0 in-app schedule rows
- **Existing tests:** full suite re-run for the baseline: 3,557 collected / 3,556 passed / 1 allow-listed skip / 0 failed / exit 0 / 4,192.00 s — identical counts to the stored R11 gate (3,556 passed / 1 skip / 0 failed / 1,881.04 s); BASELINE_TEST_REPORT.md
- **Actual implementation status:** verified working
- **Evidence:** This audit is the deliverable. AS_BUILT_BASELINE.md 10 sections + BASELINE_TEST_REPORT.md 8 sections; DB md5 99a999761e391b05c953371b10d6a017 identical across every audit probe (proves the audit wrote nothing); the hash later moved to 49a4bc8e1828466478e2e0b75394f5c3 because the owner's own 'LexBrief Journalist' scheduled task fired at 22:51 IST mid-suite — row-level attribution in BASELINE_TEST_REPORT.md section 5; model_calls:0 and network_calls:0 recorded by the hardening commands; 0 non-ollama provider_calls ever, cost_inr 0.0.
- **Missing functionality:** On-screen desktop session against live data was not observed (32 offscreen PySide6 cases in tests/test_r10_desktop.py do pass, so widget/action behaviour is covered; rendered live-data proof and screenshots are not) — verification gap V-01. New harness risk R-28: tests/conftest.py deletes every LEXBRIEF_* var and config.py:193 then falls back to the live DEFAULT_DATA_ROOT, so isolation rests on the _settings(monkeypatch, tmp_path) convention (138 Settings.from_env() call sites) rather than on any assertion.
- **Dependencies:** GOV-001
- **Required change:** Close by ratification; in G1 re-verify the on-screen desktop surface with the app running and screenshots captured, and add the gate-critical live-root sentinel that closes R-28.
- **Owner decision or credential:** D-01 (commit strategy), D-06 (ratify fresh re-measurement)
- **Acceptance test IDs:** AT-GOV-002-1 timestamped baseline report saved; AT-GOV-002-2 DB hash unchanged across every audit probe, with any later drift attributed; AT-GOV-002-3 every status cites probe/test/code location or says unverified
- **Release milestone:** V1-M0 Baseline (this audit)

### GOV-003 - Create a requirement-to-code traceability matrix

- **Priority:** P0
- **Existing module:** Documentation / traceability
- **Relevant source files:** docs/personal_brand_v1/TASK_TRACEABILITY_MATRIX.csv; TASK_TRACEABILITY_MATRIX.md; docs/requirements/FUNCTIONAL_REQUIREMENTS_TRACEABILITY.md (existing FR-001..FR-075 space)
- **Existing classes and functions:** generator: .qoder/tmp/lexbrief_audit/gen_graph.py (register parser + dependency closure)
- **Routes / API endpoints:** n/a
- **Database tables and fields:** n/a
- **Background workers / scheduled operations:** n/a
- **Existing tests:** structural validation in GOAL_DEPENDENCY_GRAPH.md §2 (89 IDs, priority census, 0 dangling, 0 cycles)
- **Actual implementation status:** partially implemented
- **Evidence:** Matrix delivered by this audit for all 89 IDs. Existing FR-001..FR-075 traceability is a DIFFERENT ID space and remains the record of R0-R11 functional coverage; the V1 matrix cross-references it rather than replacing it (R-26).
- **Missing functionality:** Machine-checkable link from acceptance tests to task IDs does not exist yet — no test file references GOV/BRAND/... IDs. Only FR IDs are referenced by tests today.
- **Dependencies:** GOV-002
- **Required change:** Add a pytest that parses the register CSV and asserts every P0/P1 ID has a non-empty status and at least one AT- id; wire AT ids to test node names in each goal.
- **Owner decision or credential:** D-56
- **Acceptance test IDs:** AT-GOV-003-1 100% P0/P1 coverage in CSV; AT-GOV-003-2 no row claims verified without an evidence string; AT-GOV-003-3 automated coverage test passes
- **Release milestone:** V1-M0 Baseline (this audit)

### GOV-004 - Resolve R11 operational blockers before expansion

- **Priority:** P0
- **Existing module:** Operations / release readiness
- **Relevant source files:** lexbrief/hardening.py; lexbrief/workqueue.py; lexbrief/jobs.py; lexbrief/worker.py; lexbrief/backup.py; lexbrief/restore.py; lexbrief/offsite.py; lexbrief/maintenance.py
- **Existing classes and functions:** hardening slo/posture/checklist/signoff subcommands; JobStore.cancel; backup create/verify; restore drill
- **Routes / API endpoints:** admin_cli status; desktop job.cancel action
- **Database tables and fields:** jobs; queues; backups ledger; meta
- **Background workers / scheduled operations:** worker run_due loop; scheduler entries
- **Existing tests:** test_backup*, test_restore*, test_workqueue*, test_jobs*, test_hardening* (R11 gate-critical set = 73 files)
- **Actual implementation status:** working with limitations
- **Evidence:** Fresh SLO run 2026-12-19 reproduces R11 exactly: queue_backlog BREACHED, engineering_ready false, owner_signoff pending_owner. Oldest open job is now 189.74 h (was 165.60 h at R11) — the backlog is aging, not draining. Restore drill SLO reads met/at_risk against an owner-run drill.
- **Missing functionality:** Queue never dispositioned; no off-machine backup destination configured; controlled scheduled newsroom cycle not run on this installation.
- **Dependencies:** GOV-002
- **Required change:** Execute gate #14 disposition under owner instruction, run one controlled cycle, create+restore-proof a fresh backup, then re-measure SLO. Do not edit evidence files to clear warnings.
- **Owner decision or credential:** D-01, D-02 (= existing gate #14), D-03, D-05
- **Acceptance test IDs:** AT-GOV-004-1 zero unexplained stale jobs; AT-GOV-004-2 controlled scheduled run produces a report; AT-GOV-004-3 backup+restore proof artefacts; AT-GOV-004-4 SLO re-measured with named owners for remaining warnings
- **Release milestone:** V1-M1 Dependable operation

### GOV-005 - Create a V1 scope and change-control register

- **Priority:** P1
- **Existing module:** Product governance (documents)
- **Relevant source files:** docs/personal_brand_v1/ (this programme set); docs/IMPLEMENTATION_PLAN.md
- **Existing classes and functions:** n/a
- **Routes / API endpoints:** n/a
- **Database tables and fields:** n/a
- **Background workers / scheduled operations:** n/a
- **Existing tests:** none
- **Actual implementation status:** partially implemented
- **Evidence:** Priority definitions and deferrals exist in the register itself and in AS_BUILT_BASELINE §9/§10; FUT-001/FUT-002 are already recorded as out of scope. There is no change-control record structure (request, rationale, cost, security impact, date effect).
- **Missing functionality:** A scope/change register with an approval field per request; no mechanism today records 'owner approved this scope change'.
- **Dependencies:** GOV-001
- **Required change:** Add docs/personal_brand_v1/CHANGE_CONTROL.md seeded with the 6 deferred scope classes and the paid-service/channel/new-user-class approval rule.
- **Owner decision or credential:** D-56, D-16 (each new source is a scope change)
- **Acceptance test IDs:** AT-GOV-005-1 every V1 requirement carries a scope classification; AT-GOV-005-2 no business-marketing feature reachable from any route
- **Release milestone:** V1-M0 Baseline (this audit)

### GOV-006 - Define owner authority and approval boundaries

- **Priority:** P0
- **Existing module:** Agent permissions, approvals, emergency pause
- **Relevant source files:** lexbrief/agents.py; lexbrief/studio/publishing.py; lexbrief/distribute/controls.py; lexbrief/policy.py; lexbrief/studio/audit.py
- **Existing classes and functions:** AGENT_SPECS (9 agents); KNOWN_SCOPES (16); PROTECTED_SCOPES (5: approval.approve, agents.manage, budget.override, publishing.bypass_gate, security.secrets); controls.check/gate/pause/resume/set_automatic
- **Routes / API endpoints:** POST /studio/publishing/pause|resume; desktop pause action; /publishing/* API
- **Database tables and fields:** publish_controls (6 rows: '*' + 5 platforms); approvals; audit chain
- **Background workers / scheduled operations:** ship.py outbound path calls controls.check before any send
- **Existing tests:** test_publishing.py; test_studio_publishing.py; test_distribute_*; test_agents*
- **Actual implementation status:** working with limitations
- **Evidence:** Self-protection and pause are implemented and enforced at the single outbound decision point (ship.py:270 refusal='held'; instagram.py:716 settle(state='held')). BUT approval hash-binding exists only for campaign snapshots: content_versions has NO hash column, so an item edited outside a campaign cannot be detected as changed (R-18).
- **Missing functionality:** Action-authority matrix document; per-version hash binding for all content, not only campaign snapshots; enforced 'no agent approves its own high-risk output' test.
- **Dependencies:** GOV-001, GOV-002
- **Required change:** Publish the authority matrix; add a content hash column + migration and bind approvals to it; add regression tests that an edit after approval invalidates the gate.
- **Owner decision or credential:** D-14 (approve the action-authority matrix), D-24 (materiality rules)
- **Acceptance test IDs:** AT-GOV-006-1 every externally visible action has a documented authority level; AT-GOV-006-2 attempt-by-agent to self-approve is refused and audited; AT-GOV-006-3 pause blocks all 5 enabled routes in a live test; AT-GOV-006-4 approval invalidated by a post-approval text edit
- **Release milestone:** V1-M1 Dependable operation

### GOV-007 - Define personal data, privacy and consent boundaries

- **Priority:** P0
- **Existing module:** Privacy, secrets, data classification
- **Relevant source files:** lexbrief/studio/secrets.py (DPAPI vault); lexbrief/privatefile.py; lexbrief/newsletter.py; lexbrief/distribute/http.py (redact); lexbrief/ai/gateway.py; docs/RUNBOOK.md
- **Existing classes and functions:** set_secret/get_secret; newsletter.subscribe/mark_confirmation_sent/confirm_subscription/unsubscribe_by_token/delete_subscriber/is_opted_in; http.redact/mask_literals/redact_url
- **Routes / API endpoints:** /studio/secrets panel; /instagram*, /youtube* (credential presence only)
- **Database tables and fields:** newsletter_subscribers; newsletter_events; audit chain; credentials vault (file, not DB)
- **Background workers / scheduled operations:** none
- **Existing tests:** test_r7_newsletter_dns.py; test_secrets*; test_distribute_http* redaction cases
- **Actual implementation status:** partially implemented
- **Evidence:** Vault and consent state machine exist; newsletter.py docstring line 6 states plainly that NO email is sent because no mail provider is connected, so double opt-in cannot complete a delivery path — the feature is not live. No data-classification record exists on cloud requests (ai/gateway.py does not tag request payload class).
- **Missing functionality:** Data inventory + data-flow map; per-provider permitted-data policy; prompt minimisation check before transmission; privacy notice/unsubscribe/deletion operational runbook; incident-handling procedure.
- **Dependencies:** GOV-001, GOV-002
- **Required change:** Author the inventory, add a classification field recorded with each gateway request, and gate newsletter exposure off the real delivery proof.
- **Owner decision or credential:** D-40 (data classes allowed off-machine), D-47 (retention + notice wording), D-36 (newsletter enablement), D-04 (ACL)
- **Acceptance test IDs:** AT-GOV-007-1 inventory lists purpose/location/recipients/retention per data class; AT-GOV-007-2 a test proves credentials never appear in a prompt payload; AT-GOV-007-3 newsletter not presented as live until a delivered double-opt-in test; AT-GOV-007-4 no unauthorised agent can read subscriber rows
- **Release milestone:** V1-M1 Dependable operation

### BRAND-001 - Create the master personal brand profile

- **Priority:** P0
- **Existing module:** Brand Studio — profile
- **Relevant source files:** lexbrief/studio/brand.py; lexbrief/storage/migrations.py:1386
- **Existing classes and functions:** get_profile (brand.py:362); update_profile (:619); seed_brand (:451)
- **Routes / API endpoints:** GET /studio/brand (studio/web.py:339); studio/api brand endpoints
- **Database tables and fields:** brand_profiles (schema present, 0 rows)
- **Background workers / scheduled operations:** none
- **Existing tests:** test_studio_brand* (service-level, temp data roots)
- **Actual implementation status:** partially implemented
- **Evidence:** Service + table + route exist and are exercised in tests against temporary data roots, but the LIVE installation has brand_profiles = 0 rows (AS_BUILT_BASELINE §3.1). The register baseline claim 'Brand Studio already stores a brand profile' describes schema, not this machine.
- **Missing functionality:** Owner-confirmed profile content; fact-level status flags (owner-confirmed / source-verified / pending / prohibited); revision history with update date per fact.
- **Dependencies:** GOV-001
- **Required change:** Populate through the existing UI once facts arrive; add per-fact status + provenance columns and block public copy from any non-approved fact.
- **Owner decision or credential:** D-07 (existing gate #9 — confirm biography and brand facts)
- **Acceptance test IDs:** AT-BRAND-001-1 generated biography renders only approved fields; AT-BRAND-001-2 a pending fact cannot reach published copy (negative test); AT-BRAND-001-3 owner can edit facts without touching prompts; AT-BRAND-001-4 revision history records the change
- **Release milestone:** V1-M2 Identity live

### BRAND-002 - Define the V1 content pillars and their boundaries

- **Priority:** P0
- **Existing module:** Brand Studio — pillars and scoring
- **Relevant source files:** lexbrief/studio/brand.py; lexbrief/studio/scoring.py:26 (WEIGHTS), :44 (PILLAR_KEYWORDS)
- **Existing classes and functions:** pillar CRUD in studio/brand.py; deterministic topic scoring in studio/scoring.py
- **Routes / API endpoints:** GET /studio/brand; /studio/api/brand*
- **Database tables and fields:** brand_pillars (0 rows); topic_scores
- **Background workers / scheduled operations:** newsroom cycle scores topics per run
- **Existing tests:** test_studio_brand*; test_scoring*
- **Actual implementation status:** broken
- **Evidence:** Two independent faults measured on the live code: brand_pillars has 0 rows, and PILLAR_KEYWORDS defines only FOUR pillars — the fifth (interdisciplinary commentary) has no keywords, so cross-pillar items score lowest by construction. A brand-critical scoring bias, not an empty-table cosmetic issue.
- **Missing functionality:** 5 pillar records with included/excluded subjects, depth, audience and source standard; intersection definitions; relevance test before drafting; owner-editable priorities.
- **Dependencies:** BRAND-001
- **Required change:** Add the fifth pillar's keyword set and an explicit cross-pillar tag; wire an out-of-scope flag path that stops drafting rather than continuing; make weights editable through Brand Studio.
- **Owner decision or credential:** D-08 (confirm pillars, boundaries, priorities)
- **Acceptance test IDs:** AT-BRAND-002-1 every content item gets >=1 pillar + optional cross tags; AT-BRAND-002-2 an out-of-scope topic is FLAGGED not drafted; AT-BRAND-002-3 owner can reprioritise without a code change; AT-BRAND-002-4 interdisciplinary items score >= a single-pillar item on the same evidence
- **Release milestone:** V1-M2 Identity live

### BRAND-003 - Define audience segments and intended value

- **Priority:** P0
- **Existing module:** Brand Studio — audiences
- **Relevant source files:** lexbrief/studio/brand.py
- **Existing classes and functions:** audience CRUD; audience fields on brief/idea assembly
- **Routes / API endpoints:** GET /studio/brand
- **Database tables and fields:** audience_segments (0 rows); ideas; briefs
- **Background workers / scheduled operations:** none
- **Existing tests:** test_studio_brand* audience cases
- **Actual implementation status:** partially implemented
- **Evidence:** Table and CRUD exist; live rows = 0. There is no target-audience field enforcement on editorial ideas/briefs and no coverage/over-concentration view in any calendar screen.
- **Missing functionality:** 5 owner-ranked segments with questions/level/formats/value proposition; a primary-audience field on every idea and brief; coverage visualisation.
- **Dependencies:** BRAND-001, BRAND-002
- **Required change:** Add the audience FK/field to ideas+briefs with migration, require it at brief creation, and render coverage in the editorial calendar.
- **Owner decision or credential:** D-09 (confirm which audiences matter most)
- **Acceptance test IDs:** AT-BRAND-003-1 every planned item has exactly one primary audience; AT-BRAND-003-2 calendar shows coverage and over-concentration; AT-BRAND-003-3 definitions editable by owner; AT-BRAND-003-4 priorities changed only from real response data
- **Release milestone:** V1-M2 Identity live

### BRAND-004 - Write the voice and tone guide

- **Priority:** P0
- **Existing module:** Brand Studio — voice rules and rubric
- **Relevant source files:** lexbrief/studio/brand.py; lexbrief/qc.py; lexbrief/studio/scoring.py
- **Existing classes and functions:** voice-rule CRUD in studio/brand.py; qc scoring hooks
- **Routes / API endpoints:** GET /studio/brand; /studio/api/brand*
- **Database tables and fields:** voice_rules (schema present); brand_templates (0 rows)
- **Background workers / scheduled operations:** newsroom draft stage consumes voice rules
- **Existing tests:** test_studio_brand*; test_qc*
- **Actual implementation status:** partially implemented
- **Evidence:** Voice rules are a real feature in the service layer and feed briefs/scripts/captions, but there are no owner-approved rules on this installation and NO versioned voice rubric that scores a draft against them — the acceptance criterion 'generated drafts are scored against a versioned voice rubric' is not met by any existing code.
- **Missing functionality:** Per-content-type tone definitions; prohibited-habit list (fabricated certainty, exaggeration, motivational filler, fake anecdotes, engagement bait); citation/caveat rules; approved positive and negative examples; rubric versioning.
- **Dependencies:** BRAND-001
- **Required change:** Build the rubric as deterministic checks + selective model scoring; version it; refuse silent prompt-side voice changes by comparing the prompt constant to the stored rubric version.
- **Owner decision or credential:** D-10 (approve voice guide + sample corpus)
- **Acceptance test IDs:** AT-BRAND-004-1 a draft receives a rubric score with a version id; AT-BRAND-004-2 owner can view the draft side-by-side with the guide; AT-BRAND-004-3 a prompt edit that changes voice rules is detected; AT-BRAND-004-4 prohibited habits produce named findings
- **Release milestone:** V1-M2 Identity live

### BRAND-005 - Create the personal brand evidence register

- **Priority:** P0
- **Existing module:** NEW — personal evidence register (no existing home)
- **Relevant source files:** no module exists; nearest: lexbrief/evidence/*, lexbrief/legal.py, lexbrief/storage/migrations.py
- **Existing classes and functions:** none for biographical facts
- **Routes / API endpoints:** none
- **Database tables and fields:** NO table. verification_reports (5 rows) is article-claim-shaped; evidence_claims state machine is unverified/partially_verified/verified/conflicting/outdated/requires_human_review; media_assets has licence fields, not credential fields
- **Background workers / scheduled operations:** none
- **Existing tests:** none
- **Actual implementation status:** not implemented
- **Evidence:** R-09: the audit searched for biography/credential evidence handling and found none. Consequence: BRAND-005's AC 'a correction can identify every profile and content item using the fact' is unimplementable today, and WEB-003 / CNT-005 / PR-004 all depend on it.
- **Missing functionality:** Whole subsystem: entity for qualification/role/project/publication/award records with evidence source, date, visibility, approved wording, expiry/recheck date, status, and a usage index linking fact -> profile -> content items.
- **Dependencies:** BRAND-001
- **Required change:** New table + service + Studio view + usage index; require status in {verified, owner-confirmed} before any public copy may use a fact; log every use.
- **Owner decision or credential:** D-11 (supply evidence documents/links per claim)
- **Acceptance test IDs:** AT-BRAND-005-1 no public profile fact lacks an approved status; AT-BRAND-005-2 expired/disputed facts are excluded from new drafts automatically; AT-BRAND-005-3 a correction query returns every profile and content item using the fact; AT-BRAND-005-4 each use is logged
- **Release milestone:** V1-M2 Identity live

### BRAND-006 - Define naming, brand architecture and visual identity

- **Priority:** P1
- **Existing module:** Brand identity assets + templates
- **Relevant source files:** lexbrief/creative/templates.py; lexbrief/studio/brand.py; lexbrief/website.py; lexbrief/media/assets.py
- **Existing classes and functions:** Template/Card definitions; provenance fields on assets; site manifest
- **Routes / API endpoints:** GET /studio/media; /studio/media/select; /studio/media/licence
- **Database tables and fields:** brand_templates (0 rows); media_assets (role/kind/licence/attribution/rights_reviewed columns)
- **Background workers / scheduled operations:** creative render pipeline
- **Existing tests:** test_creative_studio.py; test_creative_library.py; test_studio_media.py
- **Actual implementation status:** configuration-dependent
- **Evidence:** The asset/template plumbing exists (roles, licence, watermark-adjacent fields, selected flag) but no approved identity exists: no logo/colour/photograph decisions, and the public-vs-internal naming question (LexBrief internal vs 'Mohith's Brief' editorial label vs the owner's personal name) is unresolved in any document.
- **Missing functionality:** Approved name/label decision; brand asset pack; usage rules for logo/colour/typography/avatar/banner/thumbnail; the 'must not imply a firm or business that does not exist' check.
- **Dependencies:** BRAND-001
- **Required change:** Create the asset pack from owner-provided source files, bind channel templates to it, add an institutional-claim guard to the sensitive-topic policy.
- **Owner decision or credential:** D-12 (identity + assets), D-48 (persona wording boundary)
- **Acceptance test IDs:** AT-BRAND-006-1 asset pack + usage guide exist; AT-BRAND-006-2 every channel template renders the approved identity; AT-BRAND-006-3 no misleading institutional branding passes review
- **Release milestone:** V1-M2 Identity live

### BRAND-007 - Define editorial boundaries and sensitive-topic policy

- **Priority:** P0
- **Existing module:** Editorial boundaries / sensitive-topic policy
- **Relevant source files:** lexbrief/policy.py; lexbrief/qc.py; lexbrief/studio/workflow.py
- **Existing classes and functions:** policy read/version helpers; qc risk hooks
- **Routes / API endpoints:** GET /studio/settings; /studio/brand
- **Database tables and fields:** policy rows (schema present, unpopulated for brand boundaries)
- **Background workers / scheduled operations:** newsroom stage gating
- **Existing tests:** test_policy*; test_qc*
- **Actual implementation status:** partially implemented
- **Evidence:** A policy module and an approval-gated workflow exist, and the emergency pause is genuinely enforced — but there is no owner-approved topic/risk classification: no allowed vs excluded category list, no enhanced-review trigger set, and no do-not-publish topic/phrase list. Drafts therefore receive no risk classification today.
- **Missing functionality:** Category allow/exclude sets; enhanced-review triggers for legal claims, financial topics, allegations, current affairs, claims about identifiable persons; owner-review triggers; prohibited practices list; versioned + audited policy changes.
- **Dependencies:** BRAND-001, BRAND-004
- **Required change:** Model the boundary set as versioned policy rows with an audit entry per change; classify every draft; hard-block high-risk drafts from bypassing enhanced review.
- **Owner decision or credential:** D-13 (approve boundaries + do-not-publish list), D-18 (platform red line)
- **Acceptance test IDs:** AT-BRAND-007-1 every draft carries a topic/risk classification; AT-BRAND-007-2 a high-risk draft cannot bypass enhanced review (negative test); AT-BRAND-007-3 policy changes are versioned and audited
- **Release milestone:** V1-M2 Identity live

### MON-001 - Build a source coverage map for the five pillars

- **Priority:** P0
- **Existing module:** Source registry + ingestion
- **Relevant source files:** lexbrief/source_registry.py:166 (CATALOG, 18 entries); lexbrief/scraper/registry.py:29 (_MODULES, 13 legacy entries); lexbrief/ingest.py
- **Existing classes and functions:** CATALOG definition; source_registry sync/list/report/coverage; sync_registry (additive, never resets owner rights unless --overwrite)
- **Routes / API endpoints:** NONE — CLI only: `python -m lexbrief.source_registry {sync|list|report|coverage}`. No Flask route, no desktop destination reads it.
- **Database tables and fields:** sources; articles; ingestion run rows
- **Background workers / scheduled operations:** newsroom cycle ingest stage
- **Existing tests:** test_source_registry*; test_scraper*; test_ingest*
- **Actual implementation status:** working with limitations
- **Evidence:** Two competing source lists exist in one product (18 vs 13) — R-22 documentation conflict plus a real duplicate implementation — and the registry is unreachable from any UI. 13 of 18 sources are rights_status='unreviewed'; 5 legal sources are manual_only and blocked from fetching (gate #12).
- **Missing functionality:** One authoritative registry; UI/desktop exposure; pillar coverage view for finance, technology and automotive; owner rights review completed.
- **Dependencies:** GOV-002, BRAND-002
- **Required change:** Consolidate the two lists behind source_registry, expose it in Studio, add pillar/coverage counters, then enrol owner-approved sources only.
- **Owner decision or credential:** D-15 (existing gate #12 — rights review), D-16 (approve each addition)
- **Acceptance test IDs:** AT-MON-001-1 a single registry drives ingestion; AT-MON-001-2 unreviewed sources cannot fetch; AT-MON-001-3 inventory visible and editable in Studio; AT-MON-001-4 coverage report shows all five pillars
- **Release milestone:** V1-M2 Identity live

### MON-002 - Create personal-brand monitoring topics and watchlists

- **Priority:** P0
- **Existing module:** Trend and development discovery
- **Relevant source files:** lexbrief/scraper/*; lexbrief/newsroom/*; lexbrief/watchlists.py; lexbrief/studio/scoring.py
- **Existing classes and functions:** feed fetch + scoring; watchlist matching (legal instruments only)
- **Routes / API endpoints:** GET /studio/newsroom; /studio/api/newsroom*
- **Database tables and fields:** articles; topic_scores; watchlist rows
- **Background workers / scheduled operations:** scheduled newsroom cycle (2 Windows tasks; 0 in-app schedules)
- **Existing tests:** test_newsroom*; test_watchlists*; test_scoring*
- **Actual implementation status:** working with limitations
- **Evidence:** Discovery works for the law corpus (that is where the 3 published/68 drafting items came from) but is law-weighted by construction: watchlists match legal instruments only, and 4 of 5 pillars have no keyword set (BRAND-002). No trend signal exists for finance, technology or automotive.
- **Missing functionality:** Per-pillar discovery queries and sources; a legitimate 'is this worth commenting on' relevance test; dedupe across sources.
- **Dependencies:** MON-001, BRAND-002
- **Required change:** Extend keyword/interest model to 5 pillars, add owner-approved discovery sources per pillar, add a deterministic relevance gate before an item becomes an opportunity.
- **Owner decision or credential:** D-08, D-15, D-16, D-20
- **Acceptance test IDs:** AT-MON-002-1 each pillar produces candidates from live sources; AT-MON-002-2 duplicates collapse deterministically; AT-MON-002-3 an opportunity carries its source and retrieval timestamp
- **Release milestone:** V1-M2 Identity live

### MON-003 - Implement source freshness and outage monitoring

- **Priority:** P0
- **Existing module:** Competitor / peer and topic landscape monitoring
- **Relevant source files:** lexbrief/source_registry.py; lexbrief/scraper/*
- **Existing classes and functions:** catalog-driven fetch
- **Routes / API endpoints:** none for this purpose
- **Database tables and fields:** sources; articles
- **Background workers / scheduled operations:** newsroom cycle
- **Existing tests:** test_scraper*
- **Actual implementation status:** configuration-dependent
- **Evidence:** Mechanically capable of adding more feeds, but nothing is configured for peer/landscape monitoring and every additional source is a rights decision (gate #12). Register wording requires no scraping or automated engagement workaround (D-18).
- **Missing functionality:** Owner-approved monitored-account/publication list; explicit public-data-only boundary; no login-wall or unofficial-automation path.
- **Dependencies:** MON-001
- **Required change:** Add sources only after D-16 approvals; implement a rights gate check before any fetch of a new domain.
- **Owner decision or credential:** D-16, D-18
- **Acceptance test IDs:** AT-MON-003-1 every monitored source is rights-approved; AT-MON-003-2 no authenticated-session scraping exists
- **Release milestone:** V1-M3 Editorial engine live

### MON-004 - Implement relevance scoring for potential content topics

- **Priority:** P1
- **Existing module:** Mention / identity monitoring (absent)
- **Relevant source files:** lexbrief/watchlists.py; lexbrief/incidents.py
- **Existing classes and functions:** watchlist matching against legal instruments only — no owner-identity matcher
- **Routes / API endpoints:** GET /studio/newsroom
- **Database tables and fields:** watchlists; NO owner-identity table
- **Background workers / scheduled operations:** newsroom cycle
- **Existing tests:** test_watchlists*
- **Actual implementation status:** not implemented
- **Evidence:** R-11 (personal PR effectively unimplemented): no code compares handles, name variants, or mentions of the owner. PR-001's 'monitor mentions of the owner' has no input set and no matcher.
- **Missing functionality:** Identity set (name variants, handles, domain, projects); mention matcher; noise controls for common-name collisions.
- **Dependencies:** MON-002, BRAND-007
- **Required change:** Extend watchlists into an identity watchlist with owner-supplied variants and exclusions; route hits into the PR queue.
- **Owner decision or credential:** D-17 (supply identity set)
- **Acceptance test IDs:** AT-MON-004-1 a synthetic mention of each variant is detected; AT-MON-004-2 excluded terms suppress known noise; AT-MON-004-3 hits persist with source and timestamp
- **Release milestone:** V1-M4 Presence live

### MON-005 - Create a daily/weekly personal-brand intelligence digest

- **Priority:** P1
- **Existing module:** Digest / briefing generation
- **Relevant source files:** lexbrief/studio/scoring.py; lexbrief/newsroom/*; lexbrief/eic.py; lexbrief/studio/reports*
- **Existing classes and functions:** topic scoring + brief assembly; report KINDS=('daily','weekly','window')
- **Routes / API endpoints:** GET /studio/newsroom; scripts/report CLIs
- **Database tables and fields:** topic_scores; briefs; reports
- **Background workers / scheduled operations:** newsroom cycle; 49 deferred jobs show the RAM/inference headroom gate is the binding constraint
- **Existing tests:** test_newsroom*; test_reports*; test_eic*
- **Actual implementation status:** working with limitations
- **Evidence:** A daily digest is producible for the law corpus, but throughput measured in this audit is 539-612 s per pipeline run with one model call at a time on an 8 GB host, and jobs park when free RAM < LEXBRIEF_MIN_FREE_RAM_MB. R-21: V1 must assume a few items per day, not continuous operation.
- **Missing functionality:** Multi-pillar digest; ranking quality check; explicit degraded-mode behaviour when the queue is behind.
- **Dependencies:** MON-002, MON-003, MON-004
- **Required change:** Build the digest over the 5-pillar scoring once BRAND-002 is fixed; add a backlog-aware degradation notice instead of silently producing a thin digest.
- **Owner decision or credential:** D-19 (cadence), D-02 (clear the queue first)
- **Acceptance test IDs:** AT-MON-005-1 a controlled daily digest run completes and is reported; AT-MON-005-2 backlog state is visible in the output; AT-MON-005-3 no silent truncation
- **Release milestone:** V1-M3 Editorial engine live

### MON-006 - Create a content opportunity backlog

- **Priority:** P1
- **Existing module:** External signal ingestion discipline / anti-manipulation
- **Relevant source files:** lexbrief/scraper/*; lexbrief/passages.py; lexbrief/retrieval.py
- **Existing classes and functions:** fetch + parse + passage indexing
- **Routes / API endpoints:** n/a
- **Database tables and fields:** articles; passages
- **Background workers / scheduled operations:** newsroom cycle
- **Existing tests:** test_scraper*; test_retrieval*; test_passages*
- **Actual implementation status:** partially implemented
- **Evidence:** Ingestion is treated as untrusted text downstream (retrieval/passage pipeline, prompt-injection surface exists but no explicit injected-instruction filter was found; no engagement-farming or automated-interaction code exists anywhere — which is the correct state).
- **Missing functionality:** Documented manipulation guardrails: source-credibility signal, injected-instruction stripping for external text, explicit prohibition on acting on instructions found in fetched content.
- **Dependencies:** MON-004
- **Required change:** Add an untrusted-content boundary in the prompt assembly path and a credibility field on sources; assert no interaction automation ever appears.
- **Owner decision or credential:** D-18, D-20
- **Acceptance test IDs:** AT-MON-006-1 an instruction embedded in fetched content cannot change a tool permission or system rule (negative test); AT-MON-006-2 grep census proves no likes/follows/DM automation exists
- **Release milestone:** V1-M3 Editorial engine live

### RES-001 - Audit and improve research retrieval

- **Priority:** P0
- **Existing module:** Research retrieval and corpus ingestion
- **Relevant source files:** lexbrief/processing/pipeline.py; lexbrief/processing/events.py; lexbrief/storage/repo.py; lexbrief/retrieval.py; lexbrief/ingest.py; lexbrief/passages.py; lexbrief/studio/knowledge.py; lexbrief/storage/migrations.py:2458 (V11 block), :1889 (knowledge_fts)
- **Existing classes and functions:** build_record (:50), process_new (:109), find_existing (repo.py:109), event_score (events.py:111), cluster_new_articles (:174); retrieval.py rebuild_fts (:112), sync_fts (:144), build_context (:409), validate_claims (:702); ingest.ingest_url (:375); knowledge.py:955 bm25
- **Routes / API endpoints:** ingest: orchestrator main, `pipeline.cmd process-new`, scheduled journalist task. Retrieval: `python -m lexbrief.retrieval` CLI and experts.py:2001 only — **no Studio route calls build_context**. Knowledge search IS wired: /studio/api/knowledge/search (api.py:2288), /studio/knowledge (web.py:1768)
- **Database tables and fields:** articles (4,089 rows); events (3,656); event_sources; briefs (77) — populated. documents / document_versions / passages / fetch_state / retrieval_traces — all 0 rows. **passage_fts virtual table does not exist in the live database**
- **Background workers / scheduled operations:** ingestion runs on the scheduled journalist task; no retrieval/passage build job exists
- **Existing tests:** test_r3_ingest (13), test_r3_retrieval (11), test_r3_passages (6), test_r3_retrieval_eval (3), test_studio_knowledge (7), test_processing_* (25 total)
- **Actual implementation status:** working with limitations
- **Evidence:** Two corpora with two very different states: the legacy newsroom corpus is genuinely populated (4,089 articles) and dedupes on url OR content_hash, while the R3 retrieval corpus is empty on this machine (0 documents, 0 passages, 0 retrieval_traces) and its FTS5 index has never been built — build_context is only reachable through the experts path, which is itself eval-only. RAG quality therefore cannot be claimed on the live installation.
- **Missing functionality:** A wired ingestion-to-passage path for the research corpus; a scheduled/triggered FTS build; embedding production (no writer found — explicitly unverified); an owner-reachable research view over retrieval results.
- **Dependencies:** GOV-003, MON-001
- **Required change:** Wire passages+FTS into a real command and a Studio route, run it against the live corpus, and record trace rows so retrieval quality becomes observable.
- **Owner decision or credential:** D-15 (rights for material kept), D-21
- **Acceptance test IDs:** AT-RES-001-1 a live retrieval run returns ranked passages from this installation with a persisted trace; AT-RES-001-2 relevant passage retrieval is demonstrated on 3 sample queries; AT-RES-001-3 the whole database is never sent to a model; AT-RES-001-4 citations survive from passage to draft
- **Release milestone:** V1-M3 Editorial engine live

### RES-002 - Improve claim-level evidence and citation validation

- **Priority:** P0
- **Existing module:** Evidence ledger and claim verification
- **Relevant source files:** lexbrief/evidence/ledger.py; lexbrief/evidence/identifiers.py; lexbrief/evidence/report.py; lexbrief/studio/newsroom.py; lexbrief/studio/claims_auto.py; lexbrief/publishing.py; lexbrief/storage/migrations.py:113-199 (MIGRATION_V5_SQL)
- **Existing classes and functions:** EvidenceLedger (:332), verify_quote (:123), match_sources (:168), derive_status (:217), claim_id_for (:316), backfill_claims_from_context (:957), ledger_totals (:1131); report.build_report (:75), report_for_brief (:449), latest_report (:467); newsroom._stage_verify (:1204), _stage_quality_check (:1598); claims_auto.ensure_brief_claims (:37)
- **Routes / API endpoints:** WIRED: scripts/evidence.py verbs backfill/verify/status/report; /studio/evidence (panel.py:1469); /cms/<brief_id>/report.md (panel.py:677); desktop ledger totals (controllers.py:1958-1996); approval gate publishing._verification_gate (:212)
- **Database tables and fields:** dossiers (0); citations (202 — verified 27, partial 169, not_found 6); evidence_claims (1,213); evidence_links (1,366); verification_reports (5)
- **Background workers / scheduled operations:** newsroom stages run inside the scheduled cycle
- **Existing tests:** test_evidence_ledger (40), test_evidence_identifiers (35), test_evidence_report (31), test_evidence_cli (21), test_evidence_text (15), test_evidence_gate (13)
- **Actual implementation status:** working with limitations
- **Evidence:** This is one of the strongest subsystems found: it is implemented, wired, tested and actually populated. The material limitation is quality of coverage, not existence — only 27 of 202 citations reach verified while 169 remain partial, and identifiers.py catches fabricated legal identifiers but nothing validates statutory currency (see RES-004).
- **Missing functionality:** Claim-level evidence for the four non-legal pillars; a quote-anchoring check that a citation actually supports the claim it is attached to; closure path for 'conflicting'/'outdated' states.
- **Dependencies:** RES-001, BRAND-007
- **Required change:** Tighten derive_status so partial cannot satisfy a publish gate; add per-pillar evidence standards from D-21; surface partial claims in the approval screen.
- **Owner decision or credential:** D-21, D-22
- **Acceptance test IDs:** AT-RES-002-1 a claim with no supporting passage cannot pass the gate (negative test); AT-RES-002-2 quote verification fails when the text is absent from the source; AT-RES-002-3 citation status is visible on the approval record; AT-RES-002-4 no fabricated identifier passes
- **Release milestone:** V1-M3 Editorial engine live

### RES-003 - Build a reusable research dossier workflow

- **Priority:** P1
- **Existing module:** Research dossier workflow
- **Relevant source files:** lexbrief/studio/dossier.py; lexbrief/studio/research.py; lexbrief/storage/migrations.py:113 (dossiers), :1497 (research_sources), :1519 (discovered_topics)
- **Existing classes and functions:** build_dossier (:167), update_dossier (:292); research.seed_sources (:220), record_discovered (:416), decide_topic (:666), collect_from_source (:775)
- **Routes / API endpoints:** WIRED: /studio/research* (web.py:631-839), /research/* API (api.py:437-577), dossier route web.py:797
- **Database tables and fields:** dossiers (0 rows); research_sources (0); discovered_topics (0)
- **Background workers / scheduled operations:** RSS collect runs inside the newsroom cycle when sources exist
- **Existing tests:** test_studio_research (14), test_studio_editorial (25) dossier cases
- **Actual implementation status:** configuration-dependent
- **Evidence:** The dossier workflow is fully built and reachable from Studio, but empty: no research sources are seeded on this installation, so no dossier has ever been assembled from live material. It cannot deliver RES-003's 'reusable research workflow' until D-15/D-16 populate sources.
- **Missing functionality:** Owner-approved sources per pillar, a reusable dossier template per pillar, and a path from dossier to brief that preserves evidence references.
- **Dependencies:** RES-001, RES-002
- **Required change:** Seed sources after D-15; add a dossier template bound to pillar + audience; link dossier evidence into the brief record.
- **Owner decision or credential:** D-15, D-16, D-21
- **Acceptance test IDs:** AT-RES-003-1 one real dossier is built from live sources and reused for two different content formats; AT-RES-003-2 evidence refs persist into the brief; AT-RES-003-3 a dossier shows its gaps
- **Release milestone:** V1-M3 Editorial engine live

### RES-004 - Implement specialist legal/regulatory research checks

- **Priority:** P0
- **Existing module:** Specialist legal / regulatory research checks
- **Relevant source files:** lexbrief/legal.py; lexbrief/legal_brief.py; lexbrief/watchlists.py; lexbrief/storage/migrations_v12.py:53-297; lexbrief/source_registry.py:169-193
- **Existing classes and functions:** register_instrument (:509), record_date (:654), record_lifecycle_event (:804), save_instrument_version (:1126), compute_section_diffs (:1277), extract_judgment (:1427), record_treatment (:1681), assess_precedential_significance (:1767), process_legal_instrument (:1864); build_legal_brief (:813), validate_legal_brief_fields (:786), set_brief_review (:941); watchlists.create_watchlist (:140), match_watchlists (:359), emit_alerts_for_instrument (:453), acknowledge_alert (:607)
- **Routes / API endpoints:** NOT WIRED for production: process_legal_instrument / record_treatment / create_watchlist are called only from `python -m lexbrief.legal_eval` and tests. Desktop only **displays** instruments (controllers.py:1882) and acknowledges alerts (:1180, :1896, :2935). Source registry is CLI-only (`python -m lexbrief.source_registry`, main :904)
- **Database tables and fields:** legal_instruments (0), legal_dates (0), legal_instrument_versions (0), legal_provisions (0), section_diffs (0), judgment_extractions (0), precedent_treatments (0), watchlists (0), legal_alerts (0), legal_lifecycle_events (0), legal_briefs (0) — every one empty on the live database
- **Background workers / scheduled operations:** none; no ingest job for instruments; 5 legal sources are seeded rights_status='manual_only'
- **Existing tests:** test_r4_legal (10), test_r4_legal_brief (6), test_r4_legal_eval (3), test_r4_watchlists (9)
- **Actual implementation status:** partially implemented
- **Evidence:** R-17 (integrity-critical), now confirmed twice: the legal intelligence layer is impressively complete in code but (a) nothing invokes it outside the eval harness, and (b) **the evidence/QC path never reads legal_instruments / legal_provisions / precedent_treatments**, so a draft citing a superseded provision or an over-ruled judgment cannot be caught by the existing gates. All tables hold 0 rows.
- **Missing functionality:** Production wiring (route or CLI verb + ingest path for manual-only sources), the checker that joins claims to stored authority and precedent treatment, and the seed data itself.
- **Dependencies:** RES-002, RES-003
- **Required change:** Expose instrument registration and treatment recording to the owner (the 5 manual_only sources make this unavoidable), then add a citation-vs-authority check inside the verify stage that fails a draft on superseded or unverified statutory references.
- **Owner decision or credential:** D-15 (manual extraction for the 5 legal sources), D-21 (citation standard)
- **Acceptance test IDs:** AT-RES-004-1 a claim citing a superseded provision is flagged by the gate; AT-RES-004-2 an unrecorded statute reference cannot pass as verified; AT-RES-004-3 precedent treatment appears on the draft; AT-RES-004-4 the owner can register an instrument without the CLI
- **Release milestone:** V1-M3 Editorial engine live

### RES-005 - Create a cross-domain analysis and originality step

- **Priority:** P1
- **Existing module:** Cross-domain analysis and originality step
- **Relevant source files:** lexbrief/experts.py; lexbrief/eic.py; lexbrief/qc.py; lexbrief/studio/scoring.py; lexbrief/analytics/learning.py
- **Existing classes and functions:** experts expert-analysis path (the only caller of retrieval.build_context, :2001); eic.synthesize_brief (:249) writing editorial_briefs with evidence_refs_json/input_digest/prompt_version='eic-v1'; generate_adaptations (:553); qc.gate_editorial (:561)
- **Routes / API endpoints:** NOT WIRED — called only from expert_eval.py and tests (test_r5_eic, test_r5_experts)
- **Database tables and fields:** editorial_briefs (0 rows); editorial_adaptations (0); experts (0)
- **Background workers / scheduled operations:** none
- **Existing tests:** test_r5_experts (8), test_r5_expert_eval (3), test_r5_eic (6)
- **Actual implementation status:** partially implemented
- **Evidence:** The interdisciplinary pillar (pillar 5) is exactly what RES-005 serves, and the capability exists as an eval-only pipeline: cross-expert analysis, brief synthesis and adaptation generation are all implemented and tested but never invoked by a route, CLI verb or worker. Originality is not part of it: qc.py computes a single intra-draft repetition score (:1004-1014) and run_qc itself has no production caller.
- **Missing functionality:** A wired cross-domain step; an originality/overlap check against the owner's own back-catalogue and against source text; a stated viewpoint rather than restated reporting.
- **Dependencies:** RES-003, EDT-002
- **Required change:** Expose the expert/EIC path behind a Studio action with cost estimation, and add real similarity checks (R-19).
- **Owner decision or credential:** D-21, D-22, D-37 (cloud needed for the heavier synthesis)
- **Acceptance test IDs:** AT-RES-005-1 an interdisciplinary item names the two pillars and the connection it argues; AT-RES-005-2 overlap against the owner's published corpus is reported; AT-RES-005-3 the step costs a recorded amount and respects the budget gate
- **Release milestone:** V1-M3 Editorial engine live

### RES-006 - Create a source rights, attribution and retention register

- **Priority:** P1
- **Existing module:** Source rights, attribution and retention register
- **Relevant source files:** lexbrief/source_registry.py; lexbrief/studio/research.py; lexbrief/processing/text.py; lexbrief/evidence/report.py; lexbrief/storage/migrations.py:2459
- **Existing classes and functions:** sync_registry (:611), set_rights (:706), coverage_report (:858), CLI main (:904)
- **Routes / API endpoints:** CLI only: `python -m lexbrief.source_registry {sync|list|report|coverage}`
- **Database tables and fields:** source_registry (0 rows on live DB — never synced on this installation); articles carry source attribution; NO retention/expiry column set found
- **Background workers / scheduled operations:** none; rights state is never scheduled for re-review
- **Existing tests:** test_r3_source_registry (8)
- **Actual implementation status:** partially implemented
- **Evidence:** Rights status exists as a field with real values in the catalogue (13 unreviewed, 5 manual_only) but the live registry table is empty and there is no UI. Attribution survives into reports; **retention does not exist at all** (R-15: no retention rules, no sweep), so RES-006's third requirement is unimplemented.
- **Missing functionality:** Registry sync into the live DB, owner-facing review screen, attribution/licence record per article, retention period per source class, recheck dates.
- **Dependencies:** MON-001
- **Required change:** Sync and expose the registry, add licence/retention columns with a scheduled recheck, and gate ingestion of unreviewed domains.
- **Owner decision or credential:** D-15 (= gate #12), D-47 (retention rules)
- **Acceptance test IDs:** AT-RES-006-1 an unreviewed source cannot be ingested; AT-RES-006-2 every retained item carries licence and attribution; AT-RES-006-3 a retention rule deletes on schedule and audits it
- **Release milestone:** V1-M3 Editorial engine live

### EDT-001 - Create the editorial calendar and cadence rules

- **Priority:** P0
- **Existing module:** Editorial calendar and cadence
- **Relevant source files:** lexbrief/studio/schedules.py; lexbrief/storage/migrations.py:331 (jobs); lexbrief/worker.py; lexbrief/analytics/goals*
- **Existing classes and functions:** SCHEDULE_JOB_KIND='newsroom.schedule' (:60), TASKS=('discovery','research','production') (:62), create_schedule (:261), next_occurrence (:150), missed_occurrences (:161), _run_one (:449), run_schedule_job (:629), run_due_schedules (:649)
- **Routes / API endpoints:** WIRED: /studio/api/schedules* (api.py:2368-2435), /studio/schedules* (web.py:1869-1929), worker handler (:277)
- **Database tables and fields:** jobs (66 rows; **0 newsroom.schedule**), editorial_series (0), goals (table present; unpopulated)
- **Background workers / scheduled operations:** worker.py DEFAULT_KINDS = publish.dispatch + newsroom.schedule only (worker.py:58-61) — model.* jobs need explicit --kinds, which is why the backlog sits
- **Existing tests:** test_studio_schedules (7), test_r2_worker_and_leases (18)
- **Actual implementation status:** partially implemented
- **Evidence:** A real schedule engine exists and is wired to the worker, but it holds nothing: 0 schedule jobs on the live database, and cadence is expressible only as daily — the register asks for weekly/biweekly editorial rhythm. No coverage-target view exists; source coverage is only a CLI report.
- **Missing functionality:** Multi-cadence support, pillar coverage targets, audience coverage, backlog-aware planning, and an actual owner-approved calendar.
- **Dependencies:** MON-006
- **Required change:** Extend cadence values, add a coverage/plan surface over the existing tables, and populate targets after D-23.
- **Owner decision or credential:** D-23, D-19, D-08, D-09
- **Acceptance test IDs:** AT-EDT-001-1 a weekly plan exists and produces items; AT-EDT-001-2 coverage per pillar and audience is visible; AT-EDT-001-3 missed occurrences surface rather than vanish
- **Release milestone:** V1-M3 Editorial engine live

### EDT-002 - Create content briefs before drafting

- **Priority:** P0
- **Existing module:** Content briefs before drafting
- **Relevant source files:** lexbrief/ai/generator.py; lexbrief/ai/prompts.py; lexbrief/eic.py; lexbrief/content/sync.py; lexbrief/storage/schema.py:164; lexbrief/storage/migrations_v13.py:136
- **Existing classes and functions:** generate_event_brief (:372), generate_pending (:620), _house_voice (:297), brief_system (prompts.py:195), BRIEF_PROMPT_VERSION 'brief-v3' (prompts.py:25); eic.synthesize_brief (:249, INSERT editorial_briefs :437); ContentStore.link_brief; backfill_from_briefs (:105)
- **Routes / API endpoints:** WIRED: `pipeline.cmd briefs` (pipeline_cli.py:357), list-briefs/review-brief/export verbs, newsroom draft stage (:1404). The higher-quality editorial_briefs path is eval-only
- **Database tables and fields:** briefs (77: ok 71 / error 6); editorial_briefs (0 rows); content_items.brief_id link
- **Background workers / scheduled operations:** brief generation runs in the orchestrated cycle
- **Existing tests:** test_ai_generator (23), test_content_sync (28), test_r5_eic (6), test_pipeline_cli (5)
- **Actual implementation status:** working with limitations
- **Evidence:** Briefing before drafting genuinely happens on this machine (77 briefs, mirrored into content_items). The limitation is brief quality: the wired brief is an auto-generated newsroom summary with a house-voice prompt, not the register's editorial brief — no target audience field, no pillar assignment enforcement, no evidence plan, no intended takeaway. The richer editorial_briefs model with evidence_refs_json exists but is unreachable.
- **Missing functionality:** Owner-visible brief fields: pillar, audience, angle, intended value, evidence plan, risk flags; enforcement that a draft requires an approved brief.
- **Dependencies:** EDT-001, RES-003
- **Required change:** Expose editorial_briefs from the wired path and require a brief record before a draft can advance.
- **Owner decision or credential:** D-09, D-08, D-10
- **Acceptance test IDs:** AT-EDT-002-1 no draft can exist without a brief carrying pillar + audience + angle; AT-EDT-002-2 the owner can edit a brief before drafting; AT-EDT-002-3 brief changes after drafting are visible in the diff
- **Release milestone:** V1-M3 Editorial engine live

### EDT-003 - Define editorial formats and recurring series

- **Priority:** P1
- **Existing module:** Editorial formats and recurring series
- **Relevant source files:** lexbrief/studio/formats.py; lexbrief/studio/brand.py; lexbrief/storage/migrations.py:1424 (editorial_series), :1443 (editorial_rules)
- **Existing classes and functions:** FORMATS (:36) with per-format pydantic models; series CRUD in studio/brand.py
- **Routes / API endpoints:** /studio/brand series + rules routes (web.py:339-510, api.py:230-274)
- **Database tables and fields:** editorial_series (0 rows); brand_templates (0)
- **Background workers / scheduled operations:** series planning is not part of the cycle
- **Existing tests:** test_studio_brand (7), test_studio_editorial (25)
- **Actual implementation status:** configuration-dependent
- **Evidence:** Series and format machinery exists and is wired to Brand Studio; it is empty because no series has been defined. Since a recurring series is the single most effective device for building recognition, this is an owner-content gap more than an engineering gap.
- **Missing functionality:** Owner-defined series per pillar, cadence per series, and a series view of coverage over time.
- **Dependencies:** EDT-002
- **Required change:** Define series after D-08/D-10; add cadence and 'next due' to the series record.
- **Owner decision or credential:** D-08, D-10, D-23
- **Acceptance test IDs:** AT-EDT-003-1 at least one series per priority pillar exists; AT-EDT-003-2 a series shows its last and next due item; AT-EDT-003-3 items inherit the series format
- **Release milestone:** V1-M3 Editorial engine live

### EDT-004 - Implement editorial quality and reputation scoring

- **Priority:** P0
- **Existing module:** Editorial quality and reputation scoring
- **Relevant source files:** lexbrief/qc.py; lexbrief/studio/review.py; lexbrief/studio/newsroom.py; lexbrief/analytics/learning.py
- **Existing classes and functions:** GATES (:99 factual/citation/editorial/technical/rights), gate_factual (:398), gate_citation (:483), gate_editorial (:561), gate_technical (:672), gate_rights (:758), _compute_scores (:929), run_qc (:1287), publish_precheck (:1707), require_publishable (:1814), claim_review (:1584), review_decision (:1677); review.CHECKLISTS (:41) with flags breaking/criminal_allegation/financial/…, require_enhanced_review (:251), set_risk_flags (:147)
- **Routes / API endpoints:** qc engine: **NOT WIRED** (only qc_eval.py + test_r6_qc.py call run_qc). review checklist IS wired through approval.freeze_campaign (:322)
- **Database tables and fields:** qc_runs / qc_gates / qc_scores / qc_policies / review_queue (0 rows); register_policy (:1086) is called only from qc_eval
- **Background workers / scheduled operations:** none
- **Existing tests:** test_r6_qc (20), test_r6_qc_eval (4), test_studio_editorial (25)
- **Actual implementation status:** partially implemented
- **Evidence:** This is the most consequential wiring gap found: a five-gate QC engine with policy versioning and a review queue exists, is tested, and has never run on the live installation — 0 rows in every qc table, and the publish precheck is not on the production path. What actually gates publication today is the evidence report gate (publishing._verification_gate :212) plus the enhanced-review checklist. The register's 'reputation scoring' has no implementation at all.
- **Missing functionality:** Wiring run_qc into the newsroom/publish path, reputation risk scoring (defamation, over-claiming credentials, advice-like wording), voice-rubric score (BRAND-004), policy registration on startup.
- **Dependencies:** EDT-002, RES-002
- **Required change:** Call run_qc from the wired draft/approve path and store scores; add the reputation-risk flag set from D-13 into review.CHECKLISTS.
- **Owner decision or credential:** D-22, D-13, D-10
- **Acceptance test IDs:** AT-EDT-004-1 every draft carries a persisted QC score set from the live app; AT-EDT-004-2 a high-risk item requires enhanced review before freeze (already enforced); AT-EDT-004-3 reputation-risk flags fire on seeded negative examples; AT-EDT-004-4 a score below threshold cannot be approved
- **Release milestone:** V1-M3 Editorial engine live

### EDT-005 - Implement editorial approvals and corrections

- **Priority:** P0
- **Existing module:** Editorial approvals and corrections
- **Relevant source files:** lexbrief/studio/approval.py; lexbrief/studio/campaigns.py; lexbrief/studio/publishing.py; lexbrief/studio/review.py; lexbrief/website.py; lexbrief/storage/migrations.py:1639, :1994
- **Existing classes and functions:** content_hash (:54 sha256 over canonical JSON), snapshot_campaign (:134, _content_entry :89 embeds version text), freeze_campaign (:322), verify_approval (:194, compares at :214-223), invalidate_active (:244, audit action editorial.campaign.approval_invalidated); campaigns.update_campaign_detail (:363 -> invalidate :399), transition_campaign (:487-495); publishing._live_approval (:1639, raises approval_required, re-verified :2433/:3073/:3566), approve_brief (:337)
- **Routes / API endpoints:** POST /cms/<brief_id>/approve (panel.py:602); **no Studio route reaches freeze_campaign** — freezing is currently possible only from owner CLI/harness (scripts/studio_acceptance.py:427, scripts/studio_perf.py:313). The newsroom stage deliberately waits: _stage_approval (:1688, :1723-1735) never approves on the owner's behalf
- **Database tables and fields:** campaign_approvals (0 rows; content_hash :1645, frozen_json :1446/1646, invalidated_at/reason :1650-1651, unique-active index :1658); campaigns.frozen_hash/approval_id (:1626-1627); publication_records.approval_hash (:2008); NO corrections table
- **Background workers / scheduled operations:** none
- **Existing tests:** test_studio_publishing (25), test_publishing (8), test_admin_studio (82)
- **Actual implementation status:** working with limitations
- **Evidence:** The authority model is genuinely good where it applies — hash-bound campaign approvals with invalidation, an enhanced-review precondition, and an agent that waits instead of approving. Two limitations, both verified: (1) binding is campaign-snapshot-only, so an item outside a campaign has no hash comparison (R-18); (2) there is no owner-facing freeze action in Studio and no corrections artefact, while website.py publicly promises dated corrections that no code produces.
- **Missing functionality:** Per-version hash binding; an approval UI for the owner; corrections/retraction records with public rendering.
- **Dependencies:** EDT-004, GOV-006
- **Required change:** Add content_versions.version_hash and bind approvals to it; expose freeze/invalidate through Studio with audit; build the corrections entity.
- **Owner decision or credential:** D-24 (materiality), D-25 (corrections policy), D-14
- **Acceptance test IDs:** AT-EDT-005-1 an approval identifies the exact version and hash; AT-EDT-005-2 a material edit after approval invalidates it for non-campaign items too; AT-EDT-005-3 the owner can approve from the UI without a terminal; AT-EDT-005-4 a correction is recorded, rendered and dated
- **Release milestone:** V1-M3 Editorial engine live

### EDT-006 - Create a weekly editorial review and planning ritual

- **Priority:** P1
- **Existing module:** Weekly editorial review ritual
- **Relevant source files:** lexbrief/analytics_cli.py; lexbrief/analytics/learning.py; lexbrief/studio/reports*; lexbrief/studio/schedules.py
- **Existing classes and functions:** learning.mark_applied (:1293-1298); analytics profile proposals propose/decide CLI verbs; report KINDS ('daily','weekly','window')
- **Routes / API endpoints:** /studio/performance; /studio/analytics; no review-action route found
- **Database tables and fields:** editorial_feedback (0 rows — content/feedback.py::record :405 has **no production caller**; only analytics read it); profile_proposals (0); editorial_profiles (0)
- **Background workers / scheduled operations:** no weekly job is scheduled
- **Existing tests:** test_content_feedback (22), test_analytics_cli*
- **Actual implementation status:** partially implemented
- **Evidence:** The review inputs are scattered across three working surfaces (weekly reports, learning proposals, feedback records) and nothing composes them into a weekly ritual. Notably the feedback capture path is dead code in practice: record() exists with 22 tests and no production caller, so the live editorial_feedback table is empty — learning cannot close because nothing writes what was learned.
- **Missing functionality:** One weekly review action producing a decision list (what worked, what to change, what to stop), persisted with owner decisions and applied to weights.
- **Dependencies:** AN-001, EDT-001
- **Required change:** Add a weekly review job + view; wire feedback.record into the approval/rejection path so learning has data.
- **Owner decision or credential:** D-23, D-50
- **Acceptance test IDs:** AT-EDT-006-1 one weekly review is generated and recorded with owner decisions; AT-EDT-006-2 a rejection or correction writes a feedback row; AT-EDT-006-3 a proposed change to weights requires an explicit owner decision
- **Release milestone:** V1-M4 Presence live

### CNT-001 - Create the master content object and version linkage

- **Priority:** P0
- **Existing module:** Content lifecycle and versions
- **Relevant source files:** lexbrief/content/lifecycle.py; lexbrief/content/items.py; lexbrief/content/sync.py; lexbrief/content/backfill.py; lexbrief/storage/migrations.py:58, :78, :101
- **Existing classes and functions:** lifecycle states IDEA…ANALYSING (:36-60), exceptions FAILED/DEFERRED/REJECTED/CORRECTION_REQUIRED/CANCELLED/ARCHIVED (:64-78), TERMINAL (:84), PROTECTED (:90), REQUIRES_REASON (:100), TRANSITIONS (:208), check (:369), route (:320); ContentStore.create (:248), add_version (:321), transition (~:338), set_lock, link_brief (~:363); sync.sync_brief (:83)
- **Routes / API endpoints:** WIRED: scripts/content.py verbs states/list/show/backfill/sync/move (move requires reason); POST /studio/move (panel.py:1394)
- **Database tables and fields:** content_items (77: drafting 68, failed 6, published 3); content_versions (87) — columns are version_id, item_id, version, state, headline, lead, what_happened, body, why_it_matters, key_points_json, caveats_json, source_article_ids_json, word_count, author, model, prompt_version, created_at — **no hash column, and no ALTER adds one**; content_states (101)
- **Background workers / scheduled operations:** newsroom cycle creates and transitions items
- **Existing tests:** test_content_lifecycle (65), test_content_cli (29), test_content_sync (28)
- **Actual implementation status:** verified working
- **Evidence:** This is a genuinely complete, populated, wired feature with an audit trail of transitions — one of the few P0 rows that earns 'verified working' on live data (77 items, 87 versions, 101 state records). The gap is narrow but material for approval integrity: versions are not hash-bound, which is why CNT-001 is a named dependency of EDT-005 (R-18).
- **Missing functionality:** Immutable content hash per version; explicit linkage from a version to the brief that produced it and to the approval that froze it.
- **Dependencies:** EDT-002
- **Required change:** Add version_hash with a migration backfill, write it on every add_version, and reference it from approvals and publication records.
- **Owner decision or credential:** D-14, D-24
- **Acceptance test IDs:** AT-CNT-001-1 one item traces idea->brief->version->approval->publication with hashes; AT-CNT-001-2 a post-approval edit changes the hash and reopens the gate; AT-CNT-001-3 protected transitions require a reason and are audited
- **Release milestone:** V1-M3 Editorial engine live

### CNT-002 - Implement platform-specific adaptation

- **Priority:** P0
- **Existing module:** Platform-specific adaptation
- **Relevant source files:** lexbrief/studio/formats.py; lexbrief/studio/scripts.py; lexbrief/content/profiles.py; lexbrief/storage/migrations_v13.py:167
- **Existing classes and functions:** FORMATS (:36), PLATFORM_FOR_FORMAT (:64), pydantic per-format models XThread/LinkedInPost/InstagramReelScript/NewsletterDraft (:96-234), validate_draft (:260), _chunk_long (:325), _fit_scenes (:521); scripts.generate_script (:457), edit_script (:587), diff_versions (:737), claim_coverage (:814); formats.generate_draft (:890), render_draft (:911)
- **Routes / API endpoints:** WIRED: /scripts/generate (api.py:658, web.py:946), /scripts/<item_id>/edit (api.py:681), /scripts/<item_id>/coverage (api.py:736)
- **Database tables and fields:** variants stored as content_items/content_versions of per-format kind; editorial_adaptations table (0 rows — written only by eic.generate_adaptations :553, which is eval-only)
- **Background workers / scheduled operations:** newsroom draft stage produces scripts
- **Existing tests:** test_studio_scripts (12), test_studio_editorial (25)
- **Actual implementation status:** working with limitations
- **Evidence:** Adaptation is real and schema-validated per format with character counts recorded, and it is wired through Studio. Limitation: per-format models enforce structure, not channel editorial conventions, and the adaptation record that would let the owner compare variants (editorial_adaptations) is unused. Cross-pillar brand tone is unverifiable because BRAND-004 has no rubric.
- **Missing functionality:** Channel-specific rules (link handling, citation presentation, hashtag policy), variant comparison view, binding to the approved voice rubric.
- **Dependencies:** CNT-001, EDT-003
- **Required change:** Bind formats to the approved brand templates and voice rubric; populate the adaptation record from the wired path; add owner-facing variant comparison.
- **Owner decision or credential:** D-10, D-08, D-21
- **Acceptance test IDs:** AT-CNT-002-1 each channel variant satisfies that platform's limits deterministically; AT-CNT-002-2 a variant cannot drop a required citation; AT-CNT-002-3 variants are comparable in one screen
- **Release milestone:** V1-M3 Editorial engine live

### CNT-003 - Build the content repurposing engine

- **Priority:** P1
- **Existing module:** Content repurposing engine
- **Relevant source files:** lexbrief/studio/formats.py; lexbrief/studio/scripts.py; lexbrief/eic.py; lexbrief/distribute/carousel.py; lexbrief/video/storyboard.py; lexbrief/newsletter.py
- **Existing classes and functions:** generate_adaptations (eic.py:553, INSERT :679 — eval-only); format/platform mapping; downstream renderers already exist for carousel deck and video scenes
- **Routes / API endpoints:** no repurposing route exists
- **Database tables and fields:** editorial_adaptations (0); media_assets (15 rows); video_projects/video_scenes
- **Background workers / scheduled operations:** none orchestrates a repurpose run
- **Existing tests:** test_r5_eic (6) covers the eval path only
- **Actual implementation status:** partially implemented
- **Evidence:** The pieces of a repurposing engine all exist independently (long article -> script -> carousel -> video scenes -> newsletter item) but nothing composes them: the one function that would do it is unreachable outside its eval harness. Register CNT-003's 'one idea, many formats' is therefore not deliverable today.
- **Missing functionality:** A repurpose action that fans one approved master version into selected formats, tracks which derivatives exist, and keeps them bound to the same approval hash.
- **Dependencies:** CNT-002, MED-001
- **Required change:** Wire the EIC adaptation path behind a Studio action with a cost estimate, and add a derivative map per item.
- **Owner decision or credential:** D-10, D-37, D-39
- **Acceptance test IDs:** AT-CNT-003-1 one master produces three labelled derivatives; AT-CNT-003-2 a derivative inherits the approval hash and a change reopens it; AT-CNT-003-3 missing derivatives are shown as absent, not as failures
- **Release milestone:** V1-M3 Editorial engine live

### CNT-004 - Create explainers and educational content templates

- **Priority:** P1
- **Existing module:** Explainers and educational templates
- **Relevant source files:** lexbrief/studio/formats.py; lexbrief/studio/brand.py; lexbrief/creative/templates.py; lexbrief/content/profiles.py
- **Existing classes and functions:** FORMATS includes explainer-type formats; brand templates (brand_templates INSERT ~:583); creative Template/Card geometry
- **Routes / API endpoints:** /studio/brand template CRUD (web.py:339-510, api.py:230-274)
- **Database tables and fields:** brand_templates (0 rows)
- **Background workers / scheduled operations:** none
- **Existing tests:** test_studio_brand (7), test_creative_studio
- **Actual implementation status:** partially implemented
- **Evidence:** R-20: the template layer that exists is **visual** (layout/cards) and structural (pydantic shape). There is no pedagogical template — no explainer scaffold that sequences concept -> why it matters -> example -> caveat, which is the format the owner's finance and law teaching content needs.
- **Missing functionality:** Editorial (not visual) explainer templates per pillar; difficulty/level field tied to audience segments; worked-example requirement.
- **Dependencies:** CNT-002
- **Required change:** Add editorial template definitions bound to pillar + audience and make generate_draft consume them.
- **Owner decision or credential:** D-08, D-09, D-10
- **Acceptance test IDs:** AT-CNT-004-1 an explainer is produced from a template with its required sections; AT-CNT-004-2 a template declares its audience level; AT-CNT-004-3 a missing caveat section is a named failure
- **Release milestone:** V1-M3 Editorial engine live

### CNT-005 - Create personal project and build-in-public updates

- **Priority:** P1
- **Existing module:** Personal project / build-in-public updates
- **Relevant source files:** no dedicated implementation. Nearest: content/lifecycle.py kinds; studio/formats.py; (BRAND-005 evidence register does not exist)
- **Existing classes and functions:** none
- **Routes / API endpoints:** none
- **Database tables and fields:** no projects entity (census: 'portfolio'/'project_record' = no hits; video_projects is unrelated)
- **Background workers / scheduled operations:** none
- **Existing tests:** none
- **Actual implementation status:** not implemented
- **Evidence:** R-10 and R-09 combine here: pillar 3's most authentic content type — updates about what the owner is actually building — has no entity, no template, and no evidence register to keep it truthful. Generating it today would require inventing facts, which the master goal prohibits.
- **Missing functionality:** Project entity with owner-confirmed status, milestone records, a build-in-public template, and linkage to WEB-003 portfolio rendering and PR-004 announcements.
- **Dependencies:** BRAND-005, CNT-001
- **Required change:** Build after BRAND-005; every statement in an update must resolve to an approved fact or an owner-supplied screenshot/commit.
- **Owner decision or credential:** D-11, D-45, D-07
- **Acceptance test IDs:** AT-CNT-005-1 no build-in-public claim can be drafted without an approved fact; AT-CNT-005-2 an update renders on site and channel variants; AT-CNT-005-3 each fact use is logged
- **Release milestone:** V1-M3 Editorial engine live

### CNT-006 - Create content originality and duplication checks

- **Priority:** P1
- **Existing module:** Originality and duplication checks
- **Relevant source files:** lexbrief/qc.py (:1004-1014 the only originality computation); lexbrief/storage/repo.py:109; lexbrief/processing/text.py:89; lexbrief/scraper/controller.py:160; lexbrief/ai/generator.py:219
- **Existing classes and functions:** find_existing (url OR content_hash — exact match only), content_hash = sha256 of canonical text, scraper URL dedupe, research url_hash/content_hash unique indices, claim/citation deterministic ids, list-level _dedupe; events.event_score similarity (:111)
- **Routes / API endpoints:** none for originality; qc.run_qc is **not wired** to any route, CLI or worker (only qc_eval.py and test_r6_qc.py call it)
- **Database tables and fields:** qc_runs/qc_gates/qc_scores/qc_policies/review_queue (migrations_v14.py:67-131) — all 0 rows
- **Background workers / scheduled operations:** none
- **Existing tests:** test_r6_qc (20), test_r6_qc_eval (4)
- **Actual implementation status:** not implemented
- **Evidence:** Two compounding facts, both verified: dedupe across the system is **exact-match only** (hash/URL), and the single originality score that exists (0.4 when a >25-character sentence repeats inside the same version, threshold 0.7) lives inside a QC engine that production never runs. There is no similarity check against the owner's own published corpus or against source articles.
- **Missing functionality:** Near-duplicate detection across the corpus; self-plagiarism check; source-overlap check; enforcement point in the approval path.
- **Dependencies:** RES-006, CNT-001
- **Required change:** Implement deterministic similarity (shingle/MinHash style, no new infrastructure) over content_versions + articles, expose it as a gate in the wired path, and store results in qc_scores.
- **Owner decision or credential:** D-22
- **Acceptance test IDs:** AT-CNT-006-1 a near-duplicate of a previously published item is detected; AT-CNT-006-2 verbatim source overlap above threshold is flagged; AT-CNT-006-3 the check runs in the live approval path, not only in eval
- **Release milestone:** V1-M3 Editorial engine live

### MED-001 - Complete the approved visual asset library

- **Priority:** P1
- **Existing module:** Creative / media asset library
- **Relevant source files:** lexbrief/creative/library.py; lexbrief/media/assets.py; lexbrief/storage/migrations.py:239 (media_assets), :664-671, :706 (idx_assets_sha)
- **Existing classes and functions:** register_asset, require_asset, select_asset, mark_reviewed, verify, find_by_hash, assets_for_item, prune_assets, adopt_incoming, stats; generated_provenance, provenance_missing, provenance_complete, require_provenance, record_provenance
- **Routes / API endpoints:** GET /studio/media; POST /studio/media/select|/licence|/verify; GET /studio/media/file/<asset_id>; /studio/api/media/assets, /media/assets/<id>/provenance, /media/provenance; scripts/creative.cmd library/show/select/review/note/verify/incoming/prune
- **Database tables and fields:** media_assets (role, kind, path, width, height, bytes, prompt, provider, provider_state, licence, status, selected, sha256, mime, model, duration_seconds, licence_url, attribution, rights_reviewed, detail_json; UNIQUE(item_id, role, path))
- **Background workers / scheduled operations:** creative/media render jobs
- **Existing tests:** test_creative_library.py; test_studio_media.py
- **Actual implementation status:** working with limitations
- **Evidence:** The library is genuinely complete as code (hashing, provenance, rights fields, selection, pruning) and test-covered. Two limitations measured: no owner-approved identity assets exist because BRAND-006 is undecided, and Pillow is not installed on this host, so image paths that assume it cannot run — `local-graphics` currently works through Chromium instead.
- **Missing functionality:** Approved brand asset pack; deterministic duplicate detection enforced at ingest for imported files; rights status filled for existing files.
- **Dependencies:** BRAND-006, RES-006
- **Required change:** Load the approved assets from D-12, add a rights-required gate, and resolve the Pillow dependency decision.
- **Owner decision or credential:** D-12, D-41/D-42 (host dependency installs)
- **Acceptance test IDs:** AT-MED-001-1 every asset has licence + rights_reviewed before use; AT-MED-001-2 provenance is required, missing provenance blocks publication; AT-MED-001-3 duplicates are detected by hash
- **Release milestone:** V1-M3 Editorial engine live

### MED-002 - Improve carousel generation and QA

- **Priority:** P1
- **Existing module:** Carousel generation and QA
- **Relevant source files:** lexbrief/distribute/carousel.py; lexbrief/creative/render.py; lexbrief/creative/templates.py; lexbrief/creative/studio.py; lexbrief/distribute/packages.py
- **Existing classes and functions:** deck, build, write_pdf, assemble_pdf, inspect_pdf (read-back parse), png_header/png_idat/png_pixels (from-scratch PNG decode), _invisible_layer (alt-text), _fit/_wrap/break_long overflow ladder; render_svg/_chromium_shot/probe
- **Routes / API endpoints:** /studio/media; package build for linkedin (REQUIREMENTS = carousel.pdf, slides.json, alt.txt)
- **Database tables and fields:** media_assets rows for slides; packages manifest
- **Background workers / scheduled operations:** creative render job
- **Existing tests:** test_distribute_carousel.py; test_creative_render.py; test_creative_studio.py; test_distribute_packages.py
- **Actual implementation status:** working with limitations
- **Evidence:** Implementation is stronger than the register assumes: it already verifies output by parsing the generated PDF and decoding PNG pixels, and it emits an accessibility layer. Limitation: the QA is structural (overflow, dimensions, alt text) not editorial, and rendering depends on the `local-graphics` probe (chromium present — engine string 'chromium-headless'; Pillow absent).
- **Missing functionality:** Editorial QA pass (claim/citation legibility, pillar branding), brand-template binding, 1:1/4:5 formats for other channels.
- **Dependencies:** MED-001, CNT-002
- **Required change:** Add an editorial QA stage and bind slide design to the approved identity (BRAND-006).
- **Owner decision or credential:** D-12, D-44
- **Acceptance test IDs:** AT-MED-002-1 a deck renders and passes inspect_pdf read-back; AT-MED-002-2 overflow produces a named failure not silent truncation; AT-MED-002-3 alt text present for every slide; AT-MED-002-4 editorial QA blocks an unreadable slide
- **Release milestone:** V1-M3 Editorial engine live

### MED-003 - Complete short-video production workflow

- **Priority:** P1
- **Existing module:** Short-video production workflow
- **Relevant source files:** lexbrief/video/studio.py; lexbrief/video/storyboard.py; lexbrief/video/frames.py; lexbrief/video/assembly.py; lexbrief/video/tools.py; lexbrief/storage/migrations.py:269, :288
- **Existing classes and functions:** open_project, record_scenes, write_manifest, storyboard_stage, frames_stage, preview_stage, assemble_stage, plan_run, run; build/cues/subtitles/chapters/script_markdown; capability_report (can_ffmpeg), plan() setup_hint at assembly.py:889, build_command, verify_output; ffmpeg_report via environment.which
- **Routes / API endpoints:** GET /studio/video; POST /studio/video/open|storyboard|run; scripts/video.cmd (dry-run until --apply)
- **Database tables and fields:** video_projects; video_scenes (position, kind, text, asset_id, start_seconds, duration_seconds, narration, status)
- **Background workers / scheduled operations:** media render worker / enqueue_render + lease_job + run_job
- **Existing tests:** test_video_studio.py, test_video_storyboard.py, test_video_frames.py, test_video_assembly.py, test_video_tools.py
- **Actual implementation status:** configuration-dependent
- **Evidence:** The workflow is implemented end-to-end with honest capability detection — FFmpeg absence makes assembly return a setup hint rather than pretending, which is correct behaviour. But on this host FFmpeg is NOT installed, so no video output can be produced and the register's P1 goal cannot be met here.
- **Missing functionality:** Installed FFmpeg; a completed storyboard->assembled MP4 proof on the live machine; channel-format presets beyond 16:9/9:16.
- **Dependencies:** MED-001, CNT-003
- **Required change:** Owner installs or approves FFmpeg (D-41); then run one real 30-60s production proof and store the QC record.
- **Owner decision or credential:** D-41, D-42
- **Acceptance test IDs:** AT-MED-003-1 one real MP4 is assembled and re-probed; AT-MED-003-2 subtitles and chapters exist; AT-MED-003-3 QC passes loudness/resolution limits; AT-MED-003-4 absence of FFmpeg degrades with a clear message (already met)
- **Release milestone:** V1-M3 Editorial engine live

### MED-004 - Introduce voice and narration policy

- **Priority:** P2
- **Existing module:** Voice and narration policy
- **Relevant source files:** lexbrief/media/tts.py; lexbrief/video/tools.py; lexbrief/providers/catalogue.py:378 (piper), :392 (whisper-cpp)
- **Existing classes and functions:** LOCAL_VOICE_OPTION; provider_states returns cloud_tts 'not configured; paid speech is outside the zero-cost policy'; refusal(); synthesize() local Piper only, registering role='voice_over' with an EMPTY licence field; piper_report/whisper_report/capabilities
- **Routes / API endpoints:** none for voice config
- **Database tables and fields:** media_assets (voice_over rows — none exist)
- **Background workers / scheduled operations:** narration stage inside video job
- **Existing tests:** voice paths covered only via test_video_* and test_studio_media.py; there are no test_media_* files
- **Actual implementation status:** configuration-dependent
- **Evidence:** Refusal-by-default is implemented and correct for a zero-cost personal brand: no speech binary or model is installed, so every narration request returns unavailable. Register MED-004's real requirement — a consent and disclosure policy for synthetic voice — has no data structure at all.
- **Missing functionality:** Installed local voice stack or an explicit 'no narration in V1' decision; voice consent record; synthetic-audio disclosure wording; licence value on the voice_over asset.
- **Dependencies:** MED-003
- **Required change:** Owner chooses install-or-defer; if kept, add a consent/disclosure field on the asset and fill the licence.
- **Owner decision or credential:** D-42, D-12 (likeness/voice consent)
- **Acceptance test IDs:** AT-MED-004-1 narration is refused with a stated reason when unconfigured; AT-MED-004-2 synthetic audio carries a disclosure; AT-MED-004-3 owner consent is recorded before any voice model is used
- **Release milestone:** V1-M3 Editorial engine live

### MED-005 - Implement media quality and rights review

- **Priority:** P1
- **Existing module:** Media quality and rights review
- **Relevant source files:** lexbrief/media/worker.py; lexbrief/media/profiles.py; lexbrief/creative/library.py; lexbrief/providers/catalogue.py:327 (ffmpeg row)
- **Existing classes and functions:** build_qc (output file, duration, resolution, audio level, captions, missing assets), record_qc, latest_qc, probe_file, enqueue_render, lease_job; validate_profile, resolve_profile, plan_thumbnail, make_thumbnail; LIMITS incl. audio_loudness_lufs (-30,-8); ASPECTS 16:9/9:16; CONTAINERS mp4; VIDEO_CODECS h264
- **Routes / API endpoints:** GET /studio/media, POST /studio/media/licence|verify; API /media/qc, /media/export-profiles, /media/render-jobs
- **Database tables and fields:** media_assets (licence, licence_url, attribution, rights_reviewed); qc records
- **Background workers / scheduled operations:** media render worker (not running at audit time)
- **Existing tests:** test_studio_media.py — note ZERO dedicated test_media_* files; lexbrief/media/* is covered only through that one file
- **Actual implementation status:** working with limitations
- **Evidence:** QC is real and re-probes produced files rather than trusting the request. Two limitations: the test surface for media is thin (one file for a whole package), and rights review has never been exercised on this installation because the library holds no reviewed assets.
- **Missing functionality:** Rights-review completion; wider media test coverage; a QC pass that includes brand-template conformance.
- **Dependencies:** MED-001, RES-006
- **Required change:** Add direct media tests, require rights_reviewed=1 before a publication package is built, and bind QC to the approved brand profile.
- **Owner decision or credential:** D-12, D-41
- **Acceptance test IDs:** AT-MED-005-1 an unreviewed asset cannot enter a publish package (negative test); AT-MED-005-2 QC failure prevents publication and names the failed check; AT-MED-005-3 media package has direct test coverage
- **Release milestone:** V1-M3 Editorial engine live

### WEB-001 - Reconfigure website information architecture for the personal brand

- **Priority:** P0
- **Existing module:** Website CMS / static site builder
- **Relevant source files:** lexbrief/website.py (PAGE_TYPES 15, FIXED_PAGE_TYPES 10, REQUIRED_PAGES 15, canonical_path, bootstrap_required_pages:1070, site_audit:1887); lexbrief/storage/migrations_v15.py:68, :97
- **Existing classes and functions:** bootstrap_required_pages — **never called outside website_eval.py:148 and tests/test_r7_website.py:53**
- **Routes / API endpoints:** NONE for site pages: no Flask route. Read only by lexbrief/desktop/controllers.py:2121 (website destination, 17 destinations total)
- **Database tables and fields:** site_pages (0 rows); site_page_revisions (0 rows)
- **Background workers / scheduled operations:** none builds pages on a schedule
- **Existing tests:** test_r7_website*.py; site tests inside test_deploy.py
- **Actual implementation status:** partially implemented
- **Evidence:** R-12: the CMS is code-complete and data-empty. The register's '12 required pages' baseline is wrong twice over — REQUIRED_PAGES holds 15 (R-25) and nothing calls the bootstrap, so the site has zero pages on the live machine.
- **Missing functionality:** Personal-brand IA (which pages exist), the bootstrap invocation path, and a Studio/desktop editing route for page content.
- **Dependencies:** BRAND-001, BRAND-002
- **Required change:** Add a bootstrap entry point (CLI verb + first-run hook), reduce/confirm the 15-page set to the owner's V1 IA, and expose page editing in Studio.
- **Owner decision or credential:** D-43 (approve IA), D-07, D-08
- **Acceptance test IDs:** AT-WEB-001-1 the approved page set exists with revisions; AT-WEB-001-2 an owner can edit a page without editing code; AT-WEB-001-3 site_audit passes on the built output
- **Release milestone:** V1-M4 Presence live

### WEB-002 - Create the visual website design system

- **Priority:** P0
- **Existing module:** Public site presentation layer
- **Relevant source files:** lexbrief/website.py (_html_shell:1353, render_page_html:1377, build_site:1674-1734); lexbrief/admin/static/panel.css (admin-only)
- **Existing classes and functions:** _html_shell emits no <link rel="stylesheet"> and no <style> block; grep -c stylesheet website.py = 0
- **Routes / API endpoints:** n/a (static build)
- **Database tables and fields:** site_pages
- **Background workers / scheduled operations:** build_site on publish
- **Existing tests:** test_r7_website* asserts structure, not appearance
- **Actual implementation status:** not implemented
- **Evidence:** There is no public design system. build_site emits page HTML, 404.html, sitemap.xml, robots.txt, _redirects, manifest.json — six file kinds and zero stylesheets. The only CSS in the repository belongs to the admin panel.
- **Missing functionality:** Stylesheet/theme layer, brand tokens from D-12, responsive layout, print/dark handling, and the assets directory in the export.
- **Dependencies:** WEB-001, BRAND-006
- **Required change:** Add a generated stylesheet bound to the approved brand tokens; include it in the export manifest and hash.
- **Owner decision or credential:** D-44, D-12
- **Acceptance test IDs:** AT-WEB-002-1 a built page renders with the stylesheet present in the export; AT-WEB-002-2 brand tokens come from the approved asset pack; AT-WEB-002-3 mobile rendering is checked visually and recorded
- **Release milestone:** V1-M4 Presence live

### WEB-003 - Build the professional profile and portfolio

- **Priority:** P0
- **Existing module:** Profile and portfolio pages
- **Relevant source files:** lexbrief/website.py (about:119, projects:133, contact:146, author/editor fields:220); lexbrief/studio/brand.py
- **Existing classes and functions:** page slots only; no project/portfolio entity anywhere (census: 'portfolio'/'project_record' = no hits; video_projects is unrelated)
- **Routes / API endpoints:** GET /studio/brand (closest profile surface)
- **Database tables and fields:** site_page_revisions.author/editor are free text; NO projects table
- **Background workers / scheduled operations:** none
- **Existing tests:** none for portfolio
- **Actual implementation status:** not implemented
- **Evidence:** Register WEB-003 asks for a professional profile and portfolio. The audit found page slots but no data model for a role, project, publication or case study, and no link to the personal evidence register (which itself does not exist — BRAND-005).
- **Missing functionality:** Project/role/publication entities sourced from BRAND-005, portfolio rendering, and a profile page bound to approved facts only.
- **Dependencies:** WEB-001, BRAND-005
- **Required change:** Build after BRAND-005; render only owner-confirmed/verified facts; add an 'as of' date on every claim.
- **Owner decision or credential:** D-45, D-11, D-07
- **Acceptance test IDs:** AT-WEB-003-1 every public profile statement has an approved status; AT-WEB-003-2 an unverified fact is excluded automatically; AT-WEB-003-3 a correction propagates to the page
- **Release milestone:** V1-M4 Presence live

### WEB-004 - Complete article and publication templates

- **Priority:** P1
- **Existing module:** Article and publication templates
- **Relevant source files:** lexbrief/website.py (_markdown_to_html:1267, _jsonld_for:1320, article_card in build_site); lexbrief/seo/structured.py
- **Existing classes and functions:** markdown->HTML; series/tag/category listing pages keyed off revision.series/tags/categories; JSON-LD Article
- **Routes / API endpoints:** none (build-time)
- **Database tables and fields:** content revisions; site_pages
- **Background workers / scheduled operations:** build_site
- **Existing tests:** test_r7_website*; test_seo_* (structured data)
- **Actual implementation status:** partially implemented
- **Evidence:** Semantic rendering plus structured data works, but there are no template files (lexbrief/admin/templates/ holds 29 files, all admin/studio — none public), no per-format layouts, no correction note rendering, and no author box bound to the brand profile.
- **Missing functionality:** Public template layer, per-format layouts (analysis/explainer/commentary), corrections block, citation presentation, related-items links.
- **Dependencies:** WEB-002, CNT-001
- **Required change:** Introduce public templates driven by content format; render citations and corrections; keep JSON-LD in sync.
- **Owner decision or credential:** D-46, D-25
- **Acceptance test IDs:** AT-WEB-004-1 each approved format renders distinctly; AT-WEB-004-2 citations are visible and resolve; AT-WEB-004-3 a correction appears on the article with its date
- **Release milestone:** V1-M4 Presence live

### WEB-005 - Complete domain and deployment configuration

- **Priority:** P0
- **Existing module:** Domain, deployment and DNS control
- **Relevant source files:** lexbrief/deploy.py (MODES 4, resolve_command, DeployResult, SAFE_BRIEF_ID); lexbrief/dns_gate.py; lexbrief/website.py (record_build:2204, approve_release:2258, publish_release:2320, rollback_to, current_release, list_deploys); lexbrief/config.py:161 (DOMAINS constant), :205 (deploy mode default 'none')
- **Existing classes and functions:** dns_gate.backup_zone, request_change (ALWAYS returns blocked_no_backup), approve_change, record_applied; _default_verifier
- **Routes / API endpoints:** desktop website destination (controllers.py:2135); no Flask deploy route
- **Database tables and fields:** site_deploys (0 rows; status built|deployed|verified|failed|rolled_back; env preview|staging|production; manifest_sha256); dns_zone_backups; dns_change_requests
- **Background workers / scheduled operations:** none scheduled
- **Existing tests:** test_deploy.py; test_dns* in test_r7_newsletter_dns.py
- **Actual implementation status:** configuration-dependent
- **Evidence:** The release ladder (build -> approve -> publish -> verify -> rollback) exists in code and is correctly defaulted to 'none' mode. Live measurement of mohithbrief.in (2026-12-13, PERSONAL_BRAND_PLATFORM_PLAN §1.1) returns the BigRock placeholder page with a mismatched certificate (CN=*.bigrock.com), robots.txt = Disallow: / and a non-XML sitemap.xml. The domain is hard-coded, not configurable (R-12).
- **Missing functionality:** Owner account decisions (registrar, host, deploy target), a real DNS zone backup, TLS, and a first verified deployment.
- **Dependencies:** WEB-002, WEB-004
- **Required change:** Owner approves host + DNS (gates #2/#8); make the domain configurable; then run a controlled pilot deploy with independent read-back verification.
- **Owner decision or credential:** D-33, D-34, D-35
- **Acceptance test IDs:** AT-WEB-005-1 a zone export exists before any change; AT-WEB-005-2 a deployment is verified by fetching the live URL, not by the command's exit code; AT-WEB-005-3 rollback proven once
- **Release milestone:** V1-M4 Presence live

### WEB-006 - Configure website contact, privacy and newsletter functions

- **Priority:** P1
- **Existing module:** Contact, privacy and newsletter
- **Relevant source files:** lexbrief/newsletter.py (docstring line 6 states no mail provider is connected); lexbrief/website.py contact page; lexbrief/providers/catalogue.py:470
- **Existing classes and functions:** subscribe, mark_confirmation_sent, confirm_subscription, unsubscribe_by_token/_by_email, delete_subscriber, is_opted_in, subscriber_status, newsletter_counts
- **Routes / API endpoints:** studio settings; newsletter CLI/panel — no submission intake route
- **Database tables and fields:** newsletter_subscribers (migrations_v15.py:160); newsletter_events (:178); NO contact-submissions table
- **Background workers / scheduled operations:** none — no delivery worker exists
- **Existing tests:** test_r7_newsletter_dns.py
- **Actual implementation status:** partially implemented
- **Evidence:** The consent state machine is real (double opt-in tokens, unsubscribe, deletion) and honest: the confirmation token is returned once to the caller because nothing sends mail. Contact form is static text with no intake. Per GOV-007 AC, the feature must not be presented as live until a delivered double-opt-in test exists.
- **Missing functionality:** Mail delivery provider, public sign-up form wired to the state machine, privacy notice wording, retention rules, contact intake.
- **Dependencies:** WEB-001, GOV-007, OPS-004
- **Required change:** Owner chooses vendor/approach (D-36); implement delivery; add contact intake with retention; keep the site honest about state until then.
- **Owner decision or credential:** D-36, D-47, D-52
- **Acceptance test IDs:** AT-WEB-006-1 a real confirmation email arrives and the double opt-in completes; AT-WEB-006-2 unsubscribe and deletion work end-to-end; AT-WEB-006-3 a contact submission is captured, retained per rule and deletable
- **Release milestone:** V1-M4 Presence live

### WEB-007 - Complete technical SEO and structured data

- **Priority:** P1
- **Existing module:** Technical SEO and structured data
- **Relevant source files:** lexbrief/seo/structured.py; lexbrief/seo/onpage.py; lexbrief/seo/audit.py; lexbrief/seo/studio.py; lexbrief/feed.py; lexbrief/analytics/searchconsole.py
- **Existing classes and functions:** news_article, render_jsonld, sitemap, parse_sitemap, export_bundle; title_tag, meta_description, canonical_url, images_without_alt, audit_of, score_of; audit_file/audit_exports; build_for_item, store, load, build_all, duplicate_report, link_suggestions, mark_ready; render_feed
- **Routes / API endpoints:** GET /studio/seo; POST /studio/seo/build|ready; CLI scripts/seo.cmd; CLI `analytics search-console` (analytics_cli.py:1193)
- **Database tables and fields:** seo_records (migrations.py:221) with keyword_data / ranking_data defaulted to 'not_connected'
- **Background workers / scheduled operations:** SEO build runs inside the content pipeline
- **Existing tests:** test_seo_* (6 files); test_feed.py
- **Actual implementation status:** working with limitations
- **Evidence:** On-page SEO, JSON-LD, sitemap, RSS and an audit toolchain all exist and are tested. Limitations measured: keyword_data/ranking_data are literal 'not_connected' because Search Console needs credentials, and canonical/base URLs are read from LEXBRIEF_PUBLIC_BASE_URL / LEXBRIEF_FEED_URL / LEXBRIEF_SITE_NAME environment values rather than a site setting — so nothing is SEO-valid while the site is unpublished.
- **Missing functionality:** Connected Search Console, site-level canonical setting, per-pillar keyword strategy, and re-audit after WEB-002/WEB-004 exist.
- **Dependencies:** WEB-004, WEB-005
- **Required change:** Add a site-settings record for canonical/base name; connect GSC when D-32 lands; re-run the export audit against real pages.
- **Owner decision or credential:** D-32, D-33
- **Acceptance test IDs:** AT-WEB-007-1 the export audit reports zero missing canonical/alt/schema defects; AT-WEB-007-2 sitemap.xml and RSS validate as XML; AT-WEB-007-3 GSC returns queries or the absence is stated
- **Release milestone:** V1-M4 Presence live

### SOC-001 - Confirm the official channel inventory

- **Priority:** P0
- **Existing module:** Channel inventory and connectors
- **Relevant source files:** lexbrief/distribute/store.py (PLATFORMS = website, youtube, instagram, linkedin, rss); lexbrief/connectors.py (CONNECTOR_CHANNELS = 7); lexbrief/distribute/credentials.py; lexbrief/providers/catalogue.py
- **Existing classes and functions:** CHANNEL_SPECS; per-channel readiness reported as PRESENCE-ONLY findings (an env var being set is not a verified connector)
- **Routes / API endpoints:** /distribute* (8 routes); /instagram* (11); /youtube* (6); desktop destinations linkedin/instagram/facebook/youtube/xthreads
- **Database tables and fields:** social_accounts (0 rows); channel_connectors (0); connector_health_checks (0) — migrations.py:1759, migrations_v16.py:42, :92
- **Background workers / scheduled operations:** health checks are defined but have never run (0 rows)
- **Existing tests:** test_r8_connectors*; test_admin_distribute.py
- **Actual implementation status:** partially implemented
- **Evidence:** Two different channel lists coexist (5 platforms in the ledger vs 7 connector channels) and none has an account row on this installation. Register SOC-001 asks for a confirmed inventory; what exists is a superset declaration that includes channels the code cannot publish to.
- **Missing functionality:** Owner-confirmed real channel list; reconciliation of the two enumerations; first health check run per channel; honest 'package-only' labelling.
- **Dependencies:** BRAND-001
- **Required change:** Confirm which channels the owner actually operates, prune or label the rest, then populate accounts and run health checks.
- **Owner decision or credential:** D-26…D-31, D-12
- **Acceptance test IDs:** AT-SOC-001-1 every listed channel has an account row and a state; AT-SOC-001-2 unverified channels cannot publish; AT-SOC-001-3 the two channel enumerations agree
- **Release milestone:** V1-M4 Presence live

### SOC-002 - Create a unified social publishing ledger

- **Priority:** P0
- **Existing module:** Unified publishing ledger
- **Relevant source files:** lexbrief/distribute/store.py; lexbrief/studio/publishing.py; lexbrief/distribute/pieces.py
- **Existing classes and functions:** store.record/get/for_brief/list_rows/history/counts/monthly_outbound; publication_identity = deterministic_id('pub', platform, brief_id); studio publishing state machine
- **Routes / API endpoints:** /studio/api/publishing/publications*; CLI distribute.cmd log; GET /distribute
- **Database tables and fields:** publications (migrations.py:404, UNIQUE(platform, brief_id) — 5 legacy rows) AND publication_records (migrations.py:1994, idempotency_key UNIQUE, verified, verify_detail, recovery, approval_id, approval_hash — 0 rows)
- **Background workers / scheduled operations:** publish.dispatch job kind (PUBLISH_JOB_KIND)
- **Existing tests:** test_publishing.py; test_studio_publishing.py
- **Actual implementation status:** working with limitations
- **Evidence:** Duplicate implementation found: TWO ledgers with TWO incompatible status vocabularies — store.STATES (9: planned, package_ready, held, uploading, published, marked_posted, deferred, failed, cancelled) and studio/publishing.PUBLICATION_STATES (7: ready, scheduled, publishing, published, failed, needs_correction, cancelled). Neither has published_verified or manually_marked; nearest equivalents are verified=1 and marked_posted.
- **Missing functionality:** One ledger, one vocabulary, approval-hash binding on every row, and real rows produced by actual publications.
- **Dependencies:** SOC-001, CNT-001
- **Required change:** Pick the studio ledger as canonical, migrate the legacy one behind an ADR, add the missing verification states, and bind approval_hash for non-campaign content.
- **Owner decision or credential:** D-14, D-24
- **Acceptance test IDs:** AT-SOC-002-1 one ledger is authoritative and both views read it; AT-SOC-002-2 every row names its approval hash and version; AT-SOC-002-3 manual posts are labelled owner-reported; AT-SOC-002-4 a duplicate publication attempt is refused by idempotency key
- **Release milestone:** V1-M4 Presence live

### SOC-003 - Verify Instagram publishing integration

- **Priority:** P1
- **Existing module:** Instagram publishing integration
- **Relevant source files:** lexbrief/distribute/instagram.py; lexbrief/social/instagram.py; lexbrief/distribute/http.py
- **Existing classes and functions:** GRAPH_HOSTS, media_endpoint, publish_endpoint, limit_endpoint, object_endpoint, probe, quota, publish, verify_publish, automation_allowed, image_plan, caption_plan, ready_files; generate_pack, review_pack, build_ready_pack, mark_posted
- **Routes / API endpoints:** /instagram* (11 panel routes); POST /studio/... pack actions
- **Database tables and fields:** social_accounts (0); publications/publication_records (0); media_assets
- **Background workers / scheduled operations:** publish.dispatch; automation blocked unless channel automatic=1
- **Existing tests:** test_distribute_instagram.py
- **Actual implementation status:** configuration-dependent
- **Evidence:** A real Graph API adapter with a read-back verify_publish exists — the strongest channel implementation in the product — but the provider row is declared MANUAL and env LEXBRIEF_IG_ACCESS_TOKEN/LEXBRIEF_IG_USER_ID are unset, so nothing has ever been verified live (gate #5 pending; R-13).
- **Missing functionality:** Owner authorisation, a first controlled live test post, quota handling evidence, and independent verification recorded in the ledger.
- **Dependencies:** SOC-001, SOC-002, GOV-006, OPS-001
- **Required change:** Owner supplies credentials through the vault; run one approved test publication; verify by reading the object back; only then mark the connector live.
- **Owner decision or credential:** D-26 (= gate #5)
- **Acceptance test IDs:** AT-SOC-003-1 one live post is published and independently read back; AT-SOC-003-2 the ledger records verified=1 with detail; AT-SOC-003-3 pause holds the post before dispatch
- **Release milestone:** V1-M4 Presence live

### SOC-004 - Verify YouTube upload integration

- **Priority:** P1
- **Existing module:** YouTube upload integration
- **Relevant source files:** lexbrief/distribute/youtube.py; lexbrief/social/youtube.py; lexbrief/video/assembly.py
- **Existing classes and functions:** UPLOAD_URL/VIDEOS_URL, authorize (loopback OAuth _open_loopback/_Callback), refresh_access_token, metadata, _upload_session, _Chunks, upload, ledger_upload, verify_upload, video_file
- **Routes / API endpoints:** /youtube* (6 panel routes)
- **Database tables and fields:** social_accounts (0); publication_records (0)
- **Background workers / scheduled operations:** publish.dispatch; requires an assembled video file on disk
- **Existing tests:** test_distribute_youtube.py
- **Actual implementation status:** configuration-dependent
- **Evidence:** Resumable upload with chunk handling and a post-upload verify_upload exists. Two chained blockers: no OAuth file (LEXBRIEF_YT_CREDENTIALS unset) and no MP4 can be produced because FFmpeg is absent (MED-003), so the end-to-end path cannot be exercised today.
- **Missing functionality:** Owner OAuth + first approved upload test; a rendered video to upload.
- **Dependencies:** SOC-001, SOC-002, MED-003
- **Required change:** Land D-41 (FFmpeg) then D-27; run one private/unlisted test upload and verify read-back.
- **Owner decision or credential:** D-27 (= gate #5), D-41
- **Acceptance test IDs:** AT-SOC-004-1 one upload completes and the video object is read back; AT-SOC-004-2 the ledger records the verified video id; AT-SOC-004-3 an interrupted upload resumes or fails explicitly
- **Release milestone:** V1-M4 Presence live

### SOC-005 - Complete LinkedIn publishing workflow

- **Priority:** P1
- **Existing module:** LinkedIn publishing workflow (package-only)
- **Relevant source files:** lexbrief/distribute/carousel.py; lexbrief/distribute/packages.py (BUILDERS = linkedin, instagram; REQUIREMENTS['linkedin'] = carousel.pdf, slides.json, alt.txt)
- **Existing classes and functions:** deck build + PDF read-back inspection; NO api.linkedin.com string exists anywhere in lexbrief/
- **Routes / API endpoints:** desktop linkedin destination (10); package download routes
- **Database tables and fields:** publications (platform='linkedin' rows — 0)
- **Background workers / scheduled operations:** none
- **Existing tests:** test_distribute_carousel.py; test_distribute_packages.py
- **Actual implementation status:** partially implemented
- **Evidence:** By design, not by omission: carousel.py:3 records that the Community Management API is available only to registered legal entities, and the provider row reads UNSUPPORTED_OR_PAID. For an individual personal brand the honest V1 answer is a ready-to-publish deck plus owner-marked-as-posted — exactly the register's own acceptance wording.
- **Missing functionality:** Nothing further to build for API publishing; needs the owner's explicit decision that package-first is acceptable, plus profile-field validation.
- **Dependencies:** SOC-001, SOC-002
- **Required change:** Record the decision; polish the deck and caption package; keep automation off for this channel permanently in V1.
- **Owner decision or credential:** D-28 (= gate #4)
- **Acceptance test IDs:** AT-SOC-005-1 a package downloads with deck+captions+alt; AT-SOC-005-2 marking posted records it as owner-reported; AT-SOC-005-3 no unofficial browser automation exists (census)
- **Release milestone:** V1-M4 Presence live

### SOC-006 - Complete X and Threads package workflows

- **Priority:** P1
- **Existing module:** X and Threads package workflows
- **Relevant source files:** lexbrief/connectors.py (specs x-api-v2, threads-api, text limits 280/500); lexbrief/distribute/packages.py
- **Existing classes and functions:** no builder exists for either channel; install_mock_adapters() is the only adapter installer
- **Routes / API endpoints:** desktop xthreads destination (14) — a screen with no backing publisher
- **Database tables and fields:** channel_connectors (0); publications excludes x/threads
- **Background workers / scheduled operations:** none
- **Existing tests:** none for x/threads packages
- **Actual implementation status:** not implemented
- **Evidence:** Verified absence: store.PLATFORMS excludes them, packages.BUILDERS excludes them. The desktop offers an 'xthreads' destination, which is the UI half of a feature whose backend does not exist — the precise pattern Part B2 warns about.
- **Missing functionality:** Text-short-form package builder (character-limit validation, thread splitting, media references) or removal of the desktop destination.
- **Dependencies:** SOC-001, SOC-002
- **Required change:** Either build the package-first builder or demote the destination to 'not configured'; do not leave a screen implying capability.
- **Owner decision or credential:** D-29, D-30, D-18
- **Acceptance test IDs:** AT-SOC-006-1 a package respects 280/500 limits deterministically; AT-SOC-006-2 no API automation is attempted without an approved account; AT-SOC-006-3 the UI never implies an unimplemented publisher
- **Release milestone:** V1-M4 Presence live

### SOC-007 - Verify Facebook Page workflow

- **Priority:** P1
- **Existing module:** Facebook Page workflow
- **Relevant source files:** lexbrief/connectors.py (meta-graph-pages spec row, api_version 'unrecorded')
- **Existing classes and functions:** none — no adapter, no builder, no verify path
- **Routes / API endpoints:** desktop facebook destination (12)
- **Database tables and fields:** social_accounts (0)
- **Background workers / scheduled operations:** none
- **Existing tests:** none
- **Actual implementation status:** not implemented
- **Evidence:** Register SOC-007's prerequisite does not exist: the owner has no Facebook Page (gate #3 pending) and the code has no Facebook adapter at all. The api_version is literally recorded as 'unrecorded' in the spec row.
- **Missing functionality:** Page creation decision, app authorisation, adapter, verification, package fallback.
- **Dependencies:** SOC-001, SOC-002
- **Required change:** Defer to package-first or skip the channel for V1; record the decision rather than leaving an empty destination.
- **Owner decision or credential:** D-31 (= gate #3)
- **Acceptance test IDs:** AT-SOC-007-1 the channel state is explicit (live / package-only / out of scope) in the UI and the ledger
- **Release milestone:** V1-M5 Acceptance and handover

### SOC-008 - Implement safe scheduling and channel-specific automation

- **Priority:** P0
- **Existing module:** Safe scheduling and channel-specific automation
- **Relevant source files:** lexbrief/distribute/controls.py; lexbrief/studio/schedules.py; lexbrief/studio/publishing.py; lexbrief/distribute_cli.py; lexbrief/ship.py (via distribute/ship.py)
- **Existing classes and functions:** controls: MASTER='*', state, is_paused, check, gate (raises DistributionError kind='paused'), pause, resume, set_automatic(confirm=...), PAUSE_MESSAGE; schedules: create_schedule, next_occurrence, missed_occurrences, run_due_schedules, set_enabled
- **Routes / API endpoints:** POST /studio/schedules/create|<id>/toggle|due (studio/web.py:1867, :1899, :1929); /studio/api/schedules* (api.py:2368-2435); POST /publishing/scheduler/run, /publishing/queue/run (api.py:1502, :1522)
- **Database tables and fields:** publish_controls (6 rows, automatic DEFAULT 0); schedules (0 rows)
- **Background workers / scheduled operations:** publish.dispatch job kind; run_due_schedules
- **Existing tests:** test_distribute_controls*/test_schedules*/test_publishing.py
- **Actual implementation status:** working with limitations
- **Evidence:** The safety design is genuinely good: one decision point every outbound path asks, automatic publishing is off by default and turning it on requires --i-understand plus --reason, and pause holds rather than deletes. Limitation: with 0 verified connectors there is nothing legitimate to schedule yet, and cadence is daily-only (OPS-003).
- **Missing functionality:** Timezone-safe schedule rows, per-channel window rules, and a pre-flight check that refuses scheduling through an unverified connector.
- **Dependencies:** SOC-002, SOC-003, SOC-004, SOC-006, SOC-007
- **Required change:** Add the pre-flight connector check and multi-day cadence once SOC-001/SOC-003 are resolved.
- **Owner decision or credential:** D-14, D-19, D-26, D-27
- **Acceptance test IDs:** AT-SOC-008-1 pause blocks every enabled route in a live test; AT-SOC-008-2 an unverified connector cannot be scheduled; AT-SOC-008-3 enabling automatic publishing is audited with its reason
- **Release milestone:** V1-M4 Presence live

### SOC-009 - Implement channel profile consistency monitoring

- **Priority:** P2
- **Existing module:** Channel profile consistency monitoring (absent)
- **Relevant source files:** none. Census: profile_consistency / handle_drift / bio_ / profile_audit return only one unrelated prose hit in lexbrief/content/backfill.py:224
- **Existing classes and functions:** none
- **Routes / API endpoints:** none
- **Database tables and fields:** none
- **Background workers / scheduled operations:** none
- **Existing tests:** none
- **Actual implementation status:** not implemented
- **Evidence:** Register SOC-009 asks for drift detection across handle/bio/link on each channel. Nothing compares anything across channels; there is no stored snapshot of a channel profile.
- **Missing functionality:** Profile snapshot entity, periodic fetch (where an API permits), drift report, owner notification.
- **Dependencies:** BRAND-001, SOC-001
- **Required change:** Add snapshot + comparison for channels that expose profile reads; mark the rest as manual-check items in the runbook.
- **Owner decision or credential:** D-12, D-26, D-27
- **Acceptance test IDs:** AT-SOC-009-1 a changed bio or handle is detected and reported; AT-SOC-009-2 channels without read access are shown as manual, never as clean
- **Release milestone:** V1-M5 Acceptance and handover

### PR-001 - Define the personal PR operating policy

- **Priority:** P0
- **Existing module:** Personal PR operating policy (absent)
- **Relevant source files:** no module. Nearest: lexbrief/policy.py; lexbrief/incidents.py; docs/PERSONAL_BRAND_PLATFORM_PLAN.md §8
- **Existing classes and functions:** none
- **Routes / API endpoints:** none
- **Database tables and fields:** none
- **Background workers / scheduled operations:** none
- **Existing tests:** none
- **Actual implementation status:** not implemented
- **Evidence:** R-11: keyword and module census found no PR policy surface — no positioning statement record, no target-outlet list, no spokesperson rules, no opportunity-handling policy.
- **Missing functionality:** The whole operating policy: voice-owner boundary, what the system may respond to, what only the owner may answer, escalation paths.
- **Dependencies:** BRAND-007, GOV-005
- **Required change:** Author as policy rows consumed by the editorial gate, not as prose only.
- **Owner decision or credential:** D-13, D-54
- **Acceptance test IDs:** AT-PR-001-1 the policy is machine-readable where it gates behaviour; AT-PR-001-2 outreach/opportunity handling is owner-only by enforcement, not convention
- **Release milestone:** V1-M4 Presence live

### PR-002 - Build public mention and identity monitoring

- **Priority:** P1
- **Existing module:** Public mention and identity monitoring (absent)
- **Relevant source files:** lexbrief/watchlists.py (legal instruments only); lexbrief/scraper/*
- **Existing classes and functions:** no owner-identity matcher
- **Routes / API endpoints:** none
- **Database tables and fields:** no identity/mention table
- **Background workers / scheduled operations:** none
- **Existing tests:** test_watchlists* (legal only)
- **Actual implementation status:** not implemented
- **Evidence:** Verified: no code tracks mentions of the owner, his handles, his domain or his projects. The dependency chain MON-004 -> PR-002 is unbuilt at both ends.
- **Missing functionality:** Identity watchlist, mention capture, sentiment/relevance triage, owner-visible queue.
- **Dependencies:** SOC-001, GOV-007
- **Required change:** Extend watchlists to identity variants; route hits into an approvals queue; never auto-respond.
- **Owner decision or credential:** D-17, D-53
- **Acceptance test IDs:** AT-PR-002-1 a synthetic mention is captured with source and timestamp; AT-PR-002-2 no automatic reply exists (census); AT-PR-002-3 noise exclusions work
- **Release milestone:** V1-M4 Presence live

### PR-003 - Create professional opportunity discovery

- **Priority:** P2
- **Existing module:** Professional opportunity discovery (absent)
- **Relevant source files:** none
- **Existing classes and functions:** none
- **Routes / API endpoints:** none
- **Database tables and fields:** none
- **Background workers / scheduled operations:** none
- **Existing tests:** none
- **Actual implementation status:** not implemented
- **Evidence:** No opportunity entity exists (speaking, interview, collaboration, contribution). Register PR-003 is P2 for that reason — it depends on monitoring and evidence registers that do not exist.
- **Missing functionality:** Opportunity record, source, relevance score, owner decision state, response draft.
- **Dependencies:** BRAND-005, MON-002
- **Required change:** Small new entity + queue view; every response remains owner-approved (master goal G3).
- **Owner decision or credential:** D-54
- **Acceptance test IDs:** AT-PR-003-1 an opportunity can be recorded and dispositioned; AT-PR-003-2 no outreach is sent automatically
- **Release milestone:** V1-M5 Acceptance and handover

### PR-004 - Create announcements and milestone communications

- **Priority:** P1
- **Existing module:** Announcements and milestone communications (absent)
- **Relevant source files:** none; drafts pipeline only
- **Existing classes and functions:** no milestone generator; census: 'milestone' appears once, in a fixture
- **Routes / API endpoints:** none
- **Database tables and fields:** none
- **Background workers / scheduled operations:** none
- **Existing tests:** none
- **Actual implementation status:** not implemented
- **Evidence:** R-11. Announcements depend on the personal evidence register (BRAND-005) because any milestone statement asserts a real fact about the owner; that register does not exist, so an announcement generator would be an invention engine.
- **Missing functionality:** Milestone record tied to BRAND-005 evidence; approved wording templates; channel-specific announcement variants.
- **Dependencies:** BRAND-005, CNT-005, WEB-003
- **Required change:** Build after BRAND-005; require evidence status before an announcement draft may leave drafting.
- **Owner decision or credential:** D-11, D-07
- **Acceptance test IDs:** AT-PR-004-1 no announcement draft can assert an unverified achievement; AT-PR-004-2 an announcement renders correctly per channel; AT-PR-004-3 each use is logged against the fact
- **Release milestone:** V1-M4 Presence live

### PR-005 - Create reputation incident and correction workflow

- **Priority:** P1
- **Existing module:** Reputation incident and correction workflow
- **Relevant source files:** lexbrief/incidents.py; lexbrief/website.py (static corrections policy page); lexbrief/distribute/store.py
- **Existing classes and functions:** incident lifecycle (the only substantial PR-family implementation found)
- **Routes / API endpoints:** incidents views in Studio operations; no dedicated route census performed for corrections
- **Database tables and fields:** incidents; NO corrections table
- **Background workers / scheduled operations:** none
- **Existing tests:** test_incidents*
- **Actual implementation status:** partially implemented
- **Evidence:** Incident capture exists. Corrections do not: website.py renders a corrections policy that asserts 'corrections are noted on the article with the date' while no table or code implements it (R-18) — a documented promise with no behaviour behind it, which is a credibility risk on a law-facing site.
- **Missing functionality:** Correction entity bound to a published item version, public note rendering, retraction path, channel-level notification to the owner.
- **Dependencies:** PR-001, SOC-002, WEB-004
- **Required change:** Add the corrections artefact and render it; wire incident -> correction -> re-publication approval.
- **Owner decision or credential:** D-25, D-53
- **Acceptance test IDs:** AT-PR-005-1 a correction appears on the published page; AT-PR-005-2 a retraction is recorded and gated; AT-PR-005-3 the policy page claim matches real behaviour
- **Release milestone:** V1-M4 Presence live

### AN-001 - Define the personal-brand KPI framework

- **Priority:** P0
- **Existing module:** KPI framework for personal brand
- **Relevant source files:** lexbrief/analytics/*; lexbrief/analytics_cli.py; lexbrief/studio/goals*; lexbrief/analytics/learning.py; lexbrief/analytics/visibility.py
- **Existing classes and functions:** ensure_metric_definitions — **never called at startup**; goal/KPI CRUD
- **Routes / API endpoints:** /studio/goals; /studio/analytics
- **Database tables and fields:** metric_definitions (0 rows); performance/goal rows
- **Background workers / scheduled operations:** none populates metrics
- **Existing tests:** test_analytics*; test_goals*
- **Actual implementation status:** partially implemented
- **Evidence:** R-14: the measurement layer is structurally complete but empty — metric_definitions has 0 rows because the seeding function is never invoked, and there is no owner-defined quality-of-presence KPI set (the register explicitly rejects follower/reach counts as targets).
- **Missing functionality:** Seeding call, owner-approved KPI definitions, a quality-first metric set (authority, citation correctness, consistency, opportunity count).
- **Dependencies:** GOV-002, SOC-001
- **Required change:** Call the seeder at startup, add the personal-brand KPI set, and label every imported metric as measured or owner-reported.
- **Owner decision or credential:** D-49, D-50
- **Acceptance test IDs:** AT-AN-001-1 metric definitions exist and are readable in the UI; AT-AN-001-2 each KPI has a definition, source and cadence; AT-AN-001-3 vanity proxies are not used as targets
- **Release milestone:** V1-M4 Presence live

### AN-002 - Connect analytics sources and manual imports

- **Priority:** P1
- **Existing module:** Analytics source connections and manual import
- **Relevant source files:** lexbrief/analytics/searchconsole.py; lexbrief/analytics/*; lexbrief/providers/catalogue.py:487
- **Existing classes and functions:** authorize/properties/collect/readiness; SITES_URL, QUERY_URL, SCOPES=webmasters.readonly, TOKEN_FILENAME=search_console_oauth.json
- **Routes / API endpoints:** CLI `analytics search-console`; Studio analytics import view
- **Database tables and fields:** analytics observations; source rows
- **Background workers / scheduled operations:** collect step is not scheduled
- **Existing tests:** test_analytics* including searchconsole mock cases
- **Actual implementation status:** configuration-dependent
- **Evidence:** Provider row needs env:LEXBRIEF_GSC_CREDENTIALS which is unset, and no platform returns data on this installation. Manual import path exists in tests only — no operator-visible entry form was found.
- **Missing functionality:** Live source connection; a simple manual-entry route for owner-reported numbers per channel; import provenance labels.
- **Dependencies:** SOC-003, SOC-004, WEB-005
- **Required change:** Connect GSC when the site exists (D-32); add a manual observation form with actor/date/source fields.
- **Owner decision or credential:** D-49, D-32
- **Acceptance test IDs:** AT-AN-002-1 one connected source returns data or the absence is stated; AT-AN-002-2 manual observations are labelled owner-reported; AT-AN-002-3 no metric mixes measured and reported values silently
- **Release milestone:** V1-M4 Presence live

### AN-003 - Build the weekly and monthly performance review

- **Priority:** P1
- **Existing module:** Weekly and monthly performance review
- **Relevant source files:** lexbrief/analytics_cli.py; lexbrief/studio/reports*; lexbrief/eic.py
- **Existing classes and functions:** report KINDS = ('daily','weekly','window') — **no monthly kind**
- **Routes / API endpoints:** /studio/analytics; CLI report verbs
- **Database tables and fields:** reports; performance rows
- **Background workers / scheduled operations:** daily cycle only (cadence is daily-only — OPS-003)
- **Existing tests:** test_reports*; test_analytics_cli*
- **Actual implementation status:** partially implemented
- **Evidence:** Weekly reports are producible; monthly is not expressible as a report kind, which is exactly the period the brand review needs. With 0 analytics rows, neither period has anything to report on.
- **Missing functionality:** Monthly aggregation, review narrative, comparison against KPI targets, backlog-aware caveats.
- **Dependencies:** AN-001, AN-002
- **Required change:** Add a monthly kind, build the review template around the owner's KPI set, and gate claims on measured data only.
- **Owner decision or credential:** D-50, D-51
- **Acceptance test IDs:** AT-AN-003-1 a weekly and a monthly review can be generated; AT-AN-003-2 each states data coverage and gaps; AT-AN-003-3 no unmeasured figure appears
- **Release milestone:** V1-M4 Presence live

### AN-004 - Implement editorial experiments and controlled learning

- **Priority:** P2
- **Existing module:** Editorial experiments and controlled learning
- **Relevant source files:** lexbrief/analytics/learning.py; lexbrief/analytics/ml.py; lexbrief/studio/scoring.py
- **Existing classes and functions:** learning/visibility helpers; scoring weights
- **Routes / API endpoints:** /studio/performance
- **Database tables and fields:** no experiments table
- **Background workers / scheduled operations:** none
- **Existing tests:** test_analytics_learning* (if present — unverified which tests cover ml.py)
- **Actual implementation status:** not implemented
- **Evidence:** There is no experiment entity: nothing records a hypothesis, a variant, a start/end date, or an outcome. Learning today is implicit weight tuning in code, which cannot be audited or reversed.
- **Missing functionality:** Experiment record, controlled assignment, minimum-sample guard, and a conclusion field the owner approves.
- **Dependencies:** AN-003, BRAND-004
- **Required change:** Add a small experiments table + view; require a stated hypothesis and an owner-approved conclusion.
- **Owner decision or credential:** D-50, D-10
- **Acceptance test IDs:** AT-AN-004-1 an experiment records hypothesis and outcome; AT-AN-004-2 a conclusion cannot be drawn below the sample guard; AT-AN-004-3 weight changes trace to an experiment
- **Release milestone:** V1-M5 Acceptance and handover

### AN-005 - Create a personal digital presence health report

- **Priority:** P1
- **Existing module:** Digital-presence health report
- **Relevant source files:** lexbrief/analytics/*; lexbrief/studio/performance*; lexbrief/website.py site_audit; lexbrief/distribute/credentials.py
- **Existing classes and functions:** site_audit (website.py:1887); readiness/credential presence checks; performance views
- **Routes / API endpoints:** /studio/performance; /studio/analytics; /studio/goals
- **Database tables and fields:** site pages; publications; analytics observations
- **Background workers / scheduled operations:** audit on demand, not scheduled
- **Existing tests:** test_website*/test_r7_website*; test_admin_distribute.py
- **Actual implementation status:** partially implemented
- **Evidence:** The three component audits exist separately (site audit, connector readiness, performance) but nothing composes them into one presence-health view, and each is currently running against empty data.
- **Missing functionality:** One health report combining consistency, cadence, coverage, verification state and measurement gaps.
- **Dependencies:** SOC-002, WEB-005, AN-002
- **Required change:** Compose the existing pieces into a health view with explicit 'no data' states rather than zeros.
- **Owner decision or credential:** D-49, D-50
- **Acceptance test IDs:** AT-AN-005-1 the report renders with all sources empty without inventing values; AT-AN-005-2 each section names its data source; AT-AN-005-3 a gap is shown as a gap
- **Release milestone:** V1-M4 Presence live

### AI-001 - Audit and reuse the existing AI gateway

- **Priority:** P0
- **Existing module:** AI gateway (single, reused)
- **Relevant source files:** lexbrief/ai/gateway.py; lexbrief/ai/*; lexbrief/config.py; lexbrief/budget.py; lexbrief/providers/catalogue.py; lexbrief/providers/checks.py
- **Existing classes and functions:** ModelGateway (one gateway only — no second gateway was created by this audit); provider probe/check_all; local Ollama route
- **Routes / API endpoints:** Studio provider/settings pages; /studio/api/providers*
- **Database tables and fields:** model_usage/ledger rows; model_prices (3 rows); provider state rows (19 counted in the provider-state probe)
- **Background workers / scheduled operations:** every model.extraction job runs through the gateway; one call at a time enforced by the RAM headroom gate
- **Existing tests:** test_ai_gateway*; provider check tests; test_providers*
- **Actual implementation status:** working with limitations
- **Evidence:** Audited read-only 2026-12-19: gateway is the single inference path; local route responds; cloud adapter is ready and mock-tested but has never made a live call on this machine (OWNER_ACTIONS #1 pending). No paid call was made during this audit.
- **Missing functionality:** Live cloud path unverified; model_prices covers only 3 rows so most provider/model pairs cannot be cost-accounted; prompt-version capture per call is string-based only.
- **Dependencies:** GOV-002
- **Required change:** Keep this gateway as the only one. Add price/FX rows for the approved model, record prompt version and data classification on every call.
- **Owner decision or credential:** D-37 (keys + price rows), D-38 (budget)
- **Acceptance test IDs:** AT-AI-001-1 every model call records provider, model, prompt version, usage, task, latency, status and cost; AT-AI-001-2 a call with missing price/FX data is refused; AT-AI-001-3 no second gateway exists (import census)
- **Release milestone:** V1-M1 Dependable operation

### AI-002 - Create task-based model profiles

- **Priority:** P1
- **Existing module:** Model profiles per task (absent)
- **Relevant source files:** lexbrief/config.py:29 (MODEL = 'deepseek-r1:latest'); lexbrief/agents.py (AGENT_SPECS)
- **Existing classes and functions:** all nine agent specs inherit the same default model; no profile layer selects a model per task class
- **Routes / API endpoints:** none
- **Database tables and fields:** no model_profiles table
- **Background workers / scheduled operations:** newsroom stages all call the same default
- **Existing tests:** none for profile selection
- **Actual implementation status:** not implemented
- **Evidence:** Verified by reading config.py and agents.py: the identical default applies to all nine specialists, so task-based routing (cheap model for extraction, strong model for synthesis) does not exist.
- **Missing functionality:** Profile definition per task class, cost ceiling per task, fallback rules, and the UI to inspect what a task will use before it runs.
- **Dependencies:** AI-001
- **Required change:** Introduce a profile table/constants mapping task->model, enforced in the gateway, with the budget check applied at profile level.
- **Owner decision or credential:** D-37, D-39
- **Acceptance test IDs:** AT-AI-002-1 a cheap task uses the cheap profile; AT-AI-002-2 profile choice is visible pre-run; AT-AI-002-3 exceeding the per-task ceiling is refused and audited
- **Release milestone:** V1-M4 Presence live

### AI-003 - Add privacy-aware prompt construction

- **Priority:** P0
- **Existing module:** Privacy-aware prompt construction
- **Relevant source files:** lexbrief/ai/gateway.py; lexbrief/passages.py; lexbrief/retrieval.py; lexbrief/distribute/http.py (redact); lexbrief/studio/secrets.py
- **Existing classes and functions:** passage selection/retrieval top-k; http.redact/mask_literals; secret retrieval never inlined
- **Routes / API endpoints:** n/a
- **Database tables and fields:** retrieval passages; no classification column
- **Background workers / scheduled operations:** n/a
- **Existing tests:** test_retrieval*; test_passages*; test_distribute_http* redaction
- **Actual implementation status:** partially implemented
- **Evidence:** Retrieval is passage-scoped rather than database-scoped, which satisfies 'do not upload the whole local database' by construction. What is missing is the policy layer: no data-classification tag is recorded per request and no pre-transmission check refuses disallowed classes (R-15/GOV-007).
- **Missing functionality:** Classification field on outbound requests; per-provider allow-list; credential-stripping assertion; injection boundary for external text.
- **Dependencies:** AI-001, GOV-007
- **Required change:** Add a classification argument to the gateway call path, persist it with the usage row, and refuse transmission of classes the owner has not allowed.
- **Owner decision or credential:** D-40, D-37
- **Acceptance test IDs:** AT-AI-003-1 a disallowed class cannot be transmitted (negative test); AT-AI-003-2 classification is persisted for every call; AT-AI-003-3 a credential in prompt text is detected and blocked
- **Release milestone:** V1-M1 Dependable operation

### AI-004 - Implement cost estimation and actual cost reconciliation

- **Priority:** P0
- **Existing module:** Cost estimation and reconciliation
- **Relevant source files:** lexbrief/budget.py:43-47; lexbrief/ai/gateway.py; lexbrief/model prices rows; lexbrief/hosting_costs.py; lexbrief/analytics/*
- **Existing classes and functions:** BUDGET_INR=1000.0, WARN_INR=640.0, AUTOMATION_STOP_INR=800.0, OWNER_RESERVE_INR=200.0, HOSTING_INR=500.0 — verified unchanged; ledger accumulation + hard-stop check
- **Routes / API endpoints:** budget/spend views in Studio settings
- **Database tables and fields:** model_usage; model_prices (3 rows); hosting cost ledger
- **Background workers / scheduled operations:** automation refuses to start new model work past the stop threshold
- **Existing tests:** test_budget*; test_ledger*/cost tests
- **Actual implementation status:** working with limitations
- **Evidence:** Budget enforcement is real and deterministic and no agent can alter it (PROTECTED_SCOPES contains budget.override). Limitation measured in this audit: only 3 price rows, so estimate coverage is narrow, and there is no reconciliation step against provider-side spend.
- **Missing functionality:** Actual-versus-estimated reconciliation; monthly report of spend against the four thresholds; alerting when the reserve would be breached.
- **Dependencies:** AI-001, GOV-005
- **Required change:** Add price rows with the owner's model choice; add a monthly reconciliation view; keep the stop as a hard refusal.
- **Owner decision or credential:** D-37, D-38
- **Acceptance test IDs:** AT-AI-004-1 estimate and actual recorded per call where the provider reports usage; AT-AI-004-2 a paid call with missing price data is refused; AT-AI-004-3 the hard stop triggers at the documented value; AT-AI-004-4 no agent path can change a constant
- **Release milestone:** V1-M1 Dependable operation

### AI-005 - Implement prompt and output schema registry

- **Priority:** P1
- **Existing module:** Prompt and output schema registry (absent)
- **Relevant source files:** lexbrief/eic.py; lexbrief/legal_brief.py; lexbrief/studio/newsroom.py; lexbrief/qc.py (prompt version string constants)
- **Existing classes and functions:** hard-coded constants found: extract-v3, brief-v3, eic-v1, newsroom-v1
- **Routes / API endpoints:** none
- **Database tables and fields:** NO prompts table; NO schemas table
- **Background workers / scheduled operations:** n/a
- **Existing tests:** none assert prompt version persistence
- **Actual implementation status:** partially implemented
- **Evidence:** Versioning exists only as literals in source. Nothing persists which prompt version produced a stored artefact, so a bad prompt cannot be rolled back or attributed, and AI-007 cannot compare versions.
- **Missing functionality:** Registry table (name, version, text, schema, status, approver); usage recording against artefacts; output-schema validation on save.
- **Dependencies:** AI-002
- **Required change:** Extract the constants into a versioned registry, store the version with every generated row, validate outputs against declared schemas.
- **Owner decision or credential:** D-39
- **Acceptance test IDs:** AT-AI-005-1 every generated artefact cites a prompt version; AT-AI-005-2 an output violating its schema is rejected before save; AT-AI-005-3 reverting a version is possible and audited
- **Release milestone:** V1-M4 Presence live

### AI-006 - Implement controlled agent orchestration

- **Priority:** P1
- **Existing module:** Controlled agent orchestration
- **Relevant source files:** lexbrief/agents.py; lexbrief/orchestrator.py; lexbrief/studio/workflow.py; lexbrief/studio/newsroom.py; lexbrief/policy.py
- **Existing classes and functions:** AGENT_SPECS (9); KNOWN_SCOPES (16); PROTECTED_SCOPES (5); orchestrator run/lease/stage execution
- **Routes / API endpoints:** /studio/operations; /studio/api/runs*; desktop Control Centre run actions
- **Database tables and fields:** agents/agent_runs; jobs; runlog; audit chain
- **Background workers / scheduled operations:** orchestrator drives the newsroom cycle; job lease + retry
- **Existing tests:** test_orchestrator*; test_agents*; test_studio_operations*; test_r10_desktop.py
- **Actual implementation status:** working with limitations
- **Evidence:** One master orchestrator with bounded specialists is the actual architecture — no unrestricted autonomous agents. Two concrete faults found: a duplicate `from lexbrief import console_guard` at orchestrator.py:44 and :46 (real defect, trivial fix), and a stale docstring in studio/workflow.py claiming executor="not_implemented" while studio/newsroom.py supplies a live executor. Also the last run terminated `partial` with a lost failure reason (R-07).
- **Missing functionality:** Per-stage input/output schema enforcement, persisted stage result validation, and a guarantee that no stage can report success merely because it was scheduled.
- **Dependencies:** AI-001, AI-005, GOV-006
- **Required change:** Remove the duplicate import; fix the stale docstring; add schema validation and success-assertion checks per stage; propagate failure reasons into the run record.
- **Owner decision or credential:** D-14 (authority matrix), D-39
- **Acceptance test IDs:** AT-AI-006-1 every stage has an executor and a persisted observable result; AT-AI-006-2 a stage cannot claim success without evidence; AT-AI-006-3 no agent can widen its own scope (negative test); AT-AI-006-4 a failed stage surfaces a reason
- **Release milestone:** V1-M1 Dependable operation

### AI-007 - Build model and workflow evaluation tests

- **Priority:** P0
- **Existing module:** Model and workflow evaluation
- **Relevant source files:** lexbrief/evaluation.py; lexbrief/evaluation_cli.py; lexbrief/*_eval.py (expert_eval, legal_eval, qc_eval, retrieval_eval, website_eval, desktop_eval, connector_eval, hardening_eval); docs/MODEL_BENCHMARK_PLAN.md
- **Existing classes and functions:** golden-set evaluation harnesses per domain
- **Routes / API endpoints:** n/a (CLI)
- **Database tables and fields:** evaluation artefacts under docs/evidence/r*
- **Background workers / scheduled operations:** n/a
- **Existing tests:** gate-critical evaluation files inside the R11 73-file set
- **Actual implementation status:** working with limitations
- **Evidence:** A real evaluation discipline exists (R1 stored gate: 3,556 passed / 1 allow-listed skip / 0 failed; eval harnesses per domain). But every golden set is law/newsroom-shaped; there is no evaluation set for the other four pillars or for voice-rubric quality, and legacy tasks #70/#131/#132 (final/golden evaluation) remain unreconciled per OWNER_ACTIONS hygiene.
- **Missing functionality:** Cross-pillar golden sets; a personal-brand quality rubric as an eval target; regression baselines after any prompt change (depends on AI-005).
- **Dependencies:** RES-002, CNT-002, AI-005
- **Required change:** Build per-pillar evaluation sets from owner-approved exemplars and wire them into the release checklist.
- **Owner decision or credential:** D-10 (exemplar corpus), D-39
- **Acceptance test IDs:** AT-AI-007-1 each pillar has a scored evaluation set; AT-AI-007-2 a prompt change that regresses the set blocks the gate; AT-AI-007-3 results are stored as evidence, not asserted in prose
- **Release milestone:** V1-M4 Presence live

### OPS-001 - Complete security and access-control review

- **Priority:** P0
- **Existing module:** Security and access control
- **Relevant source files:** lexbrief/hardening.py; lexbrief/studio/secrets.py (DPAPI); lexbrief/privatefile.py; lexbrief/admin_cli.py; lexbrief/startup.py; docs/RUNBOOK.md
- **Existing classes and functions:** posture checks (12 measured in this audit); ACL inspection; secret backend selection
- **Routes / API endpoints:** Studio secrets panel; admin_cli status; /studio/settings
- **Database tables and fields:** audit chain; control rows
- **Background workers / scheduled operations:** n/a
- **Existing tests:** test_hardening*; test_secrets*; test_admin_cli*
- **Actual implementation status:** working with limitations
- **Evidence:** Fresh posture run 2026-12-19: 12 checks, warnings retained rather than edited away. Findings carried: R-04 `data/` ACL is inherited and writable by the owner's other accounts; admin.json is plaintext-but-ACL-protected (distinct from the DPAPI vault); R-23 the brochure's 'TOTP off' claim conflicts with live config and is recorded as a documentation conflict, not resolved by assertion.
- **Missing functionality:** Completed owner ACL decision (protect --parent), TOTP/recovery-code state verification (verification gap V-07), an owner-reviewed access matrix, and the live-root test-isolation sentinel that closes risk R-28.
- **Dependencies:** GOV-004
- **Required change:** Execute the owner-approved ACL change, re-measure posture, verify TOTP/recovery handling read-only, record before/after, and add the gate-critical assertion that no test resolves to DEFAULT_DATA_ROOT (R-28).
- **Owner decision or credential:** D-04, D-40
- **Acceptance test IDs:** AT-OPS-001-1 posture re-measured with each remaining warning named + dated; AT-OPS-001-2 no secret value in Git or logs (grep census); AT-OPS-001-3 access matrix signed; AT-OPS-001-4 a gate-critical test proves no test session resolves to DEFAULT_DATA_ROOT (R-28)
- **Release milestone:** V1-M1 Dependable operation

### OPS-002 - Implement robust queue, retry and notification operations

- **Priority:** P0
- **Existing module:** Queue, retry and notification operations
- **Relevant source files:** lexbrief/workqueue.py; lexbrief/jobs.py; lexbrief/worker.py; lexbrief/locks.py; lexbrief/notifications.py; lexbrief/runlog.py; lexbrief/observability.py
- **Existing classes and functions:** JobStore lease/retry/cancel/disposition; run_due; headroom gate LEXBRIEF_MIN_FREE_RAM_MB
- **Routes / API endpoints:** POST /publishing/queue/run; /publishing/scheduler/run; desktop job.cancel
- **Database tables and fields:** jobs (49 deferred, 1 queued); runs; runlog
- **Background workers / scheduled operations:** NO worker process was running during this audit (R-02)
- **Existing tests:** test_workqueue*; test_jobs*; test_worker*
- **Actual implementation status:** working with limitations
- **Evidence:** Mechanisms are implemented and idempotent-safe in tests, but operationally breached: oldest open job 189.74 h, deferral reason recorded as free-RAM-below-headroom, and the last newsroom run ended `partial` with the failure reason lost (R-07). Throughput measured 539-612 s per run.
- **Missing functionality:** Live disposition of the backlog; retry-exhaustion surfacing; a notification path the operator actually sees; degraded-mode signalling.
- **Dependencies:** GOV-004, AI-006
- **Required change:** Run the owner-approved disposition, add failure-reason persistence, wire notifications to the operator surface, then re-measure SLOs.
- **Owner decision or credential:** D-02 (= gate #14), D-19
- **Acceptance test IDs:** AT-OPS-002-1 zero unexplained stale jobs; AT-OPS-002-2 a retried job records attempt history; AT-OPS-002-3 an operator-visible alert fires on exhaustion; AT-OPS-002-4 queue SLO met
- **Release milestone:** V1-M1 Dependable operation

### OPS-003 - Define the daily and weekly operator runbooks

- **Priority:** P1
- **Existing module:** Operator runbooks and scheduling
- **Relevant source files:** docs/RUNBOOK.md; docs/operations/*; lexbrief/maintenance.py; lexbrief/power/*; lexbrief/startup.py
- **Existing classes and functions:** manual daily/weekly operator steps; ScheduleType.EVERY = ('daily',)
- **Routes / API endpoints:** /studio/operations; POST /studio/schedules/create|<id>/toggle|due
- **Database tables and fields:** schedules (0 rows); windows task registry (2 tasks)
- **Background workers / scheduled operations:** 2 Windows scheduled tasks; the application does not see them (R-06)
- **Existing tests:** test_maintenance*; test_r10_desktop.py operations cases
- **Actual implementation status:** partially implemented
- **Evidence:** A runbook exists for R11 operations, but cadence is daily-only in code and the two schedulers are disconnected from each other, so 'weekly' operator rituals (EDT-006, AN-003) cannot be expressed as an in-app schedule.
- **Missing functionality:** Weekly cadence support; one scheduler view; personal-brand specific steps (approve drafts, review digest, check postings).
- **Dependencies:** GOV-002, GOV-004
- **Required change:** Extend allowed cadences, surface Windows-task state inside the app, and rewrite the runbook around the personal-brand daily loop.
- **Owner decision or credential:** D-19, D-23
- **Acceptance test IDs:** AT-OPS-003-1 a weekly schedule can be created and fires; AT-OPS-003-2 one screen shows every scheduled thing and its last result; AT-OPS-003-3 runbook steps verified against the live app
- **Release milestone:** V1-M1 Dependable operation

### OPS-004 - Implement privacy and data-retention controls

- **Priority:** P1
- **Existing module:** Privacy and data-retention controls
- **Relevant source files:** lexbrief/newsletter.py; lexbrief/privatefile.py; lexbrief/maintenance.py; lexbrief/storage/*
- **Existing classes and functions:** newsletter.delete_subscriber/unsubscribe_by_token; no retention sweep function found
- **Routes / API endpoints:** /studio/settings; newsletter routes
- **Database tables and fields:** newsletter_subscribers; newsletter_events; sources/articles corpus
- **Background workers / scheduled operations:** no retention job exists in the schedule
- **Existing tests:** test_r7_newsletter_dns.py
- **Actual implementation status:** partially implemented
- **Evidence:** R-15: deletion is implemented for subscribers only; corpus retention and expiry are unimplemented, and no scheduled sweep exists. GOV-007 acceptance ('each data class has a retention rule') therefore fails for the largest data class — fetched source material.
- **Missing functionality:** Retention rules per class, a scheduled purge with audit entries, deletion export/proof, incident-handling procedure.
- **Dependencies:** AI-003, GOV-007
- **Required change:** Add a retention policy table + sweep job + audit log; implement deletion proof for owner-requested erasure.
- **Owner decision or credential:** D-47, D-40
- **Acceptance test IDs:** AT-OPS-004-1 each class has an enforced retention rule; AT-OPS-004-2 a purge run is audited and reversible only from backup; AT-OPS-004-3 a deletion request produces evidence
- **Release milestone:** V1-M1 Dependable operation

### OPS-005 - Create disaster recovery and continuity procedures

- **Priority:** P0
- **Existing module:** Backup, restore and continuity
- **Relevant source files:** lexbrief/backup.py; lexbrief/restore.py; lexbrief/restore_cli.py; lexbrief/offsite.py; scripts/restore.cmd; scripts/backup.cmd
- **Existing classes and functions:** create/verify backup; restore drill with temp target; offsite adapter (stand-in only)
- **Routes / API endpoints:** desktop backup/restore actions; CLI verbs
- **Database tables and fields:** backup ledger rows; restore evidence
- **Background workers / scheduled operations:** restore_drill SLO: met within 35 days, at_risk within 42
- **Existing tests:** test_backup*; test_restore*
- **Actual implementation status:** working with limitations
- **Evidence:** Fresh measurement 2026-12-19: backup freshness degraded to at_risk and there is NO off-disk copy (R-03) because no destination is configured. Restore machinery is real and test-proven; the operational habit is the gap.
- **Missing functionality:** Configured off-machine destination; scheduled drill; documented continuity procedure for the personal-brand release.
- **Dependencies:** GOV-004
- **Required change:** Configure the owner-approved destination, run a restore-to-temp proof, schedule the drill, then re-measure.
- **Owner decision or credential:** D-03, D-01
- **Acceptance test IDs:** AT-OPS-005-1 fresh backup exists; AT-OPS-005-2 restore proof to a temporary location; AT-OPS-005-3 offsite copy verified present; AT-OPS-005-4 drill scheduled
- **Release milestone:** V1-M1 Dependable operation

### OPS-006 - Define incident response and emergency pause procedures

- **Priority:** P0
- **Existing module:** Incident response and emergency pause
- **Relevant source files:** lexbrief/distribute/controls.py; lexbrief/incidents.py; lexbrief/studio/audit.py; lexbrief/studio/publishing.py
- **Existing classes and functions:** controls.is_paused/check/gate/pause/resume/set_automatic(confirm=...); incidents lifecycle; audit hash-chain
- **Routes / API endpoints:** POST pause/resume from desktop and admin panel; /studio/operations
- **Database tables and fields:** publish_controls (6 rows: '*' + 5 platforms); incidents; audit entries
- **Background workers / scheduled operations:** enforced on every outbound path (ship.py:270; instagram.py:716)
- **Existing tests:** test_distribute_controls*/test_publishing.py/test_studio_publishing.py
- **Actual implementation status:** working with limitations
- **Evidence:** The pause is genuinely enforced at the single decision point and resuming automatic publishing requires `--i-understand` plus a reason (distribute_cli.py:368-375). Weakness found in this audit (R-05): the audit hash chain currently verifies over **0 entries** — it passes vacuously, so chain integrity is unproven on real data.
- **Missing functionality:** An incident runbook for the personal brand (wrong post live, credential leak, bad citation published); a populated, exercised audit chain; correction workflow tie-in (PR-005).
- **Dependencies:** OPS-001, SOC-008
- **Required change:** Exercise the chain over real entries, write the incident runbook, and test pause-during-scheduled-publish.
- **Owner decision or credential:** D-53, D-14
- **Acceptance test IDs:** AT-OPS-006-1 pause blocks every enabled channel in a live test; AT-OPS-006-2 audit chain verifies over >0 real entries; AT-OPS-006-3 an incident is recorded with owner, action and closure
- **Release milestone:** V1-M1 Dependable operation

### REL-001 - Run end-to-end personal-brand acceptance scenarios

- **Priority:** P0
- **Existing module:** End-to-end acceptance scenarios
- **Relevant source files:** scripts/smoke_test.py; scripts/studio_acceptance.py; lexbrief/hardening.py (failure_traceability :876, e2e_traceability :899); docs/evidence/r*/gate/release_gate_evidence.{json,md}
- **Existing classes and functions:** release_checklist (:1028) engineering items: full_suite_gate, secret_scan_in_critical, restore_drill_proof, hardening_evaluation, failure_traceability, end_to_end_traceability, slo_state, security_posture + owner_signoff (:1270-1315); traceability resolves named tests (:848-853)
- **Routes / API endpoints:** CLI: `python -m lexbrief.hardening {slo|posture|checklist|status|signoff}` (main :1402, signoff flags :1415-1423)
- **Database tables and fields:** n/a (evidence files under docs/evidence/r11, DEFAULT_EVIDENCE_DIR :77)
- **Background workers / scheduled operations:** n/a
- **Existing tests:** test_r11_hardening (25), test_r10_desktop (25), test_evidence_gate (13), test_phase9_restore_drill (2), plus the R11 73-file gate-critical set
- **Actual implementation status:** partially implemented
- **Evidence:** A real acceptance discipline exists (stored R11 gate: 3,557 collected / 3,556 passed / 1 allow-listed skip / 0 failed / exit 0 / 1,881.04 s) but its scenarios are newsroom/legal-shaped. None of the ten personal-brand scenarios the register asks for exists — no scenario covers a five-pillar item moving from discovery to owner-approved publication with verified evidence.
- **Missing functionality:** Personal-brand end-to-end scenarios; a desktop UI walkthrough proof (audit gap V-01 — the desktop app was not running during this audit).
- **Dependencies:** GOV-001, GOV-002, GOV-003, GOV-004, GOV-006, GOV-007, BRAND-001, BRAND-002, BRAND-003, BRAND-004, BRAND-005, BRAND-007, MON-001, MON-002, MON-003, RES-001, RES-002, RES-004, EDT-001, EDT-002, EDT-004, EDT-005, CNT-001, CNT-002, WEB-001, WEB-002, WEB-003, WEB-005, SOC-001, SOC-002, SOC-008, PR-001, AN-001, AI-001, AI-003, AI-004, AI-007, OPS-001, OPS-002, OPS-005, OPS-006
- **Required change:** Author the ten scenarios as tests tied to AT- ids and run them against the live installation after G2-G9.
- **Owner decision or credential:** D-55, D-19
- **Acceptance test IDs:** AT-REL-001-1 ten scenarios pass with artefacts; AT-REL-001-2 each names the modules it exercised; AT-REL-001-3 failures are reproducible
- **Release milestone:** V1-M5 Acceptance and handover

### REL-002 - Run a controlled pilot with real owner accounts

- **Priority:** P0
- **Existing module:** Controlled pilot with real owner accounts
- **Relevant source files:** lexbrief/distribute/ship.py; lexbrief/distribute/instagram.py; lexbrief/distribute/youtube.py; lexbrief/distribute/website.py; lexbrief/deploy.py
- **Existing classes and functions:** ship ladder in order; verify_publish (Instagram object read-back); verify_upload (YouTube); website read-back verify; deploy _default_verifier
- **Routes / API endpoints:** /distribute*, /instagram*, /youtube*; desktop actions
- **Database tables and fields:** publications (5 rows — all manual/package-era); publication_records (0); connector_health_checks (0)
- **Background workers / scheduled operations:** publish.dispatch (0 queued)
- **Existing tests:** test_distribute_* (10 files), test_deploy.py
- **Actual implementation status:** configuration-dependent
- **Evidence:** The pilot is technically ready and blocked entirely by owner accounts: the posture warning reads verbatim 'no channel connector is live-verified; publishing stays manual/ready-package', with 0 social_accounts and 0 connector rows. The five existing publication rows predate the ledger discipline and are not live-verified publications.
- **Missing functionality:** Owner authorisation for at least one channel, one real approved post, independent read-back, and a recorded verification.
- **Dependencies:** SOC-003, SOC-004, WEB-005
- **Required change:** Run the pilot on the channels the owner actually operates (Instagram and/or YouTube are the only two with real adapters), plus one website deployment.
- **Owner decision or credential:** D-26, D-27, D-33, D-35, D-55 (= gate #5/#13)
- **Acceptance test IDs:** AT-REL-002-1 at least one live publication is independently verified; AT-REL-002-2 the ledger records approval hash + verified state; AT-REL-002-3 one deliberate failure is recovered without duplication
- **Release milestone:** V1-M5 Acceptance and handover

### REL-003 - Establish the final production acceptance gate

- **Priority:** P0
- **Existing module:** Final production acceptance gate
- **Relevant source files:** lexbrief/hardening.py (release_checklist :1028, signoff_path :964, read_signoff :968, record_signoff :984, checklist_digest :1011); docs/operations/RELEASE_RUNBOOK.md §2/§4/§5/§6; OWNER_ACTIONS.md gate #13
- **Existing classes and functions:** sign-off stored at admin_root/release_signoff.json; digest-mismatch handling; owner_signoff item (:1270-1315)
- **Routes / API endpoints:** CLI signoff subcommand only, with --i-am-the-owner
- **Database tables and fields:** evidence artefacts: docs/evidence/r11/{release_gate_evidence.json, hardening_eval.json, restore_drill.json, live_db_readonly_slo.json, live_db_readonly_posture.json, checklist.json}
- **Background workers / scheduled operations:** n/a
- **Existing tests:** test_r11_hardening (25)
- **Actual implementation status:** working with limitations
- **Evidence:** The gate exists, is honest, and is currently refusing sign-off exactly as designed: measured 2026-12-18T17:33Z 7 of 8 engineering items pass, slo_state is fail, so engineering_ready is false and signoff is refused until the queue is cleared. This audit re-measured the same state on 2026-12-19 with the backlog aged to 189.74 h.
- **Missing functionality:** The V1 personal-brand acceptance criteria layered on top of the R11 engineering gate (which is what this whole programme adds).
- **Dependencies:** REL-001, REL-002, OPS-001, OPS-005
- **Required change:** After G1-G12, extend the checklist with the personal-brand acceptance items, re-measure, and let the owner sign.
- **Owner decision or credential:** D-55, D-02, D-01
- **Acceptance test IDs:** AT-REL-003-1 checklist shows all mandatory items measured, not asserted; AT-REL-003-2 owner sign-off record exists with digest match; AT-REL-003-3 rollback path documented and rehearsed
- **Release milestone:** V1-M5 Acceptance and handover

### REL-004 - Create post-launch support and maintenance schedule

- **Priority:** P1
- **Existing module:** Post-launch support and maintenance schedule
- **Relevant source files:** lexbrief/maintenance.py; lexbrief/hardening.py; docs/operations/RELEASE_RUNBOOK.md; docs/operations/SLO_AND_ALERTING.md; docs/operations/CLOUD_DEPLOYMENT_AND_RECOVERY.md; scripts/restore.cmd; scripts/status.cmd
- **Existing classes and functions:** evaluate_slos (:184, 8 SLOs incl. restore_drill at :94/:232 with 35/42-day thresholds); maintenance routines; notifications.py delivery
- **Routes / API endpoints:** CLI status.cmd; restore.cmd drill
- **Database tables and fields:** jobs; backup ledger; drill records
- **Background workers / scheduled operations:** no recurring maintenance job is registered (0 in-app schedules)
- **Existing tests:** test_maintenance (10), test_phase9_restore_drill (2)
- **Actual implementation status:** partially implemented
- **Evidence:** Documented hygiene exists in OWNER_ACTIONS ('run the drill at least monthly and before a release') and the SLO thresholds encode freshness, but there is no scheduled operator cadence inside the application — cadence is daily-only (OPS-003) and nothing is registered. Post-launch maintenance is therefore a promise in a markdown file, not a running schedule.
- **Missing functionality:** A monthly/quarterly cadence with restore drill, source-rights recheck, credential expiry check, and brand fact reconfirmation.
- **Dependencies:** REL-003
- **Required change:** Register recurring maintenance jobs once multi-cadence exists; surface each as a health item with a last-run result.
- **Owner decision or credential:** D-19, D-51
- **Acceptance test IDs:** AT-REL-004-1 each recurring maintenance job is registered and has run once; AT-REL-004-2 an overdue job is visible, not silent; AT-REL-004-3 the runbook matches observed behaviour
- **Release milestone:** V1-M5 Acceptance and handover

### REL-005 - Create owner onboarding and final handover pack

- **Priority:** P1
- **Existing module:** Owner onboarding and final handover pack
- **Relevant source files:** docs/onboarding/ (LexBrief-Onboarding-Brochure.pdf); docs/RUNBOOK.md; docs/operations/*; docs/LexBrief-User-Guide.pdf; lexbrief/desktop/* (17 destinations, controllers.py:92)
- **Existing classes and functions:** none automated — handover is documentary
- **Routes / API endpoints:** desktop Control Centre; /studio/* pages
- **Database tables and fields:** n/a
- **Background workers / scheduled operations:** n/a
- **Existing tests:** test_desktop.py, test_r10_desktop.py (25), desktop_eval.py:248
- **Actual implementation status:** partially implemented
- **Evidence:** Documentation is extensive (14 top-level docs plus 11 sub-directories) and a brochure exists — but the master goal explicitly warns that brochure metrics came from a seeded demo database, and this audit found the live installation contradicts several of its claims (R-22 13 sources, R-23 TOTP, R-25 12 pages). So an authoritative V1 operator pack does not yet exist, and the current one is partially misleading.
- **Missing functionality:** A V1 operator handbook describing the actual personal-brand daily loop, honest status of each channel, and the recovery actions the owner can take alone.
- **Dependencies:** REL-003, OPS-003
- **Required change:** Rewrite onboarding against measured behaviour; label demo material as demo; include the decision register as the owner's control surface.
- **Owner decision or credential:** D-55, D-56
- **Acceptance test IDs:** AT-REL-005-1 every handbook claim is verifiable on the live install; AT-REL-005-2 demo versus live data is labelled; AT-REL-005-3 the owner can complete a full publish cycle using the handbook alone
- **Release milestone:** V1-M5 Acceptance and handover

### FUT-001 - Business marketing and promotion workspaces

- **Priority:** FUTURE
- **Existing module:** Deferred — business marketing / multi-client workspaces
- **Relevant source files:** out of V1 scope; no code should be written
- **Existing classes and functions:** n/a
- **Routes / API endpoints:** n/a
- **Database tables and fields:** n/a
- **Background workers / scheduled operations:** n/a
- **Existing tests:** n/a
- **Actual implementation status:** deferred
- **Evidence:** Master goal A3 forbids implementing client marketing workspaces, multiple commercial brand workspaces or agency functionality in V1. Note the pre-existing product carried broader ambitions (OVERVIEW / PERSONAL_BRAND_PLATFORM_PLAN) and R11 gate #11 already defers commercial multi-tenant launch.
- **Missing functionality:** Nothing — deliberately absent. A separately approved product specification would be required first.
- **Dependencies:** REL-003
- **Required change:** Record as a future initiative in the scope register; add a guard test that no multi-tenant/agency route appears in V1.
- **Owner decision or credential:** D-56 (ratify deferral)
- **Acceptance test IDs:** AT-FUT-001-1 no client-workspace route or table is introduced in V1 (census test)
- **Release milestone:** Deferred

### FUT-002 - Autonomous outreach and engagement automation

- **Priority:** FUTURE
- **Existing module:** Deferred — autonomous outreach and engagement automation
- **Relevant source files:** out of V1 scope; existing guardrails: distribute/controls.py, studio/publishing.py, agents.py PROTECTED_SCOPES
- **Existing classes and functions:** n/a
- **Routes / API endpoints:** n/a
- **Database tables and fields:** n/a
- **Background workers / scheduled operations:** n/a
- **Existing tests:** negative census possible on current code
- **Actual implementation status:** deferred
- **Evidence:** Master goal A3/G3 prohibit likes/follows/mass comments/DM campaigns/engagement farming and unrestricted autonomous outreach. The audit found none of these exist today, which is the correct state and should stay protected by a test.
- **Missing functionality:** Nothing — deliberately absent.
- **Dependencies:** REL-003
- **Required change:** Record as future scope; keep the prohibition enforceable by a census test and by the authority matrix (D-14).
- **Owner decision or credential:** D-18, D-56
- **Acceptance test IDs:** AT-FUT-002-1 an automated-engage/DM function does not exist in V1 (census test); AT-FUT-002-2 outreach remains owner-approved end to end
- **Release milestone:** Deferred

## 6. Duplicate and overlapping implementations found (GOV-003 requirement)

These are the places where two components do the same job, which is the specific risk Part D and GOV-003 ask to be identified before new code is written. Each needs an architecture decision, not a parallel build.

| Overlap | Components | Recommended canonical |
|---|---|---|
| Publishing ledger | `distribute/store.py publications` (9 states, UNIQUE(platform,brief_id)) vs `studio/publishing.py publication_records` (7 states, idempotency_key UNIQUE, approval_hash) | `publication_records`, migrated behind an ADR |
| Source registry | `source_registry.py:166 CATALOG` (18, CLI-only) vs `scraper/registry.py:29 _MODULES` (13, used by ingestion) | `source_registry.py`, exposed through Studio |
| Channel enumeration | `store.PLATFORMS` (5) vs `connectors.CONNECTOR_CHANNELS` (7) vs desktop destinations (17 total, incl. `xthreads`, `facebook`) | one inventory table driving all three views |
| Scheduling | 2 Windows scheduled tasks vs in-app `schedules` (0 rows) | in-app schedules, with the OS task reduced to launching the app worker |
| Website/deploy | `website.py publish_release` ladder vs `deploy.py resolve_command` vs `distribute/website.py` push hook | deploy.py as the single transport, called by the ladder |
| Evidence model | `verification_reports` / `evidence_claims` (article-claim shaped) vs the required biographical evidence register (absent) | new BRAND-005 entity, referenced by both |
| Analytics collection | `analytics_cli.py` verbs vs `analytics/searchconsole.py` vs panel views | collection in `analytics/`, CLI as a thin wrapper |

## 7. Coverage assertions

- Task IDs present: **89 / 89**
- P0 rows: **44** (register states 44)
- P1 rows: **39** (register states 39)
- P2 rows: **4** (register states 4)
- FUTURE rows: **2** (register states 2)
- Rows with an empty status: **0**
- Rows asserting *verified working* without an evidence string: **0** (generator enforces this)
- Dependencies cited that are not task IDs: **0** (validated in GOAL_DEPENDENCY_GRAPH.md)

