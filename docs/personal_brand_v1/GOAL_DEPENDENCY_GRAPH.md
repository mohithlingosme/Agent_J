# LexBrief Personal Brand & PR System V1 - Goal Dependency Graph

Derived 2026-12-19 from `LexBrief_Personal_Brand_PR_System_Completion_Task_Register_v1.0.md`.
Method: every `### <ID> - <title>` card is parsed together with its `**Priority:**`, `**Dependencies:**` and `**Responsibility:**` fields, then topologically sorted. The numbers below are parser output, not manual tallies. Regenerate with `C:\Users\mohit\.qoder\tmp\lexbrief_audit\gen_graph.py`.

## 1. Part C5 validation results

| Check | Required | Measured | Result |
|---|---|---|---|
| Task IDs parsed | 89 | 89 | PASS |
| Priority split | P0 44 / P1 39 / P2 4 / Future 2 | P0 44 / P1 39 / P2 4 / FUTURE 2 | PASS |
| Task IDs per programme | 15 families | AI:7, AN:5, BRAND:7, CNT:6, EDT:6, FUT:2, GOV:7, MED:5, MON:6, OPS:6, PR:5, REL:5, RES:6, SOC:9, WEB:7 | PASS |
| Every referenced dependency exists | 0 dangling | 0 | PASS |
| No circular dependencies | 0 | 0 unresolvable | PASS - the graph is a DAG; a full topological order exists for all 89 nodes |
| Self-dependencies | 0 | 0 | PASS |
| Duplicate IDs | 0 | 0 | PASS |

Longest chain: **19 levels** (0 to 18). Tasks with no prerequisites: **1**. Tasks that transitively block the final acceptance gate REL-003: **61 of 89** - the register is effectively one programme, not 89 independent tickets.

## 2. Topological layers

A layer may start only when the tasks it depends on are accepted. Layering is sequencing, not a claim that everything in a layer is independent work.

| Layer | Count | Task IDs |
|---|---|---|
| 0 | 1 | GOV-001 |
| 1 | 3 | BRAND-001 GOV-002 GOV-005 |
| 2 | 10 | AI-001 BRAND-002 BRAND-004 BRAND-005 BRAND-006 GOV-003 GOV-004 GOV-006 GOV-007 SOC-001 |
| 3 | 13 | AI-002 AI-003 AI-004 AN-001 BRAND-003 BRAND-007 MON-001 OPS-001 OPS-003 OPS-005 PR-002 SOC-009 WEB-001 |
| 4 | 9 | AI-005 MON-002 MON-003 OPS-004 PR-001 RES-001 RES-006 WEB-002 WEB-003 |
| 5 | 6 | AI-006 MED-001 MON-004 PR-003 RES-002 WEB-006 |
| 6 | 5 | MED-005 MON-005 MON-006 OPS-002 RES-003 |
| 7 | 2 | EDT-001 RES-004 |
| 8 | 2 | EDT-002 EDT-006 |
| 9 | 4 | CNT-001 EDT-003 EDT-004 RES-005 |
| 10 | 6 | CNT-002 CNT-005 CNT-006 EDT-005 SOC-002 WEB-004 |
| 11 | 11 | AI-007 CNT-003 CNT-004 MED-002 PR-004 PR-005 SOC-003 SOC-005 SOC-006 SOC-007 WEB-005 |
| 12 | 2 | MED-003 WEB-007 |
| 13 | 2 | MED-004 SOC-004 |
| 14 | 3 | AN-002 REL-002 SOC-008 |
| 15 | 3 | AN-003 AN-005 OPS-006 |
| 16 | 2 | AN-004 REL-001 |
| 17 | 1 | REL-003 |
| 18 | 4 | FUT-001 FUT-002 REL-004 REL-005 |

## 3. Adjacency table

