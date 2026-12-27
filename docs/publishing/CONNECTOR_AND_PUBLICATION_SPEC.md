# Connector and Publication Specification — LexBrief

Status: R8, 2026-12-18 (R0 baseline 2026-12-17). Source: spec §11, §18, §23.7, §24 FR-051…FR-058, §28.

## 1. Destinations (§11.1)

| Destination | Intended account | Code | Live status (R8) |
|---|---|---|---|
| Instagram | Creator / professional account | `distribute/instagram.py` (direct Graph API adapter, preserved); `connectors.PROVIDER_CATALOG["instagram"]` = `instagram-graph` v27.0, `instagram_basic` + `instagram_content_publish` | never live-verified in this repo; mocked (`ChannelMockAdapter`) |
| Facebook | new Mohith's Brief Page | `connectors.PROVIDER_CATALOG["facebook"]` = `meta-graph-pages`, `pages_manage_posts` + `pages_read_engagement`, api_version `unrecorded` | mock adapter only; owner creates Page + authorises |
| LinkedIn | personal profile | `connectors.PROVIDER_CATALOG["linkedin"]` = `linkedin-posts-api`, `w_member_social`, api_version `unrecorded` | mock adapter only; official API eligibility to verify |
| YouTube | channel incl. Shorts | `distribute/youtube.py` (preserved); `connectors.PROVIDER_CATALOG["youtube"]` = `youtube-upload` v3, `youtube.upload` scope, official quota cost model | mocked; never live-verified in this repo |
| X | X account | `connectors.PROVIDER_CATALOG["x"]` = `x-api-v2` v2, `tweet.read` + `tweet.write` + `users.read`, metered | mock adapter only (metered pricing must be stated pre-dispatch; no spend without owner gate) |
| Threads | Threads account | `connectors.PROVIDER_CATALOG["threads"]` = `threads-api`, `threads_basic` + `threads_content_publish`, separate from X | mock adapter only; official API/eligibility to verify |
| Website | mohithbrief.in | `distribute/website.py` (Cloudflare Pages Direct Upload); `connectors.PROVIDER_CATALOG["website"]` = `website-static-deploy` | not live-tested here; deploy only behind approval |

No account is connected until the owner authorises it. Mock connectors are mandatory during development. A mocked connector is never described as live. The R8 catalog (`lexbrief/connectors.py` `PROVIDER_CATALOG`, docs retrieval date `DOCS_RETRIEVED_AT = 2026-12-13`) records provider, API version (or `unrecorded`), official scopes only and the cost model per channel; any scope outside the channel's official list is refused with `scope_not_official`.

## 2. Single-publisher rule (§11.2, FR-051)

Exactly one active publishing provider per channel at any time — direct adapter or approved third-party scheduler, never both for the same item. Connector configuration records: channel; account identity; provider; API version; permission scope; connected status; credential reference (never raw secret — `secret_refs` → DPAPI vault now, cloud secret manager in R2); last health check; publisher enablement; cost model; fallback mode.

R8 implementation (schema v16, `channel_connectors`): `connectors.register_connector` (conflict → `channel_conflict`), `enable_publisher`, `switch_publisher` (owner actor required, audits `connector.publisher.switched`) and the database itself — partial unique index `idx_channel_connectors_active ON channel_connectors (channel) WHERE publisher_enabled = 1`. Only one scheduler provider is catalogued (`buffer`); it can be registered alongside a direct provider only as the disabled standby, never enabled at the same time. `connectors.dispatch_gate` refuses to send on a channel whose active publisher is disabled, not connected, revoked or rate-limited.

## 3. Publication state machine (§11.3, FR-057)

```
DRAFT → QC_PASSED → WAITING_APPROVAL → APPROVED → SCHEDULED → QUEUED
→ SUBMITTING → REMOTE_ACCEPTED → VERIFIED_PUBLISHED
```

Failure/other: `REJECTED, BLOCKED, CANCELLED, FAILED_RETRYABLE, FAILED_FINAL, RECONCILIATION_REQUIRED, REMOVED_OR_TAKEN_DOWN`.

A provider HTTP 200/202 is **not** proof of public visibility. Use provider-returned IDs/URLs and a documented verification method. Provider response (`publication_records` accepted/remote id) and verification (`verified_at`) are stored separately (FR-057). Existing code: `publication_records` + `distribute/store.py`, `ship.py`; one send and one status check on ambiguous timeout (`test_distribute_*`).

## 4. Idempotency (§11.4, FR-052)

```
delivery_key = parent_content_id + channel + content_version + connector_id + media_manifest_hash
```

Before retrying a timed-out publication, reconcile against provider status where supported. One delivery attempt per request. Duplicate publishers and repeated job execution must not create multiple public posts. Existing: `idem_…` keys and ledger lookup in `publishing.py`/`distribute/store.py`; the R8 mock adapter keys its posts by idempotency key (`deterministic_id(channel, key)`) and a repeated `publish_or_dispatch` with the same key returns the existing remote id instead of a second post.

## 5. Dispatch algorithm (§23.7, FR-056)

