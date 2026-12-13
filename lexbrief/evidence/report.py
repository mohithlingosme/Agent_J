"""The verification report — what the owner is told before being asked to approve.

Approval is the only action in this system that cannot be quietly undone: the brief leaves the
machine. So the report is generated **before** approval is possible, and it answers one
question in the order a reader needs it:

1. **Are the identifiers real?** Not "true" — *are they in the material we stored*. A case
   name, section, statute or URL that appears in the piece and nowhere in its sources is the
   single most likely way this project could fabricate something, so it blocks.
2. **What does the ledger hold?** Claims by status, which material claims are unverified, which
   are on hold for a human.
3. **What is not a blocker?** A gap in the record is stated as a gap. "Nothing was entered in
   the ledger for this piece" is a warning about *the ledger*, not a finding about the story.

:func:`approval_gate` then answers the only operational question — may this be approved without
an override — and separates the two reasons it may say no: ``fabrication_risk`` (an identifier
the sources do not carry) and ``unverified_claims`` (material claims the ledger has not verified
against a citation). The distinction is what the owner is asked to sign off on, so it is stored.

A report is stored, so an approval made months ago can be re-read with the numbers that were in
front of the owner at the time. Nothing in this module publishes, approves, or decides anything.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any, Iterable, Mapping

from lexbrief.evidence import identifiers
from lexbrief.evidence.ledger import (
    KIND_UNCERTAIN,
    STATUS_CONFLICTING,
    STATUS_OUTDATED,
    STATUS_REQUIRES_HUMAN_REVIEW,
    STATUS_UNVERIFIED,
    EvidenceLedger,
    strength,
)

#: Where a piece's prose lives, in the order a reader meets it. ``body`` is intentionally
#: absent: in this build it duplicates ``what_happened`` and reporting both would double every
#: finding without adding a thing to look at.
FIELD_ORDER = (
    ("headline", "Headline"),
    ("lead", "Lead"),
    ("what_happened", "What happened"),
    ("why_it_matters", "Why it matters"),
)
LIST_FIELDS = (("key_points_json", "Key points"), ("caveats_json", "Caveats"))

#: The piece-level verdict that refuses an approval without an explicit override.
GATE_VERDICTS = (identifiers.VERDICT_BLOCKED,)


def piece_fields(row: Mapping[str, Any]) -> dict[str, Any]:
    """A brief row (or content version) as labelled prose for the checker."""
    data = dict(row)
    fields: dict[str, Any] = {
        key: str(data.get(key) or "") for key, _ in FIELD_ORDER
    }
    for key, label in LIST_FIELDS:
        raw = data.get(key)
        try:
            parsed = json.loads(str(raw or "[]"))
        except (TypeError, ValueError):
            parsed = []
        if isinstance(parsed, str):
            parsed = [parsed]
        fields[label] = [str(entry) for entry in (parsed or []) if str(entry).strip()]
    return fields


def build_report(
    conn: sqlite3.Connection,
    *,
    item_id: str = "",
    brief_id: str = "",
    ledger: EvidenceLedger | None = None,
) -> dict[str, Any]:
    """Check one piece against its own sources and summarise its ledger.

    Either id is enough; the other is resolved through ``content_items``. A piece with no item
    still gets a report — that is the case where the owner most needs one, and saying
    "nothing is recorded yet" is more useful than raising.
    """
    store = ledger or EvidenceLedger(conn)
    item = _resolve_item(conn, item_id=item_id, brief_id=brief_id)
    brief = _resolve_brief(conn, item_id=item_id, brief_id=brief_id)
    resolved_item = str((item or {}).get("item_id") or item_id or "")
    resolved_brief = str((brief or {}).get("brief_id") or brief_id or "")

    fields = piece_fields(brief or item or {})
    sources = store.sources_for_item(resolved_item) if resolved_item else []
    citations = store.citations_for_articles(
        [str(source["article_id"]) for source in sources]
    ) if sources else []
    corpus = identifiers.build_corpus(sources, citations)
    check = identifiers.check_fields(fields, corpus=corpus)
    claims = store.claims_for(resolved_item) if resolved_item else []
    summary = store.summary(resolved_item) if resolved_item else {}

    blockers: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    for finding in check["blockers"]:
        blockers.append(
            {
                **finding,
                "message": (
                    f"{finding['origin']}: {finding['kind']} “{finding['text'][:80]}” is not in"
                    " the stored sources"
                ),
            }
        )
    for finding in check["warnings"]:
        warnings.append(
            {
                **finding,
                "message": (
                    f"{finding['origin']}: {finding['kind']} “{finding['text'][:80]}” —"
                    f" {finding['note'] or finding['method']}"
                ),
            }
        )
    for claim in claims:
        if str(claim["status"]) == STATUS_REQUIRES_HUMAN_REVIEW:
            warnings.append(
                {
                    "kind": "claim",
                    "text": str(claim["text"])[:120],
                    "origin": "ledger",
                    "status": str(claim["status"]),
                    "message": f"claim on hold: {str(claim['rationale'])[:140]}",
                }
            )
        elif str(claim["status"]) == STATUS_CONFLICTING:
            warnings.append(
                {
                    "kind": "claim",
                    "text": str(claim["text"])[:120],
                    "origin": "ledger",
                    "status": str(claim["status"]),
                    "message": "sources disagree on this claim",
                }
            )
    if not claims:
        warnings.append(
            {
                "kind": "ledger",
                "text": "",
                "origin": "ledger",
                "status": "empty",
                "message": (
                    "no claims are recorded for this piece, so the ledger cannot corroborate"
                    " or contradict it"
                ),
            }
        )
    if corpus.empty:
        warnings.append(
            {
                "kind": "corpus",
                "text": "",
                "origin": "sources",
                "status": "empty",
                "message": (
                    "no stored article text is linked to this piece, so identifier checks ran"
                    " against nothing and are unchecked rather than cleared"
                ),
            }
        )

    material_counts: dict[str, int] = {}
    for claim in claims:
        if str(claim["kind"]) == KIND_UNCERTAIN:
            continue
        status = str(claim["status"])
        material_counts[status] = material_counts.get(status, 0) + 1

    gate = approval_gate(
        check_verdict=check["verdict"],
        blockers=blockers,
        material_status_counts=material_counts,
    )
    report = {
        "item_id": resolved_item,
        "brief_id": resolved_brief,
        # Carried for the Markdown heading only: the stored row keys on the ids, and a panel
        # reading a report back joins the brief anyway, so duplicating the headline in the
        # database would be a second copy free to disagree with the first.
        "headline": str((brief or item or {}).get("headline") or ""),
        "verdict": check["verdict"],
        "ready_for_approval": gate["ready_for_approval"],
        "override_for": gate["override_for"],
        "reason": gate["reason"],
        "material_status_counts": material_counts,
        "blockers": blockers,
        "warnings": warnings,
        "identifiers": {
            "total": check["identifiers"],
            "counts": check["counts"],
            "status_counts": check["status_counts"],
            "checked_fields": check["checked_fields"],
        },
        "findings": _trim(check["findings"]),
        "ledger": summary,
        "weakest_claims": _weakest(claims),
        "corpus": corpus.summary(),
        "sources": [
            {
                "article_id": str(source.get("article_id") or ""),
                "url": str(source.get("url") or ""),
                "title": str(source.get("title") or ""),
                "chars": len(str(source.get("cleaned_text") or "")),
            }
            for source in sources
        ],
        "generated_at": store.timestamp(),
    }
    report["report_id"] = _report_id(report)
    return report


#: Claim statuses that make an approval an owner decision rather than a machine-confirmed one.
#:
#: ``partially_verified`` is deliberately absent. Its words were found in a stored source and
#: only an identifier matched loosely, and §11's own list keeps it apart from "unverified". A
#: gate that demanded a written reason for every paraphrase the sources do carry would train the
#: owner to type one without reading it, which is worse than no gate at all.
GATE_UNVERIFIED_STATUSES = (
    STATUS_CONFLICTING,
    STATUS_OUTDATED,
    STATUS_REQUIRES_HUMAN_REVIEW,
    STATUS_UNVERIFIED,
)


def approval_gate(
    *,
    check_verdict: str,
    blockers: Iterable[Mapping[str, Any]],
    material_status_counts: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    """The one rule the panel and the publish path both obey.

    Two independent reasons refuse an approval, and they are kept apart because they ask the
    owner for different things:

    * ``fabrication_risk`` — the piece names a case, statute, section, URL or quotation that the
      stored sources do not contain. This is the failure the whole ledger exists to catch.
    * ``unverified_claims`` — a material claim sits in :data:`GATE_UNVERIFIED_STATUSES`, so the
      ledger cannot say a source carries it. §11 allows the owner to publish anyway; it does not
      allow doing it silently, hence the reason that has to be written down.

    ``material_status_counts=None`` means "the ledger was not consulted" — an identifier-only
    check, which must not invent a claim verdict it has no data for.

    An empty ledger does *not* refuse. It means the bookkeeping never ran for this piece, which is
    a gap in the record rather than an unverified claim in the story, and it is stated in the
    reason the owner reads. Refusing to publish whenever a table is empty would make the ledger
    the thing standing between the owner and their own site, and the first system that ever got
    removed from this project.

    Everything else is information, not a gate.
    """
    rows = list(blockers)
    if rows and check_verdict in GATE_VERDICTS:
        kinds = sorted({str(row.get("kind")) for row in rows})
        return {
            "ready_for_approval": False,
            "override_for": "fabrication_risk",
            "reason": (
                f"{len(rows)} identifier(s) the stored sources do not contain ({', '.join(kinds)})."
                " Approving needs an explicit override with a reason."
            ),
        }
    if material_status_counts is None:
        return {
            "ready_for_approval": not rows,
            "override_for": "fabrication_risk" if rows else "",
            "reason": (
                "no ungrounded identifier blocks this piece"
                if not rows
                else "an identifier the stored sources do not contain blocks this piece"
            ),
        }
    total = sum(int(value) for value in material_status_counts.values())
    if total == 0:
        return {
            "ready_for_approval": True,
            "override_for": "",
            "reason": (
                "no claim is recorded for this piece, so the ledger neither supports nor"
                " contradicts it — the report says so, and nothing here has been checked"
            ),
        }
    pending = {
        status: int(count)
        for status, count in material_status_counts.items()
        if status in GATE_UNVERIFIED_STATUSES and count
    }
    unverified = sum(pending.values())
    if unverified:
        breakdown = ", ".join(
            f"{count} {status}"
            for status, count in sorted(pending.items(), key=lambda item: (-item[1], item[0]))
        )
        return {
            "ready_for_approval": False,
            "override_for": "unverified_claims",
            "reason": (
                f"{unverified} of {total} material claim(s) are not verified against a stored"
                f" source ({breakdown}). Approving needs an explicit override with a reason."
            ),
        }
    return {
        "ready_for_approval": True,
        "override_for": "",
        "reason": f"every material claim is carried by a stored source ({total})",
    }


def _resolve_item(conn: sqlite3.Connection, *, item_id: str, brief_id: str) -> dict[str, Any] | None:
    if item_id:
        return _one(conn, "SELECT * FROM content_items WHERE item_id = ?", (item_id,))
    if brief_id:
        return _one(conn, "SELECT * FROM content_items WHERE brief_id = ?", (brief_id,))
    return None


def _resolve_brief(conn: sqlite3.Connection, *, item_id: str, brief_id: str) -> dict[str, Any] | None:
    if brief_id:
        return _one(conn, _BRIEF_SQL + " WHERE b.brief_id = ?", (brief_id,))
    if item_id:
        # ``_BRIEF_SQL`` already left-joins content_items as ``i``; joining it a second time
        # here made every ``i.`` reference ambiguous.
        return _one(conn, _BRIEF_SQL + " WHERE i.item_id = ?", (item_id,))
    return None


_BRIEF_SQL = """
    SELECT b.brief_id, b.event_id, b.headline, b.lead, b.what_happened, b.body,
           b.why_it_matters, b.key_points_json, b.caveats_json, b.status,
           b.review_status, b.publish_status, b.created_at,
           i.item_id, i.state, i.event_id AS item_event_id
    FROM briefs b
    LEFT JOIN content_items i ON i.brief_id = b.brief_id
