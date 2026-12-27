# Cloud Deployment and Recovery — LexBrief

Status: R2 implemented (nothing paid activated), 2026-12-17; R11 hardening pointers added 2026-12-18. Source: spec §4.3, §5.7, §16.5, §20.1, §20.3, §21.1, §26 (R2, R11), §27.5; ADR-020, ADR-021, ADR-025, ADR-030. Local runbook remains `docs/RUNBOOK.md`; restore procedure §5.16/§5.17; SLOs in `docs/operations/SLO_AND_ALERTING.md`; release procedure in `docs/operations/RELEASE_RUNBOOK.md`.

## 1. Requirement

§4.3: cloud executes scheduled and queued workflows independently of the local PC. The desktop is a supervisory client. Components: private Git repo + CI for source control/deploy; durable job coordinator + scheduler; Python-compatible worker for the existing engine; lightweight edge/API functions; persistent database; object storage; CDN/static host for the website; cloud secret store; observability.

Constraints: GitHub Actions may be used for CI, bounded scheduled tasks and controlled Python execution — **not** an unlimited always-on worker or durable queue; delayed scheduled runs are handled by catch-up logic. Cloudflare Workers are for lightweight edge/API/dispatch — **not** heavy PDF analysis, long research pipelines or video rendering. Prices/limits/free-tier suspension rules/durability are verified live (§28).

## 2. Costed comparison — live-verified 2026-12-17 (ADR-025)

Prices retrieved live on 2026-12-17 from the official page named for each option; FX USD→INR 92.213571 and EUR→INR 98.439989 from open.er-api.com (timestamp 2026-12-17T00:02:32Z). Full text, warnings and calculation: `docs/architecture/ARCHITECTURE_DECISIONS.md` ADR-025. Nothing here is a bill.

| Plane | Verified price (2026-12-17) | INR/month at live FX | Fits §4.3 |
|---|---|---|---|
| A. GitHub Actions, Free plan private repo (docs.github.com/en/billing/concepts/product-billing/github-actions) | $12/month included compute (a monetary amount); Linux 2-core $0.006/min, Windows 2-core $0.010/min beyond; artifacts 500 MB, cache 10 GB, storage $0.25/GB-month | included $12 = ₹1,106.56; 15 min/day Windows = $4.50 = ₹414.96, absorbed inside the included $12 | CI + bounded scheduled runs only: scheduled runs can be delayed at the start of every hour and queued jobs may be dropped; state must live outside the runner |
| B. Cloudflare Workers + Cron + D1 + R2 (+ Queues) (developers.cloudflare.com/workers/platform/pricing/, /d1/platform/pricing/, /r2/pricing/, /queues/platform/pricing/) | Workers Free 100,000 req/day, 10 ms CPU; Paid $5/month (10M req, 30M CPU-ms); D1 Free 5M rows read/day, 100k written/day, 5 GB; R2 Free 10 GB-month, 1M Class A + 10M Class B ops, free egress (overage $0.0185/GB-month, $4.50/M Class A, $0.36/M Class B); Queues: Workers Paid $5/month includes 1M ops/month, $0.40/M overage (free-tier line: 10,000 ops/day, 24 h retention) | free tiers ₹0; Workers Paid $5 = ₹461.07 | Edge dispatch/state/object storage yes; the Python engine **no** |
| C1. Fly.io shared-cpu-1x 512 MB + 1 GiB volume (docs.fly.io/about/pricing) | $3.69/month machine; volume $0.15/GB-month; 256 MB $2.19, 1 GB $6.70; egress $0.02/GB lowest-cost regions, $0.12/GB Africa & India; free plan: $1 credit without card, $5 usage/month with card, auto-moves to Developer above $5 usage | **$3.84 = ₹354.10** (256 MB + 1 GB: ₹215.78; 512 MB + 10 GB: ₹478.59; 1 GB RAM machine alone ₹617.83) | **Yes** — always-on Linux, Python worker, SQLite + raw on volume; recovery with the off-disk copy. **Selected** |
| C2. DigitalOcean Basic Droplet (digitalocean.com/pricing/droplets) | $4.00/month: 512 MiB, 1 vCPU, 10 GiB SSD, 500 GiB transfer | ₹368.85 | Yes — runner-up |
| C3. Hetzner CX23 (hetzner.com/cloud/cost-optimized/) | €5.99/month excl. VAT incl. IPv4: 2 vCPU, 4 GB, 40 GB NVMe, 20 TB traffic; page snapshot showed plans "not available" | ₹589.66 | Yes on capability, **over ₹500 → owner gate**; not selected |
| C4. Oracle Cloud Always Free Ampere A1 (docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) | ₹0: 2 OCPU / 12 GB total, 200 GB block, 10 TB/month egress, home region | ₹0 | **Non-durable free tier**: idle reclamation when 7-day 95th-pct CPU, network and memory are all under 20 %; "out of host capacity" errors. Warning recorded; not selected |
| D. Render cron (render.com/pricing, render.com/docs/cronjobs) | $0.00016/min (<1 CPU, 512 MB), minimum $1/month per cron service, max 12 h per run, overlapping triggers delayed; Postgres free 256 MB / paid $6/month | minimum ₹92.21; with paid Postgres $6 = ₹553.28 | Bounded scheduled execution only; not always-on; durable DB external |

