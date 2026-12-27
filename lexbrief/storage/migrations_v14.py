"""Schema v14 — quality control, risk routing, human review queue and incident cases (spec §10).

Additive and idempotent like v13: every table, index and trigger uses ``IF NOT EXISTS``,
no existing table is altered and no row is written by the migration.

Tables:

* ``qc_runs`` — one immutable record per quality-control evaluation of a content version:
  the five gates' combined decision (``pass`` / ``human_review`` / ``blocked``), the risk
  class (§10.2) and the policy version the thresholds came from.
* ``qc_gates`` — one row per independent gate (factual, citation, editorial, technical,
  rights), each with its own status, checks run, hard-fail flag and findings (FR-039).
* ``qc_scores`` — the eight independent §10.3 scores recorded per run, never averaged into
  the decision: a failed gate is a hard failure regardless of any score (FR-040).
* ``qc_policies`` — versioned, sample-calibrated threshold sets (§10.3).
* ``review_queue`` — the human review queue: a waiting item cannot be published until an
  owner decision is recorded against its queue entry.
* ``incident_cases`` — complaint / correction / takedown incident cases with category,
  severity, affected channel, response deadline and resolution (§10.4).
* ``incident_evidence`` — append-only preserved evidence. Triggers refuse UPDATE and
  DELETE so evidence cannot be rewritten or destroyed by the application.
* ``incident_actions`` — append-only trail of every case action, including refused
  attempts by an agent to take a forbidden legal action.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from lexbrief.sysinfo import utc_now

SCHEMA_VERSION_V14 = "14"

#: New tables introduced by v14 (spec §10).
V14_TABLES: tuple[str, ...] = (
    "qc_runs",
    "qc_gates",
    "qc_scores",
    "qc_policies",
    "review_queue",
    "incident_cases",
    "incident_evidence",
    "incident_actions",
)

#: Indexes created by v14; checked for presence so a partially applied migration completes.
V14_INDEXES: tuple[str, ...] = (
    "idx_qc_runs_item",
    "idx_qc_gates_run",
    "idx_review_queue_status",
    "idx_review_queue_item",
    "idx_incident_cases_status",
    "idx_incident_cases_category",
    "idx_incident_evidence_case",
    "idx_incident_actions_case",
)

#: Triggers created by v14 — evidence is append-only at the database level.
V14_TRIGGERS: tuple[str, ...] = (
    "trg_incident_evidence_no_update",
    "trg_incident_evidence_no_delete",
)

MIGRATION_V14_SQL = """
CREATE TABLE IF NOT EXISTS qc_runs (
    qc_run_id              TEXT PRIMARY KEY,
    item_id                TEXT NOT NULL
                           REFERENCES content_items(item_id) ON DELETE CASCADE,
    version                INTEGER NOT NULL DEFAULT 0 CHECK (version >= 0),
    format                 TEXT NOT NULL DEFAULT '',
    platform               TEXT NOT NULL DEFAULT '',
    policy_version         TEXT NOT NULL DEFAULT 'qc-policy-v1',
    risk_class             TEXT NOT NULL DEFAULT 'low'
        CHECK (risk_class IN ('low', 'medium', 'high', 'blocked')),
    decision               TEXT NOT NULL DEFAULT 'human_review'
        CHECK (decision IN ('pass', 'human_review', 'blocked')),
    hard_fail              INTEGER NOT NULL DEFAULT 0 CHECK (hard_fail IN (0, 1)),
    requires_human_review  INTEGER NOT NULL DEFAULT 0
        CHECK (requires_human_review IN (0, 1)),
    autopilot_eligible     INTEGER NOT NULL DEFAULT 0
        CHECK (autopilot_eligible IN (0, 1)),
    risk_signals_json      TEXT NOT NULL DEFAULT '[]',
    reason                 TEXT NOT NULL DEFAULT '',
    content_digest         TEXT NOT NULL DEFAULT '',
    model_calls            INTEGER NOT NULL DEFAULT 0 CHECK (model_calls >= 0),
    created_at             TEXT NOT NULL,
    created_by             TEXT NOT NULL DEFAULT 'qc',
    finished_at            TEXT NOT NULL DEFAULT '',
    CHECK (length(trim(item_id)) > 0)
);

CREATE TABLE IF NOT EXISTS qc_gates (
    gate_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    qc_run_id    TEXT NOT NULL REFERENCES qc_runs(qc_run_id) ON DELETE CASCADE,
    gate         TEXT NOT NULL
        CHECK (gate IN ('factual', 'citation', 'editorial', 'technical', 'rights')),
    status       TEXT NOT NULL CHECK (status IN ('pass', 'fail')),
    hard_fail    INTEGER NOT NULL DEFAULT 0 CHECK (hard_fail IN (0, 1)),
    checks_run   INTEGER NOT NULL DEFAULT 0 CHECK (checks_run >= 0),
    findings_json TEXT NOT NULL DEFAULT '[]',
    checked_at   TEXT NOT NULL,
    UNIQUE (qc_run_id, gate)
);

