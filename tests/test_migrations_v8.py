"""Schema v8 adds exactly one table, ``publication_records``, for Phase 6 publishing.

What these tests hold v8 to:

1. Fresh and upgraded databases agree: a new file and a real v7 file (built from
   ``SCHEMA_SQL`` + ``migrate_v5`` + ``migrate_v6`` + ``migrate_v7``) both end at
   the current version with the table present.
2. Additive only: every pre-existing table's DDL and every existing row survives.
3. Nothing is written on a second connect, and ``migrate_v8`` reports honestly what
   it did on the first call and nothing on the second.
4. The constraints are enforced where SQLite can enforce them: a unique
   idempotency key, the seven-state check, non-negative attempts, the 0/1 verified
   flag, one external identifier per platform, and the campaign foreign key.
"""

from __future__ import annotations

import sqlite3

import pytest

from lexbrief.storage.migrations import (
    SCHEMA_VERSION_V7,
    SCHEMA_VERSION_V8,
    V8_TABLES,
    V9_TABLES,
    V10_TABLES,
    V11_TABLES,
    V12_TABLES,
    V13_TABLES,
    V14_TABLES,
    V15_TABLES,
    V16_TABLES,
    V17_TABLES,
    has_v8,
    migrate_v5,
    migrate_v6,
    migrate_v7,
    migrate_v8,
)
from lexbrief.storage.repo import connect
from lexbrief.storage.schema import SCHEMA_SQL, SCHEMA_VERSION

NOW = "2026-12-16T09:00:00+00:00"


def _v7_database(path: str | None = None) -> sqlite3.Connection:
    """A database exactly as a v7 build left it: no publication_records table yet."""
    conn = sqlite3.connect(path or ":memory:", isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_SQL)
    migrate_v5(conn)
    migrate_v6(conn)
    migrate_v7(conn)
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
            " AND name NOT LIKE 'sqlite_%' AND name <> 'publication_records'"
        ).fetchall()
    }


