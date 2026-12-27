"""Schema v9 adds exactly one table, ``experiments``, for the Phase 7 experiment registry.

What these tests hold v9 to:

1. Fresh and upgraded databases agree: a new file and a real v8 file (built from
   ``SCHEMA_SQL`` + ``migrate_v5`` .. ``migrate_v8``) both end at the current
   version with the table present.
2. Additive only: every pre-existing table's DDL and every existing row survives.
3. Nothing is written on a second connect, and ``migrate_v9`` reports honestly what
   it did on the first call and nothing on the second.
4. The constraints are enforced where SQLite can enforce them: the four-state check,
   ``minimum_n >= 1``, ``name NOT NULL`` and the documented defaults.
"""

from __future__ import annotations

import sqlite3

import pytest

from lexbrief.storage.migrations import (
    SCHEMA_VERSION_V8,
    SCHEMA_VERSION_V9,
    V9_TABLES,
    has_v9,
    migrate_v5,
    migrate_v6,
    migrate_v7,
    migrate_v8,
    migrate_v9,
)
from lexbrief.storage.repo import connect
from lexbrief.storage.schema import SCHEMA_SQL, SCHEMA_VERSION

NOW = "2026-12-16T09:00:00+00:00"


def _v8_database(path: str | None = None) -> sqlite3.Connection:
    """A database exactly as a v8 build left it: no experiments table yet."""
    conn = sqlite3.connect(path or ":memory:", isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_SQL)
    migrate_v5(conn)
    migrate_v6(conn)
    migrate_v7(conn)
    migrate_v8(conn)
    return conn


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }


def _ddl_map(conn: sqlite3.Connection) -> dict[str, str]:
    return {
        str(row["name"]): str(row["sql"])
        for row in conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'table'"
            " AND name NOT LIKE 'sqlite_%' AND name <> 'experiments'"
        ).fetchall()
    }


