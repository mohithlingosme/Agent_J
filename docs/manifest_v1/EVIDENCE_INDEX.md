# Evidence index — every artefact, every figure, every self-check

MEASURED_AT_COMMIT `0d68f3b952ba2ad7fa3fb4aa354d81ecfbb3a72c` · measured 2026-12-27T19:04:31+00:00 · `git rev-list --count HEAD` = 10.

Two jobs. It is the **ledger** for the pack — sha256 and byte size for every file, so any hand-edit is detectable — and it is the **harness** for the plan's verification list, so the crosswalk can be re-checked with one command rather than by reading.

## 1. Drift assertion

| committed claim | now | verdict |
| --- | --- | --- |
| `P0_GATE_SUMMARY.md` records HEAD `30389d4` | `0d68f3b` | **STALE: measured 30389d4, now 0d68f3b** |
| `P0_GATE_SUMMARY.md` records 9 commits | 10 | **STALE: measured 9, now 10** |

That is the failure mode this pack is built to avoid: the committed audit pack went stale the moment the commit that regenerated it landed. The row above will print STALE rather than silently agree with a number from history.

## 2. Source inputs

| input | bytes | sha256 |
| --- | --- | --- |
| master manifest `tasks.json` | 77439 | `0d31e84eca3aa5b0bea8775816127fe17e82db2fb9c055c75dc4747ac744bd02` |
| live database (opened `mode=ro`) | 69181440 | `fdc7329249223b5ac10b8920de1a2f873bf29188d3024185b8fb3b0a003a87b3` |
| crosswalk CSV (authoritative for every projection) | 297969 | `3eee5d82336742579b4fa0b5ee741392ff0606944521267f693381c512c1dee6` |

## 3. Figures and where each was measured

| figure | value | measured by |
| --- | --- | --- |
| crosswalk rows | 218 | row census over the CSV in this run |
| manifest tasks | 38 | `record_type == task` |
| pending rows | 17 | status tally — `pending` is reserved for probes that did not run |
| repository HEAD | 0d68f3b | `git rev-parse HEAD` |
| commit count | 10 | `git rev-list --count HEAD` |
| tracked paths | 698 | `git ls-files` |
| live tables | 115 | `sqlite3` `mode=ro` |
| zero-row tables | 89 | `select 1 … limit 1` per table |
| job rows by status | `deferred` 54, `error` 5, `ok` 11, `queued` 1 | `jobs` group by status |
| FR rows | 75 | parse of `docs/requirements/FUNCTIONAL_REQUIREMENTS_TRACEABILITY.md` by `_generate_manifest_matrix.py` |
| gate evidence dirs | 12 | glob `docs/evidence/r*/gate` |

## 4. Verification checks

Plan §Verification, run against the artefacts as they sit on disk right now.

| # | check | result |
| --- | --- | --- |
| 1 | every `MEASURED_AT_COMMIT` stamp in the pack resolves to the HEAD this run measured (`0d68f3b`) | **OK** — 4 stamped outputs, 0 off-HEAD; 3/4 generators emit the stamp |
| 2 | row census matches the manifest's own per-type counts | **OK** — 218 rows, tally below |
| 3a | all `manifest_id` values join to `tasks.json` | **OK** — 0 orphans |
| 3b | `depends_on` resolves with no dangling reference | **OK** — 0 dangling |
| 4a | every cited evidence path exists | **OK** — 0 missing |
| 4b | no existence-claiming field (`modules`, `tests`, `evidence_files`, `resolved_paths`) cites `docs/release/` | **OK** — 0 rows |
| 4c | `docs/release/` appears only where the manifest *declared* it as a deliverable | 2 rows (`P9-01, P9-02`) — expected: that directory does not exist, and the row statuses say so |
| 5b | seven rows spot-checked across five record types against `git ls-files` and `mode=ro` counts | **OK** — 7 rows checked, 0 disagreements |
| 5 | a task with a zero-row target is never `verified`, unless the cap bypass is declared in its rationale | **OK** — 0 violations, 4 declared exceptions (`P0-01, P0-02, P0-03, P0-04`) |
| 6 | working tree holds only the expected changes | see §6 |
| 7 | queue moved only via a scheduled task | `QUEUE_DIAGNOSIS.md` §5 |

| record_type | rows | expected |
| --- | --- | --- |
| `task` | 38 | 38 ✓ |
| `engine` | 34 | 34 ✓ |
| `core_agent` | 13 | 13 ✓ |
| `specialist_profile` | 30 | 30 ✓ |
| `skill` | 24 | 24 ✓ |
| `workspace` | 17 | 17 ✓ |
| `user_workflow` | 9 | 9 ✓ |
| `release_gate` | 9 | 9 ✓ |
| `owner_decision` | 8 | 8 ✓ |
| `required_documentation` | 36 | 36 ✓ |
| **total** | **218** | **218** |

**No check failed.** Nothing in this pack asserts a status the tree cannot reproduce.

## 5. Reproducibility

- previous run 2026-12-27T19:03:48+00:00: row count 218 → 218, status tally **unchanged**, CSV sha changed
- statuses are the claim this pack defends, so they are the field compared; 63 rows carry `live_row_counts`, which is read from the running database and is **expected to move** between passes because the scheduled writers are live. A byte-identical claim would be false here — the queue and `agent_runs` are being written while this audit runs.
- unchanged across runs by construction: `MEASURED_AT_COMMIT` (`0d68f3b`), row census, `depends_on` graph, and the two source-constant reads
- the queue age cells drift by seconds per run by design (`QUEUE_DIAGNOSIS.md` reports the oldest open job measured at its own pass)

### Spot-check detail

