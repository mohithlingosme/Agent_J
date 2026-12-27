# LexBrief Personal Brand & PR System V1 — Executive Status Report

Delivered with the V1 baseline goal (Part K closing requirement). Written 2026-12-19/20 IST from the
eight baseline deliverables in this folder; every figure traces to a measurement, not to a document.
This report is a summary and a decision aid — it introduces no new claims.

## 1. Verdict

The **platform is real, tested and uncommitted**; the **personal brand layer is empty**. LexBrief runs on
this machine today as a working local newsroom: 3,556 of 3,557 tests pass, the AI gateway enforces a
budget, jobs survive restarts, and a scheduled pipeline ingests and drafts against a live 4,153-article
corpus. What does not exist yet is any of the brand, website, social, PR or analytics *content*: the
tables those programmes write to are present as schemas with **0 rows**, no connector has ever posted,
no page has ever been deployed, and the public domain still serves a parked placeholder.

So V1 is not a build-from-scratch programme and not a finishing-touches programme. It is an
**operational-stabilisation programme followed by a content-and-authority programme**, and the order
matters: the graph shows **61 of the 89 tasks transitively block REL-003**, the final acceptance gate —
the register is effectively one programme, not 89 independent tickets.

| Dimension | Measured state |
|---|---|
| Register coverage | **89 / 89** task IDs traced to files, endpoints, tables, tests and status |
| Status distribution | 2 verified working · 25 working with limitations · 33 partially implemented · 11 configuration-dependent · 15 not implemented · 1 broken · 2 deferred |
| Release gate | Full suite green (3,556 passed, 1 allow-listed skip, 0 failed, exit 0) — **but** `engineering_ready: false` |
| Blocking failure | `slo_state` (re-measured 2026-12-19T17:01Z): `queue_backlog` breached — 50 open jobs (49 deferred `model.extraction` + 1 queued), oldest open **189.74 h**; `backup_freshness` at_risk (newest 31.14 h); met=2 · at_risk=1 · breached=1 · unmeasured=4 |
| Owner gates | 14 existing in `docs/operations/OWNER_ACTIONS.md`; the baseline adds **56 decisions D-01…D-56**, 14 of which carry an existing gate forward and 42 of which are new |
| Priority mix | 44 P0 · 39 P1 · 4 P2 · 2 FUTURE |
| Execution shape | 19 topological levels, 0 dangling references, 0 cycles, 14 goals G0…G13, six milestones V1-M0…M5 |
| Data / cost integrity | Audit made **zero** writes, zero cloud calls, zero paid inference (`provider_calls`: 0 non-`ollama` rows ever, `cost_inr` 0.0) |

## 2. The single most useful finding

Every V1 acceptance claim currently rests on code that already exists but has never been pointed at real
brand data. Four examples, all measured:

- `qc.py run_qc` / `require_publishable` are implemented and tested, but **unwired** — `qc_runs`,
  `qc_scores`, `qc_gates`, `qc_policies`, `review_queue` all hold **0 rows**.
- The hash-chained audit log works and is covered, but has **never protected a real event** (empty chain).
- The legal-intelligence pipeline passes its evaluation scenarios while every `legal_*` table is empty,
  and `knowledge_fts` / `passages` are **0 rows** — retrieval has never run against live data.
- `brand_profiles`, `brand_pillars`, `audience_segments`, `site_pages`, `campaigns`, `social_accounts`,
  `channel_connectors`, `analytics_events` are all **0 rows**.

This is why the roadmap puts **BRAND-001…007 (the identity layer) at G2, upstream of every acceptance
test in the register**: without a ratified brand profile, tasks like CNT-002, SOC-003, PR-002 and
AN-001 have no input that can be validated, only mocked.

## 3. First implementation goal — G1: Operational stabilisation and security

**Goal statement.** Restore a reliable, provable operating baseline so that later V1 work is measured
against a healthy system rather than a degraded one, and close the security/isolation findings this
audit surfaced. G1 is the first goal because GOV-004 is the only task that clears the red release gate,
and the gate is the precondition the register itself sets before expansion.

**Exact task IDs (9):** `GOV-004`, `GOV-006`, `GOV-007`, `OPS-001`, `OPS-002`, `OPS-003`, `OPS-004`,
`OPS-005`, `OPS-006` — 7 P0 plus 2 P1 (OPS-003, OPS-004, both milestone *V1-M1 Dependable operation*).
Current statuses: GOV-004, GOV-006, OPS-001, OPS-002, OPS-005, OPS-006 = *working with limitations*;
GOV-007, OPS-003, OPS-004 = *partially implemented*.

