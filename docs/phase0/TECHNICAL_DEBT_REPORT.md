# Technical debt report

**Phase 0 deliverable 4 of 13.** Debt that stands between the installed build and
the product described in the master execution prompt. Severity is about the
effect on the final acceptance tests, not about code tidiness.

---

## 1. Severity scale

| Level | Meaning |
|---|---|
| **Critical** | Blocks a final acceptance criterion outright |
| **High** | Makes an acceptance criterion unprovable or unreliable |
| **Medium** | Slows the migration or risks data loss |
| **Low** | Documentation or maintenance friction |

## 2. Register

### TD-01 — No version control — **Critical**

`git status` exits 128; there is no `.git`. There is no history, no diff, no
branch, no rollback except the P01-01 archive. Every cloud phase assumes a
private GitHub repository with reviewable commits.

*Remediation:* initialise a private repo, commit the current tree as
`phase0-baseline`, tag it, and push. First task of Phase 1. *Evidence:* commit
hash and a clean clone that runs the test suite.

### TD-02 — Nothing runs without the laptop — **Critical**

All automation is Windows Task Scheduler plus a local Flask server. The
`runs` table shows why this is fragile: **92 of 153 runs abandoned**, mostly
console-close or maintenance reconciliation. Final acceptance criteria 2 (PC
off), 13 (queues replenish) and 17 (recover after interruption) cannot pass.

*Remediation:* cloud job engine with leases, idempotency and catch-up
(`CLOUD_MIGRATION_ARCHITECTURE.md`). *Evidence:* a scheduled pass completes with
the laptop powered off.

### TD-03 — The AI brain is local, fixed and small — **Critical**

`MODEL = "deepseek-r1:latest"` is a code constant; context is 2,048 tokens by
default; one call at a time; free-RAM floor 1,500 MB. Four Instagram jobs failed
at 1,479 MB free. The new brief requires a cloud model with a registry.

*Remediation:* Gemini Flash-Lite as primary with a model registry; local model
optional, never required. *Evidence:* golden set scored on the cloud model;
article quality at or above the recorded baseline; no local model loaded during
a normal pass.

### TD-04 — The budget is ₹0 in code and in the schema — **Critical**

`policy.BUDGET_INR = 0.0`; twelve capability flags are `False`; seven live tables
carry `CHECK (cost_inr = 0)`. The new brief allows up to ₹1,000 AI/API including X,
with a ₹640 warning and ₹800 stop. This is a deliberate rule change, and SQLite
cannot alter a `CHECK` in place.

*Remediation:* budget v2: new ledger tables, rebuild the tables that must hold a
cost, keep old rows readable, migrate in one transaction after a backup. No
environment-variable bypass. *Evidence:* migration test and a recorded refusal at
the hard stop.

### TD-05 — Run abandonment rate — **High**

92/153 abandoned is the observable symptom of TD-02. Even locally, only 8 runs
are `ok` and 27 `partial`; the pipeline is not yet a reliable unattended loop.

*Remediation:* cloud leases plus the existing console guard semantics; a
"heartbeat" row per job; catch-up on restart. *Evidence:* 7 consecutive days
without an unexplained abandonment.

### TD-06 — 8 GB host is saturated by the model — **High**

`deferred` jobs (44, mostly `model.extraction`) and the RAM-floor errors are
measured. Any design that keeps local inference as a dependency will keep
failing.

*Remediation:* move inference off the host (TD-03); keep local rendering only
when ffmpeg/Playwright are actually installed.

### TD-07 — Panel monolith — **High**

`admin\panel.py` is 3,878 lines and 66 routes. The PySide6 app must call
services, not copy route bodies. Porting this file as-is would reproduce the
monolith in Qt.

*Remediation:* extract one service module per route family before the Qt work
(the already-claimed P02-01 is the right start). *Evidence:* route bodies become
one-line service calls; parity tests.

### TD-08 — PySide6 is not installed — **High**

`find_spec("PySide6")` is `False`; the dependency is absent from
`requirements.txt`. The "desktop app" today is a console helper and a 28 KB
launcher. 6 of 63 migration tasks are done, none of them UI.

*Remediation:* add the pinned Qt dependency, a minimal shell, and a packaging
plan that fits the 8 GB host. *Evidence:* the app launches without a browser and
shows live job state through the API.

