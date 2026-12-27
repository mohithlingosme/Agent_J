"""SEBI — circulars.

Discovery: the server-rendered circulars table at
``HomeAction.do?doListing=yes&sid=1&ssid=7``. Every row links to a circular page.

Extraction: SEBI serves the circular body as an embedded PDF, not as HTML. The
scraper therefore stores the title, date, circular number and the PDF URL (in
``attachments``) and marks the record's content as metadata. PDF text extraction
is deliberately out of scope for this phase; when it is added, it belongs in the
processing layer, not in the crawler.

Limitation: the listing uses JavaScript pagination, so only the first page is
read; that is the latest 25-ish circulars.
"""

from __future__ import annotations

import re
from urllib.parse import unquote

from bs4 import BeautifulSoup, Tag

from lexbrief.scraper.base import SourceSpec
from lexbrief.scraper.dates import to_iso

_DATE = re.compile(r"\b([A-Z][a-z]{2}\s+\d{1,2},\s+\d{4})\b")
_PDF = re.compile(r"https?://[^\s'\"<>]+?\.pdf", re.IGNORECASE)


def parse(soup: BeautifulSoup, url: str) -> dict[str, object]:
    title = ""
    heading = soup.select_one("h1")
    if isinstance(heading, Tag):
        title = heading.get_text(" ", strip=True)

    page_text = soup.get_text(" ", strip=True)
    date_match = _DATE.search(page_text)
    published = to_iso(date_match.group(1)) if date_match else ""

    circular = soup.select_one(".id_area")
    circular_no = circular.get_text(" ", strip=True) if isinstance(circular, Tag) else ""

    pdf_urls: list[str] = []
    for frame in soup.select("iframe[src]"):
        src = frame.get("src") or ""
        match = re.search(r"[?&]file=([^&]+)", src)
        candidate = unquote(match.group(1)) if match else src
        if _PDF.search(candidate):
            pdf_urls.append(_PDF.search(candidate).group(0))

    unique_pdfs = list(dict.fromkeys(pdf_urls))[:3]
    content_parts = [title]
    if circular_no:
        content_parts.append(circular_no)
    if date_match:
        content_parts.append(f"Date: {date_match.group(1)}")
    if unique_pdfs:
        content_parts.append("Full circular (PDF): " + unique_pdfs[0])
    content = "\n\n".join(part for part in content_parts if part)

    return {
        "title": title,
        "content": content,
        "published_at": published,
        "category": "circulars",
        "attachments": unique_pdfs,
    }


SOURCE = SourceSpec(
    name="sebi",
    domain="finance",
    display_name="SEBI",
    base_url="https://www.sebi.gov.in",
    kind="html",
    notes="Circulars table; circular body is a PDF, so metadata + PDF URL are stored.",
    listings=(
        "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=1&ssid=7",
    ),
    url_patterns=(r"/legal/circulars/.+_[0-9]+\.html$",),
    hosts=("sebi.gov.in", "www.sebi.gov.in"),
    max_pages_cap=1,
    title_selectors=("h1",),
    body_selectors=("#main-content",),
    custom_parse=parse,
)
