"""SQLite schema for the LexBrief processing pipeline.

One database holds the article corpus, the events that group articles, the source
links between them, the generated briefs and a row per pipeline run. Every write
that can be retried uses a natural unique key (URL, content hash, event id) so a
re-run after a crash cannot create duplicates.

Version 5 adds the editorial platform tables — content lifecycle, evidence ledger,
SEO, media, video, providers, jobs, analytics. That DDL lives in
:mod:`lexbrief.storage.migrations` and is strictly additive: nothing in v1-v4 is
altered, so an older build can still read every original table.
"""

from __future__ import annotations

import sqlite3

from lexbrief.storage.migrations import migrate_v5

SCHEMA_VERSION = "5"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS articles (
    article_id    TEXT PRIMARY KEY,
    source        TEXT NOT NULL,
    domain        TEXT NOT NULL,
    url           TEXT NOT NULL UNIQUE,
    canonical_url TEXT NOT NULL DEFAULT '',
    title         TEXT NOT NULL,
    author        TEXT NOT NULL DEFAULT '',
    published_at  TEXT,
    summary       TEXT NOT NULL DEFAULT '',
    cleaned_text  TEXT NOT NULL,
    content_hash  TEXT NOT NULL UNIQUE,
    content_chars INTEGER NOT NULL DEFAULT 0,
    fetched_at    TEXT NOT NULL DEFAULT '',
    ingested_at   TEXT NOT NULL,
    raw_json      TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_articles_published
    ON articles(published_at);
CREATE INDEX IF NOT EXISTS idx_articles_domain
    ON articles(domain);

CREATE TABLE IF NOT EXISTS events (
    event_id      TEXT PRIMARY KEY,
    domain        TEXT NOT NULL,
    title         TEXT NOT NULL,
    event_date    TEXT,
    article_count INTEGER NOT NULL DEFAULT 0,
    status        TEXT NOT NULL DEFAULT 'pending',
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_status
    ON events(status, event_date);

CREATE TABLE IF NOT EXISTS event_sources (
    event_id   TEXT NOT NULL REFERENCES events(event_id) ON DELETE CASCADE,
    article_id TEXT NOT NULL REFERENCES articles(article_id) ON DELETE CASCADE,
    url        TEXT NOT NULL,
    source     TEXT NOT NULL,
    title      TEXT NOT NULL DEFAULT '',
    similarity REAL NOT NULL DEFAULT 0,
    added_at   TEXT NOT NULL,
    PRIMARY KEY (event_id, article_id)
);

CREATE INDEX IF NOT EXISTS idx_event_sources_article
    ON event_sources(article_id);

CREATE TABLE IF NOT EXISTS briefs (
    brief_id       TEXT PRIMARY KEY,
    event_id       TEXT NOT NULL UNIQUE REFERENCES events(event_id) ON DELETE CASCADE,
    model          TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    status         TEXT NOT NULL,
    headline       TEXT NOT NULL DEFAULT '',
    lead           TEXT NOT NULL DEFAULT '',
    what_happened  TEXT NOT NULL DEFAULT '',
    body           TEXT NOT NULL DEFAULT '',
    why_it_matters TEXT NOT NULL DEFAULT '',
    key_points_json TEXT NOT NULL DEFAULT '[]',
    caveats_json   TEXT NOT NULL DEFAULT '[]',
    word_count     INTEGER NOT NULL DEFAULT 0,
    source_count   INTEGER NOT NULL DEFAULT 0,
    context_json   TEXT NOT NULL DEFAULT '{}',
    raw_output     TEXT NOT NULL DEFAULT '',
    error          TEXT NOT NULL DEFAULT '',
    review_status  TEXT NOT NULL DEFAULT 'draft',
    reviewed_at    TEXT NOT NULL DEFAULT '',
    publish_status TEXT NOT NULL DEFAULT 'pending',
    published_at   TEXT NOT NULL DEFAULT '',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_briefs_status
    ON briefs(status, updated_at);

CREATE TABLE IF NOT EXISTS runs (
    run_id      TEXT PRIMARY KEY,
    command     TEXT NOT NULL,
    started_at  TEXT NOT NULL,
    finished_at TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL,
    stats_json  TEXT NOT NULL DEFAULT '{}',
    error       TEXT NOT NULL DEFAULT ''
);
"""


_BRIEF_COLUMNS = {
    "what_happened": "TEXT NOT NULL DEFAULT ''",
    "review_status": "TEXT NOT NULL DEFAULT 'draft'",
    "reviewed_at": "TEXT NOT NULL DEFAULT ''",
    "source_count": "INTEGER NOT NULL DEFAULT 0",
    "publish_status": "TEXT NOT NULL DEFAULT 'pending'",
    "published_at": "TEXT NOT NULL DEFAULT ''",
}


def _migrate_briefs(connection: sqlite3.Connection) -> None:
    """Add columns introduced after schema v1 without rewriting existing rows."""
    existing = {
        str(row[1])
        for row in connection.execute("PRAGMA table_info(briefs)").fetchall()
    }
    for name, definition in _BRIEF_COLUMNS.items():
        if name not in existing:
            connection.execute(f"ALTER TABLE briefs ADD COLUMN {name} {definition}")
    connection.execute(
        """
        UPDATE briefs SET source_count = COALESCE(
            (SELECT e.article_count FROM events e WHERE e.event_id = briefs.event_id),
            0
        )
        WHERE source_count = 0
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_briefs_review "
        "ON briefs(review_status, updated_at)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_briefs_publish "
        "ON briefs(publish_status, published_at)"
    )
    # Before schema v4 an explicit review approval was the publish decision.
    connection.execute(
        """
        UPDATE briefs
           SET publish_status = 'published',
               published_at = CASE
                   WHEN published_at = '' THEN reviewed_at
                   ELSE published_at
               END
         WHERE review_status = 'approved' AND publish_status = 'pending'
        """
    )


def initialize_schema(connection: sqlite3.Connection) -> None:
    """Create every table, migrate older databases and record the version."""
    connection.executescript(SCHEMA_SQL)
    _migrate_briefs(connection)
    migrate_v5(connection)
    connection.execute(
        """
        INSERT INTO meta(key, value) VALUES('schema_version', ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """,
        (SCHEMA_VERSION,),
    )
    connection.commit()