| row | csv status | modules in `git ls-files` | recomputed live counts |
| --- | --- | --- | --- |
| `task/P0-03` | verified | 5/5 | — no target tables named |
| `task/P1-01` | implemented | 14/14 | `analytics_events`=0 (csv 0) ✓, `audit_logs`=0 (csv 0) ✓, `brand_pillars`=0 (csv 0) ✓, `brand_profiles`=0 (csv 0) ✓ |
| `task/P4-02` | not_started | 0/0 | `agents`=0 (csv 0) ✓ |
| `task/P9-01` | implemented | 14/14 | `analytics_events`=0 (csv 0) ✓, `audit_logs`=0 (csv 0) ✓, `brand_pillars`=0 (csv 0) ✓, `brand_profiles`=0 (csv 0) ✓ |
| `engine/ENG-05` | not_started | 0/0 | — no target tables named |
| `owner_decision/OD-02` | blocked | 0/0 | — no target tables named |
| `release_gate/GATE-0` | verified | 0/0 | — no target tables named |

Picked to span the status vocabulary rather than confirm one claim: a documentation-verified task, two `implemented` rows whose modules all resolve, a `not_started` task and engine with nothing to find, an open owner decision, and the one release gate with evidence. The `✓` marks a CSV cell that still matches the database at index-generation time, which is the same comparison a reader can redo.

## 6. Artefact ledger

| file | bytes | sha256 |
| --- | --- | --- |
| `_generate_backlog.py` | 17666 | `b28988c033d37a62855728feefa4bf3d62a71c3dc2f1c4cf10589e1244bb1025` |
| `_generate_backlog_log.txt` | 1026 | `596beac86807b01e42032058b3ec926d54c575f97deb53dd5ffcf34774c049b4` |
| `_generate_decisions.py` | 29026 | `e1b0b38a599c82929f890213650515d5204e85933386b2e8d7927edb602e070d` |
| `_generate_decisions_log.txt` | 1985 | `d5e423f7a2aba4d83dfdacab3182a48656d4eea9479fa084a4b9ae7e69887a15` |
| `_generate_evidence_index.py` | 20583 | `36e8722ce4423147335af6b59e84727c474dec30b8271978a64cec18605fabdb` |
| `_generate_evidence_index_log.txt` | 1272 | `7c6235ff3f10d56f6848207349adc6493bd26913fa62790943c84090b0b20fe8` |
| `_generate_log.txt` | 6338 | `717164d212b47b1b6467a0f55e6c12d7dc2d3c02bea3bac2704bc02dc33d5f2e` |
| `_generate_manifest_matrix.py` | 48143 | `555f34e394b3fbc7447054104367b619db348b97727bb13dd6a643a523574713` |
| `_generate_manifest_matrix.py.sha256` | 64 | `09bb90b15771619fd0ca7309e550cab1207c2b405de7d903f181ef34837d0ad6` |
| `_generate_queue_diagnosis.py` | 47696 | `e6161ad70f9940a1071eff7228dcebc4e25b59d41a16a8878957782e322c4646` |
| `_generate_queue_diagnosis_log.txt` | 4396 | `d90be047c6c1f61ad8a0f94731deea7aea9c124a07785d073f4330241418c81d` |
| `_repro_snapshot.json` | 357 | `1170f15c7ea2da3324e550cae64914521235db061513fec45c77b74023e83098` |
| `CORRECTED_BACKLOG.md` | 41473 | `6c3e7aba53f1891ddc91891c54c20d9851c63f1cbee3054be5cc93f2c37a5a36` |
| `MANIFEST_SOURCE_RECORD.md` | 2306 | `c69314cf3e34d9085410b2ff743375db5821776c750cc4f5fee2f0dfbcd410aa` |
| `MANIFEST_TRACEABILITY_MATRIX.csv` | 297969 | `3eee5d82336742579b4fa0b5ee741392ff0606944521267f693381c512c1dee6` |
| `MANIFEST_TRACEABILITY_MATRIX.md` | 14655 | `e283b1dd02fc0238ba117d592943ce25bedfd4fdfcc39c2365660e2de24b3aa2` |
| `OWNER_DECISION_LIST.md` | 13317 | `01a6dc07e24b8828b5e771b8247426386f6c8e6d3cf569a04a9a12261feea2ca` |
| `QUEUE_DIAGNOSIS.md` | 21718 | `ca1b39037a1efaac013472a71152dd08b4843e5dc8de6cba33283434f81e8f36` |

Reproduce the pack with, in order:

```
python docs/manifest_v1/_generate_manifest_matrix.py
python docs/manifest_v1/_generate_queue_diagnosis.py
python docs/manifest_v1/_generate_backlog.py
python docs/manifest_v1/_generate_decisions.py
python docs/manifest_v1/_generate_evidence_index.py
```

Each output must be byte-identical apart from `measured_at`, the HEAD fields and the sha256 this table records. A figure that changes on re-run is a figure that was typed.

## 7. Working tree at authoring time

```
M docs/architecture/ARCHITECTURE_RECONCILIATION.md
 M docs/phase0/IMPLEMENTATION_BACKLOG.md
 D todo.md.txt
?? docs/manifest_v1/
?? docs/onboarding/
```

Expected and authorised: everything under `docs/manifest_v1/` is new, plus the two approved documentation edits (`docs/phase0/IMPLEMENTATION_BACKLOG.md` banner, `docs/architecture/ARCHITECTURE_RECONCILIATION.md` citation). `D todo.md.txt` and `?? docs/onboarding/` predate this audit and were left alone. No commit was made and nothing was pushed.

---

Generated by `docs/manifest_v1/_generate_evidence_index.py`. Transcript: `_generate_evidence_index_log.txt`.

