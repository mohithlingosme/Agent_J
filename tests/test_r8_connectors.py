"""R8 distribution connectors (§11.1, §11.2, §18.1, §18.2; FR-051, FR-053–FR-058).

Everything here runs offline against in-memory databases: the connector layer makes no
network call and the mock adapter is the only adapter. The Studio dispatch integration
at the end proves the connector gate, rate-limit hold and token revocation reach the
publication records without a second send.
"""

from __future__ import annotations

import itertools
import sqlite3

import pytest

from lexbrief import connectors
from lexbrief.content.items import ContentStore
from lexbrief.connectors import ChannelMockAdapter, ConnectorError
from lexbrief.storage.migrations import deterministic_id
from lexbrief.storage.repo import connect
from lexbrief.studio import approval, campaigns, publishing

NOW = "2026-12-18T06:00:00+00:00"
NOW_PLUS_1 = "2026-12-18T06:01:00+00:00"
NOW_PLUS_2 = "2026-12-18T06:02:01+00:00"

HEADLINE = "Supreme Court hearing on environmental penalties"
LEAD = "The court examined how much industry owes when it crosses pollution limits."
BODY = "The written order is expected within two weeks and every regulated plant will read it."
DISCLOSURE = "AI-assisted drafting; reviewed and approved by the editor before publishing."

