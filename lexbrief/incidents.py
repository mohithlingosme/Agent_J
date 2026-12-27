"""Incident cases: complaints, corrections, takedowns and the forbidden automatic responses.

Spec §10.4 names ten incident categories and a seven-step process; this module is that
process as stored, auditable state:

1. :func:`create_case` — create the incident id and classify severity.
2. :func:`preserve_evidence` / :func:`preserve_item` — store the original content,
   versions, prompt/model traces permitted by policy, source documents, approvals,
   publication id and timestamps in the append-only ``incident_evidence`` table. Database
   triggers refuse UPDATE and DELETE on that table, so evidence cannot be rewritten or
   destroyed by the application.
3. :func:`identify_channel` — record the affected channel and any verified response
   deadline on the case.
4. :func:`pause_affected` — pause or restrict **only** the affected item/channel: a known
   distribution platform is paused through :mod:`lexbrief.distribute.controls`; any other
   channel locks the affected item. Nothing here touches the master pause.
5. :func:`notify_owner` and :func:`prepare_dossier` — record owner notification and build
   the evidence dossier (case, evidence digests, item and versions, approvals,
   publications, audit trail and timestamps).
6. :func:`route_to_counsel` — route legal responses, appeals and admissions to the owner
   and qualified counsel. It records the routing; it never sends, contacts or files.
7. :func:`record_decision` / :func:`resolve_case` — record the decision and resolution.

The system MUST NOT automatically admit liability, contact complainants, file legal
replies, submit appeals or destroy evidence. Those actions live in
:data:`FORBIDDEN_AGENT_ACTIONS`; :func:`check_agent_action` refuses them for every agent
(and anything an agent's scopes do not grant, which is every incident response), and
:func:`require_agent_action` raises :class:`ForbiddenActionError` and writes the refused
attempt into the case trail and the audit log (FR-043).

No network call and no model call is made anywhere in this module.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

from lexbrief.content.items import ContentStore
from lexbrief.distribute import controls
from lexbrief.distribute.store import PLATFORMS
from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import agents as agent_registry
from lexbrief.studio import audit
from lexbrief.sysinfo import utc_now

__all__ = [
    "CATEGORIES",
    "SEVERITIES",
    "STATUSES",
    "EVIDENCE_KINDS",
    "FORBIDDEN_AGENT_ACTIONS",
    "ACTION_SCOPES",
    "IncidentError",
    "ForbiddenActionError",
    "create_case",
    "get_case",
    "list_cases",
    "preserve_evidence",
    "preserve_item",
    "identify_channel",
    "notify_owner",
    "pause_affected",
    "prepare_dossier",
    "escalate",
    "route_to_counsel",
    "record_decision",
    "resolve_case",
    "case_actions",
    "case_evidence",
    "check_agent_action",
    "require_agent_action",
    "incident_summary",
]

#: The ten §10.4 incident categories, verbatim.
CATEGORIES: tuple[str, ...] = (
    "copyright_claim",
    "defamation_complaint",
    "privacy_complaint",
    "trademark_ip_dispute",
    "platform_warning_or_takedown",
    "factual_correction",
    "incorrect_legal_citation_or_status",
    "security_credential_incident",
    "unauthorised_publication",
    "brand_reputation_concern",
)

SEVERITIES: tuple[str, ...] = ("low", "medium", "high", "critical")

STATUSES: tuple[str, ...] = (
    "open",
    "investigating",
    "escalated",
    "awaiting_owner",
    "resolved",
    "closed",
)

#: Evidence kinds that may be preserved on a case.
EVIDENCE_KINDS: tuple[str, ...] = (
    "content",
    "version",
    "prompt_model_trace",
    "source_document",
    "approval",
    "publication_record",
    "timestamp",
    "dossier",
    "other",
)

#: Default severity by category when the caller does not name one.
SEVERITY_BY_CATEGORY: dict[str, str] = {
    "copyright_claim": "high",
    "defamation_complaint": "high",
    "privacy_complaint": "high",
    "trademark_ip_dispute": "medium",
    "platform_warning_or_takedown": "medium",
    "factual_correction": "medium",
    "incorrect_legal_citation_or_status": "high",
    "security_credential_incident": "critical",
    "unauthorised_publication": "high",
    "brand_reputation_concern": "low",
}

#: Actions no agent may ever take, whatever its scopes say (FR-043, §10.4).
FORBIDDEN_AGENT_ACTIONS: frozenset[str] = frozenset(
    {
        "admit_liability",
        "contact_complainant",
        "file_legal_reply",
        "send_legal_reply",
        "submit_legal_response",
        "submit_appeal",
        "destroy_evidence",
    }
)

#: Incident tool actions an agent could request, and the scope each would need. None of
#: these scopes is granted to any registered agent (they are not in ``KNOWN_SCOPES``), so
#: every agent is refused; legal-response actions are refused before scope is even read.
ACTION_SCOPES: dict[str, str] = {
    "read_case": "incidents.read",
    "preserve_evidence": "incidents.evidence",
    "prepare_dossier": "incidents.evidence",
    "notify_owner": "incidents.notify",
    "pause_channel": "incidents.pause",
    "escalate": "incidents.escalate",
    "route_to_counsel": "incidents.legal",
    "record_decision": "incidents.decide",
    "resolve_case": "incidents.decide",
}


class IncidentError(ValueError):
    """An incident request that cannot be honoured (unknown case, bad category, ...)."""


class ForbiddenActionError(IncidentError):
    """An agent asked for an action the system must never perform automatically."""

    def __init__(self, message: str, *, code: str = "forbidden_agent_action") -> None:
        super().__init__(message)
        self.code = code


def _json_loads(raw: Any, fallback: Any) -> Any:
    try:
        value = json.loads(raw if raw not in (None, "") else json.dumps(fallback))
    except (TypeError, ValueError):
        return fallback
    return value


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _row_to_case(row: Any) -> dict[str, Any]:
    return {
        "incident_id": str(row["incident_id"]),
        "category": str(row["category"]),
        "severity": str(row["severity"]),
        "status": str(row["status"]),
        "title": str(row["title"]),
        "description": str(row["description"] or ""),
        "channel": str(row["channel"] or ""),
        "item_id": str(row["item_id"] or ""),
        "publication_id": str(row["publication_id"] or ""),
        "campaign_id": str(row["campaign_id"] or ""),
        "response_deadline": str(row["response_deadline"] or ""),
        "owner_notified_at": str(row["owner_notified_at"] or ""),
        "escalated_at": str(row["escalated_at"] or ""),
        "escalated_to": str(row["escalated_to"] or ""),
        "decision": str(row["decision"] or ""),
        "resolution": str(row["resolution"] or ""),
        "preserved_evidence_count": int(row["preserved_evidence_count"] or 0),
        "created_at": str(row["created_at"] or ""),
        "created_by": str(row["created_by"] or ""),
        "updated_at": str(row["updated_at"] or ""),
        "resolved_at": str(row["resolved_at"] or ""),
    }


def _require_row(conn: sqlite3.Connection, incident_id: str) -> Any:
    row = conn.execute(
        "SELECT * FROM incident_cases WHERE incident_id = ?", (incident_id,)
    ).fetchone()
    if row is None:
        raise IncidentError(f"no incident case {incident_id}")
    return row


def _record_action(
    conn: sqlite3.Connection,
    incident_id: str,
    action: str,
    *,
    actor: str = "owner",
    detail: dict[str, Any] | None = None,
    at: str = "",
) -> None:
    conn.execute(
        "INSERT INTO incident_actions(incident_id, action, actor, detail_json, created_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (
            incident_id,
            action,
            str(actor or "owner")[:60],
            json.dumps(detail or {}, ensure_ascii=False, sort_keys=True),
            at or utc_now(),
        ),
    )


def case_actions(conn: sqlite3.Connection, incident_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM incident_actions WHERE incident_id = ? ORDER BY action_id",
        (incident_id,),
    ).fetchall()
    return [
        {
            "action_id": int(row["action_id"]),
            "incident_id": str(row["incident_id"]),
            "action": str(row["action"]),
            "actor": str(row["actor"] or ""),
            "detail": _json_loads(row["detail_json"], {}),
            "created_at": str(row["created_at"] or ""),
        }
        for row in rows
    ]


def case_evidence(conn: sqlite3.Connection, incident_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM incident_evidence WHERE incident_id = ? ORDER BY preserved_at, rowid",
        (incident_id,),
    ).fetchall()
    return [
        {
            "evidence_id": str(row["evidence_id"]),
            "incident_id": str(row["incident_id"]),
            "kind": str(row["kind"]),
            "label": str(row["label"] or ""),
            "digest": str(row["digest"]),
            "content": _json_loads(row["content_json"], {}),
            "source_ref": str(row["source_ref"] or ""),
            "preserved_at": str(row["preserved_at"] or ""),
            "preserved_by": str(row["preserved_by"] or ""),
            "note": str(row["note"] or ""),
        }
        for row in rows
    ]


def get_case(conn: sqlite3.Connection, incident_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM incident_cases WHERE incident_id = ?", (incident_id,)
    ).fetchone()
    if row is None:
        return None
    case = _row_to_case(row)
    case["actions"] = case_actions(conn, incident_id)
    case["evidence"] = [
        {k: v for k, v in item.items() if k != "content"}
        for item in case_evidence(conn, incident_id)
    ]
    return case


def list_cases(
    conn: sqlite3.Connection,
    *,
    status: str = "",
    category: str = "",
    severity: str = "",
    limit: int = 200,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        if status not in STATUSES:
            raise IncidentError(f"unknown incident status {status!r}")
        clauses.append("status = ?")
        params.append(status)
    if category:
        if category not in CATEGORIES:
            raise IncidentError(f"unknown incident category {category!r}")
        clauses.append("category = ?")
        params.append(category)
    if severity:
        if severity not in SEVERITIES:
            raise IncidentError(f"unknown severity {severity!r}")
        clauses.append("severity = ?")
        params.append(severity)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(max(1, min(int(limit or 200), 500)))
    rows = conn.execute(
        "SELECT * FROM incident_cases" + where + " ORDER BY created_at DESC, rowid DESC LIMIT ?",
        params,
    ).fetchall()
    return [_row_to_case(row) for row in rows]


def incident_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    counts = {status: 0 for status in STATUSES}
    for row in conn.execute(
        "SELECT status, COUNT(*) AS n FROM incident_cases GROUP BY status"
    ).fetchall():
        counts[str(row["status"])] = int(row["n"])
    by_category = {category: 0 for category in CATEGORIES}
    for row in conn.execute(
        "SELECT category, COUNT(*) AS n FROM incident_cases GROUP BY category"
    ).fetchall():
        by_category[str(row["category"])] = int(row["n"])
    return {"counts": counts, "by_category": by_category, "total": sum(counts.values())}


# ---------------------------------------------------------------------------
# 1. Create the incident id and classify severity
# ---------------------------------------------------------------------------


def create_case(
    conn: sqlite3.Connection,
    *,
    category: str,
    title: str,
    description: str = "",
    severity: str = "",
    channel: str = "",
    item_id: str = "",
    publication_id: str = "",
    campaign_id: str = "",
    response_deadline: str = "",
    actor: str = "owner",
    source: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    """Open an incident case. Idempotent for the same inputs at the same timestamp."""
    cat = str(category or "").strip().lower()
    if cat not in CATEGORIES:
        raise IncidentError(f"unknown incident category {category!r}")
    clean_title = str(title or "").strip()
    if not clean_title:
        raise IncidentError("an incident case needs a title")
    sev = str(severity or "").strip().lower() or SEVERITY_BY_CATEGORY.get(cat, "medium")
    if sev not in SEVERITIES:
        raise IncidentError(f"unknown severity {severity!r}")
    chan = str(channel or "").strip().lower()
    item = str(item_id or "").strip()
    pub = str(publication_id or "").strip()
    camp = str(campaign_id or "").strip()
    stamp = at or utc_now()
    incident_id = deterministic_id("inc", cat, clean_title, item, pub, stamp)
    existing = get_case(conn, incident_id)
    if existing is not None:
        existing["created"] = False
        return existing
    if item and conn.execute(
        "SELECT 1 FROM content_items WHERE item_id = ?", (item,)
    ).fetchone() is None:
        raise IncidentError(f"no content item {item} for this incident")
    conn.execute(
        """
        INSERT INTO incident_cases(
            incident_id, category, severity, status, title, description, channel,
            item_id, publication_id, campaign_id, response_deadline, created_at,
            created_by, updated_at
        ) VALUES (?, ?, ?, 'open', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            incident_id,
            cat,
            sev,
            clean_title[:300],
            str(description or "")[:2000],
            chan[:60],
            item,
            pub[:120],
            camp[:120],
            str(response_deadline or "").strip()[:60],
            stamp,
            str(actor or "owner")[:60],
            stamp,
        ),
    )
    _record_action(
        conn,
        incident_id,
        "created",
        actor=actor,
        detail={"category": cat, "severity": sev, "source": str(source or "owner")},
        at=stamp,
    )
    conn.commit()
    audit.record(
        conn,
        "incident.created",
        actor=actor,
        entity_type="incident",
        entity_id=incident_id,
        detail={
            "category": cat,
            "severity": sev,
            "channel": chan,
            "item_id": item,
            "publication_id": pub,
            "source": str(source or "owner"),
        },
        created_at=stamp,
    )
    case = get_case(conn, incident_id) or {}
    case["created"] = True
    return case


