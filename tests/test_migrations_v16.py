"""Schema v16: distribution connectors, the single-publisher rule and health history.

The migration is additive and re-runnable; these tests open only in-memory databases.
"""

from __future__ import annotations

import sqlite3

import pytest

from lexbrief.storage.migrations import (
    SCHEMA_VERSION_V16,
    V16_INDEXES,
    V16_TABLES,
    has_v16,
    migrate_v16,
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


def _insert_connector(
    connection: sqlite3.Connection,
    connector_id: str,
    *,
    channel: str = "linkedin",
    provider: str = "linkedin-posts-api",
    publisher_enabled: int = 0,
) -> None:
    connection.execute(
        "INSERT INTO channel_connectors(connector_id, channel, provider, publisher_enabled,"
        " created_at, updated_at) VALUES (?, ?, ?, ?, 'now', 'now')",
        (connector_id, channel, provider, publisher_enabled),
    )


def test_fresh_database_is_current_version_with_all_r8_tables_and_indexes() -> None:
    connection = _fresh()
    try:
        assert SCHEMA_VERSION_V16 == "16"
        version = connection.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        assert version == SCHEMA_VERSION
        assert has_v16(connection) is True
        assert set(V16_TABLES) <= _tables(connection)
        assert set(V16_INDEXES) <= _indexes(connection)
        applied = connection.execute(
            "SELECT COUNT(*) FROM schema_migrations WHERE version = ?",
            (SCHEMA_VERSION_V16,),
        ).fetchone()[0]
        assert applied == 1
        assert len(V16_TABLES) == 2
        assert len(V16_INDEXES) == 3
    finally:
        connection.close()


def test_v16_rerun_is_a_noop() -> None:
    connection = _fresh()
    try:
        before = connection.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone()[0]
        result = migrate_v16(connection)
        assert result["applied"] is False
        assert result["created_tables"] == []
        assert result["created_indexes"] == []
        assert result["version"] == "16"
        after = connection.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone()[0]
        assert after == before
    finally:
        connection.close()


def test_v15_database_upgrades_to_v16() -> None:
    connection = _fresh()
    try:
        # Roll the in-memory database back to its v15 shape. Child table first so no
        # foreign-key row can block the parent table's drop.
        for table in reversed(V16_TABLES):
            connection.execute(f"DROP TABLE IF EXISTS {table}")
        connection.execute("DELETE FROM schema_migrations WHERE version = ?", ("16",))
        connection.execute(
            "UPDATE meta SET value = '15' WHERE key = 'schema_version'"
        )
        connection.commit()
        assert has_v16(connection) is False

        first = migrate_v16(connection)
        assert first["applied"] is True
        assert first["previous_version"] == "15"
        assert set(first["created_tables"]) == set(V16_TABLES)
        assert set(first["created_indexes"]) == set(V16_INDEXES)
        assert has_v16(connection) is True
        version = connection.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        assert version == "16"

        second = migrate_v16(connection)
        assert second["applied"] is False
        assert second["created_tables"] == []
    finally:
        connection.close()


def test_v16_partial_schema_is_completed_without_touching_existing_rows() -> None:
    connection = _fresh()
    try:
        _insert_connector(connection, "cn_keep", channel="facebook", provider="facebook-pages")
        connection.execute("DROP TABLE connector_health_checks")
        connection.execute("DROP INDEX idx_channel_connectors_channel")
        connection.execute("DELETE FROM schema_migrations WHERE version = ?", ("16",))
        connection.execute(
            "UPDATE meta SET value = '15' WHERE key = 'schema_version'"
        )
        connection.commit()
        assert has_v16(connection) is False

        result = migrate_v16(connection)
        assert result["applied"] is True
        assert result["created_tables"] == ["connector_health_checks"]
        assert set(result["created_indexes"]) == {
            "idx_channel_connectors_channel",
            "idx_connector_health_checks_connector",
        }
        assert has_v16(connection) is True
        kept = connection.execute(
            "SELECT COUNT(*) FROM channel_connectors WHERE connector_id = 'cn_keep'"
        ).fetchone()[0]
        assert kept == 1
    finally:
        connection.close()


def test_v16_tables_enforce_their_check_constraints() -> None:
    connection = _fresh()
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        with pytest.raises(sqlite3.IntegrityError):
            _insert_connector(connection, "bad_channel", channel="tiktok")
        with pytest.raises(sqlite3.IntegrityError):
            _insert_connector(connection, "bad_provider", provider="   ")
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO channel_connectors(connector_id, channel, provider,"
                " connected_status, created_at, updated_at)"
                " VALUES ('bad_status', 'x', 'x-api-v2', 'live', 'now', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO channel_connectors(connector_id, channel, provider,"
                " publisher_enabled, created_at, updated_at)"
                " VALUES ('bad_publisher', 'x', 'x-api-v2', 2, 'now', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO channel_connectors(connector_id, channel, provider,"
                " cost_model, created_at, updated_at)"
                " VALUES ('bad_cost', 'x', 'x-api-v2', 'cheap', 'now', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO channel_connectors(connector_id, channel, provider,"
                " fallback_mode, created_at, updated_at)"
                " VALUES ('bad_fallback', 'x', 'x-api-v2', 'auto', 'now', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO channel_connectors(connector_id, channel, provider,"
                " live_verified, created_at, updated_at)"
                " VALUES ('bad_live', 'x', 'x-api-v2', 5, 'now', 'now')"
            )

        _insert_connector(connection, "cn_defaults", channel="threads", provider="threads-api")
        row = connection.execute(
            "SELECT connected_status, publisher_enabled, cost_model, fallback_mode,"
            " live_verified, permission_scopes_json, detail_json"
            " FROM channel_connectors WHERE connector_id = 'cn_defaults'"
        ).fetchone()
        assert row["connected_status"] == "not_configured"
        assert row["publisher_enabled"] == 0
        assert row["cost_model"] == "unknown"
        assert row["fallback_mode"] == "manual_package"
        assert row["live_verified"] == 0
        assert row["permission_scopes_json"] == "[]"
        assert row["detail_json"] == "{}"

        with pytest.raises(sqlite3.IntegrityError):
            _insert_connector(connection, "cn_dupe", channel="threads", provider="threads-api")

        # The partial unique index enforces the single-publisher rule (FR-051): a
        # second enabled publisher on the same channel is rejected by the database.
        _insert_connector(
            connection, "cn_active", channel="youtube", provider="youtube-upload",
            publisher_enabled=1,
        )
        with pytest.raises(sqlite3.IntegrityError):
            _insert_connector(
                connection, "cn_active_two", channel="youtube", provider="buffer-scheduler",
                publisher_enabled=1,
            )
        # Disabled rows coexist freely on one channel, and an enabled row on another
        # channel is unaffected.
        _insert_connector(
            connection, "cn_standby", channel="youtube", provider="buffer-scheduler",
            publisher_enabled=0,
        )
        _insert_connector(
            connection, "cn_other_channel", channel="linkedin", provider="linkedin-posts-api",
            publisher_enabled=1,
        )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO connector_health_checks(connector_id, checked_at, status)"
                " VALUES ('cn_defaults', 'now', 'live')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO connector_health_checks(connector_id, checked_at, status)"
                " VALUES ('missing', 'now', 'connected')"
            )
        connection.execute(
            "INSERT INTO connector_health_checks(connector_id, checked_at, status, detail)"
            " VALUES ('cn_defaults', 'now', 'connected', 'ok')"
        )
        check = connection.execute(
            "SELECT status, detail, detail_json FROM connector_health_checks"
            " WHERE connector_id = 'cn_defaults'"
        ).fetchone()
        assert check["status"] == "connected"
        assert check["detail"] == "ok"
        assert check["detail_json"] == "{}"
    finally:
        connection.close()


def test_v16_health_rows_follow_their_connector_on_delete() -> None:
    connection = _fresh()
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        _insert_connector(connection, "cn1", channel="instagram", provider="instagram-graph")
        connection.execute(
            "INSERT INTO connector_health_checks(connector_id, checked_at, status)"
            " VALUES ('cn1', 'now', 'connected')"
        )
        connection.execute(
            "INSERT INTO connector_health_checks(connector_id, checked_at, status)"
            " VALUES ('cn1', 'later', 'error')"
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM connector_health_checks"
            ).fetchone()[0]
            == 2
        )
        connection.execute("DELETE FROM channel_connectors WHERE connector_id = 'cn1'")
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM connector_health_checks"
            ).fetchone()[0]
            == 0
        )
    finally:
        connection.close()