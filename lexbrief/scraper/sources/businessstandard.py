"""Business Standard — business and finance news.

Discovery: the top-stories and latest-story RSS feeds.

Extraction: JSON-LD ``NewsArticle``; the ``article`` element is the DOM fallback.
Article URLs typically end in ``_1.html``.

Limitation: the site's WAF answers a bare ``LexBrief/0.1`` User-Agent with 403 on
every feed, so this source sends a browser-compatible string that still ends with
the LexBrief identifier.
"""

from __future__ import annotations

from lexbrief.scraper.base import SourceSpec

SOURCE = SourceSpec(
    name="businessstandard",
    domain="business",
    display_name="Business Standard",
    base_url="https://www.business-standard.com",
    kind="rss",
    notes="Top-stories and latest RSS; browser-compatible UA; JSON-LD body with article fallback.",
    user_agent=(
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0 Safari/537.36 LexBrief/0.1"
    ),
    feeds=(
        "https://www.business-standard.com/rss/home_page_top_stories.rss",
        "https://www.business-standard.com/rss/latest.rss",
    ),
    url_patterns=(r"_1\.html$", r"\.html$"),
    hosts=("business-standard.com", "www.business-standard.com"),
    title_selectors=("h1",),
    author_selectors=(".author-name", '[rel="author"]'),
    date_selectors=("time",),
    body_selectors=("[itemprop='articleBody']", "article"),
)
