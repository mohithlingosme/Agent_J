"""Mohith's Brief — the SEO studio.

Four modules, one purpose: turn a brief into the metadata a page needs, without ever claiming to
know something the machine does not.

:mod:`~lexbrief.seo.onpage`
    Pure text work. Slugs, title tags and meta descriptions inside character budgets, focus terms
    counted *in the page*, heading structure, links, alt text, and the per-record findings.

:mod:`~lexbrief.seo.structured`
    The artefacts a site consumes: a `NewsArticle` JSON-LD block, `sitemap.xml`, and the `seo_*`
    front-matter lines the export carries. Deterministic to the byte.

:mod:`~lexbrief.seo.audit`
    Technical checks over the exported *files* — duplicate slugs, broken internal links, missing
    or unreadable JSON-LD, sitemap entries that point at nothing, published briefs with no file.

:mod:`~lexbrief.seo.studio`
    The database-facing layer: build and store records in ``seo_records``, summarise them, find
    cannibalisation candidates and internal-link suggestions, and walk a content item to
    ``seo_ready`` through the lifecycle.

What this package never does: invent a keyword volume, a difficulty score, a ranking position, or
an author; block an approval (that is the evidence gate's job, alone); or reach the network to
"check" a URL. Those absences are enforced in code and pinned by tests, not left to convention.
"""

from __future__ import annotations

from lexbrief.seo.audit import audit_exports, audit_file, duplicate_slugs
from lexbrief.seo.onpage import build as build_record
from lexbrief.seo.studio import (
    HONEST_NOTE,
    SeoError,
    build_all,
    build_for_item,
    link_suggestions,
    load,
    mark_ready,
    overlaps,
    render_markdown,
    store,
    summary,
)
from lexbrief.seo.structured import (
    export_bundle,
    news_article,
    render_jsonld,
    sitemap,
    sitemap_entries,
)

__all__ = [
    "HONEST_NOTE",
    "SeoError",
    "audit_exports",
    "audit_file",
    "build_all",
    "build_for_item",
    "build_record",
    "duplicate_slugs",
    "export_bundle",
    "link_suggestions",
    "load",
    "mark_ready",
    "news_article",
    "overlaps",
    "render_jsonld",
    "render_markdown",
    "sitemap",
    "sitemap_entries",
    "store",
    "summary",
]
