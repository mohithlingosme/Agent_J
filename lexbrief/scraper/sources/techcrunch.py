"""TechCrunch — technology and AI industry news.

Discovery: the main feed. Article URLs are date-prefixed
(``/<year>/<month>/<day>/<slug>``).

Extraction: TechCrunch usually embeds an ``articleBody`` in JSON-LD; the
``.entry-content`` container is the DOM fallback.
"""

from __future__ import annotations

from lexbrief.scraper.base import SourceSpec

SOURCE = SourceSpec(
    name="techcrunch",
    domain="technology",
    display_name="TechCrunch",
    base_url="https://techcrunch.com",
    kind="rss",
    notes="Main feed; date-prefixed article URLs; JSON-LD with .entry-content fallback.",
    feeds=("https://techcrunch.com/feed/",),
    url_patterns=(r"^https://techcrunch\.com/\d{4}/\d{2}/\d{2}/[^/]+$",),
    hosts=("techcrunch.com", "www.techcrunch.com"),
    title_selectors=("h1",),
    author_selectors=(".author a", '[rel="author"]'),
    date_selectors=("time[datetime]", "time"),
    body_selectors=(".entry-content", "article", "main"),
)
