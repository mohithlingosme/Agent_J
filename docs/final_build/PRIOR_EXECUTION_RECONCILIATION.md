# FB-00 — Prior execution reconciliation

Programme: LexBrief Final Build, Agent Certification and Whole-Application Validation

MEASURED_AT_COMMIT `0d68f3b952ba2ad7fa3fb4aa354d81ecfbb3a72c` · branch `main` · `git rev-list --count HEAD` = 10 · measured 2026-12-28T05:37:25+00:00.

Manifest reconciled against: `LexBrief_Final_Build_and_Validation_Plan.json` · sha256 `c241264a5d8aae6b` · 74803 bytes · schema `1.0.0` · created `2026-12-28` · `supersedes: None` · `continues_from: tasks.json (previously executed in Qoder; completion status must be reconciled a`.

## Posture

| item | value |
| --- | --- |
| database | `mode=ro, write refused (attempt to write a readonly database)` |
| live tables | 115 |
| product modules tracked | 214 |
| writes | three new files under `docs/final_build/` and this transcript |
| pre-existing files edited | none |
| committed / pushed | neither — explicitly left to the owner |
| worker invoked, job cancelled, paid call, credential touched | none |

## 1. What this document does and does not re-measure

FB-00 asks for the previous Qoder execution reconciled against the workspace. That reconciliation was performed on 2026-12-27 and delivered as `docs/manifest_v1/`: a 218-row traceability matrix, a corrected backlog, a queue diagnosis, an owner decision list and a self-verifying evidence index. **This document reuses that measurement rather than repeating it**, and adds only what it does not already carry.

Added here, measured in this run:

1. The 11-value status vocabulary of the new manifest, mapped per row with the measurement behind each assignment (§4).
2. Whether each catalogue ID has a carrier in `lexbrief/` (§3) — the older pack recorded status by module and test presence, not by whether the ID itself exists in the product.
3. Which prior IDs the new FB plan actually references (§6).
4. The state of the 27 FB tasks, which are all still at their placeholder status.

Reused, not re-measured: the 218 matrix rows, the queue arithmetic in `QUEUE_DIAGNOSIS.md`, and the owner-gate table in `OWNER_DECISION_LIST.md`.

## 2. Three registers are live at once

| register | IDs | count | state |
| --- | --- | --- | --- |
| prior master manifest (`tasks.json`) | `P0-01`…`P9-02`, namespaced `M-` | 38 tasks | crosswalked; the audit pack is uncommitted |
| personal-brand V1 programme | 15 prefixes (`AI-`, `GOV-`, `CNT-`…) | 89 tasks | audited separately on 2026-12-19 |
| this programme | `FB-00`…`FB-26` | 27 tasks | all `to_be_reconciled_with_qoder_execution_state` |

`supersedes` is null, so nothing here retires the prior register — the new plan says it *continues from* `tasks.json`. ID hygiene, measured against both existing registers: `FB-00`…`FB-26` collide with **nothing**, and `RFG-0`…`RFG-6` collide with nothing either. That holds for the task spaces only — the `UJ-nn` journey namespace is a live collision with divergent content, and it is the one thing here that would survive a lazy check (§6).

Two facts about the shape of the new manifest that FB-04 will have to live with:

- It carries **21** top-level sections against `tasks.json`'s 23, dropping 18 — including `logical_engine_catalogue` (the 34 engines), `workspaces` (17), `owner_decisions_required` (8), `required_documentation` (36), `rag_requirements` and `api_and_settings_requirements`. Those sections are the anchors for 163 of the 218 audit rows.
- `F5` is the phase label for **three** different phases: F5 - Performance, cost and usability validation / F5 - Reliability and operational validation / F5 - Security and policy hardening.

## 3. The finding that changes the plan's centre of gravity

Eight of the 27 tasks — `FB-09` through `FB-16` — certify 13 core roles, 30 domain specialist profiles and 24 skills individually. Measured in this run, those 67 entries have **no runtime carrier of any kind**.

| probe | result |
| --- | --- |
| catalogue IDs found in `lexbrief/` via `git grep` | 0 of 9 prefixes: `none` |
| modules under `lexbrief/` mentioning `skill` at all | 0 |
| `AGT-CORE%` occurrences anywhere in the live database | 0 |
| `agents` table | 0 rows, schema ['agent_id', 'name', 'role', 'description', 'enabled', 'provider', 'model', 'prompt_version', 'tools_json'] |
| `skills` table | absent |
| `prompts` table | absent |
| `domain_specialist_profiles` table | absent |

The `agents` table is the interesting case: its columns — `agent_id`, `name`, `role`, `description`, `enabled`, `provider`, `model`, `prompt_version`, `tools_json` — are exactly what `FB-09` acceptance asks for (a versioned schema, a capability declaration, an enabled/disabled flag). The shape was designed and the table was created. **It has 0 rows.**

