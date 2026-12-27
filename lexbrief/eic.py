"""EIC — structured editorial brief and channel-native adaptations (R5, spec §9.2–§9.4).

The Editor-in-Chief step turns a dossier and the structured expert reports into one
editorial brief with the fields §9.2 asks for — audience (with its basis), angle, thesis,
key claims, limitations and desired outcome — and then produces channel-native derivatives
that share one parent content item.

Deterministic and offline: no model call is made, every claim carries the evidence ids and
expert report ids behind it, and a disagreement that no authority rule could settle stays
visible as a disputed claim and an unresolved issue rather than being smoothed into the
thesis. The brief is stored as a content item (kind ``brief``) whose versions live in the
same immutable ledger as every other brief, so regenerating over changed evidence appends
a new version and leaves the earlier one intact; the new brief row records ``supersedes``.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

from lexbrief import experts
from lexbrief.content import lifecycle
from lexbrief.content.items import KIND_BRIEF, ContentError, ContentStore
from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import dossier as dossier_module
from lexbrief.studio import formats, scripts
from lexbrief.studio.audit import record as audit_record
from lexbrief.sysinfo import utc_now

__all__ = [
    "DEFAULT_PLATFORM_REQUIREMENTS",
    "BRIEF_STATUSES",
    "EicError",
    "synthesize_brief",
    "get_brief",
    "list_briefs",
    "generate_adaptations",
    "get_adaptation",
    "list_adaptations",
    "run_editorial_pipeline",
]

#: Channel formats a pipeline run drafts unless the caller asks for others.
DEFAULT_PLATFORM_REQUIREMENTS: tuple[str, ...] = ("website_article", "linkedin_post", "x_thread")

BRIEF_STATUSES: tuple[str, ...] = ("draft", "needs_review", "ready", "withdrawn")

PROMPT_VERSION = "eic-v1"


class EicError(ValueError):
    """Raised when an editorial brief or adaptation request breaks the contract."""


def _loads(raw: Any, default: Any) -> Any:
    if isinstance(raw, (list, dict)):
        return raw
    try:
        value = json.loads(str(raw)) if raw not in (None, "") else default
    except ValueError:
        return default
    return value if isinstance(value, type(default)) else default


def _digest(value: Any) -> str:
    material = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _dossier_id_for(dossier: dict[str, Any]) -> str:
    explicit = str(dossier.get("dossier_id") or dossier.get("topic_id") or "").strip()
    if explicit:
        return explicit
    title = str(dossier.get("title") or "").strip()
    url = str(dossier.get("url") or "").strip()
    if title or url:
        return deterministic_id("dsr", "dossier", title, url)
    raise EicError("dossier needs a topic_id, dossier_id, title or url")


def _parent_item_id(dossier_id: str) -> str:
    return deterministic_id("itm", "eic_brief", dossier_id)


def _claims_from_reports(
    reports: list[dict[str, Any]], conflicts: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Aggregate expert findings into claims; a disagreement is never averaged away."""
    conflict_by_claim: dict[str, dict[str, Any]] = {}
    for conflict in conflicts:
        key = str(conflict.get("claim_key") or "").strip()
        if key and key not in conflict_by_claim:
            conflict_by_claim[key] = conflict

    by_claim: dict[str, dict[str, Any]] = {}
    for report in reports:
        if str(report.get("status") or "") != "ok":
            continue
        report_id = str(report.get("report_id") or "")
        profile_key = str(report.get("profile_key") or "")
        for finding in report.get("findings") or []:
            if not isinstance(finding, dict):
                continue
            claim_key = str(finding.get("claim_key") or "").strip()
            if not claim_key:
                continue
            entry = by_claim.setdefault(
                claim_key,
                {
                    "claim_key": claim_key,
                    "statement": str(finding.get("statement") or claim_key),
                    "supporting": [],
                    "opposing": [],
                    "evidence_ids": set(),
                    "report_ids": set(),
                    "experts": set(),
                    "confidences": [],
                },
            )
            stance = str(finding.get("stance") or "neutral")
            if stance == "neutral":
                continue
            bucket = "supporting" if stance == "supports" else "opposing"
            entry[bucket].append(profile_key)
            for evidence_id in finding.get("evidence_ids") or []:
                entry["evidence_ids"].add(str(evidence_id))
            if report_id:
                entry["report_ids"].add(report_id)
            if profile_key:
                entry["experts"].add(profile_key)
            entry["confidences"].append(float(finding.get("confidence") or 0.0))

    claims: list[dict[str, Any]] = []
    for claim_key in sorted(by_claim):
        entry = by_claim[claim_key]
        supporting = sorted(set(entry["supporting"]))
        opposing = sorted(set(entry["opposing"]))
        conflict = conflict_by_claim.get(claim_key)
        resolution = ""
        resolved_by = ""
        if conflict is not None and str(conflict.get("status")) == "resolved":
            status = "settled"
            resolution = str(conflict.get("resolution") or "")
            resolved_by = str(conflict.get("resolved_by") or "")
        elif supporting and opposing:
            status = "disputed"
        elif supporting:
            status = "settled"
        else:
            status = "disputed"
        confidence = (
            round(sum(entry["confidences"]) / len(entry["confidences"]), 4)
            if entry["confidences"]
            else 0.0
        )
        claim = {
            "claim_key": claim_key,
            "statement": entry["statement"],
            "status": status,
            "supporting_experts": supporting,
            "opposing_experts": opposing,
            "evidence_ids": sorted(entry["evidence_ids"]),
            "report_ids": sorted(entry["report_ids"]),
            "experts": sorted(entry["experts"]),
            "confidence": confidence,
        }
        if conflict is not None:
            claim["conflict_id"] = str(conflict.get("conflict_id") or "")
        if resolution:
            claim["resolution"] = resolution
            claim["resolved_by"] = resolved_by
        claims.append(claim)
    return claims