_AWAITING_CHAIN = (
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

_ITEM_SEQ = itertools.count(1)


@pytest.fixture(autouse=True)
def _isolated_adapter_registries():
    connectors.reset_adapters()
    publishing.reset_adapters()
    yield
    connectors.reset_adapters()
    publishing.reset_adapters()


def _seed_secret(conn: sqlite3.Connection, name: str, *, status: str = "active") -> None:
    conn.execute(
        "INSERT INTO secret_refs (ref_id, name, storage, status, created_at, updated_at)"
        " VALUES (?, ?, 'dpapi_file', ?, ?, ?)",
        (deterministic_id("sec", name), name, status, NOW, NOW),
    )


def _register(conn: sqlite3.Connection, channel: str, **kwargs):
    params = {
        "channel": channel,
        "account_identity": f"{channel} account",
        "actor": "owner",
        "now": NOW,
    }
    params.update(kwargs)
    return connectors.register_connector(conn, **params)


def _scopes(channel: str) -> list[str]:
    return list(connectors.PROVIDER_CATALOG[channel]["required_scopes"])


def _audit_actions(conn: sqlite3.Connection) -> set[str]:
    return {str(row[0]) for row in conn.execute("SELECT action FROM audit_logs")}


def _approved_campaign(
    conn: sqlite3.Connection, *, targets: tuple[str, ...] = ("facebook",)
) -> tuple[str, str]:
    store = ContentStore(conn)
    seq = next(_ITEM_SEQ)
    brief = store.create(
        kind="brief", title=HEADLINE, domain="law", item_id=f"itm_r8t{seq:04d}"
    )
    store.add_version(
        brief["item_id"],
        headline=HEADLINE,
        lead=LEAD,
        what_happened=LEAD,
        body=BODY,
        why_it_matters=LEAD,
        key_points_json=["Penalties are assessed per violation cycle."],
        caveats_json=["Implementation dates may be extended"],
        author="agent",
    )
    campaign = campaigns.create_campaign(conn, title=f"Environmental penalties hearing {seq}")
    campaign_id = campaign["campaign_id"]
    for target in _AWAITING_CHAIN:
        campaigns.transition_campaign(conn, campaign_id, target)
    approval.freeze_campaign(
        conn,
        campaign_id,
        content_refs=[{"item_id": brief["item_id"], "version": 1}],
        platform_targets=list(targets),
        disclosures=[DISCLOSURE],
        media_refs=[],
        schedule_at="",
        schedule_tz="",
        actor="owner",
    )
    return campaign_id, str(brief["item_id"])


# -- catalog and matrix ------------------------------------------------------


def test_matrix_lists_the_seven_spec_channels_from_the_catalog() -> None:
    conn = connect(":memory:")
    try:
        assert connectors.CONNECTOR_CHANNELS == (
            "instagram",
            "facebook",
            "linkedin",
            "youtube",
            "x",
            "threads",
            "website",
        )
        matrix = connectors.connector_matrix(conn, now=NOW)
        assert tuple(matrix["channels"]) == connectors.CONNECTOR_CHANNELS
        for name in connectors.CONNECTOR_CHANNELS:
            spec = connectors.PROVIDER_CATALOG[name]
            info = matrix["channels"][name]
            assert info["provider"] == spec["provider"]
            assert info["api_version"] == spec["api_version"]
            assert info["docs_url"].startswith("https://")
            assert info["docs_retrieved_at"] == connectors.DOCS_RETRIEVED_AT
            assert info["required_scopes"] == list(spec["required_scopes"])
            assert info["cost_model"] in connectors.COST_MODELS
            assert info["fallback_mode"] in connectors.FALLBACK_MODES
            assert info["status"] == "not_configured"
            assert info["missing_scopes"] == list(spec["required_scopes"])
            assert info["active_connector_id"] == ""
        assert matrix["counts"]["not_configured"] == 7
        assert matrix["active_publishers"] == {}
        assert matrix["connected"] == []
        assert matrix["any_connected"] is False
        assert matrix["live_verified"] == []
        assert matrix["legend"] == dict(connectors.STATUS_LABELS)
        assert matrix["mock_adapters"] is True
        assert "nothing here contacts a platform" in matrix["catalog_note"]
    finally:
        conn.close()


# -- registration ------------------------------------------------------------


def test_registration_without_a_credential_is_never_connected() -> None:
    conn = connect(":memory:")
    try:
        result = _register(conn, "x")
        assert result["created"] is True
        record = result["connector"]
        assert record["provider"] == "x-api-v2"
        assert record["api_version"] == "v2"
        assert record["credential_ref"] == ""
        assert record["publisher_enabled"] is False
        assert record["live_verified"] is False
        assert record["status"] == "not_configured"
        assert result["health"]["status"] == "not_configured"
        history = connectors.health_history(conn, record["connector_id"])
        assert history and history[0]["status"] == "not_configured"
        assert (
            connectors.evaluate_connector(
                conn, record["connector_id"], probe=False
            )["status"]
            == "not_configured"
        )
        assert {"connector.registered", "connector.health.checked"} <= _audit_actions(conn)
    finally:
        conn.close()


def test_registration_refuses_unknown_providers_unofficial_scopes_and_unknown_secrets() -> None:
    conn = connect(":memory:")
    try:
        with pytest.raises(ConnectorError) as unknown:
            _register(conn, "x", provider="random-provider")
        assert unknown.value.code == "unknown_provider"

        with pytest.raises(ConnectorError) as scope:
            _register(conn, "x", permission_scopes=["email.write"])
        assert scope.value.code == "scope_not_official"

        with pytest.raises(ConnectorError) as scheduler_scope:
            _register(conn, "linkedin", provider="buffer", permission_scopes=["w_member_social"])
        assert scheduler_scope.value.code == "scope_not_official"

        with pytest.raises(ConnectorError) as secret:
            _register(conn, "x", credential_ref="raw-secret-value-123")
        assert secret.value.code == "validation"
        assert "no secret named" in str(secret.value)

        with pytest.raises(ConnectorError) as bad_ref:
            _register(conn, "x", credential_ref="not a secret name!")
        assert bad_ref.value.code == "validation"

        with pytest.raises(ConnectorError) as identity:
            _register(conn, "x", account_identity="   ")
        assert identity.value.code == "validation"
    finally:
        conn.close()


def test_missing_scopes_are_reported_as_permission_missing() -> None:
    conn = connect(":memory:")
    try:
        _seed_secret(conn, "x_token")
        result = _register(conn, "x", credential_ref="x_token", permission_scopes=["tweet.read"])
        record = result["connector"]
        assert record["status"] == "permission_missing"
        assert record["missing_scopes"] == ["tweet.write", "users.read"]
        assert "tweet.write" in record["last_health_detail"]
    finally:
        conn.close()


def test_connected_needs_an_active_secret_full_official_scopes_and_a_working_probe() -> None:
    conn = connect(":memory:")
    try:
        _seed_secret(conn, "facebook_token")
        result = _register(
            conn, "facebook", credential_ref="facebook_token", permission_scopes=_scopes("facebook")
        )
        record = result["connector"]
        assert record["status"] == "connected"
        assert result["health"]["adapter_kind"] == "mock"
        assert result["health"]["adapter_implemented"] is True
        assert record["live_verified"] is False
        assert result["health"]["reasons"]

        # A stored "connected" without a probe is never claimed as connected.
        stored_only = connectors.evaluate_connector(conn, record["connector_id"], probe=False)
        assert stored_only["status"] == "error"

        broken = _register(
            conn,
            "facebook",
            credential_ref="facebook_token",
            permission_scopes=_scopes("facebook"),
            adapter=ChannelMockAdapter("facebook", probe_error="simulated probe failure"),
        )
        assert broken["connector"]["status"] == "error"
        assert "simulated probe failure" in broken["connector"]["last_health_detail"]

        conn.execute("UPDATE secret_refs SET status = 'revoked' WHERE name = 'facebook_token'")
        revoked = connectors.health_check(conn, record["connector_id"], now=NOW)
        assert revoked["status"] == "not_configured"
        assert "revoked" in " ".join(revoked["reasons"])

        conn.execute("UPDATE secret_refs SET status = 'active' WHERE name = 'facebook_token'")
        restored = connectors.health_check(conn, record["connector_id"], now=NOW)
        assert restored["status"] == "connected"

        history = connectors.health_history(conn, record["connector_id"])
        assert len(history) >= 4
        assert [row["check_id"] for row in history] == sorted(
            (row["check_id"] for row in history), reverse=True
        )
        assert {"connected", "error", "not_configured"} <= {row["status"] for row in history}
    finally:
        conn.close()


# -- the single-publisher rule (FR-051) --------------------------------------


def test_single_publisher_rule_is_enforced_on_register_enable_switch_and_database() -> None:
    conn = connect(":memory:")
    try:
        _seed_secret(conn, "linkedin_token")
        direct = _register(
            conn,
            "linkedin",
            credential_ref="linkedin_token",
            permission_scopes=_scopes("linkedin"),
            publisher_enabled=True,
        )["connector"]
        scheduler = _register(conn, "linkedin", provider="buffer")["connector"]
        assert scheduler["provider"] == "buffer"
        assert scheduler["api_version"] == "third-party-scheduler"
        assert scheduler["permission_scopes"] == []
        assert connectors.active_publisher(conn, "linkedin")["connector_id"] == direct["connector_id"]

        with pytest.raises(ConnectorError) as register_conflict:
            _register(conn, "linkedin", provider="buffer", publisher_enabled=True)
        assert register_conflict.value.code == "channel_conflict"

        with pytest.raises(ConnectorError) as enable_conflict:
            connectors.enable_publisher(conn, scheduler["connector_id"], actor="owner", now=NOW)
        assert enable_conflict.value.code == "channel_conflict"

        # The partial unique index refuses a second active publisher even behind the API.
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE channel_connectors SET publisher_enabled = 1 WHERE connector_id = ?",
                (scheduler["connector_id"],),
            )

        switched = connectors.switch_publisher(
            conn, "linkedin", scheduler["connector_id"], actor="owner", now=NOW
        )
        assert switched["previous"]["connector_id"] == direct["connector_id"]
        assert switched["active"]["publisher_enabled"] is True
        assert (
            connectors.get_connector(conn, direct["connector_id"])["publisher_enabled"] is False
        )
        assert connectors.active_publisher(conn, "linkedin")["connector_id"] == scheduler["connector_id"]

        with pytest.raises(ConnectorError) as no_actor:
            connectors.switch_publisher(conn, "linkedin", direct["connector_id"], actor="  ")
        assert no_actor.value.code == "missing_actor"

        with pytest.raises(ConnectorError) as wrong_channel:
            connectors.switch_publisher(
                conn, "facebook", scheduler["connector_id"], actor="owner"
            )
        assert wrong_channel.value.code == "validation"

        connectors.disable_publisher(conn, scheduler["connector_id"], actor="owner", now=NOW)
        assert connectors.active_publisher(conn, "linkedin") is None
        gate = connectors.dispatch_gate(conn, "linkedin", now=NOW)
        assert gate["applies"] is True
        assert gate["allowed"] is False
        assert gate["outcome"] == "unavailable"
        assert "no active publisher" in gate["why"]

        re_enabled = connectors.enable_publisher(
            conn, direct["connector_id"], actor="owner", now=NOW
        )
        assert re_enabled["publisher_enabled"] is True
        assert {
            "connector.publisher.enabled",
            "connector.publisher.disabled",
            "connector.publisher.switched",
        } <= _audit_actions(conn)
    finally:
        conn.close()


