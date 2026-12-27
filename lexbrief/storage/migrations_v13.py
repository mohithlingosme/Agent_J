"""Schema v13 — expert and editorial engine tables (spec §5.3, §5.4, §6.6, §9.3–§9.5).

Additive and idempotent like v12: every table and index uses ``IF NOT EXISTS``, no
existing table is altered and no row is written by the migration.

Tables: ``expert_profiles`` (versioned domain specialist profiles, §6.6),
``expert_reports`` (structured §5.4 agent responses), ``expert_conflicts`` (represented
disagreements and their reconciliation status), ``editorial_briefs`` (EIC structured
brief over dossier + expert results) and ``editorial_adaptations`` (channel-native
drafts linked to one parent content item).
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from lexbrief.sysinfo import utc_now

SCHEMA_VERSION_V13 = "13"

#: New tables introduced by v13 (spec §5.3, §5.4, §6.6, §9.3–§9.5).
V13_TABLES: tuple[str, ...] = (
    "expert_profiles",
    "expert_reports",
    "expert_conflicts",
    "editorial_briefs",
    "editorial_adaptations",
)

#: Indexes created by v13; checked for presence so a partially applied migration completes.
V13_INDEXES: tuple[str, ...] = (
    "idx_expert_profiles_active",
    "idx_expert_reports_dossier",
    "idx_expert_reports_profile",
    "idx_expert_conflicts_dossier",
    "idx_editorial_briefs_dossier",
    "idx_editorial_adaptations_brief",
    "idx_editorial_adaptations_item",
)

MIGRATION_V13_SQL = """
CREATE TABLE IF NOT EXISTS expert_profiles (
    profile_id                  TEXT PRIMARY KEY,
    profile_key                 TEXT NOT NULL,
    version                     INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    status                      TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'superseded')),
    display_name                TEXT NOT NULL DEFAULT '',
    domain                      TEXT NOT NULL,
    subdomains_json             TEXT NOT NULL DEFAULT '[]',
    keywords_json               TEXT NOT NULL DEFAULT '[]',
    purpose                     TEXT NOT NULL,
    scope                       TEXT NOT NULL,
    scope_exclusions            TEXT NOT NULL DEFAULT '',
    system_instruction_version  TEXT NOT NULL DEFAULT 'v1',
    languages_json              TEXT NOT NULL DEFAULT '["en"]',
    source_tier_priorities_json TEXT NOT NULL DEFAULT '["A", "B", "C"]',
    source_exclusions_json      TEXT NOT NULL DEFAULT '[]',
    rights_conditions           TEXT NOT NULL DEFAULT '',
    temporal_filter             TEXT NOT NULL DEFAULT '',
    jurisdiction_filter         TEXT NOT NULL DEFAULT '',
    collections_json            TEXT NOT NULL DEFAULT '[]',
    tools_json                  TEXT NOT NULL DEFAULT '[]',
    permissions_json            TEXT NOT NULL DEFAULT '[]',
    output_schema_json          TEXT NOT NULL DEFAULT '{}',
    risk_class                  TEXT NOT NULL DEFAULT 'low'
        CHECK (risk_class IN ('low', 'medium', 'high')),
    model_policy_json           TEXT NOT NULL DEFAULT '{}',
    token_budget                INTEGER NOT NULL DEFAULT 0 CHECK (token_budget >= 0),
    cost_budget_inr             REAL NOT NULL DEFAULT 0 CHECK (cost_budget_inr >= 0),
    eval_corpus                 TEXT NOT NULL DEFAULT '',
    release_threshold           REAL NOT NULL DEFAULT 0,
    reviewer_requirements_json  TEXT NOT NULL DEFAULT '[]',
    failure_taxonomy_json       TEXT NOT NULL DEFAULT '[]',
    change_note                 TEXT NOT NULL DEFAULT '',
    created_at                  TEXT NOT NULL,
    created_by                  TEXT NOT NULL DEFAULT 'owner',
    UNIQUE (profile_key, version),
    CHECK (length(trim(profile_key)) > 0),
    CHECK (length(trim(domain)) > 0)
);

