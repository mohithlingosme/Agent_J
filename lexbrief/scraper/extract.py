"""Generic article extraction with JSON-LD, meta and selector fallbacks.

Order matters. JSON-LD is the most reliable when a publisher supplies it; meta
tags cover the date/author; body selectors are the fallback when JSON-LD omits
``articleBody``. Feed content is the final fallback, so a paywalled article still
yields the summary the feed published instead of an empty record.
"""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import re
from typing import Any, Iterable
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from lexbrief.scraper.base import DiscoveredItem, SourceSpec
from lexbrief.scraper.dates import to_iso
from lexbrief.scraper.dates import utc_now_iso

MAX_CONTENT_CHARS = 200_000

_META_TITLE = ("og:title", "twitter:title")
_META_AUTHOR = ("author", "article:author")
_META_DATE = (
    "article:published_time",
    "datePublished",
    "date",
    "pubdate",
    "publish-date",
    "publication_date",
    "og:published_time",
    "dc.date",
    "dc.date.issued",
)
_META_DESCRIPTION = ("description", "og:description", "twitter:description")
_META_CANONICAL = ("og:url", "twitter:url")

_NOISE_LINE = re.compile(
    r"^(?:advertisement|advertisements|also read|read more|read also|related stories|"
    r"recommended stories|most read|trending now|share this|share on|follow us|"
    r"subscribe(?: now)?|sign up|download the app|listen to this article|"
    r"comments?|leave a comment|skip to main content|back to top|in brief|"
    r"posted\s*:.*|image credits?\s*:.*|"
    r"\d{1,2}:\d{2}\s*(?:am|pm)\s+[a-z]{2,4}\s*[·|].*|"
    r"share|copy link|x\.com|facebook|linkedin|mail|listen to article|"
    r"your browser does not support the audio element|read ai-generated summary|"
    r"voice|speed|\d+(?:\.\d+)?x|back to articles|team|article|published|"
    r"upvote|follow|loading(?:…|\.\.\.)?|"
    r"\d+\s*(?:kb|mb|gb)|"
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|"
    r"dec(?:ember)?)\s+\d{1,2},\s+\d{4})$",
    re.IGNORECASE,
)


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = html_lib.unescape(str(value)).replace("\xa0", " ").replace("\u200b", "")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def value_to_text(value: Any) -> str:
    """Flatten the shapes JSON-LD uses for author/description/url."""
    if value is None:
        return ""
    if isinstance(value, str):
        return clean_text(value)
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        for key in ("name", "headline", "url", "@id", "givenName"):
            if key in value:
                return value_to_text(value[key])
        return ""
    if isinstance(value, (list, tuple)):
        parts = [value_to_text(item) for item in value]
        return ", ".join(part for part in parts if part)
    return clean_text(value)


def _author_text(value: Any) -> str:
    if isinstance(value, dict):
        given = clean_text(value.get("givenName"))
        family = clean_text(value.get("familyName"))
        if given or family:
            return " ".join(part for part in (given, family) if part)
        return clean_text(value.get("name"))
    if isinstance(value, list):
        names: list[str] = []
        for item in value:
            name = _author_text(item)
            if name and name not in names:
                names.append(name)
        return ", ".join(names)
    return clean_text(value)


def json_ld_objects(soup: BeautifulSoup) -> list[dict[str, Any]]:
    objects: list[dict[str, Any]] = []
    for script in soup.select('script[type="application/ld+json"]'):
        raw = script.string or script.get_text()
        raw = (raw or "").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        _flatten_json_ld(data, objects)
    return objects


def _flatten_json_ld(data: Any, out: list[dict[str, Any]]) -> None:
    if isinstance(data, list):
        for item in data:
            _flatten_json_ld(item, out)
        return
    if not isinstance(data, dict):
        return
    out.append(data)
    graph = data.get("@graph")
    if isinstance(graph, (list, dict)):
        _flatten_json_ld(graph, out)
    main = data.get("mainEntity")
    if isinstance(main, (list, dict)):
        _flatten_json_ld(main, out)


def _is_article_type(value: Any) -> bool:
    types = value if isinstance(value, list) else [value]
    return any(
        isinstance(item, str)
        and any(token in item for token in ("Article", "BlogPosting", "Posting", "Report"))
        for item in types
    )


