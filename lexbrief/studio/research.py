"""Research intelligence: DB-backed sources, SSRF-guarded discovery, dedupe, entities.

Phase 2 (MB2-01 / 03 / 04-lite / 05 backend). The thirteen existing publishers in
``lexbrief.scraper.registry`` are the default source list; :func:`seed_sources` copies
them into ``research_sources`` once, and the owner can then add, edit or disable
sources. Discovery records each article as a ``discovered_topics`` row with the
publication date and the event date kept in **separate** columns, deduplicates by
canonical URL hash and by normalised content hash, extracts named entities into
``topic_entities`` and scores the topic through :mod:`lexbrief.studio.scoring`.

External text is untrusted data: this module only extracts names, dates and hashes.
It never executes, follows or evaluates instructions found in fetched material.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import audit, netguard, scoring
from lexbrief.sysinfo import utc_now

SOURCE_KINDS: tuple[str, ...] = ("rss", "html", "manual")
RELIABILITIES: tuple[str, ...] = ("primary", "high", "medium", "low", "unrated")
TOPIC_STATUSES: tuple[str, ...] = ("discovered", "saved", "rejected", "on_hold", "researching")
DECISION_STATUS: dict[str, str] = {
    "save": "saved",
    "reject": "rejected",
    "hold": "on_hold",
    "send_to_research": "researching",
}
DOMAIN_PILLAR: dict[str, str] = {
    "law": "law-public-policy",
    "ai": "ai-technology",
    "technology": "ai-technology",
    "business": "business-finance",
    "finance": "business-finance",
    "automobiles": "automobiles-mobility",
}
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
_TRACKING_PARAMS = frozenset({"fbclid", "gclid", "mc_cid", "mc_eid", "ref", "ref_src"})

# -- entity extraction (deterministic, conservative heuristics) --------------

_ORG_GAZETTEER = (
    "Supreme Court", "High Court", "Delhi High Court", "Bombay High Court",
    "Madras High Court", "Calcutta High Court", "Karnataka High Court",
    "Reserve Bank of India", "Securities and Exchange Board of India", "SEBI",
    "RBI", "Parliament", "Lok Sabha", "Rajya Sabha", "Election Commission of India",
    "Telecom Regulatory Authority of India", "TRAI", "Competition Commission of India",
    "Insurance Regulatory and Development Authority of India", "IRDAI",
    "Ministry of Finance", "Ministry of Corporate Affairs", "Ministry of Electronics and Information Technology",
    "MeitY", "NITI Aayog", "Central Bureau of Investigation", "CBI",
    "Enforcement Directorate", "National Company Law Tribunal", "NCLT",
    "National Green Tribunal", "Appellate Tribunal for Electricity",
    "World Trade Organization", "World Bank", "International Monetary Fund",
    "United Nations", "European Union", "European Commission", "Reserve Bank",
)
_ORG_PATTERNS = (
    re.compile(r"\b((?:[A-Z][A-Za-z&.'-]*\s+){0,4}(?:Limited|Ltd\.?|Pvt\.?\s+Ltd\.?|Private Limited|LLP|Inc\.?|Corp\.?|Corporation))\b"),
    re.compile(r"\b((?:[A-Z][A-Za-z&.'-]*\s+){0,3}(?:Commission|Authority|Tribunal|University|Institute|Foundation|Ministry|Department|Board|Council))\b"),
)
_NAME_WORD = r"(?:\s+(?:of|and|the|for|&))?\s+[A-Z][A-Za-z&.'-]*"
_CASE_PATTERN = re.compile(
    r"\b([A-Z][A-Za-z&.'-]*(?:" + _NAME_WORD + r"){0,5})\s+(?:v\.?|vs\.?|versus)\s+"
    r"([A-Z][A-Za-z&.'-]*(?:" + _NAME_WORD + r"){0,5})"
)
_STATUTE_PATTERNS = (
    re.compile(r"\b((?:[A-Z][A-Za-z'&-]*\s+){1,5}(?:Act|Bill|Rules|Regulations|Ordinance))\b"),
    re.compile(r"\b(Section\s+\d+[A-Za-z]?(?:\(\d+\))?(?:\s+of\s+the\s+[A-Z][A-Za-z'&-]*(?:\s+[A-Z][A-Za-z'&-]*){0,5}(?:Act|Code))?)\b"),
)
_PERSON_PATTERN = re.compile(
    r"\b(?:Justice|Chief Justice|Judge|Mr\.?|Mrs\.?|Ms\.?|Dr\.?|Prime Minister|President|"
    r"Union Minister|Minister|Chairperson|Governor|Chief Minister|CEO|Chief Executive Officer)\s+"
    r"([A-Z][a-z]*(?:\s+[A-Z][a-z]*){0,3})"
)
_LOCATION_GAZETTEER = (
    "India", "New Delhi", "Delhi", "Mumbai", "Bengaluru", "Bangalore", "Chennai", "Kolkata",
    "Hyderabad", "Pune", "Ahmedabad", "Gujarat", "Maharashtra", "Karnataka", "Tamil Nadu",
    "Kerala", "Telangana", "Rajasthan", "Uttar Pradesh", "West Bengal", "Punjab", "Haryana",
    "Odisha", "Bihar", "Assam", "Jammu", "Kashmir", "Goa", "United States", "China",
    "Japan", "Germany", "United Kingdom", "France", "Russia", "Singapore", "Australia",
)
_STOPWORDS = frozenset({"The", "This", "That", "New", "Union", "State", "National", "A", "An"})


def _clean_name(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip(" .,;:-\u2014")


def canonical_entity(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def extract_entities(text: str) -> list[dict[str, str]]:
    """Return unique entities as ``{entity_type, name, canonical_name}``."""
    body = str(text or "")
    found: dict[tuple[str, str], str] = {}

    def add(kind: str, raw: str) -> None:
        name = _clean_name(raw)
        if not name or len(name) > 120:
            return
        if kind == "organization" and name.split()[0] in _STOPWORDS and len(name.split()) <= 2:
            return
        canonical = canonical_entity(name)
        if not canonical:
            return
        found.setdefault((kind, canonical), name)

    lowered = body.lower()
    for org in _ORG_GAZETTEER:
        if org.lower() in lowered:
            add("organization", org)
    for pattern in _ORG_PATTERNS:
        for match in pattern.finditer(body):
            add("organization", match.group(1))
    for match in _CASE_PATTERN.finditer(body):
        add("case", f"{match.group(1)} v {match.group(2)}")
    for pattern in _STATUTE_PATTERNS:
        for match in pattern.finditer(body):
            add("statute", match.group(1))
    for match in _PERSON_PATTERN.finditer(body):
        add("person", match.group(1))
    tokens = set(re.findall(r"[A-Za-z]+", body))
    for place in _LOCATION_GAZETTEER:
        if " " in place:
            if place.lower() in lowered:
                add("location", place)
        elif place in tokens:
            add("location", place)

    return [
        {"entity_type": kind, "name": name, "canonical_name": canonical}
        for (kind, canonical), name in sorted(found.items(), key=lambda pair: (pair[0][0], pair[0][1]))
    ]


# -- helpers ------------------------------------------------------------------

def canonicalize_url(url: str) -> str:
    text = str(url or "").strip()
    parts = urlsplit(text)
    if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        raise ValueError("url must be an http(s) URL with a hostname")
    host = parts.hostname.lower()
    netloc = host if parts.port is None else f"{host}:{parts.port}"
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    if path != "/":
        path = path.rstrip("/")
    pairs = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in _TRACKING_PARAMS
    ]
    query = urlencode(sorted(pairs))
    return urlunsplit((parts.scheme.lower(), netloc, path, query, ""))


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _iso_date(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).isoformat()
    except ValueError:
        pass
    match = re.match(r"^(\d{4}-\d{2}-\d{2})", text)
    if match:
        try:
            return datetime.strptime(match.group(1), "%Y-%m-%d").date().isoformat()
        except ValueError:
            return ""
    return ""


def _text(value: Any, field: str, *, limit: int = 4000, required: bool = False) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if required and not text:
        raise ValueError(f"{field} is required")
    if len(text) > limit:
        raise ValueError(f"{field} is longer than {limit} characters")
    return text


def _decode_source(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["active"] = bool(item.get("active"))
    item["is_default"] = bool(item.get("is_default"))
    try:
        item["detail"] = json.loads(item.pop("detail_json") or "{}")
    except ValueError:
        item["detail"] = {}
    return item


def _decode_topic(row: sqlite3.Row, *, entities: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    item = dict(row)
    try:
        item["detail"] = json.loads(item.pop("detail_json") or "{}")
    except ValueError:
        item["detail"] = {}
    if entities is not None:
        item["entities"] = entities
    return item


# -- sources (MB2-01) ----------------------------------------------------------

def seed_sources(connection: sqlite3.Connection, *, actor: str = "owner") -> dict[str, Any]:
    """Copy the scraper registry's default publishers into ``research_sources`` once."""
    from lexbrief.scraper.registry import SOURCES

    now = utc_now()
    created = 0
    existing_names = {
        str(row[0]) for row in connection.execute("SELECT name FROM research_sources")
    }
    existing_urls = {
        str(row[0]).lower()
        for row in connection.execute("SELECT url FROM research_sources WHERE url <> ''")
    }
    for name, spec in SOURCES.items():
        if name in existing_names:
            continue
        url = (spec.feeds[0] if spec.feeds else (spec.listings[0] if spec.listings else spec.base_url))
        if url.lower() in existing_urls:
            continue
        source_id = deterministic_id("src", name)
        if connection.execute("SELECT 1 FROM research_sources WHERE source_id = ?", (source_id,)).fetchone():
            continue
        category = getattr(spec, "domain", "") or "general"
        pillar = DOMAIN_PILLAR.get(category, "")
        notes = _text(getattr(spec, "notes", ""), "notes", limit=500)
        detail = {
            "domain": category,
            "display_name": getattr(spec, "display_name", "") or name,
            "kind": spec.kind,
            "seed": "scraper_registry",
        }
        if notes:
            detail["notes"] = notes
        connection.execute(
            """
            INSERT INTO research_sources (
                source_id, name, url, kind, category, pillar_slug, reliability,
                reliability_note, active, is_default, detail_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'unrated', ?, 1, 1, ?, ?, ?)
            """,
            (source_id, name, url, "rss" if spec.kind == "rss" else "html", category, pillar,
             "Seeded from the existing LexBrief scraper registry; reliability not yet rated.",
             json.dumps(detail, sort_keys=True), now, now),
        )
        created += 1
        existing_names.add(name)
        existing_urls.add(url.lower())
    if created:
        audit.record(
            connection,
            "research.sources.seeded",
            actor=actor,
            entity_type="research_source",
            entity_id="",
            detail={"created": created},
        )
    return {"created": created, "changed": created > 0, "total": len(SOURCES)}


