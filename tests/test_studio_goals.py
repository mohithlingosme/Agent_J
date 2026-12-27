"""Phase 7 module tests: goals (MB7-01), measurements (MB7-02), comparisons (MB7-03),
experiments (MB7-04).

Everything runs against a throwaway in-memory database. What is pinned here:

* a goal needs a measurement source and never ships with invented numbers;
* a missing metric stays ``None`` through every layer, and zero is only a measured value;
* derived figures need a stated formula; provenance (method, period, retrieved_at) is stored;
* the comparison gate withholds below ``minimum_n``, below two pieces, or manual-only data,
  keeping the numbers and the reason beside it, and never recommends unattributed rows;
* attribution reads the stored script envelope / campaign rows / frozen approvals;
* experiments validate against the format, platform and metric allow-lists and keep a history.
"""

from __future__ import annotations

import json

import pytest

from lexbrief.analytics import store as analytics_store
from lexbrief.storage.repo import connect
from lexbrief.studio import audit, experiments, goals, performance

NOW = "2026-12-16T09:00:00+00:00"


@pytest.fixture
def conn():
    connection = connect(":memory:")
    try:
        yield connection
    finally:
        connection.close()


def _goal(conn, **overrides):
    payload = {
        "title": "Grow the newsletter",
        "measurement_source": "newsletter platform subscriber export, first of each month",
        "goal_type": "outcome",
        "scope": "newsletter",
        "metric": "newsletter_subscribers",
        "unit": "subscribers",
        "baseline_value": 0,
        "target_value": 1000,
        "deadline": "2027-03-31",
        "now": NOW,
    }
    payload.update(overrides)
    return goals.create_goal(conn, **payload)


def _item(conn, item_id, *, fmt="", campaign_id="", kind="video_script", what_happened=None):
    envelope = what_happened
    if envelope is None:
        envelope = {
            "format": fmt,
            "payload": {},
            "generated_from": {"campaign_id": campaign_id} if campaign_id else {},
        }
    conn.execute(
        "INSERT INTO content_items (item_id, kind, state, current_version, title, created_at,"
        " updated_at) VALUES (?, ?, 'approved', 1, ?, ?, ?)",
        (item_id, kind, item_id, NOW, NOW),
    )
    conn.execute(
        "INSERT INTO content_versions (item_id, version, state, what_happened, prompt_version,"
        " created_at) VALUES (?, 1, 'approved', ?, ?, ?)",
        (
            item_id,
            json.dumps(envelope) if isinstance(envelope, dict) else str(envelope),
            f"formats-v1:{fmt}" if fmt else "",
            NOW,
        ),
    )
    conn.commit()


def _campaign(conn, campaign_id, *, title, pillar_slug):
    conn.execute(
        "INSERT INTO campaigns (campaign_id, title, pillar_slug, state, created_at, updated_at)"
        " VALUES (?, ?, ?, 'DISCOVERED', ?, ?)",
        (campaign_id, title, pillar_slug, NOW, NOW),
    )
    conn.commit()


def _obs(conn, *, day, metric, value, platform, item_id="", source="api"):
    return analytics_store.record(
        conn,
        day=day,
        metric=metric,
        value=value,
        source=source,
        platform=platform,
        item_id=item_id,
    )


# -- MB7-01 goals -------------------------------------------------------------


def test_goals_start_empty_and_a_goal_without_a_measurement_source_is_rejected(conn):
    assert goals.list_goals(conn) == []
    assert goals.goal_summary(conn)["total"] == 0
    with pytest.raises(goals.GoalError) as excinfo:
        goals.create_goal(
            conn, title="No source", metric="newsletter_subscribers", measurement_source=""
        )
    assert excinfo.value.errors[0]["field"] == "measurement_source"
    assert "measurement source" in str(excinfo.value)
    with pytest.raises(goals.GoalError) as excinfo:
        goals.create_goal(conn, title="", measurement_source="manual count")
    assert excinfo.value.errors[0]["field"] == "title"
    with pytest.raises(goals.GoalError):
        _goal(conn, goal_type="wish")
    with pytest.raises(goals.GoalError):
        _goal(conn, metric="")
    assert goals.list_goals(conn) == []