def _unique(values: list[str], limit: int = 40) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
        if len(out) >= limit:
            break
    return out


def _brief_text(
    dossier: dict[str, Any],
    claims: list[dict[str, Any]],
    limitations: list[str],
    unresolved: list[str],
    thesis: str,
    angle: str,
    desired_outcome: str,
) -> dict[str, Any]:
    title = str(dossier.get("title") or "").strip() or "Untitled dossier"
    summary = str(dossier.get("summary") or "").strip()
    settled = [c for c in claims if c["status"] == "settled"]
    disputed = [c for c in claims if c["status"] == "disputed"]
    headline = title[:200]
    lead = (
        f"Editorial brief from {len(claims)} claim(s) across the expert reports:"
        f" {len(settled)} settled, {len(disputed)} disputed, {len(unresolved)} unresolved issue(s)."
    )
    if thesis:
        lead = thesis[:600]
    what_happened = summary or (
        str(settled[0]["statement"]) if settled else "No summary is recorded in the dossier."
    )[:4000]
    lines: list[str] = []
    for claim in claims:
        marker = claim["status"].upper()
        line = f"[{marker}] {claim['claim_key']}: {claim['statement']}"
        if claim.get("resolution"):
            line += f" (resolved: {claim['resolution']})"
        lines.append(line)
    if not lines:
        lines.append("No evidenced claims are available; the brief records the limitations only.")
    body = "\n".join(lines)[:20000]
    why = (
        desired_outcome
        or angle
        or (
            f"This brief rests on {len(claims)} evidenced claim(s); {len(unresolved)} open"
            " issue(s) and all recorded gaps are listed as caveats so the draft does not"
            " overstate the record."
        )
    )[:2000]
    key_points = [f"{c['statement']} ({c['status']})" for c in claims][:20]
    caveats = list(limitations)[:20]
    evidence_ids = sorted({eid for c in claims for eid in c["evidence_ids"]})
    return {
        "headline": headline,
        "lead": lead,
        "what_happened": what_happened,
        "body": body,
        "why_it_matters": why,
        "key_points": key_points,
        "caveats": caveats,
        "source_article_ids": evidence_ids,
    }


