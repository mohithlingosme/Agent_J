# LexBrief Personal Brand & PR System V1 — Implementation Roadmap

Status: **planning output of the Part C baseline audit**
Generated: 2026-12-19 from the live installation at `C:\LexBrief` (schema v17, uncommitted R0–R11 tree)
Authority: `LexBrief_Personal_Brand_PR_System_Completion_Task_Register_v1.0.md` (89 task IDs, preserved exactly)
Inputs: `AS_BUILT_BASELINE.md`, `TASK_TRACEABILITY_MATRIX.csv`/`.md`, `GOAL_DEPENDENCY_GRAPH.md`, `GAP_AND_RISK_REGISTER.md`, `OWNER_DECISIONS_REGISTER.md`
Supersedes nothing: it is reconciled with `docs/MASTER_ROADMAP.md` (R0–R11 engineering history) and `docs/PERSONAL_BRAND_PLATFORM_PLAN.md` (predecessor proposal) under owner decision **D-56**.

---

## 1. What the baseline actually tells us to do

Three findings drive the entire sequence, and each contradicts an earlier document:

1. **The machine works; the brand does not exist yet.** The R0–R11 engineering platform is real and
   test-proven (R11 stored gate: 3,556 passed / 1 allow-listed skip / 0 failed). But the personal-identity
   layer is empty on this installation: `brand_profiles` 0, `brand_pillars` 0, `brand_templates` 0,
   `audience_segments` 0, `site_pages` 0, `social_accounts` 0, `channel_connectors` 0,
   `publication_records` 0, `metric_definitions` 0. **61 of the 89 tasks transitively block REL-003 and
   the root cause of most of them is missing owner facts, not missing code.**
2. **The operating baseline is breached, not merely warned.** Fresh re-measurement on 2026-12-19
   reproduces the R11 `queue_backlog` SLO failure and shows the oldest open job is now **189.74 h**
   (165.60 h at the R11 measurement). Backup freshness has degraded to `at_risk` with no off-disk copy.
   Automating a five-pillar brand on top of this would amplify the fault — so **G1 comes before every
   feature programme.**
3. **Throughput is the real constraint on ambition.** Local-only inference, 8 GB host, one model call at
   a time, a free-RAM headroom gate, and measured **539–612 s per pipeline run** mean V1 must be planned
   as *a few considered items per day*, not continuous publishing. The roadmap states this instead of
   hiding it, and cloud routing (**D-37**) is the only sanctioned way to raise the ceiling.

Two integrity-critical code defects set the P0 acceptance risk:

- **Citation validation is ungrounded (RES-002 claim-level / RES-004 legal / R-17):** the evidence and QC
  layers never read `legal_instruments`, `legal_provisions` or `precedent_treatments`. A legal claim can
  pass QC without ever being checked against the authority the system already stores.
- **Approval is campaign-bound, not version-bound (EDT-005 / CNT-001 / R-18):** only campaign-snapshot
  approvals carry a hash; `content_versions` has no hash column, so a post-approval edit outside a
  campaign is invisible to the gate.

---

## 2. Milestones

| Milestone | Meaning | Gate that proves it |
|---|---|---|
| **V1-M0** | Baseline exists and is truthful (this audit) | 89-ID matrix + validated dependency graph + DB hash unchanged |
| **V1-M1** | Dependable operation and safe authority | SLO re-measured clean or named-owner; restore proof; pause test blocks all channels |
| **V1-M2** | The brand is real data, not an empty schema | 5 pillars + profile + evidence register + voice rubric populated and enforced |
| **V1-M3** | One supervised editorial loop produces publishable items | idea → brief → draft → verified → approved → packaged, with evidence |
| **V1-M4** | Presence live and measured | site published and verified; ≥1 connector live-verified; health report renders |
| **V1-M5** | Accepted and handed over | REL-001..REL-005 with owner sign-off; deferrals recorded |

---

## 3. Goal sequence

Each goal below is a separately runnable Goal-mode work package (Part H1). Every goal states its task
IDs, entry conditions, what must not change, exit acceptance, and the owner gates it needs **before** it
starts. A goal that needs an unanswered decision cannot reach *verified working*; it stops at
*configuration-dependent* and says so.