def test_a_new_goal_ships_unset_with_no_invented_numbers(conn):
    goal = goals.create_goal(
        conn,
        title="Publish 24 dossiers",
        measurement_source="studio dossier register",
        goal_type="operational",
        scope="production",
        metric="dossiers_completed",
        unit="dossiers",
        deadline="2027-03-31",
        now=NOW,
    )
    assert goal["baseline_value"] is None
    assert goal["target_value"] is None
    assert goal["current_value"] is None
    assert goal["status"] == "unset"
    assert goal["progress_pct"] is None
    assert goal["source_status"] == "unset"
    assert goal["is_demo"] is False
    assert goal["history"][0]["action"] == "created"
    assert "no target value" in goal["status_reason"]
    assert goal["measurements"] == []


def test_demo_labelled_goal_is_flagged_and_can_be_hidden(conn):
    demo = _goal(conn, title="Demo goal", is_demo=True)
    assert demo["is_demo"] is True
    assert "Demo-labelled" in demo["detail"]["demo_note"]
    real = _goal(conn, title="Real goal", is_demo="false")
    assert real["is_demo"] is False
    assert [g["goal_id"] for g in goals.list_goals(conn, include_demo=False)] == [real["goal_id"]]


def test_status_derivation_covers_on_track_at_risk_achieved_missed_and_in_progress(conn):
    created = "2026-01-01T00:00:00+00:00"
    goal = _goal(
        conn,
        title="Reach 1000 subscribers",
        baseline_value=0,
        target_value=1000,
        deadline="2026-12-31",
        now=created,
    )
    halfway = "2026-06-01T00:00:00+00:00"
    result = goals.record_measurement(conn, goal["goal_id"], value=500, method="manual", now=halfway)
    assert result["goal"]["status"] == "on_track"
    assert result["goal"]["progress_pct"] == 50.0
    assert result["goal"]["expected_pct"] is not None
    assert result["goal"]["current_value"] == 500.0

    later = "2026-09-01T00:00:00+00:00"
    result = goals.record_measurement(
        conn, goal["goal_id"], value=520, method="manual", retrieved_at=later, now=later
    )
    assert result["goal"]["status"] == "at_risk"

    achieved = goals.record_measurement(
        conn, goal["goal_id"], value=1200, method="manual", retrieved_at="2026-10-01T00:00:00+00:00",
        now="2026-10-01T00:00:00+00:00",
    )
    assert achieved["goal"]["status"] == "achieved"
    assert achieved["goal"]["progress_pct"] == 120.0

    missed_goal = _goal(conn, title="Miss me", baseline_value=0, target_value=1000,
                        deadline="2026-12-31", now=created)
    missed = goals.record_measurement(
        conn, missed_goal["goal_id"], value=10, method="manual",
        retrieved_at="2027-01-05T00:00:00+00:00", now="2027-01-05T00:00:00+00:00",
    )
    assert missed["goal"]["status"] == "missed"

    no_deadline = _goal(conn, title="No deadline", baseline_value=0, target_value=100,
                        deadline="", now=created)
    progress = goals.record_measurement(conn, no_deadline["goal_id"], value=10, now=halfway)
    assert progress["goal"]["status"] == "in_progress"
    assert progress["goal"]["progress_pct"] == 10.0


def test_goal_update_records_history_audits_and_delete_cascades(conn):
    goal = _goal(conn)
    before = len(goal["history"])
    updated = goals.update_goal(conn, goal["goal_id"], target_value=1500, owner="mohith", now=NOW)
    assert updated["target_value"] == 1500.0
    assert updated["owner"] == "mohith"
    assert len(updated["history"]) == before + 1
    entry = updated["history"][-1]
    assert entry["action"] == "updated"
    assert entry["changes"]["target_value"] == {"from": 1000.0, "to": 1500.0}
    with pytest.raises(goals.GoalError):
        goals.update_goal(conn, goal["goal_id"], target_value=1500.0)
    with pytest.raises(goals.GoalError):
        goals.update_goal(conn, goal["goal_id"], title="x", measurement_source="")
    with pytest.raises(goals.GoalError) as excinfo:
        goals.get_goal(conn, "goal_missing")
    assert excinfo.value.code == "not_found"

    goals.record_measurement(conn, goal["goal_id"], value=10, now=NOW)
    summary = goals.goal_summary(conn)
    assert summary["total"] == 1
    assert summary["by_type"]["outcome"] == 1
    assert summary["measured"] == 1

    deleted = goals.delete_goal(conn, goal["goal_id"])
    assert deleted == {"deleted": True, "goal_id": goal["goal_id"], "measurements_deleted": 1}
    assert goals.list_goals(conn) == []
    assert conn.execute("SELECT COUNT(*) FROM goal_measurements").fetchone()[0] == 0
    actions = [entry["action"] for entry in audit.recent(conn, limit=50)]
    assert "goals.goal.created" in actions
    assert "goals.goal.updated" in actions
    assert "goals.measurement.recorded" in actions
    assert "goals.goal.deleted" in actions
    assert audit.verify_chain(conn)["ok"] is True


