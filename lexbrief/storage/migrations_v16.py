"""Schema v16 — distribution connector configuration, single-publisher rule and health history (spec §11, §18; R8).

Additive and idempotent like v15: every table and index uses ``IF NOT EXISTS``, no existing
table is altered and no row is written by the migration.

Tables:

* ``channel_connectors`` — the §11.2 connector configuration record: channel, account
  identity, provider, API version, docs link and retrieval date, permission scopes,
  connected status, credential reference (the name of a vault secret — never the raw
  secret), last health check, publisher enablement, cost model and fallback mode. A
  partial unique index on ``(channel) WHERE publisher_enabled = 1`` enforces FR-051 at
  the database level: at most one active publisher per channel.
* ``connector_health_checks`` — append-only trail of capability/health checks for a
  connector: status, detail text and a JSON snapshot. Nothing updates or deletes rows.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from lexbrief.sysinfo import utc_now

SCHEMA_VERSION_V16 = "16"

#: New tables introduced by v16 (spec §11.2, §18; R8).
V16_TABLES: tuple[str, ...] = (
    "channel_connectors",
    "connector_health_checks",
)

#: Indexes created by v16; checked for presence so a partially applied migration completes.
V16_INDEXES: tuple[str, ...] = (
    "idx_channel_connectors_active",
    "idx_channel_connectors_channel",
    "idx_connector_health_checks_connector",
)

MIGRATION_V16_SQL = """
CREATE TABLE IF NOT EXISTS channel_connectors (
    connector_id           TEXT PRIMARY KEY,
    channel                TEXT NOT NULL CHECK (channel IN (
                               'instagram', 'facebook', 'linkedin', 'youtube',
                               'x', 'threads', 'website'
                           )),
    provider               TEXT NOT NULL CHECK (length(trim(provider)) > 0),
    provider_label         TEXT NOT NULL DEFAULT '',
    api_version            TEXT NOT NULL DEFAULT '',
    docs_url               TEXT NOT NULL DEFAULT '',
    docs_retrieved_at      TEXT NOT NULL DEFAULT '',
    account_identity       TEXT NOT NULL DEFAULT '',
    account_id             TEXT NOT NULL DEFAULT '',
    permission_scopes_json TEXT NOT NULL DEFAULT '[]',
    connected_status       TEXT NOT NULL DEFAULT 'not_configured'
                           CHECK (connected_status IN (
                               'not_configured', 'connected', 'permission_missing',
                               'publishing_unavailable', 'error', 'disabled'
                           )),
    credential_ref         TEXT NOT NULL DEFAULT '',
    last_health_check_at   TEXT NOT NULL DEFAULT '',
    last_health_detail     TEXT NOT NULL DEFAULT '',
    publisher_enabled      INTEGER NOT NULL DEFAULT 0 CHECK (publisher_enabled IN (0, 1)),
    cost_model             TEXT NOT NULL DEFAULT 'unknown' CHECK (cost_model IN (
                               'free', 'official_quota', 'metered', 'unknown'
                           )),
    fallback_mode          TEXT NOT NULL DEFAULT 'manual_package' CHECK (fallback_mode IN (
                               'manual_package', 'queue', 'none'
                           )),
    live_verified          INTEGER NOT NULL DEFAULT 0 CHECK (live_verified IN (0, 1)),
    live_verification_ref  TEXT NOT NULL DEFAULT '',
    revoked_at             TEXT NOT NULL DEFAULT '',
    rate_limited_until     TEXT NOT NULL DEFAULT '',
    rate_limit_detail      TEXT NOT NULL DEFAULT '',
    detail_json            TEXT NOT NULL DEFAULT '{}',
    created_at             TEXT NOT NULL,
    updated_at             TEXT NOT NULL,
    UNIQUE (channel, provider)
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_channel_connectors_active
    ON channel_connectors (channel) WHERE publisher_enabled = 1;
CREATE INDEX IF NOT EXISTS idx_channel_connectors_channel
    ON channel_connectors (channel, connected_status);

CREATE TABLE IF NOT EXISTS connector_health_checks (
    check_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    connector_id TEXT NOT NULL
                 REFERENCES channel_connectors(connector_id) ON DELETE CASCADE,
    checked_at   TEXT NOT NULL,
    status       TEXT NOT NULL CHECK (status IN (
                     'not_configured', 'connected', 'permission_missing',
                     'publishing_unavailable', 'error', 'disabled'
                 )),
    detail       TEXT NOT NULL DEFAULT '',
    detail_json  TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_connector_health_checks_connector
    ON connector_health_checks (connector_id, checked_at);
"""


def _version_number(value: str) -> int:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return 0


def has_v16(connection: sqlite3.Connection) -> bool:
    """True when every v16 table and index exists."""
    names = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    if not set(V16_TABLES) <= names:
        return False
    indexes = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        ).fetchall()
    }
    return set(V16_INDEXES) <= indexes


def migrate_v16(connection: sqlite3.Connection) -> dict[str, Any]:
    """Apply the distribution connector schema (spec §11.2, §18; R8).

    Additive and re-runnable like v15: every table and index uses ``IF NOT EXISTS``. No
    existing table is altered and no row is written.
    """
    row = connection.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()
    before = str(row[0]) if row else ""
    existing = {
        str(item[0])
        for item in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    missing_tables = [name for name in V16_TABLES if name not in existing]
    indexes = {
        str(item[0])
        for item in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        ).fetchall()
    }
    missing_indexes = [name for name in V16_INDEXES if name not in indexes]
    if (
        not missing_tables
        and not missing_indexes
        and _version_number(before) >= int(SCHEMA_VERSION_V16)
    ):
        return {
            "previous_version": before,
            "version": SCHEMA_VERSION_V16,
            "created_tables": [],
            "created_indexes": [],
            "applied": False,
        }

    connection.executescript(MIGRATION_V16_SQL)

    fk_was_on = bool(connection.execute("PRAGMA foreign_keys").fetchone()[0])
    if fk_was_on:
        connection.execute("PRAGMA foreign_keys = OFF")
    try:
        connection.execute("BEGIN IMMEDIATE")
        detail = {
            "created_tables": missing_tables,
            "created_indexes": missing_indexes,
            "previous_version": before,
        }
        connection.execute(
            """
            INSERT INTO schema_migrations(version, applied_at, detail_json)
            VALUES (?, ?, ?)
            ON CONFLICT(version) DO UPDATE SET
                applied_at = excluded.applied_at,
                detail_json = excluded.detail_json
            """,
            (SCHEMA_VERSION_V16, utc_now(), json.dumps(detail, sort_keys=True)),
        )
        connection.execute(
            """
            INSERT INTO meta(key, value) VALUES('schema_version', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (SCHEMA_VERSION_V16,),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        if fk_was_on:
            connection.execute("PRAGMA foreign_keys = ON")

    return {
        "previous_version": before,
        "version": SCHEMA_VERSION_V16,
        "created_tables": missing_tables,
        "created_indexes": missing_indexes,
        "applied": bool(
            missing_tables
            or missing_indexes
            or _version_number(before) < int(SCHEMA_VERSION_V16)
        ),
    }