def test_dispatch_gate_is_not_applicable_when_a_channel_has_no_connector_rows() -> None:
    conn = connect(":memory:")
    try:
        gate = connectors.dispatch_gate(conn, "instagram", now=NOW)
        assert gate == {
            "applies": False,
            "allowed": True,
            "outcome": "",
            "why": "",
            "connector_id": "",
            "retry_after_until": "",
        }
    finally:
        conn.close()


def test_dispatch_gate_allows_only_a_connected_unlimited_single_publisher() -> None:
    conn = connect(":memory:")
    try:
        _seed_secret(conn, "facebook_token")
        connected = _register(
            conn,
            "facebook",
            credential_ref="facebook_token",
            permission_scopes=_scopes("facebook"),
        )["connector"]
        cid = connected["connector_id"]

        # Registered but not enabled: the channel has rows, so the gate applies and refuses.
        gate = connectors.dispatch_gate(conn, "facebook", now=NOW)
        assert gate["applies"] is True and gate["allowed"] is False

        connectors.enable_publisher(conn, cid, actor="owner", now=NOW)
        allowed = connectors.dispatch_gate(conn, "facebook", now=NOW)
        assert allowed["allowed"] is True
        assert allowed["connector_id"] == cid

        held = connectors.record_rate_limit(conn, cid, 120, detail="429 from mock", now=NOW)
        assert held["rate_limited_until"] == "2026-12-18T06:02:00+00:00"
        during = connectors.dispatch_gate(conn, "facebook", now=NOW_PLUS_1)
        assert during["allowed"] is False
        assert during["outcome"] == "rate_limited"
        assert during["retry_after_until"] == held["rate_limited_until"]

        after = connectors.dispatch_gate(conn, "facebook", now=NOW_PLUS_2)
        assert after["allowed"] is True

        connectors.clear_rate_limit(conn, cid, actor="owner", now=NOW_PLUS_2)
        assert connectors.get_connector(conn, cid)["rate_limited_until"] == ""

        revoked = connectors.revoke_connector(conn, cid, actor="owner", reason="401", now=NOW)
        assert revoked["revoked_at"] == NOW
        blocked = connectors.dispatch_gate(conn, "facebook", now=NOW_PLUS_2)
        assert blocked["allowed"] is False
        assert "revoked" in blocked["why"]

        connectors.reconnect_connector(conn, cid, actor="owner", now=NOW_PLUS_2)
        reopened = connectors.dispatch_gate(conn, "facebook", now=NOW_PLUS_2)
        assert reopened["allowed"] is True
    finally:
        conn.close()


