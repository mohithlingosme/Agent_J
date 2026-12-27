"""Schema v10 adds durable-execution state: job leases/idempotency and two new tables.

What these tests hold v10 to:

1. Fresh and upgraded databases agree on the current version, the six new ``jobs``
   columns, ``hosting_costs``, ``workers`` and the partial unique idempotency index.
2. An upgrade from a real v9 file keeps every job row's values, backfills
   ``idempotency_key = job_id`` and adds only the documented columns/tables.
3. A second connect writes nothing; ``migrate_v10`` reports honestly what it did.
4. The new constraints are enforced: worker status, hosting category, non-negative
   hosting amount, estimate flag, and uniqueness of non-empty idempotency keys.
"""

from __future__ import annotations

import sqlite3

import pytest

from lexbrief.jobs import JobStore
from lexbrief.storage.migrations import (
    SCHEMA_VERSION_V9,
    SCHEMA_VERSION_V10,
    V10_JOB_COLUMN_NAMES,
    V10_TABLES,
    has_v10,
    migrate_v5,
    migrate_v6,
    migrate_v7,
    migrate_v8,
    migrate_v9,
    migrate_v10,
)
from lexbrief.storage.repo import connect
from lexbrief.storage.schema import SCHEMA_SQL, SCHEMA_VERSION

NOW = "2026-12-17T06:00:00+00:00"


def _v9_database(path: str | None = None) -> sqlite3.Connection:
    """A database exactly as a v9 build left it: jobs without the lease columns."""
    conn = sqlite3.connect(path or ":memory:", isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_SQL)
    migrate_v5(conn)
    migrate_v6(conn)
    migrate_v7(conn)
    migrate_v8(conn)
    migrate_v9(conn)
    return conn


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }


def _job_columns(conn: sqlite3.Connection) -> list[str]:
    return [
        str(row[1]) for row in conn.execute("PRAGMA table_info(jobs)").fetchall()
    ]