CREATE TABLE IF NOT EXISTS qc_scores (
    qc_run_id  TEXT NOT NULL REFERENCES qc_runs(qc_run_id) ON DELETE CASCADE,
    metric     TEXT NOT NULL CHECK (metric IN (
                   'factual_support', 'citation_accuracy', 'relevance', 'clarity',
                   'originality', 'brand_fit', 'format_compliance', 'risk'
               )),
    score      REAL NOT NULL CHECK (score >= 0 AND score <= 1),
    threshold  REAL NOT NULL DEFAULT 0 CHECK (threshold >= 0 AND threshold <= 1),
    passed     INTEGER NOT NULL DEFAULT 1 CHECK (passed IN (0, 1)),
    notes      TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (qc_run_id, metric)
);

CREATE TABLE IF NOT EXISTS qc_policies (
    version             TEXT PRIMARY KEY,
    thresholds_json     TEXT NOT NULL DEFAULT '{}',
    calibration_samples INTEGER NOT NULL DEFAULT 0 CHECK (calibration_samples >= 0),
    calibrated_against  TEXT NOT NULL DEFAULT '',
    active              INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at          TEXT NOT NULL,
    created_by          TEXT NOT NULL DEFAULT 'owner',
    CHECK (length(trim(version)) > 0)
);

CREATE TABLE IF NOT EXISTS review_queue (
    queue_id        TEXT PRIMARY KEY,
    item_id         TEXT NOT NULL
                    REFERENCES content_items(item_id) ON DELETE CASCADE,
    qc_run_id       TEXT NOT NULL DEFAULT '',
    risk_class      TEXT NOT NULL DEFAULT 'medium'
        CHECK (risk_class IN ('low', 'medium', 'high', 'blocked')),
    reason          TEXT NOT NULL DEFAULT '',
    priority        INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'waiting'
        CHECK (status IN ('waiting', 'claimed', 'approved', 'rejected', 'cancelled')),
    claimed_by      TEXT NOT NULL DEFAULT '',
    claimed_at      TEXT NOT NULL DEFAULT '',
    resolved_by     TEXT NOT NULL DEFAULT '',
    resolved_at     TEXT NOT NULL DEFAULT '',
    resolution_note TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    UNIQUE (qc_run_id, item_id),
    CHECK (length(trim(item_id)) > 0)
);

CREATE TABLE IF NOT EXISTS incident_cases (
    incident_id             TEXT PRIMARY KEY,
    category                TEXT NOT NULL CHECK (category IN (
                                'copyright_claim', 'defamation_complaint',
                                'privacy_complaint', 'trademark_ip_dispute',
                                'platform_warning_or_takedown', 'factual_correction',
                                'incorrect_legal_citation_or_status',
                                'security_credential_incident', 'unauthorised_publication',
                                'brand_reputation_concern'
                            )),
    severity                TEXT NOT NULL DEFAULT 'medium'
        CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    status                  TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'investigating', 'escalated', 'awaiting_owner',
                          'resolved', 'closed')),
    title                   TEXT NOT NULL,
    description             TEXT NOT NULL DEFAULT '',
    channel                 TEXT NOT NULL DEFAULT '',
    item_id                 TEXT NOT NULL DEFAULT '',
    publication_id          TEXT NOT NULL DEFAULT '',
    campaign_id             TEXT NOT NULL DEFAULT '',
    response_deadline       TEXT NOT NULL DEFAULT '',
    owner_notified_at       TEXT NOT NULL DEFAULT '',
    escalated_at            TEXT NOT NULL DEFAULT '',
    escalated_to            TEXT NOT NULL DEFAULT '',
    decision                TEXT NOT NULL DEFAULT '',
    resolution              TEXT NOT NULL DEFAULT '',
    preserved_evidence_count INTEGER NOT NULL DEFAULT 0
        CHECK (preserved_evidence_count >= 0),
    created_at              TEXT NOT NULL,
    created_by              TEXT NOT NULL DEFAULT 'owner',
    updated_at              TEXT NOT NULL,
    resolved_at             TEXT NOT NULL DEFAULT '',
    CHECK (length(trim(title)) > 0)
);

