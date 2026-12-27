"""Schema v12 — legal intelligence tables (spec §8, §17.3, §23.4).

Additive and idempotent like v11: every table and index uses ``IF NOT EXISTS``, no
existing table is altered and no legal row is written by the migration.

Tables: ``legal_instruments``, ``legal_dates``, ``legal_instrument_versions``,
``legal_provisions``, ``section_diffs``, ``judgment_extractions``,
``precedent_treatments``, ``watchlists``, ``legal_alerts``,
``legal_lifecycle_events`` (append-only), ``legal_briefs``.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from lexbrief.sysinfo import utc_now

SCHEMA_VERSION_V12 = "12"

#: New tables introduced by v12 (spec §8.3–§8.8, §17.3).
V12_TABLES: tuple[str, ...] = (
    "legal_instruments",
    "legal_dates",
    "legal_instrument_versions",
    "legal_provisions",
    "section_diffs",
    "judgment_extractions",
    "precedent_treatments",
    "watchlists",
    "legal_alerts",
    "legal_lifecycle_events",
    "legal_briefs",
)

#: Indexes created by v12; checked for presence so a partially applied migration completes.
V12_INDEXES: tuple[str, ...] = (
    "idx_legal_instruments_type",
    "idx_legal_dates_instrument",
    "idx_legal_versions_instrument",
    "idx_legal_provisions_version",
    "idx_section_diffs_instrument",
    "idx_judgment_extractions_instrument",
    "idx_precedent_treatments_instrument",
    "idx_legal_lifecycle_instrument",
    "idx_legal_alerts_watchlist",
    "idx_legal_alerts_instrument",
    "idx_legal_briefs_instrument",
)

MIGRATION_V12_SQL = """
CREATE TABLE IF NOT EXISTS legal_instruments (
    instrument_id     TEXT PRIMARY KEY,
    instrument_type   TEXT NOT NULL DEFAULT 'other'
        CHECK (instrument_type IN ('act', 'bill', 'ordinance', 'rule', 'regulation',
                                   'notification', 'circular', 'order', 'scheme',
                                   'judgment', 'tribunal_order', 'other')),
    title             TEXT NOT NULL DEFAULT '',
    short_title       TEXT NOT NULL DEFAULT '',
    stream            TEXT NOT NULL DEFAULT 'L' CHECK (stream IN ('T', 'C', 'L', 'W')),
    jurisdiction      TEXT NOT NULL DEFAULT '',
    court             TEXT NOT NULL DEFAULT '',
    bench_strength    INTEGER NOT NULL DEFAULT 0,
    judges_json       TEXT NOT NULL DEFAULT '[]',
    case_number       TEXT NOT NULL DEFAULT '',
    citation          TEXT NOT NULL DEFAULT '',
    source_id         TEXT NOT NULL DEFAULT '',
    document_id       TEXT NOT NULL DEFAULT '',
    lifecycle_state   TEXT NOT NULL DEFAULT 'UNKNOWN'
        CHECK (lifecycle_state IN ('UNKNOWN', 'BILL_INTRODUCED', 'HOUSE_PASSED',
            'REQUIRED_HOUSES_PASSED', 'ASSENT_PENDING', 'ASSENT_RECEIVED',
            'GAZETTE_PUBLISHED', 'COMMENCEMENT_SPECIFIED', 'PARTIALLY_IN_FORCE',
            'FULLY_IN_FORCE', 'RESERVED', 'RETURNED', 'WITHDRAWN', 'LAPSED',
            'AMENDED', 'REPEALED', 'SUPERSEDED', 'CORRIGENDUM_ISSUED',
            'JUDGMENT_DELIVERED', 'ORDER_PASSED', 'STAYED', 'REVIEW_PENDING',
            'APPEALED', 'MODIFIED', 'REVERSED')),
    verification_status TEXT NOT NULL DEFAULT 'UNVERIFIED'
        CHECK (verification_status IN ('VERIFIED', 'UNVERIFIED')),
    detail_json       TEXT NOT NULL DEFAULT '{}',
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_legal_instruments_type
    ON legal_instruments(instrument_type, jurisdiction);

CREATE TABLE IF NOT EXISTS legal_dates (
    date_id             TEXT PRIMARY KEY,
    instrument_id       TEXT NOT NULL,
    date_kind           TEXT NOT NULL
        CHECK (date_kind IN ('introduction', 'house_passed', 'assent',
            'gazette_publication', 'commencement', 'section_commencement',
            'repeal_effective', 'decision', 'filing', 'publication', 'upload',
            'retrieval', 'other')),
    date_value          TEXT NOT NULL,
    section_ref         TEXT NOT NULL DEFAULT '',
    house               TEXT NOT NULL DEFAULT '',
    source_document_id  TEXT NOT NULL DEFAULT '',
    verification_status TEXT NOT NULL DEFAULT 'UNVERIFIED'
        CHECK (verification_status IN ('VERIFIED', 'UNVERIFIED')),
    note                TEXT NOT NULL DEFAULT '',
    recorded_at         TEXT NOT NULL,
    UNIQUE (instrument_id, date_kind, date_value, section_ref, house)
);
CREATE INDEX IF NOT EXISTS idx_legal_dates_instrument
    ON legal_dates(instrument_id, date_kind);

CREATE TABLE IF NOT EXISTS legal_instrument_versions (
    version_id          TEXT PRIMARY KEY,
    instrument_id       TEXT NOT NULL,
    version_number      INTEGER NOT NULL,
    label               TEXT NOT NULL DEFAULT '',
    document_id         TEXT NOT NULL DEFAULT '',
    document_version_id TEXT NOT NULL DEFAULT '',
    source_id           TEXT NOT NULL DEFAULT '',
    amendment_source    TEXT NOT NULL DEFAULT '',
    effective_from      TEXT NOT NULL DEFAULT '',
    effective_to        TEXT NOT NULL DEFAULT '',
    verification_status TEXT NOT NULL DEFAULT 'UNVERIFIED'
        CHECK (verification_status IN ('VERIFIED', 'UNVERIFIED')),
    status              TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'superseded', 'proposed')),
    created_at          TEXT NOT NULL,
    UNIQUE (instrument_id, version_number)
);
CREATE INDEX IF NOT EXISTS idx_legal_versions_instrument
    ON legal_instrument_versions(instrument_id, version_number);