| ID | Priority | Layer | Depends on | Required by | Owner-gated |
|---|---|---|---|---|---|
| GOV-001 | P0 | 0 | - | BRAND-001, GOV-002, GOV-005, GOV-006, GOV-007, REL-001 | yes |
| GOV-002 | P0 | 1 | GOV-001 | AI-001, AN-001, GOV-003, GOV-004, GOV-006, GOV-007, MON-001, OPS-003, REL-001 | yes |
| GOV-003 | P0 | 2 | GOV-002 | REL-001, RES-001 | - |
| GOV-004 | P0 | 2 | GOV-002 | OPS-001, OPS-002, OPS-003, OPS-005, REL-001 | yes |
| GOV-005 | P1 | 1 | GOV-001 | AI-004, PR-001 | yes |
| GOV-006 | P0 | 2 | GOV-001, GOV-002 | AI-006, EDT-005, REL-001, SOC-003 | yes |
| GOV-007 | P0 | 2 | GOV-001, GOV-002 | AI-003, OPS-004, PR-002, REL-001, WEB-006 | yes |
| BRAND-001 | P0 | 1 | GOV-001 | BRAND-002, BRAND-003, BRAND-004, BRAND-005, BRAND-006, BRAND-007, REL-001, SOC-001, SOC-009, WEB-001 | yes |
| BRAND-002 | P0 | 2 | BRAND-001 | BRAND-003, MON-001, MON-002, REL-001, WEB-001 | yes |
| BRAND-003 | P0 | 3 | BRAND-001, BRAND-002 | REL-001 | yes |
| BRAND-004 | P0 | 2 | BRAND-001 | AN-004, BRAND-007, REL-001 | yes |
| BRAND-005 | P0 | 2 | BRAND-001 | CNT-005, PR-003, PR-004, REL-001, WEB-003 | yes |
| BRAND-006 | P1 | 2 | BRAND-001 | MED-001, WEB-002 | yes |
| BRAND-007 | P0 | 3 | BRAND-001, BRAND-004 | MON-004, PR-001, REL-001, RES-002 | yes |
| MON-001 | P0 | 3 | GOV-002, BRAND-002 | MON-002, MON-003, REL-001, RES-001, RES-006 | yes |
| MON-002 | P0 | 4 | MON-001, BRAND-002 | MON-004, MON-005, PR-003, REL-001 | - |
| MON-003 | P0 | 4 | MON-001 | MON-005, REL-001 | yes |
| MON-004 | P1 | 5 | MON-002, BRAND-007 | MON-005, MON-006 | yes |
| MON-005 | P1 | 6 | MON-002, MON-003, MON-004 | - | yes |
| MON-006 | P1 | 6 | MON-004 | EDT-001 | yes |
| RES-001 | P0 | 4 | GOV-003, MON-001 | REL-001, RES-002, RES-003 | yes |
| RES-002 | P0 | 5 | RES-001, BRAND-007 | AI-007, EDT-004, REL-001, RES-003, RES-004 | yes |
| RES-003 | P1 | 6 | RES-001, RES-002 | EDT-002, RES-004, RES-005 | - |
| RES-004 | P0 | 7 | RES-002, RES-003 | REL-001 | - |
| RES-005 | P1 | 9 | RES-003, EDT-002 | - | yes |
| RES-006 | P1 | 4 | MON-001 | CNT-006, MED-001, MED-005 | - |
| EDT-001 | P0 | 7 | MON-006 | EDT-002, EDT-006, REL-001 | yes |
| EDT-002 | P0 | 8 | EDT-001, RES-003 | CNT-001, EDT-003, EDT-004, REL-001, RES-005 | yes |
| EDT-003 | P1 | 9 | EDT-002 | CNT-002 | yes |
| EDT-004 | P0 | 9 | EDT-002, RES-002 | EDT-005, REL-001 | yes |
| EDT-005 | P0 | 10 | EDT-004, GOV-006 | REL-001 | yes |
| EDT-006 | P1 | 8 | AN-001, EDT-001 | - | yes |
| CNT-001 | P0 | 9 | EDT-002 | CNT-002, CNT-005, CNT-006, REL-001, SOC-002, WEB-004 | - |
| CNT-002 | P0 | 10 | CNT-001, EDT-003 | AI-007, CNT-003, CNT-004, MED-002, REL-001 | yes |
| CNT-003 | P1 | 11 | CNT-002, MED-001 | MED-003 | - |
| CNT-004 | P1 | 11 | CNT-002 | - | yes |
| CNT-005 | P1 | 10 | BRAND-005, CNT-001 | PR-004 | yes |
| CNT-006 | P1 | 10 | RES-006, CNT-001 | - | yes |
| MED-001 | P1 | 5 | BRAND-006, RES-006 | CNT-003, MED-002, MED-003, MED-005 | yes |
| MED-002 | P1 | 11 | MED-001, CNT-002 | - | yes |
| MED-003 | P1 | 12 | MED-001, CNT-003 | MED-004, SOC-004 | yes |
| MED-004 | P2 | 13 | MED-003 | - | yes |
| MED-005 | P1 | 6 | MED-001, RES-006 | - | - |
| WEB-001 | P0 | 3 | BRAND-001, BRAND-002 | REL-001, WEB-002, WEB-003, WEB-006 | yes |
| WEB-002 | P0 | 4 | WEB-001, BRAND-006 | REL-001, WEB-004, WEB-005 | yes |
| WEB-003 | P0 | 4 | WEB-001, BRAND-005 | PR-004, REL-001 | yes |
| WEB-004 | P1 | 10 | WEB-002, CNT-001 | PR-005, WEB-005, WEB-007 | yes |
| WEB-005 | P0 | 11 | WEB-002, WEB-004 | AN-002, AN-005, REL-001, REL-002, WEB-007 | yes |
| WEB-006 | P1 | 5 | WEB-001, GOV-007, OPS-004 | - | yes |
| WEB-007 | P1 | 12 | WEB-004, WEB-005 | - | - |
| SOC-001 | P0 | 2 | BRAND-001 | AN-001, PR-002, REL-001, SOC-002, SOC-003, SOC-004, SOC-005, SOC-006, SOC-007, SOC-009 | yes |
| SOC-002 | P0 | 10 | SOC-001, CNT-001 | AN-005, PR-005, REL-001, SOC-003, SOC-004, SOC-005, SOC-006, SOC-007, SOC-008 | yes |
| SOC-003 | P1 | 11 | SOC-001, SOC-002, GOV-006, OPS-001 | AN-002, REL-002, SOC-008 | yes |
| SOC-004 | P1 | 13 | SOC-001, SOC-002, MED-003 | AN-002, REL-002, SOC-008 | - |
| SOC-005 | P1 | 11 | SOC-001, SOC-002 | - | - |
| SOC-006 | P1 | 11 | SOC-001, SOC-002 | SOC-008 | - |
| SOC-007 | P1 | 11 | SOC-001, SOC-002 | SOC-008 | yes |
| SOC-008 | P0 | 14 | SOC-002, SOC-003, SOC-004, SOC-006, SOC-007 | OPS-006, REL-001 | - |
| SOC-009 | P2 | 3 | BRAND-001, SOC-001 | - | yes |
| PR-001 | P0 | 4 | BRAND-007, GOV-005 | PR-005, REL-001 | yes |
| PR-002 | P1 | 3 | SOC-001, GOV-007 | - | yes |
| PR-003 | P2 | 5 | BRAND-005, MON-002 | - | yes |
| PR-004 | P1 | 11 | BRAND-005, CNT-005, WEB-003 | - | yes |
| PR-005 | P1 | 11 | PR-001, SOC-002, WEB-004 | - | yes |
| AN-001 | P0 | 3 | GOV-002, SOC-001 | AN-003, EDT-006, REL-001 | yes |
| AN-002 | P1 | 14 | SOC-003, SOC-004, WEB-005 | AN-003, AN-005 | - |
| AN-003 | P1 | 15 | AN-001, AN-002 | AN-004 | yes |
| AN-004 | P2 | 16 | AN-003, BRAND-004 | - | yes |
| AN-005 | P1 | 15 | SOC-002, WEB-005, AN-002 | - | yes |
| AI-001 | P0 | 2 | GOV-002 | AI-002, AI-003, AI-004, AI-006, REL-001 | yes |
| AI-002 | P1 | 3 | AI-001 | AI-005 | yes |
| AI-003 | P0 | 3 | AI-001, GOV-007 | OPS-004, REL-001 | yes |
| AI-004 | P0 | 3 | AI-001, GOV-005 | REL-001 | yes |
| AI-005 | P1 | 4 | AI-002 | AI-006, AI-007 | yes |
| AI-006 | P1 | 5 | AI-001, AI-005, GOV-006 | OPS-002 | yes |
| AI-007 | P0 | 11 | RES-002, CNT-002, AI-005 | REL-001 | yes |
| OPS-001 | P0 | 3 | GOV-004 | OPS-006, REL-001, REL-003, SOC-003 | - |
| OPS-002 | P0 | 6 | GOV-004, AI-006 | REL-001 | - |
| OPS-003 | P1 | 3 | GOV-002, GOV-004 | REL-005 | yes |
| OPS-004 | P1 | 4 | AI-003, GOV-007 | WEB-006 | - |
| OPS-005 | P0 | 3 | GOV-004 | REL-001, REL-003 | yes |
| OPS-006 | P0 | 15 | OPS-001, SOC-008 | REL-001 | - |
| REL-001 | P0 | 16 | GOV-001, GOV-002, GOV-003, GOV-004, GOV-006, GOV-007, BRAND-001, BRAND-002, BRAND-003, BRAND-004, BRAND-005, BRAND-007, MON-001, MON-002, MON-003, RES-001, RES-002, RES-004, EDT-001, EDT-002, EDT-004, EDT-005, CNT-001, CNT-002, WEB-001, WEB-002, WEB-003, WEB-005, SOC-001, SOC-002, SOC-008, PR-001, AN-001, AI-001, AI-003, AI-004, AI-007, OPS-001, OPS-002, OPS-005, OPS-006 | REL-003 | yes |
| REL-002 | P0 | 14 | SOC-003, SOC-004, WEB-005 | REL-003 | yes |
| REL-003 | P0 | 17 | REL-001, REL-002, OPS-001, OPS-005 | FUT-001, FUT-002, REL-004, REL-005 | - |
| REL-004 | P1 | 18 | REL-003 | - | yes |
| REL-005 | P1 | 18 | REL-003, OPS-003 | - | - |
| FUT-001 | FUTURE | 18 | REL-003 | - | - |
| FUT-002 | FUTURE | 18 | REL-003 | - | - |

