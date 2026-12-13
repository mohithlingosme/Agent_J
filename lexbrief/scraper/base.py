"""Source description shared by the RSS and HTML discovery engines."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

from lexbrief.scraper.http import PoliteSession

# Populated by discover implementations; callables are late-bound by the registry.
DiscoverFn = Callable[[PoliteSession, "SourceSpec", int, int], list["DiscoveredItem"]]
ParseFn = Callable[[object, str], dict[str, object]]


@dataclass(frozen=True)
class DiscoveredItem:
    """One article candidate found on a feed or listing page."""

    url: str
    title: str = ""
    author: str = ""
    published_at: str = ""
    summary: str = ""
    content: str = ""
    category: str = ""


@dataclass(frozen=True)
class SourceSpec:
    """Everything the generic engines need to know about one publisher.

    Source modules own the selectors and the notes; the engines own the crawling
    policy. When a site needs discovery that is not "feed" or "listing anchors",
    it supplies ``custom_discover`` (and optionally ``custom_parse``).
    """

    name: str
    domain: str
    display_name: str
    base_url: str
    kind: str
    notes: str = ""
    # Only used when a publisher's WAF rejects a non-browser User-Agent. The
    # value still carries the LexBrief identifier.
    user_agent: str = ""

    feeds: tuple[str, ...] = ()
    listings: tuple[str, ...] = ()
    url_patterns: tuple[str, ...] = ()
    hosts: tuple[str, ...] = ()

    page_param: str | None = None
    first_page: int = 1
    max_pages_cap: int = 1

    title_selectors: tuple[str, ...] = ("h1",)
    author_selectors: tuple[str, ...] = ()
    date_selectors: tuple[str, ...] = ()
    body_selectors: tuple[str, ...] = ()
    exclude_selectors: tuple[str, ...] = (
        "script",
        "style",
        "noscript",
        "nav",
        "footer",
        "aside",
        "form",
        ".advertisement",
        ".ad",
        ".related",
        ".share",
        ".social",
        ".newsletter",
    )

    keep_query: bool = False
    query_allowlist: tuple[str, ...] = ()

    result_selector: str | None = None
    result_link_selector: str | None = None
    result_title_selector: str | None = None

    custom_discover: DiscoverFn | None = field(default=None, compare=False)
    custom_parse: ParseFn | None = field(default=None, compare=False)

    content_min_chars: int = 120

    def canonical_url(self, href: str) -> str:
        """Absolute, host-checked, fragment-free article URL."""
        if not href:
            return ""
        absolute = urljoin(self.base_url, href.strip())
        parsed = urlparse(absolute)
        if parsed.scheme not in {"http", "https"}:
            return ""
        host = (parsed.hostname or "").lower()
        if host not in self.hosts:
            return ""

        path = re.sub(r"/{2,}", "/", parsed.path)
        if path != "/":
            path = path.rstrip("/")
        if not path:
            path = "/"

        query = ""
        if self.keep_query:
            allowed = set(self.query_allowlist)
            pairs = [
                (key, value)
                for key, value in parse_qsl(parsed.query, keep_blank_values=True)
                if not allowed or key in allowed
            ]
            query = urlencode(sorted(pairs))

        return urlunparse(("https", host, path, "", query, ""))

    def is_article_url(self, url: str) -> bool:
        if not url:
            return False
        host = (urlparse(url).hostname or "").lower()
        if host not in self.hosts:
            return False
        if not self.url_patterns:
            return urlparse(url).path not in {"", "/"}
        return any(re.search(pattern, url, re.IGNORECASE) for pattern in self.url_patterns)
