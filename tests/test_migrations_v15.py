"""Schema v15: website pages, revisions, redirects, deploys, newsletter and DNS gate.

The migration is additive and re-runnable; these tests open only in-memory databases.
"""

from __future__ import annotations

import sqlite3

import pytest

from lexbrief.storage.migrations import (
    SCHEMA_VERSION_V15,
    V15_INDEXES,
    V15_TABLES,
    has_v15,
    migrate_v15,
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


def test_fresh_database_is_current_version_with_all_r7_tables_and_indexes() -> None:
    connection = _fresh()
    try:
        assert SCHEMA_VERSION_V15 == "15"
        version = connection.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        assert version == SCHEMA_VERSION
        assert has_v15(connection) is True
        assert set(V15_TABLES) <= _tables(connection)
        assert set(V15_INDEXES) <= _indexes(connection)
        applied = connection.execute(
            "SELECT COUNT(*) FROM schema_migrations WHERE version = ?",
            (SCHEMA_VERSION_V15,),
        ).fetchone()[0]
        assert applied == 1
        assert len(V15_TABLES) == 8
        assert len(V15_INDEXES) == 9
    finally:
        connection.close()


def test_v15_rerun_is_a_noop() -> None:
    connection = _fresh()
    try:
        before = connection.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone()[0]
        result = migrate_v15(connection)
        assert result["applied"] is False
        assert result["created_tables"] == []
        assert result["created_indexes"] == []
        assert result["version"] == "15"
        after = connection.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone()[0]
        assert after == before
    finally:
        connection.close()


def test_v14_database_upgrades_to_v15() -> None:
    connection = _fresh()
    try:
        # Roll the in-memory database back to its v14 shape.
        for table in V15_TABLES:
            connection.execute(f"DROP TABLE IF EXISTS {table}")
        connection.execute("DELETE FROM schema_migrations WHERE version = ?", ("15",))
        connection.execute(
            "UPDATE meta SET value = '14' WHERE key = 'schema_version'"
        )
        connection.commit()
        assert has_v15(connection) is False

        first = migrate_v15(connection)
        assert first["applied"] is True
        assert first["previous_version"] == "14"
        assert set(first["created_tables"]) == set(V15_TABLES)
        assert set(first["created_indexes"]) == set(V15_INDEXES)
        assert has_v15(connection) is True
        version = connection.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        assert version == "15"

        second = migrate_v15(connection)
        assert second["applied"] is False
        assert second["created_tables"] == []
    finally:
        connection.close()


def test_v15_partial_schema_is_completed_without_touching_existing_rows() -> None:
    connection = _fresh()
    try:
        connection.execute(
            "INSERT INTO site_pages(page_id, page_type, slug, title, status, created_at, updated_at)"
            " VALUES ('pg_keep', 'about', 'about', 'About', 'draft', 'now', 'now')"
        )
        connection.execute("DROP TABLE dns_change_requests")
        connection.execute("DROP INDEX idx_site_deploys_env")
        connection.execute("DELETE FROM schema_migrations WHERE version = ?", ("15",))
        connection.execute(
            "UPDATE meta SET value = '14' WHERE key = 'schema_version'"
        )
        connection.commit()
        assert has_v15(connection) is False

        result = migrate_v15(connection)
        assert result["applied"] is True
        assert result["created_tables"] == ["dns_change_requests"]
        assert set(result["created_indexes"]) == {
            "idx_site_deploys_env",
            "idx_dns_change_requests_status",
        }
        assert has_v15(connection) is True
        kept = connection.execute(
            "SELECT COUNT(*) FROM site_pages WHERE page_id = 'pg_keep'"
        ).fetchone()[0]
        assert kept == 1
    finally:
        connection.close()


def test_v15_tables_enforce_their_check_constraints() -> None:
    connection = _fresh()
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO site_pages(page_id, page_type, slug, title, created_at, updated_at)"
                " VALUES ('p1', 'blog', 'blog', 'Blog', 'now', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO site_pages(page_id, page_type, slug, title, created_at, updated_at)"
                " VALUES ('p2', 'about', '   ', 'About', 'now', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO site_pages(page_id, page_type, slug, title, status, created_at, updated_at)"
                " VALUES ('p3', 'about', 'about', 'About', 'live', 'now', 'now')"
            )
        connection.execute(
            "INSERT INTO site_pages(page_id, page_type, slug, title, created_at, updated_at)"
            " VALUES ('p4', 'about', 'about', 'About', 'now', 'now')"
        )
        row = connection.execute(
            "SELECT status, current_revision, published_at FROM site_pages WHERE page_id = 'p4'"
        ).fetchone()
        assert row["status"] == "draft"
        assert row["current_revision"] == 0
        assert row["published_at"] == ""
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO site_pages(page_id, page_type, slug, title, created_at, updated_at)"
                " VALUES ('p5', 'about', 'about', 'Duplicate', 'now', 'now')"
            )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO site_page_revisions(revision_id, page_id, revision_number, created_at)"
                " VALUES ('r1', 'p4', 0, 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO site_page_revisions(revision_id, page_id, revision_number, autosaved, created_at)"
                " VALUES ('r2', 'p4', 1, 2, 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO site_page_revisions(revision_id, page_id, revision_number, created_at)"
                " VALUES ('r3', 'missing', 1, 'now')"
            )
        connection.execute(
            "INSERT INTO site_page_revisions(revision_id, page_id, revision_number, created_at)"
            " VALUES ('r4', 'p4', 1, 'now')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO site_page_revisions(revision_id, page_id, revision_number, created_at)"
                " VALUES ('r5', 'p4', 1, 'now')"
            )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO site_redirects(redirect_id, from_path, to_path, created_at)"
                " VALUES ('d1', 'old', '/new/', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO site_redirects(redirect_id, from_path, to_path, created_at)"
                " VALUES ('d2', '/same/', '/same/', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO site_redirects(redirect_id, from_path, to_path, status_code, created_at)"
                " VALUES ('d3', '/old/', '/new/', 200, 'now')"
            )
        connection.execute(
            "INSERT INTO site_redirects(redirect_id, from_path, to_path, created_at)"
            " VALUES ('d4', '/old/', '/new/', 'now')"
        )
        redirect = connection.execute(
            "SELECT status_code, active FROM site_redirects WHERE redirect_id = 'd4'"
        ).fetchone()
        assert redirect["status_code"] == 301
        assert redirect["active"] == 1
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO site_redirects(redirect_id, from_path, to_path, created_at)"
                " VALUES ('d5', '/old/', '/other/', 'now')"
            )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO site_deploys(deploy_id, environment, status, manifest_json, manifest_sha256, created_at)"
                " VALUES ('dep1', 'qa', 'built', '{}', ?, 'now')",
                ("a" * 64,),
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO site_deploys(deploy_id, environment, status, manifest_json, manifest_sha256, created_at)"
                " VALUES ('dep2', 'staging', 'built', '{}', 'short', 'now')"
            )
        connection.execute(
            "INSERT INTO site_deploys(deploy_id, environment, status, manifest_json, manifest_sha256, created_at)"
            " VALUES ('dep3', 'staging', 'built', '{}', ?, 'now')",
            ("a" * 64,),
        )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO newsletter_subscribers(subscriber_id, status, created_at, updated_at)"
                " VALUES ('s1', 'subscribed', 'now', 'now')"
            )
        connection.execute(
            "INSERT INTO newsletter_subscribers(subscriber_id, email_norm, created_at, updated_at)"
            " VALUES ('s2', NULL, 'now', 'now')"
        )
        connection.execute(
            "INSERT INTO newsletter_subscribers(subscriber_id, email_norm, created_at, updated_at)"
            " VALUES ('s3', NULL, 'now', 'now')"
        )
        connection.execute(
            "INSERT INTO newsletter_subscribers(subscriber_id, email_norm, created_at, updated_at)"
            " VALUES ('s4', 'a@example.com', 'now', 'now')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO newsletter_subscribers(subscriber_id, email_norm, created_at, updated_at)"
                " VALUES ('s5', 'a@example.com', 'now', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO newsletter_events(subscriber_id, event, created_at)"
                " VALUES ('s2', 'clicked', 'now')"
            )
        connection.execute(
            "INSERT INTO newsletter_events(subscriber_id, event, created_at)"
            " VALUES ('s2', 'consent', 'now')"
        )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO dns_zone_backups(backup_id, zone, records_json, digest, taken_at)"
                " VALUES ('b1', 'example.com', '[]', 'short', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO dns_zone_backups(backup_id, zone, records_json, digest, taken_at)"
                " VALUES ('b2', '   ', '[]', ?, 'now')",
                ("a" * 64,),
            )
        connection.execute(
            "INSERT INTO dns_zone_backups(backup_id, zone, records_json, digest, taken_at)"
            " VALUES ('b3', 'example.com', '[]', ?, 'now')",
            ("a" * 64,),
        )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO dns_change_requests(request_id, zone, record_type, record_name, proposed_value, created_at, updated_at)"
                " VALUES ('c1', 'example.com', 'PTR', 'www', 'x', 'now', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO dns_change_requests(request_id, zone, record_type, record_name, proposed_value, status, created_at, updated_at)"
                " VALUES ('c2', 'example.com', 'A', 'www', 'x', 'done', 'now', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO dns_change_requests(request_id, zone, record_type, record_name, proposed_value, created_at, updated_at)"
                " VALUES ('c3', 'example.com', 'A', 'www', '   ', 'now', 'now')"
            )
        connection.execute(
            "INSERT INTO dns_change_requests(request_id, zone, record_type, record_name, proposed_value, created_at, updated_at)"
            " VALUES ('c4', 'example.com', 'TXT', '_dmarc', 'v=DMARC1; p=none', 'now', 'now')"
        )
        change = connection.execute(
            "SELECT status, approved_by FROM dns_change_requests WHERE request_id = 'c4'"
        ).fetchone()
        assert change["status"] == "blocked_no_backup"
        assert change["approved_by"] == ""
    finally:
        connection.close()