# -- MB7-02 measurements -------------------------------------------------------


def test_measurement_methods_and_formula_rules(conn):
    derived = _goal(conn, title="Engagement rate", metric="engagement_rate", unit="ratio",
                    target_value=0.05, baseline_value=0.02)
    with pytest.raises(goals.GoalError) as excinfo:
        goals.record_measurement(conn, derived["goal_id"], value=0.03, method="api", now=NOW)
    assert excinfo.value.errors[0]["field"] == "formula"
    result = goals.record_measurement(
        conn,
        derived["goal_id"],
        value=0.03,
        method="api",
        formula="(likes + comments + shares + saves) / reach",
        source_ref="instagram insights export 2026-12-15",
        now=NOW,
    )
    assert result["measurement"]["formula"] == "(likes + comments + shares + saves) / reach"
    assert result["measurement"]["method"] == "api"
    assert result["goal"]["source_status"] == "api"
    with pytest.raises(goals.GoalError) as excinfo:
        goals.record_measurement(conn, derived["goal_id"], value=1, method="guess", now=NOW)
    assert excinfo.value.errors[0]["field"] == "method"
    for method in ("manual", "imported"):
        goals.record_measurement(
            conn, derived["goal_id"], value=0.031, method=method,
            formula="(likes + comments) / reach", retrieved_at=f"2026-12-16T0{len(method)}:00:00Z",
            now=f"2026-12-16T0{len(method)}:30:00+00:00",
        )
    assert len(goals.list_measurements(conn, derived["goal_id"])) == 3


def test_period_validation_and_retrieved_at_normalisation(conn):
    goal = _goal(conn)
    with pytest.raises(goals.GoalError):
        goals.record_measurement(conn, goal["goal_id"], value=1, period_start="2026-12-01", now=NOW)
    with pytest.raises(goals.GoalError):
        goals.record_measurement(
            conn, goal["goal_id"], value=1, period_start="2026-12-10",
            period_end="2026-12-01", now=NOW,
        )
    with pytest.raises(goals.GoalError):
        goals.record_measurement(conn, goal["goal_id"], value=1, retrieved_at="yesterday", now=NOW)
    result = goals.record_measurement(
        conn,
        goal["goal_id"],
        value=120,
        method="imported",
        period_start="2026-12-01",
        period_end="2026-12-15",
        retrieved_at="2026-12-15T10:00:00Z",
        source_ref="substack-export-2026-12-15.csv",
        now=NOW,
    )
    measurement = result["measurement"]
    assert measurement["retrieved_at"] == "2026-12-15T10:00:00+00:00"
    assert measurement["period_start"] == "2026-12-01"
    assert measurement["period_end"] == "2026-12-15"
    assert measurement["method"] == "imported"
    with pytest.raises(goals.GoalError) as excinfo:
        goals.record_measurement(
            conn,
            goal["goal_id"],
            value=120,
            method="imported",
            period_start="2026-12-01",
            period_end="2026-12-15",
            retrieved_at="2026-12-15T10:00:00Z",
            now=NOW,
        )
    assert excinfo.value.code == "conflict"


