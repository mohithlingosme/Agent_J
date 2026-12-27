"""Research dossier for a discovered topic: what is known, how sure, and what is still open.

Built from the rows already stored for a topic — the topic row, its source's reliability,
its extracted entities and its score — plus an owner-edited section kept in
``discovered_topics.detail_json["dossier"]`` for contradictions, unresolved questions and
extra primary-source references. Nothing is inferred into a date, a claim or a citation:
a field the database does not carry reads ``""`` and appears in :func:`gaps`.

Primary-source priority: for the legal pillar, statutes, case references and primary
documents sort ahead of secondary reporting; everywhere the reliability tier orders the
list (primary → high → medium → low → unrated). The rule is returned with every entry as
``basis`` so the ordering is explainable rather than mysterious.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from lexbrief.studio import audit
from lexbrief.sysinfo import utc_now

__all__ = [
    "DOCUMENT_TYPES",
    "DOSSIER_PREFIX",
    "build_dossier",
    "update_dossier",
    "gaps",
    "priority_order",
    "document_type_for",
    "LEGAL_PILLAR",
]

LEGAL_PILLAR = "law-public-policy"
DOCUMENT_TYPES = (
    "news_article",
    "primary_document",
    "pdf_document",
    "web_page",
    "manual_entry",
    "",
)
DOSSIER_PREFIX = "dossier:"

#: Lower sorts first. ``primary`` sources win; an unrated source is last, never assumed good.
_RELIABILITY_RANK = {"primary": 0, "high": 1, "medium": 2, "low": 3, "unrated": 4}

_LEGAL_ENTITY_TYPES = ("statute", "case")


def document_type_for(*, source_kind: str, url: str, title: str = "") -> str:
    """Classify the document from what the row actually says; never from a model guess."""
    lower_url = str(url or "").lower()
    if lower_url.split("?")[0].endswith(".pdf"):
        return "pdf_document"
    if any(token in lower_url for token in ("/judgment", "/judgement", "/order", "/notification", "/gazette")):
        return "primary_document"
    kind = str(source_kind or "").lower()
    if kind == "rss":
        return "news_article"
    if kind == "html":
        return "web_page"
    if kind == "manual":
        return "manual_entry"
    return ""


def _row_dict(row: Any) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def _entities(conn: sqlite3.Connection, topic_id: str) -> list[dict[str, str]]:
    rows = conn.execute(
        "SELECT entity_type, name, canonical_name FROM topic_entities"
        " WHERE topic_id = ? ORDER BY entity_type, name",
        (topic_id,),
    ).fetchall()
    return [
        {
            "entity_type": str(row["entity_type"]),
            "name": str(row["name"]),
            "canonical_name": str(row["canonical_name"] or ""),
        }
        for row in rows
    ]


def gaps(dossier: dict[str, Any]) -> list[str]:
    """Open questions the stored data itself raises. Plain strings, no speculation."""
    open_items: list[str] = []
    if not dossier.get("publisher"):
        open_items.append("publisher is not recorded")
    if not dossier.get("dates", {}).get("publication_date_known"):
        open_items.append("publication date is not recorded")
    if not dossier.get("dates", {}).get("event_date_known"):
        open_items.append("original event date is not recorded")
    if not str(dossier.get("summary") or "").strip():
        open_items.append("no summary has been recorded")
    reliability = str((dossier.get("source") or {}).get("reliability") or "unrated")
    if reliability == "unrated":
        open_items.append("source reliability is unrated")
    if not dossier.get("entities"):
        open_items.append("no named entities were extracted")
    if not dossier.get("legal_provisions") and dossier.get("pillar_slug") == LEGAL_PILLAR:
        open_items.append("legal pillar item has no statute or case reference extracted")
    if not dossier.get("score"):
        open_items.append("topic has not been scored")
    return open_items


def priority_order(dossier: dict[str, Any]) -> list[dict[str, Any]]:
    """Order reference entries by primary-source-first rule; returns order + basis."""
    entries: list[dict[str, Any]] = []
    source = dossier.get("source") or {}
    if source:
        entries.append(
            {
                "name": str(source.get("name") or ""),
                "url": str(dossier.get("url") or ""),
                "kind": "source",
                "reliability": str(source.get("reliability") or "unrated"),
                "document_type": str(dossier.get("document_type") or ""),
            }
        )
    for item in dossier.get("primary_sources") or []:
        if isinstance(item, dict) and item.get("name"):
            entries.append(
                {
                    "name": str(item.get("name") or ""),
                    "url": str(item.get("url") or ""),
                    "kind": "primary",
                    "reliability": str(item.get("reliability") or "primary"),
                    "document_type": str(item.get("document_type") or "primary_document"),
                }
            )

    legal_pillar = str(dossier.get("pillar_slug") or "") == LEGAL_PILLAR
    legal_entity = bool(dossier.get("legal_provisions") or dossier.get("case_references"))

    def rank(entry: dict[str, Any]) -> tuple[int, int, str]:
        reliability = _RELIABILITY_RANK.get(entry["reliability"], 4)
        primary_first = 0
        if legal_pillar and (
            entry["kind"] == "primary"
            or entry["document_type"] in ("primary_document", "pdf_document")
            or legal_entity
        ):
            primary_first = 0
        elif entry["kind"] == "primary":
            primary_first = 0
        else:
            primary_first = 1
        return (primary_first, reliability, entry["name"])

    ordered = sorted(entries, key=rank)
    result: list[dict[str, Any]] = []
    for index, entry in enumerate(ordered, start=1):
        if entry["kind"] == "primary" or entry["document_type"] in ("primary_document", "pdf_document"):
            basis = "primary document" + (" on legal pillar" if legal_pillar else "")
        else:
            basis = f"source reliability: {entry['reliability']}"
        result.append({**entry, "rank": index, "basis": basis})
    return result


def build_dossier(conn: sqlite3.Connection, topic_id: str) -> dict[str, Any] | None:
    """Read-only dossier for one topic. Writes nothing; returns ``None`` if unknown."""
    row = conn.execute(
        """
        SELECT t.*, s.name AS source_name, s.kind AS source_kind,
               s.category AS source_category, s.reliability AS source_reliability,
               s.reliability_note AS source_reliability_note, s.url AS source_url
          FROM discovered_topics t
          LEFT JOIN research_sources s ON s.source_id = t.source_id
         WHERE t.topic_id = ?
        """,
        (topic_id,),
    ).fetchone()
    topic = _row_dict(row)
    if topic is None:
        return None
    try:
        detail = json.loads(topic.get("detail_json") or "{}")
    except ValueError:
        detail = {}
    if not isinstance(detail, dict):
        detail = {}
    extra = detail.get("dossier") if isinstance(detail.get("dossier"), dict) else {}

    score_row = conn.execute(
        "SELECT total, editorial_risk, risk_notes, weights_version FROM topic_scores"
        " WHERE topic_id = ?",
        (topic_id,),
    ).fetchone()
    score = (
        {
            "total": float(score_row["total"]),
            "editorial_risk": str(score_row["editorial_risk"]),
            "risk_notes": str(score_row["risk_notes"] or ""),
            "weights_version": str(score_row["weights_version"]),
        }
        if score_row is not None
        else None
    )

    entities = _entities(conn, topic_id)
    source = (
        {
            "source_id": str(topic.get("source_id") or ""),
            "name": str(topic.get("source_name") or ""),
            "kind": str(topic.get("source_kind") or ""),
            "category": str(topic.get("source_category") or ""),
            "reliability": str(topic.get("source_reliability") or "unrated"),
            "reliability_note": str(topic.get("source_reliability_note") or ""),
        }
        if topic.get("source_id")
        else None
    )
    document_type = str(
        extra.get("document_type")
        or document_type_for(
            source_kind=str(topic.get("source_kind") or ""),
            url=str(topic.get("url") or ""),
            title=str(topic.get("title") or ""),
        )
    )
    dossier: dict[str, Any] = {
        "topic_id": str(topic["topic_id"]),
        "title": str(topic.get("title") or ""),
        "url": str(topic.get("url") or ""),
        "canonical_url": str(topic.get("canonical_url") or ""),
        "summary": str(topic.get("summary") or ""),
        "publisher": str(topic.get("publisher") or ""),
        "pillar_slug": str(topic.get("pillar_slug") or ""),
        "status": str(topic.get("status") or ""),
        "document_type": document_type,
        "dates": {
            "published_at": str(topic.get("published_at") or ""),
            "event_date": str(topic.get("event_date") or ""),
            "retrieved_at": str(topic.get("retrieved_at") or ""),
            "publication_date_known": bool(topic.get("published_at")),
            "event_date_known": bool(topic.get("event_date")),
        },
        "source": source,
        "entities": entities,
        "legal_provisions": [
            entity["name"] for entity in entities if entity["entity_type"] == "statute"
        ],
        "case_references": [
            entity["name"] for entity in entities if entity["entity_type"] == "case"
        ],
        "contradictions": [
            str(item) for item in (extra.get("contradictions") or []) if str(item).strip()
        ],
        "unresolved_questions": [
            str(item) for item in (extra.get("unresolved_questions") or []) if str(item).strip()
        ],
        "primary_sources": [
            dict(item)
            for item in (extra.get("primary_sources") or [])
            if isinstance(item, dict) and item.get("name")
        ],
        "notes": str(extra.get("notes") or ""),
        "score": score,
        "updated_at": str(extra.get("updated_at") or ""),
        "updated_by": str(extra.get("updated_by") or ""),
    }
    dossier["gaps"] = gaps(dossier)
    dossier["priority_order"] = priority_order(dossier)
    return dossier


def _str_list(value: Any, field: str, *, limit: int = 50) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{field} must be a list of strings")
    cleaned: list[str] = []
    for item in value:
        text = str(item or "").strip()
        if not text:
            continue
        if len(text) > 500:
            raise ValueError(f"{field} entry is longer than 500 characters")
        cleaned.append(text)
    if len(cleaned) > limit:
        raise ValueError(f"{field} accepts at most {limit} entries")
    return cleaned


def update_dossier(
    conn: sqlite3.Connection,
    topic_id: str,
    *,
    contradictions: Any = None,
    unresolved_questions: Any = None,
    primary_sources: Any = None,
    document_type: str | None = None,
    notes: str | None = None,
    actor: str = "owner",
) -> dict[str, Any]:
    """Owner-edited dossier section, stored in ``detail_json["dossier"]``; audited.

    Arguments left as ``None`` keep their stored value; passing an empty list clears.
    """
    row = conn.execute(
        "SELECT topic_id, detail_json FROM discovered_topics WHERE topic_id = ?",
        (topic_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"no topic {topic_id}")
    try:
        detail = json.loads(row["detail_json"] or "{}")
    except ValueError:
        detail = {}
    if not isinstance(detail, dict):
        detail = {}
    extra = dict(detail.get("dossier") or {}) if isinstance(detail.get("dossier"), dict) else {}

    if contradictions is not None:
        extra["contradictions"] = _str_list(contradictions, "contradictions")
    if unresolved_questions is not None:
        extra["unresolved_questions"] = _str_list(unresolved_questions, "unresolved_questions")
    if primary_sources is not None:
        if not isinstance(primary_sources, list):
            raise ValueError("primary_sources must be a list")
        cleaned_sources: list[dict[str, str]] = []
        for item in primary_sources:
            if not isinstance(item, dict) or not str(item.get("name") or "").strip():
                raise ValueError("each primary source needs a name")
            url = str(item.get("url") or "").strip()
            if len(url) > 2048:
                raise ValueError("primary source URL is too long")
            cleaned_sources.append(
                {
                    "name": str(item.get("name")).strip()[:200],
                    "url": url,
                    "document_type": str(item.get("document_type") or "primary_document")[:40],
                    "reliability": str(item.get("reliability") or "primary")[:20],
                }
            )
        extra["primary_sources"] = cleaned_sources[:25]
    if document_type is not None:
        value = str(document_type or "").strip()
        if value and value not in DOCUMENT_TYPES:
            raise ValueError(f"unknown document type {value!r}")
        if value:
            extra["document_type"] = value
        else:
            extra.pop("document_type", None)
    if notes is not None:
        text = str(notes).strip()
        if len(text) > 2000:
            raise ValueError("notes are limited to 2000 characters")
        extra["notes"] = text

    now = utc_now()
    extra["updated_at"] = now
    extra["updated_by"] = str(actor or "owner")
    detail["dossier"] = extra
    conn.execute(
        "UPDATE discovered_topics SET detail_json = ?, updated_at = ? WHERE topic_id = ?",
        (json.dumps(detail, ensure_ascii=False, sort_keys=True), now, topic_id),
    )
    audit.record(
        conn,
        "research.topic.dossier_updated",
        actor=actor,
        entity_type="discovered_topic",
        entity_id=topic_id,
        detail={
            "contradictions": len(extra.get("contradictions") or []),
            "unresolved_questions": len(extra.get("unresolved_questions") or []),
            "primary_sources": len(extra.get("primary_sources") or []),
            "document_type": extra.get("document_type", ""),
        },
    )
    return build_dossier(conn, topic_id) or {}
