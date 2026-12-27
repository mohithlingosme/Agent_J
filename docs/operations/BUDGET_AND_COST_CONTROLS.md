# Budget and Cost Controls — LexBrief

Status: R1 implemented, 2026-12-17. Source: spec §16.1–16.6, §17.8, §24 FR-068…FR-071, FR-074, §25.5; ADR-022. Code: `lexbrief/budget.py`, `lexbrief/policy.py`, `lexbrief/ai/cloud.py`, `lexbrief/ai/gateway.py`, `lexbrief/providers/catalogue.py`, `lexbrief/providers/registry.py`, `lexbrief/config.py`; tests `tests/test_budget.py`, `tests/test_policy.py`, `tests/test_r1_cloud_model.py`.

## 1. Budget policy (hard numbers)

| Item | Amount | Rule |
|---|---:|---|
| API budget (AI + research + metered APIs) | ₹1,000 / month | total allowed spend |
| Warning threshold | ₹640 / month | warn owner; spend may continue while allowed |
| Automated paid API stop | ₹800 / month | automation (`actor="automation"`) is refused at projected spend ≥ ₹800 |
| Protected owner reserve | ₹200 / month | usable only by explicit owner action (`actor="owner"` ceiling ₹1,000); never by automation |
| Hosting budget | ₹500 / month | separate from API budget; tracked against actual subscription/storage/compute/egress/domain/backup costs (FR-070) |

Month boundary is IST (UTC+05:30), fixed. **No auto-top-up, no auto-upgrade, no paid fallback to circumvent a stop, no credit purchase, no GPU rental** — `policy.FLAGS` keeps `ALLOW_AUTO_BILLING`, `ALLOW_CREDIT_PURCHASE`, `ALLOW_PAID_FALLBACK`, `ALLOW_GPU_RENTAL` all `False` (FR-071). At ₹800 automated spend: stop new paid requests before dispatch; let deterministic local processing and already-persisted workflows finish safely; do not discard completed work; mark blocked jobs `BLOCKED_BUDGET`; inform the owner of the remaining reserve; resume only after an explicit owner action consistent with the budget rule.

## 2. Implementation (R1)

`budget.py` (unchanged arithmetic):
- Constants `BUDGET_INR = 1000`, `WARN_INR = 640`, `AUTOMATION_STOP_INR = 800`, `OWNER_RESERVE_INR = 200`, `HOSTING_INR = 500`.
- `month_key(at)` in IST; `price_for()` refuses unknown prices (`unknown_price`) — no guessed price; `cost_usd()` handles cached/batch rates; `month_spend()` sums `budget_ledger`.
- `Decision(allowed, state, actor, spent_inr, projected_inr, ceiling_inr, remaining_inr, reason)`; `decide(connection, estimated_inr, actor, month)` — automation ceiling 800, owner ceiling 1000, refuse when projected ≥ ceiling, state WARN when projected ≥ 640; states `ALLOW / WARN / REFUSE`.
- `record_usage(connection, provider, model, input_tokens, output_tokens, fx_inr_per_usd, cached_tokens=0, batch=False, workflow, endpoint, parent_id, at, detail)` inserts a `budget_ledger` row `led_<hex16>`.
- `model_prices` table (3 rows) is the price registry.

`policy.py` (policy v2, R1):
- `FLAGS` reports `AI_BUDGET_INR = 1000.0` from `budget.py`; all boolean flags stay `False` (read-only mapping).
- Capabilities include `cloud_model`: the single budget-gated exception to the metered-host block. It admits only the own host of the configured provider (`CLOUD_MODEL_HOSTS`: anthropic `api.anthropic.com`, openai `api.openai.com`, google `generativelanguage.googleapis.com`), refuses billing-shaped paths, and leaves every other metered path refused for every other capability.
- `guard(url, capability, provider)` enforces this before any HTTP request; `assert_free` stays strict for local/free routes.

`ai/cloud.py` (new, R1):
- One adapter per vendor wire format behind `CloudModelClient.generate_json()` — structured output, token usage (`prompt_tokens`, `generated_tokens`, `cached_tokens`), request id, stop reason, wall time.
- Typed errors: `CloudAuthError` (401/403, no retry), `CloudRateLimitError` (429 with Retry-After), `CloudUnavailableError` (timeout/5xx/OSError), `CloudRequestError` (malformed request), `CloudError`.
- Bounded retry only on 429 (Retry-After clamped by `cloud_max_retry_wait_seconds`), malformed JSON retried with a repair instruction; timeout is not retried after send.
- Every request calls `policy.guard(url, capability="cloud_model", provider=vendor)` first.
- The API key is fetched from the DPAPI vault by secret *name* (`LEXBRIEF_CLOUD_CREDENTIAL`); no key in config, code, logs or SQLite.

