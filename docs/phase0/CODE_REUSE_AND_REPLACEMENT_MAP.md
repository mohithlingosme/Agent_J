# Code reuse and replacement map

**Phase 0 deliverable 3 of 13.** For every substantial area of the installed
tree: keep as-is, refactor, complete, or replace. "Replace" never means delete
without a replacement proving parity on the same tests; the evidence ledger,
evaluation harness and orchestrator are explicitly protected.

---

## 1. Decision summary

| Disposition | Areas | Rough share of `lexbrief\` |
|---|---|---|
| **Keep** (import unchanged) | evidence, seo, creative, video, analytics (store/reports/searchconsole), backup, restore, actionlog, privatefile, runlog, console_guard, locks, sysinfo, evaluation | ~45% |
| **Refactor** (same tests, changed internals/contracts) | config, storage/repo, jobs/workqueue, providers (registry + catalogue), distribute (http, credentials, store, controls, ship), admin panel (extract services), deploy | ~35% |
| **Complete** (schema or stub only) | research dossiers, thumbnail/infographic studio, content calendar, audience, cost manager, desktop shell | ~10% |
| **Replace** (new capability, old path retired) | inference brain, scheduler, policy budget, website publisher, primary UI | ~10% |

Percentages are line-share estimates, not measured; the measured line counts are
in `PROJECT_BASELINE.md`.

## 2. Module-by-module dispositions

### 2.1 Keep

| Module(s) | Why it survives | Conditions |
|---|---|---|
| `lexbrief\evidence\*` | claim-level ledger with exact-quote matching, identifier validator, refusal states | cannot be weakened to make the cloud pipeline faster |
| `lexbrief\seo\*` | deterministic, honest "not measured" fields | add Search Console reads only through the existing adapter |
| `lexbrief\creative\*` | local SVG/PNG/template renderer; no paid API | keep as the default media engine |
| `lexbrief\video\*` | storyboard, frames, assembly with honest tool detection | ffmpeg detection must be reported as measured, not assumed |
| `lexbrief\analytics\store.py`, `reports.py`, `searchconsole.py` | provenance, metric allow-list, minimum-n gate | extend with X/Instagram/YouTube fields under the same allow-list |
| `lexbrief\backup.py`, `restore.py` | SQLite backup API, drill, restore guards | add cloud snapshot/export as a second target |
| `lexbrief\actionlog.py`, `privatefile.py`, `runlog.py` | audit and file protection primitives | reuse for cloud-side write logs |
| `lexbrief\console_guard.py`, `locks.py` | crash residue and single-writer discipline | cloud needs the same semantics through leases |
| `lexbrief\sysinfo.py`, `power\*`, `resources.py` | measured hardware and lean mode | lean mode stays local; cloud has its own concurrency cap |
| `lexbrief\evaluation.py`, `evaluation_cli.py` | 10-case golden set and scorer | must run in CI before any prompt change |
| `lexbrief\orchestrator.py` | pipeline ordering and run records | protected: refactors must keep its tests green |

### 2.2 Refactor

| Module(s) | Change | Reason |
|---|---|---|
| `config.py` | split local settings from cloud endpoints; add API base URL, workspace id, environment name | one `Settings` currently assumes filesystem paths only |
| `storage\schema.py`, `storage\migrations.py`, `storage\repo.py` | add v6: brand record, website pages, content parents, X/Buffer accounts, cost ledger, cloud job leases; keep v5 tables | seven live `CHECK (cost_inr = 0)` constraints must be migrated deliberately, not dropped |
| `jobs.py`, `workqueue.py` | add idempotency keys, lease expiry, catch-up, retry-with-backoff, dead-letter state | Windows task queue is not a cloud job engine |
| `providers\registry.py`, `catalogue.py` | add `x-api`, `buffer`, `gemini`, `tavily`, `firecrawl`, `exa`, `cloudflare-d1/r2`; keep the seven honest states | new routes must be declared with evidence, not inferred |
| `distribute\http.py` | per-capability allow-lists for X/Buffer/Gemini; cost guard at the transport boundary; redaction unchanged | current `PUBLISH_HOSTS` deliberately excludes X and Buffer |
| `distribute\credentials.py` | two backends: local DPAPI file and cloud secret reference; never return values | credentials must not exist in the desktop or the repo |
| `distribute\store.py`, `controls.py` | add `parent_id`, `variant_id`, `provider` uniqueness; keep pause semantics | duplicate prevention must be per parent + destination |
| `distribute\ship.py` | one publisher per channel, provider switch, approval-gated actions, cross-channel ledger | it is the natural orchestration point |
| `admin\panel.py` | extract route bodies into services; panel becomes one client of the same services the Qt app calls | 3,878 lines and 66 routes in one module is the main porting risk |
| `deploy.py` | target Astro build output + Pages; keep git/netlify/custom modes | the site is a build, not a brief export |
| `admin\auth.py` | keep PBKDF2/TOTP for local; cloud uses signed sessions/OIDC | no shared static password across the internet |

### 2.3 Complete

| Area | Current state | Completion |
|---|---|---|
| Research workspace | `dossiers` table + `RESEARCHING` state | dossier service, evidence binding, citation rendering |
| Thumbnail studio | one template purpose | template gallery and per-platform sizes |
| Infographic studio | nothing | chart/diagram templates on the existing SVG engine |
| Content calendar | nothing | cross-channel plan with approval states |
| Audience/community | nothing | comments/mentions ingestion where APIs allow; otherwise omit |
| Cost manager | ₹0 policy page | versioned ledger, warning/hard stop, per-provider report |
| Desktop shell | console wrapper, PySide6 absent | Qt 6 Widgets, 16 destinations, offline cache |

### 2.4 Replace

| Old path | New path | Why | Evidence gate |
|---|---|---|---|
| Local Ollama as the only brain | Gemini Flash-Lite (cloud) with a model registry; optional local model only as an explicitly chosen fallback | owner now requires cloud inference and PC-off operation | same golden set scored on the cloud model; quality not lower than the recorded local baseline |
| Windows scheduled pass | GitHub Actions schedule + Cloudflare cron + persistent job state | laptop-off autonomy, catch-up, idempotency | one full pass with the laptop shut down |
| `BUDGET_INR = 0.0` and `CHECK (cost_inr = 0)` | versioned budget v2 with a metered ledger and the owner's ₹640/₹800 limits | AI and X are now metered | migration test: old rows still read; new rows can record cost only through the ledger |
| Brief-export website deploy | Astro site in Git, Pages preview, approved production deploy, rollback | the domain needs a website, not a brief dump | preview URL + approved deploy + rollback drill |
| Flask panel as the product | PySide6 app over the same service layer; panel optional for debugging | owner's target is a native Windows control centre | parity test: every press equals its CLI/service call |

## 3. Protected assets (do not break)

These are the regression surface. Any refactor that reddens them is wrong even
if it is cleaner:

- `tests\test_evidence_*` (6 files) — claim matching and refusal states
- `tests\test_pipeline_cli.py`, `test_orchestrator.py`, `test_cli.py`
- `tests\test_evaluation.py` and the 10-case golden set
- `tests\test_restore*.py`, `test_backup` coverage, restore drill record
- `tests\test_policy.py` — until budget v2 deliberately supersedes it
- `tests\test_admin_auth.py` — password, TOTP, lockout, CSRF

## 4. What must be deleted or retired (later, with evidence)

| Item | Action | Precondition |
|---|---|---|
| `distribute\carousel.py` LinkedIn deck | keep; it is the manual fallback | none |
| `deploy.py` "netlify/custom" presets | keep but unused if Pages is chosen | owner decision |
| `LexBrief.exe` 28 KB launcher | retire when the Qt app ships | Qt app passes the launcher's smoke test |
| Windows hourly selector | disable at cutover | cloud scheduler proves 7 consecutive days |
| `data\backups\` 543 MB rotation on disk | move to R2 or an external drive after cloud backups | restore drill passes from the new target |

## 5. Reuse rules for Phase 1 and later

1. A module moving to the cloud keeps its tests; the tests move with it.
2. No "temporary" second publisher. One channel = one publisher, selected by
   configuration and recorded in the ledger.
3. No policy relaxation by environment variable. Budget v2 is a schema and
   service change with its own tests.
4. Every new provider needs a catalogue row with a source URL and a read date.
5. Nothing personal (biography, achievements, stories) is generated; it is read
   from the brand record or left empty.