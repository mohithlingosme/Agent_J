# Owner decision list — what is genuinely yours

MEASURED_AT_COMMIT `0d68f3b952ba2ad7fa3fb4aa354d81ecfbb3a72c` · branch `main` · measured 2026-12-27T19:04:29+00:00 · `git rev-list --count HEAD` = 10.

This is the **decision** list, not the work list. Everything here is blocked on a choice only the owner can make; nothing here is an engineering task. Numbers come from three places and each is labelled: re-measured against the live database and repository in this run, projected from `MANIFEST_TRACEABILITY_MATRIX.csv`, or quoted from `QUEUE_DIAGNOSIS.md` / `CORRECTED_BACKLOG.md` and checked for drift below.

| posture | value |
| --- | --- |
| database opened | `mode=ro` URI, ok - writes refused (`attempt to write a readonly database`) |
| live tables | 115 |
| worker invoked | none |
| job cancelled | none |
| committed / pushed | neither |
| writes made | two documentation edits, separately approved |

## 1. The short version

Nothing on this list is urgent except item **D-1**. There are 8 owner decisions declared by the manifest (`OD-01, OD-02, OD-03, OD-04, OD-05, OD-06, OD-07, OD-08`), of which 1 is decided, and **4** of the 38 manifest tasks carry an owner gate as their `blocking_owner_decision`. The remaining 30 tasks are blocked on **work**, not on you — and 25 of those need an exercise run, not code.

| # | decision | blocks | what happens if it stays open |
| --- | --- | --- | --- |
| **D-1** | Drain or cancel the 55-row open job backlog | R11 `slo_state` → gate #13 sign-off → the release | R11 cannot be signed; each blocked pass re-parks with `retry_in_minutes = 30.0` |
| **D-2** | Which register governs delivery — the 38-task manifest or the 89-task personal-brand programme | every future phase plan | two roadmaps, neither cross-referenced, both claiming `P0`/`P1` priority |
| **D-3** | Reconcile the two `Agent_J.git` histories before the next push | any publish from `C:\LexBrief` | a push either fails or clobbers the other tree |
| **D-4** | Approve provider credentials, paid use, publishing and deployment (OD-02…OD-08) | 4 tasks, every external-facing surface | the system stays local-only by construction — which may be the correct answer |
| **D-5** | Pick one authoritative migration ledger | every future schema change | three ledgers disagree: `max(cast(version as integer))` = 17, a naive `max(version)` over TEXT returns `9`, `PRAGMA user_version` = 0 |

## 2. OD-01…OD-08, re-measured against the manifest's own rows

Statuses are the matrix's `status_assigned` for the `owner_decision` rows; the constraint column is what the codebase currently assumes in the absence of an answer.

| ID | what is being asked | status | what it actually blocks today |
| --- | --- | --- | --- |
| `OD-01` | Confirm authoritative codebase when local workspace and public GitHub tree differ. | verified | resolved — `C:\LexBrief` is authoritative, `Agent_J` is the publish target (`ADR-031`). It re-opened the moment the two histories were found to share zero objects; see D-3. |
| `OD-02` | Approve actual provider credentials and live external API connections. | blocked | Nothing runs against a real provider. `providers` holds rows but no credential is live; every gate-critical test passes on a temporary data root. |
| `OD-03` | Approve paid provider use or changes to documented budget envelope. | blocked | Budget limits are enforced in code (`lexbrief/budget.py:43` `BUDGET_INR`), so paid use is refused rather than unbounded. Raising the envelope is a spend decision. |
| `OD-04` | Approve public deployment  DNS/domain changes and public identity changes. | blocked | No public deployment, no DNS change, no identity change happens. `publications` and `publish_controls` hold legacy rows only. |
| `OD-05` | Approve social publishing permissions and authority. | blocked | Social publishing cannot proceed; the schedulers write locally and stop at the boundary. |
| `OD-06` | Confirm personal biography  qualifications  projects  achievements  photos and public positioning. | blocked | Biography, qualifications and positioning are owner content, not engineering. This is the gate that no amount of code opens. |
| `OD-07` | Approve cloud host  region and any data transfer outside the local environment. | blocked | The system stays on this host. Nothing leaves the machine, which is why the 8 GB RAM floor in D-6 matters. |
| `OD-08` | Approve production database migrations or destructive data operations. | blocked | No migration runs against the live database from an automated path. Migrations v12–v17 exist as modules; this audit did not run any. |

