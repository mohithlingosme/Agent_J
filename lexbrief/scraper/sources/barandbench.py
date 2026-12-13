"""Bar & Bench — Indian legal news.

Discovery: ``/feed`` (redirects to ``/stories.rss``). A listing page is declared as
a fallback for days when the feed is empty; the controller switches engines only
when the feed yields no article URLs.

Extraction: JSON-LD ``Article``/``NewsArticle`` with ``articleBody``. The fallback
selectors are the containers the NexLexHub Bar & Bench scraper used, minus the
Playwright "Load more" loop.

Limitation: RSS only exposes the latest stories; older items need the listing
fallback with bounded page depth.
"""

from __future__ import annotations

from lexbrief.scraper.base import SourceSpec

SOURCE = SourceSpec(
    name="barandbench",
    domain="law",
    display_name="Bar & Bench",
    base_url="https://www.barandbench.com",
    kind="rss",
    notes="RSS feed with an HTML listing fallback; JSON-LD article body.",
    feeds=("https://www.barandbench.com/feed",),
    listings=("https://www.barandbench.com/news",),
    url_patterns=(r"/(?:news|columns|dealstreet|judgments|interviews|articles)/.+",),
    hosts=("barandbench.com", "www.barandbench.com"),
    page_param="page",
    max_pages_cap=3,
    title_selectors=("h1",),
    author_selectors=('[rel="author"]', ".author-name", ".author"),
    date_selectors=(".published-date", "time"),
    body_selectors=(".article-body", ".story-body", ".article-content", "article"),
)
