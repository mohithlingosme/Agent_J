"""Enhanced review: high-risk campaigns are held until a per-risk checklist is complete.

Brief §7: high-risk legal, financial, criminal-allegation, breaking-news and synthetic
media campaigns are held for enhanced review. This module owns the risk flags on a
campaign and the checklist that must be ticked before an approval can be frozen.

The flags live in ``campaigns.risk_flags_json``; checklist state lives in
``campaigns.detail_json["enhanced_review"]``. Clearing a flag removes its checklist row;
ticking an item is audited with actor, note and time, and nothing here auto-ticks.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from lexbrief.studio import audit
from lexbrief.sysinfo import utc_now

__all__ = [
    "RISK_FLAGS",
    "CHECKLISTS",
    "EnhancedReviewRequired",
    "set_risk_flags",
    "review_status",
    "complete_checklist_item",
    "require_enhanced_review",
]

#: Display/order of the five high-risk classes.
RISK_FLAGS: tuple[str, ...] = (
    "legal",
    "financial",
    "criminal_allegation",
    "breaking",
    "synthetic_media",
)

#: ``flag -> ((item_key, human label), ...)``. Every item is required before approval.
CHECKLISTS: dict[str, tuple[tuple[str, str], ...]] = {
    "legal": (
        ("statute_text_read", "Statute, section or rule text read at the primary source"),
        ("jurisdiction_checked", "Jurisdiction and applicability checked"),
        ("qualified_wording", "Wording is attributed and implies no legal advice"),
        ("legal_review", "Legal-sensitive passages reviewed by the owner"),
    ),
    "financial": (
        ("figures_checked", "Numbers checked against the primary filing or release"),
        ("market_context_dated", "Market context dated and sourced"),
        ("no_investment_advice", "No investment advice or price prediction implied"),
        ("conflicts_disclosed", "Conflicts and disclosures stated"),
    ),
    "criminal_allegation": (
        ("allegation_framed", "Allegation framed as allegation; presumption of innocence stated"),
        ("court_stage_confirmed", "Case stage and procedural status confirmed"),
        ("named_source", "Allegation attributed to a named document or official statement"),
        ("no_guilt_language", "No language asserting guilt or conviction"),
        ("right_of_reply", "Response from the named person sought or noted as absent"),
    ),
    "breaking": (
        ("confirmed_facts_only", "Only confirmed facts stated; unverified kept unverified"),
        ("timestamp_recorded", "Timestamp and timezone recorded"),
        ("update_path_noted", "Update or correction path noted"),
    ),
    "synthetic_media": (
        ("labelled", "Synthetic or altered media labelled as such"),
        ("provenance_recorded", "Generation tool and model provenance recorded"),
        ("consent_checked", "No real person's likeness or voice used without consent or disclosure"),
        ("disclosure_added", "Disclosure added to caption and on-screen"),
    ),
}


class EnhancedReviewRequired(ValueError):
    """Approval refused because a flagged campaign's checklist is incomplete."""

    def __init__(self, message: str, *, missing: list[str] | None = None):
        super().__init__(message)
        self.missing = list(missing or [])