# -- revocation, rate limits, live verification ------------------------------


def test_rate_limit_records_are_validated_and_cleared_with_audit() -> None:
    conn = connect(":memory:")
    try:
        cid = _register(conn, "threads")["connector"]["connector_id"]
        with pytest.raises(ConnectorError) as zero:
            connectors.record_rate_limit(conn, cid, 0, now=NOW)
        assert zero.value.code == "validation"
        with pytest.raises(ConnectorError) as text:
            connectors.record_rate_limit(conn, cid, "soon", now=NOW)
        assert text.value.code == "validation"

        held = connectors.record_rate_limit(conn, cid, 300, detail="slow down", now=NOW)
        assert held["rate_limited_until"] == "2026-12-18T06:05:00+00:00"
        stored = connectors.get_connector(conn, cid)
        assert stored["rate_limited_until"] == held["rate_limited_until"]
        assert stored["rate_limit_detail"] == "slow down"

        cleared = connectors.clear_rate_limit(conn, cid, actor="owner", now=NOW_PLUS_1)
        assert cleared["rate_limited_until"] == ""
        assert {
            "connector.rate_limited",
            "connector.rate_limit_cleared",
        } <= _audit_actions(conn)
    finally:
        conn.close()


def test_revocation_marks_the_connector_disabled_until_it_reconnects() -> None:
    conn = connect(":memory:")
    try:
        _seed_secret(conn, "threads_token")
        registered = _register(
            conn,
            "threads",
            credential_ref="threads_token",
            permission_scopes=_scopes("threads"),
            publisher_enabled=True,
        )["connector"]
        cid = registered["connector_id"]

        with pytest.raises(ConnectorError) as no_actor:
            connectors.revoke_connector(conn, cid, actor="")
        assert no_actor.value.code == "missing_actor"

        revoked = connectors.revoke_connector(
            conn, cid, actor="owner", reason="provider 401", now=NOW
        )
        assert revoked["revoked_at"] == NOW
        assert revoked["status"] == "disabled"
        assert revoked["publisher_enabled"] is True  # enablement is the owner's choice
        assert connectors.health_history(conn, cid)[0]["status"] == "disabled"
        assert "connector.revoked" in _audit_actions(conn)

        with pytest.raises(ConnectorError) as unknown_secret:
            connectors.reconnect_connector(
                conn, cid, credential_ref="threads_token_2", actor="owner"
            )
        assert unknown_secret.value.code == "validation"

        _seed_secret(conn, "threads_token_2")
        resumed = connectors.reconnect_connector(
            conn, cid, credential_ref="threads_token_2", actor="owner", now=NOW_PLUS_1
        )
        assert resumed["connector"]["revoked_at"] == ""
        assert resumed["connector"]["credential_ref"] == "threads_token_2"
        assert resumed["health"]["status"] == "connected"
        assert "connector.reconnected" in _audit_actions(conn)
    finally:
        conn.close()


