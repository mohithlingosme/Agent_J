"""OpenAI — company news and research announcements.

Discovery: ``/news/rss.xml``, a long-lived feed (well over a thousand entries).
The controller limit keeps a run to the newest items.

Extraction: OpenAI's pages are client-rendered, but the article text is present
in the delivered HTML; JSON-LD (when supplied) is preferred, then ``article``.
"""

from __future__ import annotations

from lexbrief.scraper.base import SourceSpec

SOURCE = SourceSpec(
    name="openai",
    domain="ai",
    display_name="OpenAI",
    base_url="https://openai.com",
    kind="rss",
    notes="News RSS; /index/<slug> URLs; JSON-LD then article container.",
    feeds=("https://openai.com/news/rss.xml",),
    url_patterns=(r"^https://openai\.com/index/[^/]+$",),
    hosts=("openai.com", "www.openai.com"),
    title_selectors=("h1",),
    author_selectors=('[rel="author"]',),
    date_selectors=("time[datetime]", "time"),
    # OpenAI marks the article body, which keeps the page header card out.
    body_selectors=("[data-toc-content]", "article", "main"),
)
