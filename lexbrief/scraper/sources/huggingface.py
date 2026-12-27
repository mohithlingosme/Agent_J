"""Hugging Face Blog — AI research and tooling posts.

Discovery: ``/blog/feed.xml``. Post URLs are either ``/blog/<slug>`` or
``/blog/<org>/<slug>`` for organization-hosted posts.

Extraction: the blog renders posts inside an ``article`` element; JSON-LD
``BlogPosting`` supplies title, author and date when present.
"""

from __future__ import annotations

from bs4 import BeautifulSoup, Tag

from lexbrief.scraper.base import SourceSpec


def parse(soup: BeautifulSoup, url: str) -> dict[str, object]:
    """Take the largest direct child of `.blog-content`.

    The smaller siblings are the byline, upvote control and breadcrumb; the
    largest one is the post body.
    """
    root = soup.select_one(".blog-content")
    if not isinstance(root, Tag):
        return {}
    children = [child for child in root.find_all(recursive=False) if isinstance(child, Tag)]
    if not children:
        return {}
    body = max(children, key=lambda child: len(child.get_text(" ", strip=True)))
    return {"content": body.get_text("\n", strip=True)}


SOURCE = SourceSpec(
    name="huggingface",
    domain="ai",
    display_name="Hugging Face Blog",
    base_url="https://huggingface.co",
    kind="rss",
    notes="Blog Atom feed; /blog/<slug> and /blog/<org>/<slug>; article container.",
    feeds=("https://huggingface.co/blog/feed.xml",),
    url_patterns=(r"^https://huggingface\.co/blog/[^/]+(?:/[^/]+)?$",),
    hosts=("huggingface.co", "www.huggingface.co"),
    title_selectors=("h1",),
    author_selectors=(".author-name", '[rel="author"]'),
    date_selectors=("time[datetime]", "time"),
    body_selectors=(".blog-content", ".prose", "article", "main"),
    custom_parse=parse,
)
