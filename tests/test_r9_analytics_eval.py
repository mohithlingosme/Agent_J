"""R9 exit-gate evaluation: analytics and ML (offline, deterministic evidence)."""

from __future__ import annotations

import json

from lexbrief import analytics_eval


def test_evaluation_passes_with_all_metrics_at_floor() -> None:
    result = analytics_eval.run_evaluation()
    assert result["evaluation"] == "analytics_ml"
    assert result["passed"] is True
    assert result["failed_metrics"] == [] and result["failed_checks"] == []
    assert sorted(result["metrics"]) == sorted(analytics_eval.THRESHOLDS)
    assert all(value == 1.0 for value in result["metrics"].values())
    assert all(value == 1.0 for value in result["thresholds"].values())
    assert len(result["scenarios"]) == 7 and all(item["passed"] for item in result["scenarios"])
    assert len(result["checks"]) == 97 and all(result["checks"].values())
    assert result["model_calls"] == 0 and result["network_calls"] == 0
    assert result["db_quick_check"] == "ok"
    assert set(result["corpus"]) == {
        "analytics_events",
        "content_features",
        "metric_definitions",
        "analytics_recommendations",
        "ml_models",
        "ml_evaluations",
        "ml_predictions",
        "ai_visibility_events",
        "analytics_observations",
    }
    assert all(value > 0 for value in result["corpus"].values())
    assert result["generated_at"] == analytics_eval.DEFAULT_NOW


def test_evidence_file_and_cli_exit_code(tmp_path) -> None:
    target = tmp_path / "analytics_ml_eval.json"
    assert analytics_eval.main(["--out", str(target)]) == 0
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["passed"] is True
    assert data["evaluation"] == "analytics_ml"
    assert data["metrics"]["event_tracking_accuracy"] == 1.0
    assert data["metrics"]["temporal_validation_accuracy"] == 1.0
    assert data["metrics"]["ai_visibility_separation_accuracy"] == 1.0
