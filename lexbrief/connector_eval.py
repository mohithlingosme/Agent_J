"""R8 exit gate: deterministic, offline evaluation of the distribution connectors.

Runs the real modules against an in-memory SQLite database with mock connectors only:

* §11.1/§11.2 — the seven destinations (Instagram Creator, Facebook Page, LinkedIn
  personal, YouTube, X, Threads, the website) in the capability and permission matrix,
  each with its recorded provider, API version, docs link, docs retrieval date, official
  permission scopes, cost model and fallback mode. A connector is ``connected`` only when
  its credential reference is active in the vault, every required scope is granted and an
  adapter answered the health probe.
* FR-051 — exactly one active publisher per channel: a second one is refused by the API
  and by the partial unique index, switching is audited, and disabling leaves no active
  publisher so the dispatch gate refuses to send.
* §18.2 — the connector contract including the explicit ``unsupported`` answers for
  capabilities this build does not provide (credential refresh, metrics) and the
  zero-cost refusal of a paid capability.
* FR-053 — the existing Instagram and YouTube adapters in ``lexbrief.distribute`` are
  preserved and stay aligned with the recorded catalog facts.
* FR-055/FR-057/FR-058 — dispatch through the connector layer: accepted, timed-out and
  reconciled, lost timeout, rejected, HTTP 429 rate limit parked until retry-after, and an
  HTTP 401 that revokes the connector. Provider responses and the local reconciliation are
  stored separately, and a live verification requires an owner approval reference.

No model call and no network call is made; every adapter is a local mock.
"""

from __future__ import annotations

import argparse
import inspect
import itertools
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Callable

from lexbrief import connectors
from lexbrief.content.items import ContentStore
from lexbrief.storage.migrations import deterministic_id
from lexbrief.storage.schema import initialize_schema
from lexbrief.studio import approval, campaigns, publishing

DEFAULT_NOW = "2026-12-18T02:30:00+00:00"

HEADLINE = "Supreme Court hearing on environmental penalties"
LEAD = "The court examined how much industry owes when it crosses pollution limits."
HAPPENED = "A bench of two judges heard argument for four hours on how a penalty is calculated."
BODY = "The written order is expected within two weeks and will be watched by every regulated plant."
MATTERS = "The formula decides what the next set of cases will be ordered to pay."
DISCLOSURE = "AI-assisted drafting; reviewed and approved by the editor before publishing."

UTC_AWAITING_CHAIN = (
    "SCORED",
    "RESEARCHING",
    "RESEARCH_VERIFIED",
    "EDITORIAL_READY",
    "DRAFTING",
    "CONTENT_GENERATED",
    "MEDIA_PRODUCTION",
    "QUALITY_CHECK",
    "CAMPAIGN_READY",
    "AWAITING_CAMPAIGN_APPROVAL",
)

THRESHOLDS: dict[str, float] = {
    "capability_matrix_accuracy": 1.0,
    "single_publisher_accuracy": 1.0,
    "connector_contract_accuracy": 1.0,
    "outcome_handling_accuracy": 1.0,
    "rate_limit_accuracy": 1.0,
    "revocation_accuracy": 1.0,
    "preservation_accuracy": 1.0,
}

_CATEGORY_METRIC: dict[str, str] = {
    "matrix": "capability_matrix_accuracy",
    "publisher": "single_publisher_accuracy",
    "contract": "connector_contract_accuracy",
    "outcomes": "outcome_handling_accuracy",
    "rate_limit": "rate_limit_accuracy",
    "revocation": "revocation_accuracy",
    "preserve": "preservation_accuracy",
}


class _Checks:
    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []
        self.scenario = ""
        self.scenario_order: list[str] = []
        self.scenario_failures: dict[str, list[str]] = {}

    def start(self, scenario_id: str) -> None:
        self.scenario = scenario_id
        if scenario_id not in self.scenario_order:
            self.scenario_order.append(scenario_id)
            self.scenario_failures[scenario_id] = []

    def check(self, category: str, name: str, condition: Any, detail: str = "") -> bool:
        passed = bool(condition)
        full = f"{self.scenario}.{name}"
        self.entries.append(
            {
                "check": full,
                "scenario": self.scenario,
                "category": category,
                "passed": passed,
                "detail": str(detail)[:500],
            }
        )
        if not passed:
            self.scenario_failures.setdefault(self.scenario, []).append(full)
        return passed


def _new_connection() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    initialize_schema(connection)
    return connection


def _raises(fn: Callable[[], Any], exc: type[BaseException]) -> bool:
    try:
        fn()
    except exc:
        return True
    except Exception:  # noqa: BLE001 - an unexpected exception type is not a clean refusal
        return False
    return False


def _raised_code(fn: Callable[[], Any], code: str) -> bool:
    try:
        fn()
    except connectors.ConnectorError as exc:
        return exc.code == code
    except Exception:  # noqa: BLE001 - any other error is not the expected refusal
        return False
    return False


def _seed_secret(
    connection: sqlite3.Connection, name: str, *, status: str = "active", at: str = DEFAULT_NOW
) -> None:
    connection.execute(
        "INSERT INTO secret_refs (ref_id, name, storage, status, created_at, updated_at)"
        " VALUES (?, ?, 'dpapi_file', ?, ?, ?)",
        (deterministic_id("sec", name), name, status, at, at),
    )


def _account(connection: sqlite3.Connection, platform: str, secret_ref: str) -> dict[str, Any]:
    scopes = list(publishing.PLATFORM_CATALOG[platform]["required_scopes"])
    result = publishing.register_account(
        connection,
        platform=platform,
        account_name=f"{platform} account",
        external_account_id=f"{platform}-ext-1",
        secret_ref=secret_ref,
        scopes=scopes,
        actor="owner",
    )
    return result["account"]


_ITEM_SEQ = itertools.count(1)


def _approved_campaign(
    connection: sqlite3.Connection,
    *,
    targets: tuple[str, ...] = ("facebook",),
    disclosures: tuple[str, ...] = (DISCLOSURE,),
    media_refs: list[Any] | None = None,
) -> tuple[str, str, dict[str, Any]]:
    store = ContentStore(connection)
    seq = next(_ITEM_SEQ)
    brief = store.create(
        kind="brief",
        title=HEADLINE,
        domain="law",
        item_id=f"itm_r8eval{seq:04d}",
    )
    store.add_version(
        brief["item_id"],
        headline=HEADLINE,
        lead=LEAD,
        what_happened=HAPPENED,
        body=BODY,
        why_it_matters=MATTERS,
        key_points_json=["Penalties are assessed per violation cycle."],
        caveats_json=["Implementation dates may be extended"],
        author="agent",
    )
    campaign = campaigns.create_campaign(connection, title=f"Environmental penalties hearing {seq}")
    campaign_id = campaign["campaign_id"]
    for target in UTC_AWAITING_CHAIN:
        campaigns.transition_campaign(connection, campaign_id, target)
    frozen = approval.freeze_campaign(
        connection,
        campaign_id,
        content_refs=[{"item_id": brief["item_id"], "version": 1}],
        platform_targets=list(targets),
        disclosures=list(disclosures),
        media_refs=list(media_refs or []),
        schedule_at="",
        schedule_tz="",
        actor="owner",
    )
    return campaign_id, str(brief["item_id"]), frozen