def _load(conn: sqlite3.Connection, campaign_id: str) -> tuple[sqlite3.Row, dict[str, Any], list[str]]:
    row = conn.execute(
        "SELECT campaign_id, risk_flags_json, detail_json FROM campaigns WHERE campaign_id = ?",
        (campaign_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"no campaign {campaign_id}")
    try:
        detail = json.loads(row["detail_json"] or "{}")
    except ValueError:
        detail = {}
    if not isinstance(detail, dict):
        detail = {}
    try:
        flags_raw = json.loads(row["risk_flags_json"] or "[]")
    except ValueError:
        flags_raw = []
    flags = [str(flag) for flag in flags_raw] if isinstance(flags_raw, list) else []
    return row, detail, flags


def _review_status(campaign_id: str, flags: list[str], detail: dict[str, Any]) -> dict[str, Any]:
    stored = detail.get("enhanced_review") if isinstance(detail.get("enhanced_review"), dict) else {}
    checklists: dict[str, dict[str, dict[str, Any]]] = {}
    completed = 0
    total = 0
    missing: list[str] = []
    for flag in flags:
        entries = stored.get(flag) if isinstance(stored.get(flag), dict) else {}
        items: dict[str, dict[str, Any]] = {}
        for key, label in CHECKLISTS.get(flag, ()):
            state = entries.get(key) if isinstance(entries.get(key), dict) else {}
            done = bool(state.get("done"))
            items[key] = {
                "label": label,
                "done": done,
                "note": str(state.get("note") or ""),
                "by": str(state.get("by") or ""),
                "at": str(state.get("at") or ""),
            }
            total += 1
            if done:
                completed += 1
            else:
                missing.append(f"{flag}:{key}")
        checklists[flag] = items
    return {
        "campaign_id": campaign_id,
        "flags": flags,
        "required": bool(flags),
        "satisfied": bool(flags) and not missing,
        "completed_count": completed,
        "total_count": total,
        "checklists": checklists,
        "missing": missing,
        "checklist_labels": {flag: [label for _, label in CHECKLISTS[flag]] for flag in flags},
    }


def review_status(conn: sqlite3.Connection, campaign_id: str) -> dict[str, Any]:
    _, detail, flags = _load(conn, campaign_id)
    return _review_status(campaign_id, flags, detail)


def set_risk_flags(
    conn: sqlite3.Connection,
    campaign_id: str,
    flags: list[str],
    *,
    actor: str = "owner",
) -> dict[str, Any]:
    """Replace the campaign's risk flags and reconcile the enhanced-review checklist."""
    _, detail, _ = _load(conn, campaign_id)
    if not isinstance(flags, list):
        raise ValueError("flags must be a list")
    clean: list[str] = []
    for flag in flags:
        value = str(flag or "").strip().lower()
        if value not in CHECKLISTS:
            raise ValueError(f"unknown risk flag {value!r}")
        if value not in clean:
            clean.append(value)
    clean.sort(key=RISK_FLAGS.index)
    stored = detail.get("enhanced_review") if isinstance(detail.get("enhanced_review"), dict) else {}
    review: dict[str, dict[str, dict[str, Any]]] = {}
    for flag in clean:
        previous = stored.get(flag) if isinstance(stored.get(flag), dict) else {}
        review[flag] = {}
        for key, _label in CHECKLISTS[flag]:
            prior = previous.get(key) if isinstance(previous.get(key), dict) else {}
            review[flag][key] = {
                "done": bool(prior.get("done")),
                "note": str(prior.get("note") or ""),
                "by": str(prior.get("by") or ""),
                "at": str(prior.get("at") or ""),
            }
    detail["enhanced_review"] = review
    now = utc_now()
    conn.execute(
        "UPDATE campaigns SET risk_flags_json = ?, detail_json = ?, updated_at = ? WHERE campaign_id = ?",
        (
            json.dumps(clean),
            json.dumps(detail, ensure_ascii=False, sort_keys=True),
            now,
            campaign_id,
        ),
    )
    audit.record(
        conn,
        "editorial.campaign.risk_flags",
        actor=actor,
        entity_type="campaign",
        entity_id=campaign_id,
        detail={"flags": clean},
    )
    return _review_status(campaign_id, clean, detail)


def complete_checklist_item(
    conn: sqlite3.Connection,
    campaign_id: str,
    flag: str,
    item: str,
    *,
    done: bool = True,
    note: str = "",
    actor: str = "owner",
) -> dict[str, Any]:
    """Tick (or untick) one enhanced-review item. The flag must be set on the campaign."""
    _, detail, flags = _load(conn, campaign_id)
    flag = str(flag or "").strip().lower()
    item = str(item or "").strip()
    if flag not in CHECKLISTS:
        raise ValueError(f"unknown risk flag {flag!r}")
    if flag not in flags:
        raise ValueError(f"risk flag {flag!r} is not set on this campaign")
    keys = [key for key, _ in CHECKLISTS[flag]]
    if item not in keys:
        raise ValueError(f"unknown checklist item {item!r} for {flag}")
    clean_note = str(note or "").strip()
    if len(clean_note) > 500:
        raise ValueError("note is limited to 500 characters")
    stored = detail.get("enhanced_review") if isinstance(detail.get("enhanced_review"), dict) else {}
    review = {key: dict(value) for key, value in stored.items() if isinstance(value, dict)}
    entries = dict(review.get(flag) or {})
    entries[item] = {
        "done": bool(done),
        "note": clean_note,
        "by": str(actor or "owner"),
        "at": utc_now(),
    }
    review[flag] = entries
    detail["enhanced_review"] = review
    conn.execute(
        "UPDATE campaigns SET detail_json = ?, updated_at = ? WHERE campaign_id = ?",
        (json.dumps(detail, ensure_ascii=False, sort_keys=True), utc_now(), campaign_id),
    )
    audit.record(
        conn,
        "editorial.campaign.review_item",
        actor=actor,
        entity_type="campaign",
        entity_id=campaign_id,
        detail={"flag": flag, "item": item, "done": bool(done), "note": clean_note},
    )
    return _review_status(campaign_id, flags, detail)


def require_enhanced_review(conn: sqlite3.Connection, campaign_id: str) -> dict[str, Any]:
    """Pass when no flag is set or every checklist item is done; raise otherwise."""
    status = review_status(conn, campaign_id)
    if status["required"] and not status["satisfied"]:
        raise EnhancedReviewRequired(
            "enhanced review is incomplete for: "
            + ", ".join(status["flags"])
            + f" ({len(status['missing'])} item(s) outstanding)",
            missing=status["missing"],
        )
    return status
