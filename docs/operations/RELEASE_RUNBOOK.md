# Release Runbook — LexBrief

Status: R11 implemented, 2026-12-18. Source: spec §25.1, §25.6, §26 (R11), §27.3, §27.4, §27.5; ADR-030. Tools: `scripts/release_gate.py`, `lexbrief/hardening.py`, `lexbrief/hardening_eval.py`, `scripts/restore.py` / `lexbrief/restore_cli.py`, `scripts/secret_scan.py`; tests `tests/test_r11_hardening.py`.

## 1. What a release decision needs

Spec §26 R11 exit gate: **"End-to-end and failure tests pass; release checklist signed."** The checklist is produced by `python -m lexbrief.hardening checklist`. It has nine items (eight engineering items plus the owner's sign-off); engineering items are measured from evidence files and live state, the owner item is **never** filled in by engineering.

| # | Item id | Passes when |
|---|---|---|
| 1 | `full_suite_gate` | the newest `release_gate_evidence.json` in the evidence directory has `result: "pass"`, `exit_code: 0`, `failed: 0`, `collected > 0`, and every gate check passed |
| 2 | `secret_scan_in_critical` | `tests/test_secret_scan.py` is listed in the gate's `critical_files`, with no critical failure and no unexpected critical skip |
| 3 | `hardening_evaluation` | `hardening_eval.json` has `passed: true`, no failed metrics, `model_calls: 0`, `network_calls: 0` |
| 4 | `restore_drill_proof` | `restore_drill.json` records `ok: true` (or a `report.ok: true`), otherwise the last drill on record in `backups_root/last_drill.txt` is ok |
| 5 | `failure_traceability` | all 20 spec §25.5 failure items map to test nodes that exist in the repository (`hardening.FAILURE_TEST_MAP`) |
| 6 | `end_to_end_traceability` | scenarios A (15 stages) and B (14 stages) of spec §25.3–§25.4 map to real test nodes (`hardening.E2E_SCENARIO_MAP`) |
| 7 | `slo_state` | no SLO is breached; overall `unmeasured` is unmeasured, not pass |
| 8 | `security_posture` | no security posture check fails (`hardening.security_posture`) |
| 9 | `owner_signoff` | `admin_root/release_signoff.json` names a signer and statement and its `checklist_digest` matches the current checklist — otherwise `pending_owner` |

Report fields: `items`, `counts`, `engineering_ready` (all eight engineering items pass), `ready_for_owner_signoff` (engineering ready and owner pending), `signed`, `checklist_digest` (sha256 over the canonical JSON of `[{id, state}]` **excluding** `owner_signoff`), and the evidence files read. Exit code is 0 when `engineering_ready`.

## 2. Evidence directory layout

Default evidence directory: `docs/evidence/r11/`. The checklist reads three files from it (or `--evidence-dir <dir>`):

| File | Written by |
|---|---|
| `release_gate_evidence.json` | `scripts/release_gate.py` (in its `--out` directory; copy it or pass that directory) |
| `hardening_eval.json` | `python -m lexbrief.hardening_eval --out docs\evidence\r11\hardening_eval.json` |
| `restore_drill.json` | the restore drill output saved by the operator (see §5) |

`load_evidence` reports unreadable or malformed files under `evidence.errors`; a missing file makes the dependent item `unmeasured` and therefore fails `engineering_ready`. There is no "skip the evidence" flag.

## 3. Procedure (run from the repository root on the 8 GB host)

Start with no other heavy process running (close the desktop panel and any local model server; one model call at a time). Do **not** edit repository files while the gate is running — the gate compares the dirty working tree before and after.

1. **Targeted tests and secret scan**

   ```bat
   .venv\Scripts\python.exe -m pytest tests\test_r11_hardening.py tests\test_secret_scan.py -q
   ```

2. **Hardening evaluation** (deterministic, offline, no model or network calls)

   ```bat
   .venv\Scripts\python.exe -m lexbrief.hardening_eval --json --out docs\evidence\r11\hardening_eval.json
   ```

   Exits 0 only when all five metrics are 1.0 (`slo_accuracy`, `security_posture_accuracy`, `release_checklist_accuracy`, `traceability_accuracy`, `offline_hygiene_accuracy`).

3. **Restore drill proof** — see §5. Save the drill's JSON report to `docs\evidence\r11\restore_drill.json`.

4. **Full release gate** (~28 minutes; no repository edits while it runs)

   ```bat
   .venv\Scripts\python.exe scripts\release_gate.py --out docs\evidence\r11\gate
   ```

   The gate runs the whole pytest suite on a copied database, checks the critical files (including `tests/test_r11_*.py`), and writes `release_gate_evidence.json`, `release_gate_evidence.md` and `gate_pytest.log` into the output directory. A non-`pass` result is a failed release: fix the cause and re-run the gate; never forward an earlier passing evidence file for a different tree.

5. **Checklist** (read-only; opens the database `mode=ro`)

   The checklist reads all three evidence files from one directory, so first copy the gate's JSON beside the other two:

   ```bat
   copy docs\evidence\r11\gate\release_gate_evidence.json docs\evidence\r11\release_gate_evidence.json
   .venv\Scripts\python.exe -m lexbrief.hardening checklist --json --out docs\evidence\r11\checklist.json
   ```

   (or pass `--evidence-dir <dir>` where all three files live). Read `engineering_ready`, `ready_for_owner_signoff`, `signed`, every item's `state` and the `checklist_digest`.

6. **Owner sign-off** — the owner only (§4).

7. **Record status** in `docs/implementation/IMPLEMENTATION_LOG.md`, `MASTER_ROADMAP.md`, `CHANGELOG.md` and the traceability table, quoting only measured numbers from the evidence files.

## 4. Owner sign-off rules

- The owner reads the checklist output, then records the sign-off (the evidence directory is the one holding all three files — `docs\evidence\r11`, where §3 step 5 copied the gate JSON; not the `gate` subdirectory):

  ```bat
  .venv\Scripts\python.exe -m lexbrief.hardening signoff --evidence-dir docs\evidence\r11 --signer "<name>" --statement "<one sentence>" --i-am-the-owner
  ```

- `signoff` without `--i-am-the-owner` is refused (exit 2) before the database is opened and writes nothing.
- `signoff` is refused (exit 1) while `engineering_ready` is false; it lists the open items.
- The sign-off is stored as `admin_root/release_signoff.json` (schema `lexbrief-release-signoff-v1`) with `signer`, `statement`, `signed_at` and `checklist_digest`. It is not a database row and no schema migration is involved.
- **Digest staleness rule:** any change to any engineering checklist state or detail that flips an item's `state` changes the digest; the owner item then reports `fail` ("the checklist changed after the sign-off was recorded") and the owner must sign again. The digest covers `[{id, state}]` of the eight engineering items only, so re-running the checklist without a state change stays valid.
- Engineering never runs `signoff` against the live settings and never fabricates a signer or statement. While unsigned, the checklist honestly reports `pending_owner` and `signed: false`.

## 5. Restore drill

A backup is only proven by restoring it. The drill (`restore.rehearse`) reads a backup copy, rebuilds it into a throwaway file with the online backup API, runs the real schema initialisation and reads two panel counts; the live database is opened read-only at most, and the live file is never replaced.

- **Owner / live drill:** `scripts\restore.cmd drill` (or `python -m lexbrief.restore_cli drill --json`) against the real `backups_root`; on success it writes `backups_root/last_drill.txt` and prints a JSON report (`ok: true`).
- **Evidence drill for R11** (does not touch live data): run `restore.rehearse` with a temporary `Settings` whose `backups_root`/`database_file` point at a copied backup and a copy of the live DB, and write the returned report to `docs/evidence/r11/restore_drill.json`. The test `tests/test_r11_hardening.py::test_real_backup_and_rehearsal_prove_two_objectives` exercises the same path with a temp root.
- **Cadence:** `restore_drill` SLO is `met` within 35 days of a successful drill, `at_risk` within 42 days, `breached` when the last drill failed or the record is older. Run a drill at least monthly and before every release.
- **If the drill fails:** treat it as a release blocker. Follow `docs/operations/CLOUD_DEPLOYMENT_AND_RECOVERY.md` §6 (choose an earlier copy, restore to a separate path, verify `PRAGMA quick_check`, verify the app opens it, then swap only with owner confirmation). Do not overwrite the live database in place while diagnosing.

## 6. Rollback path

LexBrief is local-first with uncommitted working-tree changes (HEAD `6ba7850`). Rollback is therefore by **data**, not by `git reset`:

- **Data:** restore a verified backup to a separate path (§5), check it, and swap with owner confirmation; never overwrite the live DB in place. Back up before any migration (`backup.py`); R11 adds no migration and no schema change (database stays at v17).
- **Release state:** the release checklist and the SLO report are read-only derived files; to withdraw a release, delete the stale evidence and sign-off (`admin_root/release_signoff.json`) and re-run §3 so the checklist returns to `pending_owner`. Do not leave a stale sign-off paired with new evidence — the digest check makes it fail anyway.
- **Code:** the negative diff is never pushed to an existing release tag; the baseline tag and clean-clone run are recorded in `docs/evidence/r0`. A bad release is fixed forward on a branch and re-gated, not force-pushed.
- **External services:** no live connectors, cloud hosts, buckets or paid accounts exist; publication is gated by approval freeze, capability matrix and global/per-channel pause (`distribute/controls.py`). To stop anything external, engage the global pause; do not delete audit rows.

## 7. Failure and stop conditions (§27.5)

Stop the release and report instead of working around:

- any gate check failed, a critical test skipped unexpectedly, or the suite count dropped without explanation;
- any SLO `breached` or any security posture check `fail`;
- a secret value appears in Git, logs, source, evidence or a database dump (`scripts\secret_scan.py`);
- evidence numbers cannot be reproduced on a clean clone;
- an owner gate (owner key, cloud host/bucket, source rights, live connector test, DNS change, multi-tenant launch) is treated as approved without the owner's explicit record in `docs/operations/OWNER_ACTIONS.md`.

## 8. Honest limits

- The gate takes ~28 minutes on the 8 GB host and needs the machine otherwise idle; it cannot run while any other heavy process or repository edit is active.
- The owner sign-off is a manual act; engineering can only report `pending_owner` until the owner runs `signoff` after reading the checklist.
- SLO measurement depends on local files and SQLite; no external monitoring or paging exists (see `docs/operations/SLO_AND_ALERTING.md`).
