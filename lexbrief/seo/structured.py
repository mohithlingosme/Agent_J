"""The publishable SEO artefacts: a JSON-LD block, a sitemap, and the front-matter fields.

Two rules shape everything in this file.

**Only fields the machine can support.** A `NewsArticle` block tempts you to fill in an
`image`, an `author`, a `publisher.logo`, a `wordCount` that "looks right". Each of those would
be a claim about the page that this build has no evidence for, so they are omitted until the
thing they describe exists — a media asset in `media_assets`, a byline in the brief. A validator
will complain about the gaps. That complaint is accurate, and the audit in
:mod:`lexbrief.seo.audit` reports it as `info` rather than papering over it.

**Byte-for-byte determinism.** The sitemap and the block are built with sorted input, no clock
and no dict iteration order that could vary, so a rebuild of an unchanged export produces an
identical file. A changed file therefore means changed content, which is the only reason a
deploy should ever run.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import quote, urlparse
from xml.sax.saxutils import escape

#: The publication the page belongs to. Overridable without touching config.py, because this is
#: presentation metadata rather than pipeline configuration.
DEFAULT_SITE_NAME = "Mohith's Brief"

SCHEMA_CONTEXT = "https://schema.org"

_WHITESPACE = re.compile(r"\s+")


def site_name() -> str:
    return (os.getenv("LEXBRIEF_SITE_NAME") or DEFAULT_SITE_NAME).strip() or DEFAULT_SITE_NAME


def base_host(base_url: str) -> str:
    """The origin of the site, for the one place a URL host is needed."""
    parsed = urlparse(str(base_url or ""))
    return parsed.netloc or ""


def absolute(base_url: str, path: str) -> str:
    base = str(base_url or "").rstrip("/")
    tail = str(path or "").lstrip("/")
    if not base or not tail:
        return base
    return f"{base}/{tail}"


# -- JSON-LD ---------------------------------------------------------------


def news_article(
    brief: Mapping[str, Any],
    *,
    base_url: str = "",
    filename: str = "",
    url: str = "",
    sources: Sequence[Mapping[str, Any]] = (),
    seo: Mapping[str, Any] | None = None,
    site: str | None = None,
) -> dict[str, Any]:
    """The `NewsArticle` object for one published brief, from stored fields only.

    ``url`` wins over ``filename`` so a caller that already resolved the canonical URL is not
    asked to repeat the base; ``seo`` is the record from :mod:`lexbrief.seo.onpage`, whose
    ``description`` and ``focus_terms`` are used rather than a re-derived summary, so the block
    and `seo_records` can never disagree.
    """
    page_url = url or (absolute(base_url, f"brief/{quote(str(filename))}") if filename else "")
    record = seo or {}
    headline = _collapse(brief.get("headline")) or "Untitled brief"
    description = _collapse((record.get("meta_description") or {}).get("text"))
    published = _iso(brief.get("published_at") or brief.get("created_at"))
    modified = _iso(brief.get("published_at") or brief.get("updated_at") or brief.get("created_at"))
    urls = _source_urls(sources, record.get("outbound_links") or ())

    block: dict[str, Any] = {
        "@context": SCHEMA_CONTEXT,
        "@type": "NewsArticle",
        "headline": headline,
        "url": page_url,
        "mainEntityOfPage": {"@type": "WebPage", "@id": page_url} if page_url else "",
        "inLanguage": "en",
        "publisher": {"@type": "Organization", "name": site or site_name()},
    }
    if description:
        block["description"] = description
    if published:
        block["datePublished"] = published
    if modified:
        block["dateModified"] = modified
    if urls:
        # `isBasedOn` is the honest property here: these are the sources the synthesis read, not
        # a claim about who wrote them.
        block["isBasedOn"] = urls
    about = [
        {"@type": "Thing", "name": str(row.get("term"))}
        for row in (record.get("focus_terms") or [])
        if row.get("term")
    ]
    if about:
        block["about"] = about
    domain = _collapse(brief.get("domain"))
    if domain:
        block["articleSection"] = domain
    return {key: value for key, value in block.items() if value not in ("", None, [])}


def render_jsonld(block: Mapping[str, Any], *, indent: int = 2) -> str:
    """The `<script>` element, HTML-escaped so a quote in a headline cannot end the tag.

    `<`, `>` and `&` inside a JSON string are the only characters that can break out of an
    inline script; escaping them to `\\u003c` style keeps the JSON valid once the browser parses
    it and keeps the HTML parseable.
    """
    payload = json.dumps(block, ensure_ascii=False, indent=indent, sort_keys=False)
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return f'<script type="application/ld+json">\n{payload}\n</script>'


def jsonld_from_script(markup: str) -> dict[str, Any] | None:
    """Read a JSON-LD block back out of a rendered page. Used by the audit and the tests."""
    match = re.search(
        r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        markup or "",
        re.S | re.I,
    )
    if not match:
        return None
    try:
        parsed = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


# -- front matter ----------------------------------------------------------


def front_matter_lines(record: Mapping[str, Any]) -> list[str]:
    """`seo_*` keys for the export's YAML block.

    Prefixed rather than bare (`slug`, `title`) because a static site generator owns those names
    and silently overriding one is a worse surprise than a slightly verbose key.
    """
    title = record.get("title_tag") or {}
    description = record.get("meta_description") or {}
    terms = [row.get("term") for row in (record.get("focus_terms") or []) if row.get("term")]
    lines = [
        f"seo_slug: {_yaml(record.get('slug'))}",
        f"seo_title: {_yaml(title.get('text'))}",
        f"seo_description: {_yaml(description.get('text'))}",
        f"seo_focus_terms: {json.dumps(terms, ensure_ascii=False)}",
        f"seo_score: {int(record.get('score') or 0)}",
        f"seo_measured_with: {_yaml(record.get('measured_with'))}",
        "seo_keyword_data: not_connected",
        "seo_ranking_data: not_connected",
    ]
    if record.get("canonical_url"):
        lines.insert(1, f"seo_canonical: {_yaml(record['canonical_url'])}")
    return lines


# -- sitemap ---------------------------------------------------------------


def sitemap(entries: Iterable[Mapping[str, Any]], *, base_url: str = "") -> str:
    """`<urlset>` for the exported briefs, newest first, ties broken by location.

    ``lastmod`` is only emitted when the piece has a real timestamp. A sitemap full of the day
    it was generated is a lie that search engines eventually notice, so an unknown date is left
    out rather than filled in.
    """
    rows = sorted(
        entries,
        key=lambda row: (str(row.get("lastmod") or ""), str(row.get("loc") or "")),
        reverse=True,
    )
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for row in rows:
        loc = str(row.get("loc") or "")
        if not loc:
            continue
        lines.append("  <url>")
        lines.append(f"    <loc>{escape(loc)}</loc>")
        lastmod = str(row.get("lastmod") or "")
        if lastmod:
            lines.append(f"    <lastmod>{escape(lastmod[:10])}</lastmod>")
        lines.append("  </url>")
    lines.append("</urlset>")
    return "\n".join(lines) + "\n"


def sitemap_entries(
    rows: Sequence[Mapping[str, Any]], *, base_url: str = "", prefix: str = "brief/"
) -> list[dict[str, str]]:
    """Pairs of (loc, lastmod) from published brief rows and their export filenames."""
    out: list[dict[str, str]] = []
    for row in rows:
        filename = str(row.get("filename") or "")
        if not filename:
            continue
        out.append(
            {
                "loc": absolute(base_url, f"{prefix}{quote(filename)}"),
                "lastmod": _iso(row.get("published_at") or row.get("updated_at") or ""),
            }
        )
    return out


def parse_sitemap(xml_text: str) -> list[dict[str, str]]:
    """The inverse, for the audit: locations and dates actually present in the file."""
    out: list[dict[str, str]] = []
    for block in re.findall(r"<url>(.*?)</url>", xml_text or "", re.S):
        loc = re.search(r"<loc>(.*?)</loc>", block, re.S)
        lastmod = re.search(r"<lastmod>(.*?)</lastmod>", block, re.S)
        if loc:
            out.append(
                {
                    "loc": _unescape(loc.group(1).strip()),
                    "lastmod": _unescape(lastmod.group(1).strip()) if lastmod else "",
                }
            )
    return out


# -- the export bundle -----------------------------------------------------


def export_bundle(
    brief: Mapping[str, Any],
    sources: Sequence[Mapping[str, Any]] = (),
    *,
    base_url: str = "",
    filename: str = "",
    markdown: str = "",
    now: str = "",
) -> dict[str, Any]:
    """Everything one exported page needs: the record, its front-matter lines, its JSON-LD.

    This is the seam :mod:`lexbrief.publishing` calls, and it takes no connection. The export path
    already has the brief row and its sources in hand, and asking for a database here would mean an
    export could fail on a lookup it does not need — worse, it would make ``export-briefs`` depend
    on a content item existing, which for a brief written before the item mirror is exactly the
    case where it does not.

    A failure anywhere in here must not stop a publish, so the caller wraps it; nothing in this
    function reaches a network, a model or a clock (``now`` is passed in).
    """
    from lexbrief.seo import onpage

    record = onpage.build(
        brief_id=str(brief.get("brief_id") or ""),
        brief=brief,
        base_url=base_url,
        sources=sources,
        markdown=markdown,
        filename=filename,
        now=now,
    )
    block = news_article(
        brief,
        base_url=base_url,
        filename=filename,
        url=record.get("canonical_url") or "",
        sources=sources,
        seo=record,
    )
    return {
        "record": record,
        "front_matter": front_matter_lines(record),
        "jsonld_block": render_jsonld(block),
        "jsonld": block,
    }


def timestamp(value: object) -> str:
    """Public form of the ISO formatter: ``""`` when the stored value cannot be read."""
    return _iso(value)


# -- small helpers ---------------------------------------------------------


def _collapse(value: object) -> str:
    return _WHITESPACE.sub(" ", str(value or "")).strip()


def _yaml(value: object) -> str:
    return json.dumps(str(value or ""), ensure_ascii=False)


def _iso(value: object) -> str:
    """An ISO-8601 string, or "" when the stored timestamp cannot be read.

    Never substitutes "now": a date the piece does not have is worse than a missing field.
    """
    from datetime import datetime, timezone

    text = str(value or "").strip()
    if not text:
        return ""
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def _source_urls(
    sources: Sequence[Mapping[str, Any]], links: Iterable[Mapping[str, Any]]
) -> list[str]:
    urls: list[str] = []
    for row in list(sources) + list(links):
        url = str(row.get("url") or row.get("href") or "").strip()
        if url.startswith(("http://", "https://")) and url not in urls:
            urls.append(url)
    return urls


def _unescape(value: str) -> str:
    from xml.sax.saxutils import unescape

    return unescape(value or "", {"&quot;": '"', "&apos;": "'"})