def best_json_ld_article(objects: Iterable[dict[str, Any]]) -> dict[str, Any] | None:
    candidates = [obj for obj in objects if _is_article_type(obj.get("@type"))]
    if not candidates:
        return None
    return max(
        candidates,
        key=lambda obj: (
            len(str(obj.get("articleBody") or "")),
            bool(obj.get("headline")),
            bool(obj.get("datePublished")),
        ),
    )


def meta_content(soup: BeautifulSoup, keys: Iterable[str]) -> str:
    for key in keys:
        for attribute in ("property", "name", "itemprop"):
            tag = soup.find("meta", attrs={attribute: key})
            if isinstance(tag, Tag):
                content = clean_text(tag.get("content"))
                if content:
                    return content
    return ""


def first_text(soup: BeautifulSoup, selectors: Iterable[str]) -> str:
    for selector in selectors:
        try:
            tag = soup.select_one(selector)
        except Exception:
            continue
        if isinstance(tag, Tag):
            text = clean_text(tag.get_text(" ", strip=True))
            if text:
                return text
    return ""


def first_attr(soup: BeautifulSoup, selectors: Iterable[str], attribute: str) -> str:
    for selector in selectors:
        try:
            tag = soup.select_one(selector)
        except Exception:
            continue
        if isinstance(tag, Tag):
            value = clean_text(tag.get(attribute))
            if value:
                return value
    return ""


def _strip_noise(soup: BeautifulSoup, tag: Tag, selectors: Iterable[str]) -> None:
    for selector in selectors:
        try:
            for node in tag.select(selector):
                node.decompose()
        except Exception:
            continue


def clean_body(text: str, *, drop: Iterable[str] = (), title: str = "", author: str = "") -> str:
    dropped = {clean_text(value).casefold() for value in drop if clean_text(value)}
    if title:
        dropped.add(clean_text(title).casefold())
    if author:
        dropped.add(clean_text(author).casefold())

    lines: list[str] = []
    for raw_line in text.splitlines():
        line = clean_text(raw_line)
        if not line:
            continue
        folded = line.casefold()
        if folded in dropped or _NOISE_LINE.match(line):
            continue
        if len(line) <= 2 and line not in {"I", "V", "X"}:
            continue
        lines.append(line)
    return "\n\n".join(lines)


def _body_from_selector(
    soup: BeautifulSoup,
    selectors: Iterable[str],
    exclude: Iterable[str],
    min_chars: int,
) -> tuple[str, str]:
    """First specific selector with a usable body, else the longest match.

    Selectors are ordered most-specific first. Stopping at the first one that
    clears ``min_chars`` keeps an outer ``main`` (which also carries navigation)
    from beating the article container just because it is longer.
    """
    best_text = ""
    best_selector = ""
    for selector in selectors:
        try:
            nodes = soup.select(selector)
        except Exception:
            continue
        selector_text = ""
        for node in nodes[:5]:
            if not isinstance(node, Tag):
                continue
            _strip_noise(soup, node, exclude)
            text = clean_text(node.get_text("\n", strip=True))
            if len(text) > len(selector_text):
                selector_text = text
        if len(selector_text) > len(best_text):
            best_text, best_selector = selector_text, selector
        if len(selector_text) >= min_chars:
            return selector_text, selector
    return best_text, best_selector


def _json_ld_value(article: dict[str, Any], key: str) -> str:
    value = article.get(key)
    if key == "author":
        return _author_text(value)
    return value_to_text(value)


def _is_pdf_url(url: str) -> bool:
    """A direct PDF path, not a viewer such as ``/web/?file=...pdf``."""
    return urlparse(url).path.lower().endswith(".pdf")


def _attachments(soup: BeautifulSoup, base_url: str, custom: dict[str, Any]) -> list[str]:
    """PDF links on the page, plus anything a custom parser already found.

    Nothing is downloaded here; the list is metadata for the processing stage.
    Capped so a page full of unrelated PDFs cannot bloat the record.
    """
    urls: list[str] = []

    custom_urls = custom.get("attachments") or []
    if isinstance(custom_urls, str):
        custom_urls = [custom_urls]
    if isinstance(custom_urls, (list, tuple)):
        urls.extend(clean_text(url) for url in custom_urls if clean_text(url))

    for anchor in soup.select("a[href]"):
        href = clean_text(anchor.get("href"))
        if not _is_pdf_url(urljoin(base_url, href)):
            continue
        # Site-wide footer documents (accessibility statements, compliance
        # notices) are not attachments of this article.
        if anchor.find_parent(["footer"]) or anchor.find_parent(class_="footer"):
            continue
        urls.append(urljoin(base_url, href))

    for node in soup.select("iframe[src], embed[src], object[data]"):
        raw = clean_text(node.get("src") or node.get("data"))
        if _is_pdf_url(urljoin(base_url, raw)):
            urls.append(urljoin(base_url, raw))

    unique: list[str] = []
    for url in urls:
        if url.startswith(("http://", "https://")) and url not in unique:
            unique.append(url)
    return unique[:5]