**Dependencies.** Entry depends on G0 (this baseline: GOV-001, GOV-002, GOV-003, GOV-005). Internal order:
`GOV-004 → OPS-001 → OPS-006`, and `GOV-004 → OPS-002`, `GOV-004 → OPS-003`, `GOV-004 → OPS-005`;
`GOV-006` and `GOV-007` depend on GOV-001/GOV-002 and gate the authority/privacy wording that OPS-001 and
OPS-006 finalise. OPS-002 additionally references AI-006 (provider-failure classification) and OPS-006
references SOC-008 (correction workflow) — both can be satisfied by interfaces rather than completed
tasks. **Caveat found while closing the sequence:** OPS-004's recorded dependencies are `AI-003, GOV-007`,
and AI-003 is a G12 task, so OPS-004 either splits across G1/G12 or needs AI-003's classification field
built early — surfaced in `GOAL_DEPENDENCY_GRAPH.md` §6.1 and `V1_IMPLEMENTATION_ROADMAP.md` §5 instead of
being smoothed over.

**What G1 unlocks.** Everything downstream. In the validated graph, GOV-004 sits at topological level 2 and
is the direct prerequisite of **OPS-001, OPS-002, OPS-003, OPS-005 and REL-001**; OPS-001 and OPS-005 are
themselves direct prerequisites of REL-003. Clearing `slo_state` turns `engineering_ready` true, which is
the entry condition for the owner sign-off (existing gate #13) and therefore for the release decision; the
queue disposition also restores honest SLO measurement for MON-004 and OPS-002's own acceptance tests.

**Owner actions G1 needs (no engineering can do these):**

| Decision | What the owner does | Existing gate |
|---|---|---|
| **D-02** | Disposition the backlog: authorise draining the 49 deferred jobs via `python -m lexbrief.worker`, or cancelling the stale ones with `JobStore.cancel(job_id, reason=…)` | #14 |
| **D-01** | Choose the commit strategy for the 185-path uncommitted R0–R11 tree (tag / branch / squash) — G1 work is unsafe on an uncommitted baseline | new |
| **D-03** | Approve an off-machine backup destination (Cloudflare R2 free tier or equivalent) and authorise a restore drill | #2 |
| **D-05** | Name owners and dates for the two standing posture warnings | new |
| **D-14** | Approve the action-authority matrix (what the agent may do unasked, what needs a click, what is forbidden) | new |
| **D-24** | Approve materiality rules for high-risk content decisions | new |
| **D-40** | Decide which data classes may leave the machine, which is what makes OPS-005/G2 safe | new |
| **D-04** | Set the `data/` ACL (`protect --parent`) — closes the R-04 inheritance gap | new |
| **D-19** | Define what counts as an operator-visible alert and where it appears (OPS-003) | new |
| **D-47** | Approve retention periods and notice/unsubscribe wording (OPS-004) | new |

**G1 acceptance criteria** (full IDs in the matrix): `AT-GOV-004-1…4` (zero unexplained stale jobs; a
controlled scheduled run produces a report; backup + restore proof artefacts; SLO re-measured with named
owners), `AT-GOV-006-1…4`, `AT-GOV-007-1…4`, `AT-OPS-001-1…4` (the fourth being the new live-root
isolation assertion), `AT-OPS-002-1…4`, `AT-OPS-003-1…3`, `AT-OPS-004-1…3` (split-aware),
`AT-OPS-005-1…4`, `AT-OPS-006-1…3`. G1 exits when
`python -m lexbrief.hardening checklist` reports `slo_state: pass` and `engineering_ready: true` **from
re-measurement** — the register's rule applies: warnings are cleared by fixing conditions, never by
editing evidence files.

**What G1 must not change.** The ₹1,000 AI budget and its ₹640 warning / ₹800 stop / ₹200 reserve /
₹500 hosting allocation (`lexbrief/budget.py:43-47`); the single-gateway architecture (`ai/gateway.py
ModelGateway`); PySide6 as the desktop shell; SQLite as the store; the orchestrator and the evaluation
harness; and the deferred scope (mass engagement automation, autonomous outreach, multi-client workspaces,
lead generation — FUT-001/FUT-002).

## 4. The rest of the programme in one view

| Goal | Content | Why here |
|---|---|---|
| G0 | Baseline and traceability | Done — this audit |
| **G1** | **GOV-004/006/007, OPS-001…OPS-006** (9) | **First implementation goal** |
| G2 | BRAND-001…007 | Identity data is the input to every downstream acceptance test; needs D-07…D-14 (public biography, brand facts, voice) |
| G3 | MON-* | Monitoring needs the source-rights review (gate #12) and the queue healthy |
| G4 | RES-* | Research/evidence register; RES-004 is integrity work, not a feature |
| G5 | EDT-* | Editorial policy/series; EDT-005 originality is an acceptance precondition |
| G6 | CNT-* | Content production against real identity + evidence |
| G7 | MED-* | Media kit; blocked by absent FFmpeg/Piper/whisper (D-41/D-42) |
| G8 | WEB-* | Website; blocked by D-33/D-34/D-43…D-48 (registrar, DNS, hosting budget) |
| G9 | SOC-* | Social connectors; every live call needs gate #3…#7 and an independent read-back |
| G10 | PR-* | Personal PR is essentially unimplemented (R-11); highest content-authority demand |
| G11 | AN-* | Analytics; needs a live surface to measure (G8/G9) |
| G12 | AI-* | Cloud routing and budget expansion; needs gate #1 (API key) and D-37 |
| G13 | REL-* + FUT-* | Release gates and explicitly deferred scope |

## 5. Documentation-versus-live conflicts the owner should know about

The full set is `AS_BUILT_BASELINE.md` §9 (six entries) and `GAP_AND_RISK_REGISTER.md` §4
(R-22…R-28). The ones that change a plan rather than a paragraph:

1. **"13 registered sources" is not the live state.** 18 exist in the code catalogue, 13 are rights-
   unreviewed and 5 are manual-only, and **0 rows are in the `source_registry` table** — and fetching
   stays blocked until gate #12.
2. **"TOTP off" is wrong.** TOTP is enabled and measured; OPS-001 should be re-scoped to proving the
   login end-to-end, documenting recovery codes, and closing the `data/` ACL gap.
3. **"Review the existing website pages" has nothing to review.** `site_pages`, `site_page_revisions`,
   `site_deploys`, `site_redirects` are 0 rows; mohithbrief.in serves a parked placeholder.
4. **The live schema was rebuilt on 2026-12-19** (migrations 6→17 applied 05:05Z, with row 6 recording
   `previous_version: 17`), so claims tied to "the database as measured on 2026-12-18" need care even
   though the article corpus reaches back to 2026-11-05.
5. **`docs/PERSONAL_BRAND_PLATFORM_PLAN.md` is an unreconciled predecessor** marked "nothing implemented";
   reconcile as D-56 rather than duplicating a third plan.
6. **The brochure's daily-publish expectation is not physically reachable** on the local route: one item
   costs ~18–34 minutes of wall time across two Ollama calls on a 7.88 GB host, and the RAM guard is what
   created the 49-job backlog in the first place.

## 6. What the baseline explicitly does *not* let anyone claim

That the suite passing means V1 works (it proves code paths, not content); that any connector, deploy,
newsletter or DNS change is functional (all mocked, all owner-gated); that the desktop app was verified
on-screen (32 offscreen widget tests pass; no live rendered session was observed); that the R11 gate is
green (it is red on `slo_state`); that media rendering works (FFmpeg/Piper/whisper.cpp are absent); or
that a dependency vulnerability scan exists (`pip-audit` was not run — offline host, no external calls).

## 7. Recommended next action

Open **G1** as the next goal with the seven task IDs in §3, and start it with the two owner decisions
that unblock everything else: **D-01** (commit the 185-path working tree so stabilisation work has a
diffable base) and **D-02** (queue disposition, which is the only thing standing between the current
tree and `engineering_ready: true`). No engineering task in G1 requires a credential, a payment, or a
live external account — those arrive at G8/G9/G12, and their prerequisites are already itemised in
`OWNER_DECISIONS_REGISTER.md` §11.

## 8. Baseline deliverables

| File | Role |
|---|---|
| [`AS_BUILT_BASELINE.md`](./AS_BUILT_BASELINE.md) | 10-section as-built state of repository + installation |
| [`TASK_TRACEABILITY_MATRIX.csv`](./TASK_TRACEABILITY_MATRIX.csv) | 89 × 19 machine-readable traceability |
| [`TASK_TRACEABILITY_MATRIX.md`](./TASK_TRACEABILITY_MATRIX.md) | Same data, human-readable, plus duplicate-implementation census |
| [`GOAL_DEPENDENCY_GRAPH.md`](./GOAL_DEPENDENCY_GRAPH.md) | Validated DAG, 19 levels, G0…G13 sequence |
| [`GAP_AND_RISK_REGISTER.md`](./GAP_AND_RISK_REGISTER.md) | R-01…R-28 with severities + V-01…V-07 verification gaps |
| [`OWNER_DECISIONS_REGISTER.md`](./OWNER_DECISIONS_REGISTER.md) | D-01…D-56 + credential inventory (names only) |
| [`BASELINE_TEST_REPORT.md`](./BASELINE_TEST_REPORT.md) | Suite run, gate comparison, live-data integrity attribution |
| [`V1_IMPLEMENTATION_ROADMAP.md`](./V1_IMPLEMENTATION_ROADMAP.md) | V1-M0…M5, per-goal entry gates and exit criteria |
| this report | Executive summary and first-goal definition |

Existing authoritative documents were cross-referenced rather than duplicated:
`docs/operations/OWNER_ACTIONS.md` (gates #1–#14), `docs/implementation/MASTER_ROADMAP.md`,
`docs/evidence/r11/*`.

## 9. Baseline-goal completion audit

The goal that produced these documents was an audit-and-planning objective with fourteen exit conditions.
Recorded here so the next goal inherits a checked baseline rather than a claimed one.

| # | Condition | State | Evidence |
|---|---|---|---|
| 1 | Repository and installation inspected | met | `AS_BUILT_BASELINE.md` §1–§8 |
| 2 | Existing tests run safely, or limitations documented | met | full suite 3,557/3,556/1/0, exit 0, `BASELINE_TEST_REPORT.md` §1–§4 |
| 3 | All 89 task IDs in the traceability matrix | met | 89 rows, 89 unique IDs, 19 columns (CSV + MD) |
| 4 | Every task has a truthful status | met | 9-term vocabulary enforced mechanically by the generator (blank fields, off-vocabulary statuses and coverage gaps raise) |
| 5 | Every P0/P1 mapped to code, modules, services, tests, missing functionality | met | 83 P0/P1 rows each carry module, files, functions, routes, tables, workers, tests, missing-work |
| 6 | Existing functionality and duplicate implementations identified | met | `TASK_TRACEABILITY_MATRIX.md` §6 (two publishing ledgers, 18-vs-13 source catalogues, 5-vs-7-vs-17 channel lists, two schedulers, three deploy paths) |
| 7 | Dependency graph complete and validated | met | `GOAL_DEPENDENCY_GRAPH.md` §1: 89 tasks, 19 levels, 0 dangling, 0 cycles; §6.1 goal assignment sums to 89 after OPS-003/OPS-004 were added |
| 8 | Operational and security blockers documented | met | gap register §1 R-01…R-07, posture ok=10/warning=2/fail=0 |
| 9 | Owner decisions and external credentials for later goals listed | met | D-01…D-56; §11 credential inventory by name only; all 89 IDs referenced |
| 10 | Dependency-driven goal sequence created | met | G0…G13 in graph §6 and roadmap §3–§5 |
| 11 | Baseline reports and planning documents saved | met | 8 required deliverables + this report, in `docs/personal_brand_v1/` |
| 12 | No production data, credentials, publishing settings, DNS or external accounts changed | met | audit probes `mode=ro`; `docs/evidence/r11/*` mtimes all 2026-12-18; no repo file outside the new untracked `docs/personal_brand_v1/` modified in the window; the live DB hash movement is attributed row-by-row to the owner's scheduled run in `BASELINE_TEST_REPORT.md` §5 |
| 13 | No paid inference call made | met | `provider_calls`: 0 non-`ollama` rows ever, `cost_inr` 0.0; hardening records `model_calls: 0, network_calls: 0` |
| 14 | Every conclusion backed by code, test, probe, or labelled unverified | met | matrix evidence column per row; V-01…V-07 declared unknowns |

**Stopped where the goal requires:** no G1 implementation work has begun. The 2026-12-19 full-suite run and
the read-only probes were the only executions, and the suite was run without touching source or evidence.
