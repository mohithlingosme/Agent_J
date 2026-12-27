"""Campaign state machine (brief §7): explicit edges, audited transitions, no skips.

The machine is pure data plus two functions: :func:`can_transition` / :func:`next_states`
answer questions without touching a database, and :func:`transition_campaign` is the only
writer of ``campaigns.state``. Every edge is listed in :data:`TRANSITIONS`; anything not
listed is refused with :class:`TransitionError` (a ``ValueError``), so a caller can never
jump from DISCOVERED to PUBLISHED by accident.

Rules that are more than edges:

* **Exceptions need a reason.** ON_HOLD, REJECTED, NEEDS_CORRECTION, RETRY_PENDING,
  FAILED, CANCELLED and ARCHIVED require a non-empty ``reason`` which is stored on the
  row (``on_hold_reason`` for ON_HOLD) and in the audit entry.
* **Approval is a gate, not a label.** Entering APPROVED requires an active frozen
  approval row (written only by :mod:`lexbrief.studio.approval`). Entering SCHEDULED,
  PUBLISHING or PUBLISHED re-verifies that approval against current content; if the
  content changed since freezing, the transition is refused and re-approval is needed.
* **Leaving APPROVED invalidates the approval** unless the move is to SCHEDULED: an
  approved-but-sent-back campaign must be frozen and approved again.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import audit
from lexbrief.sysinfo import utc_now

__all__ = [
    "STATES",
    "ACTIVE_STATES",
    "EXCEPTION_STATES",
    "TERMINAL_STATES",
    "REASON_REQUIRED",
    "TRANSITIONS",
    "TransitionError",
    "can_transition",
    "next_states",
    "create_campaign",
    "get_campaign",
    "list_campaigns",
    "transition_campaign",
    "update_campaign_detail",
    "campaign_history",
    "CONTENT_LIFECYCLE_MAP",
    "ALLOWED_TARGETS",
]

ACTIVE_STATES: tuple[str, ...] = (
    "DISCOVERED",
    "SCORED",
    "RESEARCHING",
    "RESEARCH_VERIFIED",
    "EDITORIAL_READY",
    "DRAFTING",
    "CONTENT_GENERATED",
    "MEDIA_PRODUCTION",
    "QUALITY_CHECK",
    "CAMPAIGN_READY",
    "AWAITING_CAMPAIGN_APPROVAL",
    "APPROVED",
    "SCHEDULED",
    "PUBLISHING",
    "PUBLISHED",
    "ANALYTICS_COLLECTION",
    "COMPLETED",
)
EXCEPTION_STATES: tuple[str, ...] = (
    "ON_HOLD",
    "REJECTED",
    "NEEDS_CORRECTION",
    "RETRY_PENDING",
    "FAILED",
    "CANCELLED",
    "ARCHIVED",
)
STATES: tuple[str, ...] = ACTIVE_STATES + EXCEPTION_STATES
TERMINAL_STATES: tuple[str, ...] = ("COMPLETED", "ARCHIVED")

#: Targets that demand a written reason.
REASON_REQUIRED: frozenset[str] = frozenset(
    {"ON_HOLD", "REJECTED", "NEEDS_CORRECTION", "RETRY_PENDING", "FAILED", "CANCELLED", "ARCHIVED"}
)

_COMMON_FROM_HOLD = frozenset(ACTIVE_STATES) | {"REJECTED", "CANCELLED", "ARCHIVED"}

TRANSITIONS: dict[str, frozenset[str]] = {
    "DISCOVERED": frozenset({"SCORED", "ON_HOLD", "REJECTED", "CANCELLED", "ARCHIVED"}),
    "SCORED": frozenset({"RESEARCHING", "ON_HOLD", "REJECTED", "CANCELLED", "ARCHIVED"}),
    "RESEARCHING": frozenset(
        {"RESEARCH_VERIFIED", "ON_HOLD", "NEEDS_CORRECTION", "RETRY_PENDING", "FAILED", "REJECTED", "CANCELLED", "ARCHIVED"}
    ),
    "RESEARCH_VERIFIED": frozenset(
        {"EDITORIAL_READY", "ON_HOLD", "NEEDS_CORRECTION", "REJECTED", "CANCELLED", "ARCHIVED"}
    ),
    "EDITORIAL_READY": frozenset(
        {"DRAFTING", "ON_HOLD", "NEEDS_CORRECTION", "REJECTED", "CANCELLED", "ARCHIVED"}
    ),
    "DRAFTING": frozenset(
        {"CONTENT_GENERATED", "ON_HOLD", "NEEDS_CORRECTION", "RETRY_PENDING", "FAILED", "REJECTED", "CANCELLED", "ARCHIVED"}
    ),
    "CONTENT_GENERATED": frozenset(
        {"MEDIA_PRODUCTION", "QUALITY_CHECK", "ON_HOLD", "NEEDS_CORRECTION", "RETRY_PENDING", "FAILED", "REJECTED", "CANCELLED", "ARCHIVED"}
    ),
    "MEDIA_PRODUCTION": frozenset(
        {"QUALITY_CHECK", "ON_HOLD", "NEEDS_CORRECTION", "RETRY_PENDING", "FAILED", "CANCELLED", "ARCHIVED"}
    ),
    "QUALITY_CHECK": frozenset(
        {"CAMPAIGN_READY", "CONTENT_GENERATED", "NEEDS_CORRECTION", "ON_HOLD", "RETRY_PENDING", "FAILED", "CANCELLED", "ARCHIVED"}
    ),
    "CAMPAIGN_READY": frozenset(
        {"AWAITING_CAMPAIGN_APPROVAL", "NEEDS_CORRECTION", "ON_HOLD", "CANCELLED", "ARCHIVED"}
    ),
    "AWAITING_CAMPAIGN_APPROVAL": frozenset(
        {"APPROVED", "NEEDS_CORRECTION", "REJECTED", "ON_HOLD", "CANCELLED", "ARCHIVED"}
    ),
    "APPROVED": frozenset(
        {"SCHEDULED", "AWAITING_CAMPAIGN_APPROVAL", "NEEDS_CORRECTION", "ON_HOLD", "CANCELLED", "ARCHIVED"}
    ),
    "SCHEDULED": frozenset(
        {"PUBLISHING", "APPROVED", "ON_HOLD", "NEEDS_CORRECTION", "CANCELLED", "ARCHIVED"}
    ),
    "PUBLISHING": frozenset(
        {"PUBLISHED", "FAILED", "RETRY_PENDING", "NEEDS_CORRECTION", "ON_HOLD", "CANCELLED", "ARCHIVED"}
    ),
    "PUBLISHED": frozenset({"ANALYTICS_COLLECTION", "ARCHIVED"}),
    "ANALYTICS_COLLECTION": frozenset({"COMPLETED", "ON_HOLD", "FAILED", "ARCHIVED"}),
    "COMPLETED": frozenset({"ARCHIVED"}),
    "ON_HOLD": frozenset(_COMMON_FROM_HOLD),
    "REJECTED": frozenset({"ARCHIVED"}),
    "NEEDS_CORRECTION": frozenset(
        {
            "RESEARCHING",
            "EDITORIAL_READY",
            "DRAFTING",
            "CONTENT_GENERATED",
            "QUALITY_CHECK",
            "CAMPAIGN_READY",
            "AWAITING_CAMPAIGN_APPROVAL",
            "ON_HOLD",
            "REJECTED",
            "CANCELLED",
            "ARCHIVED",
        }
    ),
    "RETRY_PENDING": frozenset(ACTIVE_STATES) | {"FAILED", "CANCELLED", "ARCHIVED"},
    "FAILED": frozenset({"RETRY_PENDING", "ON_HOLD", "CANCELLED", "ARCHIVED"}),
    "CANCELLED": frozenset({"ARCHIVED"}),
    "ARCHIVED": frozenset(),
}

#: Targets that need a live, valid frozen approval before the move.
APPROVAL_GATED_TARGETS: frozenset[str] = frozenset({"SCHEDULED", "PUBLISHING", "PUBLISHED"})

#: Campaign state → item lifecycle state (lexbrief.content.lifecycle), for the mapping doc.
#: Empty string means the campaign is before content exists or in an exception state.
CONTENT_LIFECYCLE_MAP: dict[str, str] = {
    "DISCOVERED": "",
    "SCORED": "",
    "RESEARCHING": "",
    "RESEARCH_VERIFIED": "",
    "EDITORIAL_READY": "",
    "DRAFTING": "drafting",
    "CONTENT_GENERATED": "drafting",
    "MEDIA_PRODUCTION": "drafting",
    "QUALITY_CHECK": "review",
    "CAMPAIGN_READY": "review",
    "AWAITING_CAMPAIGN_APPROVAL": "approval",
    "APPROVED": "approval",
    "SCHEDULED": "approval",
    "PUBLISHING": "approval",
    "PUBLISHED": "published",
    "ANALYTICS_COLLECTION": "published",
    "COMPLETED": "published",
    "ON_HOLD": "",
    "REJECTED": "rejected",
    "NEEDS_CORRECTION": "drafting",
    "RETRY_PENDING": "",
    "FAILED": "failed",
    "CANCELLED": "rejected",
    "ARCHIVED": "archived",
}

#: Convenience alias used by the API layer to render allowed moves.
ALLOWED_TARGETS = TRANSITIONS


class TransitionError(ValueError):
    """An edge the state machine refuses. Carries from/to for the caller's message."""

    def __init__(self, message: str, *, current: str = "", target: str = ""):
        super().__init__(message)
        self.current = current
        self.target = target