def _plan(connection: sqlite3.Connection, platform: str) -> dict[str, Any]:
    campaign_id, _item_id, _frozen = _approved_campaign(connection, targets=(platform,))
    planned = publishing.plan_publication(connection, campaign_id, platform=platform, actor="owner")
    return planned["publication"]


def _plan_scheduled(
    connection: sqlite3.Connection, platform: str, schedule_at: str, *, schedule_tz: str = "UTC"
) -> dict[str, Any]:
    record = _plan(connection, platform)
    return publishing.schedule_publication(
        connection,
        record["publication_id"],
        schedule_at=schedule_at,
        schedule_tz=schedule_tz,
        actor="owner",
    )


def _audit_actions(connection: sqlite3.Connection) -> set[str]:
    return {str(row[0]) for row in connection.execute("SELECT action FROM audit_logs")}


def _run(connection: sqlite3.Connection, write_evidence: str | Path | None) -> dict[str, Any]:
    checks = _Checks()
    connectors.reset_adapters()
    publishing.reset_adapters()
    installed = connectors.install_mock_adapters()
    try:
        # ------------------------------------------------------------------
        # 1. Capability and permission matrix (§11.1/§11.2)
        # ------------------------------------------------------------------
        checks.start("matrix")
        matrix = connectors.connector_matrix(connection, now=DEFAULT_NOW)
        channels = matrix["channels"]
        catalog_ok = True
        for name in connectors.CONNECTOR_CHANNELS:
            info = channels.get(name) or {}
            spec = connectors.PROVIDER_CATALOG[name]
            catalog_ok = catalog_ok and (
                info.get("provider") == spec["provider"]
                and info.get("api_version") == spec["api_version"]
                and str(info.get("docs_url") or "").startswith("https://")
                and info.get("docs_retrieved_at") == connectors.DOCS_RETRIEVED_AT
                and info.get("cost_model") in connectors.COST_MODELS
                and info.get("fallback_mode") in connectors.FALLBACK_MODES
                and info.get("required_scopes") == list(spec["required_scopes"])
                and info.get("status") == "not_configured"
                and info.get("missing_scopes") == list(spec["required_scopes"])
                and info.get("active_connector_id") == ""
            )
        checks.check(
            "matrix",
            "capability_and_permission_matrix_lists_all_seven_channels_from_the_catalog",
            installed == list(connectors.CONNECTOR_CHANNELS)
            and list(channels) == list(connectors.CONNECTOR_CHANNELS)
            and "mock" not in channels
            and len(channels) == 7
            and catalog_ok
            and matrix["counts"]["not_configured"] == 7
            and matrix["active_publishers"] == {}
            and matrix["connected"] == []
            and matrix["any_connected"] is False
            and matrix["live_verified"] == []
            and matrix["legend"] == dict(connectors.STATUS_LABELS)
            and matrix["mock_adapters"] is True,
            f"channels={list(channels)} counts={matrix['counts']}",
        )

        registered_x = connectors.register_connector(
            connection,
            channel="x",
            account_identity="Mohith on X",
            actor="owner",
            now=DEFAULT_NOW,
        )
        x_connector = registered_x["connector"]
        x_id = x_connector["connector_id"]
        x_history = connectors.health_history(connection, x_id)
        checks.check(
            "matrix",
            "registration_without_credentials_is_never_connected",
            registered_x["created"] is True
            and x_connector["provider"] == "x-api-v2"
            and x_connector["api_version"] == "v2"
            and x_connector["credential_ref"] == ""
            and x_connector["publisher_enabled"] is False
            and x_connector["live_verified"] is False
            and x_connector["connected_status"] == "not_configured"
            and registered_x["health"]["status"] == "not_configured"
            and len(x_history) >= 1
            and x_history[0]["status"] == "not_configured"
            and connectors.evaluate_connector(connection, x_id, probe=False)["status"]
            == "not_configured"
            and {"connector.registered", "connector.health.checked"} <= _audit_actions(connection),
            f"status={x_connector['connected_status']} history={len(x_history)}",
        )

        _seed_secret(connection, "x_token")
        partial_x = connectors.register_connector(
            connection,
            channel="x",
            account_identity="Mohith on X",
            credential_ref="x_token",
            permission_scopes=["tweet.read"],
            actor="owner",
            now=DEFAULT_NOW,
        )
        unofficial_refused = _raised_code(
            lambda: connectors.register_connector(
                connection,
                channel="x",
                account_identity="Mohith on X",
                credential_ref="x_token",
                permission_scopes=["tweet.read", "email.write"],
                actor="owner",
            ),
            "scope_not_official",
        )
        unknown_secret_refused = _raised_code(
            lambda: connectors.register_connector(
                connection,
                channel="x",
                account_identity="Mohith on X",
                credential_ref="raw-secret-value-123",
                actor="owner",
            ),
            "validation",
        )
        unknown_provider_refused = _raised_code(
            lambda: connectors.register_connector(
                connection,
                channel="x",
                account_identity="Mohith on X",
                provider="random-provider",
                actor="owner",
            ),
            "unknown_provider",
        )
        missing_identity_refused = _raised_code(
            lambda: connectors.register_connector(
                connection,
                channel="x",
                account_identity="   ",
                actor="owner",
            ),
            "validation",
        )
        checks.check(
            "matrix",
            "missing_scopes_unofficial_scopes_and_unknown_credentials_are_refused",
            partial_x["health"]["status"] == "permission_missing"
            and set(partial_x["connector"]["missing_scopes"]) == {"tweet.write", "users.read"}
            and unofficial_refused
            and unknown_secret_refused
            and unknown_provider_refused
            and missing_identity_refused,
            f"status={partial_x['health']['status']} unofficial={unofficial_refused} "
            f"secret={unknown_secret_refused} provider={unknown_provider_refused} "
            f"identity={missing_identity_refused}",
        )

        _seed_secret(connection, "facebook_token")
        registered_fb = connectors.register_connector(
            connection,
            channel="facebook",
            account_identity="Mohith Brief Page",
            credential_ref="facebook_token",
            permission_scopes=["pages_manage_posts", "pages_read_engagement"],
            actor="owner",
            now=DEFAULT_NOW,
        )
        fb_connector = registered_fb["connector"]
        fb_id = fb_connector["connector_id"]
        failing_probe = connectors.ChannelMockAdapter("facebook", probe_error="simulated probe failure")
        probe_error_state = connectors.health_check(
            connection, fb_id, adapter=failing_probe, actor="owner", now=DEFAULT_NOW
        )
        restored_probe = connectors.health_check(connection, fb_id, actor="owner", now=DEFAULT_NOW)
        connection.execute("UPDATE secret_refs SET status = 'revoked' WHERE name = 'facebook_token'")
        inactive_secret_state = connectors.health_check(
            connection, fb_id, actor="owner", now=DEFAULT_NOW
        )
        connection.execute("UPDATE secret_refs SET status = 'active' WHERE name = 'facebook_token'")
        active_secret_state = connectors.health_check(
            connection, fb_id, actor="owner", now=DEFAULT_NOW
        )
        fb_history = connectors.health_history(connection, fb_id)
        enabled_fb = connectors.enable_publisher(
            connection, fb_id, actor="owner", reason="primary channel", now=DEFAULT_NOW
        )
        refreshed = connectors.connector_matrix(connection, refresh=True, now=DEFAULT_NOW)
        checks.check(
            "matrix",
            "connected_needs_an_active_secret_full_official_scopes_and_a_working_probe",
            registered_fb["created"] is True
            and registered_fb["health"]["status"] == "connected"
            and fb_connector["live_verified"] is False
            and registered_fb["health"]["adapter_kind"] == "mock"
            and registered_fb["health"]["adapter_implemented"] is True
            and probe_error_state["status"] == "error"
            and "simulated probe failure" in " ".join(probe_error_state["reasons"])
            and restored_probe["status"] == "connected"
            and inactive_secret_state["status"] == "not_configured"
            and active_secret_state["status"] == "connected"
            and len(fb_history) >= 4
            and fb_history[0]["status"] == "connected"
            and fb_history[0]["check_id"] > fb_history[1]["check_id"]
            and {"connected", "error", "not_configured"} <= {row["status"] for row in fb_history}
            and enabled_fb["publisher_enabled"] is True
            and refreshed["channels"]["facebook"]["status"] == "connected"
            and refreshed["counts"]["connected"] == 1
            and refreshed["connected"] == ["facebook"]
            and refreshed["active_publishers"].get("facebook") == fb_id,
            f"probe={probe_error_state['status']} inactive={inactive_secret_state['status']} "
            f"history={[row['status'] for row in fb_history][:6]}",
        )

        # ------------------------------------------------------------------
        # 2. Single active publisher per channel (FR-051)
        # ------------------------------------------------------------------
        checks.start("publisher")
        _seed_secret(connection, "linkedin_token")
        direct = connectors.register_connector(
            connection,
            channel="linkedin",
            account_identity="Mohith on LinkedIn",
            credential_ref="linkedin_token",
            permission_scopes=["w_member_social"],
            actor="owner",
            now=DEFAULT_NOW,
        )["connector"]
        scheduler = connectors.register_connector(
            connection,
            channel="linkedin",
            account_identity="Buffer queue",
            provider="buffer",
            permission_scopes=[],
            actor="owner",
            now=DEFAULT_NOW,
        )["connector"]
        direct_id = direct["connector_id"]
        scheduler_id = scheduler["connector_id"]
        linkedin_rows = connectors.list_connectors(connection, "linkedin")
        linkedin_matrix = connectors.connector_matrix(connection, now=DEFAULT_NOW)["channels"][
            "linkedin"
        ]
        checks.check(
            "publisher",
            "registering_two_providers_on_one_channel_stores_both_with_no_active_publisher",
            len(linkedin_rows) == 2
            and scheduled_provider_ok(scheduler)
            and connectors.active_publisher(connection, "linkedin") is None
            and linkedin_matrix["status"] == "not_configured"
            and any("no active publisher" in reason for reason in linkedin_matrix["reasons"]),
            f"rows={len(linkedin_rows)} provider={scheduler['provider']}",
        )

        enabled_direct = connectors.enable_publisher(
            connection, direct_id, actor="owner", reason="primary channel", now=DEFAULT_NOW
        )
        checks.check(
            "publisher",
            "enabling_one_provider_makes_it_the_single_active_publisher",
            enabled_direct["publisher_enabled"] is True
            and (connectors.active_publisher(connection, "linkedin") or {}).get("connector_id")
            == direct_id
            and "connector.publisher.enabled" in _audit_actions(connection),
            f"enabled={enabled_direct['publisher_enabled']}",
        )

        api_conflict = _raised_code(
            lambda: connectors.enable_publisher(connection, scheduler_id, actor="owner"),
            "channel_conflict",
        )
        registration_conflict = _raised_code(
            lambda: connectors.register_connector(
                connection,
                channel="linkedin",
                account_identity="Buffer queue",
                provider="buffer",
                permission_scopes=[],
                publisher_enabled=True,
                actor="owner",
            ),
            "channel_conflict",
        )
        enabled_count = int(
            connection.execute(
                "SELECT COUNT(*) FROM channel_connectors WHERE channel = 'linkedin'"
                " AND publisher_enabled = 1"
            ).fetchone()[0]
        )
        index_conflict = _raises(
            lambda: connection.execute(
                "UPDATE channel_connectors SET publisher_enabled = 1 WHERE connector_id = ?",
                (scheduler_id,),
            ),
            sqlite3.IntegrityError,
        )
        checks.check(
            "publisher",
            "a_second_active_publisher_is_rejected_by_the_api_and_the_database",
            api_conflict and registration_conflict and enabled_count == 1 and index_conflict,
            f"api={api_conflict} register={registration_conflict} "
            f"enabled={enabled_count} index={index_conflict}",
        )

        switched = connectors.switch_publisher(
            connection,
            "linkedin",
            scheduler_id,
            actor="owner",
            reason="move to scheduler",
            now=DEFAULT_NOW,
        )
        switched_back_refused = _raised_code(
            lambda: connectors.switch_publisher(
                connection, "linkedin", direct_id, actor="   ", reason="no actor"
            ),
            "missing_actor",
        )
        checks.check(
            "publisher",
            "switching_the_publisher_disables_one_and_enables_the_other_in_an_audited_call",
            (switched["previous"] or {}).get("connector_id") == direct_id
            and switched["active"]["connector_id"] == scheduler_id
            and switched["active"]["publisher_enabled"] is True
            and connectors.get_connector(connection, direct_id)["publisher_enabled"] is False
            and (connectors.active_publisher(connection, "linkedin") or {}).get("connector_id")
            == scheduler_id
            and switched_back_refused
            and "connector.publisher.switched" in _audit_actions(connection),
            f"previous={(switched['previous'] or {}).get('connector_id')} "
            f"active={switched['active']['connector_id']}",
        )

        disabled = connectors.disable_publisher(
            connection, scheduler_id, actor="owner", reason="pause", now=DEFAULT_NOW
        )
        no_active_publisher = connectors.active_publisher(connection, "linkedin") is None
        no_publisher_gate = connectors.dispatch_gate(connection, "linkedin", now=DEFAULT_NOW)
        re_enabled = connectors.enable_publisher(
            connection, direct_id, actor="owner", reason="resume", now=DEFAULT_NOW
        )
        checks.check(
            "publisher",
            "disabling_the_publisher_leaves_no_active_publisher_and_the_gate_refuses_dispatch",
            disabled["publisher_enabled"] is False
            and no_active_publisher
            and no_publisher_gate["applies"] is True
            and no_publisher_gate["allowed"] is False
            and no_publisher_gate["outcome"] == "unavailable"
            and "no active publisher" in no_publisher_gate["why"]
            and re_enabled["publisher_enabled"] is True,
            f"gate={no_publisher_gate['outcome']} why={no_publisher_gate['why'][:80]}",
        )

        # ------------------------------------------------------------------
        # 3. The connector contract (§18.2), mock adapters only
        # ------------------------------------------------------------------
        checks.start("contract")
        contract_methods = (
            "health_check",
            "probe",
            "connect",
            "authorise",
            "refresh_credentials",
            "get_capabilities",
            "prepare_payload",
            "validate_payload",
            "publish_or_dispatch",
            "get_remote_status",
            "get_metrics",
            "revoke",
            "disconnect",
            "estimate_cost",
            "record_cost",
        )
        contract_ok = True
        for name in connectors.CONNECTOR_CHANNELS:
            adapter = connectors.ChannelMockAdapter(name)
            spec = connectors.PROVIDER_CATALOG[name]
            capabilities = adapter.get_capabilities()
            contract_ok = contract_ok and (
                all(callable(getattr(adapter, method, None)) for method in contract_methods)
                and adapter.health_check().get("ok") is True
                and adapter.connect().get("ok") is True
                and capabilities["channel"] == name
                and capabilities["provider"] == spec["provider"]
                and capabilities["api_version"] == spec["api_version"]
                and capabilities["docs_url"] == spec["docs_url"]
                and capabilities["required_scopes"] == list(spec["required_scopes"])
                and capabilities["text_limit"] == spec["text_limit"]
                and capabilities["requires_media"] == spec["requires_media"]
                and capabilities["cost_model"] == spec["cost_model"]
                and capabilities["mock"] is True
                and capabilities["live_verified"] is False
                and capabilities["supports_metrics"] is False
            )
        checks.check(
            "contract",
            "mock_connectors_implement_every_contract_method",
            contract_ok,
            f"methods={len(contract_methods)} channels={len(connectors.CONNECTOR_CHANNELS)}",
        )

        instagram = connectors.ChannelMockAdapter("instagram")
        prepared = instagram.prepare_payload({"title": "T", "text": "hello", "media": []})
        instagram_without_media = instagram.validate_payload(prepared)
        instagram_with_media = instagram.validate_payload(
            {**prepared, "media": [{"asset_id": "asset-1"}]}
        )
        threads = connectors.ChannelMockAdapter("threads")
        x = connectors.ChannelMockAdapter("x")
        youtube = connectors.ChannelMockAdapter("youtube")
        checks.check(
            "contract",
            "prepare_and_validate_payload_follow_the_channel_limits",
            prepared["channel"] == "instagram"
            and prepared["text"] == "hello"
            and prepared["media"] == []
            and "idempotency_key" in prepared
            and instagram_without_media["valid"] is False
            and any("media" in error for error in instagram_without_media["errors"])
            and instagram_with_media["valid"] is True
            and threads.validate_payload({"text": "t" * 500})["valid"] is True
            and threads.validate_payload({"text": "t" * 501})["valid"] is False
            and threads.validate_payload({"text": "t" * 501})["limit"] == 500
            and x.validate_payload({"text": "x" * 280})["valid"] is True
            and x.validate_payload({"text": "x" * 281})["valid"] is False
            and youtube.validate_payload({"title": "y" * 101})["valid"] is False
            and youtube.validate_payload(
                {"title": "ok", "media": [{"asset_id": "video-1"}]}
            )["valid"]
            is True,
            f"instagram={instagram_without_media['valid']} "
            f"threads500={threads.validate_payload({'text': 't' * 500})['valid']}",
        )

        unsupported_ok = True
        for name in connectors.CONNECTOR_CHANNELS:
            adapter = connectors.ChannelMockAdapter(name)
            refresh = adapter.refresh_credentials()
            metrics = adapter.get_metrics()
            unsupported_ok = unsupported_ok and (
                refresh.get("ok") is False
                and refresh.get("status") == "unsupported"
                and bool(str(refresh.get("reason") or ""))
                and metrics.get("ok") is False
                and metrics.get("status") == "unsupported"
                and bool(str(metrics.get("reason") or ""))
            )
        metered = x.estimate_cost({"text": "a post"})
        paid_blocked = _raised_code(
            lambda: x.record_cost({"amount_inr": 5.0}), "paid_capability_blocked"
        )
        zero_cost = x.record_cost({})
        free = connectors.ChannelMockAdapter("threads").estimate_cost({})
        revoked = connectors.ChannelMockAdapter("x").revoke()
        disconnected = connectors.ChannelMockAdapter("x").disconnect()
        publish_adapter = connectors.ChannelMockAdapter("x")
        post_payload = publish_adapter.prepare_payload({"title": "T", "text": "A post body"})
        first_post = publish_adapter.publish_or_dispatch(post_payload, idempotency_key="eval-key-1")
        remote = publish_adapter.get_remote_status(idempotency_key="eval-key-1")
        second_post = publish_adapter.publish_or_dispatch(post_payload, idempotency_key="eval-key-1")
        checks.check(
            "contract",
            "unsupported_capabilities_return_an_explicit_unsupported_status_never_a_fake_success",
            unsupported_ok
            and metered["cost_model"] == "metered"
            and metered["amount"] is None
            and paid_blocked
            and zero_cost["recorded"] is False
            and zero_cost["amount_inr"] == 0.0
            and free["amount"] == 0.0
            and revoked.get("revoked") is True
            and disconnected.get("revoked") is True
            and first_post["outcome"] == "accepted"
            and bool(first_post["external_id"])
            and remote["found"] is True
            and remote["external_id"] == first_post["external_id"]
            and second_post["external_id"] == first_post["external_id"],
            f"metered={metered['amount']} paid={paid_blocked} remote={remote.get('found')}",
        )

        lost = connectors.ChannelMockAdapter("x", outcome="timeout_lost")
        lost_result = lost.publish_or_dispatch(post_payload, idempotency_key="lost-key-1")
        lost_check = lost.check(idempotency_key="lost-key-1")
        after_accept = connectors.ChannelMockAdapter("x", outcome="timeout_after_accept")
        after_accept_result = after_accept.publish_or_dispatch(
            post_payload, idempotency_key="after-key-1"
        )
        after_accept_check = after_accept.check(idempotency_key="after-key-1")
        rejected_adapter = connectors.ChannelMockAdapter("x", outcome="rejected")
        rejected_result = rejected_adapter.publish_or_dispatch(post_payload)
        no_id_adapter = connectors.ChannelMockAdapter("x", outcome="rejected_no_id")
        no_id_result = no_id_adapter.publish_or_dispatch(post_payload)
        broken_lookup = connectors.ChannelMockAdapter("x", check_error="lookup unavailable")
        broken_check = broken_lookup.check(idempotency_key="any-key")
        checks.check(
            "contract",
            "publish_outcomes_and_status_lookup_drive_reconciliation",
            lost_result["outcome"] == "timeout"
            and lost_check["found"] is False
            and after_accept_result["outcome"] == "timeout"
            and after_accept_check["found"] is True
            and bool(after_accept_check["external_id"])
            and rejected_result["outcome"] == "rejected"
            and no_id_result["outcome"] == "accepted"
            and no_id_result["external_id"] == ""
            and broken_check.get("error") == "lookup unavailable",
            f"lost={lost_result['outcome']} after={after_accept_result['outcome']} "
            f"rejected={rejected_result['outcome']} no_id={no_id_result['outcome']!r}",
        )

        # ------------------------------------------------------------------
        # 4. Dispatch through the connector layer: accepted and reconciled
        # ------------------------------------------------------------------
        checks.start("outcomes")
        _account(connection, "facebook", "facebook_token")
        fb_adapter = connectors.get_adapter("facebook")
        fb_adapter.outcome = "accepted"

        published_record = _plan(connection, "facebook")
        published_result = publishing.dispatch_publication(
            connection, published_record["publication_id"], actor="owner", now=DEFAULT_NOW
        )
        published_after = publishing.get_publication(connection, published_record["publication_id"])
        again_result = publishing.dispatch_publication(
            connection, published_record["publication_id"], actor="owner", now=DEFAULT_NOW
        )
        checks.check(
            "outcomes",
            "accepted_publish_through_the_connector_is_recorded_with_external_id_and_url",
            published_record["state"] == "ready"
            and published_record["validation_status"] == "valid"
            and published_result["outcome"] == "published"
            and published_result["sent"] is True
            and published_after["state"] == "published"
            and bool(published_after["external_id"])
            and published_after["verified"] is True
            and published_after["url"].startswith("https://mock.example.test/")
            and published_after["attempts"] == 1
            and any(
                payload.get("idempotency_key") == published_record["idempotency_key"]
                for payload in fb_adapter.sent
            )
            and "publishing.publication.published" in _audit_actions(connection)
            and again_result["outcome"] == "already_published"
            and again_result["sent"] is False,
            f"outcome={published_result['outcome']} state={published_after['state']} "
            f"again={again_result['outcome']}",
        )

        fb_adapter.outcome = "timeout_after_accept"
        timed_record = _plan(connection, "facebook")
        timed_result = publishing.dispatch_publication(
            connection, timed_record["publication_id"], actor="owner", now=DEFAULT_NOW
        )
        timed_after = publishing.get_publication(connection, timed_record["publication_id"])
        timed_sends = sum(
            1
            for payload in fb_adapter.sent
            if payload.get("idempotency_key") == timed_record["idempotency_key"]
        )
        checks.check(
            "outcomes",
            "a_timed_out_send_is_reconciled_by_the_status_lookup_without_a_second_send",
            timed_result["outcome"] == "reconciled"
            and timed_result["sent"] is True
            and timed_after["state"] == "published"
            and timed_after["verified"] is True
            and bool(timed_after["external_id"])
            and "status lookup found" in timed_after["verify_detail"]
            and timed_sends == 1,
            f"outcome={timed_result['outcome']} sends={timed_sends} "
            f"state={timed_after['state']}",
        )

        fb_adapter.outcome = "timeout_lost"
        lost_record = _plan(connection, "facebook")
        lost_dispatch = publishing.dispatch_publication(
            connection, lost_record["publication_id"], actor="owner", now=DEFAULT_NOW
        )
        lost_after = publishing.get_publication(connection, lost_record["publication_id"])
        lost_sends = sum(
            1
            for payload in fb_adapter.sent
            if payload.get("idempotency_key") == lost_record["idempotency_key"]
        )
        checks.check(
            "outcomes",
            "a_lost_timeout_is_recorded_failed_without_a_retry",
            lost_dispatch["outcome"] == "timeout_unresolved"
            and lost_dispatch["sent"] is True
            and lost_after["state"] == "failed"
            and lost_after["recovery"] == publishing.RECOVERY_TIMEOUT
            and "no retry was attempted" in lost_after["error"]
            and lost_sends == 1,
            f"outcome={lost_dispatch['outcome']} sends={lost_sends} state={lost_after['state']}",
        )

        fb_adapter.outcome = "rejected"
        rejected_record = _plan(connection, "facebook")
        rejected_dispatch = publishing.dispatch_publication(
            connection, rejected_record["publication_id"], actor="owner", now=DEFAULT_NOW
        )
        rejected_after = publishing.get_publication(connection, rejected_record["publication_id"])
        rejected_sends = sum(
            1
            for payload in fb_adapter.sent
            if payload.get("idempotency_key") == rejected_record["idempotency_key"]
        )
        checks.check(
            "outcomes",
            "a_rejected_publish_is_failed_with_the_platform_reason_and_no_retry_attempt",
            rejected_dispatch["outcome"] == "failed"
            and rejected_dispatch["sent"] is True
            and rejected_after["state"] == "failed"
            and "rejected" in rejected_after["error"]
            and rejected_after["recovery"] == publishing.RECOVERY_REJECTED
            and rejected_sends == 1,
            f"outcome={rejected_dispatch['outcome']} sends={rejected_sends}",
        )
        fb_adapter.outcome = "accepted"

        # ------------------------------------------------------------------
        # 5. Provider rate limits (HTTP 429, FR-058)
        # ------------------------------------------------------------------
        checks.start("rate_limit")
        now1 = "2026-12-18T06:00:00+00:00"
        now2 = "2026-12-18T06:01:00+00:00"
        now3 = "2026-12-18T06:02:01+00:00"
        now4 = "2026-12-18T07:00:00+00:00"
        fb_adapter.outcome = "rate_limited"
        fb_adapter.retry_after = 120
        limited_record = _plan(connection, "facebook")
        limited_result = publishing.dispatch_publication(
            connection, limited_record["publication_id"], actor="owner", now=now1
        )
        limited_after = publishing.get_publication(connection, limited_record["publication_id"])
        limited_connector = connectors.get_connector(connection, fb_id)
        checks.check(
            "rate_limit",
            "a_429_response_holds_the_connector_and_parks_the_publication_until_retry_after",
            limited_result["outcome"] == "rate_limited"
            and limited_result["sent"] is True
            and limited_result["retry_after_seconds"] == 120
            and limited_result["retry_after_until"] == "2026-12-18T06:02:00+00:00"
            and limited_after["state"] == "ready"
            and "rate-limited" in limited_after["error"]
            and limited_after["recovery"] == publishing.RECOVERY_RATE_LIMITED
            and limited_connector["rate_limited_until"] == "2026-12-18T06:02:00+00:00"
            and {"connector.rate_limited", "publishing.publication.rate_limited"}
            <= _audit_actions(connection),
            f"until={limited_result['retry_after_until']} state={limited_after['state']}",
        )

        held_gate = connectors.dispatch_gate(connection, "facebook", now=now2)
        held_record = _plan(connection, "facebook")
        sends_before = len(fb_adapter.sent)
        held_result = publishing.dispatch_publication(
            connection, held_record["publication_id"], actor="owner", now=now2
        )
        held_after = publishing.get_publication(connection, held_record["publication_id"])
        checks.check(
            "rate_limit",
            "the_dispatch_gate_refuses_any_resend_before_the_retry_after_time",
            held_gate["applies"] is True
            and held_gate["allowed"] is False
            and held_gate["outcome"] == "rate_limited"
            and held_gate["retry_after_until"] == "2026-12-18T06:02:00+00:00"
            and held_result["outcome"] == "rate_limited"
            and held_result["sent"] is False
            and held_result["retry_after_until"] == "2026-12-18T06:02:00+00:00"
            and len(fb_adapter.sent) == sends_before
            and held_after["state"] == "ready"
            and held_after["attempts"] == 0
            and bool(held_after["error"]),
            f"gate={held_gate['outcome']} outcome={held_result['outcome']} "
            f"sends={len(fb_adapter.sent) - sends_before}",
        )

        fb_adapter.outcome = "accepted"
        reopened_gate = connectors.dispatch_gate(connection, "facebook", now=now3)
        cleared = connectors.clear_rate_limit(connection, fb_id, actor="owner", now=now3)
        resumed = publishing.dispatch_publication(
            connection, held_record["publication_id"], actor="owner", now=now3
        )
        resumed_after = publishing.get_publication(connection, held_record["publication_id"])
        checks.check(
            "rate_limit",
            "after_retry_after_the_gate_reopens_and_the_held_publication_publishes",
            reopened_gate["allowed"] is True
            and cleared["rate_limited_until"] == ""
            and "connector.rate_limit_cleared" in _audit_actions(connection)
            and resumed["outcome"] == "published"
            and resumed["sent"] is True
            and resumed_after["state"] == "published",
            f"gate={reopened_gate['allowed']} outcome={resumed['outcome']}",
        )

        fb_adapter.outcome = "rate_limited"
        fb_adapter.retry_after = 300
        scheduled_record = _plan_scheduled(connection, "facebook", "2026-12-18T07:00:00")
        scheduled_result = publishing.dispatch_publication(
            connection, scheduled_record["publication_id"], actor="owner", now=now4
        )
        scheduled_after = publishing.get_publication(
            connection, scheduled_record["publication_id"]
        )
        early_due = {
            record["publication_id"]
            for record in publishing.due_publications(
                connection, now="2026-12-18T07:02:00+00:00"
            )
        }
        late_due = {
            record["publication_id"]
            for record in publishing.due_publications(
                connection, now="2026-12-18T07:05:01+00:00"
            )
        }
        checks.check(
            "rate_limit",
            "a_scheduled_publication_is_moved_to_the_connector_retry_after_time_not_before",
            scheduled_record["state"] == "scheduled"
            and scheduled_record["schedule_at"] == "2026-12-18T07:00:00+00:00"
            and scheduled_result["outcome"] == "rate_limited"
            and scheduled_result["retry_after_until"] == "2026-12-18T07:05:00+00:00"
            and scheduled_after["state"] == "scheduled"
            and scheduled_after["schedule_at"] == "2026-12-18T07:05:00+00:00"
            and scheduled_record["publication_id"] not in early_due
            and scheduled_record["publication_id"] in late_due,
            f"until={scheduled_result['retry_after_until']} "
            f"schedule={scheduled_after['schedule_at']}",
        )
        connectors.clear_rate_limit(connection, fb_id, actor="owner", now="2026-12-18T07:05:01+00:00")
        fb_adapter.outcome = "accepted"
        fb_adapter.retry_after = 60

        # ------------------------------------------------------------------
        # 6. Token revocation (HTTP 401) and reconnection (FR-058)
        # ------------------------------------------------------------------
        checks.start("revocation")
        now5 = "2026-12-18T08:00:00+00:00"
        _seed_secret(connection, "threads_token")
        _account(connection, "threads", "threads_token")
        threads_connector = connectors.register_connector(
            connection,
            channel="threads",
            account_identity="Mohith on Threads",
            credential_ref="threads_token",
            permission_scopes=["threads_basic", "threads_content_publish"],
            publisher_enabled=True,
            actor="owner",
            now=now5,
        )["connector"]
        threads_id = threads_connector["connector_id"]
        threads_adapter = connectors.get_adapter("threads")
        threads_adapter.outcome = "token_revoked"

        revoked_record = _plan(connection, "threads")
        revoked_result = publishing.dispatch_publication(
            connection, revoked_record["publication_id"], actor="owner", now=now5
        )
        revoked_after = publishing.get_publication(
            connection, revoked_record["publication_id"]
        )
        revoked_connector = connectors.get_connector(connection, threads_id)
        threads_history = connectors.health_history(connection, threads_id)
        checks.check(
            "revocation",
            "a_401_response_revokes_the_active_connector_and_fails_the_publication",
            revoked_result["outcome"] == "failed"
            and revoked_result["sent"] is True
            and revoked_result.get("token_revoked") is True
            and revoked_after["state"] == "failed"
            and "401" in revoked_after["error"]
            and revoked_after["recovery"] == publishing.RECOVERY_TOKEN_REVOKED
            and revoked_connector["revoked_at"] == now5
            and revoked_connector["connected_status"] == "disabled"
            and revoked_connector["publisher_enabled"] is True
            and threads_history[0]["status"] == "disabled"
            and {"connector.revoked", "publishing.publication.token_revoked"}
            <= _audit_actions(connection),
            f"outcome={revoked_result['outcome']} revoked_at={revoked_connector['revoked_at']}",
        )

        revoked_gate = connectors.dispatch_gate(connection, "threads", now="2026-12-18T08:01:00+00:00")
        blocked_record = _plan(connection, "threads")
        sends_before = len(threads_adapter.sent)
        blocked_result = publishing.dispatch_publication(
            connection, blocked_record["publication_id"], actor="owner", now="2026-12-18T08:01:00+00:00"
        )
        blocked_after = publishing.get_publication(connection, blocked_record["publication_id"])
        blocked_sends = len(threads_adapter.sent)
        _seed_secret(connection, "threads_token_rotated")
        reconnected = connectors.reconnect_connector(
            connection,
            threads_id,
            credential_ref="threads_token_rotated",
            actor="owner",
            now="2026-12-18T08:02:00+00:00",
        )
        reconnected_gate = connectors.dispatch_gate(
            connection, "threads", now="2026-12-18T08:02:00+00:00"
        )
        threads_adapter.outcome = "accepted"
        resumed_threads = publishing.dispatch_publication(
            connection, blocked_record["publication_id"], actor="owner", now="2026-12-18T08:02:00+00:00"
        )
        resumed_threads_after = publishing.get_publication(
            connection, blocked_record["publication_id"]
        )
        checks.check(
            "revocation",
            "the_dispatch_gate_refuses_a_revoked_connector_until_it_is_reconnected",
            revoked_gate["applies"] is True
            and revoked_gate["allowed"] is False
            and revoked_gate["outcome"] == "unavailable"
            and "revoked" in revoked_gate["why"]
            and blocked_result["outcome"] == "unavailable"
            and blocked_result["sent"] is False
            and blocked_result.get("manual_fallback") is True
            and blocked_after["state"] == "ready"
            and blocked_sends == sends_before
            and reconnected["connector"]["revoked_at"] == ""
            and reconnected["health"]["status"] == "connected"
            and "connector.reconnected" in _audit_actions(connection)
            and reconnected_gate["allowed"] is True
            and resumed_threads["outcome"] == "published"
            and resumed_threads_after["state"] == "published",
            f"gate={revoked_gate['outcome']} blocked={blocked_result['outcome']} "
            f"resumed={resumed_threads['outcome']}",
        )

        no_approval = _raised_code(
            lambda: connectors.record_live_verification(
                connection, threads_id, approval_ref="   "
            ),
            "approval_required",
        )
        live_verified = connectors.record_live_verification(
            connection,
            threads_id,
            approval_ref="OWNER-LIVE-TEST-1",
            actor="owner",
            detail="owner-authorised single test post",
            now="2026-12-18T08:03:00+00:00",
        )
        missing_actor_revoke = _raised_code(
            lambda: connectors.revoke_connector(connection, threads_id, actor="   "),
            "missing_actor",
        )
        live_matrix = connectors.connector_matrix(connection, now="2026-12-18T08:03:00+00:00")
        checks.check(
            "revocation",
            "a_live_verification_requires_an_owner_approval_reference",
            no_approval
            and live_verified["live_verified"] is True
            and live_verified["live_verification_ref"] == "OWNER-LIVE-TEST-1"
            and live_verified["detail"]["live_verification"]["approval_ref"] == "OWNER-LIVE-TEST-1"
            and "connector.live_verified" in _audit_actions(connection)
            and threads_id in live_matrix["live_verified"]
            and missing_actor_revoke,
            f"approval={no_approval} ref={live_verified['live_verification_ref']} "
            f"matrix={live_matrix['live_verified']}",
        )

        # ------------------------------------------------------------------
        # 7. Preservation of the legacy Studio layer and the 18.x adapters
        # ------------------------------------------------------------------
        checks.start("preserve")
        publishing.reset_adapters()
        real_channels = (
            "youtube",
            "linkedin",
            "instagram",
            "facebook",
            "x",
            "threads",
            "website",
        )
        same_channels = (
            publishing.get_adapter("mock") is not None
            and all(publishing.get_adapter(name) is None for name in real_channels)
            and all(
                publishing.PLATFORM_CATALOG[name]["adapter_implemented"] is False
                for name in real_channels
            )
            and publishing.PLATFORMS
            == (
                "youtube",
                "linkedin",
                "instagram",
                "facebook",
                "x",
                "threads",
                "website",
                "mock",
            )
            and isinstance(connectors.get_adapter("instagram"), connectors.ChannelMockAdapter)
            and connectors.get_adapter("instagram").channel == "instagram"
        )
        checks.check(
            "preserve",
            "studio_defaults_are_unchanged_no_real_platform_adapter_is_installed_by_default",
            same_channels,
            f"real_adapters="
            f"{[name for name in real_channels if publishing.get_adapter(name) is not None]}",
        )

        from lexbrief.distribute import instagram as instagram_dist
        from lexbrief.distribute import youtube as youtube_dist

        legacy_ok = (
            instagram_dist.PLATFORM == "instagram"
            and instagram_dist.PROVIDER_ID == "instagram-graph"
            and instagram_dist.API_VERSION == "v27.0"
            and instagram_dist.CAPTION_LIMIT == 2200
            and all(
                callable(getattr(instagram_dist, name, None))
                for name in ("publish", "verify_publish", "probe", "quota", "caption_plan", "image_plan")
            )
            and youtube_dist.PLATFORM == "youtube"
            and youtube_dist.PROVIDER_ID == "youtube-upload"
            and youtube_dist.TITLE_LIMIT == 100
            and tuple(youtube_dist.SCOPES)
            == ("https://www.googleapis.com/auth/youtube.upload",)
            and "youtube/v3/videos" in youtube_dist.UPLOAD_URL
            and all(
                callable(getattr(youtube_dist, name, None))
                for name in ("metadata", "plan", "refresh_access_token", "current_access_token", "authorize")
            )
            and connectors.PROVIDER_CATALOG["instagram"]["provider"] == instagram_dist.PROVIDER_ID
            and connectors.PROVIDER_CATALOG["instagram"]["api_version"] == instagram_dist.API_VERSION
            and tuple(connectors.PROVIDER_CATALOG["instagram"]["required_scopes"])
            == ("instagram_basic", "instagram_content_publish")
            and connectors.PROVIDER_CATALOG["youtube"]["provider"] == youtube_dist.PROVIDER_ID
            and connectors.PROVIDER_CATALOG["youtube"]["api_version"] == "v3"
            and tuple(connectors.PROVIDER_CATALOG["youtube"]["required_scopes"])
            == tuple(youtube_dist.SCOPES)
        )
        checks.check(
            "preserve",
            "existing_instagram_and_youtube_adapters_are_preserved_and_connected_to_the_catalog",
            legacy_ok,
            f"instagram={instagram_dist.API_VERSION} youtube_scopes={list(youtube_dist.SCOPES)}",
        )

        _seed_secret(connection, "ig_token")
        _seed_secret(connection, "yt_token")
        _account(connection, "instagram", "ig_token")
        _account(connection, "youtube", "yt_token")
        instagram_capability = publishing.evaluate_capability(connection, "instagram", probe=True)
        youtube_capability = publishing.evaluate_capability(connection, "youtube", probe=True)
        checks.check(
            "preserve",
            "the_legacy_studio_capability_evaluation_still_reports_real_platforms_unavailable",
            instagram_capability["status"] == "publishing_unavailable"
            and instagram_capability["adapter_implemented"] is False
            and youtube_capability["status"] == "publishing_unavailable"
            and youtube_capability["adapter_implemented"] is False,
            f"instagram={instagram_capability['status']} youtube={youtube_capability['status']}",
        )

        source = inspect.getsource(connectors)
        offline_ok = (
            not any(
                token in source
                for token in ("urllib", "requests", "socket", "http.client", "httpx", "urlopen")
            )
            and "nothing here contacts a platform" in connectors.CATALOG_NOTE
            and all(
                connectors.get_adapter(name).get_capabilities()["mock"] is True
                and connectors.get_adapter(name).get_capabilities()["live_verified"] is False
                for name in connectors.CONNECTOR_CHANNELS
            )
        )
        checks.check(
            "preserve",
            "connector_layer_makes_no_network_or_scraping_call",
            offline_ok,
            "no networking tokens in lexbrief/connectors.py",
        )

        # ------------------------------------------------------------------
        # Metrics, scenarios and evidence
        # ------------------------------------------------------------------
        totals: dict[str, list[int]] = {name: [0, 0] for name in THRESHOLDS}
        for entry in checks.entries:
            bucket = totals[_CATEGORY_METRIC[entry["category"]]]
            bucket[1] += 1
            if entry["passed"]:
                bucket[0] += 1
        metrics = {
            name: round(passed / total, 4) if total else 0.0
            for name, (passed, total) in totals.items()
        }
        failed_metrics = sorted(
            name for name, value in metrics.items() if value < THRESHOLDS[name]
        )
        failed_checks = [entry["check"] for entry in checks.entries if not entry["passed"]]
        scenarios = [
            {
                "id": scenario_id,
                "checks": sum(1 for e in checks.entries if e["scenario"] == scenario_id),
                "passed": not checks.scenario_failures.get(scenario_id),
                "failed_checks": sorted(checks.scenario_failures.get(scenario_id) or []),
            }
            for scenario_id in checks.scenario_order
        ]
        passed = not failed_metrics and not failed_checks and all(
            scenario["passed"] for scenario in scenarios
        )

        def _count(table: str) -> int:
            return int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])

        db_check = str(connection.execute("PRAGMA quick_check").fetchone()[0])
        result: dict[str, Any] = {
            "generated_at": DEFAULT_NOW,
            "evaluation": "distribution_connectors",
            "passed": passed,
            "failed_metrics": failed_metrics,
            "failed_checks": failed_checks,
            "metrics": metrics,
            "thresholds": THRESHOLDS,
            "checks": {entry["check"]: entry["passed"] for entry in checks.entries},
            "check_details": [
                {k: entry[k] for k in ("check", "scenario", "passed", "detail")}
                for entry in checks.entries
                if not entry["passed"]
            ],
            "scenarios": scenarios,
            "corpus": {
                "channel_connectors": _count("channel_connectors"),
                "connector_health_checks": _count("connector_health_checks"),
                "social_accounts": _count("social_accounts"),
                "publication_records": _count("publication_records"),
                "audit_logs": _count("audit_logs"),
            },
            "model_calls": 0,
            "network_calls": 0,
            "db_quick_check": db_check,
        }
        if write_evidence is not None:
            path = Path(write_evidence)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        return result
    finally:
        publishing.reset_adapters()
        connectors.reset_adapters()