## 4. Owner-gated tasks

The register itself makes an owner decision a precondition on these cards. Code cannot close them; each is carried into `OWNER_DECISIONS_REGISTER.md`.

- **GOV-001** - Freeze the V1 product objective - _Owner confirms the charter; Qoder documents it._
- **GOV-002** - Inspect the actual repository and live installation - _Owner supplies access to the local repository and runs any machine-local commands Qoder cannot execute._
- **GOV-004** - Resolve R11 operational blockers before expansion - _Owner approves any data-sensitive recovery or external backup destination._
- **GOV-005** - Create a V1 scope and change-control register - _Owner approves scope changes._
- **GOV-006** - Define owner authority and approval boundaries - _Owner approves the authority matrix; Qoder enforces it._
- **GOV-007** - Define personal data, privacy and consent boundaries - _Owner approves data uses and any external processor; legal review is obtained where needed._
- **BRAND-001** - Create the master personal brand profile - _Owner supplies/approves biographical facts and public wording._
- **BRAND-002** - Define the V1 content pillars and their boundaries - _Owner confirms boundaries and priority._
- **BRAND-003** - Define audience segments and intended value - _Owner confirms which audiences matter most._
- **BRAND-004** - Write the voice and tone guide - _Owner reviews sample outputs and approves the guide._
- **BRAND-005** - Create the personal brand evidence register - _Owner supplies supporting documents/links or explicitly approves personal statements._
- **BRAND-006** - Define naming, brand architecture and visual identity - _Owner approves names, logo, colours, photographs and final assets._
- **BRAND-007** - Define editorial boundaries and sensitive-topic policy - _Owner approves boundaries; legal/platform review where applicable._
- **MON-001** - Build a source coverage map for the five pillars - _Owner approves new source categories and any paid subscriptions._
- **MON-003** - Implement source freshness and outage monitoring - _Qoder implements; owner approves freshness thresholds._
- **MON-004** - Implement relevance scoring for potential content topics - _Owner approves scoring priorities._
- **MON-005** - Create a daily/weekly personal-brand intelligence digest - _Owner selects digest timing and preferred length._
- **MON-006** - Create a content opportunity backlog - _Owner approves priority and editorial agenda._
- **RES-001** - Audit and improve research retrieval - _Qoder develops; owner provides representative research questions._
- **RES-002** - Improve claim-level evidence and citation validation - _Qoder implements; owner reviews acceptance samples._
- **RES-005** - Create a cross-domain analysis and originality step - _Owner supplies or approves personal analysis/opinion._
- **EDT-001** - Create the editorial calendar and cadence rules - _Owner chooses realistic cadence and availability._
- **EDT-002** - Create content briefs before drafting - _Owner approves content direction where it concerns personal opinions or announcements._
- **EDT-003** - Define editorial formats and recurring series - _Owner approves the recurring series and names._
- **EDT-004** - Implement editorial quality and reputation scoring - _Owner approves the scoring rubric and high-risk thresholds._
- **EDT-005** - Implement editorial approvals and corrections - _Owner is final approver for personal-brand content._
- **EDT-006** - Create a weekly editorial review and planning ritual - _Owner approves upcoming priorities._
- **CNT-002** - Implement platform-specific adaptation - _Owner approves personal tone and channel priorities._
- **CNT-004** - Create explainers and educational content templates - _Owner approves teaching style and intended level._
- **CNT-005** - Create personal project and build-in-public updates - _Owner supplies and approves personal updates._
- **CNT-006** - Create content originality and duplication checks - _Qoder implementation; owner approves exceptions._
- **MED-001** - Complete the approved visual asset library - _Owner supplies and approves photographs, logo and visual style._
- **MED-002** - Improve carousel generation and QA - _Owner approves representative templates._
- **MED-003** - Complete short-video production workflow - _Owner approves voice, narration and any generated likeness/voice use._
- **MED-004** - Introduce voice and narration policy - _Owner decides whether to use voice/audio and provides recordings if needed._
- **WEB-001** - Reconfigure website information architecture for the personal brand - _Owner approves site map and all biographical statements._
- **WEB-002** - Create the visual website design system - _Owner approves visual direction and profile image._
- **WEB-003** - Build the professional profile and portfolio - _Owner provides project summaries, links and approved CV._
- **WEB-004** - Complete article and publication templates - _Owner approves article template._
- **WEB-005** - Complete domain and deployment configuration - _Owner supplies domain access and performs/approves DNS changes._
- **WEB-006** - Configure website contact, privacy and newsletter functions - _Owner approves contact details and any email provider/budget._
- **SOC-001** - Confirm the official channel inventory - _Owner confirms account URLs and ownership._
- **SOC-002** - Create a unified social publishing ledger - _Owner supplies final account inventory._
- **SOC-003** - Verify Instagram publishing integration - _Owner performs Meta account/app authorisation and approves test post._
- **SOC-007** - Verify Facebook Page workflow - _Owner confirms Page ownership and intended use._
- **SOC-009** - Implement channel profile consistency monitoring - _Owner supplies profile URLs and approves changes._
- **PR-001** - Define the personal PR operating policy - _Owner approves the policy._
- **PR-002** - Build public mention and identity monitoring - _Owner confirms names/handles to monitor._
- **PR-003** - Create professional opportunity discovery - _Owner chooses whether to pursue each opportunity._
- **PR-004** - Create announcements and milestone communications - _Owner provides and confirms milestone details._
- **PR-005** - Create reputation incident and correction workflow - _Owner decides public response and corrective action._
- **AN-001** - Define the personal-brand KPI framework - _Owner chooses the success measures that matter._
- **AN-003** - Build the weekly and monthly performance review - _Owner reviews and approves resulting strategic changes._
- **AN-004** - Implement editorial experiments and controlled learning - _Owner approves experiments and strategy changes._
- **AN-005** - Create a personal digital presence health report - _Owner reviews health report on a defined cadence._
- **AI-001** - Audit and reuse the existing AI gateway - _Owner approves provider and any paid test budget._
- **AI-002** - Create task-based model profiles - _Owner approves model/provider choices and budget._
- **AI-003** - Add privacy-aware prompt construction - _Owner approves the privacy policy and provider data terms._
- **AI-004** - Implement cost estimation and actual cost reconciliation - _Owner approves any budget change._
- **AI-005** - Implement prompt and output schema registry - _Qoder implementation; owner approves voice and editorial prompts._
- **AI-006** - Implement controlled agent orchestration - _Owner approves agent scopes and automation policy._
- **AI-007** - Build model and workflow evaluation tests - _Owner approves benchmark acceptance thresholds._
- **OPS-003** - Define the daily and weekly operator runbooks - _Owner reviews operating instructions._
- **OPS-005** - Create disaster recovery and continuity procedures - _Owner selects and secures off-machine destination._
- **REL-001** - Run end-to-end personal-brand acceptance scenarios - _Owner reviews representative output quality._
- **REL-002** - Run a controlled pilot with real owner accounts - _Owner performs all account authorisation and chooses test visibility._
- **REL-004** - Create post-launch support and maintenance schedule - _Owner chooses reminder cadence._

