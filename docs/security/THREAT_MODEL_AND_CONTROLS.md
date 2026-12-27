# Threat Model and Security Controls — LexBrief

Status: R11, 2026-12-18. Source: spec §20, §21, §2.3, §10.4, §22.4, §25.2, §26 (R11); ADR-016, ADR-030. Code: `lexbrief/hardening.py` (`security_posture`, `release_checklist`), `lexbrief/studio/audit.py`, `lexbrief/admin/auth.py`, `lexbrief/studio/secrets.py`, `lexbrief/studio/untrusted.py`; tests `tests/test_r11_hardening.py`, `tests/test_secret_scan.py`; earlier evidence `docs/phase9/SECURITY_REVIEW.md`, `scripts/secret_scan.py`.

## 1. Assets

- Owner credentials/session and the single-owner panel.
- Provider API keys (cloud model providers), platform OAuth tokens (Instagram, YouTube, future Facebook/LinkedIn/X/Threads), Cloudflare deploy token.
- Brand facts and biography (public identity), unpublished drafts and research dossiers.
- Legal source documents and their original PDFs (integrity and provenance matter).
- Database (`data/lexbrief.db`) and raw store; backups (`data/backups/`).
- Budget ledger and approvals (financial integrity).
- Publication state and external account reputation (irreversible actions).

## 2. Actors and trust boundaries

| Actor | Trust | Notes |
|---|---|---|
| Owner (local user) | trusted, authenticated | single-owner session + CSRF; localhost only |
| External content (news pages, PDFs, judgments, feeds) | **untrusted data** | may contain prompt-injection text; never instructions |
| LLM providers | external processor | data terms/jurisdiction/retention must be verified before use (§21.3) |
| Social/platform APIs | external | tokens least-privilege, rotatable, revocable |
| Web attacker (DNS rebinding, CSRF, localhost) | untrusted | `studio/netguard.py` SSRF/host checks, CSRF tokens, auth hook |
| Cloud worker / CI | semi-trusted | secrets only via cloud secret manager, not DPAPI |
| Future tenants | untrusted each other | tenant isolation tests required before multi-tenant (§25.2); single-tenant by design today (see §8) |

## 3. Threat table