Reading the row set as a whole: **4** manifest tasks name the `OD-01…OD-08` set as their blocker — `M-P3-03, M-P5-01, M-P7-02, M-P9-02`. The manifest does not say *which* of the eight each one needs, so this list deliberately does not invent that mapping.

## 3. OWNER_ACTIONS gates #13 and #14 — the ones already on the record

`docs/operations/OWNER_ACTIONS.md` carries both as Pending, measured 2026-12-18T16:52Z / 17:33Z. Those figures are **superseded** by the re-measurement below, taken in this run.

| gate | committed claim (2026-12-18) | measured now | drift |
| --- | --- | --- | --- |
| #14 queue | 50 open jobs (49 `deferred`, 1 `queued`), oldest 165.60 h, cause "below the 256 MB inference headroom" | **55 open** (54 `deferred`, 1 `queued`), oldest 383.79 h; the 256 MB text is the cause for only a minority of rows | backlog **+5**; cause is wrong — `QUEUE_DIAGNOSIS.md` §2 |
| #14 last success | not stated | no job has completed `ok` in **8.71 d** | the queue is not merely blocked, it is unattended |
| #13 sign-off | 7 of 8 engineering items pass, `slo_state` `fail`, `engineering_ready: false` | `checklist.json` `engineering_ready: false`, items `fail` 1, `pass` 7, `pending_owner` 1 | unchanged in kind — #13 stays refused until #14 clears |

Gate #13 is mechanically dependent on #14, so it is not two decisions. Sign-off is refused while `slo_state` fails, and `slo_state` reads `queue_backlog` (`lexbrief/hardening.py:99`) whose target is "no open job, or oldest at most 24 h" with `at_risk` at 48 h. The oldest open job is 383.79 h old, so **no amount of draining below the age threshold clears it either** — the backlog has to reach zero open rows, or the SLO has to change, and changing an SLO to make a gate pass is itself your call.

## 4. D-1 — the queue, with the cost of each option measured

Full detail in `QUEUE_DIAGNOSIS.md` (sha256 `ca1b39037a1efaac…`). The short form: 55 open rows are not 55 jobs.

| option | what it does | measured consequence |
| --- | --- | --- |
| **Drain** | run `python -m lexbrief.worker` until the queue empties | 7.50 h serial, 2.18 h after de-duplicating the targets, `0.00` INR recorded spend (every open row is a local `ollama` call) |
| **Cancel** | `JobStore.cancel(job_id, reason=…)` per job | the 55 rows are 16 distinct targets, and `evidence_claims` already holds 221 claims across the queued targets, so the recorded evidence lost is smaller than the row count suggests |
| **Do nothing** | leave it | R11 stays unsigned; the 38 pre-fix rows never expire on their own (`attempts=0`, `max_attempts=0`), and the keyed re-minting that created them is fixed in HEAD but cannot reach them |

Nothing here needs a decision about *correctness* — `queue_job_id` in `lexbrief/ai/gateway.py:103` already derives a stable key, so re-minting stopped. The residue is history, and the only live question is whether you want the work it represents.

| live open rows | by kind |
| --- | --- |
| 55 | `model.extraction` 49 · `model.brief` 2 · `model.pack-review` 1 · `model.caption` 1 · `model.brief-length-repair` 1 · `migration.claim` 1 |

## 5. D-2 — two registers, one roadmap

Plan step 5 was asked to flag this rather than resolve it. Measured from `CORRECTED_BACKLOG.md` §4: the manifest has 38 tasks, `docs/personal_brand_v1/TASK_TRACEABILITY_MATRIX.csv` has 89, they share **no** task IDs, and their topical overlap is thin — so this is a governance question, not a de-duplication exercise. The collision that *does* exist is with `docs/phase0/IMPLEMENTATION_BACKLOG.md`, which is why that file now carries a superseded banner and manifest IDs are namespaced `M-`.

Concretely, the choice changes what gets built next: the manifest's remaining 34 tasks sort into 16 waves whose first 25 need an exercise run, while the brand programme's 89 tasks were audited against a tree that predates R0–R11.

## 6. D-3 — the publish conflict

`ADR-031` settles *which tree is authoritative* but not *how the two get reconciled*. They share no commits: `git merge-base --is-ancestor 114e9d5 HEAD` returns `fatal: Not a valid object name 114e9d5`. Both remotes point at the same `Agent_J.git`.