### G0 — Baseline and traceability ✅ this audit
- **Tasks:** GOV-001, GOV-002, GOV-003, GOV-005 (documentation), plus the evidence set for all 89 rows.
- **Exit:** met by `AS_BUILT_BASELINE.md`, `TASK_TRACEABILITY_MATRIX.*`, `GOAL_DEPENDENCY_GRAPH.md`,
  `GAP_AND_RISK_REGISTER.md`, `OWNER_DECISIONS_REGISTER.md`, `BASELINE_TEST_REPORT.md`, this roadmap.
- **Not changed:** audit probes wrote nothing (md5 `99a999761e391b05c953371b10d6a017` identical across the
  whole probe sequence), credentials, publishing settings, DNS, external accounts; **zero paid inference
  calls** (`provider_calls` has 0 non-`ollama` rows ever). The live database file hash later moved because
  the owner's own scheduled journalist run executed mid-window — attributed with row-level evidence in
  `BASELINE_TEST_REPORT.md` §5.

### G1 — Operational stabilisation and security *(first implementation goal)*
- **Tasks:** **GOV-004, GOV-006, GOV-007, OPS-001, OPS-002, OPS-003, OPS-004, OPS-005, OPS-006**
  (9 tasks: **7 P0** — GOV-004, GOV-006, GOV-007, OPS-001, OPS-002, OPS-005, OPS-006 — and **2 P1** —
  OPS-003, OPS-004, both `V1-M1 Dependable operation`) — plus the cheap code defects found in this audit
  (duplicate
  `console_guard` import at `orchestrator.py:44/46`, stale `executor="not_implemented"` docstring in
  `studio/workflow.py`, `ensure_metric_definitions` never called at startup).
