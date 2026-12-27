"""Schema v11: source registry, immutable documents, passages and retrieval state.

The migration is additive and re-runnable; these tests open only in-memory databases.
"""

from __future__ import annotations

import sqlite3

import pytest

from lexbrief.storage.migrations import (
    SCHEMA_VERSION_V11,
    V11_INDEXES,
    V11_TABLES,
    has_v11,
    migrate_v11,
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


def test_fresh_database_is_v11_with_all_r3_tables_and_indexes() -> None:
    connection = _fresh()
    try:
        assert SCHEMA_VERSION_V11 == "11"
        version = connection.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        assert version == "17"
        assert has_v11(connection) is True
        assert set(V11_TABLES) <= _tables(connection)
        assert set(V11_INDEXES) <= _indexes(connection)
        applied = connection.execute(
            "SELECT COUNT(*) FROM schema_migrations WHERE version = ?",
            (SCHEMA_VERSION_V11,),
        ).fetchone()[0]
        assert applied == 1
    finally:
        connection.close()


def test_v11_rerun_is_a_noop() -> None:
    connection = _fresh()
    try:
        before = connection.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone()[0]
        result = migrate_v11(connection)
        assert result["applied"] is False
        assert result["created_tables"] == []
        assert result["created_indexes"] == []
        assert result["version"] == "11"
        after = connection.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone()[0]
        assert after == before
    finally:
        connection.close()


def test_v10_database_upgrades_to_v11_and_completes_a_partial_migration() -> None:
    connection = _fresh()
    try:
        # Roll the in-memory database back to its v10 shape.
        for table in V11_TABLES:
            connection.execute(f"DROP TABLE IF EXISTS {table}")
        connection.execute("DELETE FROM schema_migrations WHERE version = ?", ("11",))
        connection.execute(
            "UPDATE meta SET value = '10' WHERE key = 'schema_version'"
        )
        connection.commit()
        assert has_v11(connection) is False

        first = migrate_v11(connection)
        assert first["applied"] is True
        assert first["previous_version"] == "10"
        assert set(first["created_tables"]) == set(V11_TABLES)
        assert has_v11(connection) is True
        version = connection.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        assert version == "11"

        second = migrate_v11(connection)
        assert second["applied"] is False
        assert second["created_tables"] == []
    finally:
        connection.close()


def test_v11_tables_enforce_their_check_constraints() -> None:
    connection = _fresh()
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO source_registry(source_id, name, authority_tier, created_at, updated_at)"
                " VALUES ('x', 'X', 'D', 'now', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO fetch_state(source_id, url, last_status, created_at, updated_at)"
                " VALUES ('x', 'https://example.test', 'bogus', 'now', 'now')"
            )
        # A valid row is accepted and starts with the documented defaults.
        connection.execute(
            "INSERT INTO source_registry(source_id, name, created_at, updated_at)"
            " VALUES ('ok', 'OK', 'now', 'now')"
        )
        row = connection.execute(
            "SELECT authority_tier, rights_status, active FROM source_registry"
            " WHERE source_id = 'ok'"
        ).fetchone()
        assert row["authority_tier"] == "C"
        assert row["rights_status"] == "unreviewed"
        assert row["active"] == 1
    finally:
        connection.close()
