# SLO and Alerting — LexBrief

Status: R11 implemented, 2026-12-18. Source: spec §20.1, §20.3, §20.5, §25.5, §26 (R11), FR-075; ADR-030. Code: `lexbrief/hardening.py` (`evaluate_slos`, `SLO_SPECS`), `lexbrief/observability.py` (`health_snapshot`); tests `tests/test_r11_hardening.py`, evaluation `lexbrief/hardening_eval.py`.

## 1. What is promised and what is not

Spec §20.3 requires achievable objectives rather than aspirational uptime claims. LexBrief is a **single-owner, local-first** system running on an 8 GB Windows laptop with an optional ₹500/month hosting allocation (not activated — owner gate #2). Nothing here promises 99.9 % or 99.99 % availability, and the system has no 24×7 on-call. The eight objectives below are the only availability and freshness promises; each one is measured from stored state, and **"missing" is reported as `unmeasured`, never as zero or met**.

Four states exist:

| State | Meaning |
|---|---|
| `met` | the measured value is inside the target |
| `at_risk` | the measured value is still usable but inside the warning band; act before it breaches |
| `breached` | the target is missed; the release checklist fails while any objective is breached |
| `unmeasured` | the data needed to judge is not recorded; this is not a pass |

Overall state: `breached` if any objective is breached, else `at_risk` if any is at risk, else `met` if at least one is met, else `unmeasured`.

## 2. The eight objectives (`hardening.SLO_SPECS`)

| Id | Title | Target | Source (all read-only) |
|---|---|---|---|
| `backup_freshness` | Newest database backup age | met within 26 h, at_risk within 48 h, breached beyond; **no backup file at all is breached** | `backup.last_backup` — newest `lexbrief-*.db` in `backups_root` |
| `restore_drill` | Last restore drill age and outcome | no drill recorded is `unmeasured`; a failed drill is `breached`; a successful drill within 35 days is met, within 42 days at_risk | `restore.last_drill` — `backups_root/last_drill.txt` |
| `queue_backlog` | Oldest open job and stalled leases | no open job, or oldest at most 24 h, is met; 48 h at_risk; a stalled lease raises a met state to at_risk | `jobs` via `observability.health_snapshot` |
| `schedule_overdue` | Enabled schedules past their next run time | 0 due is met; 1–2 at_risk; 3 or more breached; no schedules is `unmeasured` | schedules via `observability.health_snapshot` |
| `source_freshness` | Share of recorded sources in a healthy state | at least 0.8 fresh is met; 0.6 at_risk; nothing recorded is `unmeasured` | `source_health` latest rows via `observability.health_snapshot` |
| `ai_budget` | AI spend against the owner's envelope | `ALLOW` is met; `WARN` (₹640) is at_risk; `REFUSE` (₹800 automation stop) is breached | budget ledger via `observability.health_snapshot` |
| `hosting_budget` | Hosting spend against the ₹500 allocation | recorded and within budget is met; over budget is breached; **unrecorded is `unmeasured`** (unrecorded is not free) | `hosting_costs` via `observability.health_snapshot` |
| `offsite_copy` | Off-disk copy presence and age | no target configured is `unmeasured`; a configured target with no successful copy or a failed last copy is breached; a successful copy within 7 days is met, within 14 days at_risk | `offsite.offsite_status` via `observability.health_snapshot` |

Each item in the report carries `id`, `title`, `target`, `source`, `state`, `detail` and the measured value(s). The report never includes a secret value and makes no model or network call (`model_calls: 0`, `network_calls: 0`).

## 3. Evaluation

```bat
.venv\Scripts\python.exe -m lexbrief.hardening slo
.venv\Scripts\python.exe -m lexbrief.hardening slo --json --out docs\evidence\r11\slo.json
.venv\Scripts\python.exe -m lexbrief.hardening slo --now 2026-12-18T02:30:00+00:00
```

The database is opened read-only (`?mode=ro` URI). Exit code is 1 when the overall state is `breached`, otherwise 0.

## 4. Alerting surfaces

Alerts are derived from `observability.health_snapshot()` and surface in four places:

| Surface | What it shows |
|---|---|
| `python -m lexbrief.observability [--json]` | text status line, alerts, then one line per area (queue, workers, provider, sources, connectors, cost, security) |
| `GET /healthz` (public, localhost panel) | body stays exactly `ok`; additive response headers `X-LexBrief-Health` (snapshot status) and `X-LexBrief-Alerts` (alert count); a missing or unknown snapshot reports `unknown` and never creates a database file |
| `GET /studio/api/metrics` | authenticated JSON snapshot with the full alert list |
| Native desktop control centre | `API, Cost, Security and System Health` destination and the control room's `health`, `api_spend`, `hosting_spend`, `providers_connectors`, `sources` sections |

The SLO report is deliberately separate from `health_snapshot` alerts: `health_snapshot` raises immediate operational alerts (stalled leases, retry-exhausted jobs, over-budget, missing off-disk copy); `hardening.evaluate_slos` judges the same underlying facts against the time-based targets above. `slo_state` in the release checklist is `fail` if any SLO is breached, `unmeasured` if overall is unmeasured, else `pass`.

## 5. Response by state

| Objective | `at_risk` | `breached` |
|---|---|---|
| `backup_freshness` | run `scripts\restore.cmd backup` (or let the scheduled pass run) and confirm the new file | take a backup before anything else; check disk space and the scheduler/worker |
| `restore_drill` | schedule a drill with `scripts\restore.cmd drill` against a copy, read the report | a failed drill is a release blocker; follow `docs/operations/CLOUD_DEPLOYMENT_AND_RECOVERY.md` §6 and record the outcome |
| `queue_backlog` | inspect `python -m lexbrief.worker --drain --limit 1` output / `/studio/api/metrics` queue section | check for a stalled lease or repeated provider outage; do not delete jobs |
| `schedule_overdue` | run due schedules or check the scheduler process | same; catch-up logic runs missed windows, never silently discards |
| `source_freshness` | check the source registry report and recent fetch errors | sources stay blocked from live fetching until owner rights review (owner gate #12); do not bypass |
| `ai_budget` | ₹640 warning — spend may continue while allowed; review the ledger | ₹800 automated stop is enforced by `budget.decide`; only an explicit owner action can use the ₹200 reserve |
| `hosting_budget` | — | over ₹500 needs an explicit owner decision; nothing auto-upgrades or purchases |
| `offsite_copy` | run `python -m lexbrief.offsite backup --if-due` | the local backup still exists — run the off-disk copy; no target configured is an owner gate (#2) |

## 6. Honest limits

- Objectives are measured from local files and SQLite only. There is no external heartbeat or paging; the owner reads the panel, the desktop control centre or the CLI.
- `unmeasured` is a first-class outcome: a fresh install shows `restore_drill`, `schedule_overdue`, `source_freshness` and `hosting_budget` as unmeasured and `backup_freshness` as breached until the first backup and drill exist.
- The hosting allocation and off-disk cloud bucket are not activated (owner gates #2 and #12); `offsite_copy` and `hosting_budget` stay unmeasured until a target and real cost rows exist.
- `runtime availability` (process uptime) is not one of the eight objectives: the laptop is allowed to be off; durability is covered by backups, leases and catch-up.
