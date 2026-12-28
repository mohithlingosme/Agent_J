# FB-00 — Open gaps and blockers

MEASURED_AT_COMMIT `5215b72` · measured 2026-12-28T06:50:47+00:00 · severity uses the new manifest's own `defect_severity_proposal`. P0 and P1 are release blockers unless the owner explicitly accepts them as limitations, which `policy` permits and silence does not.

| id | sev | gap | measured evidence | blocks | disposition |
| --- | --- | --- | --- | --- | --- |
| **G-1** | P0 | The 67 catalogue entries have no runtime carrier | `git grep` of 9 catalogue prefixes under `lexbrief/` returns 0 hits; `agents` = 0 rows; no `skills`/`prompts`/`domain_specialist_profiles` table; `AGT-CORE%` occurs 0 times in the live DB. | FB-09, FB-12, FB-13, FB-14, FB-15, FB-16 | Engineering, then an owner decision on whether a carrier is in release scope at all. |
| **G-2** | P0 | No live evidence exists for anything | 0 rows can claim `production_live_verified`; `production_exercised` is `false` for all 38 task rows; `agent_runs` names one model (deepseek-r1:latest). | every FB acceptance clause | Engineering — an exercise run against an isolated data root. |
| **G-3** | P1 | Metered model route cannot be enabled by the operator | 6 cloud variables, of which the settings surface knows 0; `M-P1-04` is `not_started`; `secret_refs` = 0; FX guard raises without a positive rate; default vendor `ollama`. | FB-06, FB-23 | Mixed: `M-P1-04` is engineering; OD-02/OD-03 are owner gates. |
| **G-4** | P0 | Queue SLO fails and the backlog is unattended | 56 open rows; oldest 395.57 h; last `ok` completion 2026-12-19T02:07:23+00:00. | R11 sign-off, FB-22, FB-25 | Owner decision D-1 (drain / cancel / leave). |
| **G-5** | P1 | Two repositories, one remote, no shared history | `C:\LexBrief` at `5215b72` (11 commits) and `Agent_j` at `114e9d5`; `git merge-base HEAD 114e9d5` returns nothing — exit 1, the histories remain unrelated (re-checked this run). `origin/main` = `5215b72`; the prior tip survives as `refs/heads/archive/agent-j-main-20261228`. | FB-01, FB-25, and any `git push` | **Overtaken by events** — resolved 2026-12-28 by the owner-authorised force-push of `main`, with the old tip retained server-side. Destructive either way; `P0_GATE_SUMMARY.md:62` recorded force-push as "Not proposed" and is now stale. |
| **G-6** | P1 | Evidence is not in version control | `docs/manifest_v1` tracked 19 · `docs/final_build` tracked 6 at HEAD `5215b72` · 19 path(s) in them uncommitted. | FB-00 acceptance, FB-02 SHA recording | **Closed** for the committed portion (owner authorisation used, commit `5215b72`); the residual uncommitted paths are those written by this run. |
| **G-7** | P2 | The new plan does not cite the register it continues from | 151 of 218 prior IDs appear nowhere in the FB manifest. | FB-00 acceptance clause on silent discarding | Engineering — `FB-04` traceability. |
| **G-8** | P2 | Three competing gate ID spaces and one reused phase label | `GATE-0`…`GATE-8` (9), `RFG-0`…`RFG-6` (7), and releases `R0`…`R11`; `F5` labels 3 distinct phases. | FB-04, FB-25 | Owner decision D-2 (which register governs). |
| **G-9** | P2 | Three disagreeing migration ledgers | recorded in `OWNER_DECISION_LIST.md` §7: `schema_migrations` 12 rows, `max(cast(version as integer))` 17, naive `max()` 9, `PRAGMA user_version` 0. | FB-18 | Owner decision D-5. |
| **G-10** | P1 | `UJ-01`…`UJ-09` mean different things in the two registers | All 9 shared IDs have non-matching titles: old `UJ-02` is 'Add API provider', new `UJ-02` is 'Legislation lifecycle'. A substring join maps all nine onto `FB-19` as if they were the same workflow. | FB-00 acceptance, FB-04, FB-19 | Engineering — rename to a distinct namespace before FB-04 builds the matrix. |
| **G-11** | P1 | Provider-onboarding journeys dropped from the plan | Old `UJ-02 Add API provider` and `UJ-09 Change model provider` have no counterpart among the 12 new journeys; `FB-06` verifies adapters, not the operator flow. | FB-06, FB-17, FB-19 | Engineering, or an owner decision that provider onboarding is out of release scope. |

## G-1 in full, because the table cell cannot hold it

This is the one gap that changes the shape of the programme rather than scheduling inside it. `FB-09` asks to "verify all 13 core roles and 30 domain profiles have explicit runtime classifications and enabled/disabled state" and accepts "every enabled role has a versioned schema and capability declaration". The `agents` table has the right columns — `agent_id`, `name`, `role`, `description`, `enabled`, `provider`, `model`, `prompt_version`, `tools_json` — and 0 rows. `FB-16` asks for a manifest, input/output schema, tool allow-list, permission scope, provenance, tests, versioning and rollback per skill. The word `skill` appears in 0 modules under `lexbrief/`.

`ENG-05 Skill Execution` was already recorded as the single unimplemented engine in `docs/architecture/ARCHITECTURE_RECONCILIATION.md`. `FB-00` confirms it from the other direction: the catalogue IDs themselves are absent, not merely their tests.

Two consequences worth being explicit about. First, `FB-13`/`FB-14`/`FB-15` are not "run the golden sets and report" — they are "build the profile runtime, then run the golden sets", which is a different quantity of work than the plan implies. Second, this is not automatically bad news: the manifest's own rule that "an unimplemented or untested item remains disabled, research-only, manual-review-only or deferred" gives every one of the 67 entries a legitimate landing status today. `PRIOR_TASK_STATUS_MATRIX.csv` assigns `proposed` to all of them on that basis.

## What is *not* a gap

- The metered cloud transport. `lexbrief/ai/cloud.py` implements all three vendor envelopes, `policy.CLOUD_MODEL_HOSTS` pins one host per vendor, and the credential is resolved by vault *name* with the value never logged. It is correctly `unchecked`, because `lexbrief/providers/checks.py` refuses to call a metered route available on the strength of a free probe.
- `FB-00` itself. It is `inspect_and_reconcile` and it ran read-only; the database refused a write in this run (`mode=ro, write refused (attempt to write a readonly database)`).
- The 67 catalogue IDs joining cleanly. The 13 + 30 + 24 sets in the new manifest are **set-identical** to the audit matrix with matching titles — no renumbering to reconcile. The `FB-*` and `RFG-*` task spaces are new and collide with nothing in either existing register. Only the `UJ-*` journey namespace is compromised; see G-10.

## Drift and pending accounting

- inputs read: `MANIFEST_TRACEABILITY_MATRIX.csv` (218 rows, mtime 2026-12-27T19:04:26+00:00), `LexBrief_Final_Build_and_Validation_Plan.json` (sha256 `c241264a5d8aae6b`).
- `EVIDENCE_INDEX.md` from the reused pack was **not** re-run here; its reported result was `FAILS 0` at the commit above.
- `PENDING_ROWS 0` across both documents.

Generated by `docs/final_build/_generate_prior_reconciliation.py`.