def test_missing_stays_missing_and_zero_is_only_a_measured_value(conn):
    goal = _goal(conn, metric="views", unit="views", title="Views on YouTube")
    assert goal["current_value"] is None
    assert goal["status"] == "unset"

    missing = goals.record_from_analytics(conn, goal["goal_id"], platform="youtube", now=NOW)
    assert missing["recorded"] is False
    assert missing["missing"] is True
    assert "nothing was written" in missing["reason"]
    assert missing["goal"]["current_value"] is None
    assert missing["goal"]["status"] == "unset"
    assert goals.list_measurements(conn, goal["goal_id"]) == []

    with pytest.raises(goals.GoalError) as excinfo:
        goals.record_measurement(conn, goal["goal_id"], value="", now=NOW)
    assert "never recorded as zero" in str(excinfo.value)
    with pytest.raises(goals.GoalError):
        goals.record_measurement(conn, goal["goal_id"], value=None, now=NOW)
    with pytest.raises(goals.GoalError):
        goals.record_measurement(conn, goal["goal_id"], value=float("nan"), now=NOW)

    zero = goals.record_measurement(conn, goal["goal_id"], value=0, method="api", now=NOW)
    assert zero["goal"]["current_value"] == 0.0
    assert zero["goal"]["status"] != "unset"
    assert len(goals.list_measurements(conn, goal["goal_id"])) == 1


def test_record_from_analytics_sums_counts_keeps_provenance_and_ignores_backfill(conn):
    goal = _goal(conn, metric="views", unit="views", title="Views on YouTube")
    _obs(conn, day="2026-12-10", metric="views", value=100, platform="youtube", item_id="it_1")
    _obs(conn, day="2026-12-11", metric="views", value=150, platform="youtube", item_id="it_2")

    result = goals.record_from_analytics(
        conn, goal["goal_id"], platform="youtube", now="2026-12-16T10:00:00+00:00"
    )
    assert result["recorded"] is True
    assert result["missing"] is False
    assert result["aggregation"] == "sum"
    assert result["n"] == 2
    assert result["sources"] == ["api"]
    measurement = result["measurement"]
    assert measurement["value"] == 250.0
    assert measurement["method"] == "api"
    assert measurement["period_start"] == "2026-12-10"
    assert measurement["period_end"] == "2026-12-11"
    assert measurement["source_ref"] == "analytics_observations:views:youtube"
    assert "sum of 2 stored views observation(s)" in measurement["formula"]
    assert result["goal"]["current_value"] == 250.0
    assert result["goal"]["source_status"] == "api"

    backfill = goals.record_measurement(
        conn,
        goal["goal_id"],
        value=5,
        method="manual",
        retrieved_at="2026-12-01T00:00:00+00:00",
        now="2026-12-16T11:00:00+00:00",
    )
    assert backfill["applied_to_current"] is False
    assert backfill["goal"]["current_value"] == 250.0
    assert backfill["goal"]["history"][-1]["applied_to_current"] is False

    mixed_goal = _goal(conn, metric="clicks", unit="clicks", title="Clicks")
    _obs(conn, day="2026-12-10", metric="clicks", value=7, platform="website", item_id="it_1")
    _obs(conn, day="2026-12-11", metric="clicks", value=3, platform="website", item_id="it_2",
         source="manual")
    with pytest.raises(goals.GoalError) as excinfo:
        goals.record_from_analytics(conn, mixed_goal["goal_id"], platform="website", now=NOW)
    assert excinfo.value.code == "conflict"
    assert "mix sources" in str(excinfo.value)
    assert goals.list_measurements(conn, mixed_goal["goal_id"]) == []
    assert goals.get_goal(conn, mixed_goal["goal_id"])["current_value"] is None

    ratio_goal = _goal(
        conn,
        metric="average_view_duration_seconds",
        unit="seconds",
        title="Average view duration",
        target_value=60,
        baseline_value=30,
    )
    _obs(conn, day="2026-12-10", metric="average_view_duration_seconds", value=40,
         platform="youtube", item_id="it_1")
    _obs(conn, day="2026-12-11", metric="average_view_duration_seconds", value=60,
         platform="youtube", item_id="it_2")
    averaged = goals.record_from_analytics(conn, ratio_goal["goal_id"], now=NOW)
    assert averaged["aggregation"] == "mean"
    assert averaged["measurement"]["value"] == 50.0

    bad = _goal(conn, metric="newsletter_subscribers", title="Subs")
    with pytest.raises(goals.GoalError) as excinfo:
        goals.record_from_analytics(conn, bad["goal_id"], now=NOW)
    assert excinfo.value.errors[0]["field"] == "metric"
    assert "analytics allow-list" in str(excinfo.value)
    assert audit.verify_chain(conn)["ok"] is True


