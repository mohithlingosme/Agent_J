"""R6 exit gate: the deterministic QC, risk routing, review queue and incident evaluation."""

from __future__ import annotations

import json

from lexbrief import qc_eval


def test_evaluation_passes_every_threshold_with_zero_model_and_network_calls() -> None:
    report = qc_eval.run_evaluation()
    assert report["passed"] is True
    assert report["failed_metrics"] == []
    assert report["failed_checks"] == []
    assert report["evaluation"] == "qc_risk_incidents"
    assert report["network_calls"] == 0
    assert report["model_calls"] == 0
    assert report["db_quick_check"] == "ok"

    metrics = report["metrics"]
    assert set(metrics) == set(qc_eval.THRESHOLDS)
    for name, threshold in qc_eval.THRESHOLDS.items():
        assert metrics[name] >= threshold, f"{name}={metrics[name]} < {threshold}"
        assert metrics[name] == 1.0

    checks = report["checks"]
    assert checks
    assert all(checks.values()), checks
    assert report["check_details"] == []
    assert len(report["scenarios"]) == 10
    for scenario in report["scenarios"]:
        assert scenario["passed"] is True
        assert scenario["failed_checks"] == []
        assert scenario["checks"] > 0


def test_scenarios_cover_gates_hard_fail_risk_queue_precheck_policy_incidents_evidence_agents_and_pause() -> None:
    report = qc_eval.run_evaluation()
    assert [scenario["id"] for scenario in report["scenarios"]] == [
        "gates",
        "hard_fail",
        "risk",
        "queue",
        "precheck",
        "policy",
        "incident",
        "evidence",
        "agent",
        "pause",
    ]

    corpus = report["corpus"]
    assert corpus["qc_runs"] >= 9
    assert corpus["qc_gates"] == corpus["qc_runs"] * 5
    assert corpus["qc_scores"] == corpus["qc_runs"] * 8
    assert corpus["qc_policies"] >= 4
    assert corpus["review_queue"] >= 6
    assert corpus["incident_cases"] >= 11
    assert corpus["incident_evidence"] >= 4
    assert corpus["incident_actions"] >= 20


def test_checks_include_every_named_requirement() -> None:
    report = qc_eval.run_evaluation()
    checks = report["checks"]
    for name in (
        "gates.clean_draft_passes_all_five_gates",
        "gates.rights_hard_failure_blocks_only_through_its_own_gate",
        "hard_fail.every_score_passes_yet_the_hard_failure_blocks",
        "risk.risk_flag_is_high_queued_at_priority_80_and_refused",
        "queue.approved_review_lets_the_high_risk_draft_publish",
        "precheck.high_risk_run_marked_pass_is_still_refused",
        "policy.calibrated_threshold_changes_the_route_for_the_same_content",
        "incident.ten_categories_are_accepted_with_their_default_severity",
        "incident.dossier_is_stored_as_incident_evidence",
        "evidence.database_refuses_to_rewrite_or_destroy_preserved_evidence",
        "agent.every_agent_is_refused_every_forbidden_legal_action",
        "pause.incident_pause_stops_only_the_affected_channel_and_locks_the_item",
    ):
        assert checks.get(name) is True, name


def test_evaluation_writes_its_evidence_file(tmp_path) -> None:
    target = tmp_path / "nested" / "qc_eval.json"
    assert qc_eval.main(["--out", str(target)]) == 0
    assert target.exists()
    written = json.loads(target.read_text(encoding="utf-8"))
    assert written["passed"] is True
    assert written["failed_metrics"] == []
    assert set(written["metrics"]) == set(qc_eval.THRESHOLDS)