def _seed_v8_rows(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO events (event_id, domain, title, event_date, article_count, status,"
        " created_at, updated_at) VALUES ('evt_v8', 'courts', 'A v8 event', '2026-12-15', 1,"
        " 'pending', ?, ?)",
        (NOW, NOW),
    )
    conn.execute(
        "INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, created_at,"
        " updated_at) VALUES ('brf_v8', 'evt_v8', 'deepseek-r1:latest', 'v3', 'ok', ?, ?)",
        (NOW, NOW),
    )
    conn.execute(
        "INSERT INTO campaigns (campaign_id, title, pillar_slug, state, created_at, updated_at)"
        " VALUES ('cmp_v8', 'A v8 campaign', 'law', 'DISCOVERED', ?, ?)",
        (NOW, NOW),
    )
    conn.execute(
        "INSERT INTO publication_records (publication_id, campaign_id, platform,"
        " idempotency_key, created_at, updated_at) VALUES ('pub_v8', 'cmp_v8', 'mock',"
        " 'idem_v8', ?, ?)",
        (NOW, NOW),
    )


def _insert_experiment(
    conn: sqlite3.Connection,
    *,
    experiment_id: str = "exp_one",
    name: str = "Shorts versus documentary",
    status: str = "planned",
    minimum_n: int = 5,
) -> None:
    conn.execute(
        """
        INSERT INTO experiments (experiment_id, name, status, minimum_n, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (experiment_id, name, status, minimum_n, NOW, NOW),
    )


# -- shape ------------------------------------------------------------------


def test_a_fresh_database_records_the_current_version_and_the_experiments_table() -> None:
    conn = connect(":memory:")
    try:
        assert SCHEMA_VERSION == "17"
        assert has_v9(conn)
        assert conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0] == "17"
        assert set(V9_TABLES) <= _tables(conn)
        versions = {
            str(row[0]) for row in conn.execute("SELECT version FROM schema_migrations")
        }
        assert {"6", "7", "8", "9"} <= versions
    finally:
        conn.close()


def test_upgrading_a_v8_file_adds_only_the_new_table_and_keeps_every_row(tmp_path) -> None:
    path = tmp_path / "v8.db"
    conn = _v8_database(str(path))
    try:
        _seed_v8_rows(conn)
        assert has_v9(conn) is False
        before_ddl = _ddl_map(conn)
    finally:
        conn.close()

    upgraded = connect(path)
    try:
        assert has_v9(upgraded)
        assert upgraded.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0] == "17"
        assert set(V9_TABLES) <= _tables(upgraded)
        # v10 adds lease/idempotency columns to jobs and tables of its own; the other
        # pre-existing tables must keep their exact DDL.
        after_ddl = _ddl_map(upgraded)
        assert {
            name: ddl for name, ddl in after_ddl.items()
            if name in before_ddl and name != "jobs"
        } == {
            name: ddl for name, ddl in before_ddl.items() if name != "jobs"
        }, "a pre-existing table moved"
        assert upgraded.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1
        assert upgraded.execute("SELECT COUNT(*) FROM briefs").fetchone()[0] == 1
        assert upgraded.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 1
        assert upgraded.execute("SELECT COUNT(*) FROM publication_records").fetchone()[0] == 1
        versions = {
            str(row[0]) for row in upgraded.execute("SELECT version FROM schema_migrations")
        }
        assert {"6", "7", "8", "9"} <= versions
    finally:
        upgraded.close()


def test_a_second_connect_leaves_the_file_byte_for_byte_unchanged(tmp_path) -> None:
    path = tmp_path / "steady_v9.db"
    first = connect(path)
    first.execute(
        "INSERT INTO experiments (experiment_id, name, created_at, updated_at)"
        " VALUES ('exp_steady', 'Steady', ?, ?)",
        (NOW, NOW),
    )
    first.close()
    before = path.read_bytes()

    second = connect(path)
    second.close()
    assert path.read_bytes() == before, "an ordinary connect must not dirty a v9 database"


# -- idempotence and version direction ----------------------------------------


def test_migrate_v9_reports_what_it_did_and_a_second_call_does_nothing() -> None:
    conn = _v8_database()
    try:
        outcome = migrate_v9(conn)
        assert outcome["applied"] is True
        assert outcome["previous_version"] == SCHEMA_VERSION_V8
        assert outcome["version"] == SCHEMA_VERSION_V9
        assert outcome["created_tables"] == list(V9_TABLES)
        first_applied = conn.execute(
            "SELECT applied_at FROM schema_migrations WHERE version = ?",
            (SCHEMA_VERSION_V9,),
        ).fetchone()[0]

        again = migrate_v9(conn)
        assert again["applied"] is False
        assert again["created_tables"] == []
        assert conn.execute(
            "SELECT applied_at FROM schema_migrations WHERE version = ?",
            (SCHEMA_VERSION_V9,),
        ).fetchone()[0] == first_applied
    finally:
        conn.close()


def test_older_migrations_after_v9_do_not_stamp_an_older_version_back() -> None:
    conn = connect(":memory:")
    try:
        assert migrate_v8(conn)["applied"] is False
        assert migrate_v7(conn)["applied"] is False
        assert migrate_v6(conn)["applied"] is False
        assert conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0] == "17"
        assert has_v9(conn)
    finally:
        conn.close()


# -- constraints ------------------------------------------------------------


def test_only_the_four_states_are_accepted() -> None:
    conn = connect(":memory:")
    try:
        for index, status in enumerate(("planned", "running", "completed", "abandoned")):
            _insert_experiment(
                conn, experiment_id=f"exp_{index}", name=f"Experiment {index}", status=status
            )
        with pytest.raises(sqlite3.IntegrityError):
            _insert_experiment(conn, experiment_id="exp_bad", status="published")
    finally:
        conn.close()


def test_minimum_n_must_be_at_least_one_and_name_is_required() -> None:
    conn = connect(":memory:")
    try:
        with pytest.raises(sqlite3.IntegrityError):
            _insert_experiment(conn, experiment_id="exp_zero", minimum_n=0)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO experiments (experiment_id, name, created_at, updated_at)"
                " VALUES ('exp_null', NULL, ?, ?)",
                (NOW, NOW),
            )
    finally:
        conn.close()


def test_documented_defaults_apply_when_only_id_name_and_times_are_given() -> None:
    conn = connect(":memory:")
    try:
        conn.execute(
            "INSERT INTO experiments (experiment_id, name, created_at, updated_at)"
            " VALUES ('exp_defaults', 'Defaults', ?, ?)",
            (NOW, NOW),
        )
        row = conn.execute(
            "SELECT status, hypothesis, metric, minimum_n, detail_json, started_at, ended_at"
            " FROM experiments WHERE experiment_id = 'exp_defaults'"
        ).fetchone()
        assert row["status"] == "planned"
        assert row["hypothesis"] == ""
        assert row["metric"] == ""
        assert row["minimum_n"] == 5
        assert row["detail_json"] == "{}"
        assert row["started_at"] == ""
        assert row["ended_at"] == ""
    finally:
        conn.close()