# -- MB7-04 experiments --------------------------------------------------------


def test_experiment_create_validates_against_the_allow_lists(conn):
    assert experiments.list_experiments(conn) == []
    created = experiments.create_experiment(
        conn,
        name="Shorts versus documentary",
        hypothesis="Shorter scripts finish more views per piece within four weeks",
        pillar_slug="ai-technology",
        format="youtube_shorts",
        platform="youtube",
        metric="views",
        minimum_n=4,
        variant_a="youtube_shorts",
        variant_b="youtube_documentary",
        now=NOW,
    )
    assert created["status"] == "planned"
    assert created["status_label"] == "Planned"
    assert created["minimum_n"] == 4
    assert len(created["history"]) == 1
    assert created["history"][0]["action"] == "created"
    for overrides, field in (
        ({"format": "reel"}, "format"),
        ({"platform": "tiktok"}, "platform"),
        ({"metric": "views_total"}, "metric"),
        ({"minimum_n": 0}, "minimum_n"),
        ({"status": "published"}, "status"),
        ({"name": "   "}, "name"),
        ({"pillar_slug": "Not A Slug"}, "pillar_slug"),
    ):
        payload = {
            "name": "Valid name",
            "format": "youtube_shorts",
            "platform": "youtube",
            "metric": "views",
        }
        payload.update(overrides)
        with pytest.raises(experiments.ExperimentError) as excinfo:
            experiments.create_experiment(conn, now=NOW, **payload)
        assert excinfo.value.errors[0]["field"] == field, overrides
    assert len(experiments.list_experiments(conn)) == 1


def test_experiment_update_histories_status_dates_and_delete(conn):
    created = experiments.create_experiment(
        conn,
        name="Carousel versus single image",
        format="instagram_carousel",
        platform="instagram",
        metric="reach",
        minimum_n=3,
        now=NOW,
    )
    started = experiments.update_experiment(
        conn, created["experiment_id"], status="running", now="2026-12-17T08:00:00+00:00"
    )
    assert started["status"] == "running"
    assert started["started_at"] == "2026-12-17"
    assert started["history"][-1]["status_transition"] == {"from": "planned", "to": "running"}
    assert "status" in started["history"][-1]["changes"]
    with pytest.raises(experiments.ExperimentError) as excinfo:
        experiments.update_experiment(conn, created["experiment_id"], status="running")
    assert excinfo.value.errors[0]["field"] == "changes"
    with pytest.raises(experiments.ExperimentError) as excinfo:
        experiments.update_experiment(conn, "exp_missing", status="running")
    assert excinfo.value.code == "not_found"

    closed = experiments.update_experiment(
        conn,
        created["experiment_id"],
        status="completed",
        outcome="carousel ahead",
        conclusion="Carousel reach per piece was higher on the stored rows",
        now="2026-12-24T08:00:00+00:00",
    )
    assert closed["status"] == "completed"
    assert closed["ended_at"] == "2026-12-24"
    assert closed["outcome"] == "carousel ahead"
    assert len(closed["history"]) == 3
    assert len(experiments.list_experiments(conn, status="completed")) == 1
    assert experiments.list_experiments(conn, status="planned") == []

    deleted = experiments.delete_experiment(conn, created["experiment_id"])
    assert deleted["deleted"] is True
    assert experiments.get_experiment(conn, created["experiment_id"]) is None
    actions = [entry["action"] for entry in audit.recent(conn, limit=50)]
    assert "experiments.experiment.created" in actions
    assert "experiments.experiment.updated" in actions
    assert "experiments.experiment.deleted" in actions
    assert audit.verify_chain(conn)["ok"] is True


# -- MB7-03 performance comparisons --------------------------------------------