def synthesize_brief(
    connection: sqlite3.Connection,
    dossier: dict[str, Any],
    *,
    expert_reports: list[dict[str, Any]] | None = None,
    conflicts: list[dict[str, Any]] | None = None,
    audience: str = "",
    angle: str = "",
    thesis: str = "",
    desired_outcome: str = "",
    platforms: list[str] | None = None,
    now: str | None = None,
    actor: str = "owner",
) -> dict[str, Any]:
    """Build and store the EIC structured brief over the dossier and its expert reports.

    When ``expert_reports`` is omitted the expert analysis runs first. The same inputs
    produce the same ``brief_id``; re-running is idempotent and adds no content version.
    """
    if not isinstance(dossier, dict):
        raise EicError("dossier must be an object")
    dossier_id = _dossier_id_for(dossier)
    topic_id = str(dossier.get("topic_id") or "")
    stamp = now or utc_now()
    if expert_reports is None or conflicts is None:
        analysis = experts.run_expert_analysis(connection, dossier, now=stamp, actor=actor)
        if expert_reports is None:
            expert_reports = list(analysis["reports"])
        if conflicts is None:
            conflicts = list(analysis["conflicts"])
    platform_list = list(platforms) if platforms is not None else list(DEFAULT_PLATFORM_REQUIREMENTS)
    for fmt in platform_list:
        if str(fmt) not in formats.FORMATS:
            raise EicError(f"unknown platform format {fmt!r}")

    claims = _claims_from_reports(expert_reports, conflicts)
    ok_reports = [r for r in expert_reports if str(r.get("status") or "") == "ok"]

    limitations: list[str] = []
    for gap in dossier.get("gaps") or []:
        limitations.append(f"Dossier gap: {gap}")
    unresolved_issues: list[str] = []
    for conflict in conflicts:
        if str(conflict.get("status")) == "unresolved":
            unresolved_issues.append(
                str(conflict.get("statement") or f"Unresolved disagreement on {conflict.get('claim_key')}")
            )
    for question in dossier.get("unresolved_questions") or []:
        unresolved_issues.append(str(question))
    for contradiction in dossier.get("contradictions") or []:
        unresolved_issues.append(f"Contradiction on record: {contradiction}")
    for report in expert_reports:
        for limitation in report.get("limitations") or []:
            if str(limitation).startswith("dossier gap:"):
                continue
            limitations.append(f"{report.get('profile_key')}: {limitation}")
    for conflict in conflicts:
        if str(conflict.get("status")) == "unresolved":
            limitations.append(f"Unresolved expert disagreement: {conflict.get('claim_key')}")
    if not ok_reports:
        limitations.append("No expert report returned status ok for this dossier.")
    limitations = _unique(limitations)
    unresolved_issues = _unique(unresolved_issues)

    evidence_refs = sorted(
        {str(eid) for report in expert_reports for eid in (report.get("evidence_refs") or [])}
    )
    report_ids = sorted({str(r.get("report_id") or "") for r in expert_reports} - {""})
    conflict_ids = sorted({str(c.get("conflict_id") or "") for c in conflicts} - {""})

    expert_basis = (
        f"{len(ok_reports)} expert report(s), {len(evidence_refs)} evidence reference(s),"
        f" {len(claims)} claim(s), {len(unresolved_issues)} unresolved issue(s)"
    )
    audience_text = str(audience or "").strip()
    audience_basis = (
        f"Owner-supplied audience; basis: {expert_basis}"
        if audience_text
        else f"Default editorial audience; basis: {expert_basis}"
    )

    material = {
        "dossier_id": dossier_id,
        "reports": [
            {
                "report_id": str(r.get("report_id") or ""),
                "profile_key": str(r.get("profile_key") or ""),
                "status": str(r.get("status") or ""),
                "confidence": float(r.get("confidence") or 0.0),
                "evidence_refs": sorted(str(e) for e in (r.get("evidence_refs") or [])),
                "findings": [
                    {
                        "claim_key": str(f.get("claim_key") or ""),
                        "stance": str(f.get("stance") or ""),
                        "evidence_ids": sorted(str(e) for e in (f.get("evidence_ids") or [])),
                        "confidence": float(f.get("confidence") or 0.0),
                    }
                    for f in (r.get("findings") or [])
                    if isinstance(f, dict)
                ],
            }
            for r in sorted(expert_reports, key=lambda item: str(item.get("profile_key") or ""))
        ],
        "conflicts": [
            {
                "conflict_id": str(c.get("conflict_id") or ""),
                "claim_key": str(c.get("claim_key") or ""),
                "status": str(c.get("status") or ""),
                "resolution": str(c.get("resolution") or ""),
            }
            for c in sorted(conflicts, key=lambda item: str(item.get("conflict_id") or ""))
        ],
        "audience": audience_text,
        "angle": str(angle or ""),
        "thesis": str(thesis or ""),
        "desired_outcome": str(desired_outcome or ""),
        "platforms": platform_list,
    }
    input_digest = _digest(material)
    brief_id = deterministic_id("ebrf", dossier_id, input_digest)

    existing = connection.execute(
        "SELECT brief_id FROM editorial_briefs WHERE brief_id = ?", (brief_id,)
    ).fetchone()
    if existing is not None:
        stored = get_brief(connection, brief_id) or {}
        stored["created"] = False
        return stored

    prior_row = connection.execute(
        "SELECT brief_id FROM editorial_briefs WHERE dossier_id = ?"
        " ORDER BY created_at DESC, brief_id DESC LIMIT 1",
        (dossier_id,),
    ).fetchone()
    supersedes = str(prior_row["brief_id"]) if prior_row is not None else ""

    text_fields = _brief_text(
        dossier, claims, limitations, unresolved_issues, thesis, angle, desired_outcome
    )
    parent_item_id = _parent_item_id(dossier_id)
    store = ContentStore(connection)
    parent_item = store.get(parent_item_id)
    if parent_item is None:
        store.create(
            kind=KIND_BRIEF,
            domain=str(dossier.get("pillar_slug") or ""),
            title=text_fields["headline"],
            state=lifecycle.DRAFTING,
            item_id=parent_item_id,
            reason=f"editorial brief synthesized for dossier {dossier_id}",
            actor=actor,
        )
    try:
        content_version = store.add_version(
            parent_item_id,
            author="agent",
            model="",
            prompt_version=PROMPT_VERSION,
            headline=text_fields["headline"],
            lead=text_fields["lead"],
            what_happened=text_fields["what_happened"],
            body=text_fields["body"],
            why_it_matters=text_fields["why_it_matters"],
            key_points_json=text_fields["key_points"],
            caveats_json=text_fields["caveats"],
            source_article_ids_json=text_fields["source_article_ids"],
        )
    except ContentError as exc:
        raise EicError(str(exc)) from exc

    status = (
        "needs_review"
        if any(str(c.get("status")) == "unresolved" for c in conflicts)
        else "draft"
    )
    payload = {
        "brief_id": brief_id,
        "dossier_id": dossier_id,
        "claims": claims,
        "text": text_fields,
        "audience": audience_text,
        "audience_basis": audience_basis,
        "angle": str(angle or ""),
        "thesis": str(thesis or ""),
        "desired_outcome": str(desired_outcome or ""),
    }
    connection.execute(
        """
        INSERT INTO editorial_briefs (
            brief_id, dossier_id, topic_id, status, audience, audience_basis, angle,
            thesis, desired_outcome, pillar_slug, key_claims_json, limitations_json,
            unresolved_issues_json, platform_requirements_json, expert_report_ids_json,
            conflict_ids_json, evidence_refs_json, content_item_id, content_version,
            prompt_version, model_calls, supersedes, brief_json, input_digest,
            created_at, created_by
        ) VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
        )
        """,
        (
            brief_id,
            dossier_id,
            topic_id,
            status,
            audience_text,
            audience_basis,
            str(angle or ""),
            str(thesis or ""),
            str(desired_outcome or ""),
            str(dossier.get("pillar_slug") or ""),
            json.dumps(claims, ensure_ascii=False, sort_keys=True),
            json.dumps(limitations, ensure_ascii=False),
            json.dumps(unresolved_issues, ensure_ascii=False),
            json.dumps(platform_list, ensure_ascii=False),
            json.dumps(report_ids, ensure_ascii=False),
            json.dumps(conflict_ids, ensure_ascii=False),
            json.dumps(evidence_refs, ensure_ascii=False),
            parent_item_id,
            int(content_version),
            PROMPT_VERSION,
            0,
            supersedes,
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            input_digest,
            stamp,
            actor,
        ),
    )
    connection.commit()
    audit_record(
        connection,
        "editorial.brief_synthesized",
        actor=actor,
        entity_type="editorial_brief",
        entity_id=brief_id,
        detail={
            "dossier_id": dossier_id,
            "claims": len(claims),
            "disputed": sum(1 for c in claims if c["status"] == "disputed"),
            "unresolved_issues": len(unresolved_issues),
            "evidence_refs": len(evidence_refs),
            "content_item_id": parent_item_id,
            "content_version": int(content_version),
            "supersedes": supersedes,
            "model_calls": 0,
        },
    )
    if connection.in_transaction:
        connection.commit()
    stored = get_brief(connection, brief_id) or {}
    stored["created"] = True
    return stored


