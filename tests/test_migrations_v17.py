"""Schema v17: analytics events, content features, metric definitions, recommendations, ML registry and AI visibility.

The migration is additive and re-runnable; these tests open only in-memory databases.
"""

from __future__ import annotations

import sqlite3

import pytest

from lexbrief.storage.migrations import (
    SCHEMA_VERSION_V17,
    V17_INDEXES,
    V17_TABLES,
    V17_TRIGGERS,
    has_v17,
    migrate_v17,
)
from lexbrief.storage.schema import SCHEMA_VERSION, initialize_schema


def _fresh() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    initialize_schema(connection)
    return connection


def _objects(connection: sqlite3.Connection, kind: str) -> set[str]:
    return {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = ?", (kind,)
        ).fetchall()
    }


def _drop_v17(connection: sqlite3.Connection) -> None:
    for trigger in V17_TRIGGERS:
        connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
    for index in V17_INDEXES:
        connection.execute(f"DROP INDEX IF EXISTS {index}")
    for table in reversed(V17_TABLES):
        connection.execute(f"DROP TABLE IF EXISTS {table}")
    connection.execute("DELETE FROM schema_migrations WHERE version = ?", (SCHEMA_VERSION_V17,))
    connection.execute(
        "UPDATE meta SET value = '16' WHERE key = 'schema_version'"
    )
    connection.commit()


def test_fresh_database_is_schema_v17_with_all_objects() -> None:
    connection = _fresh()
    assert SCHEMA_VERSION == "17"
    assert SCHEMA_VERSION_V17 == "17"
    assert has_v17(connection) is True
    assert set(V17_TABLES) <= _objects(connection, "table")
    assert set(V17_INDEXES) <= _objects(connection, "index")
    assert set(V17_TRIGGERS) <= _objects(connection, "trigger")
    assert len(V17_TABLES) == 8
    assert len(V17_INDEXES) == 7
    assert len(V17_TRIGGERS) == 2
    row = connection.execute(
        "SELECT version FROM schema_migrations WHERE version = ?", (SCHEMA_VERSION_V17,)
    ).fetchone()
    assert row is not None and row[0] == "17"
    meta = connection.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    assert meta is not None and meta[0] == "17"
    for table in V17_TABLES:
        assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_migrate_v17_is_idempotent() -> None:
    connection = _fresh()
    result = migrate_v17(connection)
    assert result["applied"] is False
    assert result["created_tables"] == []
    assert result["created_indexes"] == []
    assert result["created_triggers"] == []
    assert has_v17(connection) is True


def test_upgrade_from_v16_applies_v17_and_preserves_existing_rows() -> None:
    connection = _fresh()
    from lexbrief.analytics import store

    store.record(connection, day="2026-12-01", metric="impressions", value=10, source="manual", platform="website")
    _drop_v17(connection)
    assert has_v17(connection) is False
    assert migrate_v17(connection)["applied"] is True
    assert has_v17(connection) is True
    assert set(V17_TABLES) <= _objects(connection, "table")
    assert connection.execute("SELECT COUNT(*) FROM analytics_observations").fetchone()[0] == 1


def test_partial_v17_schema_is_completed_without_touching_existing_objects() -> None:
    connection = _fresh()
    connection.execute("DROP TABLE ml_predictions")
    connection.execute("DROP TRIGGER trg_analytics_events_no_delete")
    connection.commit()
    assert has_v17(connection) is False
    result = migrate_v17(connection)
    assert result["applied"] is True
    assert result["created_tables"] == ["ml_predictions"]
    assert result["created_triggers"] == ["trg_analytics_events_no_delete"]
    assert result["created_indexes"] == ["idx_ml_predictions_model"]
    assert has_v17(connection) is True


def test_check_constraints_reject_invalid_rows() -> None:
    connection = _fresh()
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO analytics_events (event_id, event_type, occurred_at, created_at) "
            "VALUES ('e1', 'made_up_event', '2026-12-01T00:00:00+00:00', 'now')"
        )
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO ml_models (model_id, model_key, version, model_type, target, created_at) "
            "VALUES ('m1', 'k', 1, 'neural_magic', 'views', 'now')"
        )
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO ml_models (model_id, model_key, version, model_type, target, created_at) "
            "VALUES ('m2', 'k', 1, 'ridge_regression', '   ', 'now')"
        )
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO ai_visibility_events (measurement_id, kind, occurred_at, created_at) "
            "VALUES ('v1', 'universal_score', '2026-12-01T00:00:00+00:00', 'now')"
        )
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO analytics_recommendations (recommendation_id, rule_key, subject_key, explanation, status, created_at) "
            "VALUES ('r1', 'k', 's', 'why', 'maybe', 'now')"
        )
    connection.execute(
        "INSERT INTO ml_models (model_id, model_key, version, model_type, target, created_at) "
        "VALUES ('m3', 'k', 1, 'mean_baseline', 'views', 'now')"
    )
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO ml_predictions (prediction_id, model_id, model_key, model_version, predicted_at, confidence, created_at) "
            "VALUES ('p1', 'm3', 'k', 1, 'now', 1.5, 'now')"
        )


def test_analytics_events_are_append_only() -> None:
    connection = _fresh()
    connection.execute(
        "INSERT INTO analytics_events (event_id, event_type, occurred_at, created_at) "
        "VALUES ('e1', 'topic_selected', '2026-12-01T00:00:00+00:00', 'now')"
    )
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        connection.execute("UPDATE analytics_events SET event_type = 'qc_passed' WHERE event_id = 'e1'")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        connection.execute("DELETE FROM analytics_events WHERE event_id = 'e1'")
    assert connection.execute("SELECT event_type FROM analytics_events WHERE event_id = 'e1'").fetchone()[0] == "topic_selected"
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO content_features (feature_id, content_id, content_version, created_at, updated_at) "
            "VALUES ('f1', 'c1', '1', 'now', 'now')"
        )
        connection.execute(
            "INSERT INTO content_features (feature_id, content_id, content_version, created_at, updated_at) "
            "VALUES ('f2', 'c1', '1', 'now', 'now')"
        )
