"""Hash-chained audit log for the Studio, mirrored to ``logs/actions.jsonl``.

Why a second audit store when :mod:`lexbrief.actionlog` already exists? The JSONL
file is the quick human trail, but a single edited line leaves no trace. The table
here chains every row to the one before it (``prev_hash`` -> ``entry_hash``), so an
edit or deletion in the middle is detectable by :func:`verify_chain`. The JSONL file
stays as the mirror so existing tooling keeps reading the same file.

Canonical hash input, joined by newlines::

    prev_hash, created_at, actor, action, entity_type, entity_id, detail_json

``detail_json`` is serialised with sorted keys and no whitespace, so the same payload
always hashes the same. The first row's ``prev_hash`` is 64 zeros. Nothing in this
module truncates, redacts or inspects secret values; callers must pass a detail that
is already safe to store (never a password, token or key).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

from lexbrief.actionlog import append_action
from lexbrief.storage.migrations import deterministic_id
from lexbrief.sysinfo import utc_now

GENESIS_HASH = "0" * 64


def _canonical_detail(detail: Any) -> str:
    if detail is None:
        detail = {}
    if isinstance(detail, str):
        # A caller passing a sentence gets it stored as the JSON string it is, so the
        # column is always valid JSON and the hash covers exactly what is stored.
        return json.dumps(detail, ensure_ascii=False)
    return json.dumps(detail, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def entry_hash(
    prev_hash: str,
    created_at: str,
    actor: str,
    action: str,
    entity_type: str,
    entity_id: str,
    detail_json: str,
) -> str:
    """The chain hash for one entry. Pure, so a verifier recomputes it independently."""
    material = "\n".join(
        (
            str(prev_hash),
            str(created_at),
            str(actor),
            str(action),
            str(entity_type),
            str(entity_id),
            str(detail_json),
        )
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def record(
    connection: sqlite3.Connection,
    action: str,
    *,
    actor: str = "owner",
    entity_type: str = "",
    entity_id: str = "",
    detail: Any = None,
    source: str = "studio",
    created_at: str | None = None,
) -> dict[str, Any]:
    """Append one audit row, chained to the current tail. Never raises on empty fields."""
    action_text = str(action or "").strip()
    if not action_text:
        raise ValueError("an audit entry needs an action")
    when = str(created_at or utc_now())
    actor_text = str(actor or "").strip() or "owner"
    detail_json = _canonical_detail(detail)

    started = False
    if not connection.in_transaction:
        connection.execute("BEGIN IMMEDIATE")
        started = True
    try:
        tail = connection.execute(
            "SELECT entry_hash FROM audit_logs ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        prev_hash = str(tail[0]) if tail is not None and tail[0] else GENESIS_HASH
        digest = entry_hash(
            prev_hash,
            when,
            actor_text,
            action_text,
            str(entity_type or ""),
            str(entity_id or ""),
            detail_json,
        )
        audit_id = deterministic_id("aud", prev_hash, when, action_text, entity_id, detail_json)
        # deterministic_id is a 16-hex prefix; a duplicate would mean the same entry was
        # recorded twice against the same tail (a retry inside one transaction).
        existing = connection.execute(
            "SELECT 1 FROM audit_logs WHERE audit_id = ?", (audit_id,)
        ).fetchone()
        if existing is not None:
            audit_id = deterministic_id(
                "aud", prev_hash, when, action_text, entity_id, detail_json, "retry"
            )
        connection.execute(
            """
            INSERT INTO audit_logs (
                audit_id, created_at, actor, action, entity_type, entity_id,
                detail_json, prev_hash, entry_hash, source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                audit_id,
                when,
                actor_text,
                action_text,
                str(entity_type or ""),
                str(entity_id or ""),
                detail_json,
                prev_hash,
                digest,
                str(source or "studio"),
            ),
        )
        if started:
            connection.commit()
    except Exception:
        if started:
            connection.rollback()
        raise
    row = connection.execute(
        "SELECT seq, audit_id, created_at, actor, action, entity_type, entity_id,"
        " detail_json, prev_hash, entry_hash, source FROM audit_logs WHERE audit_id = ?",
        (audit_id,),
    ).fetchone()
    return _row_to_dict(row)