def _hydrate_brief(row: Any) -> dict[str, Any]:
    data = dict(row)
    for column, key, default in (
        ("key_claims_json", "key_claims", []),
        ("limitations_json", "limitations", []),
        ("unresolved_issues_json", "unresolved_issues", []),
        ("platform_requirements_json", "platform_requirements", []),
        ("expert_report_ids_json", "expert_report_ids", []),
        ("conflict_ids_json", "conflict_ids", []),
        ("evidence_refs_json", "evidence_refs", []),
    ):
        data[key] = _loads(data.pop(column, None), default)
    payload = _loads(data.pop("brief_json", None), {})
    data["payload"] = payload
    data["text"] = payload.get("text") if isinstance(payload.get("text"), dict) else {}
    data["claims"] = data["key_claims"]
    return data


def get_brief(connection: sqlite3.Connection, brief_id: str) -> dict[str, Any] | None:
    row = connection.execute(
        "SELECT * FROM editorial_briefs WHERE brief_id = ?", (str(brief_id or ""),)
    ).fetchone()
    return _hydrate_brief(row) if row is not None else None


def list_briefs(connection: sqlite3.Connection, dossier_id: str = "") -> list[dict[str, Any]]:
    if dossier_id:
        rows = connection.execute(
            "SELECT * FROM editorial_briefs WHERE dossier_id = ?"
            " ORDER BY created_at DESC, brief_id DESC",
            (str(dossier_id),),
        ).fetchall()
    else:
        rows = connection.execute(
            "SELECT * FROM editorial_briefs ORDER BY created_at DESC, brief_id DESC"
        ).fetchall()
    return [_hydrate_brief(row) for row in rows]