**Selection rule (§4.3):** lowest-cost architecture that meets durability and recovery. Selected: **C1 Fly.io shared-cpu-1x 512 MB + 1 GiB volume ($3.84 ≈ ₹354.10/month)** with **Cloudflare R2 free tier** as the off-disk copy destination and **GitHub Actions Free plan** for CI ($0 marginal). Headroom under the ₹500 hosting line: **₹145.90/month**. Measured live data to size the volume (read-only 2026-12-17): `data/lexbrief.db` 47,403,008 bytes, `data/raw` 20 MB, `data/media` 748 KB. Falling back to C2 (₹368.85) is documented if Fly.io is unsuitable.

**Honest warnings (§16.5/§27.5):**
- Prices and free allowances were live snapshots, not contracts; re-verify before signup and in each hosting cost report.
- Cloudflare R2's free tier is not a durability SLA; the off-disk copy is a second copy, never the only copy, and the local off-disk target stays.
- 512 MiB RAM is expected to suffice only because model inference is remote (R1 gateway); fit on the host is **unverified until measured there**.
- Fly.io's free plan moves the organisation to Developer automatically above $5 usage; the budget uses list price, not the allowance.
- Options above ₹500/month (Hetzner CX23 ₹589.66; Workers Paid added on top of the machine) need the owner gate before any plan exists.

## 3. R2 deliverables — status

