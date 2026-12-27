"""Schema v15 — website pages, revisions, redirects, deploys, newsletter and DNS gate (spec §12).

Additive and idempotent like v14: every table and index uses ``IF NOT EXISTS``, no existing
table is altered and no row is written by the migration.

Tables:

* ``site_pages`` — every page the public website can serve: the fixed pages required by
  §12.2 (home, about, articles, legal briefings, business and technology, research,
  projects, newsletter, contact, privacy, policies) plus article, series, tag and
  category landing pages. The CMS workflow state lives here (``draft`` -> ``in_review``
  -> ``approved`` -> ``published`` -> ``unpublished`` / ``archived``).
* ``site_page_revisions`` — immutable revision snapshots with title, body, SEO fields,
  featured media alt text, source references, author/editor identity and change note.
  Autosaved drafts are marked with ``autosaved = 1``. This is the revision history.
* ``site_redirects`` — canonical URL / redirect management: one active redirect per
  ``from_path`` with its status code and reason.
* ``site_deploys`` — one row per build/stage/publish/rollback: environment
  (preview / staging / production), status, the content-addressed file manifest, the
  directory it was built into and, for rollbacks, the deploy it restored.
* ``newsletter_subscribers`` — consent record for the newsletter (FR-048): pending until
  double opt-in is confirmed, then confirmed, unsubscribed or deleted. Deletion keeps a
  tombstone and clears the email address.
* ``newsletter_events`` — append-only trail of consent, confirmation, unsubscribe and
  deletion events.
* ``dns_zone_backups`` — content-addressed snapshot of a DNS zone's records taken before
  any approved change (§12.6).
* ``dns_change_requests`` — DNS change requests, which start blocked and can only reach
  ``approved`` with a recorded owner approval and an existing zone backup.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from lexbrief.sysinfo import utc_now

SCHEMA_VERSION_V15 = "15"

#: New tables introduced by v15 (spec §12, FR-044 to FR-050).
V15_TABLES: tuple[str, ...] = (
    "site_pages",
    "site_page_revisions",
    "site_redirects",
    "site_deploys",
    "newsletter_subscribers",
    "newsletter_events",
    "dns_zone_backups",
    "dns_change_requests",
)

#: Indexes created by v15; checked for presence so a partially applied migration completes.
V15_INDEXES: tuple[str, ...] = (
    "idx_site_pages_status",
    "idx_site_pages_type",
    "idx_site_page_revisions_page",
    "idx_site_redirects_active",
    "idx_site_deploys_env",
    "idx_newsletter_subscribers_status",
    "idx_newsletter_events_subscriber",
    "idx_dns_change_requests_status",
    "idx_dns_zone_backups_zone",
)

MIGRATION_V15_SQL = """
CREATE TABLE IF NOT EXISTS site_pages (
    page_id            TEXT PRIMARY KEY,
    page_type          TEXT NOT NULL CHECK (page_type IN (
                           'home', 'about', 'articles', 'legal_briefings',
                           'business_technology', 'research', 'projects',
                           'newsletter', 'contact', 'privacy', 'policy',
                           'article', 'series', 'tag', 'category'
                       )),
    slug               TEXT NOT NULL CHECK (length(trim(slug)) > 0),
    title              TEXT NOT NULL,
    status             TEXT NOT NULL DEFAULT 'draft' CHECK (status IN (
                           'draft', 'in_review', 'approved', 'published',
                           'unpublished', 'archived'
                       )),
    current_revision   INTEGER NOT NULL DEFAULT 0 CHECK (current_revision >= 0),
    approved_revision  INTEGER NOT NULL DEFAULT 0 CHECK (approved_revision >= 0),
    published_revision INTEGER NOT NULL DEFAULT 0 CHECK (published_revision >= 0),
    content_item_id    TEXT NOT NULL DEFAULT '',
    parent_slug        TEXT NOT NULL DEFAULT '',
    sort_order         INTEGER NOT NULL DEFAULT 0,
    created_by         TEXT NOT NULL DEFAULT 'owner',
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL,
    published_at       TEXT NOT NULL DEFAULT '',
    first_published_at TEXT NOT NULL DEFAULT '',
    archived_at        TEXT NOT NULL DEFAULT '',
    UNIQUE (page_type, slug)
);

