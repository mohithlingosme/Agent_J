"""Schema v14: QC gates, review queue and incident cases with append-only evidence.

The migration is additive and re-runnable; these tests open only in-memory databases.
"""

from __future__ import annotations

import sqlite3

import pytest

from lexbrief.storage.migrations import (
    SCHEMA_VERSION_V14,
    V14_INDEXES,
    V14_TABLES,
    V14_TRIGGERS,
    has_v14,
    migrate_v14,
)
from lexbrief.storage.schema import SCHEMA_VERSION, initialize_schema


def _fresh() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    initialize_schema(connection)
    return connection


def _tables(connection: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }


def _indexes(connection: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        ).fetchall()
    }


def _triggers(connection: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger'"
        ).fetchall()
    }


def test_fresh_database_is_v14_with_all_r6_tables_and_indexes() -> None:
    connection = _fresh()
    try:
        assert SCHEMA_VERSION_V14 == "14"
        version = connection.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        # A fresh database records the current schema version (v15 since R7); the v14
        # row is still present in schema_migrations and every v14 object still exists.
        assert version == SCHEMA_VERSION
        assert has_v14(connection) is True
        assert set(V14_TABLES) <= _tables(connection)
        assert set(V14_INDEXES) <= _indexes(connection)
        assert set(V14_TRIGGERS) <= _triggers(connection)
        applied = connection.execute(
            "SELECT COUNT(*) FROM schema_migrations WHERE version = ?",
            (SCHEMA_VERSION_V14,),
        ).fetchone()[0]
        assert applied == 1
        assert len(V14_TABLES) == 8
        assert len(V14_INDEXES) == 8
        assert len(V14_TRIGGERS) == 2
    finally:
        connection.close()


def test_v14_rerun_is_a_noop() -> None:
    connection = _fresh()
    try:
        before = connection.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone()[0]
        result = migrate_v14(connection)
        assert result["applied"] is False
        assert result["created_tables"] == []
        assert result["created_indexes"] == []
        assert result["created_triggers"] == []
        assert result["version"] == "14"
        after = connection.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone()[0]
        assert after == before
    finally:
        connection.close()


def test_v13_database_upgrades_to_v14() -> None:
    connection = _fresh()
    try:
        # Roll the in-memory database back to its v13 shape.
        for trigger in V14_TRIGGERS:
            connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        for table in V14_TABLES:
            connection.execute(f"DROP TABLE IF EXISTS {table}")
        connection.execute("DELETE FROM schema_migrations WHERE version = ?", ("14",))
        connection.execute(
            "UPDATE meta SET value = '13' WHERE key = 'schema_version'"
        )
        connection.commit()
        assert has_v14(connection) is False

        first = migrate_v14(connection)
        assert first["applied"] is True
        assert first["previous_version"] == "13"
        assert set(first["created_tables"]) == set(V14_TABLES)
        assert set(first["created_indexes"]) == set(V14_INDEXES)
        assert set(first["created_triggers"]) == set(V14_TRIGGERS)
        assert has_v14(connection) is True
        version = connection.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        assert version == "14"

        second = migrate_v14(connection)
        assert second["applied"] is False
        assert second["created_tables"] == []
    finally:
        connection.close()


def test_v14_partial_schema_is_completed_without_touching_existing_rows() -> None:
    connection = _fresh()
    try:
        connection.execute(
            "INSERT INTO qc_policies(version, thresholds_json, created_at)"
            " VALUES ('qc-policy-test', '{}', 'now')"
        )
        connection.execute("DROP TRIGGER trg_incident_evidence_no_delete")
        connection.execute("DROP TABLE incident_actions")
        connection.execute("DELETE FROM schema_migrations WHERE version = ?", ("14",))
        connection.execute(
            "UPDATE meta SET value = '13' WHERE key = 'schema_version'"
        )
        connection.commit()
        assert has_v14(connection) is False

        result = migrate_v14(connection)
        assert result["applied"] is True
        assert result["created_tables"] == ["incident_actions"]
        assert "idx_incident_actions_case" in result["created_indexes"]
        assert result["created_triggers"] == ["trg_incident_evidence_no_delete"]
        assert has_v14(connection) is True
        kept = connection.execute(
            "SELECT COUNT(*) FROM qc_policies WHERE version = 'qc-policy-test'"
        ).fetchone()[0]
        assert kept == 1
    finally:
        connection.close()


