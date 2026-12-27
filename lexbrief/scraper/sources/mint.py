"""Mint — business and finance news.

Discovery: ``/rss/news``. Article URLs end in ``.html``.
Extraction: JSON-LD ``NewsArticle`` (headline, author, date, articleBody); the
``.storyContent`` container is the DOM fallback.
"""

from __future__ import annotations

from lexbrief.scraper.base import SourceSpec

SOURCE = SourceSpec(
    name="mint",
    domain="business",
    display_name="Mint",
    base_url="https://www.livemint.com",
    kind="rss",
    notes="RSS news feed; JSON-LD body with .storyContent fallback.",
    feeds=("https://www.livemint.com/rss/news",),
    url_patterns=(r"\.html$",),
    hosts=("livemint.com", "www.livemint.com"),
    title_selectors=("h1",),
    author_selectors=(".author-name", '[rel="author"]'),
    date_selectors=("time",),
    body_selectors=(".storyContent", "article", "main"),
)