### TD-09 — The website channel is not a CMS — **High**

`distribute\website.py` deploys **brief export HTML** through a configured shell
command (wrangler/git/netlify/custom). There are no pages, slugs, drafts,
revisions or SEO fields for a site. `publications` is empty and deploy mode is
`none`.

*Remediation:* build the Astro site and a CMS-neutral content model; retire the
brief-export deploy as the primary route. *Evidence:* preview URL, approved
production deploy, rollback.

### TD-10 — No CI, no secret scanning, no dependency pin audit — **High**

Tests exist (92 files) but run by hand. There is no CI gate, no secret scan, and
no recorded run after the latest edits.

*Remediation:* GitHub Actions workflow running the suite on a copy of the DB,
plus a secret scan and a dependency audit. *Evidence:* green CI on the baseline
commit.

### TD-11 — Test totals are inconsistent in the record — **Medium**

`TODO.md` records 2,841 passed across 89 files; `IMPLEMENTATION_PLAN.md` records
2,802 collected after #127; later tasks added cases. All three can be true at
different times, but no single authoritative run covers the current tree.

*Remediation:* one recorded full-suite run on a copied database after the
baseline commit. *Evidence:* command, timestamps, count, exit code.

### TD-12 — Backups live on the same disk — **Medium**

543 MiB of automatic copies in `data\backups\`; the P01-01 snapshot is in
`C:\LexBrief-backups\` on the same drive. A disk failure loses both.

*Remediation:* second target (external drive now, R2 later); restore drill from
the off-disk copy. *Evidence:* a restore from the second target.

### TD-13 — Credentials are environment/files, not DPAPI yet — **Medium**

`distribute\credentials.py` reads env vars and a JSON token file under
`data\admin\`; values are never returned, which is good, but they are not
encrypted at rest. DPAPI storage is planned as P06-03 and not done.

*Remediation:* DPAPI on Windows, GitHub Actions secrets in cloud; rotate once
after migration. *Evidence:* a stored token that is unreadable outside the
current Windows user.

### TD-14 — Scheduler claim can go stale — **Medium**

One-hour claims in the `jobs` table; `P02-01` has been `queued` since 11:32 UTC.
The reconciler cancels stale rows, but a claim has no lease timeout.

*Remediation:* lease expiry and heartbeat in the cloud engine; keep the local
selector as a development aid.

### TD-15 — Documentation drift — **Low**

The supplied audit says 12 panel routes (today: 66); P01-01 references a
`requirements-dev.txt` that does not exist (only `requirements.txt`). Docs are
generally excellent, which makes these small errors worth fixing.

### TD-16 — X cost model is incomplete — **Medium**

The current X pricing page lists **Post: Create at $0.015**, but **Post: Create
with a URL at $0.200** — more than ten times the text price. Weekly article
announcements with links dominate the X bill. The previous plan used only the
$0.015 figure.

*Remediation:* price registry keyed by endpoint variant; cap link posts; measure
the first month. *Evidence:* ledger rows that match the X console.

### TD-17 — Provider states are stale by design — **Low**

Sixteen providers; many are `TEMPORARILY_UNAVAILABLE` because no credential or
tool exists. The states are honest, but the panel will show mostly red until
credentials are installed.

*Remediation:* none beyond adding the new providers and re-probing after setup.

## 3. Debt that is *not* debt

Worth saying explicitly, so the rewrite does not discard it:

- The evidence ledger's refusal vocabulary and exact-text matching.
- The policy's deny-by-default host allow-lists and billing-marker screen.
- The publishing ledger's separation of "accepted" from "verified".
- Backup/restore drills with recorded evidence.
- The provider state vocabulary (seven states, no "probably works").
- The evaluation golden set.

## 4. Priority order for Phase 1

1. TD-01 (Git baseline) — everything else needs it.
2. TD-10 (CI) — proves the baseline before changes.
3. TD-04 (budget v2 design and migration) — gates AI and X.
4. TD-02/TD-05 (cloud job engine) — gates PC-off autonomy.
5. TD-03 (cloud model + registry) — gates content production.
6. TD-09 (website architecture) — gates the owned asset.
7. TD-07/TD-08 (service extraction and Qt shell) — after the cloud contracts
   are stable, so the UI is not rebuilt twice.