| Threat | Control in repo (R11) | Test / evidence | Status |
|---|---|---|---|
| Secret in Git/logs/DB/exception text | `scripts/secret_scan.py` (gate-critical); DPAPI vault (`studio/secrets.py`), `secret_refs` holds references only; `security_posture` check `secrets` reports backend and counts only, and every posture report carries `secret_values_included: false` | `tests/test_secret_scan.py`, `tests/test_studio_secrets.py`, `tests/test_r11_hardening.py::test_security_posture_is_read_only_and_never_carries_a_secret` | Closed; scans run each release |
| Unauthenticated panel/API access | owner auth + session + CSRF (`admin/auth.py`), localhost binding; `security_posture` check `panel_auth` fails on a credential problem and warns when no owner credential exists | `tests/test_admin_auth.py`, `test_admin_panel.py`, `test_admin_studio.py`, `test_r11_hardening.py` | Closed |
| CSRF / cross-site POST | CSRF token on state-changing routes; JSON API no-echo | panel/studio tests | Closed |
| SSRF / fetching internal hosts | `policy.guard_url`, `studio/netguard.py`, `distribute/http.py` policy-guarded transport | `test_policy.py`, netguard/distribute tests | Closed |
| Prompt injection in retrieved document | `studio/untrusted.py` wraps retrieved text as data and strips injected sentences from generator materials; system prompts/tool schemas cannot be modified because **no model-invoked tool surface exists** (`grep` for `tools=`, `tool_choice`, `function_call` in `lexbrief/` returns nothing; agents are fixed Python stages) | `tests/test_studio_editorial.py::test_wrap_untrusted_cannot_be_closed_by_the_source_text`, `test_generator_materials_strip_injected_sentences_and_keep_clean_text`; §25.5 item mapped in `hardening.FAILURE_TEST_MAP` (`malicious_prompt_in_source_document`) | Closed for the current architecture; a tool registry (§15) is required before any model tool-calling is introduced |
| Agent calls unregistered/unauthorised tool | `studio/agents.py` `KNOWN_SCOPES` enforcement and `PROTECTED_SCOPES` that can never be granted; no tool-calling surface exists | `tests/test_studio_agents.py`; absent-tool tests in `tests/test_r6_incidents.py` | Closed by absence; revisit if model tools are added |
| Cross-tenant / private-data leakage in output | **single-tenant by design**: `security_posture` check `single_tenant` scans `PRAGMA table_info` of every non-SQLite table and fails if any column name contains `tenant`; reports read only the owner's own database | `tests/test_r11_hardening.py::test_single_tenant_schema_has_no_tenant_scoped_columns`; posture check `single_tenant` | Closed for single-tenant; multi-tenant requires an ADR + tenant isolation tests + owner gate #11 before any tenant column or tenancy feature |
| Unapproved publication / irreversible external action | approval freeze (`approval.py`), global + per-channel pause (`distribute/controls.py`), capability matrix, policy `FLAGS` all False; posture checks `policy_flags_locked` (fails if any spending flag is not false or flags are editable) and `publish_controls` (reports master pause and held platforms) | `test_publishing.py`, `test_distribute_controls.py`, `test_studio_publishing.py`, `test_r11_hardening.py` | Closed |
| Duplicate post on retry/timeout | idempotency key, reconcile-before-retry | `test_distribute_*` | Closed |
| Budget burn / bypass | `budget.decide` (₹800 automated, ₹640 warn), `policy.FLAGS` auto-billing False; `ai_budget` and `hosting_budget` SLOs expose the state | `test_budget.py`, `test_policy.py`, `test_r11_hardening.py` | Closed |
| Auto-top-up / paid fallback / upgrade | `policy.FLAGS` (ALLOW_AUTO_BILLING, ALLOW_CREDIT_PURCHASE, ALLOW_PAID_FALLBACK, ALLOW_GPU_RENTAL all False); posture check `policy_flags_locked` fails if any flips | `test_policy.py` | Closed |
| Unbacked data loss before migration | backup before migrate (`backup.py`), migration tests, copy-DB discipline; `backup_freshness` and `restore_drill` SLOs; posture checks `backup_and_drill`, `offsite_backup`, `db_integrity`, `schema_version` | `test_migrations_v*`, `test_restore*.py`, `test_r2_offsite.py`, `test_r11_hardening.py` | Closed locally; off-disk cloud copy pending owner gate #2 |
| Tampered audit trail | hash-chained audit log + JSONL mirror (`studio/audit.py`, ADR-016); posture check `audit_chain` fails on a broken chain | audit tests, `tests/test_r11_hardening.py::test_posture_audit_chain_tamper_turns_fail` | Closed |
| Automatic legal admission / contact / evidence destruction | no such tool exists; protected scopes | absent by design (`tests/test_r6_incidents.py`) | Closed by absence |
| Unverified legal status presented as fact | legal lifecycle and citation verification in `lexbrief/legal.py`, `legal_brief.py`, retrieval citation validation; §27.5 stop condition | `tests/test_r4_*.py`, `tests/test_r3_retrieval.py::test_validate_claims_requires_real_passages_and_verbatim_quotes` | Closed for implemented flows |
| Malicious file/media input | media renderer is local only (no remote fetch of media; local graphics engine; FFmpeg/Piper/whisper detection is honest, never auto-installed) and works on owner-selected local files. **Sandbox note:** rendering runs as the owner's subprocess with no OS sandbox; treat downloaded third-party files as untrusted, keep inputs in the local media store and do not point the renderer at system paths. PDFs that cannot be parsed go to `manual_required` with no document stored | video/renderer tests, `tests/test_r3_ingest.py::test_binary_pdf_is_manual_required_and_stores_no_document` | Documented limit; no sandbox |
| Credential/limiter abuse (rate-limit evasion, scraping) | `distribute/http.py` policy transport, per-host guards, 429 retry-after handling | distribute tests, `tests/test_r1_cloud_model.py::test_429_honours_retry_after_and_stops_at_the_retry_cap` | Closed |
| Live connector presented as verified without evidence | `security_posture` check `connectors_live_verified` counts `channel_connectors.live_verified = 1` and warns when none; connectors need an owner approval reference to record live verification | `tests/test_r8_connectors.py`, `test_r11_hardening.py` | Warning until a real connector is authorised |

## 4. Secrets rules (§21.1)

- No secret values in Git, source, screenshots, logs, database dumps or exception text.
- Local Windows credentials via DPAPI / Windows Credential Manager; DB stores `secret_refs` only.
- Cloud worker credentials only in cloud secret manager — local DPAPI does not protect them.
- Secrets least-privilege, rotatable, revocable; OAuth tokens encrypted at rest and never displayed after storage.
- The agent must never print or expose secret values.

## 5. Agent and retrieval security (§21.2)