## 5. Ordering tensions (no cycles found)

1. **GOV-004 gates the operational programmes.** Fresh 2026-12-19 read-only measurement shows `queue_backlog` breached (oldest open job 189.74 h, 50 open jobs) and `backup_freshness` degraded to at_risk (newest backup 31.14 h). Any new personal-brand automation added before this is dispositioned will enlarge the same failure, which is exactly what the register warns about.
2. **AN-001 (layer 3) is required by EDT-006 (layer 8) but fed by AN-002 (layer 14).** KPI definitions can be authored early; they stay `unmeasured` until ingestion exists. Do not let an early AN-001 close read as a working measurement system.
3. **REL-001 depends on 40 task IDs including WEB-005 and SOC-008**, both credential-gated. REL-001 cannot be closed by an engineering-only goal; it needs the owner pilot.
4. **All first-person content work (CNT-005, PR-004, WEB-003) sits behind BRAND-005 and BRAND-001**, which sit behind one owner decision: confirmation of biography and brand facts (already open as gate #9 in `docs/operations/OWNER_ACTIONS.md`).
5. **FUT-001/FUT-002 depend on REL-003 and close by asserting absence.** They belong in the acceptance goal as negative checks, not in a build goal.
6. **Two dependency chains pass through GOV-002 (this audit) and GOV-003 (traceability)**, so the deliverables in this folder are load-bearing for MON-001, RES-001, OPS-002, OPS-003, OPS-005 and AN-001 as well as REL-001.

## 6. Goal sequence reconciled with Part H1

| Goal | H1 programme group | Task IDs | Earliest layer | Owner gate needed |
|---|---|---|---|---|
| G0 (this audit) | Product governance and current-state verification | GOV-001, GOV-002, GOV-003, GOV-005 | 0-2 | Charter confirmation |
| G1 | Operational stabilisation and security | GOV-004, GOV-006, GOV-007, OPS-001, OPS-002, OPS-003, OPS-004, OPS-005, OPS-006 | 2 | Queue disposition, offsite target, TOTP recovery material, authority matrix, retention wording |
| G2 | Personal identity and Brand Studio | BRAND-001..BRAND-007 | 1 | Biography facts, pillar boundaries, voice approval |
| G3 | Monitoring and trend discovery | MON-001..MON-006 | 3 | Source approvals, rights review, digest timing |
| G4 | Research, evidence and fact verification | RES-001..RES-006 | 3 | Representative research questions, rights/legal review |
| G5 | Editorial strategy and approval | EDT-001..EDT-006 | 5 | Cadence, rubric thresholds, final approver |
| G6 | Content generation and adaptation | CNT-001..CNT-006 | 9 | Personal tone, repurposing combinations |
| G7 | Visual, audio and video production | MED-001..MED-005 | 5 | Photos/logo, FFmpeg/Piper/whisper.cpp installs, likeness consent |
| G8 | Personal website and portfolio | WEB-001..WEB-007 | 3 | Domain/DNS, host choice, contact + newsletter decision |
| G9 | Social-channel readiness and publishing | SOC-001..SOC-009 | 2 | Account inventory, OAuth authorisation, controlled test posts |
| G10 | PR and reputation monitoring | PR-001..PR-005 | 4 | Names/handles to monitor, outreach policy |
| G11 | Analytics and continuous improvement | AN-001..AN-005 | 3 | KPI choices, platform analytics authorisation |
| G12 | Cloud LLMs and agent orchestration | AI-001..AI-007 | 2 | Provider keys, FX rate, any budget change |
| G13 | Final acceptance, launch and handover | REL-001..REL-005, FUT-001, FUT-002 | 16 | Owner sign-off is the only authority |

G1 runs before any feature programme on purpose: GOV-004 exists so that new automation does not amplify the current queue and backup state. Layer numbers mark the earliest possible start, not the recommended finish order.

### 6.1 Goal-assignment completeness check

Re-summed after adding OPS-003 and OPS-004 to G1 (they were absent from the first draft of the table
above, which accounted for only 87 IDs):

G0 4 (GOV-001/002/003/005) · G1 9 · G2 7 · G3 6 · G4 6 · G5 6 · G6 6 · G7 5 · G8 7 · G9 9 · G10 5 ·
G11 5 · G12 7 · G13 7 = **89 unique IDs, no task assigned to two goals, none unassigned**.
Cross-check against the family census (GOV 7, OPS 6, BRAND 7, MON 6, RES 6, EDT 6, CNT 6, MED 5, WEB 7,
SOC 9, PR 5, AN 5, AI 7, REL 5, FUT 2 = 89) — consistent.

**One tension this exposes:** OPS-004 is a V1-M1 (G1) task whose recorded dependencies are
`AI-003, GOV-007`, and AI-003 belongs to G12. OPS-004 therefore cannot fully close inside G1 unless
AI-003's per-request data-classification field is built early or the task is split. Surfaced in
`V1_IMPLEMENTATION_ROADMAP.md` §5 rather than resolved silently.

