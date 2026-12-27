"""R9 analytics and ML modules: events, cohorts, temporal validation, predictions, AI visibility, reviews.

Offline, in-memory SQLite only; no model call and no network call.
"""

from __future__ import annotations

import sqlite3

import pytest

from lexbrief.analytics import cohorts, events, ml, review, store, visibility
from lexbrief.storage.schema import initialize_schema

NOW = "2026-12-18T02:30:00+00:00"


def _conn() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    initialize_schema(connection)
    return connection


def _rows(count: int = 30, shift: int = 0) -> list[dict]:
    rows = []
    for index in range(count):
        freshness = float((index + shift) % 7)
        sources = float(2 + ((index + shift) % 5))
        novelty = round(0.1 + 0.03 * ((index + shift) % 10), 4)
        noise = ((index * 7 + shift) % 5) * 0.05
        rows.append(
            {
                "id": f"t{index + 1}",
                "day": f"2026-11-{index + 1:02d}",
                "features": {"freshness_hours": freshness, "source_count": sources, "novelty": novelty},
                "target": round(10.0 + 2.0 * novelty + 0.5 * freshness + 0.3 * sources + noise, 4),
            }
        )
    return rows


def _seed_cohort(connection: sqlite3.Connection, prefix: str = "b", count: int = 6) -> None:
    for index in range(count):
        cid = f"{prefix}{index + 1}"
        cohorts.upsert_content_features(
            connection, cid, now=NOW, topic="courts" if index < 2 else "policy",
            format="article", channel="website", published_day="2026-12-02",
        )
        store.record(connection, day="2026-12-02", metric="impressions", value=(index + 1) * 100, source="manual", platform="website", item_id=cid)
        store.record(connection, day="2026-12-02", metric="clicks", value=(index + 1) * 2, source="manual", platform="website", item_id=cid)


def test_events_are_append_only_validated_and_completeness_reported() -> None:
    connection = _conn()
    event = events.record_event(
        connection, "topic_selected", occurred_at="2026-12-01T08:00:00+00:00", content_id="c1", source="test", now=NOW
    )
    assert event["created"] is True and event["timezone"] == "UTC" and event["brand"] == "mohiths-brief"
    with pytest.raises(events.EventError) as duplicate:
        events.record_event(
            connection, "topic_selected", occurred_at="2026-12-01T08:00:00+00:00", content_id="c1", source="test", detail={}
        )
    assert duplicate.value.code == "duplicate_event"
    with pytest.raises(events.EventError) as personal:
        events.record_event(
            connection, "website_page_viewed", occurred_at="2026-12-01T10:00:00+00:00", channel="website", detail={"email": "a@b.c"}
        )
    assert personal.value.code == "personal_data"
    with pytest.raises(events.EventError) as naive:
        events.record_event(connection, "topic_selected", occurred_at="2026-12-01 08:00:00", content_id="c1")
    assert naive.value.code == "timezone_required"
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        connection.execute("UPDATE analytics_events SET source = 'x'")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        connection.execute("DELETE FROM analytics_events")
    events.record_event(
        connection, "scheduled", occurred_at="2026-12-01T09:00:00+00:00", content_id="c1", channel="website", now=NOW
    )
    events.record_event(
        connection, "verified_published", occurred_at="2026-12-01T10:00:00+00:00", content_id="c1", channel="website", now=NOW
    )
    report = events.event_completeness(connection)
    assert report["total"] == 3 and report["complete"] == 3 and report["completeness_rate"] == 1.0
    assert report["funnel"]["counts"]["topic_selected"] == 1
    assert report["funnel"]["counts"]["verified_published"] == 1
    assert report["funnel"]["counts"]["dossier_verified"] == 0
    assert events.stage_latency_hours(connection, "c1")["hours"] == 2.0


def test_cost_for_content_is_none_without_ledger_rows() -> None:
    connection = _conn()
    missing = events.cost_for_content(connection, "c1")
    assert missing["available"] is False and missing["cost_inr"] is None
    assert missing["missing_reason"] == "no_ledger_row_for_content"
    connection.execute(
        "INSERT INTO budget_ledger (entry_id, month, provider, model, parent_id, inr, created_at, detail_json) "
        "VALUES ('led-1', '2026-12', 'openai', 'gpt-x', 'c1', 7.5, '2026-12-03T10:00:00+00:00', '{}')"
    )
    connection.execute(
        "INSERT INTO budget_ledger (entry_id, month, provider, model, parent_id, inr, created_at, detail_json) "
        "VALUES ('led-2', '2026-12', 'openai', 'gpt-x', '', 2.5, '2026-12-03T11:00:00+00:00', '{\"content_id\": \"c1\"}')"
    )
    found = events.cost_for_content(connection, "c1")
    assert found["available"] is True and found["entries"] == 2 and found["cost_inr"] == 10.0
    event = events.record_cost_event(
        connection, cost_inr=1.25, occurred_at="2026-12-03T12:00:00+00:00", content_id="c1", now=NOW
    )
    assert event["event_type"] == "tool_model_call_cost" and event["detail"]["cost_inr"] == 1.25
    with pytest.raises(events.EventError) as negative:
        events.record_cost_event(connection, cost_inr=-2, occurred_at="2026-12-03T12:00:00+00:00")
    assert negative.value.code == "negative_cost"


