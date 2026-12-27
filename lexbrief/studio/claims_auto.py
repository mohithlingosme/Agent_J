"""Auto claim backfill: a fresh brief has claims before anyone reads a verification report.

Closes defect B-01 from the Phase 0 inventory. Before this module the ledger was only
filled by an explicit ``evidence.cmd backfill``; a brand-new brief therefore had zero
claims, and the approval gate could call an empty ledger "clean".

Two call sites use :func:`ensure_brief_claims`:

* the brief generator, right after a brief is stored (best effort — a ledger problem
  never throws away a brief that took minutes of local model time to write);
* the approval gate, before the verification report is built (hard requirement — the
  report is only trusted when the claims were lifted first).

Both are idempotent: claim ids derive from item + kind + wording, so a second call creates
nothing and never duplicates a claim.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from lexbrief.evidence.ledger import backfill_claims_from_context

__all__ = ["ensure_brief_claims", "briefs_missing_claims"]

_NOTE_FAILED = "brief is not a successful generation; no claims were lifted"


def _claim_count(conn: sqlite3.Connection, item_id: str) -> int:
    row = conn.execute(
        "SELECT COUNT(*) FROM evidence_claims WHERE item_id = ?", (item_id,)
    ).fetchone()
    return int(row[0] or 0)


def ensure_brief_claims(
    conn: sqlite3.Connection,
    brief_id: str,
    *,
    item_created_out: list[bool] | None = None,
) -> dict[str, Any]:
    """Lift ``briefs.context_json`` of one brief into the evidence ledger now.

    Returns ``{brief_id, item_id, item_created, claims_created, claims_for_item,
    verified_status, note}``. Raises ``ValueError`` only when the brief does not exist;
    an unsuccessful or claim-less brief returns a zero report with a note instead.
    """
    row = conn.execute(
        "SELECT brief_id, event_id, context_json, created_at, status FROM briefs"
        " WHERE brief_id = ?",
        (brief_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"no brief {brief_id}")
    report: dict[str, Any] = {
        "brief_id": brief_id,
        "item_id": "",
        "item_created": False,
        "claims_created": 0,
        "claims_for_item": 0,
        "verified_status": {},
        "note": "",
    }
    if str(row["status"] or "") != "ok":
        report["note"] = _NOTE_FAILED
        return report

    item = conn.execute(
        "SELECT item_id FROM content_items WHERE brief_id = ?", (brief_id,)
    ).fetchone()
    if item is None:
        from lexbrief.content.sync import sync_brief

        sync = sync_brief(conn, brief_id, actor="pipeline", reason="claim backfill")
        report["item_created"] = bool(sync.get("created"))
        item_id = str(sync.get("item_id") or "")
        if not item_id:
            report["note"] = str(sync.get("note") or "no content item could be created")
            return report
    else:
        item_id = str(item["item_id"])
    report["item_id"] = item_id

    before = _claim_count(conn, item_id)
    lifted = backfill_claims_from_context(
        conn,
        [
            {
                "item_id": item_id,
                "context_json": row["context_json"],
                "created_at": row["created_at"],
                "label": f"brief {brief_id}",
            }
        ],
        verify=True,
    )
    report["claims_created"] = int(lifted.get("claims_created") or 0)
    report["claims_for_item"] = _claim_count(conn, item_id)
    report["verified_status"] = dict(lifted.get("predicted_status") or {})
    if report["claims_created"]:
        report["note"] = f"{report['claims_created']} new claim(s) lifted"
    elif before and report["claims_for_item"] == before:
        report["note"] = "claims already present; nothing new"
    return report


def briefs_missing_claims(conn: sqlite3.Connection) -> list[str]:
    """``ok`` briefs whose content item has no claim rows yet."""
    rows = conn.execute(
        """
        SELECT b.brief_id
          FROM briefs b
          JOIN content_items i ON i.brief_id = b.brief_id
         WHERE b.status = 'ok'
           AND NOT EXISTS (
               SELECT 1 FROM evidence_claims c WHERE c.item_id = i.item_id
           )
         ORDER BY b.created_at, b.brief_id
        """
    ).fetchall()
    return [str(row[0]) for row in rows]