def list_sources(connection: sqlite3.Connection, *, active_only: bool = False) -> list[dict[str, Any]]:
    sql = "SELECT * FROM research_sources"
    if active_only:
        sql += " WHERE active = 1"
    sql += " ORDER BY category, name"
    return [_decode_source(row) for row in connection.execute(sql)]


def get_source(connection: sqlite3.Connection, source_id: str) -> dict[str, Any] | None:
    row = connection.execute(
        "SELECT * FROM research_sources WHERE source_id = ?", (source_id,)
    ).fetchone()
    return _decode_source(row) if row is not None else None


def save_source(
    connection: sqlite3.Connection,
    *,
    source_id: str | None = None,
    name: str,
    url: str = "",
    kind: str = "rss",
    category: str = "",
    pillar_slug: str = "",
    reliability: str = "unrated",
    reliability_note: str = "",
    active: bool = True,
    actor: str = "owner",
) -> dict[str, Any]:
    """Create or update a research source. URLs are syntax-checked with the SSRF guard."""
    name_text = _text(name, "name", required=True, limit=160)
    kind_text = str(kind or "rss").strip().lower()
    if kind_text not in SOURCE_KINDS:
        raise ValueError(f"kind must be one of {', '.join(SOURCE_KINDS)}")
    rel = str(reliability or "unrated").strip().lower()
    if rel not in RELIABILITIES:
        raise ValueError(f"reliability must be one of {', '.join(RELIABILITIES)}")
    category_text = _text(category, "category", limit=80).lower()
    pillar_text = _text(pillar_slug, "pillar_slug", limit=80).lower()
    if pillar_text and not _SLUG_RE.match(pillar_text):
        raise ValueError("pillar_slug must be a lowercase slug")
    url_text = str(url or "").strip()
    if url_text:
        try:
            url_text = canonicalize_url(netguard.check_url(url_text, resolve=False))
        except netguard.UnsafeUrlError as exc:
            raise ValueError(f"source URL refused: {exc.reason}") from None
        except ValueError:
            raise ValueError("source URL could not be normalised") from None
    elif kind_text == "rss":
        raise ValueError("an rss source needs a URL")
    note_text = _text(reliability_note, "reliability_note", limit=500)
    now = utc_now()
    params = (
        name_text, url_text, kind_text, category_text, pillar_text, rel, note_text,
        1 if active else 0, now,
    )
    if source_id:
        row = connection.execute(
            "SELECT * FROM research_sources WHERE source_id = ?", (source_id,)
        ).fetchone()
        if row is None:
            raise ValueError(f"no source {source_id}")
        if url_text:
            clash = connection.execute(
                "SELECT 1 FROM research_sources WHERE LOWER(url) = LOWER(?) AND source_id <> ?",
                (url_text, source_id),
            ).fetchone()
            if clash is not None:
                raise ValueError("another source already uses that URL")
        connection.execute(
            """
            UPDATE research_sources
               SET name = ?, url = ?, kind = ?, category = ?, pillar_slug = ?, reliability = ?,
                   reliability_note = ?, active = ?, updated_at = ?
             WHERE source_id = ?
            """,
            (*params, source_id),
        )
        action = "research.source.updated"
        entity_id = source_id
    else:
        if url_text and connection.execute(
            "SELECT 1 FROM research_sources WHERE LOWER(url) = LOWER(?)", (url_text,)
        ).fetchone():
            raise ValueError("another source already uses that URL")
        entity_id = deterministic_id("src", (url_text or name_text).lower())
        if connection.execute(
            "SELECT 1 FROM research_sources WHERE source_id = ?", (entity_id,)
        ).fetchone():
            raise ValueError("a source with that name or URL already exists")
        connection.execute(
            """
            INSERT INTO research_sources (
                source_id, name, url, kind, category, pillar_slug, reliability,
                reliability_note, active, is_default, detail_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, '{}', ?, ?)
            """,
            (entity_id, *params[:8], now, now),
        )
        action = "research.source.created"
    audit.record(
        connection,
        action,
        actor=actor,
        entity_type="research_source",
        entity_id=entity_id,
        detail={"name": name_text, "kind": kind_text, "reliability": rel},
    )
    return get_source(connection, entity_id)  # type: ignore[return-value]