"""


def _one(conn: sqlite3.Connection, sql: str, params: Iterable[Any]) -> dict[str, Any] | None:
    row = conn.execute(sql, tuple(params)).fetchone()
    return dict(row) if row is not None else None


def _weakest(claims: list[dict[str, Any]], *, limit: int = 12) -> list[dict[str, Any]]:
    return sorted(
        claims, key=lambda row: (strength(str(row["status"])), str(row["text"])[:80])
    )[:limit]


def _trim(findings: list[dict[str, Any]], *, limit: int = 40) -> list[dict[str, Any]]:
    """Keep the report storable and readable: blockers first, then the rest, capped."""
    order = {
        identifiers.STATUS_UNMATCHED: 0,
        identifiers.STATUS_WEAK: 1,
        identifiers.STATUS_UNCHECKED: 2,
        identifiers.STATUS_GROUNDED: 3,
    }
    rows = sorted(findings, key=lambda row: (order.get(row["status"], 9), row["kind"]))
    return [
        {
            "kind": row["kind"],
            "text": str(row["text"])[:160],
            "origin": row["origin"],
            "status": row["status"],
            "method": row["method"],
            "note": str(row["note"])[:240],
            "snippet": str(row["snippet"])[:240],
        }
        for row in rows[:limit]
    ]


def _report_id(report: Mapping[str, Any]) -> str:
    payload = "|".join(
        (
            str(report.get("item_id") or report.get("brief_id") or ""),
            str(report.get("verdict") or ""),
            str(report.get("generated_at") or ""),
            json.dumps(report.get("ledger", {}), sort_keys=True)[:400],
        )
    )
    return "ver_" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


# -- storing and reading back ---------------------------------------------


def store_report(conn: sqlite3.Connection, report: Mapping[str, Any]) -> dict[str, Any]:
    """Persist a report. Returns whether the row is new, so a re-run never claims credit."""
    row = _one(
        conn, "SELECT report_id FROM verification_reports WHERE report_id = ?",
        (str(report["report_id"]),),
    )
    if row is not None:
        return {"report_id": str(report["report_id"]), "created": False}
    conn.execute(
        """
        INSERT INTO verification_reports (
            report_id, item_id, brief_id, verdict, ready_for_approval, reason, override_for,
            blockers_json, warnings_json, ledger_json, identifiers_json, corpus_json, summary,
            cost_inr, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
        """,
        (
            str(report["report_id"]),
            str(report.get("item_id") or "") or None,
            str(report.get("brief_id") or "") or None,
            str(report.get("verdict") or ""),
            1 if report.get("ready_for_approval") else 0,
            str(report.get("reason") or ""),
            str(report.get("override_for") or ""),
            json.dumps(report.get("blockers", []), ensure_ascii=False),
            json.dumps(report.get("warnings", []), ensure_ascii=False),
            json.dumps(report.get("ledger", {}), ensure_ascii=False),
            json.dumps(report.get("identifiers", {}), ensure_ascii=False),
            json.dumps(report.get("corpus", {}), ensure_ascii=False),
            _summary_line(report),
            str(report.get("generated_at") or ""),
        ),
    )
    return {"report_id": str(report["report_id"]), "created": True}


def _summary_line(report: Mapping[str, Any]) -> str:
    ident = report.get("identifiers") or {}
    counts = ident.get("status_counts") or {}
    return (
        f"{ident.get('total', 0)} identifier(s): {counts.get('grounded', 0)} grounded,"
        f" {counts.get('weak', 0)} weak, {counts.get('unmatched', 0)} unmatched,"
        f" {counts.get('unchecked', 0)} unchecked;"
        f" {len(report.get('blockers') or [])} blocker(s),"
        f" {len(report.get('warnings') or [])} warning(s)"
    )


def report_for_brief(
    conn: sqlite3.Connection, brief_id: str, *, store: bool = True
) -> dict[str, Any]:
    report = build_report(conn, brief_id=brief_id)
    if store:
        report["stored"] = store_report(conn, report)
    return report


def report_for_item(
    conn: sqlite3.Connection, item_id: str, *, store: bool = True
) -> dict[str, Any]:
    report = build_report(conn, item_id=item_id)
    if store:
        report["stored"] = store_report(conn, report)
    return report


def latest_report(conn: sqlite3.Connection, *, item_id: str = "", brief_id: str = "") -> dict[str, Any] | None:
    """The most recent stored report, decoded — for a panel page that must not recompute."""
    clauses, params = [], []
    if item_id:
        clauses.append("item_id = ?")
        params.append(item_id)
    if brief_id:
        clauses.append("brief_id = ?")
        params.append(brief_id)
    if not clauses:
        return None
    row = conn.execute(
        "SELECT * FROM verification_reports WHERE " + " OR ".join(clauses)
        + " ORDER BY created_at DESC LIMIT 1",
        tuple(params),
    ).fetchone()
    if row is None:
        return None
    report = dict(row)
    for key, default in (
        ("blockers_json", "[]"),
        ("warnings_json", "[]"),
        ("ledger_json", "{}"),
        ("identifiers_json", "{}"),
        ("corpus_json", "{}"),
    ):
        try:
            # ``key[:-5]``, not ``rstrip("_json")``: rstrip removes *characters* from a set, so
            # it turned "blockers_json" into "blocker" and "corpus_json" into "corpu" — the
            # decoded rows landed under names no reader asked for.
            report[key[:-5]] = json.loads(str(report.get(key) or default))
        except (TypeError, ValueError):
            report[key[:-5]] = json.loads(default)
    report["ready_for_approval"] = bool(report.get("ready_for_approval"))
    return report


def render_markdown(report: Mapping[str, Any]) -> str:
    """The report as a reviewer reads it: verdict, blockers, ledger, then the evidence trail."""
    verdict = str(report.get("verdict") or "")
    ready = bool(report.get("ready_for_approval"))
    # ``Verdict: clean`` next to ``Ready for approval: no`` reads like a contradiction, and it is
    # the combination this report exists to produce honestly: the sources contain no invented
    # identifier *and* contain nothing that supports a claim the piece makes. The two lines answer
    # different questions, so the line that could be misread says which one it is answering.
    qualifier = (
        ""
        if ready or verdict != identifiers.VERDICT_CLEAN
        else " — nothing looks invented here; the refusal below is about claims the ledger"
             " cannot tie to a stored source"
    )
    lines = [
        f"# Verification report — {report.get('headline') or report.get('brief_id') or ''}".rstrip(" —"),
        "",
        f"- Generated: {report.get('generated_at', '')}",
        f"- Verdict: **{verdict}**{qualifier}",
        f"- Ready for approval: {'yes' if ready else 'no'}"
        f" — {report.get('reason', '')}",
        *(
            []
            if ready
            else [f"- Override required for: {report.get('override_for') or 'unverified claims'}"]
        ),
        f"- Checked against: {report.get('corpus', {}).get('units', 0)} stored source(s),"
        f" {report.get('corpus', {}).get('chars', 0)} characters",
        "",
    ]
    blockers = list(report.get("blockers") or [])
    lines.append(f"## Blockers ({len(blockers)})")
    lines.append("")
    if not blockers:
        lines.append("None. Nothing in this piece claims an identifier the sources do not carry.")
    for finding in blockers:
        lines.append(f"- **{finding['kind']}** in `{finding['origin']}` — “{finding['text']}”")
        lines.append(f"  - {finding.get('note') or 'not present in the stored sources'}")
    lines.append("")
    warnings = list(report.get("warnings") or [])
    lines.append(f"## Warnings ({len(warnings)})")
    lines.append("")
    if not warnings:
        lines.append("None.")
    for finding in warnings:
        lines.append(f"- {finding.get('message') or finding.get('text') or ''}")
    lines.append("")
    ident = report.get("identifiers") or {}
    lines.append("## Identifiers")
    lines.append("")
    lines.append(f"- Found: {ident.get('total', 0)}")
    lines.append(f"- By kind: {json.dumps(ident.get('counts') or {}, sort_keys=True)}")
    lines.append(f"- By status: {json.dumps(ident.get('status_counts') or {}, sort_keys=True)}")
    lines.append("")
    details = [
        row for row in (report.get("findings") or [])
        if row.get("status") != identifiers.STATUS_GROUNDED
    ][:20]
    if details:
        lines.append("| Status | Kind | Where | Claim | How checked |")
        lines.append("| --- | --- | --- | --- | --- |")
        for row in details:
            lines.append(
                f"| {row['status']} | {row['kind']} | {row['origin']} |"
                f" “{str(row['text']).replace('|', '/')}” | {row.get('method') or '—'} |"
            )
        lines.append("")
    ledger = report.get("ledger") or {}
    lines.append("## Ledger")
    lines.append("")
    lines.append(f"- Claims: {ledger.get('claims', 0)} ({ledger.get('material', 0)} material)")
    lines.append(f"- By status: {json.dumps(ledger.get('by_status') or {}, sort_keys=True)}")
    lines.append(f"- Citations: {ledger.get('citations', 0)}")
    weakest = list(report.get("weakest_claims") or [])
    if weakest:
        lines.append("")
        lines.append("| Status | Kind | Claim |")
        lines.append("| --- | --- | --- |")
        for row in weakest:
            lines.append(
                f"| {row['status']} | {row['kind']} | {str(row['text'])[:110]} |"
            )
    lines.append("")
    lines.append(
        "This report states what this machine's stored sources contain. It cannot confirm that"
        " a citation is real, and an identifier it calls `unmatched` may be entirely correct —"
        " it is a prompt to look, not a verdict on the world."
    )
    lines.append("")
    return "\n".join(lines)
