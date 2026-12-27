"""SQLite schema for the LexBrief processing pipeline.

One database holds the article corpus, the events that group articles, the source
links between them, the generated briefs and a row per pipeline run. Every write
that can be retried uses a natural unique key (URL, content hash, event id) so a
re-run after a crash cannot create duplicates.

Version 5 adds the editorial platform tables — content lifecycle, evidence ledger,
SEO, media, video, providers, jobs, analytics. That DDL lives in
:mod:`lexbrief.storage.migrations` and is strictly additive: nothing in v1-v4 is
altered, so an older build can still read every original table.

Version 6 is the budget spine: it adds ``schema_migrations``, ``model_prices`` and
``budget_ledger``, and rebuilds the seven tables that pinned ``cost_inr = 0`` so they
accept a metered amount (a negative cost is still refused). The rebuild preserves every
row, index and trigger; :func:`migrate_v6` is idempotent and keeps the rest of v5 intact.

Version 7 is the Studio foundation: additive tables for brand profiles, sources,
discovered topics, ideas, campaigns and approvals, workflow runs, agents, goals,
social accounts, secret references, audit logs and the knowledge base. It alters no
earlier table and writes no editorial row; :func:`migrate_v7` is idempotent.

Version 8 adds ``publication_records``, the Phase 6 publishing record: one row per
(campaign, platform, content item) with a unique idempotency key, the frozen
approval hash it was planned against, the platform's own external identifier when
one was returned, and attempt/error/recovery fields. Additive and idempotent:
:func:`migrate_v8` alters nothing from v7 and writes no row.

Version 9 adds ``experiments``, the Phase 7 experiment registry: one row per planned
or run editorial experiment with its hypothesis, varied factor, metric, minimum
sample and outcome. Additive and idempotent: :func:`migrate_v9` alters nothing from
v8 and writes no editorial row.

Version 10 adds durable-execution state: ``hosting_costs`` and ``workers`` tables plus
lease, idempotency, retry and timeout columns on ``jobs``. Additive and idempotent:
:func:`migrate_v10` adds only missing columns and backfills each legacy row's
idempotency key from ``job_id``.

Version 11 adds the shared source/evidence/RAG tables: ``source_registry``,
``documents``, ``document_versions``, ``passages``, ``fetch_state`` and
``retrieval_traces``. Additive and idempotent: :func:`migrate_v11` alters nothing from
v10 and writes no row.

Version 12 adds the legal intelligence tables: ``legal_instruments``, ``legal_dates``,
``legal_instrument_versions``, ``legal_provisions``, ``section_diffs``,
``judgment_extractions``, ``precedent_treatments``, ``watchlists``, ``legal_alerts``,
``legal_lifecycle_events`` and ``legal_briefs``. Additive and idempotent:
:func:`migrate_v12` alters nothing from v11 and writes no row.

Version 13 adds the expert and editorial engine tables: ``expert_profiles`` (versioned
domain specialist profiles, §6.6), ``expert_reports`` (structured §5.4 agent
responses), ``expert_conflicts`` (represented disagreements), ``editorial_briefs``
(EIC structured brief) and ``editorial_adaptations`` (channel-native drafts under one
parent content item). Additive and idempotent: :func:`migrate_v13` alters nothing from
v12 and writes no row.

Version 14 adds the quality-control and incident tables: ``qc_runs``, ``qc_gates`` and
``qc_scores`` (five independent gates, per-gate results and the eight independent §10.3
scores), ``qc_policies`` (versioned thresholds), ``review_queue`` (human review),
``incident_cases``, ``incident_evidence`` (append-only, guarded by triggers) and
``incident_actions``. Additive and idempotent: :func:`migrate_v14` alters nothing from
v13 and writes no row.

Version 15 adds the website and CMS tables: ``site_pages``, ``site_page_revisions``
(immutable revision history), ``site_redirects``, ``site_deploys`` (content-addressed
builds and rollbacks), ``newsletter_subscribers`` and ``newsletter_events`` (consent
and double opt-in, FR-048), ``dns_zone_backups`` and ``dns_change_requests`` (owner
approval plus backup gate for DNS changes, FR-050). Additive and idempotent:
:func:`migrate_v15` alters nothing from v14 and writes no row.

Version 16 adds the distribution connector tables: ``channel_connectors`` (the §11.2
configuration record with a partial unique index allowing at most one active publisher
per channel — FR-051) and ``connector_health_checks`` (append-only health-check
history). Additive and idempotent: :func:`migrate_v16` alters nothing from v15 and
writes no row.

Version 17 adds the analytics and ML tables: ``analytics_events`` (append-only event
instrumentation, §14.3), ``content_features`` (§14.4 taxonomy), ``metric_definitions``
(§14.5), ``analytics_recommendations`` (stage 1 rules), ``ml_models``,
``ml_evaluations``, ``ml_predictions`` (§14.7-§14.8) and ``ai_visibility_events``
(§14.9, five separate kinds). Additive and idempotent: :func:`migrate_v17` alters
nothing from v16 and writes no row.
"""

from __future__ import annotations

import sqlite3

from lexbrief.storage.migrations import (
    migrate_v5,
    migrate_v6,
    migrate_v7,
    migrate_v8,
    migrate_v9,
    migrate_v10,
    migrate_v11,
    migrate_v12,
    migrate_v13,
    migrate_v14,
    migrate_v15,
    migrate_v16,
    migrate_v17,
)

SCHEMA_VERSION = "17"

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
    migrate_v6(connection)
    migrate_v7(connection)
    migrate_v8(connection)
    migrate_v9(connection)
    migrate_v10(connection)
    migrate_v11(connection)
    migrate_v12(connection)
    migrate_v13(connection)
    migrate_v14(connection)
    migrate_v15(connection)
    migrate_v16(connection)
    migrate_v17(connection)
    connection.execute(
        """
        INSERT INTO meta(key, value) VALUES('schema_version', ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """,
        (SCHEMA_VERSION,),
    )
    connection.commit()
