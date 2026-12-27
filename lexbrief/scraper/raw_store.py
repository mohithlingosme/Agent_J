"""Shared persistence primitives for LexBrief scrapers.

Adapted from NexLexHub's ``AI_legal_news_agent/scraper/raw_store.py`` (the
contract, not the browser code). It owns only the deterministic, offline-testable
parts: where files land, how a previous run is resumed, how articles and failures
are serialised.

The contract:

* Article output is a bare JSON list; the legacy ``{"articles": [...]}`` envelope
  is still read so an existing file is never treated as empty.
* Failed URLs are a bare JSON list of ``{"stage", "url", "category", "reason"}``.
* Output paths resolve absolutely under the project ``data/raw/`` tree.
* Runs are incremental: load the prior articles, index by URL, merge the new ones
  over the top, re-sort newest-first, write back. A re-run that finds nothing new
  leaves the file intact.
* Every write is atomic (temp file + ``os.replace``).
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

ARTICLES_FILENAME = "articles.json"
FAILED_FILENAME = "failed.json"


def resolve_output_path(
    explicit: str | os.PathLike[str] | None,
    project_root: Path,
    *parts: str,
) -> Path:
    """An absolute output path: an explicit value, else ``project_root/parts``."""
    if explicit:
        return Path(explicit).expanduser().resolve()
    if not parts:
        return Path(project_root).resolve()
    return (Path(project_root).resolve() / Path(*parts)).resolve()


def source_files(raw_root: Path | str, source: str) -> tuple[Path, Path]:
    """Canonical ``(articles, failed)`` paths for one source."""
    directory = (Path(raw_root) / source).resolve()
    return directory / ARTICLES_FILENAME, directory / FAILED_FILENAME


def load_articles(path: Path | str) -> list[dict[str, Any]]:
    """Prior articles as a list; a missing, corrupt or non-list file is ``[]``."""
    path = Path(path)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        articles = data.get("articles")
        if isinstance(articles, list):
            return [item for item in articles if isinstance(item, dict)]
    return []


def url_key(article: dict[str, Any]) -> str | None:
    """The identity a prior article is merged by: url, else canonical_url, else title."""
    for field in ("url", "canonical_url", "source_url"):
        value = article.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
    title = article.get("title")
    return title.strip() if isinstance(title, str) and title.strip() else None


def index_by_url(articles: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Index articles by :func:`url_key`; items with no key are dropped."""
    indexed: dict[str, dict[str, Any]] = {}
    for article in articles:
        key = url_key(article)
        if key:
            indexed[key] = article
    return indexed


def _date_sort_value(article: dict[str, Any]) -> datetime:
    raw = (
        article.get("published_at")
        or article.get("publication_date")
        or article.get("date")
        or ""
    )
    if isinstance(raw, str) and raw:
        text = raw.strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d", "%d-%m-%Y"):
                try:
                    parsed = datetime.strptime(text[:20], fmt)
                    break
                except ValueError:
                    continue
            else:
                parsed = datetime.min
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return datetime.min.replace(tzinfo=timezone.utc)


def merge_and_sort(
    existing_by_url: dict[str, dict[str, Any]],
    new_articles: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Merge ``new_articles`` over ``existing_by_url`` and return newest-first.

    A URL present in both takes the new record; a URL only in the prior run is
    preserved untouched.
    """
    merged = dict(existing_by_url)
    for article in new_articles:
        key = url_key(article)
        if key:
            merged[key] = article
    return sorted(merged.values(), key=_date_sort_value, reverse=True)


def _atomic_write_json(path: Path, data: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def save_articles(path: Path | str, articles: list[dict[str, Any]]) -> None:
    """Write the canonical bare-list article corpus atomically."""
    _atomic_write_json(Path(path), list(articles))


def save_json(path: Path | str, data: Any) -> None:
    """Atomic JSON write for run reports."""
    _atomic_write_json(Path(path), data)


def normalize_failure(
    url: str,
    *,
    reason: str,
    stage: str = "article",
    category: str | None = None,
) -> dict[str, Any]:
    """One failed-URL entry in the canonical shape the controller counts."""
    return {
        "stage": stage,
        "url": url,
        "category": category or "",
        "reason": f"{reason}"[:2000],
    }


def save_failures(path: Path | str, failures: list[dict[str, Any]]) -> None:
    """Write the canonical bare-list failed-URL file, normalizing each entry."""
    normalized = [
        normalize_failure(
            str(item.get("url", "")),
            reason=item.get("reason") or item.get("error") or "failed",
            stage=item.get("stage", "article"),
            category=item.get("category"),
        )
        for item in failures
    ]
    _atomic_write_json(Path(path), normalized)