def _seed_two_format_series(conn):
    _campaign(conn, "cmp_law", title="Law explainer series", pillar_slug="law-public-policy")
    _campaign(conn, "cmp_ai", title="AI explainer series", pillar_slug="ai-technology")
    _item(conn, "it_s1", fmt="youtube_shorts", campaign_id="cmp_law")
    _item(conn, "it_s2", fmt="youtube_shorts", campaign_id="cmp_law")
    _item(conn, "it_d1", fmt="youtube_documentary", campaign_id="cmp_ai")
    _item(conn, "it_d2", fmt="youtube_documentary", campaign_id="cmp_ai")
    for day, s_values, d_values in (
        ("2026-12-10", (20, 30), (10, 15)),
        ("2026-12-11", (20, 30), (10, 15)),
    ):
        _obs(conn, day=day, metric="views", value=s_values[0], platform="youtube", item_id="it_s1")
        _obs(conn, day=day, metric="views", value=s_values[1], platform="youtube", item_id="it_s2")
        _obs(conn, day=day, metric="views", value=d_values[0], platform="youtube", item_id="it_d1")
        _obs(conn, day=day, metric="views", value=d_values[1], platform="youtube", item_id="it_d2")


def test_comparisons_rank_gated_groups_and_tie_recommendations_to_observed_rows(conn):
    _seed_two_format_series(conn)
    result = performance.compare(conn, "views", dimension="format", minimum_n=4)
    assert result["metric"] == "views"
    assert result["dimension"] == "format"
    assert result["value_field"] == "sum"
    assert result["total_rows"] == 8
    assert len(result["entries"]) == 2
    assert result["withheld"] == []
    leader, runner = result["entries"]
    assert leader["rank"] == 1
    assert runner["rank"] == 2
    assert leader["key"] == "youtube_shorts"
    assert leader["label"] == "YouTube Shorts script"
    assert leader["value"] == 100.0
    assert leader["n"] == 4
    assert leader["pieces"] == 2
    assert leader["sources"] == ["api"]
    assert runner["key"] == "youtube_documentary"
    assert runner["value"] == 50.0
    assert result["leader"]["key"] == "youtube_shorts"

    assert len(result["comparisons"]) == 1
    comparison = result["comparisons"][0]
    assert comparison["key"] == "youtube_documentary"
    assert comparison["leader_key"] == "youtube_shorts"
    assert comparison["difference_from_leader"] == -50.0
    assert comparison["pct_from_leader"] == -50.0
    assert comparison["direction"] == "below"

    assert len(result["recommendations"]) == 1
    recommendation = result["recommendations"][0]
    assert recommendation["key"] == "youtube_shorts"
    assert recommendation["n"] == 4
    assert recommendation["pieces"] == 2
    assert recommendation["sources"] == ["api"]
    assert len(recommendation["observation_ids"]) == 4
    assert recommendation["versus"]["key"] == "youtube_documentary"
    assert recommendation["versus"]["n"] == 4
    assert "YouTube Shorts script leads on views" in recommendation["text"]
    assert "sum of 100.0" in recommendation["text"]
    assert audit.verify_chain(conn)["ok"] is True


def test_groups_below_the_gate_are_withheld_with_their_numbers_and_reason(conn):
    _seed_two_format_series(conn)
    strict = performance.compare(conn, "views", dimension="format", minimum_n=5)
    assert strict["entries"] == []
    assert strict["recommendations"] == []
    assert strict["comparisons"] == []
    assert len(strict["withheld"]) == 2
    for entry in strict["withheld"]:
        assert entry["value"] in (100.0, 50.0)
        assert entry["n"] == 4
        assert "needs 5 before it" in entry["reason"]
    assert "0 group(s) passed the gate" in strict["notes"][0]


def test_manual_only_and_single_piece_groups_cannot_be_recommended(conn):
    _item(conn, "it_li1", fmt="linkedin_post")
    _item(conn, "it_li2", fmt="linkedin_post")
    for day in ("2026-12-09", "2026-12-10", "2026-12-11"):
        for item_id in ("it_li1", "it_li2"):
            analytics_store.record(
                conn,
                day=day,
                metric="likes",
                value=7,
                source="manual",
                platform="linkedin",
                item_id=item_id,
            )
    manual = performance.compare(conn, "likes", dimension="format", minimum_n=4)
    assert manual["entries"] == []
    assert len(manual["withheld"]) == 1
    assert manual["withheld"][0]["key"] == "linkedin_post"
    assert manual["withheld"][0]["n"] == 6
    assert "manual" in manual["withheld"][0]["reason"]
    assert manual["recommendations"] == []

    _item(conn, "it_solo", fmt="youtube_documentary")
    for day in ("2026-12-06", "2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11"):
        _obs(conn, day=day, metric="views", value=10, platform="youtube", item_id="it_solo")
    solo = performance.compare(conn, "views", dimension="format", minimum_n=4)
    assert solo["entries"] == []
    assert len(solo["withheld"]) == 1
    assert solo["withheld"][0]["pieces"] == 1
    assert "one thing" in solo["withheld"][0]["reason"]