CREATE TABLE IF NOT EXISTS legal_provisions (
    provision_id   TEXT PRIMARY KEY,
    instrument_id  TEXT NOT NULL,
    version_id     TEXT NOT NULL,
    section_ref    TEXT NOT NULL,
    heading        TEXT NOT NULL DEFAULT '',
    text           TEXT NOT NULL DEFAULT '',
    passage_id     TEXT NOT NULL DEFAULT '',
    document_id    TEXT NOT NULL DEFAULT '',
    version_ref    TEXT NOT NULL DEFAULT '',
    char_start     INTEGER NOT NULL DEFAULT 0,
    char_end       INTEGER NOT NULL DEFAULT 0,
    created_at     TEXT NOT NULL,
    UNIQUE (version_id, section_ref)
);
CREATE INDEX IF NOT EXISTS idx_legal_provisions_version
    ON legal_provisions(version_id, section_ref);

CREATE TABLE IF NOT EXISTS section_diffs (
    diff_id             TEXT PRIMARY KEY,
    instrument_id       TEXT NOT NULL,
    from_version_id     TEXT NOT NULL,
    to_version_id       TEXT NOT NULL,
    section_ref         TEXT NOT NULL,
    diff_class          TEXT NOT NULL DEFAULT 'substitution'
        CHECK (diff_class IN ('insertion', 'substitution', 'omission', 'repeal',
            'definition_change', 'schedule_change', 'renumbering',
            'consequential_amendment', 'commencement_only', 'corrigendum',
            'unchanged')),
    old_text            TEXT NOT NULL DEFAULT '',
    new_text            TEXT NOT NULL DEFAULT '',
    amendment_source    TEXT NOT NULL DEFAULT '',
    effective_date      TEXT NOT NULL DEFAULT '',
    verification_status TEXT NOT NULL DEFAULT 'UNVERIFIED'
        CHECK (verification_status IN ('VERIFIED', 'UNVERIFIED')),
    created_at          TEXT NOT NULL,
    UNIQUE (instrument_id, from_version_id, to_version_id, section_ref)
);
CREATE INDEX IF NOT EXISTS idx_section_diffs_instrument
    ON section_diffs(instrument_id, effective_date);