`ai/gateway.py` (R1 metered path):
- Default stays local Ollama (`LEXBRIEF_MODEL_PROVIDER=ollama`, cost ₹0, existing zero-cost behaviour untouched). Setting `LEXBRIEF_MODEL_PROVIDER` to `anthropic` / `openai` / `google` selects the cloud adapter.
- Metered pre-dispatch gate runs under the one-call lock and cannot be skipped: declared vendor → configured model → stored price row (`price_for`) → positive FX rate → credential present in vault → token estimate (input chars/4 + 64, max output) → `budget.decide(..., actor="automation")` **before** dispatch.
- `REFUSE` ⇒ zero HTTP calls, status `refuse` / cause `budget_blocked`, error text begins `BLOCKED_BUDGET:` with estimated INR, spend, ceiling and the untouched owner reserve; `provider_calls`/`agent_runs` record a refused call at cost 0; no `budget_ledger` row.
- `WARN` (projected ≥ ₹640) ⇒ `result.warning` carries the warning reason; call proceeds.
- After a response that reached the provider: one `budget_ledger` row via `record_usage` (actual input/output/cached tokens, actual FX, workflow, endpoint, parent, request id, attempts), and `agent_runs.cost_inr` / `provider_calls.cost_inr` carry the same INR at 8-decimal precision. A ledger write failure is appended to `result.error`, never silently zero.
- `status()` and `as_json()` report `budget_inr = 1000`, real month-to-date `cost_inr = budget.month_spend()`, vendor/metered/provider id. `pipeline_cli._model_line` prints the real cost.
- No fallback: a refused or failed cloud call never reroutes to another provider or host (`providers/registry.py` has no price-based fallback).

`providers/catalogue.py` + `providers/registry.py`:
- Three `metered` specs (`anthropic-cloud`, `openai-cloud`, `google-cloud`), capability `cloud_model`, cost model `paid`, endpoint on the vendor host; `validate()` checks metered shape.
- `record_call` accepts a non-zero cost only for those metered paid specs; every other provider still passes `policy.assert_free`. `summary()` reports real `budget.month_spend()` INR and `budget_inr = 1000`.
- `providers/checks.py` reports metered routes as `UNCHECKED` (availability is decided per call by the gateway gate, not a free probe).

`config.py` (R1): `LEXBRIEF_MODEL_PROVIDER`, `LEXBRIEF_CLOUD_MODEL`, `LEXBRIEF_CLOUD_BASE_URL`, `LEXBRIEF_FX_INR_PER_USD`, `LEXBRIEF_CLOUD_CREDENTIAL`, `LEXBRIEF_CLOUD_TIMEOUT`, `LEXBRIEF_CLOUD_MAX_RETRIES`, `LEXBRIEF_CLOUD_MAX_RETRY_WAIT` (documented in `.env.example`; defaults leave the cloud path off).

## 3. Required behaviour from R1 onward (all enforced)

For every model/API call:
1. Estimate cost before dispatch from `model_prices` (input tokens estimate, max output tokens). Unknown price ⇒ refuse (`unknown_price`), never guess.
2. `budget.decide(connection, estimated_inr, actor="automation")` **before** dispatch. `REFUSE` ⇒ no HTTP request, job/task state `BLOCKED_BUDGET`, reason recorded, owner notified.
3. After the response: compute actual cost from reported usage (input, output, cached tokens; batch rate if supported), actual FX used, insert one `budget_ledger` row via `record_usage` and one `provider_calls` row with request id, latency, retry attempt and status.
4. `WARN` at projected ≥ ₹640 emits `BUDGET_WARNING`; automated refuse at ≥ ₹800 emits `BUDGET_STOP`.
5. Owner reserve is reachable only with `actor="owner"` and explicit owner action; automation never uses it.
6. No provider fallback may bypass a refusal (§16.5).
7. Deterministic local processing and already-persisted workflows continue; completed work is not discarded.

(1–3, 5, 6 are implemented and tested in R1. Owner-facing alert rows `BUDGET_WARNING` / `BUDGET_STOP` beyond the gateway `result.warning` / `BLOCKED_BUDGET` reason are wired into the owner notification in R2 alongside durable jobs; the decision and reason are already returned.)

## 4. Authoritative total-spend usage

`budget_ledger` is the single API ledger (FR-068) — one row per provider call, with provider/model/endpoint, workflow, parent id, tokens (input/output/cached), USD, actual FX, INR, `price_id`, timestamp, and `detail_json` (request id, retry attempt, task, tax/fees when known). No second API cost table. Hosting has its own ledger (`hosting_costs`, implemented in R2, §7).

## 5. Cost-control techniques (§16.6)

Deterministic processing before any LLM call; hash-based change detection (unchanged source ⇒ no model call, FR-011); cache reusable extraction/retrieval; batch non-interactive tasks where supported; prompt caching where actually supported; per-job/token/output caps; bounded retries; task-specific small models where evaluation passes; owner alerts and budget forecasting. Routing chooses the lowest-total-cost option meeting quality/data/budget constraints, else `BLOCKED_WITH_EXPLANATION` (§23.8).

## 6. R1 delivered (task #183)

