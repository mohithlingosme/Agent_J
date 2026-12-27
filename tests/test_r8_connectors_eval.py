"""R8 exit gate: the deterministic distribution-connector evaluation.

Offline only — the evaluation drives the mock connector adapters and writes evidence.
"""

from __future__ import annotations

import json

from lexbrief import connector_eval
from lexbrief import connectors
from lexbrief.studio import publishing


def test_evaluation_passes_every_threshold_with_zero_model_and_network_calls() -> None:
    report = connector_eval.run_evaluation()
    assert report["evaluation"] == "distribution_connectors"
    assert report["passed"] is True
    assert report["failed_metrics"] == []
    assert report["failed_checks"] == []
    assert report["check_details"] == []
    assert report["network_calls"] == 0
    assert report["model_calls"] == 0
    assert report["db_quick_check"] == "ok"

    metrics = report["metrics"]
    assert set(metrics) == set(connector_eval.THRESHOLDS)
    for name, threshold in connector_eval.THRESHOLDS.items():
        assert metrics[name] >= threshold, f"{name}={metrics[name]} < {threshold}"
        assert metrics[name] == 1.0

    checks = report["checks"]
    assert checks
    assert all(checks.values()), checks

    scenarios = report["scenarios"]
    assert [scenario["id"] for scenario in scenarios] == [
        "matrix",
        "publisher",
        "contract",
        "outcomes",
        "rate_limit",
        "revocation",
        "preserve",
    ]
    assert len(scenarios) == 7
    for scenario in scenarios:
        assert scenario["passed"] is True
        assert scenario["failed_checks"] == []
        assert scenario["checks"] > 0


def test_checks_include_every_named_requirement() -> None:
    report = connector_eval.run_evaluation()
    checks = report["checks"]
    for name in (
        "matrix.capability_and_permission_matrix_lists_all_seven_channels_from_the_catalog",
        "matrix.registration_without_credentials_is_never_connected",
        "matrix.missing_scopes_unofficial_scopes_and_unknown_credentials_are_refused",
        "matrix.connected_needs_an_active_secret_full_official_scopes_and_a_working_probe",
        "publisher.registering_two_providers_on_one_channel_stores_both_with_no_active_publisher",
        "publisher.enabling_one_provider_makes_it_the_single_active_publisher",
        "publisher.a_second_active_publisher_is_rejected_by_the_api_and_the_database",
        "publisher.switching_the_publisher_disables_one_and_enables_the_other_in_an_audited_call",
        "publisher.disabling_the_publisher_leaves_no_active_publisher_and_the_gate_refuses_dispatch",
        "contract.mock_connectors_implement_every_contract_method",
        "contract.prepare_and_validate_payload_follow_the_channel_limits",
        "contract.unsupported_capabilities_return_an_explicit_unsupported_status_never_a_fake_success",
        "contract.publish_outcomes_and_status_lookup_drive_reconciliation",
        "outcomes.accepted_publish_through_the_connector_is_recorded_with_external_id_and_url",
        "outcomes.a_timed_out_send_is_reconciled_by_the_status_lookup_without_a_second_send",
        "outcomes.a_lost_timeout_is_recorded_failed_without_a_retry",
        "outcomes.a_rejected_publish_is_failed_with_the_platform_reason_and_no_retry_attempt",
        "rate_limit.a_429_response_holds_the_connector_and_parks_the_publication_until_retry_after",
        "rate_limit.the_dispatch_gate_refuses_any_resend_before_the_retry_after_time",
        "rate_limit.after_retry_after_the_gate_reopens_and_the_held_publication_publishes",
        "rate_limit.a_scheduled_publication_is_moved_to_the_connector_retry_after_time_not_before",
        "revocation.a_401_response_revokes_the_active_connector_and_fails_the_publication",
        "revocation.the_dispatch_gate_refuses_a_revoked_connector_until_it_is_reconnected",
        "revocation.a_live_verification_requires_an_owner_approval_reference",
        "preserve.studio_defaults_are_unchanged_no_real_platform_adapter_is_installed_by_default",
        "preserve.existing_instagram_and_youtube_adapters_are_preserved_and_connected_to_the_catalog",
        "preserve.the_legacy_studio_capability_evaluation_still_reports_real_platforms_unavailable",
        "preserve.connector_layer_makes_no_network_or_scraping_call",
    ):
        assert checks.get(name) is True, name


def test_corpus_counts_come_from_the_rows_the_evaluation_wrote() -> None:
    report = connector_eval.run_evaluation()
    corpus = report["corpus"]
    assert corpus["channel_connectors"] >= 5
    assert corpus["connector_health_checks"] >= 10
    assert corpus["social_accounts"] >= 3
    assert corpus["publication_records"] >= 8
    assert corpus["audit_logs"] >= 100


def test_evaluation_leaves_the_adapter_registries_at_their_defaults() -> None:
    connector_eval.run_evaluation()
    assert isinstance(connectors.get_adapter("facebook"), connectors.ChannelMockAdapter)
    assert publishing.get_adapter("facebook") is None
    assert publishing.get_adapter("mock") is not None


def test_evaluation_writes_its_evidence_file(tmp_path) -> None:
    target = tmp_path / "nested" / "distribution_eval.json"
    assert connector_eval.main(["--out", str(target)]) == 0
    assert target.exists()
    written = json.loads(target.read_text(encoding="utf-8"))
    assert written["evaluation"] == "distribution_connectors"
    assert written["passed"] is True
    assert written["failed_metrics"] == []
    assert set(written["metrics"]) == set(connector_eval.THRESHOLDS)
    assert written["model_calls"] == 0
    assert written["network_calls"] == 0