def test_campaign_and_pillar_dimensions_attribute_from_stored_rows(conn):
    _seed_two_format_series(conn)
    by_campaign = performance.compare(conn, "views", dimension="campaign", minimum_n=4)
    keys = [entry["key"] for entry in by_campaign["entries"]]
    assert keys == ["cmp_law", "cmp_ai"]
    assert by_campaign["entries"][0]["label"] == "Law explainer series"
    assert by_campaign["entries"][0]["value"] == 100.0
    assert by_campaign["entries"][1]["label"] == "AI explainer series"
    assert by_campaign["recommendations"][0]["key"] == "cmp_law"

    by_pillar = performance.compare(conn, "views", dimension="pillar", minimum_n=4)
    pillar_keys = [entry["key"] for entry in by_pillar["entries"]]
    assert pillar_keys == ["law-public-policy", "ai-technology"]
    assert by_pillar["entries"][0]["label"] == "Law and public policy"
    assert by_pillar["entries"][1]["label"] == "AI and technology"


def test_unattributed_rows_are_reported_but_never_recommended(conn):
    _seed_two_format_series(conn)
    for day in ("2026-12-10", "2026-12-11", "2026-12-12", "2026-12-13"):
        _obs(conn, day=day, metric="views", value=500, platform="youtube", item_id="orphan_a")
        _obs(conn, day=day, metric="views", value=500, platform="youtube", item_id="orphan_b")
    result = performance.compare(conn, "views", dimension="format", minimum_n=4)
    keys = [entry["key"] for entry in result["entries"]]
    assert keys == ["unattributed", "youtube_shorts", "youtube_documentary"]
    unattributed = result["entries"][0]
    assert unattributed["attributed"] is False
    assert unattributed["n"] == 8
    assert unattributed["pieces"] == 2
    assert unattributed["value"] == 4000.0
    assert len(result["recommendations"]) == 1
    recommendation = result["recommendations"][0]
    assert recommendation["key"] == "youtube_shorts"
    assert recommendation["versus"]["key"] == "youtube_documentary"
    assert "unattributed" not in recommendation["text"]


def test_campaign_attribution_falls_back_to_campaign_refs_and_frozen_approvals(conn):
    _campaign(conn, "cmp_ref", title="Referenced campaign", pillar_slug="business-finance")
    conn.execute(
        "UPDATE campaigns SET detail_json = ? WHERE campaign_id = 'cmp_ref'",
        (
            json.dumps(
                {"content_refs": [{"item_id": "it_ref", "version": 1},
                                  {"item_id": "it_ref2", "version": 1}]}
            ),
        ),
    )
    _campaign(conn, "cmp_frozen", title="Frozen campaign", pillar_slug="automobiles-mobility")
    conn.execute(
        "INSERT INTO campaign_approvals (approval_id, campaign_id, approved_at, content_hash,"
        " frozen_json, created_at) VALUES ('apr_one', 'cmp_frozen', ?, 'hash', ?, ?)",
        (
            NOW,
            json.dumps(
                {
                    "content": [
                        {"item_id": "it_frozen", "pinned_version": 1},
                        {"item_id": "it_frozen2", "pinned_version": 1},
                    ]
                }
            ),
            NOW,
        ),
    )
    conn.commit()
    for item_id in ("it_ref", "it_ref2", "it_frozen", "it_frozen2"):
        _item(conn, item_id, fmt="linkedin_post", campaign_id="")
    for day in ("2026-12-10", "2026-12-11"):
        for item_id in ("it_ref", "it_ref2"):
            _obs(conn, day=day, metric="likes", value=5, platform="linkedin", item_id=item_id)
        for item_id in ("it_frozen", "it_frozen2"):
            _obs(conn, day=day, metric="likes", value=9, platform="linkedin", item_id=item_id)
    result = performance.compare(conn, "likes", dimension="campaign", minimum_n=4)
    values = {entry["key"]: entry["value"] for entry in result["entries"]}
    assert values == {"cmp_frozen": 36.0, "cmp_ref": 20.0}
    assert result["entries"][0]["label"] == "Frozen campaign"
    pillars = performance.compare(conn, "likes", dimension="pillar", minimum_n=4)
    assert {entry["key"] for entry in pillars["entries"]} == {
        "business-finance",
        "automobiles-mobility",
    }


