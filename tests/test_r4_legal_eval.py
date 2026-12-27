"""R4 exit gate: the deterministic legal-intelligence evaluation."""

from __future__ import annotations

import json

from lexbrief import legal_eval


def test_evaluation_passes_every_threshold_with_zero_model_and_network_calls() -> None:
    report = legal_eval.run_evaluation()
    assert report["passed"] is True
    assert report["failed_metrics"] == []
    assert report["failed_checks"] == []
    assert report["evaluation"] == "legal_intelligence"
    assert report["network_calls"] == 0
    assert report["model_calls"] == 0
    assert report["db_quick_check"] == "ok"

    metrics = report["metrics"]
    assert set(metrics) == set(legal_eval.THRESHOLDS)
    for name, threshold in legal_eval.THRESHOLDS.items():
        assert metrics[name] >= threshold, f"{name}={metrics[name]} < {threshold}"
    for name in (
        "judgment_field_accuracy",
        "legal_state_accuracy",
        "alert_accuracy",
        "dedupe_accuracy",
        "brief_schema_compliance",
        "brief_label_compliance",
    ):
        assert 0.0 <= metrics[name] <= 1.0
        assert metrics[name] == 1.0

    checks = report["checks"]
    assert checks
    assert all(checks.values()), checks
    assert len(checks) == 82
    assert len(report["scenarios"]) == 9
    for scenario in report["scenarios"]:
        assert scenario["passed"] is True
        assert scenario["failed_checks"] == []
        assert scenario["checks"] > 0


def test_scenarios_cover_judgments_legislation_bills_and_unverified_sources() -> None:
    report = legal_eval.run_evaluation()
    scenario_ids = [scenario["id"] for scenario in report["scenarios"]]
    assert scenario_ids == [
        "new_judgment",
        "judgment_idempotency",
        "high_court",
        "appeal_and_stay",
        "larger_bench_reference",
        "legislative_change",
        "full_commencement",
        "bill_lifecycle",
        "unverified_tier_b",
    ]

    corpus = report["corpus"]
    assert corpus["instruments"] >= 8
    assert corpus["versions"] >= 5
    assert corpus["section_diffs"] >= 3
    assert corpus["judgment_extractions"] >= 3
    assert corpus["alerts"] >= 1
    assert corpus["briefs"] >= 1
    assert report["fetcher_calls"] >= corpus["instruments"]

    counts = report["alert_counts"]
    assert counts["total"] == corpus["alerts"]
    assert counts["open"] == counts["by_status"]["new"]
    assert set(counts["by_priority"]) == {"Critical", "High", "Normal", "Informational"}


def test_evaluation_writes_its_evidence_file(tmp_path) -> None:
    target = tmp_path / "nested" / "legal_eval.json"
    assert legal_eval.main(["--out", str(target)]) == 0
    assert target.exists()
    written = json.loads(target.read_text(encoding="utf-8"))
    assert written["passed"] is True
    assert written["failed_metrics"] == []
    assert set(written["metrics"]) == set(legal_eval.THRESHOLDS)