def test_cohort_baseline_reports_small_sample_as_insufficient_not_zero() -> None:
    connection = _conn()
    _seed_cohort(connection, count=6)
    for index in range(3):
        cid = f"n{index + 1}"
        cohorts.upsert_content_features(
            connection, cid, now=NOW, topic="policy", format="newsletter", channel="website", published_day="2026-12-02"
        )
        store.record(connection, day="2026-12-02", metric="impressions", value=40, source="manual", platform="website", item_id=cid)
    good = cohorts.cohort_baselines(connection, channel="website", format="article")
    assert good["available"] is True and good["n"] == 6 and good["baseline"]["p50"] == 350.0
    small = cohorts.cohort_baselines(connection, channel="website", format="newsletter")
    assert small["available"] is False and small["reason"] == "insufficient_sample" and small["baseline"] is None


def test_score_is_visible_shrunk_and_missing_stays_missing() -> None:
    connection = _conn()
    _seed_cohort(connection, count=6)
    cohorts.upsert_content_features(connection, "z1", now=NOW, topic="policy", format="article", channel="website", published_day="2026-12-02")
    scored = cohorts.score_content(connection, "b6")
    reach = scored["components"]["reach_percentile"]
    assert reach["available"] is True and reach["percentile"] == 91.6667 and reach["shrunk"] == 72.7273
    assert scored["score"] is not None and scored["weights_version"] == cohorts.WEIGHTS_VERSION
    assert scored["available_weight"] == 0.45
    assert scored["components"]["consumption_quality"]["available"] is False
    assert scored["components"]["consumption_quality"]["missing_reason"] == "no_measurement"
    assert "save_share_signal" in scored["missing_components"]
    unmeasured = cohorts.score_content(connection, "z1")
    assert unmeasured["score"] is None and unmeasured["score_reason"] == "reach_percentile_missing"


def test_compare_refuses_items_from_different_cohorts() -> None:
    connection = _conn()
    _seed_cohort(connection, count=6)
    cohorts.upsert_content_features(connection, "v1", now=NOW, topic="video", format="video", channel="youtube", published_day="2026-12-01")
    store.record(connection, day="2026-12-02", metric="impressions", value=900, source="manual", platform="youtube", item_id="v1")
    same = cohorts.compare_within_cohort(connection, "b1", "b6")
    assert same["comparable"] is True and same["delta"] is not None and same["delta"] < 0
    with pytest.raises(cohorts.CohortError) as error:
        cohorts.compare_within_cohort(connection, "b1", "v1")
    assert error.value.code == "incomparable_cohorts"


def test_metric_definitions_complete_and_weights_need_owner() -> None:
    connection = _conn()
    registered = cohorts.ensure_metric_definitions(connection, now=NOW)
    assert len(registered) == 10 and len({item["name"] for item in registered}) == 10
    again = cohorts.ensure_metric_definitions(connection, now=NOW)
    assert all(item["created"] is False for item in again)
    assert cohorts.list_metric_definitions(connection, name="correction_rate")[0]["formula"] == "publication_corrected / verified_published"
    assert cohorts.definition_audit(connection)["passed"] is True
    with pytest.raises(cohorts.CohortError) as refused:
        cohorts.set_weights(connection, dict(cohorts.WEIGHTS), version="2", actor="analyst")
    assert refused.value.code == "owner_approval_required"
    approved = cohorts.set_weights(connection, dict(cohorts.WEIGHTS), version="2", actor="owner", now=NOW)
    assert approved["version"] == "2" and approved["approved_by"] == "owner"


