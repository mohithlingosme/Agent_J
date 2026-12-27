"""R3 exit gate: the deterministic retrieval and provenance evaluation."""

from __future__ import annotations

import json

from lexbrief import retrieval_eval


def test_evaluation_passes_every_threshold_with_zero_model_and_network_calls() -> None:
    report = retrieval_eval.run_evaluation()
    assert report["passed"] is True
    assert report["failed_metrics"] == []
    assert report["evaluation"] == "retrieval_and_provenance"
    assert report["k"] == retrieval_eval.EVAL_K
    assert report["network_calls"] == 0
    assert report["model_calls"] == 0
    assert report["answer_policy"]

    metrics = report["metrics"]
    assert set(metrics) == set(retrieval_eval.THRESHOLDS)
    for name, threshold in retrieval_eval.THRESHOLDS.items():
        assert metrics[name] >= threshold, f"{name}={metrics[name]} < {threshold}"
    assert 0.0 <= metrics["recall_at_k"] <= 1.0
    assert 0.0 <= metrics["precision_at_k"] <= 1.0
    assert 0.0 <= metrics["ndcg_at_k"] <= 1.0
    assert metrics["citation_exactness"] == 1.0
    assert metrics["temporal_correctness"] == 1.0
    assert metrics["jurisdiction_correctness"] == 1.0
    assert metrics["tier_compliance"] == 1.0
    assert metrics["no_source_abstain_rate"] == 1.0

    checks = report["checks"]
    assert checks
    assert all(checks.values()), checks
    for name in (
        "unchanged_no_model_calls",
        "trace_per_search",
        "trace_roundtrip",
        "dedup_preserved_sources",
        "abstain_sets_policy",
        "statute_two_versions",
    ):
        assert checks[name] is True

    corpus = report["corpus"]
    assert corpus["sources"] >= 18
    assert corpus["model_calls"] == 0
    assert corpus["unchanged_events"] >= 2
    assert corpus["documents"] >= corpus["versions"] or corpus["versions"] >= 5
    assert corpus["passages"] >= 5
    assert corpus["traces"] == len(report["cases"]) + 1
    assert corpus["fetcher_calls"] >= corpus["unchanged_events"]


def test_cases_cover_the_required_retrieval_behaviours() -> None:
    report = retrieval_eval.run_evaluation()
    cases = {case["id"]: case for case in report["cases"]}
    assert len(cases) == len(report["cases"]) == 12
    for case in report["cases"]:
        assert case["trace_id"].startswith("rtv_")
        assert isinstance(case["abstain"], bool)
        assert isinstance(case["expected_docs"], list)
        assert isinstance(case["returned_docs"], list)

    abstain_cases = [case for case in report["cases"] if case["abstain"]]
    assert {case["id"] for case in abstain_cases} == {
        "future_text_not_in_force",
        "no_evidence",
    }
    for case in abstain_cases:
        assert case["returned_docs"] == []
    assert "statute_phrase" in cases
    assert "point_in_time_before_amendment" in cases
    assert "point_in_time_after_amendment" in cases
    assert "amended_text_in_force" in cases

    claim_report = report["claim_validation"]
    assert claim_report["checked"] == 4
    assert claim_report["supported"] == 1
    assert len(claim_report["unsupported"]) == 3
    assert claim_report["unsupported_rate"] == 0.75


def test_evaluation_writes_its_evidence_file(tmp_path) -> None:
    target = tmp_path / "nested" / "retrieval_eval.json"
    assert retrieval_eval.main(["--out", str(target)]) == 0
    assert target.exists()
    written = json.loads(target.read_text(encoding="utf-8"))
    assert written["passed"] is True
    assert written["failed_metrics"] == []
    assert set(written["metrics"]) == set(retrieval_eval.THRESHOLDS)