def test_v15_child_rows_follow_their_parent_on_delete() -> None:
    connection = _fresh()
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        connection.execute(
            "INSERT INTO site_pages(page_id, page_type, slug, title, created_at, updated_at)"
            " VALUES ('pg1', 'article', 'a-piece', 'A piece', 'now', 'now')"
        )
        connection.execute(
            "INSERT INTO site_page_revisions(revision_id, page_id, revision_number, created_at)"
            " VALUES ('rv1', 'pg1', 1, 'now')"
        )
        connection.execute(
            "INSERT INTO newsletter_subscribers(subscriber_id, email_norm, created_at, updated_at)"
            " VALUES ('ns1', 'x@example.com', 'now', 'now')"
        )
        connection.execute(
            "INSERT INTO newsletter_events(subscriber_id, event, created_at)"
            " VALUES ('ns1', 'consent', 'now')"
        )
        connection.execute("DELETE FROM site_pages WHERE page_id = 'pg1'")
        connection.execute("DELETE FROM newsletter_subscribers WHERE subscriber_id = 'ns1'")
        assert (
            connection.execute("SELECT COUNT(*) FROM site_page_revisions").fetchone()[0]
            == 0
        )
        assert (
            connection.execute("SELECT COUNT(*) FROM newsletter_events").fetchone()[0] == 0
        )
    finally:
        connection.close()