def test_ratio_metrics_average_and_lower_is_better_ranks_ascending(conn):
    _seed_two_format_series(conn)
    for day, shorts_values, doc_values in (
        ("2026-12-10", (20.0, 30.0), (10.0, 15.0)),
        ("2026-12-11", (20.0, 30.0), (10.0, 15.0)),
    ):
        for item_id, value in zip(("it_s1", "it_s2"), shorts_values):
            _obs(conn, day=day, metric="average_view_duration_seconds", value=value,
                 platform="youtube", item_id=item_id)
        for item_id, value in zip(("it_d1", "it_d2"), doc_values):
            _obs(conn, day=day, metric="average_view_duration_seconds", value=value,
                 platform="youtube", item_id=item_id)
    durations = performance.compare(
        conn, "average_view_duration_seconds", dimension="format", minimum_n=4
    )
    assert durations["value_field"] == "mean"
    assert "Mean of stored average_view_duration_seconds observations" in durations[
        "aggregation_note"
    ]
    assert durations["entries"][0]["value"] == 25.0
    assert durations["entries"][1]["value"] == 12.5

    _campaign(conn, "cmp_pos_a", title="Positions A", pillar_slug="law-public-policy")
    _campaign(conn, "cmp_pos_b", title="Positions B", pillar_slug="ai-technology")
    _item(conn, "pos_a1", fmt="website_article", campaign_id="cmp_pos_a")
    _item(conn, "pos_a2", fmt="website_article", campaign_id="cmp_pos_a")
    _item(conn, "pos_b1", fmt="website_article", campaign_id="cmp_pos_b")
    _item(conn, "pos_b2", fmt="website_article", campaign_id="cmp_pos_b")
    for day, values in (
        ("2026-12-10", {"pos_a1": 2.0, "pos_a2": 4.0, "pos_b1": 8.0, "pos_b2": 10.0}),
        ("2026-12-11", {"pos_a1": 2.0, "pos_a2": 4.0, "pos_b1": 8.0, "pos_b2": 10.0}),
    ):
        for item_id, value in values.items():
            _obs(conn, day=day, metric="position", value=value, platform="search", item_id=item_id)
    positions = performance.compare(conn, "position", dimension="campaign", minimum_n=4)
    assert positions["better"] == "lower"
    assert positions["value_field"] == "mean"
    assert [entry["key"] for entry in positions["entries"]] == ["cmp_pos_a", "cmp_pos_b"]
    assert positions["leader"]["value"] == 3.0
    assert positions["comparisons"][0]["difference_from_leader"] == 6.0
    assert positions["comparisons"][0]["direction"] == "above"
    assert positions["recommendations"][0]["key"] == "cmp_pos_a"


def test_comparison_rejects_bad_requests_and_overview_is_read_only(conn):
    _seed_two_format_series(conn)
    for kwargs in (
        {"dimension": "topic"},
        {"dimension": "format", "value_field": "median"},
        {"dimension": "format", "minimum_n": 0},
        {"dimension": "format", "minimum_n": True},
        {"dimension": "format", "platform": "tiktok"},
    ):
        with pytest.raises(performance.PerformanceError):
            performance.compare(conn, "views", **kwargs)
    with pytest.raises(performance.PerformanceError):
        performance.compare(conn, "views_total", dimension="format")
    with pytest.raises(performance.PerformanceError):
        performance.overview(conn, dimension="topic")

    before = conn.total_changes
    registry = performance.overview(conn, metric="views", dimension="format", minimum_n=4)
    assert registry["comparison"]["leader"]["key"] == "youtube_shorts"
    assert "views" in registry["available_metrics"]
    assert registry["experiments"] == []
    assert registry["counts"]["total"] == 8
    empty = performance.overview(conn)
    assert empty["comparison"] is None
    assert conn.total_changes == before