CREATE TABLE IF NOT EXISTS site_page_revisions (
    revision_id        TEXT PRIMARY KEY,
    page_id            TEXT NOT NULL
                       REFERENCES site_pages(page_id) ON DELETE CASCADE,
    revision_number    INTEGER NOT NULL CHECK (revision_number >= 1),
    title              TEXT NOT NULL DEFAULT '',
    summary            TEXT NOT NULL DEFAULT '',
    body_markdown      TEXT NOT NULL DEFAULT '',
    meta_title         TEXT NOT NULL DEFAULT '',
    meta_description   TEXT NOT NULL DEFAULT '',
    canonical_path     TEXT NOT NULL DEFAULT '',
    featured_media_id  TEXT NOT NULL DEFAULT '',
    featured_media_alt TEXT NOT NULL DEFAULT '',
    sources_json       TEXT NOT NULL DEFAULT '[]',
    tags_json          TEXT NOT NULL DEFAULT '[]',
    series             TEXT NOT NULL DEFAULT '',
    categories_json    TEXT NOT NULL DEFAULT '[]',
    author             TEXT NOT NULL DEFAULT '',
    editor             TEXT NOT NULL DEFAULT '',
    change_note        TEXT NOT NULL DEFAULT '',
    correction_note    TEXT NOT NULL DEFAULT '',
    autosaved          INTEGER NOT NULL DEFAULT 0 CHECK (autosaved IN (0, 1)),
    created_at         TEXT NOT NULL,
    UNIQUE (page_id, revision_number)
);

CREATE TABLE IF NOT EXISTS site_redirects (
    redirect_id  TEXT PRIMARY KEY,
    from_path    TEXT NOT NULL UNIQUE CHECK (from_path LIKE '/%'),
    to_path      TEXT NOT NULL CHECK (to_path LIKE '/%'),
    status_code  INTEGER NOT NULL DEFAULT 301
                 CHECK (status_code IN (301, 302, 307, 308)),
    active       INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    reason       TEXT NOT NULL DEFAULT '',
    created_by   TEXT NOT NULL DEFAULT 'owner',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL DEFAULT '',
    CHECK (from_path <> to_path)
);

