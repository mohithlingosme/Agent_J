"""Inc42 — Indian startup and technology business news.

Discovery: the site-wide WordPress feed. Article URLs live one level below a
section (``/buzz/<slug>``); slugs may carry percent-encoded characters, so the
pattern accepts any non-slash tail.

Extraction: JSON-LD where present, then the WordPress entry container.
"""

from __future__ import annotations

from lexbrief.scraper.base import SourceSpec

SOURCE = SourceSpec(
    name="inc42",
    domain="technology",
    display_name="Inc42",
    base_url="https://inc42.com",
    kind="rss",
    notes="WordPress feed; JSON-LD with .entry-content fallback.",
    feeds=("https://inc42.com/feed/",),
    url_patterns=(r"^https://inc42\.com/(?:buzz|features|resources|startups|news|podcast)/[^/]+$",),
    hosts=("inc42.com", "www.inc42.com"),
    title_selectors=("h1",),
    author_selectors=(".author-name", '[rel="author"]'),
    date_selectors=("time[datetime]", "time"),
    body_selectors=(".entry-content", ".article-content", "article", "main"),
)