def test_live_verification_requires_an_owner_approval_reference() -> None:
    conn = connect(":memory:")
    try:
        cid = _register(conn, "website", publisher_enabled=True)["connector"]["connector_id"]

        with pytest.raises(ConnectorError) as no_ref:
            connectors.record_live_verification(conn, cid, approval_ref="  ", actor="owner")
        assert no_ref.value.code == "approval_required"

        verified = connectors.record_live_verification(
            conn, cid, approval_ref="OWNER-LIVE-TEST-1", actor="owner", detail="one post", now=NOW
        )
        assert verified["live_verified"] is True
        assert verified["live_verification_ref"] == "OWNER-LIVE-TEST-1"
        assert verified["detail"]["live_verification"]["approval_ref"] == "OWNER-LIVE-TEST-1"
        matrix = connectors.connector_matrix(conn, now=NOW)
        assert matrix["live_verified"] == [cid]
        assert "connector.live_verified" in _audit_actions(conn)
    finally:
        conn.close()


# -- the mock adapter's §18.2 contract and outcomes --------------------------


def test_mock_adapter_implements_every_contract_method_per_channel() -> None:
    for channel in connectors.CONNECTOR_CHANNELS:
        adapter = ChannelMockAdapter(channel)
        spec = connectors.PROVIDER_CATALOG[channel]
        for method in (
            "health_check",
            "connect",
            "authorise",
            "refresh_credentials",
            "get_capabilities",
            "prepare_payload",
            "validate_payload",
            "publish",
            "publish_or_dispatch",
            "check",
            "get_remote_status",
            "get_metrics",
            "revoke",
            "disconnect",
            "estimate_cost",
            "record_cost",
        ):
            assert callable(getattr(adapter, method, None)), f"{channel}.{method}"

        assert adapter.health_check({})["ok"] is True
        assert adapter.connect({})["ok"] is True
        capabilities = adapter.get_capabilities()
        assert capabilities["channel"] == channel
        assert capabilities["provider"] == spec["provider"]
        assert capabilities["api_version"] == spec["api_version"]
        assert capabilities["docs_url"] == spec["docs_url"]
        assert capabilities["required_scopes"] == list(spec["required_scopes"])
        assert capabilities["text_limit"] == spec["text_limit"]
        assert capabilities["requires_media"] == spec["requires_media"]
        assert capabilities["cost_model"] == spec["cost_model"]
        assert capabilities["mock"] is True
        assert capabilities["live_verified"] is False
        assert capabilities["supports_metrics"] is False

        unsupported = adapter.refresh_credentials({})
        assert unsupported["ok"] is False
        assert unsupported["status"] == "unsupported"
        assert unsupported["reason"]
        metrics = adapter.get_metrics()
        assert metrics["ok"] is False
        assert metrics["status"] == "unsupported"
        assert metrics["reason"]
        assert adapter.revoke()["revoked"] is True
        assert adapter.disconnect()["revoked"] is True

    x = ChannelMockAdapter("x")
    estimate = x.estimate_cost()
    assert estimate["cost_model"] == "metered"
    assert estimate["amount"] is None
    with pytest.raises(ConnectorError) as paid:
        x.record_cost({"amount_inr": 5})
    assert paid.value.code == "paid_capability_blocked"
    assert x.record_cost({})["recorded"] is False
    assert ChannelMockAdapter("threads").estimate_cost()["amount"] == 0.0