`dispatch_publication(item, channel)`: require `item.qc_passed`; `approval_state ∈ allowed_states(channel.policy)`; `not global_pause and not channel.pause`; `policy.can_publish(channel, risk_class)`; `budget.can_cover_estimated_api_cost(channel)`; stable delivery key with the active connector; if ledger key exists → reconcile existing attempt; else create queued attempt → `connector.prepare_validate_and_send` → record provider response; if ambiguous timeout → reconcile remote state before retry; if accepted → verify remote id → set verified or pending → return ledger state. Tests must show **zero HTTP calls when any gate blocks**.

R8: `lexbrief.studio.publishing.dispatch_publication` consults `connectors.dispatch_gate(conn, channel)` before any send (step 3b). The connector gate applies only when the channel has `channel_connectors` rows — channels without rows keep the legacy Studio path unchanged, and the test-only `mock` platform is never routed through the connector layer. A rate-limit hold marks the publication `rate_limited` (state stays `ready`/`scheduled`, scheduled time moves to the retry-after instant when one exists) and sends nothing. An adapter `token_revoked` outcome (provider 401) fails the publication with recovery `token_revoked`, revokes the active connector (`connected_status = disabled`, `revoked_at` set, publisher enablement untouched) and requires an owner reconnect before the gate allows sending again.

## 6. Scheduler (§11.5)

Consider channel availability/rate limits; owner-approved content window; time zone; priority/freshness; competing posts and frequency caps; channel performance where evidence suffices; media processing readiness; approval expiry; API budget; source/legal urgency. It recommends time windows and must not claim a universally optimal time. High-priority legal commencement alerts may override queue order only under configured urgent-publication policy **and owner approval**.

## 7. Prohibited automation (§11.6)

No mass following, mass liking, spam comments, unsolicited DMs, fake engagement, rate-limit evasion or unauthorised scraping. Connector behaviour complies with current platform terms and scopes. No auto-top-up, no paid fallback (`policy.FLAGS` stay False).

## 8. Connector contract (§18)

Every connector implements:

| Method | Purpose |
|---|---|
| `health_check()` | reachable, token validity, capability snapshot |
| `connect()` / `authorise()` | OAuth start/callback (mock in tests) |
| `refresh_credentials()` | refresh via secret store reference |
| `get_capabilities()` | formats, limits, media, scheduling, metrics support |
| `prepare_payload(item)` | channel-native payload |
| `validate_payload(payload)` | local schema/limit validation before any HTTP |
| `publish_or_dispatch(payload, idempotency_key)` | one attempt, returns provider response / remote id or typed error |
| `get_remote_status(remote_id)` | verification and reconciliation |
| `get_metrics(remote_id, period)` | only when API supports; preserves provider/period/denominator |
| `revoke()` / `disconnect()` | revoke token and mark disconnected |
| `estimate_cost(payload)` | pre-dispatch cost (usually 0; metered APIs must state) |
| `record_cost(response)` | writes ledger when the provider charges |

Typed results: `accepted(remote_id)`, `accepted_pending_verification`, `ambiguous_timeout`, `rate_limited(retry_after)`, `auth_revoked`, `rejected(reason)`, `unsupported(reason) → ready package`. Existing base in `distribute/http.py` (policy-guarded transport), `distribute/packages.py` (ready-to-post packages), `distribute/controls.py` (master pause + per-platform opt-in), `distribute/store.py`, `distribute/ship.py`, `distribute/credentials.py`.

R8: `lexbrief/connectors.py` `ChannelMockAdapter(channel)` implements every method above for all seven channels (`test_mock_adapter_implements_every_contract_method_per_channel`), and `evaluate_connector` runs the health probe through an adapter (default mock; `connectors.register_adapter` / `reset_adapters`). `refresh_credentials()` and `get_metrics()` answer `unsupported` — no fake success. `estimate_cost` returns 0.0 for free channels and `amount None` with `cost_model "metered"` for X; `record_cost` refuses any non-zero amount with `paid_capability_blocked`. `install_mock_adapters()` is opt-in for dispatch tests and the R8 evaluation and never changes the Studio default registry. The deterministic exit gate `lexbrief/connector_eval.py` proves the contract, the single-publisher rule, outcome handling, rate limits and revocation with zero network and zero model calls.

## 9. Capability gaps (§24 FR-055)

Unsupported channel capability yields a ready-to-publish package with explicit manual steps — never a fake success. Tested in `test_distribute_packages.py`, `test_studio_publishing.py`, `test_distribute_*`.

## 10. Status (R8)

Implemented (local, mock): FR-051, FR-052, FR-053 (preserved legacy adapters, still never live-verified), FR-054 (Facebook Page, LinkedIn personal, X, Threads, plus Instagram/YouTube/website catalog entries; mock adapters only), FR-055, FR-056, FR-057, FR-058 (rate limits, token revocation, ambiguous timeouts).

Evidence: schema v16 (`lexbrief/storage/migrations_v16.py`), `lexbrief/connectors.py`, `lexbrief/studio/publishing.py` gate + reconciliation, `lexbrief/connector_eval.py`, `tests/test_migrations_v16.py`, `tests/test_r8_connectors.py`, `tests/test_r8_connectors_eval.py`, `docs/evidence/r8/distribution_eval.json`.

Honest limits: every connector is a mock adapter — no OAuth app, no credential and no live API call exists in this repo. An authorised live test per connector runs only after explicit owner approval (`connectors.record_live_verification` requires an owner approval reference). Website CMS is R7 (`lexbrief/website.py`). Owner actions: see `docs/operations/OWNER_ACTIONS.md`.