CREATE TABLE IF NOT EXISTS judgment_extractions (
    extraction_id        TEXT PRIMARY KEY,
    instrument_id        TEXT NOT NULL,
    document_id          TEXT NOT NULL DEFAULT '',
    document_version_id  TEXT NOT NULL DEFAULT '',
    case_title           TEXT NOT NULL DEFAULT 'not extracted',
    case_number          TEXT NOT NULL DEFAULT 'not extracted',
    citation             TEXT NOT NULL DEFAULT 'not extracted',
    court                TEXT NOT NULL DEFAULT 'not extracted',
    jurisdiction         TEXT NOT NULL DEFAULT 'not extracted',
    bench_strength       INTEGER NOT NULL DEFAULT 0,
    judges_json          TEXT NOT NULL DEFAULT '[]',
    decision_date        TEXT NOT NULL DEFAULT 'not extracted',
    upload_date          TEXT NOT NULL DEFAULT 'not extracted',
    case_type            TEXT NOT NULL DEFAULT 'not extracted',
    procedural_stage     TEXT NOT NULL DEFAULT 'not extracted',
    holding              TEXT NOT NULL DEFAULT 'not extracted',
    holding_passage_id   TEXT NOT NULL DEFAULT '',
    holding_char_start   INTEGER NOT NULL DEFAULT 0,
    holding_char_end     INTEGER NOT NULL DEFAULT 0,
    obiter               TEXT NOT NULL DEFAULT 'not extracted',
    operative_directions TEXT NOT NULL DEFAULT 'not extracted',
    majority_json        TEXT NOT NULL DEFAULT '[]',
    dissent_json         TEXT NOT NULL DEFAULT '[]',
    statutes_json        TEXT NOT NULL DEFAULT '[]',
    earlier_authorities_json TEXT NOT NULL DEFAULT '[]',
    missing_fields_json  TEXT NOT NULL DEFAULT '[]',
    extraction_method    TEXT NOT NULL DEFAULT 'deterministic',
    confidence           REAL NOT NULL DEFAULT 0,
    created_at           TEXT NOT NULL,
    UNIQUE (instrument_id)
);
CREATE INDEX IF NOT EXISTS idx_judgment_extractions_instrument
    ON judgment_extractions(instrument_id);

CREATE TABLE IF NOT EXISTS precedent_treatments (
    treatment_id             TEXT PRIMARY KEY,
    instrument_id            TEXT NOT NULL,
    authority_instrument_id  TEXT NOT NULL DEFAULT '',
    authority_citation       TEXT NOT NULL DEFAULT '',
    authority_title          TEXT NOT NULL DEFAULT '',
    treatment                TEXT NOT NULL
        CHECK (treatment IN ('followed', 'distinguished', 'overruled', 'referred',
            'stayed', 'review_pending', 'appealed', 'modified', 'reversed',
            'affirmed', 'considered', 'other')),
    status                   TEXT NOT NULL DEFAULT 'UNVERIFIED'
        CHECK (status IN ('VERIFIED', 'UNVERIFIED')),
    verified_at              TEXT NOT NULL DEFAULT '',
    effective_date           TEXT NOT NULL DEFAULT '',
    note                     TEXT NOT NULL DEFAULT '',
    source_document_id       TEXT NOT NULL DEFAULT '',
    created_at               TEXT NOT NULL,
    UNIQUE (instrument_id, authority_instrument_id, authority_citation, treatment)
);
CREATE INDEX IF NOT EXISTS idx_precedent_treatments_instrument
    ON precedent_treatments(instrument_id);