def test_prepare_and_validate_payload_follow_the_channel_limits() -> None:
    instagram = ChannelMockAdapter("instagram")
    payload = instagram.prepare_payload({"title": "T", "text": "hello", "media": []})
    assert payload["text"] == "hello"
    no_media = instagram.validate_payload(payload)
    assert no_media["valid"] is False
    assert any("media" in error for error in no_media["errors"])
    assert instagram.validate_payload(
        {"text": "hello", "media": [{"asset_id": "asset-1"}]}
    )["valid"] is True

    threads = ChannelMockAdapter("threads")
    assert threads.validate_payload({"text": "t" * 500})["valid"] is True
    too_long = threads.validate_payload({"text": "t" * 501})
    assert too_long["valid"] is False
    assert too_long["limit"] == 500

    x = ChannelMockAdapter("x")
    assert x.validate_payload({"text": "t" * 280})["valid"] is True
    assert x.validate_payload({"text": "t" * 281})["valid"] is False

    youtube = ChannelMockAdapter("youtube")
    with_media = [{"asset_id": "video-1"}]
    assert youtube.validate_payload({"title": "ok", "media": with_media})["valid"] is True
    assert youtube.validate_payload({"title": "t" * 101, "media": with_media})["valid"] is False


def test_mock_outcomes_cover_timeout_rejection_rate_limit_and_revocation() -> None:
    timeout_after = ChannelMockAdapter("facebook", outcome="timeout_after_accept")
    assert timeout_after.publish({"idempotency_key": "k-timeout"})["outcome"] == "timeout"
    found = timeout_after.check(idempotency_key="k-timeout")
    assert found["found"] is True and found["external_id"]

    lost = ChannelMockAdapter("facebook", outcome="timeout_lost")
    assert lost.publish({"idempotency_key": "k-lost"})["outcome"] == "timeout"
    assert lost.check(idempotency_key="k-lost")["found"] is False

    rejected = ChannelMockAdapter("facebook", outcome="rejected")
    assert rejected.publish({"idempotency_key": "k-rejected"})["outcome"] == "rejected"

    no_id = ChannelMockAdapter("facebook", outcome="rejected_no_id")
    result = no_id.publish({"idempotency_key": "k-no-id"})
    assert result["outcome"] == "accepted"
    assert result["external_id"] == ""

    limited = ChannelMockAdapter("x", outcome="rate_limited", retry_after=90)
    answer = limited.publish({"idempotency_key": "k-429"})
    assert answer == {
        "outcome": "rate_limited",
        "retry_after": 90,
        "status_code": 429,
        "detail": "x mock answered 429 with retry-after 90 seconds",
    }

    revoked = ChannelMockAdapter("threads", outcome="token_revoked")
    refused = revoked.publish({"idempotency_key": "k-401"})
    assert refused["outcome"] == "token_revoked"
    assert refused["status_code"] == 401

    broken_lookup = ChannelMockAdapter("facebook", check_error="lookup unavailable")
    assert broken_lookup.check(idempotency_key="k-any") == {
        "found": False,
        "error": "lookup unavailable",
    }


def test_mock_dispatch_is_idempotent_under_the_same_key() -> None:
    adapter = ChannelMockAdapter("linkedin")
    first = adapter.publish_or_dispatch({"text": "hello"}, idempotency_key="eval-key-1")
    second = adapter.publish_or_dispatch({"text": "hello"}, idempotency_key="eval-key-1")
    assert first["outcome"] == "accepted"
    assert first["external_id"] == second["external_id"]
    status = adapter.get_remote_status(idempotency_key="eval-key-1")
    assert status["found"] is True
    assert status["external_id"] == first["external_id"]


# -- registry isolation and the legacy Studio defaults -----------------------