CREATE TABLE IF NOT EXISTS expert_reports (
    report_id                 TEXT PRIMARY KEY,
    dossier_id                TEXT NOT NULL,
    topic_id                  TEXT NOT NULL DEFAULT '',
    profile_key               TEXT NOT NULL,
    profile_version           INTEGER NOT NULL DEFAULT 1,
    expert                    TEXT NOT NULL DEFAULT '',
    domain                    TEXT NOT NULL DEFAULT '',
    status                    TEXT NOT NULL DEFAULT 'ok'
        CHECK (status IN ('ok', 'abstained', 'insufficient_evidence', 'failed')),
    objective                 TEXT NOT NULL DEFAULT '',
    findings_json             TEXT NOT NULL DEFAULT '[]',
    evidence_refs_json        TEXT NOT NULL DEFAULT '[]',
    assumptions_json          TEXT NOT NULL DEFAULT '[]',
    limitations_json          TEXT NOT NULL DEFAULT '[]',
    confidence                REAL NOT NULL DEFAULT 0
        CHECK (confidence >= 0 AND confidence <= 1),
    warnings_json             TEXT NOT NULL DEFAULT '[]',
    unresolved_conflicts_json TEXT NOT NULL DEFAULT '[]',
    usage_json                TEXT NOT NULL DEFAULT '{}',
    next_step                 TEXT NOT NULL DEFAULT '',
    trace_ids_json            TEXT NOT NULL DEFAULT '[]',
    report_json               TEXT NOT NULL DEFAULT '{}',
    input_digest              TEXT NOT NULL DEFAULT '',
    created_at                TEXT NOT NULL,
    created_by                TEXT NOT NULL DEFAULT 'owner',
    CHECK (length(trim(dossier_id)) > 0),
    CHECK (length(trim(profile_key)) > 0)
);

CREATE TABLE IF NOT EXISTS expert_conflicts (
    conflict_id           TEXT PRIMARY KEY,
    dossier_id            TEXT NOT NULL,
    topic_id              TEXT NOT NULL DEFAULT '',
    claim_key             TEXT NOT NULL,
    statement             TEXT NOT NULL DEFAULT '',
    positions_json        TEXT NOT NULL DEFAULT '[]',
    severity              TEXT NOT NULL DEFAULT 'medium'
        CHECK (severity IN ('low', 'medium', 'high')),
    status                TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'unresolved', 'resolved')),
    requires_more_evidence INTEGER NOT NULL DEFAULT 0
        CHECK (requires_more_evidence IN (0, 1)),
    resolution            TEXT NOT NULL DEFAULT '',
    resolved_by           TEXT NOT NULL DEFAULT '',
    created_at            TEXT NOT NULL,
    updated_at            TEXT NOT NULL,
    CHECK (length(trim(claim_key)) > 0),
    CHECK (length(trim(dossier_id)) > 0)
);

CREATE TABLE IF NOT EXISTS editorial_briefs (
    brief_id                  TEXT PRIMARY KEY,
    dossier_id                TEXT NOT NULL,
    topic_id                  TEXT NOT NULL DEFAULT '',
    status                    TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'needs_review', 'ready', 'withdrawn')),
    audience                  TEXT NOT NULL DEFAULT '',
    audience_basis            TEXT NOT NULL DEFAULT '',
    angle                     TEXT NOT NULL DEFAULT '',
    thesis                    TEXT NOT NULL DEFAULT '',
    desired_outcome           TEXT NOT NULL DEFAULT '',
    pillar_slug               TEXT NOT NULL DEFAULT '',
    key_claims_json           TEXT NOT NULL DEFAULT '[]',
    limitations_json          TEXT NOT NULL DEFAULT '[]',
    unresolved_issues_json    TEXT NOT NULL DEFAULT '[]',
    platform_requirements_json TEXT NOT NULL DEFAULT '[]',
    expert_report_ids_json    TEXT NOT NULL DEFAULT '[]',
    conflict_ids_json         TEXT NOT NULL DEFAULT '[]',
    evidence_refs_json        TEXT NOT NULL DEFAULT '[]',
    content_item_id           TEXT NOT NULL DEFAULT '',
    content_version           INTEGER NOT NULL DEFAULT 0,
    prompt_version            TEXT NOT NULL DEFAULT 'eic-v1',
    model_calls               INTEGER NOT NULL DEFAULT 0 CHECK (model_calls >= 0),
    supersedes                TEXT NOT NULL DEFAULT '',
    brief_json                TEXT NOT NULL DEFAULT '{}',
    input_digest              TEXT NOT NULL DEFAULT '',
    created_at                TEXT NOT NULL,
    created_by                TEXT NOT NULL DEFAULT 'owner',
    CHECK (length(trim(dossier_id)) > 0)
);

