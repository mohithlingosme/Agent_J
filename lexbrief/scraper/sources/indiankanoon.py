"""Indian Kanoon — Supreme Court judgments.

Discovery: the search endpoint with a date window and ``doctypes:supremecourt``,
sorted newest first. This is the same document source NexLexHub's judicial
scrapers read; the text-extraction pattern here is adapted from
``judicial_precedent/scraper/high_court/*.py``.

Extraction: ``h2.doc_title`` for the case name and ``article p, article pre`` for
the judgment text. There is no JSON-LD on document pages.

Limitations:
* Anonymous search shows one page of ten results; deeper pages require signing in,
  so ``max_pages_cap`` is 1.
* A long judgment is capped at 200 000 characters by the shared extractor.
* The date is embedded in the title (``... on 27 May, 2026``).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from bs4 import BeautifulSoup, Tag

from lexbrief.scraper.base import DiscoveredItem, SourceSpec
from lexbrief.scraper.dates import parse_date, to_iso
from lexbrief.scraper.http import FetchError, PoliteSession

SEARCH_DAYS = 30
_TRAILING_DATE = re.compile(
    r"\s+on\s+\d{1,2}\s+[A-Za-z]{3,9},?\s+\d{4}\s*$", re.IGNORECASE
)
_DOCFRAGMENT = re.compile(r"/docfragment/(\d+)/")


def _title_from(text: str) -> str:
    return _TRAILING_DATE.sub("", (text or "").strip()).strip()


def _doc_url(block: Tag, spec: SourceSpec) -> str:
    full = block.select_one("a[href*='/doc/']")
    if isinstance(full, Tag):
        return spec.canonical_url(full.get("href") or "")
    title_link = block.select_one("h4.result_title a[href]")
    if isinstance(title_link, Tag):
        match = _DOCFRAGMENT.search(title_link.get("href") or "")
        if match:
            return spec.canonical_url(f"/doc/{match.group(1)}/")
    return ""


def discover(
    session: PoliteSession,
    spec: SourceSpec,
    max_pages: int,
    limit: int,
) -> list[DiscoveredItem]:
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=SEARCH_DAYS)
    form = (
        f"fromdate:{start.day}-{start.month}-{start.year} "
        f"todate:{today.day}-{today.month}-{today.year} "
        "doctypes:supremecourt"
    )
    items: list[DiscoveredItem] = []
    seen: set[str] = set()
    errors: list[str] = []

    for page in range(max(1, min(max_pages, spec.max_pages_cap))):
        suffix = f"&page={page}" if page else ""
        url = (
            f"{spec.base_url}/search/?formInput={quote(form, safe='')}"
            f"&sortby=date{suffix}"
        )
        try:
            html = session.get_text(url)
        except FetchError as exc:
            errors.append(exc.reason)
            break

        soup = BeautifulSoup(html, "html.parser")
        added = 0
        for block in soup.select("article.result"):
            article_url = _doc_url(block, spec)
            if not article_url or article_url in seen:
                continue
            title_tag = block.select_one("h4.result_title")
            raw_title = title_tag.get_text(" ", strip=True) if isinstance(title_tag, Tag) else ""
            court = block.select_one(".docsource")
            seen.add(article_url)
            added += 1
            items.append(
                DiscoveredItem(
                    url=article_url,
                    title=_title_from(raw_title),
                    author=court.get_text(" ", strip=True) if isinstance(court, Tag) else "",
                    published_at=to_iso(parse_date(raw_title)),
                    category="supreme-court",
                )
            )
            if len(items) >= limit:
                return items
        if added == 0:
            break

    if not items and errors:
        raise FetchError(url, errors[0])
    return items


def parse(soup: BeautifulSoup, url: str) -> dict[str, object]:
    title_tag = soup.select_one("h2.doc_title")
    raw_title = title_tag.get_text(" ", strip=True) if isinstance(title_tag, Tag) else ""
    article = soup.select_one("article")
    paragraphs: list[str] = []
    if isinstance(article, Tag):
        for node in article.select("p, pre"):
            text = node.get_text(" ", strip=True)
            if text:
                paragraphs.append(text)

    court = soup.select_one(".docsource_main")
    return {
        "title": _title_from(raw_title),
        "content": "\n\n".join(paragraphs),
        "author": court.get_text(" ", strip=True) if isinstance(court, Tag) else "",
        "published_at": to_iso(parse_date(raw_title)),
        "category": "supreme-court",
    }


SOURCE = SourceSpec(
    name="indiankanoon",
    domain="law",
    display_name="Indian Kanoon",
    base_url="https://indiankanoon.org",
    kind="html",
    notes="Date-windowed Supreme Court search; judgment text from article p/pre.",
    url_patterns=(r"/doc/\d+$",),
    hosts=("indiankanoon.org", "www.indiankanoon.org"),
    max_pages_cap=1,
    title_selectors=("h2.doc_title",),
    author_selectors=(".docsource_main",),
    body_selectors=("article",),
    custom_discover=discover,
    custom_parse=parse,
)
