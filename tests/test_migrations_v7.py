"""Schema v7 is the Studio foundation: additive tables, nothing moved, nothing written on reopen.

The promises these tests hold v7 to:

1. **Fresh and upgraded databases agree.** ``connect()`` on a new file and ``migrate_v7`` on a real
   v6 file (built from ``SCHEMA_SQL`` + ``migrate_v5`` + ``migrate_v6``) both end at version 7 with
   every Studio table present.
2. **Every v6 row survives and every v5 table is still there, byte-identical DDL.** v7 only adds.
3. **Nothing is written on a second connect.** The file is compared before and after; this is the
   same guarantee v6 made, and it now holds with a third migration in the chain (``migrate_v6`` must
   not stamp 6 back over a 7).
4. **The constraints the brief asks for are enforced where SQLite can enforce them**: one default
   brand, one active approval per campaign, unique non-empty source URLs and topic URL hashes,
   six-only social statuses, no plaintext column on ``secret_refs``.
5. **Soft quotas are data, not ceilings.** Pillars summing past 100% insert without complaint; the
   editorial layer decides how to warn.
6. **The knowledge base FTS index stays in sync** when the SQLite build has FTS5, and its absence
   is recorded honestly instead of failing the migration.
"""

from __future__ import annotations

import sqlite3

import pytest

from lexbrief.storage.migrations import (
    SCHEMA_VERSION_V6,
    SCHEMA_VERSION_V7,
    V7_TABLES,
    has_v6,
    has_v7,
    migrate_v5,
    migrate_v6,
    migrate_v7,
)
from lexbrief.storage.repo import connect
from lexbrief.storage.schema import SCHEMA_SQL, SCHEMA_VERSION

NOW = "2026-12-16T06:30:00+00:00"


def _v6_database(path: str | None = None) -> sqlite3.Connection:
    """A database exactly as a v6 build left it: no Studio table exists yet."""
    conn = sqlite3.connect(path or ":memory:", isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_SQL)
    migrate_v5(conn)
    migrate_v6(conn)
    return conn


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }


def _ddl(conn: sqlite3.Connection, table: str) -> str:
    return str(
        conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
        ).fetchone()[0]
    )


def _seed_v6_rows(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO events (event_id, domain, title, event_date, article_count, status,"
        " created_at, updated_at) VALUES ('evt_v6', 'courts', 'A v6 event', '2026-12-15', 1,"
        " 'pending', ?, ?)",
        (NOW, NOW),
    )
    conn.execute(
        "INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, created_at,"
        " updated_at) VALUES ('brf_v6', 'evt_v6', 'deepseek-r1:latest', 'v3', 'ok', ?, ?)",
        (NOW, NOW),
    )
    conn.execute(
        "INSERT INTO provider_calls (provider_id, status, requested_at, cost_inr)"
        " VALUES ('ollama', 'ok', ?, 0)",
        (NOW,),
    )
    conn.execute(
        "INSERT INTO budget_ledger (entry_id, month, provider, model, input_tokens,"
        " output_tokens, usd, fx_rate, inr, created_at) VALUES ('ent_v6', '2026-12',"
        " 'anthropic', 'claude-haiku-5.5', 100, 50, 0.0001, 88.5, 0.0089, ?)",
        (NOW,),
    )


# -- shape ------------------------------------------------------------------


def test_a_fresh_database_records_the_current_version_and_every_studio_table() -> None:
    conn = connect(":memory:")
    try:
        assert SCHEMA_VERSION == "17"
        assert has_v6(conn) and has_v7(conn)
        assert conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0] == "17"
        names = _tables(conn)
        assert set(V7_TABLES) <= names
        versions = {
            str(row[0]) for row in conn.execute("SELECT version FROM schema_migrations")
        }
        assert {"6", "7"} <= versions
    finally:
        conn.close()