CREATE TABLE IF NOT EXISTS editorial_adaptations (
    adaptation_id       TEXT PRIMARY KEY,
    brief_id            TEXT NOT NULL,
    parent_item_id      TEXT NOT NULL,
    parent_version      INTEGER NOT NULL DEFAULT 0,
    derivative_item_id  TEXT NOT NULL,
    version_number      INTEGER NOT NULL DEFAULT 0,
    format              TEXT NOT NULL,
    platform            TEXT NOT NULL DEFAULT '',
    status              TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'edited', 'needs_review', 'ready', 'withdrawn')),
    chars               INTEGER NOT NULL DEFAULT 0,
    words               INTEGER NOT NULL DEFAULT 0,
    evidence_refs_json  TEXT NOT NULL DEFAULT '[]',
    adaptation_json     TEXT NOT NULL DEFAULT '{}',
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    UNIQUE (brief_id, format),
    CHECK (length(trim(brief_id)) > 0),
    CHECK (length(trim(format)) > 0)
);

CREATE INDEX IF NOT EXISTS idx_expert_profiles_active
    ON expert_profiles (profile_key, status);
CREATE INDEX IF NOT EXISTS idx_expert_reports_dossier
    ON expert_reports (dossier_id);
CREATE INDEX IF NOT EXISTS idx_expert_reports_profile
    ON expert_reports (profile_key);
CREATE INDEX IF NOT EXISTS idx_expert_conflicts_dossier
    ON expert_conflicts (dossier_id);
CREATE INDEX IF NOT EXISTS idx_editorial_briefs_dossier
    ON editorial_briefs (dossier_id);
CREATE INDEX IF NOT EXISTS idx_editorial_adaptations_brief
    ON editorial_adaptations (brief_id);
CREATE INDEX IF NOT EXISTS idx_editorial_adaptations_item
    ON editorial_adaptations (derivative_item_id);
"""


def _version_number(value: str) -> int:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return 0


def has_v13(connection: sqlite3.Connection) -> bool:
    """True when every v13 table and index exists."""
    names = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    if not set(V13_TABLES) <= names:
        return False
    indexes = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        ).fetchall()
    }
    return set(V13_INDEXES) <= indexes


def migrate_v13(connection: sqlite3.Connection) -> dict[str, Any]:
    """Apply the expert and editorial engine schema (spec §5.3–§5.4, §6.6, §9.3–§9.5).

    Additive and re-runnable like v12: every table and index uses ``IF NOT EXISTS``. No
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
    missing_tables = [name for name in V13_TABLES if name not in existing]
    indexes = {
        str(item[0])
        for item in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        ).fetchall()
    }
    missing_indexes = [name for name in V13_INDEXES if name not in indexes]
    if (
        not missing_tables
        and not missing_indexes
        and _version_number(before) >= int(SCHEMA_VERSION_V13)
    ):
        return {
            "previous_version": before,
            "version": SCHEMA_VERSION_V13,
            "created_tables": [],
            "created_indexes": [],
            "applied": False,
        }

    connection.executescript(MIGRATION_V13_SQL)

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
            (SCHEMA_VERSION_V13, utc_now(), json.dumps(detail, sort_keys=True)),
        )
        connection.execute(
            """
            INSERT INTO meta(key, value) VALUES('schema_version', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (SCHEMA_VERSION_V13,),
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
        "version": SCHEMA_VERSION_V13,
        "created_tables": missing_tables,
        "created_indexes": missing_indexes,
        "applied": bool(
            missing_tables
            or missing_indexes
            or _version_number(before) < int(SCHEMA_VERSION_V13)
        ),
    }
