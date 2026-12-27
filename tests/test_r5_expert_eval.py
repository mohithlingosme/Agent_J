"""R5 exit gate: the deterministic expert and editorial evaluation."""

from __future__ import annotations

import json

from lexbrief import expert_eval


def test_evaluation_passes_every_threshold_with_zero_model_and_network_calls() -> None:
    report = expert_eval.run_evaluation()
    assert report["passed"] is True
    assert report["failed_metrics"] == []
    assert report["failed_checks"] == []
    assert report["evaluation"] == "expert_and_editorial"
    assert report["network_calls"] == 0
    assert report["model_calls"] == 0
    assert report["db_quick_check"] == "ok"

    metrics = report["metrics"]
    assert set(metrics) == set(expert_eval.THRESHOLDS)
    for name, threshold in expert_eval.THRESHOLDS.items():
        assert metrics[name] >= threshold, f"{name}={metrics[name]} < {threshold}"
        assert metrics[name] == 1.0

    checks = report["checks"]
    assert checks
    assert all(checks.values()), checks
    assert report["check_details"] == []
    assert len(report["scenarios"]) == 8
    for scenario in report["scenarios"]:
        assert scenario["passed"] is True
        assert scenario["failed_checks"] == []
        assert scenario["checks"] > 0


def test_scenarios_cover_profiles_selection_reports_conflicts_brief_and_adaptations() -> None:
    report = expert_eval.run_evaluation()
    assert [scenario["id"] for scenario in report["scenarios"]] == [
        "profiles",
        "selection",
        "reports",
        "parallel",
        "conflict",
        "brief",
        "adaptations",
        "abstain",
    ]

    corpus = report["corpus"]
    assert corpus["profiles"] >= 8
    assert corpus["profiles_active"] == 7
    assert corpus["reports"] >= 15
    assert corpus["conflicts"] >= 2
    assert corpus["briefs"] >= 5
    assert corpus["adaptations"] >= 6
    assert corpus["content_items"] >= 7
    assert corpus["content_versions"] >= 11


def test_evaluation_writes_its_evidence_file(tmp_path) -> None:
    target = tmp_path / "nested" / "expert_eval.json"
    assert expert_eval.main(["--out", str(target)]) == 0
    assert target.exists()
    written = json.loads(target.read_text(encoding="utf-8"))
    assert written["passed"] is True
    assert written["failed_metrics"] == []
    assert set(written["metrics"]) == set(expert_eval.THRESHOLDS)