Consequence, stated as plainly as the evidence allows: `FB-13`, `FB-14`, `FB-15` and `FB-16` cannot be executed as written, because there is nothing to point a golden set at. `FB-16` asks to verify each skill's manifest, input/output schema, tool allow-list, permission scope, tests, versioning and rollback — none of those artefacts exist for any of the 24. The new manifest anticipates the *design* answer in its own interpretation clause (roles may be bounded profiles, skills, deterministic services or human-review functions; do not run 43 autonomous processes) but **no FB task builds the carrier**. `FB-09` is `verify_then_repair`, so building it can be argued into `FB-09`'s repair half — which is a scope decision, not a reconciliation result, and it is yours.

## 4. The status crosswalk, and why it is lossy

`tasks.json` recorded `not_started`/`pending`. The 2026-12-27 audit assigned **nine** distinct statuses across the 218 rows — `verified`, `implemented`, `implemented_not_verified`, `partial`, `not_started`, `missing`, `pending`, `blocked`, `blocked_by_owner` — and the new vocabulary has 11 values that are capability- and disposition-shaped rather than evidence-depth-shaped. There is no clean bijection. Each row is therefore routed by a named rule, and the rule tally is printed below so an unread rule cannot hide.

| rule | maps to | rows | what decides it |
| --- | --- | --- | --- |
| `cap-verified-live` | `verified_working` | 3 | present, gate-critical tested, non-zero live rows |
| `cap-verified-not-live` | `working_with_limitations` | 7 | P0 accepted the audit pack itself; `production_exercised` is false under a declared cap bypass |
| `cap-config-gated` | `configuration_dependent` | 0 | code and tests exist, an owner gate blocks running |
| `cap-tested-0rows` | `working_with_limitations` | 47 | tested, but every cited live table is at 0 rows |
| `cap-present-untested` | `partially_implemented` | 0 | present, no gate-critical test, no live rows |
| `cap-no-testref` | `working_with_limitations` | 2 | module resolves, no gate-critical test references it |
| `cap-partial` | `partially_implemented` | 6 | declared deliverables resolve only in part |
| `cap-absent` | `not_implemented` | 3 | no module or path resolves |
| `cap-blocked-owner` | `deferred` | 4 | the task names an owner gate as its blocker |
| `cap-pending` | `unknown` | 0 | the probe did not return; never rounded up |
| `cat-no-carrier` | `proposed` | 67 | the ID does not occur anywhere in `lexbrief/` |
| `cat-carrier-tested` | `working_with_limitations` | 0 | ID occurs in product source and is tested |
| `cat-carrier-untested` | `partially_implemented` | 0 | ID occurs in product source, untested |
| `dec-decided` | `verified_working` | 1 | decided and recorded as an ADR |
| `dec-open` | `deferred` | 7 | open owner gate |
| `gate-asserted` | `working_with_limitations` | 1 | asserted once, not re-run |
| `gate-unrun` | `not_implemented` | 8 | named, no evidence artefact, no run |
| `doc-at-path` | `verified_working` | 1 | the required path itself resolves, re-checked this run |
| `doc-relocated` | `working_with_limitations` | 28 | required path absent; equivalent(s) found elsewhere |
| `doc-absent` | `not_implemented` | 7 | neither the required path nor any candidate exists |
| `ws-unjoined` | `unknown` | 17 | surfaces exist but no manifest key joins to them |
| `uj-collided` | `unknown` | 9 | the ID is reused for a different journey; status cannot transfer |

Rules that fired on **zero** rows, and that is the result rather than a gap in the mapping: `cap-config-gated`, `cap-present-untested`, `cap-pending`, `cat-carrier-tested`, `cat-carrier-untested`

17 rows arrive with the older pack's own status set to `pending`. None of them reach `cap-pending`, because a record-type rule claims each one first: 9 `user_workflow` rows → `unknown`; 8 `release_gate` rows → `not_implemented`. That is the intended precedence — a gate with no evidence artefact is `not_implemented` whatever the older status said, and an ID reused for a different journey cannot inherit a status at all.

Two vocabulary values therefore go unused by any derivation, and the reason is worth stating because it is a modelling limit of the older pack, not of this one. `configuration_dependent` is the exact right label for the metered model route — code complete, price table populated, unusable until four variables and a vault entry exist — but the audit matrix models that surface as *tasks* (`M-P1-02`/`03`/`05`), whose prior status is `implemented` with an empty `blocking_owner_decision`, so they land on `working_with_limitations`. The provider rows themselves were never matrix rows. `broken` is the right label for the scheduled job path, which has an exit status of `0xC000013A` and no `ok` completion recorded; again there is no matrix row for it. Both belong to `OPEN_GAPS_AND_BLOCKERS.md` (G-3, G-4) rather than being forced into a row that cannot carry them. §5 gives the provider figures directly.