def test_chronological_split_and_leakage_refusal() -> None:
    connection = _conn()
    rows = _rows()
    split = ml.chronological_split(rows)
    assert split["policy"] == "chronological"
    assert split["sizes"] == {"train": 18, "validation": 6, "test": 6}
    assert split["bounds"]["train_end"] <= split["bounds"]["validation_start"] <= split["bounds"]["test_start"]
    assert all(check["passed"] for check in ml.split_checks(split))
    leaky = ml.leakage_checks(["views", "freshness_hours"], split, "target")
    assert {check["name"] for check in leaky if not check["passed"]} == {"no_future_metrics_in_features", "features_allowlisted"}
    leaky_rows = [dict(row, features=dict(row["features"], views=12.0)) for row in rows]
    with pytest.raises(ml.MLError) as error:
        ml.train_model(connection, model_key="leaky", target="target", rows=leaky_rows)
    assert error.value.code == "leakage"
    with pytest.raises(ml.MLError) as small:
        ml.train_model(connection, model_key="small", target="target", rows=rows[:3])
    assert small.value.code == "insufficient_sample"
    with pytest.raises(ml.MLError) as no_day:
        ml.chronological_split([{"id": str(index), "features": {}, "target": 1.0} for index in range(6)])
    assert no_day.value.code == "day_required"


def test_train_predict_governance_and_confidence_provenance() -> None:
    connection = _conn()
    result = ml.train_model(
        connection, model_key="topic_reach", target="impressions_7d", rows=_rows(),
        training_dataset_version="ds-1", now=NOW,
    )
    model = result["model"]
    evaluation = result["evaluation"]
    assert model["status"] == "candidate" and model["sample_size"] == 30
    assert evaluation["split_policy"] == "chronological" and evaluation["passed"] is True
    assert model["metrics"]["test"]["mae"] is not None and model["metrics"]["test_baseline"]["mae"] is not None
    assert model["metrics"]["test"]["smape"] is not None
    assert model["training_dataset_version"] == "ds-1"
    features = {"freshness_hours": 3.0, "source_count": 3.0, "novelty": 0.2}
    with pytest.raises(ml.MLError) as inactive:
        ml.predict(connection, model["model_id"], features)
    assert inactive.value.code == "model_not_active"
    with pytest.raises(ml.MLError) as not_owner:
        ml.activate_model(connection, model["model_id"], actor="analyst")
    assert not_owner.value.code == "owner_approval_required"
    ml.activate_model(connection, model["model_id"], actor="owner")
    prediction = ml.predict(
        connection, model["model_id"], features, subject_id="topic-1",
        predicted_at="2026-12-18T02:00:00+00:00", now=NOW,
    )
    assert 0.0 < prediction["confidence"] <= 1.0
    assert prediction["sample_size"] == 30 and prediction["model_version"] == 1
    assert prediction["model_key"] == "topic_reach" and prediction["features"] == features
    assert "n/(n+20)" in prediction["explanation"]
    second = ml.train_model(
        connection, model_key="topic_reach", target="impressions_7d", rows=_rows(shift=1), now=NOW
    )["model"]
    assert second["version"] == 2
    ml.activate_model(connection, second["model_id"], actor="owner")
    statuses = {item["version"]: item["status"] for item in ml.list_models(connection, model_key="topic_reach")}
    assert statuses == {1: "retired", 2: "active"}
    ml.rollback_model(connection, "topic_reach", 1, actor="owner")
    statuses = {item["version"]: item["status"] for item in ml.list_models(connection, model_key="topic_reach")}
    assert statuses == {1: "active", 2: "rolled_back"}
    drift = ml.drift_report(connection, "topic_reach")
    assert drift["predictions"] == 1 and set(drift["features"]) == {"freshness_hours", "source_count", "novelty"}


def test_visibility_keeps_five_kinds_separate_and_has_no_combined_score() -> None:
    connection = _conn()
    visibility.record_visibility_event(
        connection, "crawler_request", occurred_at="2026-12-10T01:00:00+00:00", user_agent="GPTBot/1.0",
        surface="openai", attribution_status="unverified", now=NOW,
    )
    visibility.record_visibility_event(
        connection, "verified_crawler_identity", occurred_at="2026-12-10T01:10:00+00:00", user_agent="GPTBot/1.0",
        surface="openai", attribution_status="verified", detail={"verification_method": "reverse_dns"}, now=NOW,
    )
    visibility.record_visibility_event(
        connection, "synthetic_citation_test", occurred_at="2026-12-10T02:00:00+00:00", surface="openai",
        provider="openai", model_version="gpt-5", prompt="who reported it?", output_ref="out-1",
        citations=["https://mohiths.brief/a"], reproducibility_limits="non-deterministic", now=NOW,
    )
    visibility.record_visibility_event(
        connection, "ai_referral_visit", occurred_at="2026-12-10T03:00:00+00:00", surface="chatgpt",
        attribution_status="claimed", session_id="s1", now=NOW,
    )
    visibility.record_visibility_event(
        connection, "conversion_repeat", occurred_at="2026-12-10T03:30:00+00:00", surface="chatgpt",
        attribution_status="claimed", session_id="s1", converted=True, now=NOW,
    )
    with pytest.raises(visibility.VisibilityError) as convert:
        visibility.record_visibility_event(
            connection, "crawler_request", occurred_at="2026-12-10T01:05:00+00:00", user_agent="GPTBot/1.0", converted=True
        )
    assert convert.value.code == "crawler_request_cannot_convert"
    with pytest.raises(visibility.VisibilityError) as method:
        visibility.record_visibility_event(
            connection, "verified_crawler_identity", occurred_at="2026-12-10T01:15:00+00:00",
            user_agent="GPTBot/1.0", attribution_status="verified",
        )
    assert method.value.code == "verification_method_required"
    summary = visibility.visibility_summary(connection)
    assert {kind: bucket["count"] for kind, bucket in summary["kinds"].items()} == {
        "crawler_request": 1,
        "verified_crawler_identity": 1,
        "synthetic_citation_test": 1,
        "ai_referral_visit": 1,
        "conversion_repeat": 1,
    }
    assert summary["combined_score"] is None and "combined_score_reason" in summary
    assert visibility.audit_separation(summary)["passed"] is True
    assert len(visibility.dashboard_labels()) == 5


