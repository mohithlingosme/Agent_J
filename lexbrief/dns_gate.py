"""The DNS and domain change gate (spec §12.6, FR-050).

The spec is explicit that production DNS changes, registrar/domain transfers and mail DNS
records (MX, SPF, DKIM, DMARC) always need owner approval, and that the DNS zone records
must be backed up before any approved change. This module encodes that gate as data:

* :func:`backup_zone` stores a content-addressed snapshot of the zone's records. Nothing
  is approved against a zone without one.
* :func:`request_change` always files a new request as ``blocked_no_backup`` — there is no
  argument that creates an approved request.
* :func:`approve_change` requires ``approved_by == "owner"``, a non-empty ``approval_ref``
  and an existing zone backup; without a backup the change stays blocked and the call
  raises.
* :func:`record_applied` records that the change was applied *outside* this system. This
  module never talks to a DNS provider and never changes a registrar: it produces the
  approval record, not the mutation.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any, Iterable, Mapping

from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import audit
from lexbrief.sysinfo import utc_now

__all__ = [
    "RECORD_TYPES",
    "MAIL_RECORD_TYPES",
    "STATUSES",
    "DnsGateError",
    "normalize_zone",
    "backup_zone",
    "latest_backup",
    "list_backups",
    "request_change",
    "approve_change",
    "record_applied",
    "cancel_change",
    "get_change",
    "list_changes",
    "assess_request",
]

RECORD_TYPES: tuple[str, ...] = (
    "A",
    "AAAA",
    "CNAME",
    "TXT",
    "MX",
    "NS",
    "CAA",
    "SRV",
    "SPF",
    "DKIM",
    "DMARC",
)

#: Record types that affect mail delivery and therefore need explicit owner approval (§12.6).
MAIL_RECORD_TYPES: tuple[str, ...] = ("MX", "SPF", "DKIM", "DMARC")

STATUSES: tuple[str, ...] = (
    "blocked_no_backup",
    "blocked_no_approval",
    "approved",
    "applied",
    "cancelled",
)


class DnsGateError(ValueError):
    """A DNS change request that the gate refuses."""


def _rows(cursor: sqlite3.Cursor) -> list[dict[str, Any]]:
    columns = [str(col[0]) for col in (cursor.description or [])]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _row(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
    rows = _rows(conn.execute(sql, params))
    return rows[0] if rows else None


def normalize_zone(zone: object) -> str:
    text = str(zone or "").strip().lower().rstrip(".")
    if not text or " " in text or "/" in text:
        raise DnsGateError(f"invalid zone name: {zone!r}")
    return text


def _canonical_records(records: Iterable[Mapping[str, Any]]) -> str:
    normalised: list[dict[str, Any]] = []
    for record in records:
        if isinstance(record, Mapping):
            normalised.append({str(k): record[k] for k in sorted(record)})
        else:
            normalised.append({"value": str(record)})
    normalised.sort(key=lambda item: json.dumps(item, sort_keys=True, default=str))
    return json.dumps(normalised, sort_keys=True, separators=(",", ":"), default=str)


def backup_zone(
    conn: sqlite3.Connection,
    *,
    zone: str,
    records: Iterable[Mapping[str, Any]],
    actor: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    """Store a content-addressed snapshot of the zone's records; idempotent per content."""
    name = normalize_zone(zone)
    record_list = list(records or [])
    if not record_list:
        raise DnsGateError("a zone backup needs at least one record; an empty backup proves nothing")
    canonical = _canonical_records(record_list)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    backup_id = deterministic_id("dnsbak", name, digest)
    existing = _row(conn, "SELECT * FROM dns_zone_backups WHERE backup_id = ?", (backup_id,))
    if existing is not None:
        existing["created"] = False
        return existing
    stamp = at or utc_now()
    conn.execute(
        """
        INSERT INTO dns_zone_backups (
            backup_id, zone, records_json, digest, record_count, taken_at, taken_by
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (backup_id, name, canonical, digest, len(record_list), stamp, actor),
    )
    audit.record(
        conn,
        "dns.backup.taken",
        actor=actor,
        entity_type="dns_zone_backup",
        entity_id=backup_id,
        detail={"zone": name, "record_count": len(record_list), "digest": digest},
        created_at=stamp,
    )
    conn.commit()
    row = _row(conn, "SELECT * FROM dns_zone_backups WHERE backup_id = ?", (backup_id,)) or {}
    row["created"] = True
    return row


def latest_backup(conn: sqlite3.Connection, zone: str) -> dict[str, Any] | None:
    name = normalize_zone(zone)
    return _row(
        conn,
        "SELECT * FROM dns_zone_backups WHERE zone = ?"
        " ORDER BY taken_at DESC, backup_id DESC LIMIT 1",
        (name,),
    )


def list_backups(conn: sqlite3.Connection, *, zone: str = "") -> list[dict[str, Any]]:
    if zone:
        return _rows(
            conn.execute(
                "SELECT * FROM dns_zone_backups WHERE zone = ? ORDER BY taken_at ASC, backup_id ASC",
                (normalize_zone(zone),),
            )
        )
    return _rows(
        conn.execute("SELECT * FROM dns_zone_backups ORDER BY taken_at ASC, backup_id ASC")
    )


def request_change(
    conn: sqlite3.Connection,
    *,
    zone: str,
    record_type: str,
    record_name: str,
    proposed_value: str,
    current_value: str = "",
    reason: str = "",
    requested_by: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    """File a DNS change request. Always starts blocked until a backup and approval exist."""
    name = normalize_zone(zone)
    kind = str(record_type or "").strip().upper()
    if kind not in RECORD_TYPES:
        raise DnsGateError(f"unsupported DNS record type {record_type!r}")
    owner_name = str(record_name or "").strip()
    if not owner_name:
        raise DnsGateError("a DNS change needs a record name")
    proposed = str(proposed_value or "").strip()
    current = str(current_value or "").strip()
    if not proposed:
        raise DnsGateError("a DNS change needs a proposed value")
    if current and proposed == current:
        raise DnsGateError("the proposed value equals the current value")
    stamp = at or utc_now()
    request_id = deterministic_id(
        "dnsreq", name, kind, owner_name, current, proposed, stamp
    )
    existing = _row(conn, "SELECT * FROM dns_change_requests WHERE request_id = ?", (request_id,))
    if existing is not None:
        return existing
    conn.execute(
        """
        INSERT INTO dns_change_requests (
            request_id, zone, record_type, record_name, current_value,
            proposed_value, reason, status, requested_by, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'blocked_no_backup', ?, ?, ?)
        """,
        (
            request_id,
            name,
            kind,
            owner_name,
            current,
            proposed,
            str(reason or ""),
            requested_by,
            stamp,
            stamp,
        ),
    )
    audit.record(
        conn,
        "dns.change.requested",
        actor=requested_by,
        entity_type="dns_change_request",
        entity_id=request_id,
        detail={"zone": name, "record_type": kind, "record_name": owner_name},
        created_at=stamp,
    )
    conn.commit()
    return _row(conn, "SELECT * FROM dns_change_requests WHERE request_id = ?", (request_id,)) or {}


def get_change(conn: sqlite3.Connection, request_id: str) -> dict[str, Any] | None:
    return _row(conn, "SELECT * FROM dns_change_requests WHERE request_id = ?", (request_id,))


def list_changes(conn: sqlite3.Connection, *, status: str = "") -> list[dict[str, Any]]:
    sql = "SELECT * FROM dns_change_requests"
    params: list[Any] = []
    if status:
        sql += " WHERE status = ?"
        params.append(status)
    sql += " ORDER BY created_at ASC, request_id ASC"
    return _rows(conn.execute(sql, tuple(params)))


def approve_change(
    conn: sqlite3.Connection,
    request_id: str,
    *,
    approved_by: str = "owner",
    approval_ref: str,
    backup_id: str = "",
    at: str = "",
) -> dict[str, Any]:
    """Record the owner's approval, but only against an existing zone backup."""
    row = get_change(conn, request_id)
    if row is None:
        raise DnsGateError(f"no DNS change request with id {request_id!r}")
    if row["status"] in ("applied", "cancelled"):
        raise DnsGateError(f"change is already {row['status']!r} and cannot be approved")
    stamp = at or utc_now()
    if approved_by != "owner":
        raise DnsGateError("only the owner can approve a DNS change")
    reference = str(approval_ref or "").strip()
    if not reference:
        raise DnsGateError("a DNS approval needs a non-empty approval_ref")
    if backup_id:
        backup = _row(conn, "SELECT * FROM dns_zone_backups WHERE backup_id = ?", (backup_id,))
        if backup is None:
            raise DnsGateError(f"no zone backup with id {backup_id!r}")
        if backup["zone"] != row["zone"]:
            raise DnsGateError("the backup was taken for a different zone")
    else:
        backup = latest_backup(conn, str(row["zone"]))
    if backup is None:
        conn.execute(
            "UPDATE dns_change_requests SET status = 'blocked_no_backup', updated_at = ?"
            " WHERE request_id = ?",
            (stamp, request_id),
        )
        conn.commit()
        raise DnsGateError(
            f"blocked: no DNS zone backup exists for {row['zone']}; take the backup first"
        )
    conn.execute(
        """
        UPDATE dns_change_requests
           SET status = 'approved', backup_id = ?, approval_ref = ?,
               approved_by = ?, approved_at = ?, updated_at = ?
         WHERE request_id = ?
        """,
        (backup["backup_id"], reference, approved_by, stamp, stamp, request_id),
    )
    audit.record(
        conn,
        "dns.change.approved",
        actor=approved_by,
        entity_type="dns_change_request",
        entity_id=request_id,
        detail={
            "zone": row["zone"],
            "approval_ref": reference,
            "backup_id": backup["backup_id"],
        },
        created_at=stamp,
    )
    conn.commit()
    return get_change(conn, request_id) or {}


def record_applied(
    conn: sqlite3.Connection,
    request_id: str,
    *,
    detail: str = "",
    actor: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    """Record that an approved change was applied outside this system. Refuses unapproved rows."""
    row = get_change(conn, request_id)
    if row is None:
        raise DnsGateError(f"no DNS change request with id {request_id!r}")
    if row["status"] != "approved":
        raise DnsGateError(
            f"change is {row['status']!r}: only an approved change with a recorded backup"
            " can be marked applied"
        )
    stamp = at or utc_now()
    conn.execute(
        """
        UPDATE dns_change_requests
           SET status = 'applied', applied_at = ?, apply_detail = ?, updated_at = ?
         WHERE request_id = ?
        """,
        (stamp, str(detail or ""), stamp, request_id),
    )
    audit.record(
        conn,
        "dns.change.applied",
        actor=actor,
        entity_type="dns_change_request",
        entity_id=request_id,
        detail={"zone": row["zone"], "approval_ref": row["approval_ref"], "note": str(detail or "")},
        created_at=stamp,
    )
    conn.commit()
    return get_change(conn, request_id) or {}


def cancel_change(
    conn: sqlite3.Connection, request_id: str, *, actor: str = "owner", reason: str = "", at: str = ""
) -> dict[str, Any]:
    row = get_change(conn, request_id)
    if row is None:
        raise DnsGateError(f"no DNS change request with id {request_id!r}")
    if row["status"] == "applied":
        raise DnsGateError("an applied change cannot be cancelled")
    stamp = at or utc_now()
    conn.execute(
        "UPDATE dns_change_requests SET status = 'cancelled', updated_at = ? WHERE request_id = ?",
        (stamp, request_id),
    )
    audit.record(
        conn,
        "dns.change.cancelled",
        actor=actor,
        entity_type="dns_change_request",
        entity_id=request_id,
        detail={"reason": str(reason or "")},
        created_at=stamp,
    )
    conn.commit()
    return get_change(conn, request_id) or {}


def assess_request(conn: sqlite3.Connection, request_id: str) -> dict[str, Any]:
    """What still blocks this request, in plain words."""
    row = get_change(conn, request_id)
    if row is None:
        raise DnsGateError(f"no DNS change request with id {request_id!r}")
    backup = latest_backup(conn, str(row["zone"]))
    blockers: list[str] = []
    if backup is None:
        blockers.append(f"no DNS zone backup exists for {row['zone']}")
    if not str(row["approval_ref"] or "").strip() or row["approved_by"] != "owner":
        blockers.append("no owner approval reference recorded")
    return {
        "request_id": request_id,
        "zone": row["zone"],
        "record_type": row["record_type"],
        "status": row["status"],
        "ready_to_apply": row["status"] == "approved",
        "blockers": blockers if row["status"] not in ("applied", "cancelled") else [],
        "latest_backup_id": backup["backup_id"] if backup else "",
        "mail_record": row["record_type"] in MAIL_RECORD_TYPES,
    }
