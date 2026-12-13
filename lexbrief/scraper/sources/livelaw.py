"""Live Law — Indian legal news.

Discovery: section listing pages (``/news-updates``, ``/top-stories``,
``/supreme-court``, ``/high-court``) paginated with ``?page=N``. Live Law does not
publish an RSS feed that responded during development.

Extraction: JSON-LD ``NewsArticle`` supplies headline, author, dates and
``articleBody``; ``[itemprop="articleBody"]`` is the DOM fallback.

Limitation: listing pages render 12 article links each. Author profile pages also
end in a numeric id, so the URL must contain a section path as well.
"""

from __future__ import annotations

from lexbrief.scraper.base import SourceSpec

SOURCE = SourceSpec(
    name="livelaw",
    domain="law",
    display_name="Live Law",
    base_url="https://www.livelaw.in",
    kind="html",
    notes="HTML section listings; JSON-LD + articleBody fallback. No usable RSS feed.",
    listings=(
        "https://www.livelaw.in/news-updates",
        "https://www.livelaw.in/top-stories",
        "https://www.livelaw.in/supreme-court",
        "https://www.livelaw.in/high-court",
    ),
    # Two path segments are required: author profiles also end in a numeric id.
    url_patterns=(r"livelaw\.in/[^/]+/[^/]+-[0-9]{4,}$",),
    hosts=("livelaw.in", "www.livelaw.in"),
    page_param="page",
    max_pages_cap=10,
    title_selectors=("h1",),
    author_selectors=('[rel="author"]', ".author-name", ".author"),
    date_selectors=(".published-date", "time"),
    body_selectors=("[itemprop='articleBody']", "article", "main"),
)