| # | Deliverable (spec §26 R2, §5.7, §16.5, §20.1/20.3, §4.3) | Code / doc | Tests |
|---|---|---|---|
| 1 | Durable job state on `jobs`: `lease_owner`, `lease_expires_at`, `heartbeat_at`, `idempotency_key`, `max_attempts`, `timeout_seconds` + partial unique index (schema v10, additive) | `lexbrief/storage/migrations.py` (`migrate_v10`), `lexbrief/jobs.py` (`JobStore`: lease claim/renew, `recover_stale_leases`, idempotency, bounded attempts) | `tests/test_migrations_v10.py`, `tests/test_r2_worker_and_leases.py` |
| 2 | Scheduler with catch-up for missed windows (`newsroom.schedule`); no silent discard | `lexbrief/studio/schedules.py` (`next_occurrence`, `missed_occurrences`, `run_due_schedules`, `create_schedule`, `set_enabled`) | `tests/test_studio_schedules.py`, `tests/test_r2_worker_and_leases.py` |
| 3 | Worker entry point: claim a due job with a lease, run the unchanged engine, heartbeat, release; identical locally and in CI | `lexbrief/worker.py` (`python -m lexbrief.worker [--drain --limit N --kinds ... --lease-seconds S --worker-id ID --json]`), `workers` table | `tests/test_r2_worker_and_leases.py` (18 tests) |
| 4 | Recovery tests: kill mid-job → lease expires → another worker resumes; restart after crash → no duplicate publication; missed schedule caught up; two workers → one lease | `lexbrief/worker.py`, `lexbrief/jobs.py`, `lexbrief/studio/schedules.py` | `tests/test_r2_worker_and_leases.py` |
| 5 | Secrets: cloud secret manager adapter behind `secret_refs`; no secret value in repo/env file/SQLite/logs; rotation documented (below §7) | `lexbrief/studio/secret_backends.py` (`backend`, `resolve_secret`, `register_cloud_secret`, `store_secret`, `rotate_secret`, `revoke_secret`, `backend_report`); storage modes `cloud_env` (`LEXBRIEF_SECRET_<NAME>`) and `cloud_file` (`LEXBRIEF_CLOUD_SECRETS_DIR/<name>`) | `tests/test_r2_secret_backends.py` (7 tests), `tests/test_secret_scan.py` |
| 6 | Off-disk backup copy (DB + raw store + checksummed manifest) and restore from that copy into a clean temp root | `lexbrief/offsite.py` (`python -m lexbrief.offsite backup|list|restore|status`, `LocalDirectoryBackend`, `run_offsite_backup_if_due`, `restore_offsite`, `offsite_status`) | `tests/test_r2_offsite.py` (7 tests) |
| 7 | Hosting cost ledger (`hosting_costs`, separate from `budget_ledger`) and report against ₹500 (FR-070) | `lexbrief/hosting_costs.py` (`python -m lexbrief.hosting_costs record|list|report`; `month_report` returns `state` `within_budget`/`over_budget` and an explicit warning over ₹500; empty month note says unrecorded ≠ free) | `tests/test_r2_hosting_costs.py` (9 tests) |
| 8 | Observability: queue/worker health, last successful schedule per task, source health, connector health, API cost, hosting cost, security — panel `/healthz` (additive headers, body stays `ok`) and authenticated JSON endpoint `/studio/api/metrics`; CLI `python -m lexbrief.observability [--json]` | `lexbrief/observability.py`, `lexbrief/admin/panel.py` (`X-LexBrief-Health`, `X-LexBrief-Alerts`; read-only DB open only when the file exists), `lexbrief/studio/api.py` (GET `/studio/api/metrics`) | `tests/test_r2_observability.py` (14 tests) |
| 9 | Costed ADR with live-verified prices | `docs/architecture/ARCHITECTURE_DECISIONS.md` ADR-025 | this document §2 |

**R2 targeted test result (measured 2026-12-17):** `tests/test_r2_hosting_costs.py tests/test_r2_observability.py tests/test_r2_offsite.py tests/test_r2_secret_backends.py tests/test_r2_worker_and_leases.py` → **55 passed** (9 + 14 + 7 + 7 + 18), 0 failed, 0 skipped. The admin panel, desktop and Studio panel suites (`tests/test_admin_panel.py`, `tests/test_desktop.py`, `tests/test_studio_panel.py`) also passed with the `/healthz` and `/studio/api/metrics` changes.

## 4. Exit gate (R2)

**Requirement:** workflow continues with the owner's PC off; worker restart does not duplicate work.