def test_install_mock_adapters_is_opt_in_and_never_changes_the_studio_default() -> None:
    publishing.reset_adapters()
    for platform in ("instagram", "facebook", "linkedin", "youtube", "x", "threads", "website"):
        assert publishing.get_adapter(platform) is None
        assert publishing.PLATFORM_CATALOG[platform]["adapter_implemented"] is False
    assert publishing.get_adapter("mock") is not None

    installed = connectors.install_mock_adapters()
    assert installed == list(connectors.CONNECTOR_CHANNELS)
    for channel in connectors.CONNECTOR_CHANNELS:
        assert publishing.get_adapter(channel) is connectors.get_adapter(channel)
        assert isinstance(publishing.get_adapter(channel), ChannelMockAdapter)

    publishing.reset_adapters()
    for platform in ("instagram", "facebook", "linkedin", "youtube", "x", "threads", "website"):
        assert publishing.get_adapter(platform) is None


# -- studio dispatch end to end (FR-057, FR-058) -----------------------------


def test_studio_dispatch_holds_and_resends_after_a_rate_limit_then_survives_a_revocation() -> None:
    conn = connect(":memory:")
    try:
        _seed_secret(conn, "facebook_token")
        connectors.install_mock_adapters()
        adapter = connectors.get_adapter("facebook")
        assert isinstance(adapter, ChannelMockAdapter)

        registered = _register(
            conn,
            "facebook",
            account_identity="Mohith Brief page",
            credential_ref="facebook_token",
            permission_scopes=_scopes("facebook"),
        )["connector"]
        cid = registered["connector_id"]
        assert registered["status"] == "connected"
        connectors.enable_publisher(conn, cid, actor="owner", now=NOW)
        publishing.register_account(
            conn,
            platform="facebook",
            account_name="Mohith Brief page",
            external_account_id="fb-1",
            secret_ref="facebook_token",
            scopes=_scopes("facebook"),
            actor="owner",
        )

        campaign_id, _item_id = _approved_campaign(conn)
        planned = publishing.plan_publication(conn, campaign_id, platform="facebook")
        assert planned["validation"]["valid"] is True
        publication_id = planned["publication"]["publication_id"]

        # 429 through the adapter: sent, held, and the connector carries the retry time.
        adapter.outcome = "rate_limited"
        adapter.retry_after = 120
        held = publishing.dispatch_publication(conn, publication_id, now=NOW)
        assert held["outcome"] == "rate_limited"
        assert held["sent"] is True
        assert held["retry_after_until"] == "2026-12-18T06:02:00+00:00"
        assert held["publication"]["state"] == "ready"
        assert connectors.get_connector(conn, cid)["rate_limited_until"] == held["retry_after_until"]
        sends = len(adapter.sent)

        # Before the retry-after time the gate refuses and nothing is sent again.
        blocked = publishing.dispatch_publication(conn, publication_id, now=NOW_PLUS_1)
        assert blocked["outcome"] == "rate_limited"
        assert blocked["sent"] is False
        assert blocked["retry_after_until"] == held["retry_after_until"]
        assert len(adapter.sent) == sends

        # After the window the held publication publishes exactly once more.
        connectors.clear_rate_limit(conn, cid, actor="owner", now=NOW_PLUS_2)
        adapter.outcome = "accepted"
        published = publishing.dispatch_publication(conn, publication_id, now=NOW_PLUS_2)
        assert published["outcome"] == "published"
        assert published["sent"] is True
        assert published["publication"]["state"] == "published"
        assert published["publication"]["external_id"]

        # 401 on the next campaign revokes the active connector and fails the publication.
        campaign_two, _ = _approved_campaign(conn)
        second = publishing.plan_publication(conn, campaign_two, platform="facebook")
        adapter.outcome = "token_revoked"
        refused = publishing.dispatch_publication(
            conn, second["publication"]["publication_id"], now=NOW_PLUS_2
        )
        assert refused["outcome"] == "failed"
        assert refused["sent"] is True
        assert refused["token_revoked"] is True
        assert refused["publication"]["state"] == "failed"
        assert "401" in refused["publication"]["error"]
        revoked = connectors.get_connector(conn, cid)
        assert revoked["revoked_at"] == NOW_PLUS_2
        assert revoked["status"] == "disabled"
        assert revoked["publisher_enabled"] is True

        gate = connectors.dispatch_gate(conn, "facebook", now=NOW_PLUS_2)
        assert gate["allowed"] is False
        assert "revoked" in gate["why"]

        connectors.reconnect_connector(conn, cid, actor="owner", now=NOW_PLUS_2)
        assert connectors.dispatch_gate(conn, "facebook", now=NOW_PLUS_2)["allowed"] is True
    finally:
        conn.close()