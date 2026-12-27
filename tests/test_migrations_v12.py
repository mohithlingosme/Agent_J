"""Schema v12: legal intelligence, lifecycle, watchlists and briefs.

The migration is additive and re-runnable; these tests open only in-memory databases.
"""

from __future__ import annotations

import sqlite3

import pytest

from lexbrief.storage.migrations import (
    SCHEMA_VERSION_V12,
    V12_INDEXES,
    V12_TABLES,
    has_v12,
    migrate_v12,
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


def test_fresh_database_is_v12_with_all_r4_tables_and_indexes() -> None:
    connection = _fresh()
    try:
        assert SCHEMA_VERSION_V12 == "12"
        version = connection.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        assert version == "17"
        assert has_v12(connection) is True
        assert set(V12_TABLES) <= _tables(connection)
        assert set(V12_INDEXES) <= _indexes(connection)
        applied = connection.execute(
            "SELECT COUNT(*) FROM schema_migrations WHERE version = ?",
            (SCHEMA_VERSION_V12,),
        ).fetchone()[0]
        assert applied == 1
    finally:
        connection.close()


def test_v12_rerun_is_a_noop() -> None:
    connection = _fresh()
    try:
        before = connection.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone()[0]
        result = migrate_v12(connection)
        assert result["applied"] is False
        assert result["created_tables"] == []
        assert result["created_indexes"] == []
        assert result["version"] == "12"
        after = connection.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone()[0]
        assert after == before
    finally:
        connection.close()


def test_v11_database_upgrades_to_v12() -> None:
    connection = _fresh()
    try:
        # Roll the in-memory database back to its v11 shape.
        for table in V12_TABLES:
            connection.execute(f"DROP TABLE IF EXISTS {table}")
        connection.execute("DELETE FROM schema_migrations WHERE version = ?", ("12",))
        connection.execute(
            "UPDATE meta SET value = '11' WHERE key = 'schema_version'"
        )
        connection.commit()
        assert has_v12(connection) is False

        first = migrate_v12(connection)
        assert first["applied"] is True
        assert first["previous_version"] == "11"
        assert set(first["created_tables"]) == set(V12_TABLES)
        assert set(first["created_indexes"]) == set(V12_INDEXES)
        assert has_v12(connection) is True
        version = connection.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        assert version == "12"

        second = migrate_v12(connection)
        assert second["applied"] is False
        assert second["created_tables"] == []
    finally:
        connection.close()


def test_v12_tables_enforce_their_check_constraints() -> None:
    connection = _fresh()
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO legal_instruments(instrument_id, instrument_type, created_at, updated_at)"
                " VALUES ('x', 'treaty', 'now', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO legal_dates(date_id, instrument_id, date_kind, date_value, recorded_at)"
                " VALUES ('d', 'x', 'someday', '2026-01-01', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO watchlists(watchlist_id, name, min_priority, created_at, updated_at)"
                " VALUES ('w', 'W', 'Urgent', 'now', 'now')"
            )
        # A valid row is accepted and starts with the documented defaults.
        connection.execute(
            "INSERT INTO legal_instruments(instrument_id, title, created_at, updated_at)"
            " VALUES ('ok', 'OK', 'now', 'now')"
        )
        row = connection.execute(
            "SELECT instrument_type, stream, lifecycle_state, verification_status"
            " FROM legal_instruments WHERE instrument_id = 'ok'"
        ).fetchone()
        assert row["instrument_type"] == "other"
        assert row["stream"] == "L"
        assert row["lifecycle_state"] == "UNKNOWN"
        assert row["verification_status"] == "UNVERIFIED"
    finally:
        connection.close()
