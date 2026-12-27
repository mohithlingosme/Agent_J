"""Shared source registry (R3, spec §7.2; FR-009/FR-010/FR-011).

One registry serves Trend Intelligence (T), Current Affairs (C), Legal Intelligence (L) and
Watchlist Research (W) — spec §7.1 forbids four competing scrapers or article databases.
Each row records what §7.2 requires: identity, official/secondary/discovery status, tier
(A official, B established publication, C discovery-only), URL/feed endpoint, retrieval
method, licence/terms/robots review state, polling interval, parser version, language and
geographic coverage, and whether the source is primary evidence or discovery-only.

What this module does NOT do:

* It does not fetch anything. :mod:`lexbrief.ingest` performs conditional fetches and only
  for sources whose rights allow it.
* It does not claim an official source can be read programmatically. Sources without a
  verified interface are recorded with ``retrieval_method='manual'`` and
  ``rights_status='manual_only'`` — manual retrieval is honest, bypassing a restriction is
  not (§7.3).
* The default catalogue marks every source ``rights_status='unreviewed'`` except the
  manual-only official portals. An owner review (:func:`set_rights`) is what turns a source
  into ``permitted`` or ``restricted``.

Health is not duplicated here: per-source crawl outcomes live in ``source_health`` and
:func:`registry_report` joins the latest observation from :mod:`lexbrief.analytics.sources`.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Iterable

from lexbrief.sysinfo import utc_now

__all__ = [
    "AUTHORITY_TIERS",
    "CATALOG",
    "RIGHTS_STATUSES",
    "RETRIEVAL_METHODS",
    "STREAMS",
    "TIER_ORDER",
    "catalog_ids",
    "coverage_report",
    "get_source",
    "list_sources",
    "main",
    "registry_report",
    "set_rights",
    "source_definition",
    "sync_registry",
    "tier_rank",
    "upsert_source",
]

#: Tier definitions from spec §7.2.
AUTHORITY_TIERS = {
    "A": "official court, legislature, Gazette, ministry, regulator, government or primary institutional source",
    "B": "established legal, business, research or professional publication",
    "C": "discovery-only public commentary or unverified source",
}
TIER_ORDER = {"A": 0, "B": 1, "C": 2}

#: Four discovery streams sharing this one registry (spec §7.1).
STREAMS = {
    "T": "Trend Intelligence",
    "C": "Current Affairs",
    "L": "Legal Intelligence",
    "W": "Watchlist Research",
}

RETRIEVAL_METHODS = ("api", "rss", "sitemap", "html", "document", "manual")

RIGHTS_STATUSES = ("unreviewed", "permitted", "restricted", "manual_only")

ROBOTS_STATUSES = ("unknown", "allowed", "disallowed")

#: Columns the catalogue owns. ``sync_registry(overwrite=True)`` refreshes only these.
_CATALOG_COLUMNS = (
    "source_id",
    "name",
    "publisher",
    "category",
    "base_url",
    "feed_url",
    "streams",
    "authority_tier",
    "retrieval_method",
    "primary_evidence",
    "rights_status",
    "robots_status",
    "licence_note",
    "terms_url",
    "language",
    "geography",
    "polling_seconds",
    "timeout_seconds",
    "parser_version",
    "rate_limit",
    "active",
    "notes",
)

_COLUMNS = (
    "source_id, name, publisher, category, base_url, feed_url, streams, authority_tier,"
    " retrieval_method, primary_evidence, rights_status, robots_status, licence_note,"
    " terms_url, language, geography, polling_seconds, timeout_seconds, parser_version,"
    " rate_limit, active, notes, detail_json, created_at, updated_at"
)


def _entry(
    source_id: str,
    name: str,
    publisher: str,
    category: str,
    base_url: str,
    *,
    feed_url: str = "",
    streams: str = "T",
    authority_tier: str,
    retrieval_method: str,
    primary_evidence: bool = False,
    rights_status: str = "unreviewed",
    robots_status: str = "unknown",
    licence_note: str = "",
    terms_url: str = "",
    language: str = "en",
    geography: str = "IN",
    polling_seconds: int = 3600,
    timeout_seconds: float = 20.0,
    parser_version: str = "r3-1",
    rate_limit: str = "",
    active: bool = True,
    notes: str = "",
) -> dict[str, Any]:
    return {
        "source_id": source_id,
        "name": name,
        "publisher": publisher,
        "category": category,
        "base_url": base_url,
        "feed_url": feed_url,
        "streams": streams,
        "authority_tier": authority_tier,
        "retrieval_method": retrieval_method,
        "primary_evidence": 1 if primary_evidence else 0,
        "rights_status": rights_status,
        "robots_status": robots_status,
        "licence_note": licence_note,
        "terms_url": terms_url,
        "language": language,
        "geography": geography,
        "polling_seconds": int(polling_seconds),
        "timeout_seconds": float(timeout_seconds),
        "parser_version": parser_version,
        "rate_limit": rate_limit,
        "active": 1 if active else 0,
        "notes": notes,
    }


#: Initial registry (spec §7.3). Official portals are recorded as manual_only because no
#: permitted programmatic interface has been verified; news/feed sources keep their
#: existing connector metadata from :mod:`lexbrief.scraper.registry` and start
#: ``unreviewed`` until the owner reviews terms and robots.
CATALOG: tuple[dict[str, Any], ...] = (
    # --- Tier A: official / primary institutional sources ---
    _entry(
        "supreme_court_india",
        "Supreme Court of India",
        "Supreme Court of India",
        "judiciary",
        "https://main.sci.gov.in/",
        streams="L",
        authority_tier="A",
        retrieval_method="manual",
        primary_evidence=True,
        rights_status="manual_only",
        polling_seconds=86400,
        parser_version="manual-v1",
        notes="Judgments, orders and cause lists. No verified programmatic interface; manual retrieval only.",
    ),
    _entry(
        "ecourts",
        "eCourts Services",
        "eCommittee, Supreme Court of India",
        "judiciary",
        "https://ecourts.gov.in/",
        streams="L",
        authority_tier="A",
        retrieval_method="manual",
        primary_evidence=True,
        rights_status="manual_only",
        polling_seconds=86400,
        parser_version="manual-v1",
        notes="Case status and orders across High Courts and district courts. CAPTCHA-protected; manual only.",
    ),
    _entry(
        "egazette",
        "eGazette of India",
        "Department of Publication, Government of India",
        "gazette",
        "https://egazette.gov.in/",
        streams="L",
        authority_tier="A",
        retrieval_method="manual",
        primary_evidence=True,
        rights_status="manual_only",
        polling_seconds=86400,
        parser_version="manual-v1",
        notes="Official Gazette notifications. No verified programmatic interface; manual retrieval only.",
    ),
    _entry(
        "indiacode",
        "India Code",
        "Legislative Department, Ministry of Law and Justice",
        "legislation",
        "https://www.indiacode.nic.in/",
        streams="L",
        authority_tier="A",
        retrieval_method="manual",
        primary_evidence=True,
        rights_status="manual_only",
        polling_seconds=86400,
        parser_version="manual-v1",
        notes="Central and State legislation. Bulk download requires a reviewed interface; manual until then.",
    ),
    _entry(
        "sansad",
        "Parliament of India — Legislative Business",
        "Parliament of India",
        "legislature",
        "https://sansad.in/",
        streams="L",
        authority_tier="A",
        retrieval_method="manual",
        primary_evidence=True,
        rights_status="manual_only",
        polling_seconds=86400,
        parser_version="manual-v1",
        notes="Bills, Acts and debate records. Manual retrieval only.",
    ),
    _entry(
        "rbi",
        "Reserve Bank of India",
        "Reserve Bank of India",
        "regulator",
        "https://www.rbi.org.in",
        feed_url="https://www.rbi.org.in/pressreleases_rss.xml",
        streams="LT",
        authority_tier="A",
        retrieval_method="rss",
        primary_evidence=True,
        polling_seconds=900,
        parser_version="scraper-rbi",
        notes="Regulator press releases and notifications; official feed listed by the existing scraper connector.",
    ),
    _entry(
        "sebi",
        "SEBI",
        "Securities and Exchange Board of India",
        "regulator",
        "https://www.sebi.gov.in",
        streams="LT",
        authority_tier="A",
        retrieval_method="html",
        primary_evidence=True,
        polling_seconds=1800,
        parser_version="scraper-sebi",
        notes="Regulator orders and circulars; public HTML listing.",
    ),
    # --- Tier B: established legal, business and professional publications ---
    _entry(
        "livelaw",
        "Live Law",
        "Live Law Media Pvt. Ltd.",
        "legal-news",
        "https://www.livelaw.in",
        streams="L",
        authority_tier="B",
        retrieval_method="html",
        polling_seconds=900,
        parser_version="scraper-livelaw",
        notes="Legal news publication; discovery and context, anchor legal propositions to Tier A.",
    ),
    _entry(
        "barandbench",
        "Bar & Bench",
        "Bar & Bench",
        "legal-news",
        "https://www.barandbench.com",
        feed_url="https://www.barandbench.com/feed",
        streams="L",
        authority_tier="B",
        retrieval_method="rss",
        polling_seconds=900,
        parser_version="scraper-barandbench",
        notes="Legal news publication; discovery and context.",
    ),
    _entry(
        "indiankanoon",
        "Indian Kanoon",
        "Indian Kanoon",
        "legal-search",
        "https://indiankanoon.org",
        streams="L",
        authority_tier="B",
        retrieval_method="html",
        polling_seconds=1800,
        parser_version="scraper-indiankanoon",
        notes="Secondary judgment search portal; confirm against the official court record before relying on it.",
    ),
    _entry(
        "mint",
        "Mint",
        "Mint / HT Media",
        "business-news",
        "https://www.livemint.com",
        feed_url="https://www.livemint.com/rss/news",
        streams="TC",
        authority_tier="B",
        retrieval_method="rss",
        polling_seconds=900,
        parser_version="scraper-mint",
    ),
    _entry(
        "businessstandard",
        "Business Standard",
        "Business Standard Pvt. Ltd.",
        "business-news",
        "https://www.business-standard.com",
        feed_url="https://www.business-standard.com/rss/home_page_top_stories.rss",
        streams="TC",
        authority_tier="B",
        retrieval_method="rss",
        polling_seconds=900,
        parser_version="scraper-businessstandard",
    ),
    _entry(
        "inc42",
        "Inc42",
        "Inc42 Media",
        "startup-news",
        "https://inc42.com",
        feed_url="https://inc42.com/feed/",
        streams="TC",
        authority_tier="B",
        retrieval_method="rss",
        polling_seconds=1800,
        parser_version="scraper-inc42",
    ),
    _entry(
        "yourstory",
        "YourStory",
        "YourStory Media",
        "startup-news",
        "https://yourstory.com",
        feed_url="https://yourstory.com/feed",
        streams="TC",
        authority_tier="B",
        retrieval_method="rss",
        polling_seconds=1800,
        parser_version="scraper-yourstory",
    ),
    _entry(
        "techcrunch",
        "TechCrunch",
        "TechCrunch",
        "technology-news",
        "https://techcrunch.com",
        feed_url="https://techcrunch.com/feed/",
        streams="TC",
        authority_tier="B",
        retrieval_method="rss",
        geography="GLOBAL",
        polling_seconds=1800,
        parser_version="scraper-techcrunch",
    ),
    # --- Tier C: discovery-only vendor/commentary streams ---
    _entry(
        "huggingface",
        "Hugging Face Blog",
        "Hugging Face",
        "vendor-blog",
        "https://huggingface.co",
        feed_url="https://huggingface.co/blog/feed.xml",
        streams="T",
        authority_tier="C",
        retrieval_method="rss",
        geography="GLOBAL",
        polling_seconds=3600,
        parser_version="scraper-huggingface",
        notes="Vendor publication: discovery only; primary evidence only for Hugging Face's own announcements.",
    ),
    _entry(
        "openai",
        "OpenAI News",
        "OpenAI",
        "vendor-blog",
        "https://openai.com",
        feed_url="https://openai.com/news/rss.xml",
        streams="T",
        authority_tier="C",
        retrieval_method="rss",
        geography="GLOBAL",
        polling_seconds=3600,
        parser_version="scraper-openai",
        notes="Vendor publication: discovery only; primary evidence only for OpenAI's own announcements.",
    ),
    _entry(
        "googleai",
        "Google AI Blog",
        "Google",
        "vendor-blog",
        "https://blog.google",
        feed_url="https://blog.google/technology/ai/rss/",
        streams="T",
        authority_tier="C",
        retrieval_method="rss",
        geography="GLOBAL",
        polling_seconds=3600,
        parser_version="scraper-googleai",
        notes="Vendor publication: discovery only; primary evidence only for Google's own announcements.",
    ),
)


def catalog_ids() -> list[str]:
    """The source ids shipped in :data:`CATALOG`, in declared order."""
    return [entry["source_id"] for entry in CATALOG]


def source_definition(source_id: str) -> dict[str, Any] | None:
    """Return a copy of the catalogue entry for ``source_id``, or ``None``."""
    wanted = str(source_id or "").strip()
    for entry in CATALOG:
        if entry["source_id"] == wanted:
            return dict(entry)
    return None


def tier_rank(tier: str) -> int:
    """0 for Tier A, 1 for Tier B, 2 for Tier C; unknown tiers sort last."""
    return TIER_ORDER.get(str(tier or "").upper(), len(TIER_ORDER))


def _view(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["primary_evidence"] = bool(data.get("primary_evidence"))
    data["active"] = bool(data.get("active"))
    data["detail"] = _loads(data.pop("detail_json", "{}"))
    return data


def _loads(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(str(raw or "{}"))
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _dumps(value: Any) -> str:
    return json.dumps(value or {}, sort_keys=True)


def _row(connection: Any, row: Any) -> dict[str, Any]:
    return {key: row[key] for key in row.keys()}


def _fetch(connection: Any, source_id: str) -> dict[str, Any] | None:
    row = connection.execute(
        f"SELECT {_COLUMNS} FROM source_registry WHERE source_id = ?",
        (source_id,),
    ).fetchone()
    return _view(row) if row is not None else None


def get_source(connection: Any, source_id: str) -> dict[str, Any] | None:
    """Return the registry row for ``source_id`` or ``None``."""
    return _fetch(connection, str(source_id or "").strip())


def _validate_entry(values: dict[str, Any]) -> dict[str, Any]:
    entry = dict(values)
    tier = str(entry.get("authority_tier", "C")).upper()
    if tier not in AUTHORITY_TIERS:
        raise ValueError(f"authority_tier must be one of {sorted(AUTHORITY_TIERS)}")
    entry["authority_tier"] = tier
    method = str(entry.get("retrieval_method", "manual")).lower()
    if method not in RETRIEVAL_METHODS:
        raise ValueError(f"retrieval_method must be one of {RETRIEVAL_METHODS}")
    entry["retrieval_method"] = method
    rights = str(entry.get("rights_status", "unreviewed")).lower()
    if rights not in RIGHTS_STATUSES:
        raise ValueError(f"rights_status must be one of {RIGHTS_STATUSES}")
    entry["rights_status"] = rights
    robots = str(entry.get("robots_status", "unknown")).lower()
    if robots not in ROBOTS_STATUSES:
        raise ValueError(f"robots_status must be one of {ROBOTS_STATUSES}")
    entry["robots_status"] = robots
    streams = str(entry.get("streams", "T")).upper()
    unknown = [letter for letter in streams if letter not in STREAMS]
    if not streams or unknown:
        raise ValueError(f"streams must be letters from {''.join(STREAMS)}")
    entry["streams"] = streams
    return entry


def upsert_source(
    connection: Any,
    source_id: str,
    *,
    name: str = "",
    publisher: str = "",
    category: str = "",
    base_url: str = "",
    feed_url: str = "",
    streams: str = "T",
    authority_tier: str = "C",
    retrieval_method: str = "manual",
    primary_evidence: bool = False,
    rights_status: str = "unreviewed",
    robots_status: str = "unknown",
    licence_note: str = "",
    terms_url: str = "",
    language: str = "en",
    geography: str = "IN",
    polling_seconds: int = 3600,
    timeout_seconds: float = 20.0,
    parser_version: str = "r3-1",
    rate_limit: str = "",
    active: bool = True,
    notes: str = "",
    detail: dict[str, Any] | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    """Insert or replace one registry row. Owner-configurable for non-catalog sources."""
    key = str(source_id or "").strip()
    if not key:
        raise ValueError("source_id is required")
    entry = _validate_entry(
        {
            "source_id": key,
            "name": name or key,
            "publisher": publisher,
            "category": category,
            "base_url": base_url,
            "feed_url": feed_url,
            "streams": streams,
            "authority_tier": authority_tier,
            "retrieval_method": retrieval_method,
            "primary_evidence": 1 if primary_evidence else 0,
            "rights_status": rights_status,
            "robots_status": robots_status,
            "licence_note": licence_note,
            "terms_url": terms_url,
            "language": language,
            "geography": geography,
            "polling_seconds": max(0, int(polling_seconds)),
            "timeout_seconds": float(timeout_seconds),
            "parser_version": parser_version,
            "rate_limit": rate_limit,
            "active": 1 if active else 0,
            "notes": notes,
        }
    )
    stamp = now or utc_now()
    existing = _fetch(connection, key)
    created_at = existing["created_at"] if existing else stamp
    values = [entry[column] for column in _CATALOG_COLUMNS]
    placeholders = ", ".join("?" for _ in _COLUMNS.split(","))
    connection.execute(
        f"""
        INSERT INTO source_registry({_COLUMNS})
        VALUES ({placeholders})
        ON CONFLICT(source_id) DO UPDATE SET
            name = excluded.name,
            publisher = excluded.publisher,
            category = excluded.category,
            base_url = excluded.base_url,
            feed_url = excluded.feed_url,
            streams = excluded.streams,
            authority_tier = excluded.authority_tier,
            retrieval_method = excluded.retrieval_method,
            primary_evidence = excluded.primary_evidence,
            rights_status = excluded.rights_status,
            robots_status = excluded.robots_status,
            licence_note = excluded.licence_note,
            terms_url = excluded.terms_url,
            language = excluded.language,
            geography = excluded.geography,
            polling_seconds = excluded.polling_seconds,
            timeout_seconds = excluded.timeout_seconds,
            parser_version = excluded.parser_version,
            rate_limit = excluded.rate_limit,
            active = excluded.active,
            notes = excluded.notes,
            detail_json = excluded.detail_json,
            updated_at = excluded.updated_at
        """,
        values
        + [_dumps(detail), created_at, stamp],
    )
    connection.commit()
    return _fetch(connection, key) or {}


def sync_registry(
    connection: Any,
    *,
    overwrite: bool = False,
    now: str | None = None,
) -> dict[str, Any]:
    """Ensure every catalogue source has a registry row.

    With ``overwrite=False`` (the default) existing rows are left untouched, so an owner's
    rights review or polling change is never undone by a later sync. ``overwrite=True``
    refreshes the catalogue-owned columns and keeps ``created_at`` and ``detail_json``.
    """
    stamp = now or utc_now()
    existing = {
        str(row[0])
        for row in connection.execute(
            "SELECT source_id FROM source_registry"
        ).fetchall()
    }
    added: list[str] = []
    updated: list[str] = []
    placeholders = ", ".join("?" for _ in _COLUMNS.split(","))
    for raw in CATALOG:
        entry = _validate_entry(dict(raw))
        values = [entry[column] for column in _CATALOG_COLUMNS]
        if entry["source_id"] not in existing:
            connection.execute(
                f"INSERT INTO source_registry({_COLUMNS}) VALUES ({placeholders})",
                values + [_dumps({}), stamp, stamp],
            )
            added.append(entry["source_id"])
        elif overwrite:
            connection.execute(
                f"""
                UPDATE source_registry SET
                    name = ?, publisher = ?, category = ?, base_url = ?, feed_url = ?,
                    streams = ?, authority_tier = ?, retrieval_method = ?,
                    primary_evidence = ?, rights_status = ?, robots_status = ?,
                    licence_note = ?, terms_url = ?, language = ?, geography = ?,
                    polling_seconds = ?, timeout_seconds = ?, parser_version = ?,
                    rate_limit = ?, active = ?, notes = ?, updated_at = ?
                WHERE source_id = ?
                """,
                values[1:] + [stamp, entry["source_id"]],
            )
            updated.append(entry["source_id"])
    connection.commit()
    return {
        "added": added,
        "updated": updated,
        "total": len(existing) + len(added),
        "catalog": len(CATALOG),
    }


def ensure_source(connection: Any, source_id: str, *, now: str | None = None) -> dict[str, Any]:
    """Return the registry row, inserting the catalogue definition when it is missing.

    A source that is neither in the registry nor in :data:`CATALOG` is registered as a
    Tier C, ``manual_only`` placeholder — never silently treated as fetchable.
    """
    key = str(source_id or "").strip()
    if not key:
        raise ValueError("source_id is required")
    found = _fetch(connection, key)
    if found is not None:
        return found
    definition = source_definition(key)
    if definition is not None:
        return upsert_source(connection, key, now=now, **_entry_kwargs(definition))
    return upsert_source(
        connection,
        key,
        name=key,
        authority_tier="C",
        retrieval_method="manual",
        rights_status="manual_only",
        notes="Auto-registered placeholder; review tier, rights and retrieval method before fetching.",
        now=now,
    )


def _entry_kwargs(definition: dict[str, Any]) -> dict[str, Any]:
    kwargs: dict[str, Any] = {}
    for name, value in definition.items():
        if name in ("source_id", "polling_seconds", "timeout_seconds", "primary_evidence", "active"):
            continue
        kwargs[name] = value
    kwargs["polling_seconds"] = definition.get("polling_seconds", 3600)
    kwargs["timeout_seconds"] = definition.get("timeout_seconds", 20.0)
    kwargs["primary_evidence"] = bool(definition.get("primary_evidence"))
    kwargs["active"] = bool(definition.get("active", True))
    return kwargs


def set_rights(
    connection: Any,
    source_id: str,
    rights_status: str,
    *,
    robots_status: str | None = None,
    licence_note: str | None = None,
    retrieval_method: str | None = None,
    actor: str = "owner",
    now: str | None = None,
) -> dict[str, Any]:
    """Record an owner rights decision (and optionally the retrieval method) for a source."""
    key = str(source_id or "").strip()
    rights = str(rights_status or "").strip().lower()
    if rights not in RIGHTS_STATUSES:
        raise ValueError(f"rights_status must be one of {RIGHTS_STATUSES}")
    existing = _fetch(connection, key)
    if existing is None:
        raise LookupError(f"unknown source: {key}")
    robots = existing["robots_status"] if robots_status is None else str(robots_status).lower()
    if robots not in ROBOTS_STATUSES:
        raise ValueError(f"robots_status must be one of {ROBOTS_STATUSES}")
    note = existing["licence_note"] if licence_note is None else str(licence_note or "")
    method = existing["retrieval_method"] if retrieval_method is None else str(
        retrieval_method
    ).lower()
    if method not in RETRIEVAL_METHODS:
        raise ValueError(f"retrieval_method must be one of {RETRIEVAL_METHODS}")
    stamp = now or utc_now()
    connection.execute(
        """
        UPDATE source_registry
           SET rights_status = ?, robots_status = ?, licence_note = ?,
               retrieval_method = ?, updated_at = ?
         WHERE source_id = ?
        """,
        (rights, robots, note, method, stamp, key),
    )
    from lexbrief.studio.audit import record as audit_record

    audit_record(
        connection,
        "source.rights",
        actor=actor,
        entity_type="source",
        entity_id=key,
        detail={
            "before": existing["rights_status"],
            "after": rights,
            "robots_before": existing["robots_status"],
            "robots_after": robots,
            "method_before": existing["retrieval_method"],
            "method_after": method,
        },
        source="source_registry",
        created_at=stamp,
    )
    connection.commit()
    return _fetch(connection, key) or {}


def list_sources(
    connection: Any,
    *,
    stream: str | None = None,
    tier: str | None = None,
    active: bool | None = None,
    rights: str | None = None,
) -> list[dict[str, Any]]:
    """List registry rows, optionally filtered by stream letter, tier, active flag or rights."""
    rows = [
        _view(row)
        for row in connection.execute(
            f"SELECT {_COLUMNS} FROM source_registry ORDER BY source_id"
        ).fetchall()
    ]
    if stream:
        wanted = str(stream).upper()
        rows = [row for row in rows if wanted in str(row["streams"])]
    if tier:
        rows = [row for row in rows if row["authority_tier"] == str(tier).upper()]
    if active is not None:
        rows = [row for row in rows if bool(row["active"]) == bool(active)]
    if rights:
        rows = [row for row in rows if row["rights_status"] == str(rights).lower()]
    return rows


def _latest_health(connection: Any) -> dict[str, dict[str, Any]]:
    try:
        from lexbrief.analytics.sources import latest as latest_health

        return latest_health(connection)
    except Exception:
        return {}


def registry_report(connection: Any) -> dict[str, Any]:
    """Counts by tier, stream, rights status and retrieval method, with latest health."""
    rows = list_sources(connection)
    health = _latest_health(connection)
    by_tier = {tier: 0 for tier in AUTHORITY_TIERS}
    by_rights = {status: 0 for status in RIGHTS_STATUSES}
    by_method = {method: 0 for method in RETRIEVAL_METHODS}
    by_stream = {letter: 0 for letter in STREAMS}
    for row in rows:
        by_tier[row["authority_tier"]] = by_tier.get(row["authority_tier"], 0) + 1
        by_rights[row["rights_status"]] = by_rights.get(row["rights_status"], 0) + 1
        by_method[row["retrieval_method"]] = by_method.get(row["retrieval_method"], 0) + 1
        for letter in str(row["streams"]):
            by_stream[letter] = by_stream.get(letter, 0) + 1
    health_rows: list[dict[str, Any]] = []
    for row in rows:
        observation = health.get(row["source_id"])
        if observation:
            health_rows.append(
                {
                    "source_id": row["source_id"],
                    "status": observation.get("status", ""),
                    "checked_at": observation.get("checked_at", ""),
                    "detail": observation.get("detail", ""),
                }
            )
    return {
        "total": len(rows),
        "active": sum(1 for row in rows if row["active"]),
        "by_tier": by_tier,
        "by_rights": by_rights,
        "by_method": by_method,
        "by_stream": by_stream,
        "fetchable": [row["source_id"] for row in rows if _is_fetchable(row)],
        "manual_only": [
            row["source_id"]
            for row in rows
            if row["rights_status"] == "manual_only"
            or row["retrieval_method"] == "manual"
        ],
        "rights_pending_review": by_rights.get("unreviewed", 0),
        "health_observed": health_rows,
        "health_observed_count": len(health_rows),
    }


def _is_fetchable(row: dict[str, Any]) -> bool:
    return (
        bool(row["active"])
        and row["rights_status"] not in ("restricted", "manual_only")
        and row["retrieval_method"] != "manual"
        and bool(row["base_url"] or row["feed_url"])
    )


def coverage_report(connection: Any) -> dict[str, Any]:
    """Coverage per stream with honest gaps (FR-031: report limits, do not paper over them)."""
    rows = list_sources(connection)
    streams: dict[str, dict[str, Any]] = {}
    for letter, label in STREAMS.items():
        members = [row for row in rows if letter in str(row["streams"])]
        tier_a = [row for row in members if row["authority_tier"] == "A"]
        fetchable = [row for row in members if _is_fetchable(row)]
        gaps: list[str] = []
        if not members:
            gaps.append("no sources registered for this stream")
        elif not tier_a:
            gaps.append("no Tier A primary-evidence source in this stream")
        elif not any(bool(row["primary_evidence"]) for row in tier_a):
            gaps.append("Tier A sources exist but none is marked primary evidence")
        if members and not fetchable:
            gaps.append("every source in this stream is manual-only or restricted")
        streams[letter] = {
            "stream": letter,
            "label": label,
            "sources": len(members),
            "tier_a": len(tier_a),
            "tier_b": sum(1 for row in members if row["authority_tier"] == "B"),
            "tier_c": sum(1 for row in members if row["authority_tier"] == "C"),
            "primary_evidence": sum(1 for row in members if row["primary_evidence"]),
            "fetchable": [row["source_id"] for row in fetchable],
            "gaps": gaps,
        }
    return {
        "streams": streams,
        "total_sources": len(rows),
        "rights_reviewed": sum(
            1 for row in rows if row["rights_status"] != "unreviewed"
        ),
        "note": (
            "Coverage is registry metadata only. A source listed here is not proof that "
            "its content has been fetched or verified."
        ),
    }


def _print_human(command: str, result: Any) -> None:
    print(f"[source-registry] {command}")
    print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False))


def main(argv: list[str] | None = None) -> int:
    from lexbrief.config import Settings
    from lexbrief.storage.repo import connect

    parser = argparse.ArgumentParser(description="Shared source registry (spec §7.2)")
    parser.add_argument("action", choices=("sync", "list", "report", "coverage"))
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--stream")
    parser.add_argument("--tier")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    connection = connect(settings.database_file)
    try:
        from lexbrief.storage.schema import initialize_schema

        initialize_schema(connection)
        if args.action == "sync":
            result = sync_registry(connection, overwrite=args.overwrite)
        elif args.action == "list":
            result = list_sources(connection, stream=args.stream, tier=args.tier)
        elif args.action == "report":
            result = registry_report(connection)
        else:
            result = coverage_report(connection)
    finally:
        connection.close()
    if args.json:
        print(json.dumps(result, sort_keys=True, ensure_ascii=False))
    else:
        _print_human(args.action, result)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