def _parent_version_content(store: ContentStore, item_id: str, version: int) -> dict[str, Any]:
    versions = store.versions(item_id)
    for row in versions:
        if int(row.get("version") or 0) == int(version):
            return row
    if versions:
        return versions[-1]
    raise EicError(f"brief content item {item_id} has no stored version")


def generate_adaptations(
    connection: sqlite3.Connection,
    brief_id: str,
    *,
    formats_list: list[str] | tuple[str, ...] | None = None,
    dossier: dict[str, Any] | None = None,
    topic_id: str = "",
    actor: str = "owner",
    now: str | None = None,
) -> dict[str, Any]:
    """Generate channel-native derivatives from one brief; all share the parent content item."""
    brief = get_brief(connection, brief_id)
    if brief is None:
        raise EicError(f"no editorial brief {str(brief_id or '').strip()!r}")
    claims = list(brief.get("claims") or [])
    thesis = str(brief.get("thesis") or "").strip()
    if not claims and not thesis:
        raise EicError(
            "the editorial brief has no evidenced claims and no thesis; refusing to draft"
            " channel adaptations from unsupported content"
        )
    fmt_list = [
        str(fmt).strip()
        for fmt in (formats_list if formats_list is not None else brief.get("platform_requirements") or DEFAULT_PLATFORM_REQUIREMENTS)
        if str(fmt).strip()
    ]
    if not fmt_list:
        raise EicError("no channel format was requested")
    for fmt in fmt_list:
        if fmt not in formats.FORMATS:
            raise EicError(f"unknown format {fmt!r}; expected one of {', '.join(formats.FORMATS)}")
    stamp = now or utc_now()
    parent_item_id = str(brief.get("content_item_id") or "")
    parent_version = int(brief.get("content_version") or 0)
    store = ContentStore(connection)
    parent_item = store.get(parent_item_id)
    if parent_item is None:
        raise EicError(f"parent content item {parent_item_id!r} for brief {brief_id} is missing")
    parent_content = _parent_version_content(store, parent_item_id, parent_version)
    brief_content = {
        "headline": str(parent_content.get("headline") or ""),
        "lead": str(parent_content.get("lead") or ""),
        "what_happened": str(parent_content.get("what_happened") or ""),
        "body": str(parent_content.get("body") or ""),
        "why_it_matters": str(parent_content.get("why_it_matters") or ""),
        "key_points": list(parent_content.get("key_points") or []),
        "caveats": list(parent_content.get("caveats") or []),
    }
    clean_topic = str(topic_id or brief.get("topic_id") or "").strip()
    if dossier is None and clean_topic:
        dossier = dossier_module.build_dossier(connection, clean_topic)
    evidence_refs = [str(eid) for eid in (brief.get("evidence_refs") or [])]
    pillar = str(brief.get("pillar_slug") or "")

    rows: list[dict[str, Any]] = []
    for fmt in fmt_list:
        try:
            payload = formats.generate_draft(fmt, brief_content, dossier)
            text = formats.render_draft(fmt, payload)
        except formats.FormatError as exc:
            raise EicError(str(exc)) from exc
        derivative_item_id = scripts.script_item_id(parent_item_id, fmt)
        adaptation_id = deterministic_id("xadp", brief_id, fmt)
        existing_row = connection.execute(
            "SELECT * FROM editorial_adaptations WHERE adaptation_id = ?", (adaptation_id,)
        ).fetchone()
        existing = _hydrate_adaptation(existing_row) if existing_row is not None else None
        if (
            existing is not None
            and int(existing.get("parent_version") or 0) == parent_version
            and str(existing.get("derivative_item_id") or "") == derivative_item_id
            and isinstance(existing.get("payload"), dict)
            and existing["payload"].get("payload") == payload
        ):
            # Same brief version, same rendered draft: nothing changed, so no new version.
            rows.append(existing)
            continue
        envelope = {
            "format": fmt,
            "payload": payload,
            "generated_from": {
                "brief_item_id": parent_item_id,
                "brief_version": parent_version,
                "brief_brief_id": brief_id,
                "editorial_brief_id": brief_id,
                "topic_id": clean_topic,
                "campaign_id": "",
            },
            "origin": "generated",
            "generator": scripts.GENERATOR,
            "edit": None,
        }
        fields = scripts._summary_fields(fmt, payload, text, brief_content)
        fields["what_happened"] = json.dumps(envelope, ensure_ascii=False, sort_keys=True)
        try:
            if store.get(derivative_item_id) is None:
                store.create(
                    kind=scripts.KIND_FOR_FORMAT[fmt],
                    domain=pillar,
                    title=scripts._item_title(fmt, payload, brief_content),
                    state=lifecycle.DRAFTING,
                    item_id=derivative_item_id,
                    reason=f"adaptation generated from editorial brief {brief_id} by {scripts.GENERATOR}",
                    actor=actor,
                )
            version_number = store.add_version(
                derivative_item_id,
                author="agent",
                model="",
                prompt_version=scripts.PROMPT_PREFIX + fmt,
                **fields,
            )
        except ContentError as exc:
            raise EicError(str(exc)) from exc

        adaptation_payload = {
            "format": fmt,
            "platform": formats.PLATFORM_FOR_FORMAT.get(fmt, ""),
            "payload": payload,
            "generated_from": envelope["generated_from"],
            "chars": len(text),
            "words": len(text.split()),
        }
        if existing is None:
            connection.execute(
                """
                INSERT INTO editorial_adaptations (
                    adaptation_id, brief_id, parent_item_id, parent_version,
                    derivative_item_id, version_number, format, platform, status,
                    chars, words, evidence_refs_json, adaptation_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?, ?, ?, ?, ?)
                """,
                (
                    adaptation_id,
                    brief_id,
                    parent_item_id,
                    parent_version,
                    derivative_item_id,
                    int(version_number),
                    fmt,
                    formats.PLATFORM_FOR_FORMAT.get(fmt, ""),
                    len(text),
                    len(text.split()),
                    json.dumps(evidence_refs, ensure_ascii=False),
                    json.dumps(adaptation_payload, ensure_ascii=False, sort_keys=True),
                    stamp,
                    stamp,
                ),
            )
        else:
            connection.execute(
                """
                UPDATE editorial_adaptations SET
                    parent_item_id = ?, parent_version = ?, derivative_item_id = ?,
                    version_number = ?, platform = ?, status = 'draft', chars = ?,
                    words = ?, evidence_refs_json = ?, adaptation_json = ?, updated_at = ?
                WHERE adaptation_id = ?
                """,
                (
                    parent_item_id,
                    parent_version,
                    derivative_item_id,
                    int(version_number),
                    formats.PLATFORM_FOR_FORMAT.get(fmt, ""),
                    len(text),
                    len(text.split()),
                    json.dumps(evidence_refs, ensure_ascii=False),
                    json.dumps(adaptation_payload, ensure_ascii=False, sort_keys=True),
                    stamp,
                    adaptation_id,
                ),
            )
        rows.append(
            {
                "adaptation_id": adaptation_id,
                "brief_id": brief_id,
                "parent_item_id": parent_item_id,
                "parent_version": parent_version,
                "derivative_item_id": derivative_item_id,
                "version_number": int(version_number),
                "format": fmt,
                "platform": formats.PLATFORM_FOR_FORMAT.get(fmt, ""),
                "status": "draft",
                "chars": len(text),
                "words": len(text.split()),
                "evidence_refs": evidence_refs,
                "payload": adaptation_payload,
                "created_at": stamp,
                "updated_at": stamp,
            }
        )
    connection.commit()
    audit_record(
        connection,
        "editorial.adaptations_generated",
        actor=actor,
        entity_type="editorial_brief",
        entity_id=brief_id,
        detail={
            "formats": fmt_list,
            "count": len(rows),
            "parent_item_id": parent_item_id,
            "parent_version": parent_version,
            "derivative_items": [row["derivative_item_id"] for row in rows],
            "model_calls": 0,
        },
    )
    if connection.in_transaction:
        connection.commit()
    return {
        "brief_id": brief_id,
        "parent_item_id": parent_item_id,
        "parent_version": parent_version,
        "adaptations": rows,
        "model_calls": 0,
        "network_calls": 0,
    }