def _row_to_dict(row: Any) -> dict[str, Any]:
    return {
        "seq": int(row[0]),
        "audit_id": str(row[1]),
        "created_at": str(row[2]),
        "actor": str(row[3]),
        "action": str(row[4]),
        "entity_type": str(row[5]),
        "entity_id": str(row[6]),
        "detail": json.loads(row[7] or "{}"),
        "prev_hash": str(row[8]),
        "entry_hash": str(row[9]),
        "source": str(row[10]),
    }


def recent(connection: sqlite3.Connection, limit: int = 20) -> list[dict[str, Any]]:
    """Newest entries first."""
    limit = max(1, min(int(limit or 20), 200))
    rows = connection.execute(
        "SELECT seq, audit_id, created_at, actor, action, entity_type, entity_id,"
        " detail_json, prev_hash, entry_hash, source FROM audit_logs"
        " ORDER BY seq DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [_row_to_dict(row) for row in rows]


def verify_chain(connection: sqlite3.Connection) -> dict[str, Any]:
    """Recompute the whole chain. Reports the first row that breaks it, if any."""
    checked = 0
    expected_prev = GENESIS_HASH
    rows = connection.execute(
        "SELECT seq, created_at, actor, action, entity_type, entity_id, detail_json,"
        " prev_hash, entry_hash FROM audit_logs ORDER BY seq ASC"
    ).fetchall()
    for row in rows:
        checked += 1
        seq = int(row[0])
        stored_prev = str(row[7] or "")
        stored_hash = str(row[8] or "")
        if stored_prev != expected_prev:
            return {
                "ok": False,
                "checked": checked,
                "broken_at_seq": seq,
                "reason": "prev_hash does not match the previous entry",
            }
        recomputed = entry_hash(
            stored_prev,
            str(row[1] or ""),
            str(row[2] or ""),
            str(row[3] or ""),
            str(row[4] or ""),
            str(row[5] or ""),
            str(row[6] or ""),
        )
        if recomputed != stored_hash:
            return {
                "ok": False,
                "checked": checked,
                "broken_at_seq": seq,
                "reason": "entry_hash does not match the stored content",
            }
        expected_prev = stored_hash
    return {"ok": True, "checked": checked, "broken_at_seq": None, "reason": ""}


def record_and_mirror(
    settings: Any,
    connection: sqlite3.Connection,
    action: str,
    *,
    actor: str = "owner",
    entity_type: str = "",
    entity_id: str = "",
    detail: Any = None,
    source: str = "studio",
    brief_id: str = "",
    event_id: str = "",
    status: str = "",
) -> dict[str, Any]:
    """Record in the hash chain, then append the same event to ``logs/actions.jsonl``.

    The JSONL mirror is best-effort after the chain row is committed: a full disk on
    the log line must not lose the audit fact already recorded. The mirror result is
    reported as ``mirrored`` so the caller can say whether the line was written.
    """
    entry = record(
        connection,
        action,
        actor=actor,
        entity_type=entity_type,
        entity_id=entity_id,
        detail=detail,
        source=source,
    )
    mirrored = False
    try:
        summary = detail if isinstance(detail, str) else json.dumps(detail or {}, ensure_ascii=False)
        append_action(
            settings,
            action,
            actor=actor,
            brief_id=brief_id,
            event_id=event_id,
            status=status or str(entity_type or ""),
            detail=summary[:500],
            audit_id=entry["audit_id"],
            entity_id=entity_id,
        )
        mirrored = True
    except Exception:  # the chain row is the record of truth; the mirror is convenience
        mirrored = False
    entry["mirrored"] = mirrored
    return entry
