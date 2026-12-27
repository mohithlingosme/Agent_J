"""Schema v17 — analytics event instrumentation, content features, ML registry, predictions and AI visibility (spec §14, §17.7; R9).

Additive and idempotent like v16: every table, index and trigger uses ``IF NOT EXISTS``,
no existing table is altered and no row is written by the migration.

Tables:

* ``analytics_events`` — the §14.3 event log (event ID, timestamp, timezone, brand,
  content ID, channel, campaign/UTM, source, schema version, detail JSON). Append-only:
  UPDATE and DELETE are blocked by triggers.
* ``content_features`` — the §14.4 content feature taxonomy per content version.
* ``metric_definitions`` — the §14.5 metric definitions with formula, numerator,
  denominator, unit, window and version.
* ``analytics_recommendations`` — stage 1 rule-based recommendations with explanation,
  evidence, sample size and an owner decision (``open``/``accepted``/``dismissed``).
* ``ml_models`` — model registry: type, target, feature schema, training dataset version,
  chronological split bounds, metrics, sample size and status
  (``candidate``/``active``/``retired``/``rolled_back``).
* ``ml_evaluations`` — temporal evaluation reports with leakage-check results.
* ``ml_predictions`` — predictions with confidence, sample size, model version and the
  features used.
* ``ai_visibility_events`` — the five separate §14.9 measurement kinds with attribution
  status; there is no combined "AI visibility score" table by design (FR-067).
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from lexbrief.sysinfo import utc_now

SCHEMA_VERSION_V17 = "17"

#: New tables introduced by v17 (spec §14, §17.7; R9).
V17_TABLES: tuple[str, ...] = (
    "analytics_events",
    "content_features",
    "metric_definitions",
    "analytics_recommendations",
    "ml_models",
    "ml_evaluations",
    "ml_predictions",
    "ai_visibility_events",
)

#: Indexes created by v17.
V17_INDEXES: tuple[str, ...] = (
    "idx_analytics_events_type",
    "idx_analytics_events_content",
    "idx_content_features_content",
    "idx_metric_definitions_name",
    "idx_ml_predictions_model",
    "idx_ai_visibility_kind",
    "idx_analytics_recommendations_status",
)

#: Triggers created by v17 (analytics events are append-only).
V17_TRIGGERS: tuple[str, ...] = (
    "trg_analytics_events_no_update",
    "trg_analytics_events_no_delete",
)

MIGRATION_V17_SQL = """
CREATE TABLE IF NOT EXISTS analytics_events (
    event_id       TEXT PRIMARY KEY,
    event_type     TEXT NOT NULL CHECK (event_type IN (
                       'topic_discovered', 'topic_ranked', 'topic_selected', 'topic_rejected',
                       'dossier_created', 'dossier_verified', 'brief_created',
                       'draft_created', 'draft_versioned', 'qc_passed', 'qc_failed',
                       'review_requested', 'review_approved', 'review_rejected',
                       'scheduled', 'queued', 'submitted', 'accepted', 'verified_published',
                       'publication_removed', 'publication_corrected',
                       'analytics_snapshot_collected', 'website_page_viewed',
                       'website_page_engaged', 'website_page_clicked',
                       'website_page_converted', 'newsletter_subscribed',
                       'newsletter_unsubscribed', 'ai_visibility_test_executed',
                       'source_crawler_request', 'tool_model_call_cost'
                   )),
    occurred_at    TEXT NOT NULL,
    timezone       TEXT NOT NULL DEFAULT 'UTC',
    brand          TEXT NOT NULL DEFAULT 'mohiths-brief',
    content_id     TEXT NOT NULL DEFAULT '',
    channel        TEXT NOT NULL DEFAULT '',
    campaign       TEXT NOT NULL DEFAULT '',
    utm_source     TEXT NOT NULL DEFAULT '',
    utm_medium     TEXT NOT NULL DEFAULT '',
    utm_campaign   TEXT NOT NULL DEFAULT '',
    source         TEXT NOT NULL DEFAULT '',
    schema_version TEXT NOT NULL DEFAULT '1',
    detail_json    TEXT NOT NULL DEFAULT '{}',
    created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_analytics_events_type
    ON analytics_events (event_type, occurred_at);
CREATE INDEX IF NOT EXISTS idx_analytics_events_content
    ON analytics_events (content_id, occurred_at);

CREATE TRIGGER IF NOT EXISTS trg_analytics_events_no_update
BEFORE UPDATE ON analytics_events
BEGIN
    SELECT RAISE(ABORT, 'analytics_events is append-only: events cannot be rewritten');
END;
CREATE TRIGGER IF NOT EXISTS trg_analytics_events_no_delete
BEFORE DELETE ON analytics_events
BEGIN
    SELECT RAISE(ABORT, 'analytics_events is append-only: events cannot be deleted');
END;

CREATE TABLE IF NOT EXISTS content_features (
    feature_id              TEXT PRIMARY KEY,
    content_id              TEXT NOT NULL,
    content_version         TEXT NOT NULL DEFAULT '1',
    topic                   TEXT NOT NULL DEFAULT '',
    subtopic                TEXT NOT NULL DEFAULT '',
    pillar                  TEXT NOT NULL DEFAULT '',
    series                  TEXT NOT NULL DEFAULT '',
    category                TEXT NOT NULL DEFAULT '',
    freshness_hours         REAL,
    source_count            INTEGER,
    primary_source_strength REAL,
    novelty                 REAL,
    significance            REAL,
    audience_segment        TEXT NOT NULL DEFAULT '',
    user_task               TEXT NOT NULL DEFAULT '',
    angle                   TEXT NOT NULL DEFAULT '',
    hook_type               TEXT NOT NULL DEFAULT '',
    format                  TEXT NOT NULL DEFAULT '',
    length_bucket           TEXT NOT NULL DEFAULT '',
    media_type              TEXT NOT NULL DEFAULT '',
    visual_style            TEXT NOT NULL DEFAULT '',
    cta_type                TEXT NOT NULL DEFAULT '',
    channel                 TEXT NOT NULL DEFAULT '',
    published_day           TEXT NOT NULL DEFAULT '',
    published_hour          INTEGER,
    research_complexity     TEXT NOT NULL DEFAULT '',
    human_review_level      TEXT NOT NULL DEFAULT '',
    production_cost_inr     REAL,
    risk_category           TEXT NOT NULL DEFAULT '',
    prompt_version          TEXT NOT NULL DEFAULT '',
    model_version           TEXT NOT NULL DEFAULT '',
    created_at              TEXT NOT NULL,
    updated_at              TEXT NOT NULL,
    UNIQUE (content_id, content_version)
);
CREATE INDEX IF NOT EXISTS idx_content_features_content
    ON content_features (content_id, content_version);

CREATE TABLE IF NOT EXISTS metric_definitions (
    definition_id TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    platform      TEXT NOT NULL DEFAULT '*',
    version       INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    formula       TEXT NOT NULL DEFAULT '',
    numerator     TEXT NOT NULL DEFAULT '',
    denominator   TEXT NOT NULL DEFAULT '',
    unit          TEXT NOT NULL DEFAULT '',
    window_days   INTEGER NOT NULL DEFAULT 0 CHECK (window_days >= 0),
    notes         TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    UNIQUE (name, platform, version)
);
CREATE INDEX IF NOT EXISTS idx_metric_definitions_name
    ON metric_definitions (name, platform);

CREATE TABLE IF NOT EXISTS analytics_recommendations (
    recommendation_id TEXT PRIMARY KEY,
    rule_key          TEXT NOT NULL,
    subject_type      TEXT NOT NULL DEFAULT 'topic',
    subject_key       TEXT NOT NULL,
    period_start      TEXT NOT NULL DEFAULT '',
    period_end        TEXT NOT NULL DEFAULT '',
    explanation       TEXT NOT NULL,
    evidence_json     TEXT NOT NULL DEFAULT '{}',
    sample_size       INTEGER NOT NULL DEFAULT 0 CHECK (sample_size >= 0),
    metric            TEXT NOT NULL DEFAULT '',
    metric_value      REAL,
    status            TEXT NOT NULL DEFAULT 'open'
                      CHECK (status IN ('open', 'accepted', 'dismissed')),
    decided_by        TEXT NOT NULL DEFAULT '',
    decided_at        TEXT NOT NULL DEFAULT '',
    created_at        TEXT NOT NULL,
    UNIQUE (rule_key, subject_key, period_start, period_end)
);
CREATE INDEX IF NOT EXISTS idx_analytics_recommendations_status
    ON analytics_recommendations (status, rule_key);

CREATE TABLE IF NOT EXISTS ml_models (
    model_id                TEXT PRIMARY KEY,
    model_key               TEXT NOT NULL,
    version                 INTEGER NOT NULL CHECK (version >= 1),
    model_type              TEXT NOT NULL CHECK (model_type IN (
                                'mean_baseline', 'ridge_regression'
                            )),
    target                  TEXT NOT NULL CHECK (length(trim(target)) > 0),
    feature_schema_json     TEXT NOT NULL DEFAULT '[]',
    training_dataset_version TEXT NOT NULL DEFAULT '',
    baseline_json           TEXT NOT NULL DEFAULT '{}',
    metrics_json            TEXT NOT NULL DEFAULT '{}',
    train_start             TEXT NOT NULL DEFAULT '',
    train_end               TEXT NOT NULL DEFAULT '',
    validation_start        TEXT NOT NULL DEFAULT '',
    validation_end          TEXT NOT NULL DEFAULT '',
    test_start              TEXT NOT NULL DEFAULT '',
    test_end                TEXT NOT NULL DEFAULT '',
    sample_size             INTEGER NOT NULL DEFAULT 0 CHECK (sample_size >= 0),
    status                  TEXT NOT NULL DEFAULT 'candidate' CHECK (status IN (
                                'candidate', 'active', 'retired', 'rolled_back'
                            )),
    created_at              TEXT NOT NULL,
    activated_at            TEXT NOT NULL DEFAULT '',
    notes                   TEXT NOT NULL DEFAULT '',
    UNIQUE (model_key, version)
);

CREATE TABLE IF NOT EXISTS ml_evaluations (
    evaluation_id         TEXT PRIMARY KEY,
    model_id              TEXT NOT NULL REFERENCES ml_models(model_id) ON DELETE CASCADE,
    split_policy          TEXT NOT NULL DEFAULT 'chronological'
                          CHECK (split_policy = 'chronological'),
    leakage_checks_json   TEXT NOT NULL DEFAULT '[]',
    metrics_json          TEXT NOT NULL DEFAULT '{}',
    passed                INTEGER NOT NULL DEFAULT 0 CHECK (passed IN (0, 1)),
    created_at            TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ml_predictions (
    prediction_id   TEXT PRIMARY KEY,
    model_id        TEXT NOT NULL REFERENCES ml_models(model_id) ON DELETE CASCADE,
    model_key       TEXT NOT NULL,
    model_version   INTEGER NOT NULL,
    prediction_type TEXT NOT NULL DEFAULT 'expected_value',
    subject_id      TEXT NOT NULL DEFAULT '',
    predicted_at    TEXT NOT NULL,
    value_json      TEXT NOT NULL DEFAULT '{}',
    confidence      REAL NOT NULL DEFAULT 0 CHECK (confidence >= 0 AND confidence <= 1),
    sample_size     INTEGER NOT NULL DEFAULT 0 CHECK (sample_size >= 0),
    features_json   TEXT NOT NULL DEFAULT '{}',
    explanation     TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ml_predictions_model
    ON ml_predictions (model_id, predicted_at);

CREATE TABLE IF NOT EXISTS ai_visibility_events (
    measurement_id        TEXT PRIMARY KEY,
    kind                  TEXT NOT NULL CHECK (kind IN (
                              'crawler_request', 'verified_crawler_identity',
                              'synthetic_citation_test', 'ai_referral_visit',
                              'conversion_repeat'
                          )),
    occurred_at           TEXT NOT NULL,
    surface               TEXT NOT NULL DEFAULT '',
    provider              TEXT NOT NULL DEFAULT '',
    model_version         TEXT NOT NULL DEFAULT '',
    url                   TEXT NOT NULL DEFAULT '',
    user_agent            TEXT NOT NULL DEFAULT '',
    attribution_status    TEXT NOT NULL DEFAULT 'unknown' CHECK (attribution_status IN (
                              'verified', 'claimed', 'unverified', 'unknown'
                          )),
    prompt                TEXT NOT NULL DEFAULT '',
    locale                TEXT NOT NULL DEFAULT '',
    output_ref            TEXT NOT NULL DEFAULT '',
    citations_json        TEXT NOT NULL DEFAULT '[]',
    reproducibility_limits TEXT NOT NULL DEFAULT '',
    session_id            TEXT NOT NULL DEFAULT '',
    converted             INTEGER NOT NULL DEFAULT 0 CHECK (converted IN (0, 1)),
    detail_json           TEXT NOT NULL DEFAULT '{}',
    created_at            TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ai_visibility_kind
    ON ai_visibility_events (kind, occurred_at);
"""


def _version_number(value: str) -> int:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return 0


def has_v17(connection: sqlite3.Connection) -> bool:
    """True when every v17 table, index and trigger exists."""
    names = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    if not set(V17_TABLES) <= names:
        return False
    indexes = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        ).fetchall()
    }
    if not set(V17_INDEXES) <= indexes:
        return False
    triggers = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger'"
        ).fetchall()
    }
    return set(V17_TRIGGERS) <= triggers


def migrate_v17(connection: sqlite3.Connection) -> dict[str, Any]:
    """Apply the analytics/ML schema (spec §14, §17.7; R9).

    Additive and re-runnable like v16: every table, index and trigger uses
    ``IF NOT EXISTS``. No existing table is altered and no row is written.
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
    missing_tables = [name for name in V17_TABLES if name not in existing]
    indexes = {
        str(item[0])
        for item in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        ).fetchall()
    }
    missing_indexes = [name for name in V17_INDEXES if name not in indexes]
    triggers = {
        str(item[0])
        for item in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger'"
        ).fetchall()
    }
    missing_triggers = [name for name in V17_TRIGGERS if name not in triggers]
    if (
        not missing_tables
        and not missing_indexes
        and not missing_triggers
        and _version_number(before) >= int(SCHEMA_VERSION_V17)
    ):
        return {
            "previous_version": before,
            "version": SCHEMA_VERSION_V17,
            "created_tables": [],
            "created_indexes": [],
            "created_triggers": [],
            "applied": False,
        }

    connection.executescript(MIGRATION_V17_SQL)

    fk_was_on = bool(connection.execute("PRAGMA foreign_keys").fetchone()[0])
    if fk_was_on:
        connection.execute("PRAGMA foreign_keys = OFF")
    try:
        connection.execute("BEGIN IMMEDIATE")
        detail = {
            "created_tables": missing_tables,
            "created_indexes": missing_indexes,
            "created_triggers": missing_triggers,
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
            (SCHEMA_VERSION_V17, utc_now(), json.dumps(detail, sort_keys=True)),
        )
        connection.execute(
            """
            INSERT INTO meta(key, value) VALUES('schema_version', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (SCHEMA_VERSION_V17,),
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
        "version": SCHEMA_VERSION_V17,
        "created_tables": missing_tables,
        "created_indexes": missing_indexes,
        "created_triggers": missing_triggers,
        "applied": bool(
            missing_tables
            or missing_indexes
            or missing_triggers
            or _version_number(before) < int(SCHEMA_VERSION_V17)
        ),
    }
