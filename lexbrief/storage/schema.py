"""SQLite schema for the LexBrief processing pipeline.

One database holds the article corpus, the events that group articles, the source
links between them, the generated briefs and a row per pipeline run. Every write
that can be retried uses a natural unique key (URL, content hash, event id) so a
re-run after a crash cannot create duplicates.
"""

from __future__ import annotations

import sqlite3

SCHEMA_VERSION = "1"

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
    body           TEXT NOT NULL DEFAULT '',
    why_it_matters TEXT NOT NULL DEFAULT '',
    key_points_json TEXT NOT NULL DEFAULT '[]',
    caveats_json   TEXT NOT NULL DEFAULT '[]',
    word_count     INTEGER NOT NULL DEFAULT 0,
    context_json   TEXT NOT NULL DEFAULT '{}',
    raw_output     TEXT NOT NULL DEFAULT '',
    error          TEXT NOT NULL DEFAULT '',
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


def initialize_schema(connection: sqlite3.Connection) -> None:
    """Create every table and record the schema version. Safe to call repeatedly."""
    connection.executescript(SCHEMA_SQL)
    connection.execute(
        "INSERT OR IGNORE INTO meta(key, value) VALUES('schema_version', ?)",
        (SCHEMA_VERSION,),
    )
    connection.commit()