CREATE TABLE IF NOT EXISTS incident_evidence (
    evidence_id   TEXT PRIMARY KEY,
    incident_id   TEXT NOT NULL REFERENCES incident_cases(incident_id),
    kind          TEXT NOT NULL CHECK (kind IN (
                      'content', 'version', 'prompt_model_trace', 'source_document',
                      'approval', 'publication_record', 'timestamp', 'dossier', 'other'
                  )),
    label         TEXT NOT NULL DEFAULT '',
    digest        TEXT NOT NULL,
    content_json  TEXT NOT NULL DEFAULT '{}',
    source_ref    TEXT NOT NULL DEFAULT '',
    preserved_at  TEXT NOT NULL,
    preserved_by  TEXT NOT NULL DEFAULT 'owner',
    note          TEXT NOT NULL DEFAULT '',
    CHECK (length(trim(digest)) > 0)
);

CREATE TABLE IF NOT EXISTS incident_actions (
    action_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id  TEXT NOT NULL REFERENCES incident_cases(incident_id) ON DELETE CASCADE,
    action       TEXT NOT NULL CHECK (action IN (
                     'created', 'evidence_preserved', 'owner_notified',
                     'dossier_prepared', 'channel_paused', 'item_locked',
                     'escalated', 'routed_to_counsel', 'decision_recorded',
                     'resolved', 'action_refused'
                 )),
    actor        TEXT NOT NULL DEFAULT 'owner',
    detail_json  TEXT NOT NULL DEFAULT '{}',
    created_at   TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_qc_runs_item
    ON qc_runs (item_id, created_at);
CREATE INDEX IF NOT EXISTS idx_qc_gates_run
    ON qc_gates (qc_run_id);
CREATE INDEX IF NOT EXISTS idx_review_queue_status
    ON review_queue (status, created_at);
CREATE INDEX IF NOT EXISTS idx_review_queue_item
    ON review_queue (item_id);
CREATE INDEX IF NOT EXISTS idx_incident_cases_status
    ON incident_cases (status, created_at);
CREATE INDEX IF NOT EXISTS idx_incident_cases_category
    ON incident_cases (category);
CREATE INDEX IF NOT EXISTS idx_incident_evidence_case
    ON incident_evidence (incident_id);
CREATE INDEX IF NOT EXISTS idx_incident_actions_case
    ON incident_actions (incident_id);

CREATE TRIGGER IF NOT EXISTS trg_incident_evidence_no_update
BEFORE UPDATE ON incident_evidence
BEGIN
    SELECT RAISE(ABORT, 'incident_evidence is append-only: evidence cannot be rewritten');
END;

CREATE TRIGGER IF NOT EXISTS trg_incident_evidence_no_delete
BEFORE DELETE ON incident_evidence
BEGIN
    SELECT RAISE(ABORT, 'incident_evidence is append-only: evidence cannot be deleted');
END;
"""


def _version_number(value: str) -> int:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return 0


def has_v14(connection: sqlite3.Connection) -> bool:
    """True when every v14 table, index and trigger exists."""
    names = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    if not set(V14_TABLES) <= names:
        return False
    indexes = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        ).fetchall()
    }
    if not set(V14_INDEXES) <= indexes:
        return False
    triggers = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger'"
        ).fetchall()
    }
    return set(V14_TRIGGERS) <= triggers


def migrate_v14(connection: sqlite3.Connection) -> dict[str, Any]:
    """Apply the quality-control and incident schema (spec §10).

    Additive and re-runnable like v13: every table, index and trigger uses ``IF NOT
    EXISTS``. No existing table is altered and no row is written.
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
    missing_tables = [name for name in V14_TABLES if name not in existing]
    indexes = {
        str(item[0])
        for item in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        ).fetchall()
    }
    missing_indexes = [name for name in V14_INDEXES if name not in indexes]
    triggers = {
        str(item[0])
        for item in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger'"
        ).fetchall()
    }
    missing_triggers = [name for name in V14_TRIGGERS if name not in triggers]
    if (
        not missing_tables
        and not missing_indexes
        and not missing_triggers
        and _version_number(before) >= int(SCHEMA_VERSION_V14)
    ):
        return {
            "previous_version": before,
            "version": SCHEMA_VERSION_V14,
            "created_tables": [],
            "created_indexes": [],
            "created_triggers": [],
            "applied": False,
        }

    connection.executescript(MIGRATION_V14_SQL)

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
            (SCHEMA_VERSION_V14, utc_now(), json.dumps(detail, sort_keys=True)),
        )
        connection.execute(
            """
            INSERT INTO meta(key, value) VALUES('schema_version', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (SCHEMA_VERSION_V14,),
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
        "version": SCHEMA_VERSION_V14,
        "created_tables": missing_tables,
        "created_indexes": missing_indexes,
        "created_triggers": missing_triggers,
        "applied": bool(
            missing_tables
            or missing_indexes
            or missing_triggers
            or _version_number(before) < int(SCHEMA_VERSION_V14)
        ),
    }