def set_source_active(
    connection: sqlite3.Connection, source_id: str, active: bool, *, actor: str = "owner"
) -> dict[str, Any]:
    row = connection.execute(
        "SELECT 1 FROM research_sources WHERE source_id = ?", (source_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"no source {source_id}")
    connection.execute(
        "UPDATE research_sources SET active = ?, updated_at = ? WHERE source_id = ?",
        (1 if active else 0, utc_now(), source_id),
    )
    audit.record(
        connection,
        "research.source.activated" if active else "research.source.disabled",
        actor=actor,
        entity_type="research_source",
        entity_id=source_id,
        detail={"active": bool(active)},
    )
    return get_source(connection, source_id)  # type: ignore[return-value]


# -- discovery (MB2-03) ----------------------------------------------------------

def record_discovered(
    connection: sqlite3.Connection,
    *,
    source_id: str | None = None,
    title: str,
    url: str = "",
    publisher: str = "",
    summary: str = "",
    pillar_slug: str = "",
    published_at: str = "",
    event_date: str = "",
    retrieved_at: str = "",
    content: str = "",
    actor: str = "owner",
    auto_score: bool = True,
    today: Any = None,
) -> dict[str, Any]:
    """Store one discovered article with dedupe, entity extraction and optional scoring.

    Publication date and event date are stored in separate columns and are never
    copied from one another: an unknown event date stays empty.
    """
    title_text = _text(title, "title", required=True, limit=500)
    url_text = str(url or "").strip()
    canonical = canonicalize_url(url_text) if url_text else ""
    url_hash = _sha256(canonical) if canonical else ""
    normalized = re.sub(r"\s+", " ", f"{title_text} {summary} {content}".lower()).strip()
    content_hash = _sha256(normalized) if normalized else ""
    pub_text = _iso_date(published_at)
    event_text = _iso_date(event_date)
    retrieved_text = _iso_date(retrieved_at) or utc_now()
    summary_text = _text(summary, "summary", limit=4000)
    publisher_text = _text(publisher, "publisher", limit=160)
    if source_id:
        source = connection.execute(
            "SELECT * FROM research_sources WHERE source_id = ?", (source_id,)
        ).fetchone()
        if source is None:
            raise ValueError(f"no source {source_id}")
        if not publisher_text:
            publisher_text = str(source["name"])
        if not pillar_slug:
            pillar_slug = str(source["pillar_slug"] or "")
    pillar_text = _text(pillar_slug, "pillar_slug", limit=80).lower()

    duplicate = None
    if url_hash:
        duplicate = connection.execute(
            "SELECT * FROM discovered_topics WHERE url_hash = ?", (url_hash,)
        ).fetchone()
        reason = "duplicate_url"
    if duplicate is None and content_hash:
        duplicate = connection.execute(
            "SELECT * FROM discovered_topics WHERE content_hash = ?", (content_hash,)
        ).fetchone()
        reason = "duplicate_content"
    if duplicate is not None:
        return {
            "created": False,
            "reason": reason,
            "topic": _decode_topic(duplicate),
        }

    topic_id = deterministic_id("top", url_hash or content_hash)
    if connection.execute(
        "SELECT 1 FROM discovered_topics WHERE topic_id = ?", (topic_id,)
    ).fetchone():
        return {
            "created": False,
            "reason": "duplicate_id",
            "topic": _decode_topic(
                connection.execute(
                    "SELECT * FROM discovered_topics WHERE topic_id = ?", (topic_id,)
                ).fetchone()
            ),
        }
    now = utc_now()
    detail = {
        "publication_date_known": bool(pub_text),
        "event_date_known": bool(event_text),
        "source_content_bytes": len(str(content or "")),
    }
    connection.execute(
        """
        INSERT INTO discovered_topics (
            topic_id, source_id, title, url, canonical_url, url_hash, content_hash,
            publisher, summary, pillar_slug, published_at, event_date, retrieved_at,
            status, detail_json, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'discovered', ?, ?, ?)
        """,
        (
            topic_id, source_id, title_text, url_text, canonical, url_hash, content_hash,
            publisher_text, summary_text, pillar_text, pub_text, event_text, retrieved_text,
            json.dumps(detail, sort_keys=True), now, now,
        ),
    )
    entities = extract_entities(f"{title_text}. {summary_text}. {str(content or '')[:20000]}")
    for entity in entities:
        entity_id = deterministic_id("ent", topic_id, entity["entity_type"], entity["canonical_name"])
        try:
            connection.execute(
                """
                INSERT OR IGNORE INTO topic_entities (
                    entity_id, topic_id, entity_type, name, canonical_name, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (entity_id, topic_id, entity["entity_type"], entity["name"],
                 entity["canonical_name"], now),
            )
        except sqlite3.DatabaseError:
            pass
    audit.record(
        connection,
        "research.topic.discovered",
        actor=actor,
        entity_type="discovered_topic",
        entity_id=topic_id,
        detail={"source_id": source_id or "", "publisher": publisher_text,
                "entities": len(entities), "published_at": pub_text, "event_date": event_text},
    )
    score = None
    if auto_score:
        score = scoring.score_topic(connection, topic_id, actor=actor, today=today)
    row = connection.execute(
        "SELECT * FROM discovered_topics WHERE topic_id = ?", (topic_id,)
    ).fetchone()
    topic = _decode_topic(row, entities=entities)
    if score is not None:
        topic["score"] = score
    return {"created": True, "reason": "", "topic": topic, "entities": entities, "score": score}


def list_topics(
    connection: sqlite3.Connection,
    *,
    pillar: str = "",
    status: str = "",
    min_relevance: float | None = None,
    source_quality: str = "",
    date_from: str = "",
    date_to: str = "",
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Topics with their score and entities, filtered by pillar/date/relevance/quality/status."""
    clauses: list[str] = []
    params: list[Any] = []
    if pillar:
        clauses.append("t.pillar_slug = ?")
        params.append(pillar.strip().lower())
    if status:
        if status not in TOPIC_STATUSES:
            raise ValueError(f"status must be one of {', '.join(TOPIC_STATUSES)}")
        clauses.append("t.status = ?")
        params.append(status)
    if min_relevance is not None:
        clauses.append("COALESCE(s.total, -1) >= ?")
        params.append(float(min_relevance))
    if source_quality:
        if source_quality not in RELIABILITIES:
            raise ValueError(f"source_quality must be one of {', '.join(RELIABILITIES)}")
        clauses.append("COALESCE(rs.reliability, 'unrated') = ?")
        params.append(source_quality)
    if date_from:
        clauses.append("t.published_at >= ?")
        params.append(str(date_from)[:10])
    if date_to:
        clauses.append("t.published_at <> '' AND substr(t.published_at, 1, 10) <= ?")
        params.append(str(date_to)[:10])
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = connection.execute(
        f"""
        SELECT t.*, s.score_id AS score_id, s.total AS total, s.editorial_risk AS editorial_risk,
               s.brand_fit, s.source_quality, s.timeliness, s.audience_interest, s.originality,
               s.platform_suitability, s.production_feasibility, s.weights_version,
               s.components_json, s.risk_notes, s.scored_at,
               COALESCE(rs.reliability, 'unrated') AS source_reliability
          FROM discovered_topics t
          LEFT JOIN topic_scores s ON s.topic_id = t.topic_id
          LEFT JOIN research_sources rs ON rs.source_id = t.source_id
          {where}
         ORDER BY COALESCE(s.total, -1) DESC, t.published_at DESC, t.topic_id
         LIMIT ?
        """,
        (*params, max(1, min(int(limit), 500))),
    ).fetchall()
    topics: list[dict[str, Any]] = []
    for row in rows:
        entity_rows = connection.execute(
            "SELECT entity_type, name, canonical_name FROM topic_entities WHERE topic_id = ?"
            " ORDER BY entity_type, name",
            (row["topic_id"],),
        ).fetchall()
        topic = _decode_topic(row, entities=[dict(e) for e in entity_rows])
        if topic.get("components_json") is not None:
            try:
                topic["components"] = json.loads(topic.pop("components_json") or "{}")
            except ValueError:
                topic["components"] = {}
            topic["score"] = {
                "score_id": topic.pop("score_id"),
                "topic_id": topic["topic_id"],
                "total": topic.pop("total"),
                "editorial_risk": topic.pop("editorial_risk"),
                "brand_fit": topic.pop("brand_fit"),
                "source_quality": topic.pop("source_quality"),
                "timeliness": topic.pop("timeliness"),
                "audience_interest": topic.pop("audience_interest"),
                "originality": topic.pop("originality"),
                "platform_suitability": topic.pop("platform_suitability"),
                "production_feasibility": topic.pop("production_feasibility"),
                "weights_version": topic.pop("weights_version"),
                "risk_notes": topic.pop("risk_notes"),
                "scored_at": topic.pop("scored_at"),
            }
        else:
            for key in ("score_id", "total", "editorial_risk", "components_json",
                        "weights_version", "risk_notes", "scored_at", "brand_fit",
                        "source_quality", "timeliness", "audience_interest", "originality",
                        "platform_suitability", "production_feasibility"):
                topic.pop(key, None)
            topic["score"] = None
        topics.append(topic)
    return topics


def get_topic(connection: sqlite3.Connection, topic_id: str) -> dict[str, Any] | None:
    row = connection.execute(
        """
        SELECT t.*, COALESCE(rs.reliability, 'unrated') AS source_reliability
          FROM discovered_topics t
          LEFT JOIN research_sources rs ON rs.source_id = t.source_id
         WHERE t.topic_id = ?
        """,
        (topic_id,),
    ).fetchone()
    if row is None:
        return None
    entities = [
        dict(e)
        for e in connection.execute(
            "SELECT entity_type, name, canonical_name FROM topic_entities WHERE topic_id = ?"
            " ORDER BY entity_type, name",
            (topic_id,),
        ).fetchall()
    ]
    topic = _decode_topic(row, entities=entities)
    topic["score"] = scoring.get_score(connection, topic_id)
    return topic


def decide_topic(
    connection: sqlite3.Connection,
    topic_id: str,
    action: str,
    *,
    reason: str = "",
    actor: str = "owner",
) -> dict[str, Any]:
    """Persist save / reject / hold / send_to_research with actor and reason."""
    if action not in DECISION_STATUS:
        raise ValueError(f"action must be one of {', '.join(DECISION_STATUS)}")
    row = connection.execute(
        "SELECT * FROM discovered_topics WHERE topic_id = ?", (topic_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"no topic {topic_id}")
    reason_text = _text(reason, "reason", limit=500)
    if action in {"reject", "hold"} and not reason_text:
        raise ValueError(f"a reason is required to {action} a topic")
    try:
        detail = json.loads(row["detail_json"] or "{}")
    except ValueError:
        detail = {}
    history = list(detail.get("decisions") or [])
    now = utc_now()
    history.append({"action": action, "status": DECISION_STATUS[action], "actor": actor,
                    "reason": reason_text, "at": now})
    detail["decisions"] = history[-50:]
    new_status = DECISION_STATUS[action]
    connection.execute(
        "UPDATE discovered_topics SET status = ?, detail_json = ?, updated_at = ? WHERE topic_id = ?",
        (new_status, json.dumps(detail, sort_keys=True), now, topic_id),
    )
    audit.record(
        connection,
        f"research.topic.{action}",
        actor=actor,
        entity_type="discovered_topic",
        entity_id=topic_id,
        detail={"from": str(row["status"]), "to": new_status, "reason": reason_text},
    )
    return get_topic(connection, topic_id)  # type: ignore[return-value]


# -- RSS/Atom collection (MB2-03 fetch path) -----------------------------------

def parse_feed(text: str) -> list[dict[str, str]]:
    """Parse an RSS 2.0 or Atom document into plain item dicts (no network, no eval)."""
    import xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime

    try:
        root = ET.fromstring(str(text or ""))
    except ET.ParseError:
        raise ValueError("feed is not well-formed XML") from None

    def local(tag: str) -> str:
        return str(tag).split("}", 1)[-1].lower()

    def child_text(node: Any, *names: str) -> str:
        for child in list(node):
            if local(child.tag) in names:
                value = (child.text or "").strip()
                if value:
                    return value
        return ""

    def to_iso(raw: str) -> str:
        text_value = str(raw or "").strip()
        if not text_value:
            return ""
        try:
            return parsedate_to_datetime(text_value).astimezone(timezone.utc).isoformat()
        except (TypeError, ValueError, IndexError):
            return _iso_date(text_value)

    items: list[dict[str, str]] = []
    for node in root.iter():
        tag = local(node.tag)
        if tag == "item":
            link = child_text(node, "link", "guid")
            items.append({
                "title": child_text(node, "title"),
                "url": link.strip(),
                "summary": child_text(node, "description", "summary"),
                "content": child_text(node, "encoded", "content"),
                "published_at": to_iso(child_text(node, "pubdate", "date", "published")),
            })
        elif tag == "entry":
            link = ""
            for child in list(node):
                if local(child.tag) == "link":
                    href = str(child.attrib.get("href") or "").strip()
                    rel = str(child.attrib.get("rel") or "alternate").lower()
                    if href and rel in {"alternate", ""}:
                        link = href
                        break
                    if href and not link:
                        link = href
            items.append({
                "title": child_text(node, "title"),
                "url": link,
                "summary": child_text(node, "summary"),
                "content": child_text(node, "content"),
                "published_at": to_iso(child_text(node, "published", "updated")),
            })
    return items


def collect_from_source(
    connection: sqlite3.Connection,
    source_id: str,
    *,
    fetcher: Any = None,
    limit: int = 25,
    actor: str = "owner",
    today: Any = None,
) -> dict[str, Any]:
    """Fetch one active RSS source through the SSRF guard and store its items."""
    source = get_source(connection, source_id)
    if source is None:
        raise ValueError(f"no source {source_id}")
    if not source["active"]:
        raise ValueError("source is disabled")
    if source["kind"] != "rss":
        raise ValueError("automatic fetch supports rss sources only; html sources are manual")
    if not source["url"]:
        raise ValueError("source has no URL")
    fetch_text = fetcher or (lambda url: netguard.fetch(url)["text"])
    try:
        text = fetch_text(source["url"])
    except netguard.UnsafeUrlError as exc:
        raise ValueError(f"fetch refused: {exc.reason}") from None
    except OSError:
        raise ValueError("fetch failed: could not reach source") from None
    if isinstance(text, dict):
        text = text.get("text", "")
    items = parse_feed(str(text))
    created = duplicates = skipped = 0
    for item in items[: max(1, int(limit))]:
        if not item.get("title"):
            skipped += 1
            continue
        try:
            result = record_discovered(
                connection,
                source_id=source_id,
                title=item["title"],
                url=item.get("url", ""),
                publisher=source["name"],
                summary=item.get("summary", ""),
                pillar_slug=source["pillar_slug"],
                published_at=item.get("published_at", ""),
                event_date="",
                content=item.get("content", ""),
                actor=actor,
                auto_score=True,
                today=today,
            )
        except ValueError:
            skipped += 1
            continue
        if result["created"]:
            created += 1
        else:
            duplicates += 1
    now = utc_now()
    connection.execute(
        "UPDATE research_sources SET last_fetched_at = ?, updated_at = ? WHERE source_id = ?",
        (now, now, source_id),
    )
    audit.record(
        connection,
        "research.source.fetched",
        actor=actor,
        entity_type="research_source",
        entity_id=source_id,
        detail={"items": len(items), "created": created, "duplicates": duplicates, "skipped": skipped},
    )
    return {
        "source_id": source_id,
        "items": len(items),
        "created": created,
        "duplicates": duplicates,
        "skipped": skipped,
        "fetched_at": now,
    }