def can_transition(current: str, target: str) -> bool:
    """Pure edge check. Unknown states are never transitionable."""
    if current not in TRANSITIONS:
        return False
    return target in TRANSITIONS[current]


def next_states(current: str) -> list[str]:
    """Allowed targets from ``current`` in a stable order (flow order, then exceptions)."""
    allowed = TRANSITIONS.get(str(current), frozenset())
    return [state for state in STATES if state in allowed]


def _decode_detail(raw: str) -> dict[str, Any]:
    try:
        detail = json.loads(raw or "{}")
    except ValueError:
        detail = {}
    return detail if isinstance(detail, dict) else {}


def _decode_risk(raw: str) -> list[str]:
    try:
        value = json.loads(raw or "[]")
    except ValueError:
        value = []
    return [str(item) for item in value] if isinstance(value, list) else []


def _campaign_dict(row: Any) -> dict[str, Any]:
    return {
        "campaign_id": str(row["campaign_id"]),
        "idea_id": str(row["idea_id"] or ""),
        "topic_id": str(row["topic_id"] or ""),
        "profile_id": str(row["profile_id"] or ""),
        "title": str(row["title"] or ""),
        "pillar_slug": str(row["pillar_slug"] or ""),
        "state": str(row["state"]),
        "risk_flags": _decode_risk(row["risk_flags_json"]),
        "on_hold_reason": str(row["on_hold_reason"] or ""),
        "approval_id": str(row["approval_id"] or ""),
        "frozen_hash": str(row["frozen_hash"] or ""),
        "state_changed_at": str(row["state_changed_at"] or ""),
        "detail": _decode_detail(row["detail_json"]),
        "allowed_next": next_states(str(row["state"])),
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }


def get_campaign(conn: sqlite3.Connection, campaign_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM campaigns WHERE campaign_id = ?", (campaign_id,)
    ).fetchone()
    return _campaign_dict(row) if row is not None else None


def list_campaigns(
    conn: sqlite3.Connection, *, state: str = "", limit: int = 100
) -> list[dict[str, Any]]:
    if state and state not in STATES:
        raise ValueError(f"unknown campaign state {state!r}")
    limit = max(1, min(int(limit or 100), 500))
    if state:
        rows = conn.execute(
            "SELECT * FROM campaigns WHERE state = ? ORDER BY updated_at DESC, rowid DESC LIMIT ?",
            (state, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM campaigns ORDER BY updated_at DESC, rowid DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [_campaign_dict(row) for row in rows]


def campaign_history(campaign: dict[str, Any] | sqlite3.Connection, campaign_id: str = "") -> list[dict[str, Any]]:
    """Transition history stored in ``detail_json["history"]``, newest last."""
    if isinstance(campaign, sqlite3.Connection):
        loaded = get_campaign(campaign, campaign_id)
    else:
        loaded = campaign
    if not loaded:
        return []
    history = (loaded.get("detail") or {}).get("history") or []
    return [dict(item) for item in history if isinstance(item, dict)]


def create_campaign(
    conn: sqlite3.Connection,
    *,
    title: str,
    topic_id: str = "",
    idea_id: str = "",
    pillar_slug: str = "",
    profile_id: str = "",
    risk_flags: list[str] | None = None,
    actor: str = "owner",
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create a campaign at DISCOVERED. Refuses a missing title; audits the creation."""
    clean_title = str(title or "").strip()
    if not clean_title:
        raise ValueError("a campaign needs a title")
    if len(clean_title) > 200:
        raise ValueError("campaign title is limited to 200 characters")
    topic = None
    if topic_id:
        topic = conn.execute(
            "SELECT topic_id, pillar_slug FROM discovered_topics WHERE topic_id = ?",
            (topic_id,),
        ).fetchone()
        if topic is None:
            raise ValueError(f"no topic {topic_id}")
    if idea_id:
        idea = conn.execute(
            "SELECT idea_id FROM ideas WHERE idea_id = ?", (idea_id,)
        ).fetchone()
        if idea is None:
            raise ValueError(f"no idea {idea_id}")
    now = utc_now()
    campaign_id = deterministic_id("cmp", idea_id or topic_id or clean_title, now, actor)
    if conn.execute(
        "SELECT 1 FROM campaigns WHERE campaign_id = ?", (campaign_id,)
    ).fetchone():
        campaign_id = deterministic_id("cmp", idea_id or topic_id or clean_title, now, actor, "retry")
    clean_flags = sorted({str(flag).strip().lower() for flag in (risk_flags or []) if str(flag).strip()})
    clean_pillar = str(pillar_slug or (topic["pillar_slug"] if topic is not None else "") or "")
    stored_detail = dict(detail or {})
    stored_detail.setdefault("history", [])
    conn.execute(
        """
        INSERT INTO campaigns (
            campaign_id, idea_id, topic_id, profile_id, title, pillar_slug, state,
            risk_flags_json, on_hold_reason, approval_id, frozen_hash, state_changed_at,
            detail_json, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, 'DISCOVERED', ?, '', '', '', ?, ?, ?, ?)
        """,
        (
            campaign_id,
            idea_id or None,
            topic_id or None,
            profile_id or None,
            clean_title,
            clean_pillar,
            json.dumps(clean_flags),
            now,
            json.dumps(stored_detail, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    audit.record(
        conn,
        "editorial.campaign.created",
        actor=actor,
        entity_type="campaign",
        entity_id=campaign_id,
        detail={"title": clean_title, "topic_id": topic_id, "idea_id": idea_id, "risk_flags": clean_flags},
    )
    return get_campaign(conn, campaign_id) or {}


def update_campaign_detail(
    conn: sqlite3.Connection,
    campaign_id: str,
    patch: dict[str, Any],
    *,
    actor: str = "owner",
    action: str = "editorial.campaign.updated",
    invalidate_reason: str = "campaign detail edited",
) -> dict[str, Any]:
    """Merge ``patch`` into ``detail_json`` and audit it.

    Editing campaign detail is a material change to what an approval froze, so a live
    approval is invalidated (approval verification would also catch the hash mismatch;
    invalidating now makes the state visible immediately).
    """
    campaign = get_campaign(conn, campaign_id)
    if campaign is None:
        raise ValueError(f"no campaign {campaign_id}")
    detail = dict(campaign["detail"])
    detail.update(patch)
    now = utc_now()
    conn.execute(
        "UPDATE campaigns SET detail_json = ?, updated_at = ? WHERE campaign_id = ?",
        (json.dumps(detail, ensure_ascii=False, sort_keys=True), now, campaign_id),
    )
    audit.record(
        conn,
        action,
        actor=actor,
        entity_type="campaign",
        entity_id=campaign_id,
        detail={"keys": sorted(str(key) for key in patch)},
    )
    from lexbrief.studio import approval as approval_module

    if approval_module.active_approval(conn, campaign_id) is not None:
        approval_module.invalidate_active(conn, campaign_id, reason=invalidate_reason, actor=actor)
        if campaign["state"] == "APPROVED":
            # The campaign was approved on content that has now changed: send it back to
            # the approval queue so it can be frozen and approved again, never reused.
            transition_campaign(
                conn,
                campaign_id,
                "AWAITING_CAMPAIGN_APPROVAL",
                actor=actor,
                reason=f"approval invalidated: {invalidate_reason}",
            )
    return get_campaign(conn, campaign_id) or {}


def transition_campaign(
    conn: sqlite3.Connection,
    campaign_id: str,
    target: str,
    *,
    actor: str = "owner",
    reason: str = "",
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Move a campaign one legal edge; records history and an audit row. Returns the campaign."""
    campaign = get_campaign(conn, campaign_id)
    if campaign is None:
        raise TransitionError(f"no campaign {campaign_id}", target=target)
    current = campaign["state"]
    target = str(target or "")
    if target not in STATES:
        raise TransitionError(f"unknown campaign state {target!r}", current=current, target=target)
    if not can_transition(current, target):
        raise TransitionError(
            f"campaign cannot move from {current} to {target}",
            current=current,
            target=target,
        )
    clean_reason = str(reason or "").strip()
    if target in REASON_REQUIRED and not clean_reason:
        raise TransitionError(
            f"moving to {target} needs a reason", current=current, target=target
        )
    if len(clean_reason) > 500:
        raise TransitionError("reason is limited to 500 characters", current=current, target=target)

    from lexbrief.studio import approval as approval_module

    if target == "APPROVED" or target in APPROVAL_GATED_TARGETS:
        # Entering APPROVED needs a frozen active approval; later steps re-verify it.
        if approval_module.active_approval(conn, campaign_id) is None:
            raise TransitionError(
                f"moving to {target} needs an active frozen approval",
                current=current,
                target=target,
            )
        if target in APPROVAL_GATED_TARGETS:
            verdict = approval_module.verify_approval(conn, campaign_id)
            if not verdict["valid"]:
                raise TransitionError(
                    "approval is no longer valid: " + verdict["reason"],
                    current=current,
                    target=target,
                )

    now = utc_now()
    stored = dict(campaign["detail"])
    history = list(stored.get("history") or []) if isinstance(stored.get("history"), list) else []
    entry: dict[str, Any] = {"from": current, "to": target, "actor": str(actor or "owner"), "reason": clean_reason, "at": now}
    if detail:
        entry["detail"] = detail
    history.append(entry)
    stored["history"] = history[-100:]
    on_hold_reason = clean_reason if target == "ON_HOLD" else ("" if current == "ON_HOLD" else campaign["on_hold_reason"])
    conn.execute(
        """
        UPDATE campaigns
           SET state = ?, on_hold_reason = ?, state_changed_at = ?, detail_json = ?, updated_at = ?
         WHERE campaign_id = ?
        """,
        (
            target,
            on_hold_reason,
            now,
            json.dumps(stored, ensure_ascii=False, sort_keys=True),
            now,
            campaign_id,
        ),
    )
    if current == "APPROVED" and target != "SCHEDULED":
        if approval_module.active_approval(conn, campaign_id) is not None:
            approval_module.invalidate_active(
                conn,
                campaign_id,
                reason=f"campaign moved from APPROVED to {target}",
                actor=actor,
            )
    audit.record(
        conn,
        "editorial.campaign.transition",
        actor=actor,
        entity_type="campaign",
        entity_id=campaign_id,
        detail={
            "from": current,
            "to": target,
            "reason": clean_reason,
            **({"detail": detail} if detail else {}),
        },
    )
    return get_campaign(conn, campaign_id) or {}