def run_evaluation(*, write_evidence: str | Path | None = None) -> dict[str, Any]:
    """Run the deterministic distribution-connector evaluation and return the evidence dict."""
    connection = _new_connection()
    try:
        return _run(connection, write_evidence)
    finally:
        connection.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic distribution-connector evaluation (R8)"
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="write the evidence JSON to this path")
    args = parser.parse_args(argv)
    result = run_evaluation(write_evidence=args.out)
    if args.json:
        print(json.dumps(result, sort_keys=True, ensure_ascii=False))
    else:
        print("[r8-eval] Distribution connectors: capability matrix, single publisher, contract,")
        print("           outcomes, rate limits, token revocation and preservation")
        for name, value in sorted(result["metrics"].items()):
            floor = result["thresholds"].get(name, 0.0)
            mark = "ok" if value >= floor else "FAIL"
            print(f"  {name:34s} {value:8.4f} (floor {floor}) {mark}")
        for scenario in result["scenarios"]:
            mark = "ok" if scenario["passed"] else "FAIL"
            print(f"  scenario {scenario['id']:12s} {scenario['checks']:3d} checks {mark}")
        if result["failed_checks"]:
            print("  failed checks: " + ", ".join(result["failed_checks"]))
        print(f"  passed={result['passed']} failed_metrics={result['failed_metrics']}")
    return 0 if result["passed"] else 1


def scheduled_provider_ok(connector: dict[str, Any]) -> bool:
    """True when a scheduler connector records no platform OAuth scope and its own version."""
    return (
        connector["provider"] == "buffer"
        and connector["api_version"] == "third-party-scheduler"
        and connector["permission_scopes"] == []
    )


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())