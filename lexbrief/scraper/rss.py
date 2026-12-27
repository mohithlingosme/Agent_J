"""RSS/Atom discovery shared by the feed-backed sources."""

from __future__ import annotations

from typing import Any

import feedparser
from bs4 import BeautifulSoup

from lexbrief.scraper.base import DiscoveredItem, SourceSpec
from lexbrief.scraper.http import FetchError, PoliteSession


def _strip_html(value: Any) -> str:
    if not value:
        return ""
    text = value if isinstance(value, str) else str(value)
    return BeautifulSoup(text, "html.parser").get_text(" ", strip=True)


def _entry_author(entry: Any) -> str:
    value = entry.get("author")
    if value:
        return str(value).strip()
    creators = entry.get("authors") or []
    names = [str(item.get("name", "")).strip() for item in creators if isinstance(item, dict)]
    return ", ".join(name for name in names if name)


def _entry_content(entry: Any) -> tuple[str, str]:
    """Return ``(summary, content)`` as plain text."""
    summary = _strip_html(
        entry.get("summary") or entry.get("description") or ""
    )
    blocks = entry.get("content") or []
    parts: list[str] = []
    if isinstance(blocks, list):
        for block in blocks:
            if isinstance(block, dict):
                text = _strip_html(block.get("value") or "")
                if text:
                    parts.append(text)
    return summary, "\n\n".join(parts)


def _entry_category(entry: Any) -> str:
    tags = entry.get("tags") or []
    for tag in tags:
        if isinstance(tag, dict):
            term = str(tag.get("term") or "").strip()
            if term:
                return term
    return ""


class RssScraper:
    """Discover article candidates from one or more feeds for a source."""

    def __init__(
        self,
        spec: SourceSpec,
        session: PoliteSession,
        *,
        limit: int,
        max_pages: int = 1,
    ) -> None:
        self.spec = spec
        self.session = session
        self.limit = max(1, limit)
        self.max_pages = max(1, max_pages)
        self.errors: list[dict[str, str]] = []

    def discover(self) -> list[DiscoveredItem]:
        items: list[DiscoveredItem] = []
        seen: set[str] = set()

        for feed in self.spec.feeds:
            try:
                raw = self.session.get_bytes(
                    feed,
                    accept="application/rss+xml, application/atom+xml, application/xml, text/xml",
                )
            except FetchError as exc:
                self.errors.append({"stage": "feed", "url": feed, "reason": exc.reason})
                continue

            parsed = feedparser.parse(raw)
            for entry in parsed.entries:
                link = entry.get("link") or entry.get("id") or ""
                url = self.spec.canonical_url(link)
                if not url or url in seen or not self.spec.is_article_url(url):
                    continue
                summary, content = _entry_content(entry)
                seen.add(url)
                items.append(
                    DiscoveredItem(
                        url=url,
                        title=_strip_html(entry.get("title") or ""),
                        author=_entry_author(entry),
                        published_at=str(
                            entry.get("published")
                            or entry.get("updated")
                            or entry.get("created")
                            or ""
                        ),
                        summary=summary,
                        content=content,
                        category=_entry_category(entry),
                    )
                )
                if len(items) >= self.limit:
                    return items

        if not items and self.errors:
            first = self.errors[0]
            raise FetchError(first["url"], first["reason"])
        return items