- Cloud model adapter behind `ai/gateway.py` (mock transport in tests; no live key needed).
- Policy v2, config, catalogue/registry metered routes, gateway pre-dispatch gate, ledger rows, status/as_json/pipeline cost line.
- Tests: `tests/test_r1_cloud_model.py` (31 tests: adapter shapes/usage per vendor, credential pre-check, 401 no-retry, 429 retry-after bound, malformed-output repair billing, timeout no-retry, non-zero `budget_ledger` row, refuse at projected ≥ ₹800 with zero HTTP and no ledger, warn ≥ ₹640, owner ceiling ₹1,000, reserve untouched by automation, unknown price refused, fx 0 refused, no fallback after refusal, registry cost acceptance only for metered specs, config defaults).
- Targeted run: `pytest tests/test_r1_cloud_model.py tests/test_policy.py tests/test_budget.py tests/test_config.py tests/test_ai_gateway.py tests/test_providers.py tests/test_admin_providers.py tests/test_failure_injection.py` → **233 passed** (59.23 s).
- Full release gate (`scripts/release_gate.py --out docs/evidence/r1/gate`, 2026-12-17T05:11Z–05:35Z): **9/9 checks, exit 0**, 3,213 collected, 3,212 passed, 1 allow-listed skip (`tests/test_studio_secrets.py:191` non-Windows refusal), 0 failed, `3212 passed, 1 skipped in 1412.90s`, gate duration 1,416.17 s. Evidence: `docs/evidence/r1/gate/release_gate_evidence.json`. Gate attempt 1 (archived in `docs/evidence/r1/gate_attempt1_timestamp_flake/`) failed 1 pre-existing time-dependent test (`test_studio_publishing.py::test_enqueue_dispatch_pause_defers_job_until_master_resumes` hard-coded `now` after real-time enqueue); fixed by passing an explicit `now` to the test's enqueue call (test-only change, no product code).

**R1 exit gate (§26):** non-zero cost rows, correct budget blocking, regression pass.

## 7. Hosting budget (FR-070, R2 implemented)

Track actual hosting spend against ₹500 monthly: compute, storage, egress, domain (monthly accrual where practical), backups, paid add-ons. Above ₹500 requires owner approval (§28).

`lexbrief/hosting_costs.py` + schema v10 table `hosting_costs` (separate from `budget_ledger` and from the ₹1,000 API envelope — a model call can never consume the hosting line):

- Columns: `entry_id`, `month` (IST `YYYY-MM`), `category` in `compute|storage|egress|domain|backup|addon|other`, `vendor`, `description`, `amount_inr >= 0`, `billing_period`, `incurred_on`, `source_url` (http/https or empty), `is_estimate` (0/1), `detail_json`, `created_at`, `updated_at`. Recording and deleting are audited (`hosting_cost.recorded`, `hosting_cost.deleted`).
- `record_cost(...)`, `delete_cost(...)`, `list_costs(...)`, `month_report(month, budget_inr=500)` and `history(months)`. `month_report` returns `spent_inr`, `remaining_inr`, `over_budget`, `over_budget_inr`, `state` (`within_budget`/`over_budget`), `estimate_inr` vs `verified_inr`, `by_category`, and an explicit warning when over ₹500 (owner approval or a reduced architecture). Exactly ₹500 is on-line; ₹620 reports ₹120 over. An empty month says "no hosting costs recorded for … nothing has been entered, which is not the same as hosting being free".
- CLI: `python -m lexbrief.hosting_costs record --category … --amount-inr … [--month --vendor --description --billing-period --incurred-on --source-url --estimate --actor --json]`, `list`, `report [--month --budget-inr --json]`; `report` exits 1 when over budget, 2 on invalid input.
- Surfaced in `observability.health_snapshot()["cost"]["hosting"]` (`/studio/api/metrics`) with a `warn` alert when over budget.
- Tests: `tests/test_r2_hosting_costs.py` (9 tests: empty-month honesty, record/list/report + audit, over-budget warning at ₹620 and on-line at ₹500, validation, IST month boundary, separation from the AI ledger, history, delete + audit, CLI exit codes).
- Live state (2026-12-17): `hosting_costs` has **0 recorded rows / ₹0**; no paid plan is activated. The selected cloud plan in ADR-025 costs **$3.84 ≈ ₹354.10/month** at live FX — projected, not billed, and not yet incurred (owner must create the account first, OWNER_ACTIONS gate #2).

## 8. Evidence

- `tests/test_budget.py`, `tests/test_policy.py`, `tests/test_r1_cloud_model.py` (31 tests, all passed in targeted run).
- `docs/evidence/r1/gate/` — R1 release gate: 9/9 checks, exit 0, 3,213 collected, 3,212 passed, 1 allow-listed skip, 0 failed, 1,412.90 s pytest / 1,416.17 s gate. `docs/evidence/r1/gate_attempt1_timestamp_flake/` keeps the first attempt (1 failure: pre-existing time-dependent test timestamp, fixed test-only).
- Live database (read-only check, 2026-12-17): `budget_ledger` 0 rows / ₹0; `model_prices` 3 rows; `providers` 16 rows (no `*-cloud` rows yet); `agent_runs` 136 rows cost 0.0; `provider_calls` 124 rows cost 0.0; schema version 9. No live writes were made by R1.
- No real spend to date: all R1 tests use the mock transport; live cloud calls need the owner provider key and env configuration (gate #1 in `OWNER_ACTIONS.md`).
