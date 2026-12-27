"""Schema v13: expert profiles, expert reports, conflicts, editorial briefs and adaptations.

The migration is additive and re-runnable; these tests open only in-memory databases.
"""

from __future__ import annotations

import sqlite3

import pytest

from lexbrief.storage.migrations import (
    SCHEMA_VERSION_V13,
    V13_INDEXES,
    V13_TABLES,
    has_v13,
    migrate_v13,
)
from lexbrief.storage.schema import initialize_schema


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


def test_fresh_database_is_v13_with_all_r5_tables_and_indexes() -> None:
    connection = _fresh()
    try:
        assert SCHEMA_VERSION_V13 == "13"
        version = connection.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        assert version == "17"
        assert has_v13(connection) is True
        assert set(V13_TABLES) <= _tables(connection)
        assert set(V13_INDEXES) <= _indexes(connection)
        applied = connection.execute(
            "SELECT COUNT(*) FROM schema_migrations WHERE version = ?",
            (SCHEMA_VERSION_V13,),
        ).fetchone()[0]
        assert applied == 1
        assert len(V13_TABLES) == 5
        assert len(V13_INDEXES) == 7
    finally:
        connection.close()


def test_v13_rerun_is_a_noop() -> None:
    connection = _fresh()
    try:
        before = connection.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone()[0]
        result = migrate_v13(connection)
        assert result["applied"] is False
        assert result["created_tables"] == []
        assert result["created_indexes"] == []
        assert result["version"] == "13"
        after = connection.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone()[0]
        assert after == before
    finally:
        connection.close()


def test_v12_database_upgrades_to_v13() -> None:
    connection = _fresh()
    try:
        # Roll the in-memory database back to its v12 shape.
        for table in V13_TABLES:
            connection.execute(f"DROP TABLE IF EXISTS {table}")
        connection.execute("DELETE FROM schema_migrations WHERE version = ?", ("13",))
        connection.execute(
            "UPDATE meta SET value = '12' WHERE key = 'schema_version'"
        )
        connection.commit()
        assert has_v13(connection) is False

        first = migrate_v13(connection)
        assert first["applied"] is True
        assert first["previous_version"] == "12"
        assert set(first["created_tables"]) == set(V13_TABLES)
        assert set(first["created_indexes"]) == set(V13_INDEXES)
        assert has_v13(connection) is True
        version = connection.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        assert version == "13"

        second = migrate_v13(connection)
        assert second["applied"] is False
        assert second["created_tables"] == []
    finally:
        connection.close()


def test_v13_partial_schema_is_completed_without_touching_existing_rows() -> None:
    connection = _fresh()
    try:
        connection.execute("DROP TABLE editorial_adaptations")
        connection.execute(
            "DELETE FROM schema_migrations WHERE version = ?", ("13",)
        )
        connection.execute(
            "UPDATE meta SET value = '12' WHERE key = 'schema_version'"
        )
        connection.commit()
        assert has_v13(connection) is False

        result = migrate_v13(connection)
        assert result["applied"] is True
        assert result["created_tables"] == ["editorial_adaptations"]
        assert "idx_editorial_adaptations_brief" in result["created_indexes"]
        assert has_v13(connection) is True
    finally:
        connection.close()


def test_v13_tables_enforce_their_check_constraints() -> None:
    connection = _fresh()
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO expert_profiles(profile_id, profile_key, domain, purpose, scope, risk_class, created_at)"
                " VALUES ('p1', 'k', 'law', 'purpose', 'scope', 'extreme', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO expert_profiles(profile_id, profile_key, domain, purpose, scope, created_at)"
                " VALUES ('p2', '   ', 'law', 'purpose', 'scope', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO expert_reports(report_id, dossier_id, profile_key, status, created_at)"
                " VALUES ('r1', 'd1', 'k', 'done', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO expert_reports(report_id, dossier_id, profile_key, confidence, created_at)"
                " VALUES ('r2', 'd1', 'k', 1.5, 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO expert_conflicts(conflict_id, dossier_id, claim_key, status, created_at, updated_at)"
                " VALUES ('c1', 'd1', 'claim', 'closed', 'now', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO editorial_briefs(brief_id, dossier_id, status, created_at)"
                " VALUES ('b1', 'd1', 'published', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO editorial_adaptations(adaptation_id, brief_id, parent_item_id, derivative_item_id, format, created_at, updated_at)"
                " VALUES ('a1', '  ', 'pi', 'di', 'linkedin_post', 'now', 'now')"
            )

        # Valid rows are accepted and start with the documented defaults.
        connection.execute(
            "INSERT INTO expert_profiles(profile_id, profile_key, domain, purpose, scope, created_at)"
            " VALUES ('p_ok', 'ok_key', 'law', 'purpose', 'scope', 'now')"
        )
        profile = connection.execute(
            "SELECT status, version, risk_class, languages_json FROM expert_profiles WHERE profile_id = 'p_ok'"
        ).fetchone()
        assert profile["status"] == "active"
        assert profile["version"] == 1
        assert profile["risk_class"] == "low"
        assert profile["languages_json"] == '["en"]'

        connection.execute(
            "INSERT INTO expert_reports(report_id, dossier_id, profile_key, created_at)"
            " VALUES ('r_ok', 'd1', 'ok_key', 'now')"
        )
        report = connection.execute(
            "SELECT status, confidence, input_digest FROM expert_reports WHERE report_id = 'r_ok'"
        ).fetchone()
        assert report["status"] == "ok"
        assert report["confidence"] == 0
        assert report["input_digest"] == ""

        connection.execute(
            "INSERT INTO editorial_briefs(brief_id, dossier_id, created_at)"
            " VALUES ('b_ok', 'd1', 'now')"
        )
        brief = connection.execute(
            "SELECT status, model_calls, prompt_version FROM editorial_briefs WHERE brief_id = 'b_ok'"
        ).fetchone()
        assert brief["status"] == "draft"
        assert brief["model_calls"] == 0
        assert brief["prompt_version"] == "eic-v1"

        connection.execute(
            "INSERT INTO editorial_adaptations(adaptation_id, brief_id, parent_item_id, derivative_item_id, format, created_at, updated_at)"
            " VALUES ('a_ok', 'b_ok', 'pi', 'di', 'linkedin_post', 'now', 'now')"
        )
        adaptation = connection.execute(
            "SELECT status, version_number FROM editorial_adaptations WHERE adaptation_id = 'a_ok'"
        ).fetchone()
        assert adaptation["status"] == "draft"
        assert adaptation["version_number"] == 0

        # One adaptation per (brief, format).
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO editorial_adaptations(adaptation_id, brief_id, parent_item_id, derivative_item_id, format, created_at, updated_at)"
                " VALUES ('a_dup', 'b_ok', 'pi', 'di2', 'linkedin_post', 'now', 'now')"
            )
    finally:
        connection.close()
