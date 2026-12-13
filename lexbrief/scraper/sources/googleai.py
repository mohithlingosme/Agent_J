"""Google — the AI section of the Google Blog.

Discovery: the AI section RSS feed. Google reorganized its blog paths, so the
feed redirects to ``/innovation-and-ai/technology/ai/rss/``; post URLs vary in
depth under ``blog.google``. The pattern accepts the current top-level sections
and requires at least two path segments, which excludes section index pages.

Extraction: JSON-LD where present, then the article container.
"""

from __future__ import annotations

from bs4 import BeautifulSoup

from lexbrief.scraper.base import SourceSpec


def parse(soup: BeautifulSoup, url: str) -> dict[str, object]:
    """Join the article's paragraph sections, skipping the share/audio widgets."""
    blocks = [
        node.get_text("\n", strip=True)
        for node in soup.select(".uni-article-paragraph")
    ]
    content = "\n\n".join(block for block in blocks if block)
    return {"content": content} if content else {}


SOURCE = SourceSpec(
    name="googleai",
    domain="ai",
    display_name="Google AI Blog",
    base_url="https://blog.google",
    kind="rss",
    notes="AI section RSS; nested blog.google paths; JSON-LD then article container.",
    feeds=("https://blog.google/technology/ai/rss/",),
    url_patterns=(
        r"^https://blog\.google/(?:innovation-and-ai|products-and-platforms|company-news|outreach-initiatives)/.+/[^/]+$",
    ),
    hosts=("blog.google",),
    title_selectors=("h1",),
    author_selectors=(".author-name", '[rel="author"]'),
    date_selectors=("time[datetime]", "time"),
    body_selectors=(".article-content", "article", "main"),
    custom_parse=parse,
)