**Evidence (temporary data roots; live DB never written):**
- lease-expiry resume: `tests/test_r2_worker_and_leases.py` (kill mid-job → expired lease → `recover_stale_leases` → another worker claims and resumes from completed stages);
- duplicate-delivery: idempotency key + publication state make a restart after crash produce no second publication (`tests/test_r2_worker_and_leases.py`);
- catch-up: missed schedule occurrences are computed and enqueued, not discarded (`tests/test_r2_worker_and_leases.py`, `tests/test_studio_schedules.py`);
- two workers → one lease (`tests/test_r2_worker_and_leases.py`);
- restore-from-copy drill: `tests/test_r2_offsite.py` (sha256 manifest, `PRAGMA quick_check`, schema init, two repository counts; refuses the live DB path and non-empty target; failed drills clean their temp root);
- hosting cost report with verified prices: ADR-025 and `tests/test_r2_hosting_costs.py` (over-budget at ₹620 on a ₹500 line warns and CLI exits 1);
- full release gate: `docs/evidence/r2/gate/` (result recorded in `docs/implementation/IMPLEMENTATION_LOG.md`).

**Activated components statement.** No cloud account, bucket, paid plan, paid model call or hosting subscription was created or activated in R2. The off-disk backend is `local_directory` (a second directory on this host named by `LEXBRIEF_OFFSITE_ROOT`); `offsite_status()` reports `object_storage: false` and the note "local directory stand-in for object storage; no cloud bucket is connected and no paid plan is activated". `hosting_costs` has no recorded spend; the API ledger has no spend. Cloud execution is implemented and tested against temporary roots but has **not** run on a cloud host; activating the selected ADR-025 plan needs the owner to create the account/payment method (OWNER_ACTIONS gate #2).

## 5. Current recovery assets (exist now, keep valid)

- `backup.py`: SQLite online backup API → `data/backups/lexbrief-<stamp>.db`, keeps 14 rotating copies (+ sidecars), stale threshold 20 h, writes `last_backup.txt`; `backup_if_stale`.
- `restore.py` + `restore_cli.py`: 8 verbs — status, list, show, drill, ensure (`--max-age-hours --reason --apply --json`), snapshot, verify, restore. Restore drill 24/24 checks; tests `test_restore.py` (42), `test_restore_cli.py` (46).
- `offsite.py` (R2): off-disk copy + verified restore drill. Layout under the backend root: `lexbrief/backups/latest.json`, `<stamp>/manifest.json`, `<stamp>/lexbrief.db`, `<stamp>/raw.tar.gz`. Default retention 7 copies (`--keep`, pruned copies leave no empty directory). CLI: `backup [--if-due --max-age-hours 24 --reason scheduled --keep 7]`, `list`, `restore [--stamp latest --target DIR --keep]`, `status`; every verb `--json`. `restore_offsite` refuses the live database path and a non-empty target, verifies sha256 against the manifest, runs `PRAGMA quick_check` and schema initialisation and reads repository counts.
- R0 protected backup: `data/backups/lexbrief-20261217T030601266408Z.db` (47,464,448 bytes), taken 2026-12-17T03:06Z before R1 work.
- Migration discipline (§22.4): back up, test on a copied DB, record before/after row counts and checksums, preserve FKs/indexes/triggers/uniqueness/state constraints, idempotent or fail-safe migrations, preserve prior history, no destructive Git, no live DNS/publishing change.
- R11 hardening read-only on top of the assets above: `python -m lexbrief.hardening slo` measures `backup_freshness` (26 h met / 48 h at_risk, no backup is breached), `restore_drill` (35 d met / 42 d at_risk, failed drill is breached), `offsite_copy` (7 d met / 14 d at_risk) and five more objectives; `python -m lexbrief.hardening posture` reports `backup_and_drill`, `offsite_backup` and `db_integrity`; the release checklist requires a passing restore-drill proof (`docs/operations/SLO_AND_ALERTING.md`, `docs/operations/RELEASE_RUNBOOK.md`).

## 6. Restore procedure

Local (verified):
1. Stop the panel/worker (`desktop_app.py --serve` must not be running against the target).
2. Choose a backup with `restore_cli.py list` / `show`.
3. `restore_cli.py restore <backup>` to a chosen target (never over the live DB while it is in use; restore to a new path for verification first).
4. `restore_cli.py verify` and `drill` → compare table counts, `PRAGMA quick_check`, `schema_version`.
5. Restart services; confirm `/healthz` and the morning screen.

From the off-disk copy (R2, verified on temporary roots):
1. `python -m lexbrief.offsite list --json` to see stamps and the latest record.
2. `python -m lexbrief.offsite restore --stamp latest --json` — restores into a fresh temporary root and verifies it; it refuses to overwrite the live database (`live database` refusal) and refuses a non-empty target. Use `--target <empty dir>` only for a directory that is not the live data root; `--keep` keeps the restored temporary root for inspection after a successful drill.
3. To recover for real: stop services, move the live database aside, restore the verified copy into the data root, run `restore_cli.py verify` and `drill`, restart, confirm `/healthz`.
4. When a cloud object-storage backend is connected (not in R2), the same three commands operate against that bucket; the local directory backend is the current stand-in.
5. R11 cadence and proof: run a drill at least monthly and before every release (`restore_drill` SLO); a failed drill fails the release checklist (`restore_drill_proof`) until a later drill succeeds. The R11 evidence drill runs `restore.rehearse` with temporary settings so live `backups_root` is not written (`docs/operations/RELEASE_RUNBOOK.md` §5).

## 6a. Availability objectives (R11)

No 99.9 %/99.99 % uptime is promised on a ₹500 hosting allocation or free tiers (§20.3). The eight measurable objectives, their thresholds, alert surfaces (`/healthz` headers, `/studio/api/metrics`, `python -m lexbrief.observability`, the desktop control centre) and response by state are in `docs/operations/SLO_AND_ALERTING.md`; the evaluation is `python -m lexbrief.hardening slo`.

## 7. Secret rotation (R2)

- **Local (default):** DPAPI vault under `<data_root>/secrets`, values never in SQLite. Rotate through the Studio secrets panel or `lexbrief.studio.secrets.set_secret`; `rotate_secret` on the vault updates the value and records `rotated_at`; `revoke_secret` marks the reference revoked.
- **Cloud (`cloud_env` / `cloud_file`):** the value is held by the cloud secret manager and injected into the worker at runtime — environment variable `LEXBRIEF_SECRET_<NAME>` (GitHub Actions / systemd / container secrets) or a mounted file at `LEXBRIEF_CLOUD_SECRETS_DIR/<name>`. The `secret_refs` row stores only name, provider, purpose, storage and status — there is no column a value could be written into, and the module never writes a value to disk, a log line, an audit detail or an error message.
- **Rotation steps for a cloud reference:** (1) add a new secret version in the provider's secret manager (new environment secret / new mounted secret file); (2) call `revoke_secret` on the old reference if the name changes, or restart the worker so it picks up the new injection; nothing is cached, so the next call reads the new value; (3) record the rotation — cloud-mode `rotate_secret` raises on purpose because rotation happens in the provider, not in the database; (4) `store_secret` in cloud mode also raises: a cloud worker must not persist values into its own database — the operator sets the value in the manager and calls `register_cloud_secret` to record the reference.
- **Fail-closed:** a missing injection raises `SecretNotFound` naming the secret only, never a placeholder value; `backend_report()` lists names and resolution state only (no values) and is included in `observability.health_snapshot()["security"]`, which raises an alert when any reference does not resolve or the cloud backend is not ready.

## 8. Rollback

Every release keeps the pre-change backup named in its implementation log; rollback is by restoring that backup and reverting the additive migration per RUNBOOK §5.16/§5.17. Code rollback: the working tree is uncommitted owner work — never `git reset --hard`/`checkout .`; use file-level restoration from backups or copies. The R11 release rollback path (data-first restore, withdrawing a release by deleting stale evidence/sign-off, digest staleness, no live external services) is `docs/operations/RELEASE_RUNBOOK.md` §6.