def test_the_v7_record_names_what_it_created_and_whether_fts5_is_present() -> None:
    conn = connect(":memory:")
    try:
        import json

        detail = json.loads(
            conn.execute(
                "SELECT detail_json FROM schema_migrations WHERE version = ?",
                (SCHEMA_VERSION_V7,),
            ).fetchone()[0]
        )
        assert detail["created_tables"] == list(V7_TABLES)
        assert detail["previous_version"] in ("5", "6")
        fts_present = "knowledge_fts" in _tables(conn)
        assert detail["fts5"] is fts_present, "the record must match reality"
    finally:
        conn.close()


# -- upgrading a real v6 database -------------------------------------------


def test_a_v6_database_upgrades_with_every_row_and_v5_ddl_intact(tmp_path) -> None:
    path = tmp_path / "v6.db"
    conn = _v6_database(str(path))
    _seed_v6_rows(conn)
    assert not has_v7(conn), "the fixture really is a v6 database"
    before_ddl = {
        table: _ddl(conn, table)
        for table in (
            "provider_calls",
            "agent_runs",
            "budget_ledger",
            "model_prices",
            "content_items",
            "evidence_claims",
            "briefs",
            "events",
        )
    }
    conn.close()

    upgraded = connect(path)
    try:
        assert has_v7(upgraded)
        assert upgraded.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0] == "17"
        assert set(V7_TABLES) <= _tables(upgraded)
        assert upgraded.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1
        assert upgraded.execute("SELECT COUNT(*) FROM briefs").fetchone()[0] == 1
        assert upgraded.execute("SELECT COUNT(*) FROM provider_calls").fetchone()[0] == 1
        assert upgraded.execute("SELECT COUNT(*) FROM budget_ledger").fetchone()[0] == 1
        assert upgraded.execute("SELECT COUNT(*) FROM model_prices").fetchone()[0] == 3
        for table, sql in before_ddl.items():
            assert _ddl(upgraded, table) == sql, f"{table} DDL moved"
        assert upgraded.execute("PRAGMA foreign_key_check").fetchall() == []
        versions = {
            str(row[0])
            for row in upgraded.execute("SELECT version FROM schema_migrations")
        }
        assert {"6", "7"} <= versions
    finally:
        upgraded.close()


def test_a_second_connect_leaves_the_file_byte_for_byte_unchanged(tmp_path) -> None:
    path = tmp_path / "steady.db"
    first = connect(path)
    first.execute(
        "INSERT INTO brand_profiles (profile_id, name, is_default, created_at, updated_at)"
        " VALUES ('brand_test', 'Test Brand', 1, ?, ?)",
        (NOW, NOW),
    )
    first.close()
    before = path.read_bytes()

    second = connect(path)
    second.close()
    assert path.read_bytes() == before, "an ordinary connect must not dirty a v7 database"


# -- idempotence and version direction ----------------------------------------


def test_migrate_v7_reports_what_it_did_and_a_second_call_does_nothing() -> None:
    conn = _v6_database()
    outcome = migrate_v7(conn)
    assert outcome["applied"] is True
    assert outcome["previous_version"] == SCHEMA_VERSION_V6
    assert outcome["version"] == SCHEMA_VERSION_V7
    assert outcome["created_tables"] == list(V7_TABLES)
    first_applied = conn.execute(
        "SELECT applied_at FROM schema_migrations WHERE version = ?",
        (SCHEMA_VERSION_V7,),
    ).fetchone()[0]

    again = migrate_v7(conn)
    assert again["applied"] is False
    assert again["created_tables"] == []
    assert conn.execute(
        "SELECT applied_at FROM schema_migrations WHERE version = ?",
        (SCHEMA_VERSION_V7,),
    ).fetchone()[0] == first_applied
    assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 2


def test_migrate_v6_after_v7_does_not_stamp_six_back_over_the_current_version() -> None:
    conn = connect(":memory:")
    try:
        outcome = migrate_v6(conn)
        assert outcome["applied"] is False
        assert conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0] == "17"
        applied_at_6 = conn.execute(
            "SELECT applied_at FROM schema_migrations WHERE version = '6'"
        ).fetchone()[0]
        migrate_v7(conn)
        assert conn.execute(
            "SELECT applied_at FROM schema_migrations WHERE version = '6'"
        ).fetchone()[0] == applied_at_6
    finally:
        conn.close()