def extract_article(
    spec: SourceSpec,
    html: str,
    url: str,
    fallback: DiscoveredItem | None = None,
) -> dict[str, Any] | None:
    """Turn one article page into the stored record, or ``None`` without a title."""
    soup = BeautifulSoup(html or "", "html.parser")
    fallback = fallback or DiscoveredItem(url=url)

    custom: dict[str, Any] = {}
    if spec.custom_parse is not None:
        try:
            custom = spec.custom_parse(soup, url) or {}
        except Exception:
            custom = {}

    ld = best_json_ld_article(json_ld_objects(soup)) or {}

    title = clean_text(custom.get("title")) or _json_ld_value(ld, "headline")
    title = title or meta_content(soup, _META_TITLE) or first_text(soup, spec.title_selectors)
    if not title:
        title = clean_text(soup.title.get_text(" ", strip=True) if soup.title else "")

    author = (
        clean_text(custom.get("author"))
        or _author_text(ld.get("author"))
        or meta_content(soup, _META_AUTHOR)
        or first_text(soup, spec.author_selectors)
        or clean_text(fallback.author)
    )

    published_raw = (
        clean_text(custom.get("published_at"))
        or _json_ld_value(ld, "datePublished")
        or meta_content(soup, _META_DATE)
        or first_attr(soup, ("time[datetime]",), "datetime")
        or first_text(soup, spec.date_selectors)
        or clean_text(fallback.published_at)
    )
    published_at = to_iso(published_raw)

    summary = (
        clean_text(custom.get("summary"))
        or _json_ld_value(ld, "description")
        or meta_content(soup, _META_DESCRIPTION)
        or clean_text(fallback.summary)
    )

    body = clean_text(custom.get("content"))
    body_source = "custom" if body else ""
    if not body:
        ld_body = _json_ld_value(ld, "articleBody")
        if len(ld_body) >= spec.content_min_chars:
            body, body_source = ld_body, "json_ld"

    if not body:
        body, selector = _body_from_selector(
            soup, spec.body_selectors, spec.exclude_selectors, spec.content_min_chars
        )
        if body:
            body_source = f"selector:{selector}"

    if not body:
        for selector in ("article", "main"):
            tag = soup.select_one(selector)
            if isinstance(tag, Tag):
                _strip_noise(soup, tag, spec.exclude_selectors)
                candidate = clean_text(tag.get_text("\n", strip=True))
                if len(candidate) > len(body):
                    body, body_source = candidate, f"selector:{selector}"

    if len(body) < spec.content_min_chars and len(fallback.content) > len(body):
        body, body_source = clean_text(fallback.content), "feed_content"
    if len(body) < spec.content_min_chars and len(fallback.summary) > len(body):
        body, body_source = clean_text(fallback.summary), "feed_summary"

    body = clean_body(body, drop=(summary,), title=title, author=author)

    canonical_raw = (
        clean_text(custom.get("canonical_url"))
        or _json_ld_value(ld, "url")
        or meta_content(soup, _META_CANONICAL)
        or first_attr(soup, ('link[rel="canonical"]',), "href")
        or url
    )
    canonical = spec.canonical_url(canonical_raw) or spec.canonical_url(url) or url

    if not title:
        return None

    truncated = len(body) > MAX_CONTENT_CHARS
    if truncated:
        body = body[:MAX_CONTENT_CHARS].rsplit(" ", 1)[0]
    if body_source.startswith("selector:") and truncated:
        body_source += "+truncated"

    return {
        "article_id": hashlib.sha1(canonical.encode("utf-8")).hexdigest()[:16],
        "source": spec.name,
        "domain": spec.domain,
        "url": spec.canonical_url(url) or url,
        "canonical_url": canonical,
        "title": title,
        "author": author,
        "published_at": published_at,
        "summary": summary[:2000],
        "content": body,
        "content_chars": len(body),
        "content_source": body_source or "none",
        "content_truncated": truncated,
        "category": clean_text(custom.get("category")) or fallback.category,
        "attachments": _attachments(soup, spec.base_url, custom),
        "fetched_at": utc_now_iso(),
    }
