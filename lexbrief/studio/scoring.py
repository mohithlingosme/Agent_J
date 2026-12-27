"""Explainable topic scoring (MB2-04): seven weighted components, risk kept apart.

The weights follow the brief (§4.2) exactly::

    brand_fit 20% · source_quality 20% · timeliness 15% · audience_interest 15%
    originality 15% · platform_suitability 10% · production_feasibility 5%

Every component is a 0–100 number with a written explanation. When a component is not
overridden by the owner, it is computed by a small deterministic heuristic and labelled
``"basis": "heuristic"`` — nothing here calls a model or invents precision. Editorial
risk is an independent field: it never adds to or subtracts from the total score.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timezone
from typing import Any

from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import audit
from lexbrief.sysinfo import utc_now

WEIGHTS_VERSION = "v1"
WEIGHTS: dict[str, float] = {
    "brand_fit": 0.20,
    "source_quality": 0.20,
    "timeliness": 0.15,
    "audience_interest": 0.15,
    "originality": 0.15,
    "platform_suitability": 0.10,
    "production_feasibility": 0.05,
}
COMPONENTS: tuple[str, ...] = tuple(WEIGHTS)
RISK_LEVELS: tuple[str, ...] = ("unrated", "low", "medium", "high")
RELIABILITY_QUALITY: dict[str, int] = {
    "primary": 95,
    "high": 90,
    "medium": 70,
    "low": 40,
    "unrated": 50,
}
PILLAR_KEYWORDS: dict[str, tuple[str, ...]] = {
    "law-public-policy": (
        "court", "judgment", "judgement", "act", "bill", "statute", "regulation",
        "supreme court", "high court", "policy", "government", "parliament", "section",
    ),
    "ai-technology": (
        "ai", "artificial intelligence", "model", "software", "chip", "semiconductor",
        "data", "cyber", "digital", "cloud", "algorithm", "platform", "startup",
    ),
    "business-finance": (
        "market", "company", "revenue", "profit", "bank", "rbi", "sebi", "economy",
        "inflation", "investment", "funding", "ipo", "gst", "tax", "trade",
    ),
    "automobiles-mobility": (
        "car", "vehicle", "ev", "electric vehicle", "automobile", "motor", "road",
        "transport", "mobility", "auto", "two-wheeler", "charging", "safety",
    ),
}


def _today(now: date | None = None) -> date:
    return now or datetime.now(timezone.utc).date()


def _parse_day(value: str) -> date | None:
    text = str(value or "").strip()[:10]
    if len(text) != 10:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def heuristic_components(
    topic: dict[str, Any],
    *,
    source_reliability: str = "unrated",
    entity_types: list[str] | None = None,
    known_pillars: set[str] | None = None,
    today: date | None = None,
) -> dict[str, dict[str, Any]]:
    """Deterministic defaults for the seven components, each with its explanation."""
    title = str(topic.get("title") or "")
    summary = str(topic.get("summary") or "")
    text = f"{title} {summary}".lower()
    pillar = str(topic.get("pillar_slug") or "")
    pillars = known_pillars if known_pillars is not None else set(PILLAR_KEYWORDS)
    types = list(entity_types or [])

    # brand_fit
    keywords = PILLAR_KEYWORDS.get(pillar, ())
    hits = sum(1 for word in keywords if word in text)
    base = 50 if pillar in pillars else 30
    brand_fit = min(100, base + 15 * min(3, hits))
    brand_note = (
        f"pillar {pillar or 'unset'} {'is' if pillar in pillars else 'is not'} an active brand "
        f"pillar; {hits} pillar keyword hit(s) in title/summary"
    )

    # source_quality
    rel = str(source_reliability or "unrated").lower()
    source_quality = RELIABILITY_QUALITY.get(rel, RELIABILITY_QUALITY["unrated"])
    source_note = f"source reliability marked '{rel}'"

    # timeliness (uses the publication date only; the event date is never substituted)
    stamp = str(topic.get("published_at") or "")
    day = _parse_day(stamp)
    if day is None:
        timeliness, time_note = 40, "no usable publication date recorded"
    else:
        age = (_today(today) - day).days
        if age < 0:
            timeliness, time_note = 60, f"publication date is {-age} day(s) in the future"
        elif age <= 2:
            timeliness, time_note = 90, f"published {age} day(s) ago"
        elif age <= 7:
            timeliness, time_note = 75, f"published {age} days ago"
        elif age <= 30:
            timeliness, time_note = 50, f"published {age} days ago"
        elif age <= 90:
            timeliness, time_note = 30, f"published {age} days ago"
        else:
            timeliness, time_note = 15, f"published {age} days ago"

    # audience_interest
    distinct_types = len(set(types))
    audience_interest = min(100, 35 + 8 * min(5, len(types)) + (15 if len(summary) >= 200 else 0))
    audience_note = (
        f"{len(types)} named entit(y/ies) across {distinct_types} type(s); "
        f"summary length {len(summary)}"
    )

    # originality
    if len(types) >= 5:
        originality = 85
    elif len(types) >= 3:
        originality = 75
    elif len(types) == 2:
        originality = 65
    elif len(types) == 1:
        originality = 55
    else:
        originality = 45
    originality_note = f"heuristic from {len(types)} distinct named entit(y/ies); not a similarity check"

    # platform_suitability
    length = len(title) + len(summary)
    if length >= 300:
        suitability, suit_note = 85, f"{length} characters of title+summary"
    elif length >= 120:
        suitability, suit_note = 70, f"{length} characters of title+summary"
    else:
        suitability, suit_note = 55, f"only {length} characters of title+summary"

    feasibility = 80
    feasibility_note = "text-first story; media production cost is not assessed here"

    return {
        "brand_fit": {"value": brand_fit, "explanation": brand_note},
        "source_quality": {"value": source_quality, "explanation": source_note},
        "timeliness": {"value": timeliness, "explanation": time_note},
        "audience_interest": {"value": audience_interest, "explanation": audience_note},
        "originality": {"value": originality, "explanation": originality_note},
        "platform_suitability": {"value": suitability, "explanation": suit_note},
        "production_feasibility": {"value": feasibility, "explanation": feasibility_note},
    }


def combine(components: dict[str, dict[str, Any]]) -> tuple[float, dict[str, dict[str, Any]]]:
    """Apply the weights, returning the rounded total and a JSON-ready breakdown."""
    breakdown: dict[str, dict[str, Any]] = {}
    total = 0.0
    for key in COMPONENTS:
        item = components[key]
        value = float(item["value"])
        weight = WEIGHTS[key]
        weighted = round(value * weight, 4)
        total += weighted
        breakdown[key] = {
            "weight": weight,
            "value": value,
            "weighted": weighted,
            "basis": item.get("basis", "heuristic"),
            "explanation": str(item.get("explanation") or ""),
        }
    return round(total, 2), breakdown


def _decode_score(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    item = dict(row)
    try:
        item["components"] = json.loads(item.pop("components_json") or "{}")
    except ValueError:
        item["components"] = {}
    item["explanation"] = (
        "Total = sum of weight × component over seven components. Editorial risk is "
        "stored separately and does not affect the total."
    )
    return item


def get_score(connection: sqlite3.Connection, topic_id: str) -> dict[str, Any] | None:
    row = connection.execute("SELECT * FROM topic_scores WHERE topic_id = ?", (topic_id,)).fetchone()
    return _decode_score(row)


def score_topic(
    connection: sqlite3.Connection,
    topic_id: str,
    *,
    overrides: dict[str, float] | None = None,
    editorial_risk: str | None = None,
    risk_notes: str | None = None,
    actor: str = "owner",
    today: date | None = None,
) -> dict[str, Any]:
    """Score (or rescore) one topic. Overrides are per-component 0–100 values."""
    topic_row = connection.execute(
        "SELECT t.*, s.reliability AS source_reliability FROM discovered_topics t"
        " LEFT JOIN research_sources s ON s.source_id = t.source_id WHERE t.topic_id = ?",
        (topic_id,),
    ).fetchone()
    if topic_row is None:
        raise ValueError(f"no topic {topic_id}")
    topic = dict(topic_row)
    entity_rows = connection.execute(
        "SELECT entity_type FROM topic_entities WHERE topic_id = ?", (topic_id,)
    ).fetchall()
    entity_types = [str(row[0]) for row in entity_rows]
    known_pillars = {
        str(row[0]) for row in connection.execute("SELECT slug FROM brand_pillars WHERE active = 1")
    }
    components = heuristic_components(
        topic,
        source_reliability=str(topic.get("source_reliability") or "unrated"),
        entity_types=entity_types,
        known_pillars=known_pillars,
        today=today,
    )
    for key, raw in (overrides or {}).items():
        if key not in WEIGHTS:
            raise ValueError(f"unknown scoring component {key!r}")
        try:
            value = float(raw)
        except (TypeError, ValueError):
            raise ValueError(f"{key} must be a number between 0 and 100") from None
        if not 0.0 <= value <= 100.0:
            raise ValueError(f"{key} must be between 0 and 100")
        components[key] = {
            "value": value,
            "explanation": "owner override",
            "basis": "owner_override",
        }

    existing = connection.execute(
        "SELECT * FROM topic_scores WHERE topic_id = ?", (topic_id,)
    ).fetchone()
    if editorial_risk is None:
        editorial_risk = str(existing["editorial_risk"]) if existing is not None else "unrated"
    if editorial_risk not in RISK_LEVELS:
        raise ValueError(f"editorial_risk must be one of {', '.join(RISK_LEVELS)}")
    if risk_notes is None:
        risk_notes = str(existing["risk_notes"]) if existing is not None else ""
    total, breakdown = combine(components)
    now = utc_now()
    score_id = deterministic_id("scr", topic_id)
    payload = (
        float(components["brand_fit"]["value"]),
        float(components["source_quality"]["value"]),
        float(components["timeliness"]["value"]),
        float(components["audience_interest"]["value"]),
        float(components["originality"]["value"]),
        float(components["platform_suitability"]["value"]),
        float(components["production_feasibility"]["value"]),
        total,
        WEIGHTS_VERSION,
        json.dumps(breakdown, sort_keys=True),
        editorial_risk,
        str(risk_notes),
        now,
    )
    if existing is None:
        connection.execute(
            """
            INSERT INTO topic_scores (
                score_id, topic_id, brand_fit, source_quality, timeliness, audience_interest,
                originality, platform_suitability, production_feasibility, total,
                weights_version, components_json, editorial_risk, risk_notes, scored_at,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (score_id, topic_id, *payload, now, now),
        )
        action = "research.topic.scored"
    else:
        connection.execute(
            """
            UPDATE topic_scores
               SET brand_fit = ?, source_quality = ?, timeliness = ?, audience_interest = ?,
                   originality = ?, platform_suitability = ?, production_feasibility = ?,
                   total = ?, weights_version = ?, components_json = ?, editorial_risk = ?,
                   risk_notes = ?, scored_at = ?, updated_at = ?
             WHERE topic_id = ?
            """,
            (*payload, now, topic_id),
        )
        action = "research.topic.rescored"
    audit.record(
        connection,
        action,
        actor=actor,
        entity_type="discovered_topic",
        entity_id=topic_id,
        detail={
            "total": total,
            "weights_version": WEIGHTS_VERSION,
            "editorial_risk": editorial_risk,
            "overrides": sorted((overrides or {}).keys()),
        },
    )
    return _decode_score(
        connection.execute("SELECT * FROM topic_scores WHERE topic_id = ?", (topic_id,)).fetchone()
    )  # type: ignore[return-value]