CREATE TABLE IF NOT EXISTS watchlists (
    watchlist_id      TEXT PRIMARY KEY,
    name              TEXT NOT NULL,
    keywords_json     TEXT NOT NULL DEFAULT '[]',
    jurisdictions_json TEXT NOT NULL DEFAULT '[]',
    streams_json      TEXT NOT NULL DEFAULT '["L"]',
    min_priority      TEXT NOT NULL DEFAULT 'Informational'
        CHECK (min_priority IN ('Critical', 'High', 'Normal', 'Informational')),
    active            INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    notes             TEXT NOT NULL DEFAULT '',
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS legal_alerts (
    alert_id       TEXT PRIMARY KEY,
    watchlist_id   TEXT NOT NULL DEFAULT '',
    instrument_id  TEXT NOT NULL,
    event_id       TEXT NOT NULL DEFAULT '',
    priority       TEXT NOT NULL DEFAULT 'Informational'
        CHECK (priority IN ('Critical', 'High', 'Normal', 'Informational')),
    kind           TEXT NOT NULL DEFAULT 'new' CHECK (kind IN ('new', 'update')),
    update_of      TEXT NOT NULL DEFAULT '',
    title          TEXT NOT NULL DEFAULT '',
    summary        TEXT NOT NULL DEFAULT '',
    status         TEXT NOT NULL DEFAULT 'new'
        CHECK (status IN ('new', 'acknowledged', 'closed')),
    dedupe_key     TEXT NOT NULL UNIQUE,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_legal_alerts_watchlist
    ON legal_alerts(watchlist_id, status);
CREATE INDEX IF NOT EXISTS idx_legal_alerts_instrument
    ON legal_alerts(instrument_id, created_at);

CREATE TABLE IF NOT EXISTS legal_lifecycle_events (
    event_id             TEXT PRIMARY KEY,
    instrument_id        TEXT NOT NULL,
    event_type           TEXT NOT NULL
        CHECK (event_type IN ('BILL_INTRODUCED', 'HOUSE_PASSED',
            'REQUIRED_HOUSES_PASSED', 'ASSENT_PENDING', 'ASSENT_RECEIVED',
            'GAZETTE_PUBLISHED', 'COMMENCEMENT_SPECIFIED', 'PARTIALLY_IN_FORCE',
            'FULLY_IN_FORCE', 'RESERVED', 'RETURNED', 'WITHDRAWN', 'LAPSED',
            'AMENDED', 'REPEALED', 'SUPERSEDED', 'CORRIGENDUM_ISSUED',
            'JUDGMENT_DELIVERED', 'ORDER_PASSED', 'STAYED', 'REVIEW_PENDING',
            'APPEALED', 'MODIFIED', 'REVERSED', 'FOLLOWED', 'DISTINGUISHED',
            'OVERRULED', 'REFERRED', 'OTHER')),
    event_date           TEXT NOT NULL DEFAULT '',
    house                TEXT NOT NULL DEFAULT '',
    section_ref          TEXT NOT NULL DEFAULT '',
    state_before         TEXT NOT NULL DEFAULT 'UNKNOWN',
    state_after          TEXT NOT NULL DEFAULT 'UNKNOWN',
    transition_valid     INTEGER NOT NULL DEFAULT 1 CHECK (transition_valid IN (0, 1)),
    transition_note      TEXT NOT NULL DEFAULT '',
    material             INTEGER NOT NULL DEFAULT 1 CHECK (material IN (0, 1)),
    verification_status  TEXT NOT NULL DEFAULT 'UNVERIFIED'
        CHECK (verification_status IN ('VERIFIED', 'UNVERIFIED')),
    source_document_id   TEXT NOT NULL DEFAULT '',
    source_version_id    TEXT NOT NULL DEFAULT '',
    passage_id           TEXT NOT NULL DEFAULT '',
    char_start           INTEGER NOT NULL DEFAULT 0,
    char_end             INTEGER NOT NULL DEFAULT 0,
    detail_json          TEXT NOT NULL DEFAULT '{}',
    dedupe_key           TEXT NOT NULL UNIQUE,
    recorded_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_legal_lifecycle_instrument
    ON legal_lifecycle_events(instrument_id, recorded_at);

CREATE TABLE IF NOT EXISTS legal_briefs (
    brief_id               TEXT PRIMARY KEY,
    instrument_id          TEXT NOT NULL,
    event_id               TEXT NOT NULL DEFAULT '',
    title                  TEXT NOT NULL DEFAULT '',
    fields_json            TEXT NOT NULL DEFAULT '[]',
    status                 TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'needs_review', 'ready', 'withdrawn')),
    human_review_status    TEXT NOT NULL DEFAULT 'unreviewed'
        CHECK (human_review_status IN ('unreviewed', 'in_review', 'reviewed',
                                       'approved', 'rejected')),
    verification_timestamp TEXT NOT NULL DEFAULT '',
    created_at             TEXT NOT NULL,
    updated_at             TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_legal_briefs_instrument
    ON legal_briefs(instrument_id, created_at);
"""


def _version_number(value: str) -> int:
    text = str(value or "").strip()
    return int(text) if text.isdigit() else 0


def has_v12(connection: sqlite3.Connection) -> bool:
    """Whether every v12 table and index is present."""
    names = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    if not set(V12_TABLES) <= names:
        return False
    indexes = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        ).fetchall()
    }
    return set(V12_INDEXES) <= indexes


def migrate_v12(connection: sqlite3.Connection) -> dict[str, Any]:
    """Apply the legal intelligence schema (spec §8, §17.3).

    Additive and re-runnable like v11: every table and index uses ``IF NOT EXISTS``. No
    existing table is altered and no legal row is written.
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
    missing_tables = [name for name in V12_TABLES if name not in existing]
    indexes = {
        str(item[0])
        for item in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        ).fetchall()
    }
    missing_indexes = [name for name in V12_INDEXES if name not in indexes]
    if (
        not missing_tables
        and not missing_indexes
        and _version_number(before) >= int(SCHEMA_VERSION_V12)
    ):
        return {
            "previous_version": before,
            "version": SCHEMA_VERSION_V12,
            "created_tables": [],
            "created_indexes": [],
            "applied": False,
        }

    connection.executescript(MIGRATION_V12_SQL)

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
            (SCHEMA_VERSION_V12, utc_now(), json.dumps(detail, sort_keys=True)),
        )
        connection.execute(
            """
            INSERT INTO meta(key, value) VALUES('schema_version', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (SCHEMA_VERSION_V12,),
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
        "version": SCHEMA_VERSION_V12,
        "created_tables": missing_tables,
        "created_indexes": missing_indexes,
        "applied": bool(
            missing_tables
            or missing_indexes
            or _version_number(before) < int(SCHEMA_VERSION_V12)
        ),
    }
