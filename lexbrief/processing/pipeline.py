"""Incremental raw-JSON -> SQLite processing.

``process_new`` is the only entry point. It reads every ``data/raw/<source>/
articles.json`` corpus, skips URLs and content hashes already stored, cleans and
tags the rest, then assigns every unclustered article to an event. Re-running it
is safe: the second pass finds no new rows and no unclustered articles.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from lexbrief.config import DOMAINS, Settings
from lexbrief.processing.events import (
    ArticleRef,
    EventRef,
    cluster_new_articles,
    to_iso,
)
from lexbrief.processing.tags import DOMAIN_KEYWORDS, classify_domain
from lexbrief.processing.text import clean_text, content_hash, normalize_text
from lexbrief.scraper import raw_store
from lexbrief.storage.repo import Repository, utc_now

MIN_ARTICLE_CHARS = 40


def _one_line(text: object) -> str:
    return " ".join(normalize_text(text).split())


def _article_domain(raw: dict[str, Any], source: str) -> str:
    declared = str(raw.get("domain") or "").strip().lower()
    if declared in DOMAIN_KEYWORDS:
        return declared
    try:
        from lexbrief.scraper.registry import SOURCES

        spec = SOURCES.get(source)
        if spec is not None:
            return spec.domain
    except ImportError:  # a raw fixture outside the registered sources
        pass
    return "business"


def build_record(
    raw: dict[str, Any],
    *,
    source: str,
    ingested_at: str,
) -> dict[str, Any] | None:
    """Turn one scraped article into a storable record, or ``None`` if unusable."""
    url = str(raw.get("url") or raw.get("canonical_url") or "").strip()
    title = _one_line(raw.get("title"))
    if not url.startswith(("http://", "https://")) or not title:
        return None

    summary = clean_text(raw.get("summary"))
    body = clean_text(raw.get("content"))
    if len(body) < MIN_ARTICLE_CHARS:
        body = summary if len(summary) >= MIN_ARTICLE_CHARS else body or summary or title
    if len(body) < MIN_ARTICLE_CHARS:
        return None

    default_domain = _article_domain(raw, source)
    domain = classify_domain(
        title=title, summary=summary, content=body, default=default_domain
    )
    if domain not in DOMAINS:
        domain = "business"

    article_id = str(raw.get("article_id") or "").strip()
    if not article_id:
        article_id = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]

    return {
        "article_id": article_id,
        "source": str(raw.get("source") or source),
        "domain": domain,
        "url": url,
        "canonical_url": str(raw.get("canonical_url") or url),
        "title": title,
        "author": _one_line(raw.get("author")),
        "published_at": str(raw.get("published_at") or "") or None,
        "summary": summary,
        "cleaned_text": body,
        "content_hash": content_hash(body),
        "content_chars": len(body),
        "fetched_at": str(raw.get("fetched_at") or ""),
        "ingested_at": ingested_at,
        "raw_json": json.dumps(raw, ensure_ascii=False),
    }


def _raw_sources(raw_root: Path) -> list[str]:
    if not raw_root.exists():
        return []
    return sorted(
        path.name
        for path in raw_root.iterdir()
        if path.is_dir() and (path / raw_store.ARTICLES_FILENAME).exists()
    )


def process_new(
    connection,
    settings: Settings,
    *,
    raw_root: Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Ingest new articles and cluster anything still unassigned."""
    root = (raw_root or settings.raw_root).resolve()
    repo = Repository(connection)
    now = utc_now()
    sources = _raw_sources(root)
    stats: dict[str, dict[str, int]] = {
        source: {"seen": 0, "new": 0, "duplicates": 0, "skipped": 0}
        for source in sources
    }
    unclustered_before = len(repo.unclustered_articles())

    for source in sources:
        articles_path, _ = raw_store.source_files(root, source)
        for raw in raw_store.load_articles(articles_path):
            stats[source]["seen"] += 1
            record = build_record(raw, source=source, ingested_at=now)
            if record is None:
                stats[source]["skipped"] += 1
                continue
            existing = repo.find_existing(
                url=record["url"], content_hash=record["content_hash"]
            )
            if existing is not None:
                stats[source]["duplicates"] += 1
                continue
            if dry_run:
                stats[source]["new"] += 1
                continue
            if repo.insert_article(record):
                stats[source]["new"] += 1
            else:
                stats[source]["duplicates"] += 1

    events_created = 0
    articles_clustered = 0
    attached_existing = 0
    if not dry_run:
        pending = repo.unclustered_articles()
        records_by_id = {row["article_id"]: row for row in pending}
        refs = [
            ArticleRef(
                article_id=row["article_id"],
                title=row["title"],
                domain=row["domain"],
                published_at=row["published_at"],
                url=row["url"],
            )
            for row in pending
        ]
        candidates = [
            EventRef.from_candidate(candidate)
            for candidate in repo.event_candidates()
        ]
        for decision in cluster_new_articles(refs, candidates):
            record = records_by_id.get(str(decision["article_id"]))
            if record is None:
                continue
            event_id = str(decision["event_id"])
            if decision["created"]:
                repo.create_event(
                    event_id=event_id,
                    domain=record["domain"],
                    title=record["title"],
                    event_date=to_iso(record["published_at"]),
                    now=now,
                )
                events_created += 1
            repo.attach_article(
                event_id=event_id,
                article=record,
                similarity=float(decision["similarity"]),
                now=now,
            )
            articles_clustered += 1
            if not decision["created"]:
                attached_existing += 1

    totals = {
        "seen": sum(entry["seen"] for entry in stats.values()),
        "new": sum(entry["new"] for entry in stats.values()),
        "duplicates": sum(entry["duplicates"] for entry in stats.values()),
        "skipped": sum(entry["skipped"] for entry in stats.values()),
        "unclustered_before": unclustered_before,
        "articles_clustered": articles_clustered,
        "attached_existing": attached_existing,
        "events_created": events_created,
    }
    return {
        "command": "process-new",
        "dry_run": dry_run,
        "raw_root": str(root),
        "sources": stats,
        "totals": totals,
        "articles_in_db": repo.article_count(),
        "events_in_db": repo.event_count(),
    }