# -- constraints ------------------------------------------------------------


def test_only_one_brand_profile_can_be_the_default() -> None:
    conn = connect(":memory:")
    try:
        conn.execute(
            "INSERT INTO brand_profiles (profile_id, name, is_default, created_at, updated_at)"
            " VALUES ('brand_a', 'A', 1, ?, ?)",
            (NOW, NOW),
        )
        conn.execute(
            "INSERT INTO brand_profiles (profile_id, name, is_default, created_at, updated_at)"
            " VALUES ('brand_b', 'B', 0, ?, ?)",
            (NOW, NOW),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO brand_profiles (profile_id, name, is_default, created_at,"
                " updated_at) VALUES ('brand_c', 'C', 1, ?, ?)",
                (NOW, NOW),
            )
    finally:
        conn.close()


def test_soft_quota_pillars_may_sum_past_one_hundred() -> None:
    conn = connect(":memory:")
    try:
        conn.execute(
            "INSERT INTO brand_profiles (profile_id, name, is_default, created_at, updated_at)"
            " VALUES ('brand_a', 'A', 1, ?, ?)",
            (NOW, NOW),
        )
        for slug, pct in (("law", 35), ("tech", 30), ("business", 20), ("auto", 15)):
            conn.execute(
                "INSERT INTO brand_pillars (pillar_id, profile_id, name, slug, allocation_pct,"
                " allocation_soft, created_at, updated_at) VALUES (?, 'brand_a', ?, ?, ?, 1, ?, ?)",
                (f"pil_{slug}", slug.title(), slug, pct, NOW, NOW),
            )
        # A fifth pillar taking the total to 110% is data, not a database error.
        conn.execute(
            "INSERT INTO brand_pillars (pillar_id, profile_id, name, slug, allocation_pct,"
            " allocation_soft, created_at, updated_at) VALUES ('pil_extra', 'brand_a', 'Extra',"
            " 'extra', 10, 1, ?, ?)",
            (NOW, NOW),
        )
        total = conn.execute("SELECT SUM(allocation_pct) FROM brand_pillars").fetchone()[0]
        assert total == 110
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO brand_pillars (pillar_id, profile_id, name, slug, allocation_pct,"
                " created_at, updated_at) VALUES ('pil_bad', 'brand_a', 'Bad', 'bad', 101, ?, ?)",
                (NOW, NOW),
            )
    finally:
        conn.close()


def test_one_active_approval_per_campaign() -> None:
    conn = connect(":memory:")
    try:
        conn.execute(
            "INSERT INTO campaigns (campaign_id, title, state, created_at, updated_at)"
            " VALUES ('camp_1', 'A campaign', 'APPROVED', ?, ?)",
            (NOW, NOW),
        )
        conn.execute(
            "INSERT INTO campaign_approvals (approval_id, campaign_id, approved_at, content_hash,"
            " status, created_at) VALUES ('apr_1', 'camp_1', ?, 'hash-1', 'active', ?)",
            (NOW, NOW),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO campaign_approvals (approval_id, campaign_id, approved_at,"
                " content_hash, status, created_at) VALUES ('apr_2', 'camp_1', ?, 'hash-2',"
                " 'active', ?)",
                (NOW, NOW),
            )
        conn.execute(
            "INSERT INTO campaign_approvals (approval_id, campaign_id, approved_at, content_hash,"
            " status, created_at) VALUES ('apr_3', 'camp_1', ?, 'hash-2', 'invalidated', ?)",
            (NOW, NOW),
        )
        assert conn.execute(
            "SELECT COUNT(*) FROM campaign_approvals WHERE campaign_id = 'camp_1'"
        ).fetchone()[0] == 2
    finally:
        conn.close()


def test_research_source_urls_and_topic_url_hashes_are_unique_only_when_present() -> None:
    conn = connect(":memory:")
    try:
        conn.execute(
            "INSERT INTO research_sources (source_id, name, url, created_at, updated_at)"
            " VALUES ('src_1', 'One', 'https://example.test/feed.xml', ?, ?)",
            (NOW, NOW),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO research_sources (source_id, name, url, created_at, updated_at)"
                " VALUES ('src_2', 'Duplicate', 'https://example.test/feed.xml', ?, ?)",
                (NOW, NOW),
            )
        # Empty URLs are drafts and do not collide with one another.
        for index in range(2):
            conn.execute(
                "INSERT INTO research_sources (source_id, name, url, created_at, updated_at)"
                " VALUES (?, 'Draft', '', ?, ?)",
                (f"src_draft{index}", NOW, NOW),
            )
        conn.execute(
            "INSERT INTO discovered_topics (topic_id, title, url_hash, published_at, event_date,"
            " created_at, updated_at) VALUES ('top_1', 'One', 'hash-a', '2026-12-14T09:00:00Z',"
            " '2026-12-10', ?, ?)",
            (NOW, NOW),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO discovered_topics (topic_id, title, url_hash, created_at, updated_at)"
                " VALUES ('top_2', 'Duplicate', 'hash-a', ?, ?)",
                (NOW, NOW),
            )
        dates = conn.execute(
            "SELECT published_at, event_date, retrieved_at FROM discovered_topics"
            " WHERE topic_id = 'top_1'"
        ).fetchone()
        assert dates["published_at"] == "2026-12-14T09:00:00Z"
        assert dates["event_date"] == "2026-12-10"
        assert dates["retrieved_at"] == "", "retrieval time is stored separately, never defaulted"
    finally:
        conn.close()


def test_social_account_status_accepts_only_the_six_documented_states() -> None:
    conn = connect(":memory:")
    try:
        for state in (
            "not_configured",
            "connected",
            "permission_missing",
            "publishing_unavailable",
            "error",
            "disabled",
        ):
            conn.execute(
                "INSERT INTO social_accounts (account_id, platform, account_name, status,"
                " created_at, updated_at) VALUES (?, 'youtube', ?, ?, ?, ?)",
                (f"acct_{state}", state, state, NOW, NOW),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO social_accounts (account_id, platform, account_name, status,"
                " created_at, updated_at) VALUES ('acct_bad', 'youtube', 'bad', 'live', ?, ?)",
                (NOW, NOW),
            )
    finally:
        conn.close()


def test_secret_refs_has_no_column_for_a_plaintext_secret() -> None:
    conn = connect(":memory:")
    try:
        columns = {
            str(row[1]) for row in conn.execute("PRAGMA table_info(secret_refs)").fetchall()
        }
        assert columns == {
            "ref_id",
            "name",
            "provider",
            "purpose",
            "storage",
            "file_name",
            "fingerprint",
            "status",
            "rotated_at",
            "revoked_at",
            "created_at",
            "updated_at",
        }
        forbidden = {"value", "secret", "plaintext", "password", "token", "api_key"}
        assert not (columns & forbidden)
    finally:
        conn.close()


def test_audit_logs_sequence_and_unique_audit_id() -> None:
    conn = connect(":memory:")
    try:
        for audit_id in ("aud_1", "aud_2"):
            conn.execute(
                "INSERT INTO audit_logs (audit_id, created_at, actor, action, entry_hash)"
                " VALUES (?, ?, 'owner', 'test.action', ?)",
                (audit_id, NOW, f"hash-{audit_id}"),
            )
        rows = conn.execute("SELECT seq, audit_id FROM audit_logs ORDER BY seq").fetchall()
        assert [(row["seq"], row["audit_id"]) for row in rows] == [(1, "aud_1"), (2, "aud_2")]
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO audit_logs (audit_id, created_at, action, entry_hash)"
                " VALUES ('aud_1', ?, 'test.action', 'hash-dup')",
                (NOW,),
            )
    finally:
        conn.close()


def test_workflow_stage_cascade_and_attempts_check() -> None:
    conn = connect(":memory:")
    try:
        conn.execute(
            "INSERT INTO workflow_runs (run_id, kind, status, created_at, updated_at)"
            " VALUES ('wfr_1', 'newsroom_run', 'queued', ?, ?)",
            (NOW, NOW),
        )
        conn.execute(
            "INSERT INTO workflow_stages (stage_id, run_id, stage, sequence, created_at,"
            " updated_at) VALUES ('wfs_1', 'wfr_1', 'discover', 1, ?, ?)",
            (NOW, NOW),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO workflow_stages (stage_id, run_id, stage, sequence, attempts,"
                " created_at, updated_at) VALUES ('wfs_2', 'wfr_1', 'score', 2, -1, ?, ?)",
                (NOW, NOW),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO workflow_stages (stage_id, run_id, stage, sequence, created_at,"
                " updated_at) VALUES ('wfs_3', 'wfr_1', 'discover', 3, ?, ?)",
                (NOW, NOW),
            )
        conn.execute("DELETE FROM workflow_runs WHERE run_id = 'wfr_1'")
        assert conn.execute("SELECT COUNT(*) FROM workflow_stages").fetchone()[0] == 0
    finally:
        conn.close()


def test_goal_measurements_require_a_value_and_cascade_with_their_goal() -> None:
    conn = connect(":memory:")
    try:
        conn.execute(
            "INSERT INTO goals (goal_id, title, status, source_status, created_at, updated_at)"
            " VALUES ('goal_1', 'Publish weekly', 'unset', 'unset', ?, ?)",
            (NOW, NOW),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO goal_measurements (measurement_id, goal_id, value, retrieved_at,"
                " created_at) VALUES ('mea_null', 'goal_1', NULL, ?, ?)",
                (NOW, NOW),
            )
        conn.execute(
            "INSERT INTO goal_measurements (measurement_id, goal_id, value, method, retrieved_at,"
            " created_at) VALUES ('mea_1', 'goal_1', 0, 'manual', ?, ?)",
            (NOW, NOW),
        )
        assert conn.execute("SELECT value FROM goal_measurements").fetchone()[0] == 0
        conn.execute("DELETE FROM goals WHERE goal_id = 'goal_1'")
        assert conn.execute("SELECT COUNT(*) FROM goal_measurements").fetchone()[0] == 0
    finally:
        conn.close()


# -- knowledge base full-text index ------------------------------------------


def test_knowledge_fts_stays_in_sync_with_its_table() -> None:
    conn = connect(":memory:")
    try:
        if "knowledge_fts" not in _tables(conn):
            pytest.skip("this SQLite build has no FTS5 module")
        conn.execute(
            "INSERT INTO knowledge_entries (entry_id, kind, title, body, created_at, updated_at)"
            " VALUES ('kn_1', 'note', 'Inflation and rate decisions', 'A note on monetary policy',"
            " ?, ?)",
            (NOW, NOW),
        )
        hit = conn.execute(
            "SELECT entry_id FROM knowledge_fts WHERE knowledge_fts MATCH 'inflation'"
        ).fetchall()
        assert [row[0] for row in hit] == ["kn_1"]
        conn.execute(
            "UPDATE knowledge_entries SET title = 'Monetary policy review' WHERE entry_id = 'kn_1'"
        )
        assert conn.execute(
            "SELECT COUNT(*) FROM knowledge_fts WHERE knowledge_fts MATCH 'inflation'"
        ).fetchone()[0] == 0
        assert conn.execute(
            "SELECT COUNT(*) FROM knowledge_fts WHERE knowledge_fts MATCH 'monetary'"
        ).fetchone()[0] == 1
        conn.execute("DELETE FROM knowledge_entries WHERE entry_id = 'kn_1'")
        assert conn.execute("SELECT COUNT(*) FROM knowledge_fts").fetchone()[0] == 0
    finally:
        conn.close()