def test_v14_tables_enforce_their_check_constraints_and_evidence_is_append_only() -> None:
    connection = _fresh()
    try:
        connection.execute(
            "INSERT INTO content_items(item_id, kind, domain, title, state, created_at, updated_at)"
            " VALUES ('ci_r6', 'brief', 'law', 'An item', 'drafting', 'now', 'now')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO qc_runs(qc_run_id, item_id, risk_class, created_at)"
                " VALUES ('qr1', 'ci_r6', 'extreme', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO qc_runs(qc_run_id, item_id, decision, created_at)"
                " VALUES ('qr2', 'ci_r6', 'auto_publish', 'now')"
            )
        connection.execute(
            "INSERT INTO qc_runs(qc_run_id, item_id, created_at)"
            " VALUES ('qr_ok', 'ci_r6', 'now')"
        )
        run = connection.execute(
            "SELECT decision, risk_class, hard_fail, policy_version FROM qc_runs"
            " WHERE qc_run_id = 'qr_ok'"
        ).fetchone()
        assert run["decision"] == "human_review"
        assert run["risk_class"] == "low"
        assert run["hard_fail"] == 0
        assert run["policy_version"] == "qc-policy-v1"

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO qc_gates(qc_run_id, gate, status, checked_at)"
                " VALUES ('qr_ok', 'style', 'pass', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO qc_gates(qc_run_id, gate, status, checked_at)"
                " VALUES ('qr_ok', 'factual', 'ok', 'now')"
            )
        connection.execute(
            "INSERT INTO qc_gates(qc_run_id, gate, status, checked_at)"
            " VALUES ('qr_ok', 'factual', 'pass', 'now')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO qc_gates(qc_run_id, gate, status, checked_at)"
                " VALUES ('qr_ok', 'factual', 'fail', 'now')"
            )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO qc_scores(qc_run_id, metric, score) VALUES ('qr_ok', 'vibes', 0.9)"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO qc_scores(qc_run_id, metric, score)"
                " VALUES ('qr_ok', 'clarity', 1.5)"
            )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO qc_policies(version, thresholds_json, created_at)"
                " VALUES ('   ', '{}', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO review_queue(queue_id, item_id, status, created_at, updated_at)"
                " VALUES ('rq1', 'ci_r6', 'pending', 'now', 'now')"
            )
        connection.execute(
            "INSERT INTO review_queue(queue_id, item_id, qc_run_id, created_at, updated_at)"
            " VALUES ('rq_ok', 'ci_r6', 'qr_ok', 'now', 'now')"
        )
        queued = connection.execute(
            "SELECT status, risk_class FROM review_queue WHERE queue_id = 'rq_ok'"
        ).fetchone()
        assert queued["status"] == "waiting"
        assert queued["risk_class"] == "medium"
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO review_queue(queue_id, item_id, qc_run_id, created_at, updated_at)"
                " VALUES ('rq_dup', 'ci_r6', 'qr_ok', 'now', 'now')"
            )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO incident_cases(incident_id, category, title, created_at, updated_at)"
                " VALUES ('inc1', 'gossip', 'A complaint', 'now', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO incident_cases(incident_id, category, severity, title, created_at, updated_at)"
                " VALUES ('inc2', 'factual_correction', 'apocalyptic', 'A complaint', 'now', 'now')"
            )
        connection.execute(
            "INSERT INTO incident_cases(incident_id, category, title, created_at, updated_at)"
            " VALUES ('inc_ok', 'defamation_complaint', 'A complaint', 'now', 'now')"
        )
        case = connection.execute(
            "SELECT severity, status, decision FROM incident_cases WHERE incident_id = 'inc_ok'"
        ).fetchone()
        assert case["severity"] == "medium"
        assert case["status"] == "open"
        assert case["decision"] == ""

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO incident_evidence(evidence_id, incident_id, kind, digest, preserved_at)"
                " VALUES ('ev_bad', 'inc_ok', 'content', '   ', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO incident_evidence(evidence_id, incident_id, kind, digest, preserved_at)"
                " VALUES ('ev_bad2', 'inc_ok', 'rumour', 'abc', 'now')"
            )
        connection.execute(
            "INSERT INTO incident_evidence(evidence_id, incident_id, kind, digest, preserved_at)"
            " VALUES (?, ?, ?, ?, ?)",
            ("ev1", "inc_ok", "content", "a" * 64, "now"),
        )
        # Append-only: the triggers refuse any rewrite or deletion of preserved evidence.
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE incident_evidence SET digest = 'b' WHERE evidence_id = 'ev1'"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("DELETE FROM incident_evidence WHERE evidence_id = 'ev1'")
        kept = connection.execute(
            "SELECT digest FROM incident_evidence WHERE evidence_id = 'ev1'"
        ).fetchone()[0]
        assert kept == "a" * 64

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO incident_actions(incident_id, action, created_at)"
                " VALUES ('inc_ok', 'send_legal_reply', 'now')"
            )
        connection.execute(
            "INSERT INTO incident_actions(incident_id, action, created_at)"
            " VALUES ('inc_ok', 'created', 'now')"
        )
    finally:
        connection.close()