Rule firings across all 218 rows: `cat-no-carrier` 67 · `cap-tested-0rows` 47 · `doc-relocated` 28 · `ws-unjoined` 17 · `uj-collided` 9 · `gate-unrun` 8 · `cap-verified-not-live` 7 · `dec-open` 7 · `doc-absent` 7 · `cap-partial` 6 · `cap-blocked-owner` 4 · `cap-absent` 3 · `cap-verified-live` 3 · `cap-no-testref` 2 · `dec-decided` 1 · `doc-at-path` 1 · `gate-asserted` 1

Cross-check against the older pack, which counts the 36 required documents as 1 at the exact path, 28 with a keyword-matched equivalent and 7 with no candidate: this run measures `{'not_implemented': 7, 'working_with_limitations': 28, 'verified_working': 1}` independently. Agrees.

Aggregate by new value: `working_with_limitations` 85 · `proposed` 67 · `unknown` 26 · `not_implemented` 18 · `deferred` 11 · `partially_implemented` 6 · `verified_working` 5.

Test modes do not upgrade cleanly either. **No row anywhere in this reconciliation can claim live evidence.** Everything with test coverage reaches at most `isolated_integration`, because the contract runs tests against temporary data roots; `staging_or_sandbox_live` and `production_live_verified` are both empty sets. Tally: `none (the manifest's four modes do not cover an untested row)` 150 · `isolated_integration` 67 · `mocked_unit_or_contract` 1.

150 of 218 rows carry **no test reference at all**, which makes `FB-05` (the validation harness) the pivot of the programme rather than a preliminary: every certification task downstream of it needs a place to put evidence that does not exist yet.

Full per-row detail is `PRIOR_TASK_STATUS_MATRIX.csv` (218 rows, 15 columns, sha256 `371a079207e8dbe7`).

## 5. The API/LLM surface, carried forward

`FB-06` asks to validate model/provider adapters and Settings integration. The reconciliation state of that surface, re-measured here:

| probe | measured |
| --- | --- |
| `anthropic-cloud` | cost `paid`, state `unchecked`, last checked `never` |
| `google-cloud` | cost `paid`, state `unchecked`, last checked `never` |
| `openai-cloud` | cost `paid`, state `unchecked`, last checked `never` |
| providers ever actually called | {'ollama': 312} |
| models used by `agent_runs` | {'deepseek-r1:latest': 338} |
| `secret_refs` rows | 0 |
| `budget_ledger` rows / recorded spend | 0 / 0.0 INR |
| `model_prices` rows | 3 |
| `.env` present / `.env.example` variables | False / 17 (no API-key name among them) |
| variables the Studio settings surface knows | none of the six cloud keys |
| FX guard refuses without a rate | yes (`lexbrief/budget.py`) |
| configured default vendor | `ollama` |

Reading: the transport, the host allowlist, the vault-by-name credential path and the price table are all implemented, and `unchecked` is the *designed* state for a metered route rather than a gap. What is absent is configuration and a surface to configure it from — `M-P1-04` is the one task in this area at `not_implemented`, and none of the six cloud variables appear in the settings panel.

## 6. What the new plan references — and one collision that looks like a match

Joining all 218 prior IDs into the new manifest's task-scope text produces four outcomes, and the distinction matters: `genuine` means the new manifest defines that ID with the same title; `substring` means the characters matched but the new manifest never defines the ID; `COLLIDED` means the ID exists in both and names **different things**.

| basis | rows |
| --- | --- |
| `genuine` | 67 |
| `COLLIDED` | 9 |
| `substring` | 0 |
| `absent` | 142 |

**Genuine — the 67 catalogue rows.** `FB-13` names `AGT-CORE-01`…`AGT-CORE-13`, `FB-14`/`FB-15` name the 30 profiles, `FB-16` names `SKL-001`…`SKL-024`, and the ID sets are equal to the audit matrix with title agreement measured at `core_agent` 13/13, `specialist_profile` 30/30, `skill` 24/24.

**The collision — `UJ-01`…`UJ-09`.** The old `primary_user_workflows` and this manifest's `required_product_journeys` reuse the same nine IDs for entirely different journeys. A naive substring join reports all nine as matched and maps them straight onto `FB-19`; that mapping is false and this pack refuses to make it.

| ID | `tasks.json` meant | this manifest means |
| --- | --- | --- |
| `UJ-01` | First-time setup | Legal development |
| `UJ-02` | Add API provider | Legislation lifecycle |
| `UJ-03` | Research a question | Banking/finance update |
| `UJ-04` | Scheduled intelligence monitoring | Accounting/tax query |
| `UJ-05` | Research to editorial | AI/technology research |
| `UJ-06` | Approve and publish | Automotive analysis |
| `UJ-07` | Configure agent | Cross-domain synthesis |
| `UJ-08` | Ingest into RAG | Owner project milestone |
| `UJ-09` | Change model provider | Weekly intelligence briefing |