| fact | value |
| --- | --- |
| `C:\LexBrief` HEAD | `0d68f3b` · 10 commits · branch `main` |
| `Agent_j` HEAD | `114e9d5` · 2 commits (`git -C` against that checkout in this run) |
| shared history | none |
| working tree here | 5 entries: `M docs/architecture/ARCHITECTURE_RECONCILIATION.md`, `M docs/phase0/IMPLEMENTATION_BACKLOG.md`, `D todo.md.txt`, `?? docs/manifest_v1/`, `?? docs/onboarding/` |

The audit made no attempt to resolve this and no push. Any resolution is destructive to one side or requires an explicit `--allow-unrelated-histories` merge, which is exactly the class of action the execution contract reserves to you.

## 7. Three standing questions the manifest never asks

| # | question | measured state |
| --- | --- | --- |
| D-5 | Which migration ledger is authoritative? (12 rows disagree with `PRAGMA user_version` and with the module names on disk) | `schema_migrations` 12 rows, `max(cast(version as integer))` = 17, stored as TEXT so a naive `max()` returns `9`; `PRAGMA user_version` = 0; migration modules exist through `migrations_v17.py` |
| D-6 | Is the RAM floor right for this host? | the *dominant* blocker is the `FREE_BUT_QUEUED` pre-check against `settings.min_free_ram_mb` (default `1500` MB in `lexbrief/config.py`, overridable via `LEXBRIEF_MIN_FREE_RAM_MB`), not the `256` MB resident constant in `lexbrief/ai/client.py`. `.env` matches on `MIN_FREE_RAM|BUDGET|LEXBRIEF_ENV|PROVIDER`: `no matching keys` |
| D-7 | Should the scheduled writers be fixed first? | live `Get-ScheduledTask` state below; a blocked pre-check is the *designed* outcome, a non-zero exit is not |

| scheduled task | state | last run | next run | last result |
| --- | --- | --- | --- | --- |
| LexBrief Journalist | Ready | 12/27/2026 23:22:52 | 12/28/2026 01:22:52 | 3221225786 (`0xC000013A`) |
| LexBrief Work Selector | Ready | 12/28/2026 00:02:32 | 12/28/2026 01:02:32 | 0 (`0x00000000`) |

`docs/reconciliation/SCHEDULED_JOBS.csv` is stale against this table — the diagnosis records both readings side by side rather than trusting either.

## 8. What the release gates say about all of this

The matrix carries 9 `release_gate` rows, status distribution `{'verified': 1, 'pending': 8}`. `GATE-0` has an evidence document; `GATE-1`…`GATE-8` do not — they are named in `docs/reconciliation/` and nowhere exercised, which is why the corrected backlog shows 171 of 180 non-task rows still open.

No release decision is available yet: `engineering_ready` is `False` in the committed R11 checklist, so even a fully drained queue leaves you signing a checklist whose other items were last regenerated on the evidence that predates this audit.

## 9. Explicitly not on this list

- **Not your call:** the `M-P4-02` skill-carrier gap, the 67 catalogue rows (`core_agent` 13 · `skill` 24 · `specialist_profile` 30) that have no ID carrier in source, the workspace naming mismatch (17 manifest `UI-nn` IDs against 17 `DESTINATIONS` entries, with **0 joining on key**), and the 3 `partial` task rows. Those are engineering work with a known answer; `CORRECTED_BACKLOG.md` sequences them. The workspace count is a naming problem, not a missing-feature problem — matching them by title was an analyst reading, and this document does not present it as measured.
- **Not a decision, a correction:** `docs/architecture/ARCHITECTURE_RECONCILIATION.md` cited the SKL-001…024 gap as "P1-04 work". Under the manifest that is `M-P1-04` (frontend Settings); the skill task is `M-P4-02`. The citation is fixed; no scope changed.
- **Not asked:** secrets. Every credential gate above is phrased as *approve or decline*, never *paste a key into this chat*.

## 10. Drift and pending accounting

- `MEASURED_AT_COMMIT` `0d68f3b` re-read as `0d68f3b` at authoring time: **no drift**
- quoted sources generated at: `QUEUE_DIAGNOSIS.md` `0d68f3b`, `CORRECTED_BACKLOG.md` `0d68f3b`, this document `0d68f3b` — aligned
- `PENDING_ROWS 0` — every `pending` cell above is a probe that did not return, not an estimate.
- figures re-measured in this run: 4 job statuses, 115 tables, 2 scheduled tasks, 8 owner-decision rows, 9 release-gate rows

---

Generated by `docs/manifest_v1/_generate_decisions.py`. Transcript: `_generate_decisions_log.txt`. Re-run after `QUEUE_DIAGNOSIS.md` and `CORRECTED_BACKLOG.md` so the quotes cannot drift from what they quote.