def _seed_v9_jobs(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        INSERT INTO jobs (
            job_id, kind, title, status, message, payload_json, priority,
            attempts, run_after, claimed_by, created_at, started_at, finished_at,
            updated_at
        ) VALUES ('job_old', 'publish.dispatch', 'Send it', 'ok', 'sent', ?, 10,
                  1, '', 'publish', ?, ?, ?, ?)
        """,
        ('{"publication_id": "pub_1"}', NOW, NOW, NOW, NOW),
    )
    conn.execute(
        "INSERT INTO events (event_id, domain, title, created_at, updated_at)"
        " VALUES ('evt_1', 'law', 'Old event', ?, ?)",
        (NOW, NOW),
    )


# -- shape ------------------------------------------------------------------


def test_a_fresh_database_records_v10_with_the_new_columns_and_tables() -> None:
    conn = connect(":memory:")
    try:
        assert SCHEMA_VERSION == "17"
        assert has_v10(conn)
        stored = conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        assert stored == "17"
        columns = _job_columns(conn)
        assert set(columns) >= {
            "lease_owner",
            "lease_expires_at",
            "heartbeat_at",
            "idempotency_key",
            "max_attempts",
            "timeout_seconds",
        }
        assert set(V10_TABLES) <= _tables(conn)
        index = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'index'"
            " AND name = 'idx_jobs_idempotency'"
        ).fetchone()
        assert index is not None and "idempotency_key" in index[0]
        versions = {
            str(row[0])
            for row in conn.execute("SELECT version FROM schema_migrations")
        }
        assert {"6", "7", "8", "9", "10"} <= versions
    finally:
        conn.close()


def test_upgrading_a_v9_file_adds_columns_and_backfills_the_idempotency_key(tmp_path) -> None:
    path = tmp_path / "v9.db"
    raw = _v9_database(str(path))
    try:
        _seed_v9_jobs(raw)
        assert has_v10(raw) is False
        assert "lease_owner" not in _job_columns(raw)
    finally:
        raw.close()

    upgraded = connect(path)
    try:
        assert has_v10(upgraded)
        assert upgraded.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0] == "17"
        row = dict(
            upgraded.execute("SELECT * FROM jobs WHERE job_id = 'job_old'").fetchone()
        )
        assert row["title"] == "Send it" and row["status"] == "ok"
        assert row["payload_json"] == '{"publication_id": "pub_1"}'
        assert row["attempts"] == 1 and row["claimed_by"] == "publish"
        assert row["idempotency_key"] == "job_old", "legacy rows get their job_id as key"
        assert row["lease_owner"] == "" and row["lease_expires_at"] == ""
        assert row["heartbeat_at"] == ""
        assert row["max_attempts"] == 0 and row["timeout_seconds"] == 0
        assert upgraded.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1
        versions = {
            str(item[0])
            for item in upgraded.execute("SELECT version FROM schema_migrations")
        }
        assert "10" in versions
        assert upgraded.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        upgraded.close()


def test_a_second_connect_leaves_the_v10_file_byte_for_byte_unchanged(tmp_path) -> None:
    path = tmp_path / "steady_v10.db"
    first = connect(path)
    first.execute(
        "INSERT INTO jobs (job_id, kind, title, status, created_at, updated_at,"
        " idempotency_key) VALUES ('job_steady', 'brief', 'Steady', 'queued', ?, ?,"
        " 'key_steady')",
        (NOW, NOW),
    )
    first.close()
    before = path.read_bytes()

    second = connect(path)
    second.close()
    assert path.read_bytes() == before, "an ordinary connect must not dirty a v10 database"


# -- reporting and idempotence ---------------------------------------------


def test_migrate_v10_reports_what_it_did_and_a_second_call_does_nothing() -> None:
    conn = _v9_database()
    try:
        outcome = migrate_v10(conn)
        assert outcome["applied"] is True
        assert outcome["previous_version"] == SCHEMA_VERSION_V9
        assert outcome["version"] == SCHEMA_VERSION_V10
        assert sorted(outcome["created_tables"]) == sorted(V10_TABLES)
        assert sorted(outcome["added_columns"]) == sorted(V10_JOB_COLUMN_NAMES)
        first_applied = conn.execute(
            "SELECT applied_at FROM schema_migrations WHERE version = ?",
            (SCHEMA_VERSION_V10,),
        ).fetchone()[0]
        count_after_first = conn.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone()[0]

        again = migrate_v10(conn)
        assert again["applied"] is False
        assert again["created_tables"] == [] and again["added_columns"] == []
        assert conn.execute(
            "SELECT applied_at FROM schema_migrations WHERE version = ?",
            (SCHEMA_VERSION_V10,),
        ).fetchone()[0] == first_applied
        assert conn.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone()[0] == count_after_first
    finally:
        conn.close()


def test_older_migrations_after_v10_do_not_stamp_an_older_version_back() -> None:
    conn = connect(":memory:")
    try:
        assert migrate_v9(conn)["applied"] is False
        assert migrate_v8(conn)["applied"] is False
        assert conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0] == "17"
        assert has_v10(conn)
    finally:
        conn.close()


def test_an_existing_job_store_reads_and_writes_through_the_new_columns() -> None:
    conn = connect(":memory:")
    try:
        store = JobStore(conn)
        created = store.create("brief", "Draft", job_id="job_1", idempotency_key="key_1")
        assert created["idempotency_key"] == "key_1"
        assert store.create("brief", "Again", idempotency_key="key_1")["job_id"] == "job_1"
        claimed = store.claim(worker="w1", now=NOW)
        assert claimed is not None and claimed["job_id"] == "job_1"
        assert claimed["lease_owner"] == "w1" and claimed["attempts"] == 1
    finally:
        conn.close()


# -- constraints ------------------------------------------------------------


def test_only_documented_worker_statuses_are_accepted() -> None:
    conn = connect(":memory:")
    try:
        conn.execute(
            "INSERT INTO workers (worker_id, status, started_at, updated_at)"
            " VALUES ('w_ok', 'running', ?, ?)",
            (NOW, NOW),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO workers (worker_id, status, started_at, updated_at)"
                " VALUES ('w_bad', 'sleeping', ?, ?)",
                (NOW, NOW),
            )
    finally:
        conn.close()


def test_hosting_cost_constraints_are_enforced() -> None:
    conn = connect(":memory:")
    try:
        conn.execute(
            "INSERT INTO hosting_costs (entry_id, month, category, amount_inr,"
            " created_at, updated_at) VALUES ('hc_1', '2026-12', 'compute', 0, ?, ?)",
            (NOW, NOW),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO hosting_costs (entry_id, month, category, amount_inr,"
                " created_at, updated_at) VALUES ('hc_2', '2026-12', 'compute', -1, ?, ?)",
                (NOW, NOW),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO hosting_costs (entry_id, month, category, amount_inr,"
                " created_at, updated_at) VALUES ('hc_3', '2026-12', 'bribes', 1, ?, ?)",
                (NOW, NOW),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO hosting_costs (entry_id, month, category, amount_inr,"
                " is_estimate, created_at, updated_at)"
                " VALUES ('hc_4', '2026-12', 'compute', 1, 2, ?, ?)",
                (NOW, NOW),
            )
    finally:
        conn.close()


def test_non_empty_idempotency_keys_are_unique_but_empty_ones_are_not() -> None:
    conn = connect(":memory:")
    try:
        conn.execute(
            "INSERT INTO jobs (job_id, kind, status, created_at, updated_at,"
            " idempotency_key) VALUES ('a', 'brief', 'queued', ?, ?, 'same_key')",
            (NOW, NOW),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO jobs (job_id, kind, status, created_at, updated_at,"
                " idempotency_key) VALUES ('b', 'brief', 'queued', ?, ?, 'same_key')",
                (NOW, NOW),
            )
        conn.execute(
            "INSERT INTO jobs (job_id, kind, status, created_at, updated_at,"
            " idempotency_key) VALUES ('c', 'brief', 'queued', ?, ?, '')",
            (NOW, NOW),
        )
        conn.execute(
            "INSERT INTO jobs (job_id, kind, status, created_at, updated_at,"
            " idempotency_key) VALUES ('d', 'brief', 'queued', ?, ?, '')",
            (NOW, NOW),
        )
        assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 3
    finally:
        conn.close()