def _hydrate_adaptation(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["evidence_refs"] = _loads(data.pop("evidence_refs_json", None), [])
    payload = _loads(data.pop("adaptation_json", None), {})
    data["payload"] = payload
    return data


def get_adaptation(connection: sqlite3.Connection, adaptation_id: str) -> dict[str, Any] | None:
    row = connection.execute(
        "SELECT * FROM editorial_adaptations WHERE adaptation_id = ?",
        (str(adaptation_id or ""),),
    ).fetchone()
    return _hydrate_adaptation(row) if row is not None else None


def list_adaptations(connection: sqlite3.Connection, brief_id: str = "") -> list[dict[str, Any]]:
    if brief_id:
        rows = connection.execute(
            "SELECT * FROM editorial_adaptations WHERE brief_id = ?"
            " ORDER BY format, adaptation_id",
            (str(brief_id),),
        ).fetchall()
    else:
        rows = connection.execute(
            "SELECT * FROM editorial_adaptations ORDER BY brief_id, format, adaptation_id"
        ).fetchall()
    return [_hydrate_adaptation(row) for row in rows]


def run_editorial_pipeline(
    connection: sqlite3.Connection,
    dossier: dict[str, Any],
    *,
    selected: list[str] | None = None,
    audience: str = "",
    angle: str = "",
    thesis: str = "",
    desired_outcome: str = "",
    platforms: list[str] | None = None,
    formats_list: list[str] | None = None,
    parallel: bool = True,
    max_workers: int | None = None,
    now: str | None = None,
    actor: str = "owner",
) -> dict[str, Any]:
    """Dossier -> selected experts in parallel -> reconciled -> EIC brief -> channel drafts."""
    stamp = now or utc_now()
    analysis = experts.run_expert_analysis(
        connection,
        dossier,
        selected=selected,
        parallel=parallel,
        max_workers=max_workers,
        now=stamp,
        actor=actor,
    )
    brief = synthesize_brief(
        connection,
        dossier,
        expert_reports=analysis["reports"],
        conflicts=analysis["conflicts"],
        audience=audience,
        angle=angle,
        thesis=thesis,
        desired_outcome=desired_outcome,
        platforms=platforms,
        now=stamp,
        actor=actor,
    )
    adaptations: dict[str, Any] | None = None
    refused = ""
    try:
        adaptations = generate_adaptations(
            connection,
            brief["brief_id"],
            formats_list=formats_list,
            dossier=dossier,
            actor=actor,
            now=stamp,
        )
    except EicError as exc:
        refused = str(exc)
    return {
        "experts": analysis,
        "brief": brief,
        "adaptations": adaptations,
        "adaptations_refused": refused,
        "model_calls": 0,
        "network_calls": 0,
    }