def _seed_v7_rows(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO events (event_id, domain, title, event_date, article_count, status,"
        " created_at, updated_at) VALUES ('evt_v7', 'courts', 'A v7 event', '2026-12-15', 1,"
        " 'pending', ?, ?)",
        (NOW, NOW),
    )
    conn.execute(
        "INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, created_at,"
        " updated_at) VALUES ('brf_v7', 'evt_v7', 'deepseek-r1:latest', 'v3', 'ok', ?, ?)",
        (NOW, NOW),
    )
    conn.execute(
        "INSERT INTO campaigns (campaign_id, title, pillar_slug, state, created_at, updated_at)"
        " VALUES ('cmp_v7', 'A v7 campaign', 'law', 'DISCOVERED', ?, ?)",
        (NOW, NOW),
    )
    conn.execute(
        "INSERT INTO audit_logs (audit_id, created_at, actor, action, entity_type, entity_id,"
        " detail_json, prev_hash, entry_hash, source)"
        " VALUES ('aud_v7', ?, 'owner', 'editorial.campaign.created', 'campaign', 'cmp_v7',"
        " '{}', '', 'hash_v7', 'studio')",
        (NOW,),
    )


def _insert_publication(
    conn: sqlite3.Connection,
    *,
    publication_id: str = "pub_one",
    idempotency_key: str = "idem_one",
    campaign_id: str = "cmp_v7",
    platform: str = "mock",
    state: str = "ready",
    external_id: str = "",
    attempts: int = 0,
    verified: int = 0,
) -> None:
    conn.execute(
        """
        INSERT INTO publication_records (
            publication_id, campaign_id, platform, state, idempotency_key,
            external_id, attempts, verified, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            publication_id,
            campaign_id,
            platform,
            state,
            idempotency_key,
            external_id,
            attempts,
            verified,
            NOW,
            NOW,
        ),
    )


# -- shape ------------------------------------------------------------------


def test_a_fresh_database_records_the_current_version_and_the_publication_records_table() -> None:
    conn = connect(":memory:")
    try:
        assert SCHEMA_VERSION == "17"
        assert has_v8(conn)
        assert conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0] == "17"
        assert set(V8_TABLES) <= _tables(conn)
        versions = {
            str(row[0]) for row in conn.execute("SELECT version FROM schema_migrations")
        }
        assert {"6", "7", "8"} <= versions
    finally:
        conn.close()


def test_upgrading_a_v7_file_adds_only_the_new_table_and_keeps_every_row(tmp_path) -> None:
    path = tmp_path / "v7.db"
    conn = _v7_database(str(path))
    try:
        _seed_v7_rows(conn)
        assert has_v8(conn) is False
        before_ddl = _ddl_map(conn)
    finally:
        conn.close()

    upgraded = connect(path)
    try:
        assert has_v8(upgraded)
        assert upgraded.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0] == "17"
        assert set(V8_TABLES) <= _tables(upgraded)
        assert set(V9_TABLES) <= _tables(upgraded)
        # v10 adds tables of its own and adds lease/idempotency columns to jobs; v11 adds
        # the source/evidence tables; v12 adds legal intelligence tables, v13 the expert and
        # editorial tables, v14 the QC, review queue and incident tables, v15 the website,
        # newsletter and DNS-gate tables and v16 the distribution connector tables. The
        # v8-era tables other than jobs keep their exact DDL.
        later_tables = (
            set(V9_TABLES) | set(V10_TABLES) | set(V11_TABLES) | set(V12_TABLES)
            | set(V13_TABLES) | set(V14_TABLES) | set(V15_TABLES) | set(V16_TABLES) | set(V17_TABLES)
        )
        pre_v9 = {
            name: ddl
            for name, ddl in _ddl_map(upgraded).items()
            if name not in later_tables and name != "jobs"
        }
        assert pre_v9 == {
            name: ddl for name, ddl in before_ddl.items() if name != "jobs"
        }, "a pre-existing table moved"
        assert upgraded.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1
        assert upgraded.execute("SELECT COUNT(*) FROM briefs").fetchone()[0] == 1
        assert upgraded.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 1
        assert upgraded.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] == 1
        versions = {
            str(row[0]) for row in upgraded.execute("SELECT version FROM schema_migrations")
        }
        assert {"6", "7", "8"} <= versions
    finally:
        upgraded.close()


def test_a_second_connect_leaves_the_file_byte_for_byte_unchanged(tmp_path) -> None:
    path = tmp_path / "steady.db"
    first = connect(path)
    first.execute(
        "INSERT INTO campaigns (campaign_id, title, pillar_slug, state, created_at, updated_at)"
        " VALUES ('cmp_steady', 'Steady', 'law', 'DISCOVERED', ?, ?)",
        (NOW, NOW),
    )
    first.execute(
        "INSERT INTO publication_records (publication_id, campaign_id, platform,"
        " idempotency_key, created_at, updated_at) VALUES ('pub_steady', 'cmp_steady',"
        " 'mock', 'idem_steady', ?, ?)",
        (NOW, NOW),
    )
    first.close()
    before = path.read_bytes()

    second = connect(path)
    second.close()
    assert path.read_bytes() == before, "an ordinary connect must not dirty a v8 database"


# -- idempotence and version direction ----------------------------------------


def test_migrate_v8_reports_what_it_did_and_a_second_call_does_nothing() -> None:
    conn = _v7_database()
    try:
        outcome = migrate_v8(conn)
        assert outcome["applied"] is True
        assert outcome["previous_version"] == SCHEMA_VERSION_V7
        assert outcome["version"] == SCHEMA_VERSION_V8
        assert outcome["created_tables"] == list(V8_TABLES)
        first_applied = conn.execute(
            "SELECT applied_at FROM schema_migrations WHERE version = ?",
            (SCHEMA_VERSION_V8,),
        ).fetchone()[0]
        count_after_first = conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]

        again = migrate_v8(conn)
        assert again["applied"] is False
        assert again["created_tables"] == []
        assert conn.execute(
            "SELECT applied_at FROM schema_migrations WHERE version = ?",
            (SCHEMA_VERSION_V8,),
        ).fetchone()[0] == first_applied
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == count_after_first
    finally:
        conn.close()


def test_older_migrations_after_v8_do_not_stamp_an_older_version_back() -> None:
    conn = connect(":memory:")
    try:
        assert migrate_v7(conn)["applied"] is False
        assert migrate_v6(conn)["applied"] is False
        assert conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0] == "17"
        assert has_v8(conn)
    finally:
        conn.close()


# -- constraints ------------------------------------------------------------


def _seeded_campaign_conn() -> sqlite3.Connection:
    conn = connect(":memory:")
    conn.execute(
        "INSERT INTO campaigns (campaign_id, title, pillar_slug, state, created_at, updated_at)"
        " VALUES ('cmp_v7', 'Campaign', 'law', 'DISCOVERED', ?, ?)",
        (NOW, NOW),
    )
    return conn


def test_a_duplicate_idempotency_key_is_refused() -> None:
    conn = _seeded_campaign_conn()
    try:
        _insert_publication(conn, publication_id="pub_one", idempotency_key="idem_same")
        with pytest.raises(sqlite3.IntegrityError):
            _insert_publication(conn, publication_id="pub_two", idempotency_key="idem_same")
    finally:
        conn.close()


def test_only_the_seven_states_are_accepted() -> None:
    conn = _seeded_campaign_conn()
    try:
        for index, state in enumerate(
            ("ready", "scheduled", "publishing", "published", "failed", "needs_correction", "cancelled")
        ):
            _insert_publication(
                conn,
                publication_id=f"pub_{index}",
                idempotency_key=f"idem_{index}",
                state=state,
            )
        with pytest.raises(sqlite3.IntegrityError):
            _insert_publication(
                conn, publication_id="pub_bad", idempotency_key="idem_bad", state="posted"
            )
    finally:
        conn.close()


def test_attempts_cannot_be_negative_and_verified_is_zero_or_one() -> None:
    conn = _seeded_campaign_conn()
    try:
        with pytest.raises(sqlite3.IntegrityError):
            _insert_publication(
                conn, publication_id="pub_neg", idempotency_key="idem_neg", attempts=-1
            )
        with pytest.raises(sqlite3.IntegrityError):
            _insert_publication(
                conn, publication_id="pub_ver", idempotency_key="idem_ver", verified=2
            )
    finally:
        conn.close()


def test_external_id_is_unique_per_platform_only_when_present() -> None:
    conn = _seeded_campaign_conn()
    try:
        _insert_publication(
            conn,
            publication_id="pub_a",
            idempotency_key="idem_a",
            platform="mock",
            external_id="ext_1",
        )
        # Same platform, same external identifier: refused.
        with pytest.raises(sqlite3.IntegrityError):
            _insert_publication(
                conn,
                publication_id="pub_b",
                idempotency_key="idem_b",
                platform="mock",
                external_id="ext_1",
            )
        # Same identifier on another platform: fine.
        _insert_publication(
            conn,
            publication_id="pub_c",
            idempotency_key="idem_c",
            platform="website",
            external_id="ext_1",
        )
        # Empty external ids never collide.
        _insert_publication(conn, publication_id="pub_d", idempotency_key="idem_d")
        _insert_publication(conn, publication_id="pub_e", idempotency_key="idem_e")
    finally:
        conn.close()


def test_a_publication_must_belong_to_an_existing_campaign() -> None:
    conn = connect(":memory:")
    try:
        with pytest.raises(sqlite3.IntegrityError):
            _insert_publication(
                conn, publication_id="pub_orphan", idempotency_key="idem_orphan",
                campaign_id="cmp_missing",
            )
    finally:
        conn.close()
