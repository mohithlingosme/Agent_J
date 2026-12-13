"""Listing-page discovery shared by the HTML-backed sources.

A listing is either a plain page of anchors or a page of result blocks (Indian
Kanoon's search results). Pagination is opt-in through ``page_param`` or a
``{page}`` placeholder; a page that adds no new article URLs ends the crawl, so a
site that ignores the page parameter cannot make the run loop.
"""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from bs4 import BeautifulSoup, Tag

from lexbrief.scraper.base import DiscoveredItem, SourceSpec
from lexbrief.scraper.http import FetchError, PoliteSession


def _page_url(template: str, page: int, spec: SourceSpec) -> str:
    if "{page}" in template:
        return template.format(page=page)
    if page <= spec.first_page or not spec.page_param:
        return template
    parsed = urlparse(template)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query[spec.page_param] = str(page)
    return urlunparse(
        (parsed.scheme, parsed.netloc, parsed.path, parsed.params, urlencode(query), "")
    )


def _listing_category(template: str) -> str:
    path = urlparse(template).path.strip("/")
    if not path:
        return ""
    last = path.split("/")[-1]
    if "." in last or last.lower().endswith((".do", ".aspx")):
        return ""
    return last


class HtmlScraper:
    """Discover article candidates from listing or search-result pages."""

    def __init__(
        self,
        spec: SourceSpec,
        session: PoliteSession,
        *,
        limit: int,
        max_pages: int = 1,
    ) -> None:
        self.spec = spec
        self.session = session
        self.limit = max(1, limit)
        self.max_pages = max(1, min(max_pages, spec.max_pages_cap))
        self.errors: list[dict[str, str]] = []

    def discover(self) -> list[DiscoveredItem]:
        if self.spec.custom_discover is not None:
            return self.spec.custom_discover(
                self.session, self.spec, self.max_pages, self.limit
            )

        items: list[DiscoveredItem] = []
        seen: set[str] = set()

        for template in self.spec.listings:
            category = _listing_category(template)
            for page in range(self.spec.first_page, self.spec.first_page + self.max_pages):
                url = _page_url(template, page, self.spec)
                try:
                    html = self.session.get_text(url)
                except FetchError as exc:
                    self.errors.append({"stage": "listing", "url": url, "reason": exc.reason})
                    break

                found = self._parse_listing(html, category)
                added = 0
                for item in found:
                    if item.url in seen:
                        continue
                    seen.add(item.url)
                    items.append(item)
                    added += 1
                    if len(items) >= self.limit:
                        return items
                if added == 0:
                    break

        if not items and self.errors:
            first = self.errors[0]
            raise FetchError(first["url"], first["reason"])
        return items

    def _parse_listing(self, html: str, category: str) -> list[DiscoveredItem]:
        soup = BeautifulSoup(html or "", "html.parser")
        items: list[DiscoveredItem] = []

        if self.spec.result_selector:
            blocks = soup.select(self.spec.result_selector)
            for block in blocks:
                if not isinstance(block, Tag):
                    continue
                link_selector = self.spec.result_link_selector or "a[href]"
                anchor = block.select_one(link_selector)
                if not isinstance(anchor, Tag):
                    continue
                url = self.spec.canonical_url(anchor.get("href") or "")
                if not url or not self.spec.is_article_url(url):
                    continue
                title = ""
                if self.spec.result_title_selector:
                    title_tag = block.select_one(self.spec.result_title_selector)
                    if isinstance(title_tag, Tag):
                        title = title_tag.get_text(" ", strip=True)
                if not title:
                    title = anchor.get_text(" ", strip=True)
                items.append(DiscoveredItem(url=url, title=title, category=category))
            return items

        for anchor in soup.select("a[href]"):
            url = self.spec.canonical_url(anchor.get("href") or "")
            if not url or not self.spec.is_article_url(url):
                continue
            items.append(
                DiscoveredItem(
                    url=url,
                    title=anchor.get_text(" ", strip=True),
                    category=category,
                )
            )
        return items