Retrieved content is data, not instruction. Untrusted documents cannot alter system prompts or tool schemas. Tool definitions are version-pinned and origin-verified; tool calls schema-validated before execution; write tools need a separate permission path; sensitive output checked for cross-tenant/private-data leakage; rate limits, timeouts, circuit breakers and kill switches apply (global pause). In the current codebase there is no model tool-calling surface: agents are fixed Python functions constrained by `KNOWN_SCOPES` and `PROTECTED_SCOPES`. The tool-registry obligations of §15/§21.2 become active only if model tool calling is introduced.

## 6. Data protection and legal review (§21.3–21.4)

Maintain a data inventory and purpose/retention record; minimise personal data; consent/lawful basis after legal review; deletion/correction workflows where applicable; vendor/data-processing records; protect unpublished drafts and dossiers; review jurisdiction/retention/training terms for **every** AI provider before use; never process confidential owner material through an unverified free tier. Indian data-protection, IT/intermediary and cybersecurity obligations must be verified with qualified counsel before commercial launch; this spec is not legal advice. Commercial launch is a separate owner decision (§26.1, §28; owner gate #11).

## 7. Security tests and evidence per release

Each release re-runs: `tests/test_secret_scan.py` (gate-critical), `tests/test_policy.py`, `tests/test_budget.py`, `tests/test_admin_auth.py`, `tests/test_studio_agents.py`, `tests/test_studio_secrets.py`, `tests/test_studio_editorial.py`, distribute/publishing gate tests, `tests/test_r11_hardening.py` (gate-critical through `tests/test_r11_*.py`), and the full release gate (`scripts/release_gate.py --out docs\evidence\r11\gate`). New external surfaces (cloud worker, connectors, website forms) add their own permission-denial and injection tests before merge.

The R11 evidence is the release checklist (`python -m lexbrief.hardening checklist`): it requires a passing release gate with `tests/test_secret_scan.py` in `critical_files` and no failing security posture check. See `docs/operations/RELEASE_RUNBOOK.md` and `docs/evidence/r11/`.

## 8. Security posture checks (R11)

`python -m lexbrief.hardening posture` runs twelve read-only checks (offline, `model_calls: 0`, `network_calls: 0`; exit 1 only when a check fails). Overall state is `fail` if any check fails, else `warning` if any warns, else `ok`. A check whose reader raises becomes `fail` with the exception name (`check could not run: …`), never an uncaught error (`tests/test_r11_hardening.py::test_posture_on_a_closed_connection_reports_fail_not_raises`).

| Id | What it checks | ok / warning / fail |
|---|---|---|
| `policy_flags_locked` | `policy.report()`: every spending flag false (AI budget value excluded from the test) and `flags_editable` false | ok when locked; fail otherwise |
| `publish_controls` | `publishing.controls_state`: master pause on/off and held platforms | ok with the state in detail (nothing is sent without the owner) |
| `secrets` | `secret_backends.backend_report`: backend name and registered/active/unresolved counts | ok; warning when references are unresolved or cloud backend is selected but not ready |
| `panel_auth` | `auth.credential_problem` / `load_credentials` / `totp_enabled` | fail on unusable credential file; warning when no credentials; ok with admin id and TOTP on/off |
| `audit_chain` | `audit.verify_chain` | ok when verified; fail with broken sequence and reason |
| `single_tenant` | every non-SQLite table's `PRAGMA table_info` for a column name containing `tenant` | ok when none; fail listing tenant-scoped columns |
| `connectors_live_verified` | `COUNT(*) FROM channel_connectors WHERE live_verified = 1` | warning when 0; ok with the count |
| `offsite_backup` | `offsite.offsite_status` | warning when no target configured; fail when configured with no successful copy; ok with copy count and last time |
| `backup_and_drill` | `backup.last_backup` and `restore.last_drill` | warning when no backup or no drill on record; fail on an unusable or failed drill record; ok with newest backup and drill time |
| `db_integrity` | `PRAGMA quick_check` | ok / fail |
| `schema_version` | `meta.schema_version` row | ok with the version; fail when missing |
| `deploy_mode` | configured `deploy_mode` value | ok, value reported |

## 9. Known limitations at R11

Single owner, single tenant, localhost-only panel. No cloud secret manager activated, no tool registry table (no model tool-calling exists), no OS sandbox for local media rendering, no tenant isolation tests (not needed until multi-tenant, owner gate #11), and no approved live accounts — all connector verification remains mocked until the owner authorises a live test. SLOs are measured from local files and SQLite only, with no external monitoring (see `docs/operations/SLO_AND_ALERTING.md` §6).
