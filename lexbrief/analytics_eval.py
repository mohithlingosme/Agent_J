"""R9 exit gate: deterministic, offline evaluation of analytics and ML (spec §14; FR-059..067).

Runs the real modules against an in-memory SQLite database; no model call, no network call.

* events — append-only event log, required fields, duplicate and personal-data refusal,
  completeness report, topic-to-publication funnel, cost trace to the ledger (FR-059, FR-062).
* cohorts — percentile baselines within channel+format, insufficient-sample reported as
  ``None``, visible components with shrinkage, missing stays missing, cross-cohort
  comparison refused, §14.5 metric definitions complete (FR-060, FR-061).
* reports — weekly review numbers carry formula, sources and n; cost is ``None`` when
  unrecorded; rule recommendations carry explanation/evidence/sample size; below-minimum
  subjects withheld; owner decision recorded (FR-062).
* temporal — chronological splits only, leakage checks refuse future-derived features,
  mean baseline reported beside the fit with MAE/SMAPE (FR-063).
* predictions — confidence, sample size, model version and features stored with every
  prediction; candidate models cannot predict; owner-only activation and rollback (FR-064, FR-065).
* visibility — five separate kinds, required provenance per kind, crawler requests cannot
  convert, no combined score, dashboard labels separate (FR-066, FR-067).
* governance — metric definitions audited; ML writes touch no brand/legal/approval/budget
  table; recommendations are advisory only.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Callable

from lexbrief.analytics import cohorts, events, ml, review, store, visibility
from lexbrief.storage.schema import initialize_schema

DEFAULT_NOW = "2026-12-18T02:30:00+00:00"

THRESHOLDS: dict[str, float] = {
    "event_tracking_accuracy": 1.0,
    "cohort_comparability_accuracy": 1.0,
    "report_traceability_accuracy": 1.0,
    "temporal_validation_accuracy": 1.0,
    "prediction_schema_accuracy": 1.0,
    "ai_visibility_separation_accuracy": 1.0,
    "governance_audit_accuracy": 1.0,
}

_CATEGORY_METRIC: dict[str, str] = {
    "events": "event_tracking_accuracy",
    "cohorts": "cohort_comparability_accuracy",
    "reports": "report_traceability_accuracy",
    "temporal": "temporal_validation_accuracy",
    "predictions": "prediction_schema_accuracy",
    "visibility": "ai_visibility_separation_accuracy",
    "governance": "governance_audit_accuracy",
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


def _expect_error(call: Callable[[], Any], code: str, *, error_type: type[BaseException] = Exception) -> tuple[bool, str]:
    try:
        call()
    except error_type as exc:  # noqa: PERF203 - deliberate probe
        actual = getattr(exc, "code", "")
        return actual == code, f"raised {type(exc).__name__} code={actual!r} ({exc})"
    except Exception as exc:  # pragma: no cover - wrong error type
        return False, f"unexpected {type(exc).__name__}: {exc}"
    return False, "no error raised"


def _scenario_events(conn: sqlite3.Connection, checks: _Checks) -> None:
    checks.start("events")
    checks.check("events", "v17_tables_present", events.EVENT_TYPES and True)
    chain = [
        ("topic_selected", "2026-12-01T08:00:00+00:00", {"content_id": "c1"}),
        ("dossier_created", "2026-12-01T08:10:00+00:00", {"content_id": "c1"}),
        ("dossier_verified", "2026-12-01T08:20:00+00:00", {"content_id": "c1"}),
        ("brief_created", "2026-12-01T08:30:00+00:00", {"content_id": "c1"}),
        ("draft_created", "2026-12-01T08:40:00+00:00", {"content_id": "c1"}),
        ("qc_passed", "2026-12-01T08:50:00+00:00", {"content_id": "c1"}),
        ("review_requested", "2026-12-01T09:00:00+00:00", {"content_id": "c1"}),
        ("review_approved", "2026-12-01T09:10:00+00:00", {"content_id": "c1"}),
        ("scheduled", "2026-12-01T09:20:00+00:00", {"content_id": "c1", "channel": "website"}),
        ("verified_published", "2026-12-01T09:30:00+00:00", {"content_id": "c1", "channel": "website"}),
    ]
    recorded = [
        events.record_event(conn, name, occurred_at=stamp, source="evaluation", now=DEFAULT_NOW, **kwargs)
        for name, stamp, kwargs in chain
    ]
    checks.check("events", "ten_events_recorded", len(recorded) == 10 and all(item["created"] for item in recorded))
    checks.check("events", "event_carries_section_14_3_fields", all(
        {"event_id", "occurred_at", "timezone", "brand", "content_id", "channel", "source", "schema_version"} <= set(item)
        for item in recorded
    ))
    complete = events.event_completeness(conn)
    checks.check(
        "events",
        "complete_log_reports_full_completeness",
        complete["total"] == 10 and complete["complete"] == 10 and complete["completeness_rate"] == 1.0,
        json.dumps({k: complete[k] for k in ("total", "complete", "completeness_rate")}),
    )
    checks.check(
        "events",
        "funnel_counts_follow_stages",
        complete["funnel"]["counts"]["topic_selected"] == 1
        and complete["funnel"]["counts"]["verified_published"] == 1
        and complete["funnel"]["dropoffs"][-1]["retention_rate"] == 1.0,
    )
    ok, detail = _expect_error(
        lambda: events.record_event(conn, "topic_selected", occurred_at="2026-12-01T08:00:00+00:00", content_id="c1", source="evaluation", detail={}),
        "duplicate_event",
        error_type=events.EventError,
    )
    checks.check("events", "duplicate_event_refused", ok, detail)
    ok, detail = _expect_error(
        lambda: events.record_event(conn, "website_page_viewed", occurred_at="2026-12-01T10:00:00+00:00", channel="website", detail={"email": "a@b.c"}),
        "personal_data",
        error_type=events.EventError,
    )
    checks.check("events", "personal_data_detail_refused", ok, detail)
    ok, detail = _expect_error(
        lambda: events.record_event(conn, "verified_published", occurred_at="2026-12-01T10:00:00+00:00", channel="website"),
        "content_id_required",
        error_type=events.EventError,
    )
    checks.check("events", "missing_content_id_refused", ok, detail)
    ok, detail = _expect_error(
        lambda: events.record_event(conn, "website_page_viewed", occurred_at="2026-12-01T10:00:00+00:00"),
        "channel_required",
        error_type=events.EventError,
    )
    checks.check("events", "missing_channel_refused", ok, detail)
    ok, detail = _expect_error(
        lambda: events.record_event(conn, "qc_failed", occurred_at="2026-12-01T10:00:00+00:00", content_id="c1"),
        "detail_required",
        error_type=events.EventError,
    )
    checks.check("events", "missing_required_detail_refused", ok, detail)
    ok, detail = _expect_error(
        lambda: events.record_event(conn, "topic_selected", occurred_at="2026-12-01 08:00:00", content_id="c2"),
        "timezone_required",
        error_type=events.EventError,
    )
    checks.check("events", "naive_timestamp_refused", ok, detail)
    blocked_update = False
    blocked_delete = False
    try:
        conn.execute("UPDATE analytics_events SET source = 'rewritten' WHERE event_type = 'topic_selected'")
    except sqlite3.IntegrityError as exc:
        blocked_update = "append-only" in str(exc)
    try:
        conn.execute("DELETE FROM analytics_events WHERE event_type = 'topic_selected'")
    except sqlite3.IntegrityError as exc:
        blocked_delete = "append-only" in str(exc)
    checks.check("events", "event_log_append_only", blocked_update and blocked_delete, f"update={blocked_update} delete={blocked_delete}")
    conn.execute(
        "INSERT INTO analytics_events (event_id, event_type, occurred_at, timezone, brand, schema_version, created_at) "
        "VALUES ('legacy-1', 'topic_discovered', '2026-12-01T07:00:00+00:00', '', '', '1', ?)",
        (DEFAULT_NOW,),
    )
    partial = events.event_completeness(conn)
    checks.check(
        "events",
        "incomplete_event_reported_with_missing_fields",
        partial["total"] == 11
        and partial["complete"] == 10
        and partial["incomplete"] == 1
        and "timezone" in partial["missing_required"].get("topic_discovered", [])
        and "brand" in partial["missing_required"].get("topic_discovered", []),
        json.dumps(partial["missing_required"]),
    )
    checks.check("events", "missing_cost_is_none", events.cost_for_content(conn, "c1")["cost_inr"] is None)
    conn.execute(
        "INSERT INTO budget_ledger (entry_id, month, provider, model, endpoint, workflow, parent_id, "
        "input_tokens, output_tokens, cached_tokens, usd, fx_rate, inr, price_id, created_at, detail_json) "
        "VALUES ('led-c1', '2026-12', 'openai', 'gpt-x', '', 'draft', 'c1', 1000, 500, 0, 0.15, 83.0, 12.45, 'p1', '2026-12-03T10:00:00+00:00', '{}')"
    )
    conn.execute(
        "INSERT INTO budget_ledger (entry_id, month, provider, model, endpoint, workflow, parent_id, "
        "input_tokens, output_tokens, cached_tokens, usd, fx_rate, inr, price_id, created_at, detail_json) "
        "VALUES ('led-c2', '2026-12', 'openai', 'gpt-x', '', 'draft', '', 100, 50, 0, 0.01, 83.0, 0.83, 'p1', '2026-12-03T10:05:00+00:00', '{\"content_id\": \"c1\"}')"
    )
    cost = events.cost_for_content(conn, "c1")
    checks.check(
        "events",
        "cost_traces_ledger_rows",
        cost["available"] and cost["entries"] == 2 and abs(cost["cost_inr"] - 13.28) < 1e-6 and "budget_ledger" in cost["sources"],
        json.dumps({k: cost[k] for k in ("entries", "cost_inr", "available")}),
    )
    checks.check("events", "unrelated_ledger_row_excluded", events.cost_for_content(conn, "c9")["cost_inr"] is None)
    cost_event = events.record_cost_event(
        conn, cost_inr=4.25, occurred_at="2026-12-03T11:00:00+00:00", content_id="c1", provider="openai", model="gpt-x"
    )
    checks.check("events", "cost_event_recorded", cost_event["event_type"] == "tool_model_call_cost" and cost_event["detail"]["cost_inr"] == 4.25)
    ok, detail = _expect_error(
        lambda: events.record_cost_event(conn, cost_inr=-1, occurred_at="2026-12-03T11:00:00+00:00"),
        "negative_cost",
        error_type=events.EventError,
    )
    checks.check("events", "negative_cost_refused", ok, detail)
    latency = events.stage_latency_hours(conn, "c1")
    checks.check("events", "latency_computed_from_timeline", latency["available"] and abs(latency["hours"] - 1.5) < 1e-6, json.dumps(latency))


def _scenario_cohorts(conn: sqlite3.Connection, checks: _Checks) -> None:
    checks.start("cohorts")
    for index in range(6):
        cid = f"b{index + 1}"
        cohorts.upsert_content_features(
            conn, cid, now=DEFAULT_NOW, topic="courts" if index < 2 else "policy",
            format="article", channel="website", published_day="2026-12-02",
        )
        store.record(conn, day="2026-12-02", metric="impressions", value=(index + 1) * 100, source="manual", platform="website", item_id=cid)
        store.record(conn, day="2026-12-02", metric="clicks", value=(index + 1) * 2, source="manual", platform="website", item_id=cid)
    for index in range(4):
        cid = f"n{index + 1}"
        cohorts.upsert_content_features(
            conn, cid, now=DEFAULT_NOW, topic="policy", format="newsletter", channel="website", published_day="2026-12-02"
        )
        store.record(conn, day="2026-12-02", metric="impressions", value=50, source="manual", platform="website", item_id=cid)
    cohorts.upsert_content_features(conn, "v1", now=DEFAULT_NOW, topic="video-topic", format="video", channel="youtube", published_day="2026-11-20")
    store.record(conn, day="2026-12-02", metric="impressions", value=1000, source="manual", platform="youtube", item_id="v1")
    cohorts.upsert_content_features(conn, "z1", now=DEFAULT_NOW, topic="policy", format="article", channel="website", published_day="2026-12-05")

    article = cohorts.cohort_baselines(conn, channel="website", format="article", metric="impressions")
    checks.check(
        "cohorts",
        "baseline_within_cohort_available",
        article["available"] and article["n"] == 6 and article["baseline"]["p50"] == 350.0 and article["baseline"]["mean"] == 350.0,
        json.dumps(article.get("baseline")),
    )
    newsletter = cohorts.cohort_baselines(conn, channel="website", format="newsletter", metric="impressions")
    checks.check(
        "cohorts",
        "small_cohort_is_insufficient_not_zero",
        newsletter["available"] is False and newsletter["reason"] == "insufficient_sample" and newsletter["baseline"] is None and newsletter["n"] == 4,
        json.dumps({k: newsletter[k] for k in ("available", "reason", "n")}),
    )
    top = cohorts.score_content(conn, "b6")
    reach = top["components"]["reach_percentile"]
    checks.check(
        "cohorts",
        "components_visible_and_percentile_within_cohort",
        reach["available"] and reach["raw"] == 600.0 and abs(reach["percentile"] - 91.6667) < 0.01 and abs(reach["shrunk"] - 72.7273) < 0.01,
        json.dumps(reach),
    )
    checks.check(
        "cohorts",
        "score_weighted_over_available_components",
        top["score"] is not None and 0 <= top["score"] <= 100 and top["weights_version"] == cohorts.WEIGHTS_VERSION
        and top["available_weight"] == 0.45 and "consumption_quality" in top["missing_components"]
        and "consumption_quality" not in {k for k, v in top["components"].items() if v["available"]},
        json.dumps({"score": top["score"], "weight": top["available_weight"], "missing": top["missing_components"]}),
    )
    missing_component = top["components"]["consumption_quality"]
    checks.check(
        "cohorts",
        "missing_component_stays_missing",
        missing_component["available"] is False and missing_component["raw"] is None and missing_component["missing_reason"] == "no_measurement",
        json.dumps(missing_component),
    )
    unmeasured = cohorts.score_content(conn, "z1")
    checks.check(
        "cohorts",
        "unmeasured_item_scores_none_not_zero",
        unmeasured["score"] is None and unmeasured["score_reason"] == "reach_percentile_missing"
        and unmeasured["components"]["reach_percentile"]["available"] is False,
        json.dumps({"score": unmeasured["score"], "reason": unmeasured["score_reason"]}),
    )
    comparison = cohorts.compare_within_cohort(conn, "b1", "b6")
    checks.check(
        "cohorts",
        "within_cohort_comparison_works",
        comparison["comparable"] and comparison["delta"] is not None and comparison["delta"] < 0,
        f"delta={comparison.get('delta')}",
    )
    ok, detail = _expect_error(
        lambda: cohorts.compare_within_cohort(conn, "b1", "v1"),
        "incomparable_cohorts",
        error_type=cohorts.CohortError,
    )
    checks.check("cohorts", "cross_cohort_comparison_refused", ok, detail)
    ok, detail = _expect_error(
        lambda: cohorts.score_content(conn, "not-there"),
        "missing_features",
        error_type=cohorts.CohortError,
    )
    checks.check("cohorts", "missing_features_refused", ok, detail)
    registered = cohorts.ensure_metric_definitions(conn, now=DEFAULT_NOW)
    names = {item["name"] for item in registered}
    checks.check(
        "cohorts",
        "section_14_5_definitions_registered",
        len(registered) == 10 and {"engagement_rate_by_reach", "newsletter_conversion", "correction_rate"} <= names,
        json.dumps(sorted(names)),
    )
    audit = cohorts.definition_audit(conn)
    checks.check("cohorts", "definition_audit_passes", audit["passed"], json.dumps(audit))
    ok, detail = _expect_error(
        lambda: cohorts.register_metric_definition(conn, name="bad", formula="", numerator="x", denominator="y"),
        "definition_incomplete",
        error_type=cohorts.CohortError,
    )
    checks.check("cohorts", "incomplete_definition_refused", ok, detail)
    ok, detail = _expect_error(
        lambda: cohorts.set_weights(conn, dict(cohorts.WEIGHTS), version="2", actor="analyst"),
        "owner_approval_required",
        error_type=cohorts.CohortError,
    )
    checks.check("cohorts", "weight_change_requires_owner", ok, detail)


def _seed_reports_data(conn: sqlite3.Connection) -> None:
    for index in range(6):
        cid = f"b{index + 1}"
        cohorts.upsert_content_features(
            conn, cid, now=DEFAULT_NOW, topic="courts" if index < 2 else "policy",
            format="article", channel="website", published_day="2026-12-02",
        )
        store.record(conn, day="2026-12-02", metric="impressions", value=(index + 1) * 100, source="manual", platform="website", item_id=cid)
        store.record(conn, day="2026-12-02", metric="clicks", value=(index + 1) * 2, source="manual", platform="website", item_id=cid)
    for index in range(4):
        cid = f"n{index + 1}"
        cohorts.upsert_content_features(
            conn, cid, now=DEFAULT_NOW, topic="policy", format="newsletter", channel="website", published_day="2026-12-02"
        )
        store.record(conn, day="2026-12-02", metric="impressions", value=50, source="manual", platform="website", item_id=cid)
    cohorts.upsert_content_features(conn, "v1", now=DEFAULT_NOW, topic="video-topic", format="video", channel="youtube", published_day="2026-11-20")
    cohorts.upsert_content_features(conn, "z1", now=DEFAULT_NOW, topic="policy", format="article", channel="website", published_day="2026-12-05")
    for index in range(2, 6):
        cid = f"y{index}"
        cohorts.upsert_content_features(
            conn, cid, now=DEFAULT_NOW, topic="video-topic", format="video", channel="youtube", published_day="2026-11-20"
        )
    conn.execute(
        "INSERT INTO budget_ledger (entry_id, month, provider, model, endpoint, workflow, parent_id, "
        "input_tokens, output_tokens, cached_tokens, usd, fx_rate, inr, price_id, created_at, detail_json) "
        "VALUES ('led-r1', '2026-12', 'openai', 'gpt-x', '', 'draft', 'b1', 1000, 500, 0, 0.15, 83.0, 12.5, 'p1', '2026-12-03T10:00:00+00:00', '{}')"
    )
    conn.execute(
        "INSERT INTO agent_runs (item_id, stage, agent, model, status, tokens_in, tokens_out, seconds, created_at) "
        "VALUES ('b1', 'research', 'researcher', 'deepseek-r1:latest', 'ok', 100, 50, 1.5, '2026-12-02T09:00:00+00:00')"
    )
    events.record_cost_event(
        conn, cost_inr=4.0, occurred_at="2026-12-03T11:00:00+00:00", content_id="b1", provider="openai", model="gpt-x", now=DEFAULT_NOW
    )


def _scenario_reports(conn: sqlite3.Connection, checks: _Checks) -> None:
    checks.start("reports")
    cohorts.ensure_metric_definitions(conn, now=DEFAULT_NOW)
    _seed_reports_data(conn)
    report = review.weekly_review(conn, period_start="2026-12-01", period_end="2026-12-07", now=DEFAULT_NOW)
    sections = report["sections"]
    topics_calc = sections["topics"]["calculation"]
    checks.check(
        "reports",
        "weekly_review_lists_topics_with_calculation",
        {"topic": "courts", "items": 2, "content_ids": ["b1", "b2"]} in sections["topics"]["rows"]
        and "content_features" in topics_calc["sources"] and topics_calc["n"] >= 10 and topics_calc["formula"],
        json.dumps(topics_calc),
    )
    formats_rows = {row["format"]: row["items"] for row in sections["formats"]["rows"]}
    checks.check(
        "reports",
        "weekly_review_formats_traceable",
        formats_rows.get("article", 0) >= 6 and "formula" in sections["formats"]["calculation"],
        json.dumps(formats_rows),
    )
    cost = sections["cost"]
    per_content = {row["content_id"]: row["cost_inr"] for row in cost["per_content"]}
    checks.check(
        "reports",
        "cost_rows_are_traceable_and_missing_is_none",
        cost["total_inr"] == 12.5 and cost["entries"] == 1 and cost["local_model_runs"] == 1
        and per_content.get("b1") == 12.5 and per_content.get("b2") is None
        and cost["cost_events"] == 1 and cost["cost_events_inr"] == 4.0,
        json.dumps({"total": cost["total_inr"], "b1": per_content.get("b1"), "b2": per_content.get("b2")}),
    )
    outcomes = sections["outcomes"]
    checks.check(
        "reports",
        "outcome_numbers_have_formula_and_source",
        "impressions" in outcomes["metrics"] and outcomes["metrics"]["impressions"]["observations"] > 0
        and "analytics_observations" in outcomes["calculation"]["sources"] and outcomes["calculation"]["formula"],
        json.dumps(outcomes["metrics"].get("impressions")),
    )
    markdown = review.render_review(report)
    checks.check("reports", "review_renders_with_calculations", "Calculation" in markdown and "Cost" in markdown and "courts" in markdown)
    generated = review.generate_recommendations(conn, period_start="2026-12-01", period_end="2026-12-07", minimum_n=5, now=DEFAULT_NOW)
    rule_keys = {(item["rule_key"], item["subject_key"]): item for item in generated["recommendations"]}
    youtube_rec = rule_keys.get(("collect_channel_measurement", "youtube"))
    checks.check(
        "reports",
        "recommendation_fires_with_explanation_evidence_sample",
        generated["advisory_only"] and generated["created"] >= 1 and youtube_rec is not None
        and "youtube" in youtube_rec["explanation"] and youtube_rec["sample_size"] == 5
        and youtube_rec["evidence"].get("formula") and youtube_rec["status"] == "open",
        json.dumps({"created": generated["created"], "keys": sorted(str(key) for key in rule_keys)}),
    )
    withheld = {(item["rule_key"], item["subject"]) for item in generated["withheld"]}
    checks.check(
        "reports",
        "small_sample_withheld_not_recommended",
        ("format_below_channel_median", "website/newsletter") in withheld
        and ("format_below_channel_median", "website/newsletter") not in rule_keys,
        json.dumps(sorted(str(item) for item in withheld)),
    )
    again = review.generate_recommendations(conn, period_start="2026-12-01", period_end="2026-12-07", minimum_n=5, now=DEFAULT_NOW)
    checks.check("reports", "recommendation_generation_idempotent", again["created"] == 0 and len(again["recommendations"]) == len(generated["recommendations"]))
    ok, detail = _expect_error(
        lambda: review.decide_recommendation(conn, youtube_rec["recommendation_id"], decision="accepted", actor=""),
        "actor_required",
        error_type=review.ReviewError,
    )
    checks.check("reports", "decision_requires_actor", ok, detail)
    ok, detail = _expect_error(
        lambda: review.decide_recommendation(conn, youtube_rec["recommendation_id"], decision="maybe", actor="owner"),
        "bad_decision",
        error_type=review.ReviewError,
    )
    checks.check("reports", "invalid_decision_refused", ok, detail)
    decided = review.decide_recommendation(conn, youtube_rec["recommendation_id"], decision="accepted", actor="owner", now=DEFAULT_NOW)
    checks.check(
        "reports",
        "owner_decision_recorded",
        decided["status"] == "accepted" and decided["decided_by"] == "owner" and decided["decided_at"] == DEFAULT_NOW,
    )
    ok, detail = _expect_error(
        lambda: review.decide_recommendation(conn, youtube_rec["recommendation_id"], decision="dismissed", actor="owner"),
        "already_decided",
        error_type=review.ReviewError,
    )
    checks.check("reports", "second_decision_refused", ok, detail)
    checks.check("reports", "metric_definition_audit_passes", review.metric_definition_audit(conn)["passed"])


def _training_rows(shift: int = 0) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index in range(30):
        day = f"2026-11-{index + 1:02d}" if index < 30 else "2026-12-01"
        freshness = float((index + shift) % 7)
        sources = float(2 + ((index + shift) % 5))
        novelty = round(0.1 + 0.03 * ((index + shift) % 10), 4)
        noise = ((index * 7 + shift) % 5) * 0.05
        target = round(10.0 + 2.0 * novelty + 0.5 * freshness + 0.3 * sources + noise, 4)
        rows.append(
            {
                "id": f"t{index + 1}",
                "day": day,
                "features": {"freshness_hours": freshness, "source_count": sources, "novelty": novelty},
                "target": target,
            }
        )
    return rows


def _scenario_temporal(conn: sqlite3.Connection, checks: _Checks) -> None:
    checks.start("temporal")
    rows = _training_rows()
    split = ml.chronological_split(rows)
    sizes = split["sizes"]
    checks.check(
        "temporal",
        "chronological_split_sizes_and_order",
        split["policy"] == "chronological" and sizes == {"train": 18, "validation": 6, "test": 6}
        and split["bounds"]["train_end"] <= split["bounds"]["validation_start"]
        and split["bounds"]["validation_end"] <= split["bounds"]["test_start"],
        json.dumps({"sizes": sizes, "bounds": split["bounds"]}),
    )
    split_results = ml.split_checks(split)
    checks.check("temporal", "split_checks_pass", all(item["passed"] for item in split_results), json.dumps(split_results))
    checks.check(
        "temporal",
        "split_rows_carry_no_shuffle",
        [row["day"] for row in split["train"]] == sorted(row["day"] for row in split["train"])
        and split["train"][0]["id"] == "t1" and split["test"][-1]["id"] == "t30",
    )
    leaky = ml.leakage_checks(["views", "freshness_hours"], split, "target")
    failed = {item["name"] for item in leaky if not item["passed"]}
    checks.check(
        "temporal",
        "leakage_checks_flag_future_metric",
        "no_future_metrics_in_features" in failed and "target_not_in_features" not in failed,
        json.dumps(sorted(failed)),
    )
    ok, detail = _expect_error(
        lambda: ml.train_model(conn, model_key="leaky", target="target", rows=[dict(row, features=dict(row["features"], views=10.0)) for row in rows], now=DEFAULT_NOW),
        "leakage",
        error_type=ml.MLError,
    )
    checks.check("temporal", "leaky_model_refused", ok, detail)
    ok, detail = _expect_error(
        lambda: ml.train_model(conn, model_key="short", target="target", rows=rows[:3]),
        "insufficient_sample",
        error_type=ml.MLError,
    )
    checks.check("temporal", "small_training_set_refused", ok, detail)
    ok, detail = _expect_error(
        lambda: ml.chronological_split([{"id": "x", "features": {}, "target": 1}] * 6),
        "day_required",
        error_type=ml.MLError,
    )
    checks.check("temporal", "missing_day_refused", ok, detail)
    trained = ml.train_model(
        conn,
        model_key="topic_reach",
        target="impressions_7d",
        rows=rows,
        training_dataset_version="ds-2026-11",
        now=DEFAULT_NOW,
    )
    model = trained["model"]
    evaluation = trained["evaluation"]
    metrics = model["metrics"]
    checks.check(
        "temporal",
        "model_stored_candidate_with_chronological_evaluation",
        model["status"] == "candidate" and model["model_type"] == "ridge_regression"
        and evaluation["split_policy"] == "chronological" and evaluation["passed"] is True
        and all(item["passed"] for item in evaluation["leakage_checks"]) and model["sample_size"] == 30,
        json.dumps({"status": model["status"], "checks": [item["name"] for item in evaluation["leakage_checks"]]}),
    )
    checks.check(
        "temporal",
        "baseline_reported_beside_fit",
        metrics["test"]["mae"] is not None and metrics["test_baseline"]["mae"] is not None
        and metrics["test"]["smape"] is not None and metrics["baseline_mae"] is not None
        and metrics["test"]["n"] == 6 and metrics["validation"]["n"] == 6,
        json.dumps({"test": metrics["test"], "baseline": metrics["test_baseline"]}),
    )
    checks.check(
        "temporal",
        "model_stores_provenance_fields",
        model["training_dataset_version"] == "ds-2026-11"
        and set(model["feature_schema"]) == {"freshness_hours", "source_count", "novelty"}
        and bool(model["train_start"] and model["train_end"] and model["validation_start"] and model["test_start"]),
        json.dumps({k: model[k] for k in ("train_start", "train_end", "test_start", "test_end")}),
    )
    checks.check(
        "temporal",
        "classifier_metrics_available",
        ml.precision_recall([True, True, False, False], [0.9, 0.4, 0.8, 0.1]) == {
            "tp": 1, "fp": 1, "fn": 1, "tn": 1, "precision": 0.5, "recall": 0.5
        }
        and 0.0 <= ml.calibration([True, False, True, False], [0.9, 0.2, 0.6, 0.1], bins=5)["ece"] <= 1.0
        and ml.mean_ndcg([(["a", "b", "c"], {"a": 3.0, "b": 2.0, "c": 1.0})], k=3) == 1.0,
        "precision/recall, calibration and nDCG@3 executed",
    )


def _scenario_predictions(conn: sqlite3.Connection, checks: _Checks) -> None:
    checks.start("predictions")
    key = "prediction_probe"
    trained = ml.train_model(conn, model_key=key, target="impressions_7d", rows=_training_rows(shift=3), now=DEFAULT_NOW)["model"]
    models = ml.list_models(conn, model_key=key)
    checks.check("predictions", "trained_model_found", len(models) == 1 and models[0]["model_id"] == trained["model_id"], f"models={len(models)}")
    model_id = models[0]["model_id"]
    ok, detail = _expect_error(
        lambda: ml.predict(conn, model_id, {"freshness_hours": 3.0, "source_count": 3.0, "novelty": 0.2}),
        "model_not_active",
        error_type=ml.MLError,
    )
    checks.check("predictions", "candidate_model_cannot_predict", ok, detail)
    ok, detail = _expect_error(
        lambda: ml.activate_model(conn, model_id, actor="analyst"),
        "owner_approval_required",
        error_type=ml.MLError,
    )
    checks.check("predictions", "activation_requires_owner", ok, detail)
    active = ml.activate_model(conn, model_id, actor="owner")
    checks.check("predictions", "owner_activates_model", active["status"] == "active" and active["activated_at"])
    prediction = ml.predict(
        conn,
        model_id,
        {"freshness_hours": 3.0, "source_count": 3.0, "novelty": 0.2},
        subject_id="topic-42",
        predicted_at="2026-12-18T02:00:00+00:00",
        now=DEFAULT_NOW,
    )
    checks.check(
        "predictions",
        "prediction_stores_confidence_sample_version_features",
        0.0 < prediction["confidence"] <= 1.0
        and prediction["sample_size"] == 30
        and prediction["model_version"] == 1 and prediction["model_key"] == key
        and prediction["features"] == {"freshness_hours": 3.0, "source_count": 3.0, "novelty": 0.2}
        and isinstance(prediction["value"].get("point"), float)
        and prediction["value"]["interval_low"] <= prediction["value"]["point"] <= prediction["value"]["interval_high"],
        json.dumps({"confidence": prediction["confidence"], "value": prediction["value"]}),
    )
    checks.check(
        "predictions",
        "prediction_explains_confidence_formula",
        "n/(n+20)" in prediction["explanation"] and key in prediction["explanation"] and "v1" in prediction["explanation"],
        prediction["explanation"],
    )
    ok, detail = _expect_error(
        lambda: ml.predict(conn, model_id, {"freshness_hours": 3.0}),
        "missing_feature",
        error_type=ml.MLError,
    )
    checks.check("predictions", "missing_feature_refused", ok, detail)
    second = ml.train_model(
        conn, model_key=key, target="impressions_7d", rows=_training_rows(shift=4), now=DEFAULT_NOW
    )["model"]
    checks.check("predictions", "second_version_auto_numbered", second["version"] == 2 and second["status"] == "candidate")
    ml.activate_model(conn, second["model_id"], actor="owner")
    statuses = {item["version"]: item["status"] for item in ml.list_models(conn, model_key=key)}
    checks.check("predictions", "activating_new_version_retires_old", statuses.get(1) == "retired" and statuses.get(2) == "active", json.dumps(statuses))
    ok, detail = _expect_error(
        lambda: ml.rollback_model(conn, key, 1, actor="analyst"),
        "owner_approval_required",
        error_type=ml.MLError,
    )
    checks.check("predictions", "rollback_requires_owner", ok, detail)
    rolled = ml.rollback_model(conn, key, 1, actor="owner")
    statuses = {item["version"]: item["status"] for item in ml.list_models(conn, model_key=key)}
    checks.check(
        "predictions",
        "owner_rollback_restores_previous_version",
        rolled["version"] == 1 and statuses.get(1) == "active" and statuses.get(2) == "rolled_back",
        json.dumps(statuses),
    )
    drift = ml.drift_report(conn, key)
    checks.check(
        "predictions",
        "drift_report_compares_feature_means",
        drift["model_key"] == key and drift["predictions"] >= 1 and set(drift["features"]) == {"freshness_hours", "source_count", "novelty"},
        json.dumps(drift["features"].get("freshness_hours")),
    )
    checks.check("predictions", "predictions_listed", len(ml.list_predictions(conn, model_key=key)) >= 1)


def _scenario_visibility(conn: sqlite3.Connection, checks: _Checks) -> None:
    checks.start("visibility")
    crawler = visibility.record_visibility_event(
        conn,
        "crawler_request",
        occurred_at="2026-12-10T01:00:00+00:00",
        surface="openai",
        provider="openai",
        url="https://mohiths.brief/a",
        user_agent="GPTBot/1.0",
        attribution_status="unverified",
        now=DEFAULT_NOW,
    )
    checks.check("visibility", "crawler_request_recorded", crawler["kind"] == "crawler_request" and crawler["converted"] is False)
    ok, detail = _expect_error(
        lambda: visibility.record_visibility_event(
            conn, "crawler_request", occurred_at="2026-12-10T01:05:00+00:00", user_agent="GPTBot/1.0", converted=True
        ),
        "crawler_request_cannot_convert",
        error_type=visibility.VisibilityError,
    )
    checks.check("visibility", "crawler_request_cannot_convert", ok, detail)
    verified = visibility.record_visibility_event(
        conn,
        "verified_crawler_identity",
        occurred_at="2026-12-10T01:10:00+00:00",
        surface="openai",
        provider="openai",
        user_agent="GPTBot/1.0",
        attribution_status="verified",
        detail={"verification_method": "reverse_dns"},
        now=DEFAULT_NOW,
    )
    checks.check("visibility", "verified_identity_recorded", verified["attribution_status"] == "verified" and verified["detail"]["verification_method"] == "reverse_dns")
    ok, detail = _expect_error(
        lambda: visibility.record_visibility_event(
            conn, "verified_crawler_identity", occurred_at="2026-12-10T01:15:00+00:00",
            user_agent="GPTBot/1.0", attribution_status="verified",
        ),
        "verification_method_required",
        error_type=visibility.VisibilityError,
    )
    checks.check("visibility", "verified_identity_needs_method", ok, detail)
    ok, detail = _expect_error(
        lambda: visibility.record_visibility_event(
            conn, "verified_crawler_identity", occurred_at="2026-12-10T01:16:00+00:00",
            user_agent="GPTBot/1.0", attribution_status="unverified", detail={"verification_method": "reverse_dns"},
        ),
        "attribution_required",
        error_type=visibility.VisibilityError,
    )
    checks.check("visibility", "verified_identity_needs_verified_status", ok, detail)
    synthetic = visibility.record_visibility_event(
        conn,
        "synthetic_citation_test",
        occurred_at="2026-12-10T02:00:00+00:00",
        surface="openai",
        provider="openai",
        model_version="gpt-5",
        prompt="Who reported the court hearing on environmental penalties?",
        locale="en-IN",
        output_ref="out-001",
        citations=["https://mohiths.brief/a"],
        reproducibility_limits="Non-deterministic model output; results vary by run and region.",
        attribution_status="unverified",
        now=DEFAULT_NOW,
    )
    checks.check("visibility", "synthetic_test_records_provenance", synthetic["prompt"] and synthetic["output_ref"] == "out-001" and synthetic["citations"] == ["https://mohiths.brief/a"] and synthetic["model_version"] == "gpt-5")
    for missing_field, code in (
        ("output_ref", "output_ref_required"),
        ("reproducibility_limits", "reproducibility_limits_required"),
        ("provider", "provider_required"),
        ("prompt", "prompt_required"),
    ):
        kwargs = {
            "occurred_at": "2026-12-10T02:10:00+00:00",
            "surface": "openai",
            "provider": "openai",
            "prompt": "p",
            "output_ref": "o",
            "reproducibility_limits": "limits",
        }
        kwargs[missing_field] = ""
        ok, detail = _expect_error(
            lambda kwargs=kwargs: visibility.record_visibility_event(conn, "synthetic_citation_test", **kwargs),
            code,
            error_type=visibility.VisibilityError,
        )
        checks.check("visibility", f"synthetic_requires_{missing_field}", ok, detail)
    referral = visibility.record_visibility_event(
        conn,
        "ai_referral_visit",
        occurred_at="2026-12-10T03:00:00+00:00",
        surface="chatgpt",
        attribution_status="claimed",
        session_id="sess-1",
        now=DEFAULT_NOW,
    )
    checks.check("visibility", "referral_visit_recorded", referral["surface"] == "chatgpt" and referral["attribution_status"] == "claimed")
    ok, detail = _expect_error(
        lambda: visibility.record_visibility_event(
            conn, "ai_referral_visit", occurred_at="2026-12-10T03:05:00+00:00", surface="chatgpt", attribution_status="unknown"
        ),
        "attribution_required",
        error_type=visibility.VisibilityError,
    )
    checks.check("visibility", "referral_needs_attribution", ok, detail)
    conversion = visibility.record_visibility_event(
        conn,
        "conversion_repeat",
        occurred_at="2026-12-10T03:30:00+00:00",
        surface="chatgpt",
        attribution_status="claimed",
        session_id="sess-1",
        converted=True,
        now=DEFAULT_NOW,
    )
    checks.check("visibility", "conversion_recorded", conversion["converted"] is True and conversion["session_id"] == "sess-1")
    ok, detail = _expect_error(
        lambda: visibility.record_visibility_event(
            conn, "conversion_repeat", occurred_at="2026-12-10T03:35:00+00:00", surface="chatgpt", converted=True
        ),
        "session_id_required",
        error_type=visibility.VisibilityError,
    )
    checks.check("visibility", "conversion_needs_session", ok, detail)
    ok, detail = _expect_error(
        lambda: visibility.record_visibility_event(conn, "combined_score", occurred_at="2026-12-10T04:00:00+00:00"),
        "unknown_kind",
        error_type=visibility.VisibilityError,
    )
    checks.check("visibility", "unknown_kind_refused", ok, detail)
    summary = visibility.visibility_summary(conn)
    counts = {kind: bucket["count"] for kind, bucket in summary["kinds"].items()}
    checks.check(
        "visibility",
        "five_kinds_counted_separately",
        counts == {
            "crawler_request": 1,
            "verified_crawler_identity": 1,
            "synthetic_citation_test": 1,
            "ai_referral_visit": 1,
            "conversion_repeat": 1,
        },
        json.dumps(counts),
    )
    checks.check(
        "visibility",
        "no_combined_visibility_score",
        summary["combined_score"] is None and "combined_score_reason" in summary and "score" not in summary,
    )
    labels = summary["labels"]
    checks.check(
        "visibility",
        "dashboard_labels_separate_and_distinct",
        len(labels) == 5 and all(item["separate"] for item in labels) and len({item["label"] for item in labels}) == 5
        and all(item["meaning"] for item in labels),
    )
    checks.check(
        "visibility",
        "synthetic_reports_citation_rate",
        summary["kinds"]["synthetic_citation_test"]["citation_rate"] == 1.0
        and summary["kinds"]["synthetic_citation_test"]["tests_with_citation"] == 1
        and summary["kinds"]["conversion_repeat"]["converted"] == 1,
    )
    audit = visibility.audit_separation(summary)
    checks.check("visibility", "separation_audit_passes", audit["passed"], json.dumps(audit))


def _sensitive_counts(conn: sqlite3.Connection) -> dict[str, int]:
    names = [
        str(row["name"])
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        if any(token in str(row["name"]) for token in ("brand", "legal", "approval", "budget", "policy"))
    ]
    counts: dict[str, int] = {}
    for name in sorted(names):
        counts[name] = int(conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0])
    return counts


def _scenario_governance(conn: sqlite3.Connection, checks: _Checks) -> None:
    checks.start("governance")
    cohorts.ensure_metric_definitions(conn, now=DEFAULT_NOW)
    audit = review.metric_definition_audit(conn)
    checks.check(
        "governance",
        "metric_definitions_complete_and_no_universal_score",
        audit["passed"] and audit["definitions"] >= 10 and not audit["universal_scores"],
        json.dumps(audit),
    )
    summary = visibility.visibility_summary(conn)
    checks.check(
        "governance",
        "visibility_summary_has_no_score_key",
        summary["combined_score"] is None and visibility.audit_separation(summary)["passed"],
    )
    _seed_reports_data(conn)
    generated = review.generate_recommendations(conn, period_start="2026-12-01", period_end="2026-12-07", minimum_n=5, now=DEFAULT_NOW)
    target_rec = generated["recommendations"][0]
    review.decide_recommendation(conn, target_rec["recommendation_id"], decision="accepted", actor="owner", now=DEFAULT_NOW)
    before = _sensitive_counts(conn)
    trained = ml.train_model(
        conn, model_key="governance_probe", target="impressions_7d", rows=_training_rows(shift=2), now=DEFAULT_NOW
    )["model"]
    ml.activate_model(conn, trained["model_id"], actor="owner")
    ml.predict(
        conn,
        trained["model_id"],
        {"freshness_hours": 2.0, "source_count": 2.0, "novelty": 0.15},
        subject_id="probe-1",
        predicted_at="2026-12-18T02:10:00+00:00",
        now=DEFAULT_NOW,
    )
    regenerated = review.generate_recommendations(conn, period_start="2026-12-01", period_end="2026-12-07", minimum_n=5, now=DEFAULT_NOW)
    after = _sensitive_counts(conn)
    checks.check(
        "governance",
        "ml_and_recommendations_leave_sensitive_tables_untouched",
        before == after and bool(before),
        f"before={before} after={after}",
    )
    checks.check(
        "governance",
        "recommendations_are_advisory_only",
        generated["advisory_only"] is True and regenerated["advisory_only"] is True,
    )
    open_recs = review.list_recommendations(conn, status="open")
    accepted = review.list_recommendations(conn, status="accepted")
    checks.check(
        "governance",
        "recommendation_decisions_persisted",
        any(item["decided_by"] == "owner" for item in accepted)
        and all(item["status"] in ("open", "accepted", "dismissed") for item in review.list_recommendations(conn)),
        f"open={len(open_recs)} accepted={len(accepted)}",
    )
    evaluations = ml.list_evaluations(conn)
    checks.check(
        "governance",
        "all_evaluations_chronological",
        bool(evaluations) and all(item["split_policy"] == "chronological" for item in evaluations),
        f"evaluations={len(evaluations)}",
    )
    models = ml.list_models(conn)
    checks.check(
        "governance",
        "model_statuses_governed",
        bool(models) and all(item["status"] in ("candidate", "active", "retired", "rolled_back") for item in models)
        and sum(1 for item in models if item["model_key"] == "governance_probe" and item["status"] == "active") == 1,
        json.dumps({item["model_key"]: item["status"] for item in models}),
    )
    drift = ml.drift_report(conn, "governance_probe")
    checks.check("governance", "drift_monitoring_available", str(drift["model_key"]) == "governance_probe" and isinstance(drift["drifted_features"], list))


def _run(connection: sqlite3.Connection, write_evidence: str | Path | None) -> dict[str, Any]:
    del connection  # each scenario runs on its own in-memory database
    checks = _Checks()
    scenarios: list[tuple[str, str, Callable[[sqlite3.Connection, _Checks], None]]] = [
        ("events", "events", _scenario_events),
        ("cohorts", "cohorts", _scenario_cohorts),
        ("reports", "reports", _scenario_reports),
        ("temporal", "temporal", _scenario_temporal),
        ("predictions", "predictions", _scenario_predictions),
        ("visibility", "visibility", _scenario_visibility),
        ("governance", "governance", _scenario_governance),
    ]
    connections: list[sqlite3.Connection] = []
    try:
        for scenario_id, category, runner in scenarios:
            scenario_conn = _new_connection()
            connections.append(scenario_conn)
            try:
                runner(scenario_conn, checks)
            except Exception as exc:  # noqa: BLE001 - a crashing scenario is a failed check
                checks.start(scenario_id)
                checks.check(category, "scenario_completed", False, f"{type(exc).__name__}: {exc}")

        metrics: dict[str, float] = {}
        for category, metric_name in _CATEGORY_METRIC.items():
            entries = [entry for entry in checks.entries if entry["category"] == category]
            passed_entries = [entry for entry in entries if entry["passed"]]
            metrics[metric_name] = round(len(passed_entries) / len(entries), 4) if entries else 0.0
        failed_metrics = sorted(name for name, value in metrics.items() if value < THRESHOLDS.get(name, 1.0))
        failed_checks = sorted(entry["check"] for entry in checks.entries if not entry["passed"])
        scenario_rows = [
            {
                "id": scenario_id,
                "checks": sum(1 for entry in checks.entries if entry["scenario"] == scenario_id),
                "passed": not checks.scenario_failures.get(scenario_id),
                "failed_checks": sorted(checks.scenario_failures.get(scenario_id) or []),
            }
            for scenario_id in checks.scenario_order
        ]
        passed = not failed_metrics and not failed_checks and all(item["passed"] for item in scenario_rows)

        corpus_tables = (
            "analytics_events",
            "content_features",
            "metric_definitions",
            "analytics_recommendations",
            "ml_models",
            "ml_evaluations",
            "ml_predictions",
            "ai_visibility_events",
            "analytics_observations",
        )

        def _count(table: str) -> int:
            total = 0
            for item in connections:
                total += int(item.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            return total

        quick = {
            str(item.execute("PRAGMA quick_check").fetchone()[0]) for item in connections
        }
        db_check = "ok" if quick == {"ok"} else ",".join(sorted(quick))
        result: dict[str, Any] = {
            "generated_at": DEFAULT_NOW,
            "evaluation": "analytics_ml",
            "passed": passed,
            "failed_metrics": failed_metrics,
            "failed_checks": failed_checks,
            "metrics": metrics,
            "thresholds": THRESHOLDS,
            "checks": {entry["check"]: entry["passed"] for entry in checks.entries},
            "check_details": [
                {key: entry[key] for key in ("check", "scenario", "passed", "detail")}
                for entry in checks.entries
                if not entry["passed"]
            ],
            "scenarios": scenario_rows,
            "corpus": {table: _count(table) for table in corpus_tables},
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
        for item in connections:
            item.close()


def run_evaluation(*, write_evidence: str | Path | None = None) -> dict[str, Any]:
    """Run the deterministic analytics-and-ML evaluation and return the evidence dict."""
    connection = _new_connection()
    try:
        return _run(connection, write_evidence)
    finally:
        connection.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic analytics and ML evaluation (R9)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="write the evidence JSON to this path")
    args = parser.parse_args(argv)
    result = run_evaluation(write_evidence=args.out)
    if args.json:
        print(json.dumps(result, sort_keys=True, ensure_ascii=False))
    else:
        print("[r9-eval] Analytics and ML: events, cohorts, reports, temporal validation,")
        print("           predictions, AI visibility separation and governance")
        for name, value in sorted(result["metrics"].items()):
            floor = result["thresholds"].get(name, 0.0)
            mark = "ok" if value >= floor else "FAIL"
            print(f"  {name:36s} {value:8.4f} (floor {floor}) {mark}")
        for scenario in result["scenarios"]:
            mark = "ok" if scenario["passed"] else "FAIL"
            print(f"  scenario {scenario['id']:12s} {scenario['checks']:3d} checks {mark}")
        if result["failed_checks"]:
            print("  failed checks: " + ", ".join(result["failed_checks"]))
        for detail in result["check_details"]:
            print(f"    detail {detail['check']}: {detail['detail']}")
        print(f"  passed={result['passed']} failed_metrics={result['failed_metrics']}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
