"""Newsroom run records: one primary action, every stage recorded, no stage faked.

``start_newsroom_run`` is the single action the brief calls **Start Newsroom Run**. In
Phase 1 it records what was asked for: a ``workflow_runs`` row in state ``queued`` and
one ``workflow_stages`` row per configured stage in state ``pending``. It does not mark
any stage running or done, because no executor exists yet — the detail row says so in
plain words. When the executor arrives (MB8-02) it will lease these same rows and move
statuses with the same audit trail.

A second press while a run is still queued returns the existing queued run instead of
stacking duplicates, so a double click cannot create two runs.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import audit
from lexbrief.sysinfo import utc_now

__all__ = [
    "NEWSROOM_STAGES",
    "NEWSROOM_STAGE_KEYS",
    "get_run",
    "list_runs",
    "start_newsroom_run",
    "stage_summary",
]

#: The stages of a newsroom run, in order. Keys are stable; labels are for display.
NEWSROOM_STAGES: tuple[tuple[str, str], ...] = (
    ("discover", "Discover"),
    ("score", "Score topics"),
    ("research", "Research dossier"),
    ("verify", "Verify claims"),
    ("ideate", "Editorial angles"),
    ("draft", "Draft content"),
    ("media", "Media production"),
    ("quality_check", "Quality check"),
    ("approval", "Owner approval"),
    ("schedule", "Schedule"),
    ("publish", "Publish"),
    ("analytics", "Collect analytics"),
)

NEWSROOM_STAGE_KEYS: tuple[str, ...] = tuple(key for key, _ in NEWSROOM_STAGES)

_EXECUTOR_NOTE = (
    "Queued only: the workflow executor is not implemented yet (Phase 8), so no stage "
    "has run. Stages stay pending until an executor records a real outcome."
)


def stage_summary(stages: list[dict[str, Any]]) -> dict[str, int]:
    summary: dict[str, int] = {}
    for stage in stages:
        status = str(stage.get("status") or "pending")
        summary[status] = summary.get(status, 0) + 1
    return summary


def _stage_row(row: Any) -> dict[str, Any]:
    try:
        output = json.loads(row["output_json"] or "{}")
    except ValueError:
        output = {}
    return {
        "stage_id": str(row["stage_id"]),
        "run_id": str(row["run_id"]),
        "stage": str(row["stage"]),
        "sequence": int(row["sequence"]),
        "status": str(row["status"]),
        "attempts": int(row["attempts"]),
        "started_at": str(row["started_at"] or ""),
        "finished_at": str(row["finished_at"] or ""),
        "error": str(row["error"] or ""),
        "output": output,
        "updated_at": str(row["updated_at"] or ""),
    }


def _run_row(row: Any, stages: list[dict[str, Any]]) -> dict[str, Any]:
    try:
        detail = json.loads(row["detail_json"] or "{}")
    except ValueError:
        detail = {}
    labels = dict(NEWSROOM_STAGES)
    return {
        "run_id": str(row["run_id"]),
        "kind": str(row["kind"]),
        "trigger": str(row["trigger"]),
        "actor": str(row["actor"]),
        "status": str(row["status"]),
        "started_at": str(row["started_at"] or ""),
        "finished_at": str(row["finished_at"] or ""),
        "error": str(row["error"] or ""),
        "detail": detail,
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
        "stages": [
            {**stage, "label": labels.get(stage["stage"], stage["stage"])} for stage in stages
        ],
        "stage_summary": stage_summary(stages),
    }


def get_run(connection: sqlite3.Connection, run_id: str) -> dict[str, Any] | None:
    row = connection.execute(
        "SELECT * FROM workflow_runs WHERE run_id = ?", (run_id,)
    ).fetchone()
    if row is None:
        return None
    stages = [
        _stage_row(stage_row)
        for stage_row in connection.execute(
            "SELECT * FROM workflow_stages WHERE run_id = ? ORDER BY sequence, stage",
            (run_id,),
        ).fetchall()
    ]
    return _run_row(row, stages)


def list_runs(connection: sqlite3.Connection, limit: int = 10) -> list[dict[str, Any]]:
    """Newest runs first; each carries its stages. Small table, so the list is complete."""
    limit = max(1, min(int(limit or 10), 100))
    rows = connection.execute(
        "SELECT run_id FROM workflow_runs ORDER BY created_at DESC, rowid DESC LIMIT ?",
        (limit,),
    ).fetchall()
    runs = []
    for row in rows:
        run = get_run(connection, str(row[0]))
        if run is not None:
            runs.append(run)
    return runs


def queued_run(connection: sqlite3.Connection, kind: str = "newsroom_run") -> dict[str, Any] | None:
    row = connection.execute(
        "SELECT run_id FROM workflow_runs WHERE kind = ? AND status = 'queued'"
        " ORDER BY created_at DESC, rowid DESC LIMIT 1",
        (kind,),
    ).fetchone()
    return get_run(connection, str(row[0])) if row is not None else None


def start_newsroom_run(
    connection: sqlite3.Connection,
    *,
    actor: str = "owner",
    trigger: str = "manual",
    settings: Any = None,
    kind: str = "newsroom_run",
) -> dict[str, Any]:
    """Record a queued newsroom run with every stage pending. Returns ``{"created", "run"}``.

    If a queued run of the same kind already exists it is returned unchanged with
    ``created: False`` — one press, one queued run.
    """
    existing = queued_run(connection, kind)
    if existing is not None:
        return {"created": False, "run": existing, "message": "A run is already queued."}

    now = utc_now()
    run_id = deterministic_id("wfr", kind, now, actor, trigger)
    # utc_now has second precision; the queued-run guard above already prevents two live
    # runs in one second, and the suffix keeps a re-run after completion distinct.
    suffix = connection.execute(
        "SELECT COUNT(*) FROM workflow_runs WHERE kind = ?", (kind,)
    ).fetchone()[0]
    if connection.execute(
        "SELECT 1 FROM workflow_runs WHERE run_id = ?", (run_id,)
    ).fetchone():
        run_id = deterministic_id("wfr", kind, now, actor, trigger, int(suffix))
    detail = {
        "stage_count": len(NEWSROOM_STAGES),
        "executor": "not_implemented",
        "note": _EXECUTOR_NOTE,
    }
    started = False
    if not connection.in_transaction:
        connection.execute("BEGIN IMMEDIATE")
        started = True
    try:
        connection.execute(
            """
            INSERT INTO workflow_runs (
                run_id, kind, trigger, actor, status, started_at, finished_at, error,
                detail_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'queued', '', '', '', ?, ?, ?)
            """,
            (
                run_id,
                kind,
                str(trigger or "manual"),
                str(actor or "owner"),
                json.dumps(detail, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        for sequence, (key, _label) in enumerate(NEWSROOM_STAGES, start=1):
            connection.execute(
                """
                INSERT INTO workflow_stages (
                    stage_id, run_id, stage, sequence, status, attempts, started_at,
                    finished_at, error, output_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'pending', 0, '', '', '', '{}', ?, ?)
                """,
                (
                    deterministic_id("wfs", run_id, key),
                    run_id,
                    key,
                    sequence,
                    now,
                    now,
                ),
            )
        if started:
            connection.commit()
    except Exception:
        if started:
            connection.rollback()
        raise

    event = {
        "kind": kind,
        "trigger": str(trigger or "manual"),
        "stages": list(NEWSROOM_STAGE_KEYS),
        "executor": "not_implemented",
    }
    if settings is not None:
        audit.record_and_mirror(
            settings,
            connection,
            "workflow.started",
            actor=actor,
            entity_type="workflow_run",
            entity_id=run_id,
            detail=event,
            status="queued",
        )
    else:
        audit.record(
            connection,
            "workflow.started",
            actor=actor,
            entity_type="workflow_run",
            entity_id=run_id,
            detail=event,
        )
    run = get_run(connection, run_id)
    return {"created": True, "run": run, "message": "Newsroom run queued."}