def test_weekly_review_is_traceable_and_recommendations_are_withheld_when_small() -> None:
    connection = _conn()
    cohorts.ensure_metric_definitions(connection, now=NOW)
    _seed_cohort(connection, count=6)
    for index in range(3):
        cid = f"n{index + 1}"
        cohorts.upsert_content_features(
            connection, cid, now=NOW, topic="policy", format="newsletter", channel="website", published_day="2026-12-02"
        )
        store.record(connection, day="2026-12-02", metric="impressions", value=40, source="manual", platform="website", item_id=cid)
    cohorts.upsert_content_features(
        connection, "v1", now=NOW, topic="video", format="video", channel="youtube", published_day="2026-11-20"
    )
    for index in range(2, 6):
        cohorts.upsert_content_features(
            connection, f"y{index}", now=NOW, topic="video", format="video", channel="youtube", published_day="2026-11-20"
        )
    connection.execute(
        "INSERT INTO budget_ledger (entry_id, month, provider, model, parent_id, inr, created_at, detail_json) "
        "VALUES ('led-r1', '2026-12', 'openai', 'gpt-x', 'b1', 9.5, '2026-12-03T10:00:00+00:00', '{}')"
    )
    report = review.weekly_review(connection, period_start="2026-12-01", period_end="2026-12-07", now=NOW)
    sections = report["sections"]
    assert sections["topics"]["calculation"]["sources"] == ["content_features"]
    assert sections["topics"]["calculation"]["n"] == 9
    per_content = {row["content_id"]: row["cost_inr"] for row in sections["cost"]["per_content"]}
    assert sections["cost"]["total_inr"] == 9.5 and per_content["b1"] == 9.5 and per_content["b2"] is None
    assert "formula" in sections["outcomes"]["calculation"] and "impressions" in sections["outcomes"]["metrics"]
    assert "Calculation" in review.render_review(report)
    generated = review.generate_recommendations(
        connection, period_start="2026-12-01", period_end="2026-12-07", minimum_n=5, now=NOW
    )
    keys = {(item["rule_key"], item["subject_key"]) for item in generated["recommendations"]}
    assert ("collect_channel_measurement", "youtube") in keys
    withheld = {(item["rule_key"], item["subject"]) for item in generated["withheld"]}
    assert ("format_below_channel_median", "website/newsletter") in withheld
    rec = [item for item in generated["recommendations"] if item["subject_key"] == "youtube"][0]
    assert rec["sample_size"] == 5
    assert rec["evidence"]["formula"] and rec["status"] == "open" and generated["advisory_only"] is True
    assert review.generate_recommendations(
        connection, period_start="2026-12-01", period_end="2026-12-07", minimum_n=5, now=NOW
    )["created"] == 0
    with pytest.raises(review.ReviewError) as actor:
        review.decide_recommendation(connection, rec["recommendation_id"], decision="accepted", actor="")
    assert actor.value.code == "actor_required"
    decided = review.decide_recommendation(
        connection, rec["recommendation_id"], decision="accepted", actor="owner", now=NOW
    )
    assert decided["status"] == "accepted" and decided["decided_by"] == "owner"
    with pytest.raises(review.ReviewError) as again:
        review.decide_recommendation(connection, rec["recommendation_id"], decision="dismissed", actor="owner")
    assert again.value.code == "already_decided"
    assert review.metric_definition_audit(connection)["passed"] is True
