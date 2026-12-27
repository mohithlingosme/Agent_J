"""Approval freeze: what the owner approved, byte for byte, and when it stops being valid.

``freeze_campaign`` snapshots exactly what is being approved — the title, pillar, risk
flags, platform targets, disclosures, media references, schedule and the full text of
every referenced content version — stores it in ``campaign_approvals.frozen_json`` with
a SHA-256 ``content_hash``, and moves the campaign AWAITING_CAMPAIGN_APPROVAL → APPROVED.

The snapshot is recomputed from live rows by :func:`verify_approval`. Any material edit —
a new content version, an in-place change to a frozen version, a changed platform target,
disclosure, media reference or schedule — produces a different hash, so the frozen
approval is no longer valid. The state machine refuses SCHEDULED / PUBLISHING / PUBLISHED
without a valid active approval, and leaving APPROVED (other than to SCHEDULED) or
editing campaign detail invalidates the approval, so an approval can never be reused for
changed content.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import audit, campaigns, review
from lexbrief.sysinfo import utc_now

__all__ = [
    "ApprovalError",
    "ApprovalRequiredError",
    "content_hash",
    "snapshot_campaign",
    "freeze_campaign",
    "active_approval",
    "get_approval",
    "verify_approval",
    "require_valid_approval",
    "invalidate_active",
]


class ApprovalError(ValueError):
    """An approval could not be frozen (wrong state, failed enhanced review, bad input)."""


class ApprovalRequiredError(ValueError):
    """An action needed a valid active approval and there was none."""


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def content_hash(frozen: Any) -> str:
    """SHA-256 over the canonical JSON of a frozen snapshot."""
    return hashlib.sha256(_canonical(frozen).encode("utf-8")).hexdigest()


def _json_list(raw: Any) -> list[Any]:
    try:
        value = json.loads(raw or "[]")
    except ValueError:
        return []
    return value if isinstance(value, list) else []


def _content_refs(detail: dict[str, Any]) -> list[dict[str, Any]]:
    refs = detail.get("content_refs")
    result: list[dict[str, Any]] = []
    if isinstance(refs, list) and refs:
        for ref in refs:
            if isinstance(ref, dict) and str(ref.get("item_id") or "").strip():
                version = ref.get("version")
                result.append(
                    {
                        "item_id": str(ref["item_id"]).strip(),
                        "version": int(version) if version not in (None, "") else None,
                    }
                )
        return result
    ids = detail.get("item_ids")
    if isinstance(ids, list):
        for item_id in ids:
            if str(item_id or "").strip():
                result.append({"item_id": str(item_id).strip(), "version": None})
    return result


def _content_entry(conn: sqlite3.Connection, ref: dict[str, Any]) -> dict[str, Any]:
    item = conn.execute(
        "SELECT item_id, current_version, title, state FROM content_items WHERE item_id = ?",
        (ref["item_id"],),
    ).fetchone()
    if item is None:
        return {"item_id": ref["item_id"], "missing": True, "version": ref.get("version")}
    current_version = int(item["current_version"] or 0)
    version = ref.get("version") or current_version
    row = conn.execute(
        "SELECT * FROM content_versions WHERE item_id = ? AND version = ?",
        (item["item_id"], version),
    ).fetchone()
    entry: dict[str, Any] = {
        "item_id": str(item["item_id"]),
        "item_title": str(item["title"] or ""),
        "item_state": str(item["state"] or ""),
        "pinned_version": int(version),
        "current_version": current_version,
        "found": row is not None,
    }
    if row is not None:
        entry.update(
            {
                "version_id": int(row["version_id"]),
                "state": str(row["state"] or ""),
                "headline": str(row["headline"] or ""),
                "lead": str(row["lead"] or ""),
                "what_happened": str(row["what_happened"] or ""),
                "body": str(row["body"] or ""),
                "why_it_matters": str(row["why_it_matters"] or ""),
                "key_points": _json_list(row["key_points_json"]),
                "caveats": _json_list(row["caveats_json"]),
                "source_article_ids": _json_list(row["source_article_ids_json"]),
                "word_count": int(row["word_count"] or 0),
                "author": str(row["author"] or ""),
                "model": str(row["model"] or ""),
                "prompt_version": str(row["prompt_version"] or ""),
            }
        )
    else:
        entry["missing_version"] = True
    return entry


def snapshot_campaign(conn: sqlite3.Connection, campaign_id: str) -> dict[str, Any]:
    """The material facts an approval would freeze, read live from the database."""
    campaign = campaigns.get_campaign(conn, campaign_id)
    if campaign is None:
        raise ApprovalError(f"no campaign {campaign_id}")
    detail = campaign["detail"]
    refs = _content_refs(detail)
    content = [_content_entry(conn, ref) for ref in refs]
    return {
        "campaign_id": campaign_id,
        "title": campaign["title"],
        "pillar_slug": campaign["pillar_slug"],
        "risk_flags": sorted(campaign["risk_flags"]),
        "schedule_at": str(detail.get("schedule_at") or ""),
        "schedule_tz": str(detail.get("schedule_tz") or ""),
        "platform_targets": [str(item) for item in (detail.get("platform_targets") or [])],
        "disclosures": [str(item) for item in (detail.get("disclosures") or [])],
        "media_refs": list(detail.get("media_refs") or []),
        "content": content,
    }


def _approval_dict(row: Any) -> dict[str, Any]:
    try:
        frozen = json.loads(row["frozen_json"] or "{}")
    except ValueError:
        frozen = {}
    return {
        "approval_id": str(row["approval_id"]),
        "campaign_id": str(row["campaign_id"]),
        "approver": str(row["approver"] or ""),
        "approved_at": str(row["approved_at"] or ""),
        "content_hash": str(row["content_hash"] or ""),
        "frozen": frozen,
        "schedule_at": str(row["schedule_at"] or ""),
        "schedule_tz": str(row["schedule_tz"] or ""),
        "status": str(row["status"] or ""),
        "invalidated_at": str(row["invalidated_at"] or ""),
        "invalidated_reason": str(row["invalidated_reason"] or ""),
        "notes": str(row["notes"] or ""),
        "created_at": str(row["created_at"] or ""),
    }


def get_approval(conn: sqlite3.Connection, approval_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM campaign_approvals WHERE approval_id = ?", (approval_id,)
    ).fetchone()
    return _approval_dict(row) if row is not None else None


def active_approval(conn: sqlite3.Connection, campaign_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM campaign_approvals WHERE campaign_id = ? AND status = 'active'"
        " ORDER BY approved_at DESC, rowid DESC LIMIT 1",
        (campaign_id,),
    ).fetchone()
    return _approval_dict(row) if row is not None else None


def verify_approval(conn: sqlite3.Connection, campaign_id: str) -> dict[str, Any]:
    """Recompute the snapshot and compare it with the active frozen approval."""
    approval = active_approval(conn, campaign_id)
    if approval is None:
        return {
            "valid": False,
            "reason": "no active approval exists for this campaign",
            "approval_id": "",
            "stored_hash": "",
            "current_hash": "",
        }
    stored_hash = approval["content_hash"]
    if content_hash(approval["frozen"]) != stored_hash:
        return {
            "valid": False,
            "reason": "stored approval record does not match its own content hash",
            "approval_id": approval["approval_id"],
            "stored_hash": stored_hash,
            "current_hash": "",
        }
    current = snapshot_campaign(conn, campaign_id)
    current_hash = content_hash(current)
    if current_hash != stored_hash:
        return {
            "valid": False,
            "reason": "content or campaign details changed since approval; re-check and re-approve",
            "approval_id": approval["approval_id"],
            "stored_hash": stored_hash,
            "current_hash": current_hash,
        }
    return {
        "valid": True,
        "reason": "approval matches current content",
        "approval_id": approval["approval_id"],
        "stored_hash": stored_hash,
        "current_hash": current_hash,
    }


def require_valid_approval(conn: sqlite3.Connection, campaign_id: str) -> dict[str, Any]:
    verdict = verify_approval(conn, campaign_id)
    if not verdict["valid"]:
        raise ApprovalRequiredError(
            f"approval is not valid for campaign {campaign_id}: {verdict['reason']}"
        )
    approval = active_approval(conn, campaign_id)
    assert approval is not None  # verify_approval already required it
    return approval


def invalidate_active(
    conn: sqlite3.Connection,
    campaign_id: str,
    *,
    reason: str,
    actor: str = "owner",
) -> dict[str, Any] | None:
    approval = active_approval(conn, campaign_id)
    if approval is None:
        return None
    now = utc_now()
    clean_reason = str(reason or "").strip() or "approval invalidated"
    conn.execute(
        "UPDATE campaign_approvals SET status = 'invalidated', invalidated_at = ?,"
        " invalidated_reason = ? WHERE approval_id = ?",
        (now, clean_reason, approval["approval_id"]),
    )
    conn.execute(
        "UPDATE campaigns SET approval_id = '', frozen_hash = '', updated_at = ?"
        " WHERE campaign_id = ?",
        (now, campaign_id),
    )
    audit.record(
        conn,
        "editorial.campaign.approval_invalidated",
        actor=actor,
        entity_type="campaign",
        entity_id=campaign_id,
        detail={"approval_id": approval["approval_id"], "reason": clean_reason},
    )
    return get_approval(conn, approval["approval_id"])


def _string_list(value: Any, field: str, *, limit: int = 50) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ApprovalError(f"{field} must be a list of strings")
    out: list[str] = []
    for item in value:
        text = str(item or "").strip()
        if not text:
            continue
        if len(text) > 300:
            raise ApprovalError(f"{field} entries are limited to 300 characters")
        out.append(text)
    if len(out) > limit:
        raise ApprovalError(f"{field} accepts at most {limit} entries")
    return out


def freeze_campaign(
    conn: sqlite3.Connection,
    campaign_id: str,
    *,
    actor: str = "owner",
    schedule_at: str = "",
    schedule_tz: str = "",
    notes: str = "",
    platform_targets: Any = None,
    disclosures: Any = None,
    media_refs: Any = None,
    content_refs: Any = None,
    item_ids: Any = None,
) -> dict[str, Any]:
    """Freeze the campaign's current content and move it to APPROVED.

    Only allowed from AWAITING_CAMPAIGN_APPROVAL and only when every enhanced-review
    checklist item for the campaign's risk flags is complete.
    """
    campaign = campaigns.get_campaign(conn, campaign_id)
    if campaign is None:
        raise ApprovalError(f"no campaign {campaign_id}")
    if campaign["state"] != "AWAITING_CAMPAIGN_APPROVAL":
        raise ApprovalError(
            f"campaign must be AWAITING_CAMPAIGN_APPROVAL to freeze an approval, not {campaign['state']}"
        )
    try:
        review.require_enhanced_review(conn, campaign_id)
    except review.EnhancedReviewRequired as exc:
        raise ApprovalError(str(exc)) from exc

    clean_schedule_at = str(schedule_at or "").strip()
    clean_schedule_tz = str(schedule_tz or "").strip()
    clean_notes = str(notes or "").strip()
    if len(clean_schedule_at) > 40:
        raise ApprovalError("schedule_at is limited to 40 characters")
    if len(clean_schedule_tz) > 64:
        raise ApprovalError("schedule_tz is limited to 64 characters")
    if len(clean_notes) > 1000:
        raise ApprovalError("notes are limited to 1000 characters")

    detail = dict(campaign["detail"])
    detail["schedule_at"] = clean_schedule_at
    detail["schedule_tz"] = clean_schedule_tz
    if platform_targets is not None:
        detail["platform_targets"] = _string_list(platform_targets, "platform_targets")
    if disclosures is not None:
        detail["disclosures"] = _string_list(disclosures, "disclosures", limit=100)
    if media_refs is not None:
        if not isinstance(media_refs, list):
            raise ApprovalError("media_refs must be a list")
        if len(media_refs) > 100:
            raise ApprovalError("media_refs accepts at most 100 entries")
        detail["media_refs"] = media_refs
    if content_refs is not None:
        if not isinstance(content_refs, list):
            raise ApprovalError("content_refs must be a list")
        clean_refs: list[dict[str, Any]] = []
        for ref in content_refs:
            if not isinstance(ref, dict) or not str(ref.get("item_id") or "").strip():
                raise ApprovalError("each content ref needs an item_id")
            entry: dict[str, Any] = {"item_id": str(ref["item_id"]).strip()}
            if ref.get("version") not in (None, ""):
                try:
                    entry["version"] = int(ref["version"])
                except (TypeError, ValueError) as exc:
                    raise ApprovalError("content ref version must be an integer") from exc
            clean_refs.append(entry)
        if len(clean_refs) > 100:
            raise ApprovalError("content_refs accepts at most 100 entries")
        detail["content_refs"] = clean_refs
    if item_ids is not None:
        detail["item_ids"] = _string_list(item_ids, "item_ids")

    now = utc_now()
    conn.execute(
        "UPDATE campaigns SET detail_json = ?, updated_at = ? WHERE campaign_id = ?",
        (json.dumps(detail, ensure_ascii=False, sort_keys=True), now, campaign_id),
    )

    frozen = snapshot_campaign(conn, campaign_id)
    digest = content_hash(frozen)
    # Replace any earlier active approval so the partial unique index stays satisfied.
    if active_approval(conn, campaign_id) is not None:
        invalidate_active(conn, campaign_id, reason="superseded by a new freeze", actor=actor)

    approval_id = deterministic_id("apr", campaign_id, now, digest)
    if conn.execute(
        "SELECT 1 FROM campaign_approvals WHERE approval_id = ?", (approval_id,)
    ).fetchone():
        approval_id = deterministic_id("apr", campaign_id, now, digest, "retry")
    conn.execute(
        """
        INSERT INTO campaign_approvals (
            approval_id, campaign_id, approver, approved_at, content_hash, frozen_json,
            schedule_at, schedule_tz, status, invalidated_at, invalidated_reason, notes, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', '', '', ?, ?)
        """,
        (
            approval_id,
            campaign_id,
            str(actor or "owner"),
            now,
            digest,
            _canonical(frozen),
            clean_schedule_at,
            clean_schedule_tz,
            clean_notes,
            now,
        ),
    )
    conn.execute(
        "UPDATE campaigns SET approval_id = ?, frozen_hash = ?, updated_at = ? WHERE campaign_id = ?",
        (approval_id, digest, now, campaign_id),
    )
    campaigns.transition_campaign(
        conn,
        campaign_id,
        "APPROVED",
        actor=actor,
        reason=clean_notes or "approval frozen",
        detail={"approval_id": approval_id, "content_hash": digest},
    )
    audit.record(
        conn,
        "editorial.campaign.approval_frozen",
        actor=actor,
        entity_type="campaign",
        entity_id=campaign_id,
        detail={
            "approval_id": approval_id,
            "content_hash": digest,
            "schedule_at": clean_schedule_at,
            "schedule_tz": clean_schedule_tz,
            "content_count": len(frozen["content"]),
            "platform_targets": frozen["platform_targets"],
        },
    )
    return {
        "approval": get_approval(conn, approval_id) or {},
        "campaign": campaigns.get_campaign(conn, campaign_id) or {},
        "frozen": frozen,
        "content_hash": digest,
    }