CREATE TABLE IF NOT EXISTS site_deploys (
    deploy_id       TEXT PRIMARY KEY,
    environment     TEXT NOT NULL CHECK (environment IN (
                        'preview', 'staging', 'production'
                    )),
    status          TEXT NOT NULL CHECK (status IN (
                        'built', 'deployed', 'verified', 'failed', 'rolled_back'
                    )),
    manifest_json   TEXT NOT NULL,
    manifest_sha256 TEXT NOT NULL CHECK (length(manifest_sha256) = 64),
    file_count      INTEGER NOT NULL DEFAULT 0 CHECK (file_count >= 0),
    bytes           INTEGER NOT NULL DEFAULT 0 CHECK (bytes >= 0),
    build_dir       TEXT NOT NULL DEFAULT '',
    base_url        TEXT NOT NULL DEFAULT '',
    restored_from   TEXT NOT NULL DEFAULT '',
    detail          TEXT NOT NULL DEFAULT '',
    approval_ref    TEXT NOT NULL DEFAULT '',
    approved_by     TEXT NOT NULL DEFAULT '',
    created_by      TEXT NOT NULL DEFAULT 'owner',
    created_at      TEXT NOT NULL,
    completed_at    TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS newsletter_subscribers (
    subscriber_id        TEXT PRIMARY KEY,
    email                TEXT NOT NULL DEFAULT '',
    email_norm           TEXT UNIQUE,
    status               TEXT NOT NULL DEFAULT 'pending' CHECK (status IN (
                             'pending', 'confirmed', 'unsubscribed', 'deleted'
                         )),
    consent_source       TEXT NOT NULL DEFAULT '',
    consent_text_version TEXT NOT NULL DEFAULT '',
    consent_at           TEXT NOT NULL DEFAULT '',
    token_hash           TEXT NOT NULL DEFAULT '',
    confirmed_at         TEXT NOT NULL DEFAULT '',
    unsubscribed_at      TEXT NOT NULL DEFAULT '',
    deleted_at           TEXT NOT NULL DEFAULT '',
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS newsletter_events (
    event_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    subscriber_id  TEXT NOT NULL
                   REFERENCES newsletter_subscribers(subscriber_id) ON DELETE CASCADE,
    event          TEXT NOT NULL CHECK (event IN (
                       'consent', 'opt_in_sent', 'confirmed', 'confirm_refused',
                       'unsubscribed', 'deleted'
                   )),
    detail_json    TEXT NOT NULL DEFAULT '{}',
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dns_zone_backups (
    backup_id     TEXT PRIMARY KEY,
    zone          TEXT NOT NULL CHECK (length(trim(zone)) > 0),
    records_json  TEXT NOT NULL,
    digest        TEXT NOT NULL CHECK (length(digest) = 64),
    record_count  INTEGER NOT NULL DEFAULT 0 CHECK (record_count >= 0),
    taken_at      TEXT NOT NULL,
    taken_by      TEXT NOT NULL DEFAULT 'owner'
);

CREATE TABLE IF NOT EXISTS dns_change_requests (
    request_id     TEXT PRIMARY KEY,
    zone           TEXT NOT NULL CHECK (length(trim(zone)) > 0),
    record_type    TEXT NOT NULL CHECK (record_type IN (
                       'A', 'AAAA', 'CNAME', 'TXT', 'MX', 'NS', 'CAA', 'SRV',
                       'SPF', 'DKIM', 'DMARC'
                   )),
    record_name    TEXT NOT NULL CHECK (length(trim(record_name)) > 0),
    current_value  TEXT NOT NULL DEFAULT '',
    proposed_value TEXT NOT NULL CHECK (length(trim(proposed_value)) > 0),
    reason         TEXT NOT NULL DEFAULT '',
    status         TEXT NOT NULL DEFAULT 'blocked_no_backup' CHECK (status IN (
                       'blocked_no_backup', 'blocked_no_approval', 'approved',
                       'applied', 'cancelled'
                   )),
    backup_id      TEXT NOT NULL DEFAULT '',
    approval_ref   TEXT NOT NULL DEFAULT '',
    approved_by    TEXT NOT NULL DEFAULT '',
    approved_at    TEXT NOT NULL DEFAULT '',
    applied_at     TEXT NOT NULL DEFAULT '',
    apply_detail   TEXT NOT NULL DEFAULT '',
    requested_by   TEXT NOT NULL DEFAULT 'owner',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_site_pages_status
    ON site_pages (status, page_type);
CREATE INDEX IF NOT EXISTS idx_site_pages_type
    ON site_pages (page_type, slug);
CREATE INDEX IF NOT EXISTS idx_site_page_revisions_page
    ON site_page_revisions (page_id, revision_number);
CREATE INDEX IF NOT EXISTS idx_site_redirects_active
    ON site_redirects (active, from_path);
CREATE INDEX IF NOT EXISTS idx_site_deploys_env
    ON site_deploys (environment, created_at);
CREATE INDEX IF NOT EXISTS idx_newsletter_subscribers_status
    ON newsletter_subscribers (status, updated_at);
CREATE INDEX IF NOT EXISTS idx_newsletter_events_subscriber
    ON newsletter_events (subscriber_id, created_at);
CREATE INDEX IF NOT EXISTS idx_dns_change_requests_status
    ON dns_change_requests (status, created_at);
CREATE INDEX IF NOT EXISTS idx_dns_zone_backups_zone
    ON dns_zone_backups (zone, taken_at);
"""


def _version_number(value: str) -> int:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return 0


def has_v15(connection: sqlite3.Connection) -> bool:
    """True when every v15 table and index exists."""
    names = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    if not set(V15_TABLES) <= names:
        return False
    indexes = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        ).fetchall()
    }
    return set(V15_INDEXES) <= indexes


def migrate_v15(connection: sqlite3.Connection) -> dict[str, Any]:
    """Apply the website, newsletter and DNS-gate schema (spec §12).

    Additive and re-runnable like v14: every table and index uses ``IF NOT EXISTS``. No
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
    missing_tables = [name for name in V15_TABLES if name not in existing]
    indexes = {
        str(item[0])
        for item in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        ).fetchall()
    }
    missing_indexes = [name for name in V15_INDEXES if name not in indexes]
    if (
        not missing_tables
        and not missing_indexes
        and _version_number(before) >= int(SCHEMA_VERSION_V15)
    ):
        return {
            "previous_version": before,
            "version": SCHEMA_VERSION_V15,
            "created_tables": [],
            "created_indexes": [],
            "applied": False,
        }

    connection.executescript(MIGRATION_V15_SQL)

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
            (SCHEMA_VERSION_V15, utc_now(), json.dumps(detail, sort_keys=True)),
        )
        connection.execute(
            """
            INSERT INTO meta(key, value) VALUES('schema_version', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (SCHEMA_VERSION_V15,),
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
        "version": SCHEMA_VERSION_V15,
        "created_tables": missing_tables,
        "created_indexes": missing_indexes,
        "applied": bool(
            missing_tables
            or missing_indexes
            or _version_number(before) < int(SCHEMA_VERSION_V15)
        ),
    }