- **Entry gates:** **D-01** (commit strategy), **D-02** (= existing gate #14 queue disposition),
  **D-03** (off-machine backup destination), **D-04** (ACL approval), **D-05** (migration-ledger
  disposition), **D-14** (action-authority matrix), **D-19** (operator-visible alerting, OPS-003),
  **D-40** (data classes off-machine), **D-47** (retention + notice wording, OPS-004).
- **Must not change:** budget constants (`budget.py:43-47`), `PROTECTED_SCOPES`, the emergency-pause
  semantics, DPAPI vault contents, any published content.
- **Exit acceptance:** AT-GOV-004-1..4 (no unexplained stale job, one controlled scheduled cycle with a
  report, fresh backup + restore proof, SLO re-measured with named owners/dates for any residual
  warning); AT-GOV-006-1..4 (authority documented, no self-approval, pause blocks every enabled route,
  post-approval edit invalidates the gate); AT-GOV-007-1..4; AT-OPS-001-1..**4** (4 = the new
  live-root isolation assertion closing R-28); AT-OPS-002-1..4; AT-OPS-003-1..3 (weekly schedule
  creatable and firing, one screen showing every scheduled thing and its last result, runbook steps
  verified against the live app); AT-OPS-004-1..3 **subject to the AI-003 split in §5**;
  AT-OPS-005-1..4; AT-OPS-006-1..3.
- **Why first:** GOV-004 exists precisely so that new automation does not amplify the current queue and
  backup state. Register wording, verbatim: *"Restore a reliable operating baseline so that future
  personal-brand automation does not amplify existing queue, scheduler or backup problems."*

### G2 — Personal identity and Brand Studio *(highest leverage, cheapest unblock)*
- **Tasks:** **BRAND-001 … BRAND-007** (7 tasks; 6 P0, 1 P1).
- **Entry gates:** **D-07** (= gate #9 biography facts), **D-08** (pillars + boundaries), **D-09**
  (audiences), **D-10** (voice guide + exemplar corpus), **D-11** (evidence documents), **D-12**
  (identity/assets), **D-13** (editorial boundaries).
- **Engineering work:** populate through existing Brand Studio (`studio/brand.py`
  `get_profile:362`/`update_profile:619`/`seed_brand:451`, route `GET /studio/brand`); add per-fact status
  + provenance columns; **add the missing fifth pillar to `studio/scoring.py:44 PILLAR_KEYWORDS`** and fix
  the cross-pillar scoring bias; build the **new** BRAND-005 personal-evidence register (no table exists —
  this is the largest genuine new build in the P0 set); implement a versioned voice rubric.
- **Exit acceptance:** AT-BRAND-001-1..4, AT-BRAND-002-1..4, AT-BRAND-003-1..3, AT-BRAND-004-1..4,
  AT-BRAND-005-1..4, AT-BRAND-006-1..3, AT-BRAND-007-1..3.
- **Note:** no other programme can reach *verified working* before this one. Every subsequent goal lists
  BRAND-* in its dependencies for a reason.

### G3 — Monitoring and trend discovery
- **Tasks:** **MON-001 … MON-006** (6).
- **Entry gates:** **D-15** (= gate #12 source rights, widened to the four non-legal pillars), **D-16**
  (each new source), **D-17** (identity watchlist set), **D-18** (platform red line), **D-19** (cadence),
  **D-20** (external providers).
- **Engineering work:** collapse the duplicate registries (`source_registry.py:166` 18 entries vs
  `scraper/registry.py:29` 13) behind one source of truth (R-22); give the registry a Studio route — it is
  CLI-only today; extend scoring to five pillars; add a deterministic relevance gate; add the
  untrusted-content injection boundary.
- **Exit acceptance:** AT-MON-001-1..4, AT-MON-002-1..3, AT-MON-003-1..2, AT-MON-004-1..3,
  AT-MON-005-1..3, AT-MON-006-1..2.

### G4 — Research, evidence and fact verification
- **Tasks:** **RES-001** (audit and improve research retrieval, P0), **RES-002** (claim-level evidence and
  citation validation, P0), **RES-003** (reusable research dossier workflow, P1), **RES-004** (specialist
  legal/regulatory research checks, P0), **RES-005** (cross-domain analysis and originality step, P1),
  **RES-006** (source rights, attribution and retention register, P1).
- **Entry gates:** **D-21** (citation standard per pillar), **D-22** (verification threshold), **D-15**
  (rights for retained material).
- **Engineering work:** wire the evidence/QC layer to the authority tables it currently ignores
  (**RES-004 — integrity-critical**); keep retrieval deterministic where it is deterministic
  (URL normalisation, dedupe, citation lookup) and RAG-grounded only for synthesis; add the source
  rights/attribution/retention register (RES-006) that MED-001/005 and CNT-006 depend on.
- **Exit acceptance:** AT-RES-001..006 series, and specifically a **negative test proving a fabricated or
  unverifiable citation cannot reach an approved draft.**

### G5 — Editorial strategy, briefs and approval
- **Tasks:** **EDT-001 … EDT-006** (6).
- **Entry gates:** **D-23** (cadence commitments), **D-24** (materiality rules), **D-14**, **D-22**.
- **Engineering work:** add the hash column to `content_versions` with a migration and bind approvals to
  it (**EDT-005 / R-18 — authority-critical**); make weekly cadence expressible (OPS-003 dependency);
  require target audience on every brief (BRAND-003 dependency); implement the correction artefact.
- **Exit acceptance:** AT-EDT-001-1..3, AT-EDT-002-1..3, AT-EDT-003-1..2, AT-EDT-004-1..4,
  AT-EDT-005-1..4 (including "an edit after approval is detected and the gate reopens"), AT-EDT-006-1..2.

### G6 — Content generation and adaptation
- **Tasks:** **CNT-001 … CNT-006** (6).
- **Entry gates:** **D-10** (tone), **D-21**, **D-45** (project/build-in-public facts), **D-11**.
- **Engineering work:** one master content object with version linkage (CNT-001); deterministic platform
  limit validation; repurposing across formats; explainers bound to editorial (not visual) templates —
  R-20 found the current templates are visual only; cross-corpus originality checking replacing the
  intra-draft-only computation at `qc.py:1004-1014` (R-19).
- **Exit acceptance:** AT-CNT-001-1..4, AT-CNT-002-1..3, AT-CNT-003-1..3, AT-CNT-004-1..2,
  AT-CNT-005-1..3, AT-CNT-006-1..3.

### G7 — Visual, audio and video production
- **Tasks:** **MED-001 … MED-005** (5; MED-004 is P2).
- **Entry gates:** **D-12** (asset pack, likeness/voice consent), **D-41** (FFmpeg), **D-42**
  (Piper/whisper.cpp or an explicit "no narration in V1").
- **Engineering work:** load approved identity assets and require rights review before packaging;
  add editorial QA to the carousel path; produce **one real assembled MP4** once FFmpeg exists; widen the
  thin media test surface (there are **zero `test_media_*` files**; `lexbrief/media/*` is covered only by
  `tests/test_studio_media.py`).
- **Exit acceptance:** AT-MED-001-1..3, AT-MED-002-1..4, AT-MED-003-1..4, AT-MED-004-1..3,
  AT-MED-005-1..3.
- **Honest dependency note:** the existing implementation is stronger than the register assumed —
  `distribute/carousel.py` already decodes PNG pixels and re-parses its own PDF output, and
  `video/assembly.py` degrades with a setup hint rather than pretending when FFmpeg is missing. This goal
  is mostly asset + host dependency + completion work, not invention.

### G8 — Personal website and portfolio
- **Tasks:** **WEB-001 … WEB-007** (7).
- **Entry gates:** **D-43** (IA), **D-44** (design system), **D-45** (portfolio facts), **D-46**
  (templates), **D-33/D-34/D-35** (domain, DNS, deploy target), **D-36** (newsletter), **D-32** (GSC).
- **Engineering work:** call `bootstrap_required_pages` from a real entry point (it exists but is only
  reached by an eval script and a test — `site_pages` = 0 rows); **create the missing public stylesheet
  layer** (`grep -c stylesheet lexbrief/website.py` = 0; the only CSS in the repo is admin-panel); build
  the profile/portfolio data model from BRAND-005; make the domain configurable instead of the
  `config.py:161` constant; reconcile `REQUIRED_PAGES` (15) with the register's stated 12 (R-25).
- **Exit acceptance:** AT-WEB-001-1..3, AT-WEB-002-1..3, AT-WEB-003-1..3, AT-WEB-004-1..3,
  AT-WEB-005-1..3 (a deployment **verified by fetching the live URL**, not by exit code), AT-WEB-006-1..3,
  AT-WEB-007-1..3.
- **Do not present as live before:** a delivered double-opt-in test (WEB-006) and independent read-back
  verification (WEB-005). The domain currently returns the registrar's placeholder page with a mismatched
  certificate, `robots.txt: Disallow: /` and a non-XML sitemap (measured 2026-12-13).

### G9 — Social-channel readiness and publishing
- **Tasks:** **SOC-001 … SOC-009** (9; SOC-009 is P2).
- **Entry gates:** **D-26 … D-31** (= existing gates #3–#7), **D-14**, **D-18**, **D-24**.
- **Engineering work:** collapse the **two publishing ledgers** and two status vocabularies
  (`store.STATES` 9 vs `studio/publishing.PUBLICATION_STATES` 7; no `published_verified`/`manually_marked`)
  into one authoritative record bound to the approval hash; reconcile `store.PLATFORMS` (5) against
  `connectors.CONNECTOR_CHANNELS` (7); add the pre-flight connector check so an unverified channel cannot
  be scheduled; **build the X/Threads package builder or demote the desktop `xthreads` destination** — it
  is a screen with no backing publisher; add SOC-009 profile-snapshot comparison.
- **Recommended owner posture (from measured reality):** package-first is the correct, register-legal
  answer for LinkedIn (no individual API), X, Threads and Facebook. Choosing package-first for those four
  removes four credential dependencies without weakening integrity.
- **Exit acceptance:** AT-SOC-001-1..3, AT-SOC-002-1..4, AT-SOC-003-1..3, AT-SOC-004-1..3,
  AT-SOC-005-1..3, AT-SOC-006-1..3, AT-SOC-007-1..2, AT-SOC-008-1..3, AT-SOC-009-1..2.
- **Prohibited regardless of schedule pressure:** unofficial browser automation around platform APIs,
  automated likes/follows/mass comments, unsolicited DMs, bought engagement (master goal A3/G3).

### G10 — PR and reputation
- **Tasks:** **PR-001 … PR-005** (5; PR-003 is P2).
- **Entry gates:** **D-17** (names/handles/variants), **D-53** (incident + response authority), **D-54**
  (opportunity rules), **D-52** (newsletter/digest), **D-11** (milestone evidence).
- **Engineering work:** this family is essentially **greenfield** — PR-001, PR-002, PR-003, PR-004 are all
  *not implemented*, with only `incidents.py` standing behind PR-005. Machine-readable PR policy, identity
  mention capture, opportunity queue, evidence-bound milestone communications, and a corrections workflow
  that makes `website.py`'s existing public promise true.
- **Exit acceptance:** AT-PR-001-1..2, AT-PR-002-1..3, AT-PR-003-1..2, AT-PR-004-1..3, AT-PR-005-1..3.

### G11 — Analytics and continuous improvement
- **Tasks:** **AN-001 … AN-005** (5; AN-004 is P2).
- **Entry gates:** **D-49** (analytics access or manual entry), **D-50** (KPI definitions), **D-51**
  (thresholds + cadence).
- **Engineering work:** call the metric seeder at startup (`metric_definitions` = 0 rows for that single
  reason); **add the missing monthly report kind** (`KINDS = ("daily","weekly","window")`); connect GSC
  when the site exists; compose site audit + connector readiness + performance into one presence-health
  report with honest "no data" states.
- **Exit acceptance:** AT-AN-001-1..3, AT-AN-002-1..3, AT-AN-003-1..3, AT-AN-004-1..3, AT-AN-005-1..3.
- **Standing rule:** the target is quality of professional presence, not followers, reach, clients or
  income (master goal A1). Any metric that cannot be measured is labelled, not estimated.

### G12 — Cloud LLMs and agent orchestration
- **Tasks:** **AI-001 … AI-007** (7; AI-002/005/006/007 depend on decisions and on AI-005 for
  traceability).
- **Entry gates:** **D-37** (= gate #1 keys, model, FX, and the matching `model_prices` rows — only 3
  exist), **D-38** (budget ratification), **D-39** (routing policy + prompt registry), **D-40** (data
  classes).
- **Engineering work:** reuse the single `ai/gateway.py` — **no second gateway**; add task-based model
  profiles (absent: `config.py:29 MODEL` default is identical across all nine `agents.py` specs); move
  the hard-coded prompt versions (`extract-v3`, `brief-v3`, `eic-v1`, `newsroom-v1`) into a persisted,
  versioned registry with output-schema validation; per-call data classification; cost estimation plus
  actual reconciliation; keep every budget constant owner-controlled and unmodifiable by agents.
- **Exit acceptance:** AT-AI-001-1..3, AT-AI-002-1..3, AT-AI-003-1..3, AT-AI-004-1..4, AT-AI-005-1..3,
  AT-AI-006-1..4, AT-AI-007-1..3.
- **Constraint:** no paid call without price and FX data; no automatic top-up; no paid fallback; no
  provider switch without authorisation; ₹1,000 / ₹640 / ₹800 / ₹200 unchanged unless the owner changes
  them formally.

### G13 — Final acceptance, launch and handover
- **Tasks:** **REL-001 … REL-005, FUT-001, FUT-002** (7).
- **Entry:** every P0 in the matrix at *verified working* or an explicitly owner-accepted exception; G1–G12
  exit evidence attached.
- **Exit acceptance:** ten end-to-end personal-brand scenarios (REL-001) run against the live
  installation; a controlled pilot with real owner accounts and independently verified publications
  (REL-002); a production acceptance gate the owner signs (**D-55** = existing gate #13 — currently
  *refused by the tool itself* because `slo_state: fail`, which is correct behaviour and must not be
  worked around by editing evidence); post-launch maintenance schedule (REL-004); owner onboarding and
  handover pack (REL-005).
- **Deferral record:** FUT-001 (business marketing / multi-client workspaces) and FUT-002 (autonomous
  outreach and engagement automation) stay out of V1 with a **guard test** that no such route or table
  appears (gate #11 remains the owner's separate future decision).

---

## 4. Sequencing rules that override convenience

1. **G1 before any feature programme.** GOV-004's whole purpose is to stop automation amplifying the
   queue/backup faults.
2. **G2 before G3–G13 for acceptance claims.** Features can be *built* earlier, but nothing downstream can
   be *verified working* while the identity layer is empty — that is why 61 tasks sit behind it.
3. **RES-004 and EDT-005 are integrity work, not feature work.** Until citation validation reads the
   authority tables and approvals bind to a content hash, the two guarantees that make this a credible
   legal-facing brand are unenforced. They must not be traded away for visible features.
4. **No connector is "live" without an independently verified real publication** (master goal G3), so G9's
   acceptance depends on owner credential decisions rather than engineering effort.
5. **Deterministic where deterministic:** URL normalisation, dedupe, scheduling, cost calculation,
   lifecycle transitions and publishing authorisation stay in code; models are used for interpretation,
   synthesis and drafting only.
6. **Architecture preservation:** no second AI gateway, no parallel Brand Studio, no new database or
   framework, no Electron replacement of the PySide6 control centre, no SQLite→PostgreSQL migration, no
   microservices/vector DB without a measured need and an approved ADR (Part E).
7. **Owner gates are surfaced, not simulated.** A goal stops and reports when it reaches an unanswered
   decision; it does not fabricate approval, pre-fill a policy value, or mark a task verified because a
   table was created.

---

## 5. Load profile — who owes what

| Goal | Qoder tasks | Owner-dependent tasks | Decisions required before start |
|---|---|---|---|
| G1 | GOV-004, GOV-006, GOV-007, OPS-001, OPS-002, OPS-003, OPS-004, OPS-005, OPS-006 | all 9 need at least one owner action | D-01, D-02, D-03, D-04, D-05, D-14, D-19, D-40, D-47 |
| G2 | BRAND-001…007 | 7 of 7 owner-gated | D-07…D-13 |
| G3 | MON-001…006 | 6 of 6 owner-gated | D-15…D-20 |
| G4 | RES-001…006 | rights + standards | D-21, D-22, D-15 |
| G5 | EDT-001…006 | cadence + materiality | D-23, D-24, D-14 |
| G6 | CNT-001…006 | tone + portfolio facts | D-10, D-45, D-11 |
| G7 | MED-001…005 | assets + host installs | D-12, D-41, D-42 |
| G8 | WEB-001…007 | domain/DNS/host/newsletter | D-43…D-48, D-32…D-36 |
| G9 | SOC-001…009 | every channel authorisation | D-26…D-31, D-18 |
| G10 | PR-001…005 | identity + policy | D-17, D-53, D-54, D-52, D-11 |
| G11 | AN-001…005 | KPI choices | D-49, D-50, D-51 |
| G12 | AI-001…007 | keys, budget, routing | D-37, D-38, D-39, D-40 |
| G13 | REL-001…005, FUT-001, FUT-002 | sign-off is the only authority | D-55, D-56 |

Coverage note: the ID lists in this table use ranges for readability. The exhaustive one-goal-per-task
assignment is `GOAL_DEPENDENCY_GRAPH.md` §6; the sum is **89 of 89 IDs across G0…G13** (GOV 7, OPS 6,
BRAND 7, MON 6, RES 6, EDT 6, CNT 6, MED 5, WEB 7, SOC 9, PR 5, AN 5, AI 7, REL 5, FUT 2). OPS-003 and
OPS-004 were missing from the first draft of this table and are now assigned to G1, matching their
`Release milestone = V1-M1 Dependable operation` in the matrix.

**Ordering caveat for OPS-004:** it sits in G1 by milestone, but its matrix dependency is
`AI-003, GOV-007`, and AI-003 is a G12 task. The retention policy table, sweep job and deletion-proof
half of OPS-004 can be built in G1 against the gateway-agnostic path; the half that depends on AI-003's
per-request data-classification field cannot be accepted until AI-003 lands. Either split OPS-004 across
G1 and G12, or add AI-003's classification field to G1 — recorded here so the split is a deliberate
owner-visible choice rather than a silent gap.

**Practical consequence for the owner:** a single focused working session on **Block B
(D-07…D-13)** unlocks more of the programme than any amount of engineering, because those seven answers
sit upstream of 61 blocked tasks. The second most valuable single answer is **D-28/D-29/D-30/D-31
package-first**, which removes four credential dependencies from the critical path at once.

---

## 6. What would change this roadmap

- Owner answers to Block B that contradict the register's five-pillar assumption.
- A live-verified connector test that fails for platform reasons (would move G9 to package-only for V1).
- Measured throughput after G1 (would force either cloud routing under D-37 or a reduced V1 cadence).
- Any platform policy change making the LinkedIn/individual API available (would upgrade D-28).
- A demonstrated need that violates Part E assumptions — which must go through an ADR and owner approval,
  not through convenience.