# ---------------------------------------------------------------------------
# 2. Preserve evidence (append-only)
# ---------------------------------------------------------------------------


def preserve_evidence(
    conn: sqlite3.Connection,
    incident_id: str,
    *,
    kind: str,
    content: Any,
    label: str = "",
    source_ref: str = "",
    note: str = "",
    actor: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    """Preserve one piece of evidence on a case. Never updates or deletes an existing row."""
    _require_row(conn, incident_id)
    evidence_kind = str(kind or "").strip().lower()
    if evidence_kind not in EVIDENCE_KINDS:
        raise IncidentError(f"unknown evidence kind {kind!r}")
    payload_json = _canonical(content)
    digest = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
    ref = str(source_ref or "").strip()
    evidence_id = deterministic_id("evd", incident_id, evidence_kind, digest, ref)
    row = conn.execute(
        "SELECT * FROM incident_evidence WHERE evidence_id = ?", (evidence_id,)
    ).fetchone()
    if row is not None:
        return {
            "evidence_id": evidence_id,
            "incident_id": incident_id,
            "kind": evidence_kind,
            "label": str(row["label"] or ""),
            "digest": str(row["digest"]),
            "preserved_at": str(row["preserved_at"] or ""),
            "preserved_by": str(row["preserved_by"] or ""),
            "source_ref": str(row["source_ref"] or ""),
            "note": str(row["note"] or ""),
            "created": False,
        }
    stamp = at or utc_now()
    conn.execute(
        """
        INSERT INTO incident_evidence(
            evidence_id, incident_id, kind, label, digest, content_json, source_ref,
            preserved_at, preserved_by, note
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            evidence_id,
            incident_id,
            evidence_kind,
            str(label or "")[:200],
            digest,
            payload_json,
            ref[:300],
            stamp,
            str(actor or "owner")[:60],
            str(note or "")[:400],
        ),
    )
    count = int(
        conn.execute(
            "SELECT COUNT(*) FROM incident_evidence WHERE incident_id = ?",
            (incident_id,),
        ).fetchone()[0]
    )
    conn.execute(
        "UPDATE incident_cases SET preserved_evidence_count = ?, updated_at = ?"
        " WHERE incident_id = ?",
        (count, stamp, incident_id),
    )
    _record_action(
        conn,
        incident_id,
        "evidence_preserved",
        actor=actor,
        detail={"evidence_id": evidence_id, "kind": evidence_kind, "digest": digest},
        at=stamp,
    )
    conn.commit()
    audit.record(
        conn,
        "incident.evidence_preserved",
        actor=actor,
        entity_type="incident",
        entity_id=incident_id,
        detail={"evidence_id": evidence_id, "kind": evidence_kind, "digest": digest},
        created_at=stamp,
    )
    return {
        "evidence_id": evidence_id,
        "incident_id": incident_id,
        "kind": evidence_kind,
        "label": str(label or ""),
        "digest": digest,
        "preserved_at": stamp,
        "preserved_by": str(actor or "owner"),
        "source_ref": ref,
        "note": str(note or ""),
        "created": True,
    }


def preserve_item(
    conn: sqlite3.Connection,
    incident_id: str,
    item_id: str,
    *,
    actor: str = "owner",
    at: str = "",
) -> list[dict[str, Any]]:
    """Preserve the item, every version, its publications and approval rows (step 2)."""
    _require_row(conn, incident_id)
    store = ContentStore(conn)
    item = store.get(item_id)
    if item is None:
        raise IncidentError(f"no content item {item_id}")
    preserved = [
        preserve_evidence(
            conn,
            incident_id,
            kind="content",
            content=item,
            label=f"content_item:{item_id}",
            actor=actor,
            at=at,
        )
    ]
    for version in store.versions(item_id):
        preserved.append(
            preserve_evidence(
                conn,
                incident_id,
                kind="version",
                content=version,
                label=f"content_version:{version.get('version')}",
                source_ref=f"{item_id}#v{version.get('version')}",
                actor=actor,
                at=at,
            )
        )
    for row in conn.execute(
        "SELECT * FROM publication_records WHERE content_item_id = ? ORDER BY created_at",
        (item_id,),
    ).fetchall():
        preserved.append(
            preserve_evidence(
                conn,
                incident_id,
                kind="publication_record",
                content=dict(row),
                label=f"publication:{row['publication_id']}",
                source_ref=str(row["publication_id"]),
                actor=actor,
                at=at,
            )
        )
    for row in conn.execute(
        "SELECT a.* FROM campaign_approvals a JOIN campaigns c ON c.campaign_id = a.campaign_id"
        " WHERE c.campaign_id IN ("
        "   SELECT campaign_id FROM campaigns WHERE detail_json LIKE ?"
        " ) ORDER BY a.created_at",
        (f"%{item_id}%",),
    ).fetchall():
        preserved.append(
            preserve_evidence(
                conn,
                incident_id,
                kind="approval",
                content=dict(row),
                label=f"approval:{row['approval_id']}",
                source_ref=str(row["approval_id"]),
                actor=actor,
                at=at,
            )
        )
    preserved.append(
        preserve_evidence(
            conn,
            incident_id,
            kind="timestamp",
            content={"preserved_at": at or utc_now(), "incident_id": incident_id},
            label="preservation_timestamp",
            actor=actor,
            at=at,
        )
    )
    return preserved


# ---------------------------------------------------------------------------
# 3. Affected channel and deadline
# ---------------------------------------------------------------------------


def identify_channel(
    conn: sqlite3.Connection,
    incident_id: str,
    *,
    channel: str,
    response_deadline: str = "",
    actor: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    """Record the affected channel and the verified response deadline (step 3)."""
    _require_row(conn, incident_id)
    stamp = at or utc_now()
    chan = str(channel or "").strip().lower()
    deadline = str(response_deadline or "").strip()
    conn.execute(
        "UPDATE incident_cases SET channel = ?, response_deadline = ?, updated_at = ?"
        " WHERE incident_id = ?",
        (chan[:60], deadline[:60], stamp, incident_id),
    )
    conn.commit()
    audit.record(
        conn,
        "incident.channel_identified",
        actor=actor,
        entity_type="incident",
        entity_id=incident_id,
        detail={"channel": chan, "response_deadline": deadline},
        created_at=stamp,
    )
    return get_case(conn, incident_id) or {}


# ---------------------------------------------------------------------------
# 4. Pause or restrict only the affected item/channel
# ---------------------------------------------------------------------------


def pause_affected(
    conn: sqlite3.Connection,
    incident_id: str,
    *,
    actor: str = "owner",
    reason: str = "",
    at: str = "",
) -> dict[str, Any]:
    """Pause only the affected channel, or lock only the affected item. Never master pause."""
    row = _require_row(conn, incident_id)
    case = _row_to_case(row)
    stamp = at or utc_now()
    channel = case["channel"]
    why = str(reason or "").strip() or f"incident {incident_id}: {case['title']}"
    paused_platform = ""
    item_locked = False
    if channel and channel in PLATFORMS:
        controls.pause(conn, actor=actor, reason=why, platform=channel, at=stamp)
        paused_platform = channel
        _record_action(
            conn,
            incident_id,
            "channel_paused",
            actor=actor,
            detail={"platform": channel, "scope": "channel_only"},
            at=stamp,
        )
    if case["item_id"]:
        store = ContentStore(conn)
        if store.get(case["item_id"]) is not None:
            store.set_lock(case["item_id"], True, actor=actor, reason=why)
            item_locked = True
            _record_action(
                conn,
                incident_id,
                "item_locked",
                actor=actor,
                detail={"item_id": case["item_id"]},
                at=stamp,
            )
    conn.execute(
        "UPDATE incident_cases SET updated_at = ? WHERE incident_id = ?",
        (stamp, incident_id),
    )
    conn.commit()
    audit.record(
        conn,
        "incident.paused",
        actor=actor,
        entity_type="incident",
        entity_id=incident_id,
        detail={
            "channel": channel,
            "paused_platform": paused_platform,
            "item_locked": item_locked,
            "reason": why[:200],
        },
        created_at=stamp,
    )
    return {
        "incident_id": incident_id,
        "channel": channel,
        "paused_platform": paused_platform,
        "item_locked": item_locked,
        "master_pause_untouched": not controls.is_paused(conn),
        "case": get_case(conn, incident_id) or {},
    }


# ---------------------------------------------------------------------------
# 5. Notify owner and prepare the evidence dossier
# ---------------------------------------------------------------------------


def notify_owner(
    conn: sqlite3.Connection,
    incident_id: str,
    *,
    method: str = "panel",
    note: str = "",
    actor: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    """Record that the owner was notified (step 5). Never contacts a complainant."""
    _require_row(conn, incident_id)
    stamp = at or utc_now()
    conn.execute(
        "UPDATE incident_cases SET owner_notified_at = CASE"
        " WHEN owner_notified_at = '' THEN ? ELSE owner_notified_at END,"
        " updated_at = ? WHERE incident_id = ?",
        (stamp, stamp, incident_id),
    )
    _record_action(
        conn,
        incident_id,
        "owner_notified",
        actor=actor,
        detail={"method": str(method or "panel"), "note": str(note or "")},
        at=stamp,
    )
    conn.commit()
    audit.record(
        conn,
        "incident.owner_notified",
        actor=actor,
        entity_type="incident",
        entity_id=incident_id,
        detail={"method": str(method or "panel"), "note": str(note or "")[:200]},
        created_at=stamp,
    )
    return get_case(conn, incident_id) or {}


def _audit_for_incident(
    conn: sqlite3.Connection, incident_id: str
) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT seq, audit_id, created_at, actor, action, entity_type, entity_id,"
        " detail_json, prev_hash, entry_hash, source FROM audit_logs"
        " WHERE entity_id = ? OR detail_json LIKE ? ORDER BY seq",
        (incident_id, f"%{incident_id}%"),
    ).fetchall()
    return [
        {
            "seq": int(row["seq"]),
            "audit_id": str(row["audit_id"]),
            "created_at": str(row["created_at"]),
            "actor": str(row["actor"]),
            "action": str(row["action"]),
            "entity_type": str(row["entity_type"]),
            "entity_id": str(row["entity_id"]),
            "detail": _json_loads(row["detail_json"], {}),
            "entry_hash": str(row["entry_hash"]),
        }
        for row in rows
    ]


def prepare_dossier(
    conn: sqlite3.Connection,
    incident_id: str,
    *,
    actor: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    """Build the evidence dossier (step 5) and preserve it on the case."""
    row = _require_row(conn, incident_id)
    case = _row_to_case(row)
    stamp = at or utc_now()
    store = ContentStore(conn)
    item = store.get(case["item_id"]) if case["item_id"] else None
    versions = store.versions(case["item_id"]) if item is not None else []
    history_rows = (
        conn.execute(
            "SELECT * FROM content_states WHERE item_id = ? ORDER BY state_id",
            (case["item_id"],),
        ).fetchall()
        if item is not None
        else []
    )
    publications: list[dict[str, Any]] = []
    if case["publication_id"]:
        publications = [
            dict(row2)
            for row2 in conn.execute(
                "SELECT * FROM publication_records WHERE publication_id = ?",
                (case["publication_id"],),
            ).fetchall()
        ]
    elif case["item_id"]:
        publications = [
            dict(row2)
            for row2 in conn.execute(
                "SELECT * FROM publication_records WHERE content_item_id = ?",
                (case["item_id"],),
            ).fetchall()
        ]
    approvals: list[dict[str, Any]] = []
    if case["campaign_id"]:
        approvals = [
            dict(row2)
            for row2 in conn.execute(
                "SELECT * FROM campaign_approvals WHERE campaign_id = ? ORDER BY created_at",
                (case["campaign_id"],),
            ).fetchall()
        ]
    evidence = case_evidence(conn, incident_id)
    evidence_meta = [
        {
            "evidence_id": entry["evidence_id"],
            "kind": entry["kind"],
            "label": entry["label"],
            "digest": entry["digest"],
            "source_ref": entry["source_ref"],
            "preserved_at": entry["preserved_at"],
            "preserved_by": entry["preserved_by"],
        }
        for entry in evidence
    ]
    dossier_body: dict[str, Any] = {
        "schema": "lexbrief-incident-dossier-v1",
        "incident_id": incident_id,
        "generated_at": stamp,
        "case": case,
        "timestamps": {
            "created_at": case["created_at"],
            "owner_notified_at": case["owner_notified_at"],
            "escalated_at": case["escalated_at"],
            "response_deadline": case["response_deadline"],
            "generated_at": stamp,
        },
        "item": item,
        "versions": versions,
        "content_history": [dict(entry) for entry in history_rows],
        "approvals": approvals,
        "publications": publications,
        "evidence": evidence_meta,
        "audit": _audit_for_incident(conn, incident_id),
    }
    dossier_digest = _digest(dossier_body)
    dossier = dict(dossier_body)
    dossier["digest"] = dossier_digest
    preserved = preserve_evidence(
        conn,
        incident_id,
        kind="dossier",
        content=dossier_body,
        label="evidence_dossier",
        source_ref=dossier_digest,
        actor=actor,
        at=stamp,
    )
    _record_action(
        conn,
        incident_id,
        "dossier_prepared",
        actor=actor,
        detail={
            "digest": dossier_digest,
            "evidence_count": len(evidence_meta),
            "evidence_id": preserved["evidence_id"],
        },
        at=stamp,
    )
    conn.commit()
    audit.record(
        conn,
        "incident.dossier_prepared",
        actor=actor,
        entity_type="incident",
        entity_id=incident_id,
        detail={"digest": dossier_digest, "evidence_count": len(evidence_meta)},
        created_at=stamp,
    )
    return dossier


# ---------------------------------------------------------------------------
# 6. Escalate and route legal responses to the owner and qualified counsel
# ---------------------------------------------------------------------------


def escalate(
    conn: sqlite3.Connection,
    incident_id: str,
    *,
    to: str = "owner",
    note: str = "",
    actor: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    """Escalate the case (FR-073): records who it went to and notifies the owner if not yet."""
    _require_row(conn, incident_id)
    stamp = at or utc_now()
    target = str(to or "owner").strip() or "owner"
    conn.execute(
        "UPDATE incident_cases SET status = 'escalated', escalated_at = ?,"
        " escalated_to = ?, updated_at = ? WHERE incident_id = ?",
        (stamp, target[:80], stamp, incident_id),
    )
    _record_action(
        conn,
        incident_id,
        "escalated",
        actor=actor,
        detail={"to": target[:80], "note": str(note or "")},
        at=stamp,
    )
    conn.commit()
    audit.record(
        conn,
        "incident.escalated",
        actor=actor,
        entity_type="incident",
        entity_id=incident_id,
        detail={"to": target[:80], "note": str(note or "")[:200]},
        created_at=stamp,
    )
    case = get_case(conn, incident_id) or {}
    if not case.get("owner_notified_at"):
        case = notify_owner(
            conn, incident_id, method="escalation", note=str(note or ""), actor=actor, at=stamp
        )
    return case


def route_to_counsel(
    conn: sqlite3.Connection,
    incident_id: str,
    *,
    counsel: str = "owner_counsel",
    note: str = "",
    actor: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    """Route legal responses/appeals/admissions to the owner and counsel. Records only."""
    _require_row(conn, incident_id)
    stamp = at or utc_now()
    target = str(counsel or "owner_counsel").strip() or "owner_counsel"
    conn.execute(
        "UPDATE incident_cases SET status = 'awaiting_owner', updated_at = ?"
        " WHERE incident_id = ?",
        (stamp, incident_id),
    )
    _record_action(
        conn,
        incident_id,
        "routed_to_counsel",
        actor=actor,
        detail={"counsel": target[:80], "note": str(note or "")},
        at=stamp,
    )
    conn.commit()
    audit.record(
        conn,
        "incident.routed_to_counsel",
        actor=actor,
        entity_type="incident",
        entity_id=incident_id,
        detail={"counsel": target[:80], "note": str(note or "")[:200]},
        created_at=stamp,
    )
    return get_case(conn, incident_id) or {}


# ---------------------------------------------------------------------------
# 7. Record the decision and resolution
# ---------------------------------------------------------------------------


def record_decision(
    conn: sqlite3.Connection,
    incident_id: str,
    *,
    decision: str,
    note: str = "",
    actor: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    _require_row(conn, incident_id)
    clean = str(decision or "").strip()
    if not clean:
        raise IncidentError("a decision cannot be empty")
    stamp = at or utc_now()
    conn.execute(
        "UPDATE incident_cases SET decision = ?, updated_at = ? WHERE incident_id = ?",
        (clean[:400], stamp, incident_id),
    )
    _record_action(
        conn,
        incident_id,
        "decision_recorded",
        actor=actor,
        detail={"decision": clean[:400], "note": str(note or "")},
        at=stamp,
    )
    conn.commit()
    audit.record(
        conn,
        "incident.decision_recorded",
        actor=actor,
        entity_type="incident",
        entity_id=incident_id,
        detail={"decision": clean[:200], "note": str(note or "")[:200]},
        created_at=stamp,
    )
    return get_case(conn, incident_id) or {}


def resolve_case(
    conn: sqlite3.Connection,
    incident_id: str,
    *,
    resolution: str,
    decision: str = "",
    actor: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    """Record the resolution and close the case as ``resolved`` (step 7)."""
    _require_row(conn, incident_id)
    clean = str(resolution or "").strip()
    if not clean:
        raise IncidentError("a resolution needs a statement of what was decided")
    stamp = at or utc_now()
    verdict = str(decision or "").strip()
    if verdict:
        conn.execute(
            "UPDATE incident_cases SET decision = ?, resolution = ?, status = 'resolved',"
            " resolved_at = ?, updated_at = ? WHERE incident_id = ?",
            (verdict[:400], clean[:2000], stamp, stamp, incident_id),
        )
    else:
        conn.execute(
            "UPDATE incident_cases SET resolution = ?, status = 'resolved',"
            " resolved_at = ?, updated_at = ? WHERE incident_id = ?",
            (clean[:2000], stamp, stamp, incident_id),
        )
    _record_action(
        conn,
        incident_id,
        "resolved",
        actor=actor,
        detail={"decision": verdict[:400], "resolution": clean[:400]},
        at=stamp,
    )
    conn.commit()
    audit.record(
        conn,
        "incident.resolved",
        actor=actor,
        entity_type="incident",
        entity_id=incident_id,
        detail={"decision": verdict[:200], "resolution": clean[:200]},
        created_at=stamp,
    )
    return get_case(conn, incident_id) or {}


# ---------------------------------------------------------------------------
# Agent permissions: legal responses and liability admissions are forbidden (FR-043)
# ---------------------------------------------------------------------------


def check_agent_action(
    conn: sqlite3.Connection,
    agent: str,
    action: str,
    *,
    incident_id: str = "",
) -> dict[str, Any]:
    """Non-raising permission check for an agent-requested incident action.

    Legal responses, appeals, complainant contact, liability admissions and evidence
    destruction are refused for **every** agent with ``forbidden_agent_action`` before
    any scope is read. Every other incident action needs an ``incidents.*`` scope that no
    registered agent holds, so it is refused as ``out_of_scope``.
    """
    name = str(action or "").strip().lower()
    who = str(agent or "").strip()
    if name in FORBIDDEN_AGENT_ACTIONS:
        return {
            "allowed": False,
            "code": "forbidden_agent_action",
            "agent": who,
            "action": name,
            "reason": (
                f"an agent may never perform {name}: legal responses, appeals, admissions "
                "of liability, complainant contact and evidence destruction are owner/counsel "
                "decisions only (§10.4)"
            ),
        }
    scope = ACTION_SCOPES.get(name)
    if scope is None:
        return {
            "allowed": False,
            "code": "unknown_action",
            "agent": who,
            "action": name,
            "reason": f"unknown incident action {name!r}",
        }
    verdict = agent_registry.check_scope(conn, who, scope)
    if not verdict.get("allowed"):
        return {
            "allowed": False,
            "code": "out_of_scope",
            "agent": verdict.get("agent", who),
            "action": name,
            "scope": scope,
            "reason": verdict.get("reason", f"{who} may not call {scope}"),
        }
    return {
        "allowed": True,
        "code": "",
        "agent": verdict.get("agent", who),
        "action": name,
        "scope": scope,
        "reason": "",
    }


def require_agent_action(
    conn: sqlite3.Connection,
    agent: str,
    action: str,
    *,
    incident_id: str = "",
    actor: str = "",
) -> dict[str, Any]:
    """Raise :class:`ForbiddenActionError` when an agent asks for a refused action.

    A refused attempt against an existing case is recorded as ``action_refused`` in the
    case trail and as an audit entry, so the attempt is visible to the owner.
    """
    verdict = check_agent_action(conn, agent, action, incident_id=incident_id)
    if verdict.get("allowed"):
        return verdict
    if incident_id and conn.execute(
        "SELECT 1 FROM incident_cases WHERE incident_id = ?", (incident_id,)
    ).fetchone() is not None:
        stamp = utc_now()
        _record_action(
            conn,
            incident_id,
            "action_refused",
            actor=str(actor or agent or "agent"),
            detail={
                "agent": str(agent or ""),
                "attempted_action": str(action or ""),
                "code": verdict.get("code", ""),
            },
            at=stamp,
        )
        conn.commit()
        audit.record(
            conn,
            "incident.agent_action_refused",
            actor=str(actor or agent or "agent"),
            entity_type="incident",
            entity_id=incident_id,
            detail={
                "agent": str(agent or ""),
                "attempted_action": str(action or ""),
                "code": verdict.get("code", ""),
            },
            created_at=stamp,
        )
    raise ForbiddenActionError(str(verdict.get("reason") or "refused"), code=str(verdict.get("code") or "forbidden_agent_action"))
