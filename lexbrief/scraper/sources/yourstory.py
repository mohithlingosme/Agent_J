"""YourStory — Indian startup and technology stories.

Discovery: ``/feed``. Article URLs are date-prefixed
(``/<year>/<month>/<slug>``), which also gives a cheap way to reject author or
tag pages.

Extraction: JSON-LD where present, then the story container.
"""

from __future__ import annotations

from lexbrief.scraper.base import SourceSpec

SOURCE = SourceSpec(
    name="yourstory",
    domain="technology",
    display_name="YourStory",
    base_url="https://yourstory.com",
    kind="rss",
    notes="Site feed; date-prefixed article URLs; JSON-LD with DOM fallback.",
    feeds=("https://yourstory.com/feed",),
    url_patterns=(r"^https://yourstory\.com/\d{4}/\d{2}/[^/]+$",),
    hosts=("yourstory.com", "www.yourstory.com"),
    title_selectors=("h1",),
    author_selectors=(".author-name", ".story-author", '[rel="author"]'),
    date_selectors=("time[datetime]", "time"),
    body_selectors=(".article-content", ".story-content", "article", "main"),
)