A consequence worth naming: the old register's `UJ-02 Add API provider` and `UJ-09 Change model provider` have **no counterpart** in the new 12 journeys, which are all domain-research journeys. The provider-onboarding and model-switching workflows are the exact subject of your last two questions, and they drop out of the plan entirely unless `FB-04` puts them back. `FB-06` tests adapters and Settings, not the operator journey of connecting a provider.

**The rest.** 151 of 218 prior rows — every `M-` task, every engine, every workspace, every `OD-` decision and every required document — appear nowhere in the new manifest.

Neither document is wrong, but this sits against `FB-00`'s own acceptance clause, "No existing task ID or historical report is silently discarded". A plan that continues from a register it never cites will lose that register in practice, and a shared ID namespace with divergent content is worse than a collision, because it reads as a match. `FB-04` is the task that fixes this. `PRIOR_TASK_STATUS_MATRIX.csv` carries both `fb_task_where_addressed` and `join_basis` so every link in it is assertable.

## 7. Carried-over blockers, re-measured where cheap

| item | state now |
| --- | --- |
| open job rows | 54 `deferred` · 1 `queued` |
| oldest open job | 394.34 h |
| last job completed `ok` | 2026-12-19T02:07:23+00:00 |
| owner decisions still open | 7 of 8 (`OD-02`…`OD-08`) |
| the two `Agent_J` trees | `C:\LexBrief` at `0d68f3b`, `Agent_j` at `114e9d5`, zero shared objects |
| publish state | no commit, no push; the audit pack itself is still `?? docs/manifest_v1/` |

`FB-02` requires a fresh test baseline "on the exact current HEAD". Record the consequence of the last row above before that runs: HEAD `0d68f3b` does **not** contain `docs/manifest_v1/` or the two authorised documentation edits, so a baseline taken against it is not reproducible from committed state. Left uncommitted deliberately, per the git-safety clause; noted as a limitation rather than resolved.

## 8. The next executable Goal, from verified dependencies

FB-00 acceptance asks for this. Walking the new plan's own `depends_on` graph against what is actually verified:

| order | task | ready now? | why |
| --- | --- | --- | --- |
| 1 | `FB-00` | yes (this document) | depends on nothing |
| 2 | `FB-01` | yes | `FB-00`; guardrails are inspection plus a reviewable plan, no production mutation |
| 2 | `FB-03` | yes | `FB-00` only; largely answerable from the existing pack |
| 3 | `FB-02` | with a caveat | needs `FB-01`; runs the suite, which the previous engagement scoped out — an explicit decision, and see §7 on the SHA |
| 4 | `FB-04` | after `FB-02`/`FB-03` | the traceability matrix that fixes §6 |
| 5 | `FB-05` | after `FB-04` | harness work; `plan_then_implement` |
| — | `FB-09`…`FB-16` | **no** | blocked on the §3 carrier gap, not on `FB-05` alone |
| — | `FB-19`/`FB-20` | **no** | depend on the certification block |
| — | `FB-21`…`FB-26` | **no** | depend on `FB-17`/`FB-18` |

Recommended next Goal: **`FB-01` and `FB-03`**, both `inspect`-class, both safe on the live tree, and neither needing a test run or a source edit. `FB-02` should be a separate approved decision because running the suite is the first action in this programme that executes code rather than reading it, and it is the step the earlier engagement was explicitly scoped to avoid.

## 9. Honesty accounting

- `PENDING_ROWS 0` — every `pending` above is a probe that did not return, not an estimate.
- No status in the CSV was carried over unchanged from the audit without a rule; the rules are §4 and the per-row basis is `status_basis`.
- The audit pack was **not** re-verified in this run. Its own harness (`EVIDENCE_INDEX.md`) reported `FAILS 0` at HEAD `0d68f3b`; if that tree has moved, re-run it before trusting these rows.
- `carrier_in_source` for catalogue rows is a `git grep` of the literal ID. An implementation that exists but uses a different internal name would read `no`; that is a naming question `FB-04` should settle, not a claim that the capability is absent.
- The CSV is **not byte-stable across runs**: 67 `evidence_ref` cells stamp the run time of their `git grep`, so `FB00_ARTEFACT_LEDGER.md` sha values change on every regeneration while the row count and both tallies do not. Compare tallies, not digests, when checking whether the tree moved.

---

Generated by `docs/final_build/_generate_prior_reconciliation.py`. Transcript: `_generate_prior_reconciliation_log.txt`. Inputs: `docs/manifest_v1/MANIFEST_TRACEABILITY_MATRIX.csv` and `LexBrief_Final_Build_and_Validation_Plan.json`.
