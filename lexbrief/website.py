"""Website pages, CMS workflow, SEO audit, staging deploys and rollbacks (spec §12, FR-044/045/046/047/049).

The module is the CMS-neutral website layer: it stores pages and their revisions in the
local database (schema v15), moves them through the editorial workflow
(``draft`` → ``in_review`` → ``approved`` → ``published`` → ``unpublished`` / ``archived``),
renders them as static semantic HTML with canonical URLs, JSON-LD, sitemap, robots.txt,
RSS and redirects, audits the result, and records content-addressed deployments.

Design rules that the code keeps:

* **A page is live only after an owner approval.** ``approve_page`` records the
  ``approved_revision``; ``publish_page`` only accepts a revision whose number equals
  the approved one. Editing after approval resets the approval.
* **Revisions are immutable snapshots.** Every edit or autosave appends a new
  ``site_page_revisions`` row; a published page keeps serving its ``published_revision``
  while a newer draft is being worked on.
* **Destructive actions need explicit owner confirmation.** ``archive_page`` refuses a
  call that does not carry ``confirm=True`` and an ``owner`` actor.
* **A deploy is not a publish until proof exists.** ``publish_release`` only marks a
  release ``verified`` when the verifier passes (the default verifier is the local
  site audit over the built directory). With no publisher configured it leaves the
  release ``built`` and says so.
* **Production deploys need a recorded owner approval reference** and rollbacks republish
  a previously verified build directory with a new ledger row that names its source.
* **Nothing here calls the network.** Building writes files; publishing calls the
  caller-supplied ``publisher`` callable; auditing reads the built directory.
"""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import re
import shutil
import sqlite3
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from lexbrief.feed import render_feed
from lexbrief.seo.structured import render_jsonld
from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import audit
from lexbrief.sysinfo import utc_now

__all__ = [
    "SITE_NAME",
    "SITE_DESCRIPTION",
    "PAGE_TYPES",
    "FIXED_PAGE_TYPES",
    "REQUIRED_PAGES",
    "WebsiteError",
    "PublishBlocked",
    "canonical_path",
    "create_page",
    "edit_page",
    "autosave_draft",
    "submit_page",
    "approve_page",
    "publish_page",
    "unpublish_page",
    "archive_page",
    "restore_page",
    "get_page",
    "get_page_by_type",
    "list_pages",
    "page_revisions",
    "get_revision",
    "live_pages",
    "bootstrap_required_pages",
    "add_redirect",
    "deactivate_redirect",
    "list_redirects",
    "resolve_redirect",
    "render_page_html",
    "build_site",
    "site_audit",
    "broken_links",
    "link_suggestions",
    "record_build",
    "approve_release",
    "publish_release",
    "rollback_to",
    "current_release",
    "list_deploys",
]

SITE_NAME = "Mohith's Brief"
SITE_DESCRIPTION = "Grounded legal, business and technology briefs, with their sources."

#: Every page type the site can serve (§12.2).
PAGE_TYPES: tuple[str, ...] = (
    "home",
    "about",
    "articles",
    "legal_briefings",
    "business_technology",
    "research",
    "projects",
    "newsletter",
    "contact",
    "privacy",
    "policy",
    "article",
    "series",
    "tag",
    "category",
)

#: Fixed page types: exactly one page exists for each, at a fixed canonical path.
FIXED_PAGE_TYPES: tuple[str, ...] = (
    "home",
    "about",
    "articles",
    "legal_briefings",
    "business_technology",
    "research",
    "projects",
    "newsletter",
    "contact",
    "privacy",
)

#: The slug each fixed page type must use.
_FIXED_SLUGS: dict[str, str] = {
    "home": "home",
    "about": "about",
    "articles": "articles",
    "legal_briefings": "legal-briefings",
    "business_technology": "business-technology",
    "research": "research",
    "projects": "projects",
    "newsletter": "newsletter",
    "contact": "contact",
    "privacy": "privacy",
}

_FIXED_PATHS: dict[str, str] = {
    "home": "/",
    "about": "/about/",
    "articles": "/articles/",
    "legal_briefings": "/legal-briefings/",
    "business_technology": "/business-technology/",
    "research": "/research/",
    "projects": "/projects/",
    "newsletter": "/newsletter/",
    "contact": "/contact/",
    "privacy": "/privacy/",
}

#: The required public page set (§12.2): every entry is created and published by
#: :func:`bootstrap_required_pages`. Policy pages are ``policy`` type with free slugs.
REQUIRED_PAGES: tuple[dict[str, str], ...] = (
    {
        "page_type": "home",
        "slug": "home",
        "title": "Home",
        "summary": "Mohith's Brief publishes grounded briefs on law, business and technology.",
        "body": (
            "## Grounded briefs on law, business and technology\n\n"
            "Mohith's Brief turns primary sources into concise, cited briefs. "
            "Every article carries its sources, its author, and the dates it was published and updated."
        ),
        "meta_description": (
            "Mohith's Brief publishes grounded briefs on law, business and technology, with sources."
        ),
    },
    {
        "page_type": "about",
        "slug": "about",
        "title": "About",
        "summary": "Who publishes Mohith's Brief and how it works.",
        "body": (
            "## About Mohith's Brief\n\n"
            "Mohith's Brief is an independent publication covering legal, business and technology "
            "developments with a focus on primary sources and clear attribution.\n\n"
            "- Law: statutes, judgments and regulatory updates\n"
            "- Business and technology: companies, markets and the policy that shapes them\n"
            "- Research: longer explainers with the evidence in view"
        ),
        "meta_description": "About Mohith's Brief: an independent, source-grounded publication.",
    },
    {
        "page_type": "articles",
        "slug": "articles",
        "title": "Articles",
        "summary": "Every published article, newest first.",
        "body": "## Articles\n\nEvery published article, newest first.",
        "meta_description": "All articles published by Mohith's Brief, newest first.",
    },
    {
        "page_type": "legal_briefings",
        "slug": "legal-briefings",
        "title": "Legal Briefings",
        "summary": "Concise briefings on judgments, statutes and regulatory developments.",
        "body": (
            "## Legal Briefings\n\n"
            "Concise briefings on judgments, statutes and regulatory developments, each linked to its sources."
        ),
        "meta_description": "Legal briefings on judgments, statutes and regulatory developments.",
    },
    {
        "page_type": "business_technology",
        "slug": "business-technology",
        "title": "Business and Technology",
        "summary": "Briefs on companies, markets and the policy that shapes them.",
        "body": "## Business and Technology\n\nBriefs on companies, markets and the policy that shapes them.",
        "meta_description": "Business and technology briefs from Mohith's Brief.",
    },
    {
        "page_type": "research",
        "slug": "research",
        "title": "Research",
        "summary": "Longer explainers with the evidence in view.",
        "body": "## Research\n\nLonger explainers with the evidence in view.",
        "meta_description": "Research explainers from Mohith's Brief with the evidence in view.",
    },
    {
        "page_type": "projects",
        "slug": "projects",
        "title": "Projects",
        "summary": "Tools and experiments built around the briefs.",
        "body": "## Projects\n\nTools and experiments built around the briefs.",
        "meta_description": "Projects and tools built around Mohith's Brief.",
    },
    {
        "page_type": "newsletter",
        "slug": "newsletter",
        "title": "Newsletter",
        "summary": "A periodic email with the latest briefs. Double opt-in, unsubscribe any time.",
        "body": (
            "## Newsletter\n\n"
            "A periodic email with the latest briefs. Subscription requires confirming your email "
            "address (double opt-in). You can unsubscribe at any time."
        ),
        "meta_description": "Subscribe to the Mohith's Brief newsletter. Double opt-in, unsubscribe any time.",
    },
    {
        "page_type": "contact",
        "slug": "contact",
        "title": "Contact",
        "summary": "How to reach the publication.",
        "body": "## Contact\n\nContact details are being finalised before launch.",
        "meta_description": "Contact Mohith's Brief.",
    },
    {
        "page_type": "privacy",
        "slug": "privacy",
        "title": "Privacy",
        "summary": "What this site stores and what it does not.",
        "body": (
            "## Privacy\n\n"
            "This site uses no advertising trackers. Newsletter subscribers are recorded only "
            "after confirming their email address, and can unsubscribe or request deletion at any time."
        ),
        "meta_description": "Privacy policy for Mohith's Brief.",
    },
    {
        "page_type": "policy",
        "slug": "editorial-policy",
        "title": "Editorial Policy",
        "summary": "How briefs are checked, reviewed and corrected.",
        "body": (
            "## Editorial Policy\n\n"
            "Every factual claim is checked against the evidence ledger before publication. "
            "Corrections are noted on the article with the date they were made. AI-assisted drafts "
            "are reviewed by a human editor before publishing."
        ),
        "meta_description": "Editorial policy of Mohith's Brief.",
    },
    {
        "page_type": "policy",
        "slug": "corrections-policy",
        "title": "Corrections Policy",
        "summary": "How errors are corrected and recorded.",
        "body": (
            "## Corrections Policy\n\n"
            "When an article is found to contain an error, the correction is stated on the article "
            "page with its date. Complaints are logged and reviewed."
        ),
        "meta_description": "Corrections policy of Mohith's Brief.",
    },
)

_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

_LIVE_STATUSES: tuple[str, ...] = ("published", "draft", "in_review", "approved")

_REDIRECT_CODES = (301, 302, 307, 308)


class WebsiteError(ValueError):
    """A website/CMS request that cannot be carried out as asked."""


class PublishBlocked(WebsiteError):
    """A production deployment refused because the owner approval is missing."""


# ---------------------------------------------------------------------------
# Small row helpers (work with or without sqlite3.Row row_factory)
# ---------------------------------------------------------------------------


def _dict_rows(cursor: sqlite3.Cursor) -> list[dict[str, Any]]:
    columns = [str(col[0]) for col in (cursor.description or [])]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _query(conn: sqlite3.Connection, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
    return _dict_rows(conn.execute(sql, tuple(params)))


def _one(conn: sqlite3.Connection, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
    rows = _query(conn, sql, params)
    return rows[0] if rows else None


def _loads_list(value: Any) -> list[Any]:
    try:
        parsed = json.loads(str(value or "[]"))
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


def _revision_dict(row: Mapping[str, Any]) -> dict[str, Any]:
    revision = dict(row)
    revision["sources"] = _loads_list(revision.pop("sources_json", "[]"))
    revision["tags"] = _loads_list(revision.pop("tags_json", "[]"))
    revision["categories"] = _loads_list(revision.pop("categories_json", "[]"))
    return revision


def _require_page(conn: sqlite3.Connection, page_id: str) -> dict[str, Any]:
    row = _one(conn, "SELECT * FROM site_pages WHERE page_id = ?", (page_id,))
    if row is None:
        raise WebsiteError(f"no page with id {page_id!r}")
    return row


def _current_revision_row(conn: sqlite3.Connection, page: Mapping[str, Any]) -> dict[str, Any]:
    row = _one(
        conn,
        "SELECT * FROM site_page_revisions WHERE page_id = ? AND revision_number = ?",
        (page["page_id"], int(page["current_revision"] or 0)),
    )
    if row is None:
        raise WebsiteError(
            f"page {page['page_id']!r} has no revision {page['current_revision']!r}"
        )
    return row


# ---------------------------------------------------------------------------
# Canonical URLs and page CRUD
# ---------------------------------------------------------------------------


def canonical_path(page_type: str, slug: str) -> str:
    """The one canonical path for a page type and slug."""
    if page_type in _FIXED_PATHS:
        return _FIXED_PATHS[page_type]
    prefix = {
        "policy": "/policies",
        "article": "/articles",
        "series": "/series",
        "tag": "/tags",
        "category": "/categories",
    }.get(page_type)
    if prefix is None:
        raise WebsiteError(f"unknown page type {page_type!r}")
    if not _SLUG_RE.match(str(slug or "")):
        raise WebsiteError(f"invalid slug {slug!r}")
    return f"{prefix}/{slug}/"


def _check_identity(page_type: str, slug: str) -> str:
    if page_type not in PAGE_TYPES:
        raise WebsiteError(f"unknown page type {page_type!r}")
    text = str(slug or "").strip()
    if not _SLUG_RE.match(text) or len(text) > 80:
        raise WebsiteError(f"invalid slug {slug!r}: use lowercase letters, digits and hyphens")
    if page_type in _FIXED_SLUGS and text != _FIXED_SLUGS[page_type]:
        raise WebsiteError(
            f"page type {page_type!r} must use slug {_FIXED_SLUGS[page_type]!r}"
        )
    return text


def _revision_fields(
    *,
    title: str,
    body_markdown: str,
    summary: str,
    meta_title: str,
    meta_description: str,
    canonical: str,
    featured_media_id: str,
    featured_media_alt: str,
    sources: Iterable[Any],
    tags: Iterable[Any],
    series: str,
    categories: Iterable[Any],
    author: str,
    editor: str,
    change_note: str,
    correction_note: str,
) -> dict[str, Any]:
    return {
        "title": str(title or "").strip(),
        "summary": str(summary or "").strip(),
        "body_markdown": str(body_markdown or ""),
        "meta_title": str(meta_title or "").strip(),
        "meta_description": str(meta_description or "").strip(),
        "canonical_path": canonical,
        "featured_media_id": str(featured_media_id or "").strip(),
        "featured_media_alt": str(featured_media_alt or "").strip(),
        "sources_json": json.dumps(list(sources or []), ensure_ascii=False, sort_keys=True),
        "tags_json": json.dumps([str(t) for t in (tags or [])], ensure_ascii=False),
        "series": str(series or "").strip(),
        "categories_json": json.dumps(
            [str(c) for c in (categories or [])], ensure_ascii=False
        ),
        "author": str(author or "").strip(),
        "editor": str(editor or "").strip(),
        "change_note": str(change_note or "").strip(),
        "correction_note": str(correction_note or "").strip(),
    }


def _insert_revision(
    conn: sqlite3.Connection,
    page: Mapping[str, Any],
    fields: Mapping[str, Any],
    *,
    autosaved: int,
    at: str,
) -> dict[str, Any]:
    row = conn.execute(
        "SELECT COALESCE(MAX(revision_number), 0) FROM site_page_revisions WHERE page_id = ?",
        (page["page_id"],),
    ).fetchone()
    number = int(row[0] or 0) + 1
    revision_id = deterministic_id("rev", page["page_id"], str(number))
    conn.execute(
        """
        INSERT INTO site_page_revisions (
            revision_id, page_id, revision_number, title, summary, body_markdown,
            meta_title, meta_description, canonical_path, featured_media_id,
            featured_media_alt, sources_json, tags_json, series, categories_json,
            author, editor, change_note, correction_note, autosaved, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            revision_id,
            page["page_id"],
            number,
            fields["title"],
            fields["summary"],
            fields["body_markdown"],
            fields["meta_title"],
            fields["meta_description"],
            fields["canonical_path"],
            fields["featured_media_id"],
            fields["featured_media_alt"],
            fields["sources_json"],
            fields["tags_json"],
            fields["series"],
            fields["categories_json"],
            fields["author"],
            fields["editor"],
            fields["change_note"],
            fields["correction_note"],
            int(autosaved),
            at,
        ),
    )
    return _revision_dict(
        _one(conn, "SELECT * FROM site_page_revisions WHERE revision_id = ?", (revision_id,))
    )


def create_page(
    conn: sqlite3.Connection,
    *,
    page_type: str,
    slug: str,
    title: str,
    body_markdown: str = "",
    summary: str = "",
    meta_title: str = "",
    meta_description: str = "",
    canonical_override: str = "",
    featured_media_id: str = "",
    featured_media_alt: str = "",
    sources: Iterable[Any] = (),
    tags: Iterable[Any] = (),
    series: str = "",
    categories: Iterable[Any] = (),
    author: str = "Mohith",
    editor: str = "",
    change_note: str = "Initial draft",
    correction_note: str = "",
    content_item_id: str = "",
    parent_slug: str = "",
    sort_order: int = 0,
    actor: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    """Create a draft page at revision 1. Raises when the identity is taken."""
    clean_slug = _check_identity(page_type, slug)
    if not str(title or "").strip():
        raise WebsiteError("a page needs a title")
    if canonical_override:
        raise WebsiteError("the canonical path is derived from page type and slug")
    existing = _one(
        conn,
        "SELECT page_id FROM site_pages WHERE page_type = ? AND slug = ?",
        (page_type, clean_slug),
    )
    if existing is not None:
        raise WebsiteError(f"page already exists: {page_type}/{clean_slug}")
    stamp = at or utc_now()
    page_id = deterministic_id("page", page_type, clean_slug)
    path = canonical_path(page_type, clean_slug)
    conn.execute(
        """
        INSERT INTO site_pages (
            page_id, page_type, slug, title, status, current_revision,
            approved_revision, published_revision, content_item_id, parent_slug,
            sort_order, created_by, created_at, updated_at
        ) VALUES (?, ?, ?, ?, 'draft', 1, 0, 0, ?, ?, ?, ?, ?, ?)
        """,
        (
            page_id,
            page_type,
            clean_slug,
            str(title).strip(),
            str(content_item_id or ""),
            str(parent_slug or ""),
            int(sort_order or 0),
            actor,
            stamp,
            stamp,
        ),
    )
    page = _require_page(conn, page_id)
    fields = _revision_fields(
        title=title,
        body_markdown=body_markdown,
        summary=summary,
        meta_title=meta_title,
        meta_description=meta_description,
        canonical=path,
        featured_media_id=featured_media_id,
        featured_media_alt=featured_media_alt,
        sources=sources,
        tags=tags,
        series=series,
        categories=categories,
        author=author,
        editor=editor,
        change_note=change_note,
        correction_note=correction_note,
    )
    _insert_revision(conn, page, fields, autosaved=0, at=stamp)
    audit.record(
        conn,
        "site.page.created",
        actor=actor,
        entity_type="site_page",
        entity_id=page_id,
        detail={"page_type": page_type, "slug": clean_slug, "path": path},
        created_at=stamp,
    )
    conn.commit()
    return get_page(conn, page_id)


def _changed_fields(
    base: Mapping[str, Any],
    *,
    title: str | None,
    body_markdown: str | None,
    summary: str | None,
    meta_title: str | None,
    meta_description: str | None,
    featured_media_id: str | None,
    featured_media_alt: str | None,
    sources: Sequence[Any] | None,
    tags: Sequence[Any] | None,
    series: str | None,
    categories: Sequence[Any] | None,
    author: str | None,
    editor: str | None,
    change_note: str,
    correction_note: str | None,
) -> dict[str, Any]:
    return _revision_fields(
        title=base["title"] if title is None else title,
        body_markdown=base["body_markdown"] if body_markdown is None else body_markdown,
        summary=base["summary"] if summary is None else summary,
        meta_title=base["meta_title"] if meta_title is None else meta_title,
        meta_description=(
            base["meta_description"] if meta_description is None else meta_description
        ),
        canonical=base["canonical_path"],
        featured_media_id=(
            base["featured_media_id"] if featured_media_id is None else featured_media_id
        ),
        featured_media_alt=(
            base["featured_media_alt"] if featured_media_alt is None else featured_media_alt
        ),
        sources=base["sources"] if sources is None else sources,
        tags=base["tags"] if tags is None else tags,
        series=base["series"] if series is None else series,
        categories=base["categories"] if categories is None else categories,
        author=base["author"] if author is None else author,
        editor=base["editor"] if editor is None else editor,
        change_note=change_note,
        correction_note=base["correction_note"] if correction_note is None else correction_note,
    )


def _append_working_revision(
    conn: sqlite3.Connection,
    page: Mapping[str, Any],
    *,
    autosaved: bool,
    fields: Mapping[str, Any],
    actor: str,
    at: str,
) -> dict[str, Any]:
    if page["status"] == "archived":
        raise WebsiteError("this page is archived; restore it before editing")
    revision = _insert_revision(conn, page, fields, autosaved=1 if autosaved else 0, at=at)
    conn.execute(
        """
        UPDATE site_pages
           SET status = 'draft', title = ?, current_revision = ?,
               approved_revision = 0, updated_at = ?
         WHERE page_id = ?
        """,
        (fields["title"] or page["title"], revision["revision_number"], at, page["page_id"]),
    )
    return revision


def edit_page(
    conn: sqlite3.Connection,
    page_id: str,
    *,
    title: str | None = None,
    body_markdown: str | None = None,
    summary: str | None = None,
    meta_title: str | None = None,
    meta_description: str | None = None,
    featured_media_id: str | None = None,
    featured_media_alt: str | None = None,
    sources: Sequence[Any] | None = None,
    tags: Sequence[Any] | None = None,
    series: str | None = None,
    categories: Sequence[Any] | None = None,
    author: str | None = None,
    editor: str | None = None,
    change_note: str = "",
    correction_note: str | None = None,
    actor: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    """Append a new revision as a normal edit; the page returns to ``draft`` for re-approval.

    A published page keeps serving its ``published_revision`` until the new revision is
    approved and published; ``approved_revision`` is reset because approval does not
    carry over to changed content.
    """
    page = _require_page(conn, page_id)
    base = _revision_dict(_current_revision_row(conn, page))
    fields = _changed_fields(
        base,
        title=title,
        body_markdown=body_markdown,
        summary=summary,
        meta_title=meta_title,
        meta_description=meta_description,
        featured_media_id=featured_media_id,
        featured_media_alt=featured_media_alt,
        sources=sources,
        tags=tags,
        series=series,
        categories=categories,
        author=author,
        editor=editor,
        change_note=change_note or "Edit",
        correction_note=correction_note,
    )
    if not fields["title"]:
        raise WebsiteError("a page needs a title")
    stamp = at or utc_now()
    revision = _append_working_revision(
        conn, page, autosaved=False, fields=fields, actor=actor, at=stamp
    )
    audit.record(
        conn,
        "site.page.edited",
        actor=actor,
        entity_type="site_page",
        entity_id=page_id,
        detail={"revision": revision["revision_number"], "change_note": fields["change_note"]},
        created_at=stamp,
    )
    conn.commit()
    return get_page(conn, page_id)


def autosave_draft(
    conn: sqlite3.Connection,
    page_id: str,
    *,
    body_markdown: str | None = None,
    title: str | None = None,
    summary: str | None = None,
    actor: str = "editor",
    at: str = "",
) -> dict[str, Any]:
    """Store an autosaved working revision (marked ``autosaved = 1``) without approving it."""
    page = _require_page(conn, page_id)
    base = _revision_dict(_current_revision_row(conn, page))
    fields = _changed_fields(
        base,
        title=title,
        body_markdown=body_markdown,
        summary=summary,
        meta_title=None,
        meta_description=None,
        featured_media_id=None,
        featured_media_alt=None,
        sources=None,
        tags=None,
        series=None,
        categories=None,
        author=None,
        editor=None,
        change_note="Autosave",
        correction_note=None,
    )
    stamp = at or utc_now()
    revision = _append_working_revision(
        conn, page, autosaved=True, fields=fields, actor=actor, at=stamp
    )
    audit.record(
        conn,
        "site.page.autosaved",
        actor=actor,
        entity_type="site_page",
        entity_id=page_id,
        detail={"revision": revision["revision_number"]},
        created_at=stamp,
    )
    conn.commit()
    return get_page(conn, page_id)


def submit_page(
    conn: sqlite3.Connection, page_id: str, *, actor: str = "editor", at: str = "", note: str = ""
) -> dict[str, Any]:
    """Move a draft into ``in_review`` once its current revision has a title and body."""
    page = _require_page(conn, page_id)
    if page["status"] != "draft":
        raise WebsiteError(
            f"only a draft can be submitted (page is {page['status']!r})"
        )
    revision = _revision_dict(_current_revision_row(conn, page))
    if not str(revision["title"]).strip():
        raise WebsiteError("cannot submit: the current revision has no title")
    if not (
        str(revision["body_markdown"]).strip()
        or str(revision["featured_media_id"]).strip()
    ):
        raise WebsiteError("cannot submit: the current revision has no body")
    stamp = at or utc_now()
    conn.execute(
        "UPDATE site_pages SET status = 'in_review', updated_at = ? WHERE page_id = ?",
        (stamp, page_id),
    )
    audit.record(
        conn,
        "site.page.submitted",
        actor=actor,
        entity_type="site_page",
        entity_id=page_id,
        detail={"revision": revision["revision_number"], "note": note},
        created_at=stamp,
    )
    conn.commit()
    return get_page(conn, page_id)


def approve_page(
    conn: sqlite3.Connection, page_id: str, *, actor: str = "owner", at: str = "", note: str = ""
) -> dict[str, Any]:
    """Owner approval of the current revision. Non-owner actors are refused."""
    page = _require_page(conn, page_id)
    if actor != "owner":
        raise WebsiteError("only the owner can approve a page for publication")
    if page["status"] != "in_review":
        raise WebsiteError(
            f"only a page in review can be approved (page is {page['status']!r})"
        )
    revision = _revision_dict(_current_revision_row(conn, page))
    if not str(revision["title"]).strip() or not str(revision["body_markdown"]).strip():
        raise WebsiteError("cannot approve a revision without a title and body")
    if revision["featured_media_id"] and not revision["featured_media_alt"].strip():
        raise WebsiteError("featured media needs alt text before approval")
    stamp = at or utc_now()
    conn.execute(
        """
        UPDATE site_pages
           SET status = 'approved', approved_revision = current_revision, updated_at = ?
         WHERE page_id = ?
        """,
        (stamp, page_id),
    )
    audit.record(
        conn,
        "site.page.approved",
        actor=actor,
        entity_type="site_page",
        entity_id=page_id,
        detail={"revision": revision["revision_number"], "note": note},
        created_at=stamp,
    )
    conn.commit()
    return get_page(conn, page_id)


def publish_page(
    conn: sqlite3.Connection, page_id: str, *, actor: str = "owner", at: str = "", note: str = ""
) -> dict[str, Any]:
    """Publish the approved revision. Refuses when approval does not match the current revision."""
    page = _require_page(conn, page_id)
    if page["status"] not in ("approved", "unpublished"):
        raise WebsiteError(
            f"only an approved (or previously unpublished) page can be published"
            f" (page is {page['status']!r})"
        )
    if int(page["approved_revision"] or 0) < 1 or int(
        page["approved_revision"]
    ) != int(page["current_revision"]):
        raise WebsiteError(
            "cannot publish: the current revision has not been approved (or changed since approval)"
        )
    stamp = at or utc_now()
    first = str(page["first_published_at"] or "") or stamp
    conn.execute(
        """
        UPDATE site_pages
           SET status = 'published', published_revision = current_revision,
               published_at = ?, first_published_at = ?, updated_at = ?
         WHERE page_id = ?
        """,
        (stamp, first, stamp, page_id),
    )
    audit.record(
        conn,
        "site.page.published",
        actor=actor,
        entity_type="site_page",
        entity_id=page_id,
        detail={"revision": int(page["current_revision"]), "note": note},
        created_at=stamp,
    )
    conn.commit()
    return get_page(conn, page_id)


def unpublish_page(
    conn: sqlite3.Connection,
    page_id: str,
    *,
    actor: str = "owner",
    at: str = "",
    reason: str = "",
) -> dict[str, Any]:
    """Take a published page off the site; the approval stays valid for a later republish."""
    page = _require_page(conn, page_id)
    if page["status"] != "published":
        raise WebsiteError(f"only a published page can be unpublished (page is {page['status']!r})")
    stamp = at or utc_now()
    conn.execute(
        """
        UPDATE site_pages
           SET status = 'unpublished', published_revision = 0, updated_at = ?
         WHERE page_id = ?
        """,
        (stamp, page_id),
    )
    audit.record(
        conn,
        "site.page.unpublished",
        actor=actor,
        entity_type="site_page",
        entity_id=page_id,
        detail={"reason": reason},
        created_at=stamp,
    )
    conn.commit()
    return get_page(conn, page_id)


def archive_page(
    conn: sqlite3.Connection,
    page_id: str,
    *,
    actor: str = "owner",
    confirm: bool = False,
    at: str = "",
    reason: str = "",
) -> dict[str, Any]:
    """Archive a page (a destructive page action, §12.6): owner actor and explicit confirmation."""
    if actor != "owner":
        raise WebsiteError("only the owner can archive a page")
    if confirm is not True:
        raise WebsiteError(
            "archiving is a destructive page action: pass confirm=True after owner approval"
        )
    page = _require_page(conn, page_id)
    if page["status"] == "archived":
        raise WebsiteError("page is already archived")
    stamp = at or utc_now()
    conn.execute(
        """
        UPDATE site_pages
           SET status = 'archived', archived_at = ?, published_revision = 0, updated_at = ?
         WHERE page_id = ?
        """,
        (stamp, stamp, page_id),
    )
    audit.record(
        conn,
        "site.page.archived",
        actor=actor,
        entity_type="site_page",
        entity_id=page_id,
        detail={"reason": reason},
        created_at=stamp,
    )
    conn.commit()
    return get_page(conn, page_id)


def restore_page(
    conn: sqlite3.Connection, page_id: str, *, actor: str = "owner", at: str = ""
) -> dict[str, Any]:
    """Restore an archived page as a draft; it must go through approval and publish again."""
    page = _require_page(conn, page_id)
    if page["status"] != "archived":
        raise WebsiteError(f"only an archived page can be restored (page is {page['status']!r})")
    stamp = at or utc_now()
    conn.execute(
        """
        UPDATE site_pages
           SET status = 'draft', archived_at = '', approved_revision = 0,
               published_revision = 0, updated_at = ?
         WHERE page_id = ?
        """,
        (stamp, page_id),
    )
    audit.record(
        conn,
        "site.page.restored",
        actor=actor,
        entity_type="site_page",
        entity_id=page_id,
        detail={},
        created_at=stamp,
    )
    conn.commit()
    return get_page(conn, page_id)


def get_revision(conn: sqlite3.Connection, page_id: str, revision_number: int) -> dict[str, Any] | None:
    row = _one(
        conn,
        "SELECT * FROM site_page_revisions WHERE page_id = ? AND revision_number = ?",
        (page_id, int(revision_number)),
    )
    return _revision_dict(row) if row is not None else None


def page_revisions(conn: sqlite3.Connection, page_id: str) -> list[dict[str, Any]]:
    rows = _query(
        conn,
        "SELECT * FROM site_page_revisions WHERE page_id = ? ORDER BY revision_number ASC",
        (page_id,),
    )
    return [_revision_dict(row) for row in rows]


def get_page(conn: sqlite3.Connection, page_id: str) -> dict[str, Any]:
    page = _require_page(conn, page_id)
    page["path"] = canonical_path(page["page_type"], page["slug"])
    current = _one(
        conn,
        "SELECT * FROM site_page_revisions WHERE page_id = ? AND revision_number = ?",
        (page_id, int(page["current_revision"] or 0)),
    )
    page["revision"] = _revision_dict(current) if current is not None else None
    return page


def get_page_by_type(conn: sqlite3.Connection, page_type: str, slug: str) -> dict[str, Any] | None:
    row = _one(
        conn,
        "SELECT page_id FROM site_pages WHERE page_type = ? AND slug = ?",
        (page_type, slug),
    )
    return get_page(conn, row["page_id"]) if row is not None else None


def list_pages(
    conn: sqlite3.Connection, *, page_type: str = "", status: str = ""
) -> list[dict[str, Any]]:
    sql = "SELECT * FROM site_pages WHERE 1 = 1"
    params: list[Any] = []
    if page_type:
        sql += " AND page_type = ?"
        params.append(page_type)
    if status:
        sql += " AND status = ?"
        params.append(status)
    sql += " ORDER BY sort_order ASC, page_id ASC"
    pages = _query(conn, sql, params)
    for page in pages:
        page["path"] = canonical_path(page["page_type"], page["slug"])
    return pages


def live_pages(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Pages currently served by the site: a published revision exists and the page is not off.

    An edited published page is in ``draft``/``in_review``/``approved`` while its old
    ``published_revision`` is still > 0; it stays live with that older revision until the
    new one is published. ``unpublished`` and ``archived`` pages are excluded.
    """
    marks = ", ".join("?" for _ in _LIVE_STATUSES)
    rows = _query(
        conn,
        f"SELECT * FROM site_pages WHERE status IN ({marks}) AND published_revision > 0"
        " ORDER BY sort_order ASC, page_id ASC",
        list(_LIVE_STATUSES),
    )
    live: list[dict[str, Any]] = []
    for page in rows:
        revision_row = _one(
            conn,
            "SELECT * FROM site_page_revisions WHERE page_id = ? AND revision_number = ?",
            (page["page_id"], int(page["published_revision"])),
        )
        if revision_row is None:
            continue
        page["path"] = canonical_path(page["page_type"], page["slug"])
        page["revision"] = _revision_dict(revision_row)
        live.append(page)
    return live


def bootstrap_required_pages(
    conn: sqlite3.Connection, *, actor: str = "owner", publish: bool = True, at: str = ""
) -> list[dict[str, Any]]:
    """Create (and, by default, approve and publish) every required §12.2 page.

    Runs each page through the same workflow functions an editor uses. Existing pages are
    left untouched. Returns one summary dict per required page.
    """
    stamp = at or utc_now()
    results: list[dict[str, Any]] = []
    for index, spec in enumerate(REQUIRED_PAGES):
        existing = get_page_by_type(conn, spec["page_type"], spec["slug"])
        if existing is None:
            page = create_page(
                conn,
                page_type=spec["page_type"],
                slug=spec["slug"],
                title=spec["title"],
                body_markdown=spec["body"],
                summary=spec["summary"],
                meta_description=spec["meta_description"],
                author="Mohith",
                change_note="Required page from the public page set",
                sort_order=index,
                actor=actor,
                at=stamp,
            )
            page_id = page["page_id"]
        else:
            page_id = existing["page_id"]
        page = get_page(conn, page_id)
        if publish and page["status"] == "draft":
            submit_page(conn, page_id, actor=actor, at=stamp)
            approve_page(conn, page_id, actor=actor, at=stamp)
            page = publish_page(conn, page_id, actor=actor, at=stamp)
        results.append(
            {
                "page_id": page_id,
                "page_type": page["page_type"],
                "slug": page["slug"],
                "path": page["path"],
                "status": page["status"],
            }
        )
    return results


# ---------------------------------------------------------------------------
# Redirects
# ---------------------------------------------------------------------------


def _normalise_path(path: str) -> str:
    text = str(path or "").strip()
    if not text.startswith("/"):
        raise WebsiteError(f"path must start with '/': {path!r}")
    if " " in text or "?" in text or "#" in text:
        raise WebsiteError(f"path must be a plain path: {path!r}")
    return text


def list_redirects(conn: sqlite3.Connection, *, active_only: bool = True) -> list[dict[str, Any]]:
    sql = "SELECT * FROM site_redirects"
    if active_only:
        sql += " WHERE active = 1"
    sql += " ORDER BY from_path ASC"
    return _query(conn, sql)


def resolve_redirect(conn: sqlite3.Connection, path: str, *, max_hops: int = 5) -> str | None:
    """Follow active redirects from ``path``; None when the path is not redirected."""
    current = path
    seen: set[str] = set()
    hops = 0
    while True:
        if current in seen:
            raise WebsiteError(f"redirect loop detected at {current!r}")
        seen.add(current)
        row = _one(
            conn,
            "SELECT to_path FROM site_redirects WHERE from_path = ? AND active = 1",
            (current,),
        )
        if row is None:
            return current if hops else None
        hops += 1
        if hops > max_hops:
            raise WebsiteError("redirect chain is too long")
        current = str(row["to_path"])


def add_redirect(
    conn: sqlite3.Connection,
    from_path: str,
    to_path: str,
    *,
    status_code: int = 301,
    reason: str = "",
    actor: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    """Record a redirect. Refuses live URLs, self/loop targets and chains."""
    source = _normalise_path(from_path)
    target = _normalise_path(to_path)
    if source == "/":
        raise WebsiteError("the home page cannot be redirected")
    if source == target:
        raise WebsiteError("a path cannot redirect to itself")
    if int(status_code) not in _REDIRECT_CODES:
        raise WebsiteError(f"unsupported redirect status {status_code!r}")
    live_paths = {page["path"] for page in live_pages(conn)}
    if source in live_paths:
        raise WebsiteError(f"{source} is a live page URL and cannot be redirected")
    existing_active = _one(
        conn, "SELECT redirect_id FROM site_redirects WHERE from_path = ? AND active = 1", (source,)
    )
    if existing_active is not None:
        raise WebsiteError(f"{source} already has an active redirect")
    chain = _one(
        conn, "SELECT redirect_id FROM site_redirects WHERE from_path = ? AND active = 1", (target,)
    )
    if chain is not None:
        raise WebsiteError(f"redirect chain refused: {target} is itself redirected; point at the final URL")
    if target.startswith(source) and source.endswith("/") and target != source:
        raise WebsiteError("a redirect cannot point inside its own path prefix")
    stamp = at or utc_now()
    existing = _one(conn, "SELECT * FROM site_redirects WHERE from_path = ?", (source,))
    if existing is not None:
        conn.execute(
            """
            UPDATE site_redirects
               SET to_path = ?, status_code = ?, active = 1, reason = ?,
                   created_by = ?, updated_at = ?
             WHERE redirect_id = ?
            """,
            (target, int(status_code), str(reason or ""), actor, stamp, existing["redirect_id"]),
        )
        redirect_id = str(existing["redirect_id"])
    else:
        redirect_id = deterministic_id("redir", source)
        conn.execute(
            """
            INSERT INTO site_redirects (
                redirect_id, from_path, to_path, status_code, active, reason,
                created_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?)
            """,
            (redirect_id, source, target, int(status_code), str(reason or ""), actor, stamp, stamp),
        )
    audit.record(
        conn,
        "site.redirect.added",
        actor=actor,
        entity_type="site_redirect",
        entity_id=redirect_id,
        detail={"from_path": source, "to_path": target, "status_code": int(status_code)},
        created_at=stamp,
    )
    conn.commit()
    return _one(conn, "SELECT * FROM site_redirects WHERE redirect_id = ?", (redirect_id,)) or {}


def deactivate_redirect(
    conn: sqlite3.Connection, redirect_id: str, *, actor: str = "owner", at: str = ""
) -> dict[str, Any]:
    row = _one(conn, "SELECT * FROM site_redirects WHERE redirect_id = ?", (redirect_id,))
    if row is None:
        raise WebsiteError(f"no redirect with id {redirect_id!r}")
    stamp = at or utc_now()
    conn.execute(
        "UPDATE site_redirects SET active = 0, updated_at = ? WHERE redirect_id = ?",
        (stamp, redirect_id),
    )
    audit.record(
        conn,
        "site.redirect.deactivated",
        actor=actor,
        entity_type="site_redirect",
        entity_id=redirect_id,
        detail={"from_path": row["from_path"]},
        created_at=stamp,
    )
    conn.commit()
    row["active"] = 0
    row["updated_at"] = stamp
    return row


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _esc(value: Any) -> str:
    return html_lib.escape(str(value if value is not None else ""), quote=True)


def _markdown_to_html(text: str) -> str:
    """A deliberately small, safe Markdown subset: ## / ### headings, - lists, paragraphs."""
    lines = str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    paragraph: list[str] = []
    in_list = False

    def flush_paragraph() -> None:
        if paragraph:
            out.append("<p>" + _esc(" ".join(part.strip() for part in paragraph)) + "</p>")
            paragraph.clear()

    def close_list() -> None:
        nonlocal in_list
        if in_list:
            out.append("</ul>")
            in_list = False

    for line in lines:
        stripped = line.strip()
        if not stripped:
            flush_paragraph()
            close_list()
            continue
        if stripped.startswith("### "):
            flush_paragraph()
            close_list()
            out.append(f"<h3>{_esc(stripped[4:])}</h3>")
            continue
        if stripped.startswith("## "):
            flush_paragraph()
            close_list()
            out.append(f"<h2>{_esc(stripped[3:])}</h2>")
            continue
        if stripped.startswith("- "):
            flush_paragraph()
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{_esc(stripped[2:])}</li>")
            continue
        close_list()
        paragraph.append(stripped)
    flush_paragraph()
    close_list()
    return "\n".join(out)


def _absolute(base_url: str, path: str) -> str:
    base = str(base_url or "").rstrip("/")
    return f"{base}{path}"


def _jsonld_for(page: Mapping[str, Any], revision: Mapping[str, Any], canonical: str, base_url: str) -> dict[str, Any]:
    title = revision.get("title") or page.get("title") or ""
    description = revision.get("meta_description") or revision.get("summary") or ""
    if page.get("page_type") == "article":
        block: dict[str, Any] = {
            "@context": "https://schema.org",
            "@type": "NewsArticle",
            "headline": title,
            "description": description,
            "mainEntityOfPage": canonical,
            "url": canonical,
            "datePublished": page.get("first_published_at") or page.get("published_at") or "",
            "dateModified": revision.get("created_at") or "",
            "author": {"@type": "Person", "name": revision.get("author") or SITE_NAME},
            "publisher": {"@type": "Organization", "name": SITE_NAME},
        }
        if revision.get("correction_note"):
            block["correction"] = revision.get("correction_note")
        return {k: v for k, v in block.items() if v not in ("", None)}
    return {
        "@context": "https://schema.org",
        "@type": "WebPage",
        "name": title,
        "description": description,
        "url": canonical,
        "isPartOf": {
            "@type": "WebSite",
            "name": SITE_NAME,
            "url": _absolute(base_url, "/"),
        },
    }


def _html_shell(
    *,
    lang: str,
    head: list[str],
    body: str,
) -> str:
    return "\n".join(
        [
            "<!doctype html>",
            f'<html lang="{_esc(lang)}">',
            "<head>",
            '<meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            *head,
            "</head>",
            "<body>",
            body,
            "</body>",
            "</html>",
            "",
        ]
    )


def render_page_html(
    page: Mapping[str, Any],
    revision: Mapping[str, Any],
    *,
    base_url: str = "",
    nav: Sequence[Mapping[str, str]] = (),
    environment: str = "production",
    article_list: Sequence[Mapping[str, Any]] = (),
) -> str:
    """One semantic HTML page: canonical, meta, Open Graph, JSON-LD, nav, article metadata."""
    indexable = environment == "production"
    path = str(page.get("path") or canonical_path(page["page_type"], page["slug"]))
    canonical = _absolute(base_url, path)
    title = str(revision.get("title") or page.get("title") or SITE_NAME)
    meta_title = str(revision.get("meta_title") or "").strip() or f"{title} | {SITE_NAME}"
    description = str(
        revision.get("meta_description") or revision.get("summary") or SITE_DESCRIPTION
    ).strip()
    head: list[str] = [
        f"<title>{_esc(meta_title)}</title>",
        f'<meta name="description" content="{_esc(description)}">',
        f'<link rel="canonical" href="{_esc(canonical)}">',
        f'<meta property="og:title" content="{_esc(title)}">',
        f'<meta property="og:description" content="{_esc(description)}">',
        f'<meta property="og:url" content="{_esc(canonical)}">',
        '<meta property="og:type" content="{}">'.format(
            "article" if page.get("page_type") == "article" else "website"
        ),
        f'<link rel="alternate" type="application/rss+xml" title="{_esc(SITE_NAME)}"'
        f' href="{_esc(_absolute(base_url, "/feed.xml"))}">',
    ]
    if not indexable:
        head.append('<meta name="robots" content="noindex">')
    head.append(render_jsonld(_jsonld_for(page, revision, canonical, base_url)))

    nav_items = "".join(
        f'<li><a href="{_esc(item["path"])}">{_esc(item["title"])}</a></li>'
        for item in nav
    )
    header = (
        f'<header><a href="/">{_esc(SITE_NAME)}</a>'
        f'<nav aria-label="Primary"><ul>{nav_items}</ul></nav></header>'
    )

    article_parts: list[str] = [f"<h1>{_esc(title)}</h1>"]
    if str(revision.get("summary") or "").strip():
        article_parts.append(f'<p class="summary">{_esc(revision["summary"])}</p>')
    if str(revision.get("featured_media_id") or "").strip():
        media_id = _esc(revision["featured_media_id"])
        article_parts.append(
            f'<figure><img src="/media/{media_id}" alt="{_esc(revision.get("featured_media_alt") or "")}"></figure>'
        )
    if page.get("page_type") == "article":
        published = str(page.get("first_published_at") or page.get("published_at") or "")
        updated = str(revision.get("created_at") or published)
        article_parts.append(
            '<p class="byline">By <span rel="author">{}</span> · '
            'Published <time datetime="{}">{}</time> · '
            'Updated <time datetime="{}">{}</time></p>'.format(
                _esc(revision.get("author") or SITE_NAME),
                _esc(published),
                _esc(published[:10]),
                _esc(updated),
                _esc(updated[:10]),
            )
        )
        if str(revision.get("correction_note") or "").strip():
            article_parts.append(
                f'<aside role="note" class="correction"><strong>Correction:</strong> '
                f'{_esc(revision["correction_note"])}</aside>'
            )
    if str(revision.get("body_markdown") or "").strip():
        article_parts.append(_markdown_to_html(str(revision["body_markdown"])))
    if article_list:
        items = "".join(
            '<li><a href="{}">{}</a> <time datetime="{}">{}</time></li>'.format(
                _esc(item["path"]),
                _esc(item["title"]),
                _esc(item.get("published_at") or ""),
                _esc(str(item.get("published_at") or "")[:10]),
            )
            for item in article_list
        )
        article_parts.append(f'<section aria-label="Articles"><h2>Articles</h2><ul>{items}</ul></section>')
    tags = [str(tag) for tag in revision.get("tags") or []]
    if tags:
        tag_items = "".join(
            f'<li><a href="/tags/{_esc(tag)}/">{_esc(tag)}</a></li>' for tag in tags
        )
        article_parts.append(f'<ul class="tags" aria-label="Tags">{tag_items}</ul>')
    sources = list(revision.get("sources") or [])
    if sources:
        source_items: list[str] = []
        for source in sources:
            if isinstance(source, Mapping):
                url = str(source.get("url") or "")
                label = str(source.get("title") or url or "Source")
            else:
                url = str(source or "")
                label = url or "Source"
            if url:
                source_items.append(
                    f'<li><a href="{_esc(url)}" rel="nofollow noopener">{_esc(label)}</a></li>'
                )
            else:
                source_items.append(f"<li>{_esc(label)}</li>")
        article_parts.append(
            '<section aria-label="Sources"><h2>Sources</h2><ol>'
            + "".join(source_items)
            + "</ol></section>"
        )
    main = "<main>\n" + "\n".join(article_parts) + "\n</main>"
    footer = (
        f'<footer><p>{_esc(SITE_NAME)} — {_esc(SITE_DESCRIPTION)}</p>'
        '<p><a href="/privacy/">Privacy</a> · <a href="/policies/editorial-policy/">Editorial Policy</a>'
        ' · <a href="/policies/corrections-policy/">Corrections Policy</a> · '
        '<a href="/feed.xml">RSS</a></p></footer>'
    )
    return _html_shell(lang="en", head=head, body="\n".join([header, main, footer]))


def _not_found_html(base_url: str, environment: str) -> str:
    canonical = _absolute(base_url, "/404.html")
    head = [
        f"<title>Page not found | {_esc(SITE_NAME)}</title>",
        '<meta name="description" content="The requested page does not exist.">',
        '<meta name="robots" content="noindex">',
        render_jsonld(
            {
                "@context": "https://schema.org",
                "@type": "WebPage",
                "name": "Page not found",
                "url": canonical,
                "isPartOf": {"@type": "WebSite", "name": SITE_NAME, "url": _absolute(base_url, "/")},
            }
        ),
    ]
    body = (
        f'<header><a href="/">{_esc(SITE_NAME)}</a></header>'
        "<main><h1>Page not found</h1>"
        '<p>The requested page does not exist. Try the <a href="/">home page</a> or'
        ' the <a href="/articles/">articles</a>.</p></main>'
    )
    return _html_shell(lang="en", head=head, body=body)


def _file_for_path(path: str) -> str:
    if path == "/":
        return "index.html"
    return path.strip("/") + "/index.html"


def _write_file(root: Path, rel: str, text: str) -> None:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")


def _sitemap_xml(routes: Sequence[Mapping[str, Any]], base_url: str) -> str:
    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for route in sorted(routes, key=lambda item: str(item["path"])):
        lastmod = str(route.get("updated_at") or route.get("published_at") or "")
        lines.append("  <url>")
        lines.append(f"    <loc>{_esc(_absolute(base_url, str(route['path'])))}</loc>")
        if lastmod:
            lines.append(f"    <lastmod>{_esc(lastmod)}</lastmod>")
        lines.append("  </url>")
    lines.append("</urlset>")
    lines.append("")
    return "\n".join(lines)


def _robots_txt(environment: str, base_url: str) -> str:
    if environment == "production":
        return (
            "User-agent: *\n"
            "Allow: /\n"
            "\n"
            f"Sitemap: {_absolute(base_url, '/sitemap.xml')}\n"
        )
    # Preview and staging builds must never be indexed.
    return "User-agent: *\nDisallow: /\n"


def _redirects_file(redirects: Sequence[Mapping[str, Any]]) -> str:
    lines = ["# LexBrief redirects: from to status"]
    for row in redirects:
        lines.append(f"{row['from_path']} {row['to_path']} {int(row['status_code'])}")
    lines.append("")
    return "\n".join(lines)


def _manifest_files(root: Path) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if rel == "manifest.json":
            continue
        payload = path.read_bytes()
        files.append(
            {
                "path": rel,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "bytes": len(payload),
            }
        )
    return files


def _manifest_sha(files: Sequence[Mapping[str, Any]]) -> str:
    canonical = json.dumps(
        [{"path": item["path"], "sha256": item["sha256"], "bytes": item["bytes"]} for item in files],
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_site(
    conn: sqlite3.Connection,
    out_dir: str | Path,
    *,
    base_url: str = "",
    environment: str = "production",
    at: str = "",
) -> dict[str, Any]:
    """Render every live page and the site's generated files into ``out_dir``.

    Returns the manifest (also written to ``out_dir/manifest.json``). The manifest lists
    every file's sha256 and a ``manifest_sha256`` over that list; it excludes itself.
    """
    if environment not in ("preview", "staging", "production"):
        raise WebsiteError(f"unknown environment {environment!r}")
    root = Path(out_dir)
    root.mkdir(parents=True, exist_ok=True)
    stamp = at or utc_now()

    live = live_pages(conn)
    by_type: dict[str, list[dict[str, Any]]] = {}
    for page in live:
        by_type.setdefault(page["page_type"], []).append(page)

    fixed_order = list(FIXED_PAGE_TYPES) + ["policy"]
    nav = [
        {"path": page["path"], "title": str(page["revision"].get("title") or page["title"])}
        for page in sorted(
            (p for p in live if p["page_type"] in fixed_order),
            key=lambda p: (
                fixed_order.index(p["page_type"]),
                int(p.get("sort_order") or 0),
                p["path"],
            ),
        )
    ]
    articles = sorted(
        by_type.get("article", []),
        key=lambda p: (str(p.get("first_published_at") or p.get("published_at") or ""), p["path"]),
        reverse=True,
    )

    def article_card(article: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "path": article["path"],
            "title": str(article["revision"].get("title") or article["title"]),
            "published_at": article.get("first_published_at") or article.get("published_at") or "",
        }

    routes: list[dict[str, Any]] = []
    for page in live:
        revision = page["revision"]
        listing: list[dict[str, Any]] = []
        if page["page_type"] == "articles":
            listing = [article_card(a) for a in articles]
        elif page["page_type"] in ("series", "tag", "category"):
            slug = page["slug"]
            key = {
                "series": lambda r: str(r.get("series") or ""),
                "tag": lambda r: slug if slug in [str(t) for t in r.get("tags") or []] else "",
                "category": lambda r: slug
                if slug in [str(c) for c in r.get("categories") or []]
                else "",
            }[page["page_type"]]
            listing = [article_card(a) for a in articles if key(a["revision"])]
        markup = render_page_html(
            page,
            revision,
            base_url=base_url,
            nav=nav,
            environment=environment,
            article_list=listing,
        )
        rel = _file_for_path(page["path"])
        _write_file(root, rel, markup)
        routes.append(
            {
                "path": page["path"],
                "file": rel,
                "page_id": page["page_id"],
                "page_type": page["page_type"],
                "title": str(revision.get("title") or page["title"]),
                "published_at": str(page.get("first_published_at") or page.get("published_at") or ""),
                "updated_at": str(revision.get("created_at") or page.get("updated_at") or ""),
            }
        )

    _write_file(root, "404.html", _not_found_html(base_url, environment))
    _write_file(root, "sitemap.xml", _sitemap_xml(routes, base_url))
    _write_file(root, "robots.txt", _robots_txt(environment, base_url))
    feed_items = [
        {
            "title": str(article["revision"].get("title") or article["title"]),
            "link": _absolute(base_url, article["path"]),
            "guid": article["page_id"],
            "pub_date": article.get("first_published_at") or article.get("published_at") or "",
            "domain": (article["revision"].get("categories") or ["Brief"])[0],
            "description": str(
                article["revision"].get("summary")
                or article["revision"].get("meta_description")
                or ""
            ),
            "source_count": len(article["revision"].get("sources") or []),
        }
        for article in articles
    ]
    _write_file(
        root,
        "feed.xml",
        render_feed(
            feed_items,
            base_url=base_url,
            generated_at=stamp,
            title=SITE_NAME,
            description=SITE_DESCRIPTION,
        ),
    )
    _write_file(root, "_redirects", _redirects_file(list_redirects(conn, active_only=True)))

    files = _manifest_files(root)
    manifest: dict[str, Any] = {
        "schema": "lexbrief-site-manifest-v1",
        "site_name": SITE_NAME,
        "environment": environment,
        "base_url": str(base_url or "").rstrip("/"),
        "generated_at": stamp,
        "pages": len(routes),
        "articles": len(articles),
        "routes": sorted(routes, key=lambda item: str(item["path"])),
        "files": files,
        "file_count": len(files),
        "bytes": sum(int(item["bytes"]) for item in files),
        "manifest_sha256": _manifest_sha(files),
    }
    _write_file(root, "manifest.json", json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return manifest


# ---------------------------------------------------------------------------
# Site audit
# ---------------------------------------------------------------------------


class _PageScan(HTMLParser):
    """Collects the tags the audit cares about from one rendered page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lang = ""
        self.title = ""
        self._title_buf: list[str] = []
        self._in_title = False
        self.meta: dict[str, str] = {}
        self.canonical = ""
        self.ldjson: list[str] = []
        self._in_ldjson = False
        self._ldjson_buf: list[str] = []
        self.links: list[str] = []
        self.images: list[str | None] = []
        self.h1: list[str] = []
        self._in_h1 = False
        self._h1_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        name = tag.lower()
        attributes = {str(k).lower(): (v if v is not None else "") for k, v in attrs}
        raw_attrs = {str(k).lower(): v for k, v in attrs}
        if name == "html":
            self.lang = attributes.get("lang", "")
        elif name == "title":
            self._in_title = True
        elif name == "meta":
            key = (attributes.get("name") or attributes.get("property") or "").lower()
            if key:
                self.meta[key] = attributes.get("content", "")
        elif name == "link":
            rel = attributes.get("rel", "").lower().split()
            if "canonical" in rel:
                self.canonical = attributes.get("href", "")
        elif name == "script":
            if attributes.get("type", "").lower() == "application/ld+json":
                self._in_ldjson = True
                self._ldjson_buf = []
        elif name == "a":
            self.links.append(attributes.get("href", ""))
        elif name == "img":
            self.images.append(raw_attrs.get("alt"))
        elif name == "h1":
            self._in_h1 = True
            self._h1_buf = []

    def handle_endtag(self, tag: str) -> None:
        name = tag.lower()
        if name == "title":
            self._in_title = False
            self.title = "".join(self._title_buf).strip()
        elif name == "script" and self._in_ldjson:
            self._in_ldjson = False
            self.ldjson.append("".join(self._ldjson_buf).strip())
        elif name == "h1":
            self._in_h1 = False
            self.h1.append("".join(self._h1_buf).strip())

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_buf.append(data)
        if self._in_ldjson:
            self._ldjson_buf.append(data)
        if self._in_h1:
            self._h1_buf.append(data)


def _scan_html(markup: str) -> _PageScan:
    scan = _PageScan()
    scan.feed(markup)
    scan.close()
    return scan


def _parse_redirects_file(text: str) -> list[tuple[str, str, int]]:
    entries: list[tuple[str, str, int]] = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) != 3:
            entries.append((parts[0] if parts else "", "", -1))
            continue
        try:
            code = int(parts[2])
        except ValueError:
            code = -1
        entries.append((parts[0], parts[1], code))
    return entries


def _build_scan(build_dir: Path) -> dict[str, Any]:
    manifest_path = build_dir / "manifest.json"
    manifest: dict[str, Any] = {}
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            manifest = {}
    pages: dict[str, _PageScan] = {}
    for path in sorted(build_dir.rglob("*.html")):
        rel = path.relative_to(build_dir).as_posix()
        pages[rel] = _scan_html(path.read_text(encoding="utf-8"))
    return {"manifest": manifest, "pages": pages}


def broken_links(build_dir: str | Path) -> list[dict[str, str]]:
    """Relative links in the built pages that resolve to no page, file or redirect."""
    root = Path(build_dir)
    scanned = _build_scan(root)
    routes = {str(item["path"]) for item in scanned["manifest"].get("routes", [])}
    redirects: set[str] = set()
    redirects_path = root / "_redirects"
    if redirects_path.is_file():
        for source, _target, code in _parse_redirects_file(
            redirects_path.read_text(encoding="utf-8")
        ):
            if code in _REDIRECT_CODES:
                redirects.add(source)
    broken: list[dict[str, str]] = []
    for rel, scan in scanned["pages"].items():
        for href in scan.links:
            text = str(href or "").strip()
            if not text or text.startswith(("#", "http://", "https://", "mailto:", "tel:")):
                continue
            if not text.startswith("/"):
                continue
            path = re.split(r"[?#]", text, maxsplit=1)[0]
            if path in routes or path in redirects:
                continue
            if path == "/":
                candidate = "index.html"
            elif path.endswith("/"):
                candidate = path.strip("/") + "/index.html"
            else:
                candidate = path.lstrip("/")
            if not (root / candidate).is_file():
                broken.append({"page": rel, "href": text})
    return broken


def site_audit(
    conn: sqlite3.Connection | None,
    build_dir: str | Path,
    *,
    base_url: str = "",
) -> dict[str, Any]:
    """Audit a built site directory against the §12 checklist; never raises on findings.

    Checks: required page set present, titles, meta descriptions, canonical URLs (unique,
    absolute), Open Graph tags, parseable JSON-LD, image alt text, internal links,
    sitemap coverage, robots.txt policy for the environment, the redirects file, preview
    noindex, and that the built routes match the pages currently live in the database.
    """
    root = Path(build_dir)
    scanned = _build_scan(root)
    manifest = scanned["manifest"]
    pages = scanned["pages"]
    environment = str(manifest.get("environment") or "production")
    base = str(base_url or manifest.get("base_url") or "").rstrip("/")
    routes = manifest.get("routes", [])
    route_paths = {str(item["path"]) for item in routes}
    checks: list[dict[str, Any]] = []
    findings: list[str] = []

    def add(name: str, passed: bool, detail: str) -> None:
        checks.append({"name": name, "passed": bool(passed), "detail": detail})
        if not passed:
            findings.append(f"{name}: {detail}")

    # 1. required page set
    missing_required = [
        item["path"]
        for item in REQUIRED_PAGES
        if _file_for_path(_path_for_spec(item)) not in pages
    ]
    add(
        "required_pages_present",
        not missing_required,
        "all required pages present"
        if not missing_required
        else "missing: " + ", ".join(missing_required),
    )

    indexable_pages = {rel: scan for rel, scan in pages.items() if rel != "404.html"}

    # 2. titles
    no_title = sorted(rel for rel, scan in pages.items() if not scan.title)
    add("titles_present", not no_title, "every page has a title" if not no_title else ", ".join(no_title))

    # 3. meta descriptions
    no_desc = sorted(
        rel for rel, scan in indexable_pages.items() if not scan.meta.get("description", "").strip()
    )
    add(
        "meta_descriptions",
        not no_desc,
        "every indexable page has a meta description" if not no_desc else ", ".join(no_desc),
    )

    # 4. canonicals: absolute and unique
    canon_missing: list[str] = []
    canon_relative: list[str] = []
    canon_seen: dict[str, str] = {}
    canon_dupes: list[str] = []
    for rel, scan in indexable_pages.items():
        href = scan.canonical.strip()
        if not href:
            canon_missing.append(rel)
            continue
        if not href.startswith("http://") and not href.startswith("https://"):
            canon_relative.append(rel)
        if href in canon_seen:
            canon_dupes.append(href)
        canon_seen[href] = rel
    canon_ok = not (canon_missing or canon_relative or canon_dupes)
    add(
        "canonical_urls",
        canon_ok,
        "every page has one absolute, unique canonical URL"
        if canon_ok
        else f"missing={canon_missing} relative={canon_relative} duplicate={canon_dupes}",
    )

    # 5. Open Graph
    no_og = sorted(
        rel
        for rel, scan in indexable_pages.items()
        if not scan.meta.get("og:title", "").strip()
        or not scan.meta.get("og:description", "").strip()
    )
    add("og_tags", not no_og, "og:title and og:description on every page" if not no_og else ", ".join(no_og))

    # 6. JSON-LD parses
    bad_jsonld: list[str] = []
    for rel, scan in indexable_pages.items():
        blocks = scan.ldjson
        if not blocks:
            bad_jsonld.append(f"{rel} (missing)")
            continue
        for block in blocks:
            try:
                parsed = json.loads(block)
            except ValueError:
                bad_jsonld.append(f"{rel} (unparseable)")
                break
            if not isinstance(parsed, dict) or "@type" not in parsed:
                bad_jsonld.append(f"{rel} (no @type)")
                break
    add(
        "jsonld_valid",
        not bad_jsonld,
        "valid JSON-LD on every page" if not bad_jsonld else ", ".join(bad_jsonld),
    )

    # 7. image alt text
    missing_alt: list[str] = []
    for rel, scan in pages.items():
        for alt in scan.images:
            if alt is None or not str(alt).strip():
                missing_alt.append(rel)
                break
    add(
        "images_alt",
        not missing_alt,
        "every image has alt text" if not missing_alt else ", ".join(missing_alt),
    )

    # 8. internal links
    broken = broken_links(root)
    add(
        "internal_links",
        not broken,
        "no broken internal links"
        if not broken
        else "; ".join(f"{item['page']} -> {item['href']}" for item in broken[:10]),
    )

    # 9. sitemap coverage
    sitemap_path = root / "sitemap.xml"
    sitemap_locs: list[str] = []
    if sitemap_path.is_file():
        xml_text = sitemap_path.read_text(encoding="utf-8")
        sitemap_locs = [
            html_lib.unescape(match) for match in re.findall(r"<loc>(.*?)</loc>", xml_text, re.S)
        ]
    expected_locs = sorted(_absolute(base, path) for path in route_paths)
    sitemap_ok = (
        sitemap_path.is_file()
        and sorted(sitemap_locs) == expected_locs
        and len(sitemap_locs) == len(set(sitemap_locs))
    )
    add(
        "sitemap",
        sitemap_ok,
        f"sitemap lists {len(sitemap_locs)} page URLs, covering every route once"
        if sitemap_ok
        else f"sitemap locs {sitemap_locs[:5]}... do not match routes {expected_locs[:5]}...",
    )

    # 10. robots.txt
    robots_path = root / "robots.txt"
    robots_text = robots_path.read_text(encoding="utf-8") if robots_path.is_file() else ""
    if environment == "production":
        robots_ok = (
            robots_path.is_file()
            and "Allow: /" in robots_text
            and f"Sitemap: {_absolute(base, '/sitemap.xml')}" in robots_text
        )
        robots_detail = "production robots.txt allows crawling and names the sitemap"
    else:
        robots_ok = robots_path.is_file() and "Disallow: /" in robots_text
        robots_detail = f"{environment} robots.txt disallows crawling"
    add("robots", robots_ok, robots_detail if robots_ok else f"robots.txt for {environment} is wrong")

    # 11. noindex policy
    noindex_bad: list[str] = []
    for rel, scan in pages.items():
        robots_meta = scan.meta.get("robots", "").lower()
        is_noindex = "noindex" in robots_meta
        if rel == "404.html":
            if not is_noindex:
                noindex_bad.append(rel)
        elif environment == "production" and is_noindex:
            noindex_bad.append(rel)
        elif environment != "production" and not is_noindex:
            noindex_bad.append(rel)
    add(
        "robots_meta_policy",
        not noindex_bad,
        "robots meta matches the build environment" if not noindex_bad else ", ".join(noindex_bad),
    )

    # 12. redirects file
    redirects_path = root / "_redirects"
    redirect_entries: list[tuple[str, str, int]] = []
    if redirects_path.is_file():
        redirect_entries = _parse_redirects_file(redirects_path.read_text(encoding="utf-8"))
    problems: list[str] = []
    seen_from: set[str] = set()
    file_ok = redirects_path.is_file()
    if not file_ok:
        problems.append("_redirects missing")
    for source, target, code in redirect_entries:
        if code not in _REDIRECT_CODES:
            problems.append(f"bad status for {source}")
        if not source.startswith("/") or not target.startswith("/"):
            problems.append(f"non-relative redirect {source}")
        if source in route_paths:
            problems.append(f"{source} is a live route")
        if source in seen_from:
            problems.append(f"duplicate redirect {source}")
        seen_from.add(source)
        if target not in route_paths:
            candidate = "index.html" if target == "/" else (
                target.strip("/") + "/index.html" if target.endswith("/") else target.lstrip("/")
            )
            if not (root / candidate).is_file() and target not in {
                "/feed.xml",
                "/sitemap.xml",
            }:
                problems.append(f"target {target} does not resolve")
    add(
        "redirects",
        not problems,
        f"{len(redirect_entries)} redirect(s) valid" if not problems else "; ".join(problems),
    )

    # 13. built routes match the database's live pages
    db_routes_ok = True
    db_detail = "no database connection supplied"
    if conn is not None:
        expected = {
            canonical_path(page["page_type"], page["slug"]) for page in live_pages(conn)
        }
        db_routes_ok = expected == route_paths
        db_detail = (
            f"build routes match {len(expected)} live page(s)"
            if db_routes_ok
            else f"build has {sorted(route_paths - expected)} extra, "
            f"database has {sorted(expected - route_paths)} missing"
        )
    add("routes_match_published_pages", db_routes_ok, db_detail)

    passed = all(check["passed"] for check in checks)
    return {
        "passed": passed,
        "environment": environment,
        "base_url": base,
        "checks": checks,
        "findings": findings,
        "counts": {
            "pages": len(pages),
            "files": len(manifest.get("files", [])),
            "routes": len(routes),
            "sitemap_urls": len(sitemap_locs),
            "redirects": len(redirect_entries),
            "broken_links": len(broken),
        },
    }


def _path_for_spec(spec: Mapping[str, str]) -> str:
    return canonical_path(spec["page_type"], spec["slug"])


# ---------------------------------------------------------------------------
# Link suggestions
# ---------------------------------------------------------------------------


def _tokens(text: Any) -> set[str]:
    words = re.findall(r"[a-z0-9]{4,}", str(text or "").lower())
    return set(words)


def link_suggestions(
    conn: sqlite3.Connection, page_id: str, *, limit: int = 5
) -> list[dict[str, Any]]:
    """Deterministic internal-link suggestions from title/tag word overlap with live pages."""
    page = get_page(conn, page_id)
    revision = page.get("revision") or {}
    own_text = " ".join(
        [str(revision.get("title") or ""), " ".join(str(t) for t in revision.get("tags") or [])]
    )
    own_tokens = _tokens(own_text)
    scored: list[tuple[int, str, str]] = []
    for other in live_pages(conn):
        if other["page_id"] == page_id:
            continue
        other_rev = other["revision"]
        other_text = " ".join(
            [str(other_rev.get("title") or ""), " ".join(str(t) for t in other_rev.get("tags") or [])]
        )
        score = len(own_tokens & _tokens(other_text))
        if score > 0:
            scored.append((score, other["path"], str(other_rev.get("title") or other["title"])))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [
        {"path": path, "title": title, "score": score}
        for score, path, title in scored[: max(0, int(limit))]
    ]


# ---------------------------------------------------------------------------
# Releases: build record, approval, publish, rollback
# ---------------------------------------------------------------------------


def _deploy_dict(row: Mapping[str, Any]) -> dict[str, Any]:
    deploy = dict(row)
    try:
        deploy["manifest"] = json.loads(str(deploy.get("manifest_json") or "{}"))
    except ValueError:
        deploy["manifest"] = {}
    return deploy


def record_build(
    conn: sqlite3.Connection,
    manifest: Mapping[str, Any],
    build_dir: str | Path,
    *,
    environment: str = "",
    base_url: str = "",
    actor: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    """Record a finished build in ``site_deploys`` (status ``built``); idempotent per build."""
    env = str(environment or manifest.get("environment") or "preview")
    stamp = at or str(manifest.get("generated_at") or "") or utc_now()
    deploy_id = deterministic_id("dep", env, str(manifest.get("manifest_sha256") or ""), stamp)
    existing = _one(conn, "SELECT * FROM site_deploys WHERE deploy_id = ?", (deploy_id,))
    if existing is not None:
        return _deploy_dict(existing)
    conn.execute(
        """
        INSERT INTO site_deploys (
            deploy_id, environment, status, manifest_json, manifest_sha256,
            file_count, bytes, build_dir, base_url, created_by, created_at
        ) VALUES (?, ?, 'built', ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            deploy_id,
            env,
            json.dumps(dict(manifest), sort_keys=True),
            str(manifest.get("manifest_sha256") or ""),
            int(manifest.get("file_count") or 0),
            int(manifest.get("bytes") or 0),
            str(Path(build_dir)),
            str(base_url or manifest.get("base_url") or ""),
            actor,
            stamp,
        ),
    )
    audit.record(
        conn,
        "site.deploy.built",
        actor=actor,
        entity_type="site_deploy",
        entity_id=deploy_id,
        detail={
            "environment": env,
            "manifest_sha256": str(manifest.get("manifest_sha256") or ""),
            "files": int(manifest.get("file_count") or 0),
        },
        created_at=stamp,
    )
    conn.commit()
    return _deploy_dict(_one(conn, "SELECT * FROM site_deploys WHERE deploy_id = ?", (deploy_id,)) or {})


def approve_release(
    conn: sqlite3.Connection,
    deploy_id: str,
    *,
    approved_by: str = "owner",
    approval_ref: str,
    actor: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    """Record the owner's approval reference for a staged release before a production publish."""
    row = _one(conn, "SELECT * FROM site_deploys WHERE deploy_id = ?", (deploy_id,))
    if row is None:
        raise WebsiteError(f"no deploy with id {deploy_id!r}")
    if approved_by != "owner":
        raise WebsiteError("only the owner can approve a release")
    reference = str(approval_ref or "").strip()
    if not reference:
        raise WebsiteError("a release approval needs a non-empty approval_ref")
    if row["status"] not in ("built", "failed"):
        raise WebsiteError(
            f"only a built or failed release can be approved (status is {row['status']!r})"
        )
    stamp = at or utc_now()
    conn.execute(
        """
        UPDATE site_deploys
           SET approval_ref = ?, approved_by = ?, status = 'built', detail = ''
         WHERE deploy_id = ?
        """,
        (reference, approved_by, deploy_id),
    )
    audit.record(
        conn,
        "site.deploy.approved",
        actor=actor,
        entity_type="site_deploy",
        entity_id=deploy_id,
        detail={"approval_ref": reference, "environment": row["environment"]},
        created_at=stamp,
    )
    conn.commit()
    return _deploy_dict(_one(conn, "SELECT * FROM site_deploys WHERE deploy_id = ?", (deploy_id,)) or {})


Publisher = Callable[[str, str, str], Mapping[str, Any]]
Verifier = Callable[[str, str], Mapping[str, Any]]


def _default_verifier(conn: sqlite3.Connection | None) -> Verifier:
    def verify(build_dir: str, base_url: str) -> Mapping[str, Any]:
        result = site_audit(conn, build_dir, base_url=base_url)
        passed = sum(1 for check in result["checks"] if check["passed"])
        return {
            "ok": bool(result["passed"]),
            "detail": f"site audit {passed}/{len(result['checks'])} checks passed",
            "checks": result["checks"],
            "findings": result["findings"],
        }

    return verify


def publish_release(
    conn: sqlite3.Connection,
    deploy_id: str,
    *,
    publisher: Publisher | None = None,
    verifier: Verifier | None = None,
    approval_ref: str = "",
    approved_by: str = "",
    actor: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    """Send a built release through ``publisher`` and mark it verified only when ``verifier`` passes.

    * Production releases need a recorded owner approval reference (on the row or supplied
      here with ``approved_by='owner'``); otherwise :class:`PublishBlocked` is raised and
      nothing is sent.
    * With no ``publisher`` nothing is sent: the release stays ``built`` and the result
      says ``published: False``.
    * ``publisher(build_dir, base_url, environment)`` returns ``{"ok": bool, "detail": str}``.
    * ``verifier(build_dir, base_url)`` returns ``{"ok": bool, "detail": str}``; the
      default runs :func:`site_audit` over the built directory.
    """
    row = _one(conn, "SELECT * FROM site_deploys WHERE deploy_id = ?", (deploy_id,))
    if row is None:
        raise WebsiteError(f"no deploy with id {deploy_id!r}")
    stamp = at or utc_now()
    env = str(row["environment"])
    effective_ref = str(approval_ref or row["approval_ref"] or "").strip()
    effective_by = str(approved_by or row["approved_by"] or "").strip()
    if env == "production":
        if effective_by != "owner" or not effective_ref:
            raise PublishBlocked(
                "production deployment is blocked: it needs an owner approval reference"
                " (approve_release with approved_by='owner' and a non-empty approval_ref)"
            )
    if row["status"] in ("verified",):
        raise WebsiteError("this release is already verified")
    if row["status"] == "deployed":
        raise WebsiteError("this release was already handed to the publisher; verify it instead")
    build_dir = str(row["build_dir"] or "")
    base_url = str(row["base_url"] or "")
    if not build_dir or not Path(build_dir).is_dir():
        conn.execute(
            "UPDATE site_deploys SET status = 'failed', detail = ?, completed_at = ? WHERE deploy_id = ?",
            ("the built directory is missing on disk", stamp, deploy_id),
        )
        conn.commit()
        return {
            "deploy_id": deploy_id,
            "environment": env,
            "status": "failed",
            "published": False,
            "verified": False,
            "detail": "the built directory is missing on disk",
        }
    if publisher is None:
        detail = "no deploy publisher configured; release is staged and nothing was sent"
        conn.execute(
            "UPDATE site_deploys SET detail = ? WHERE deploy_id = ?", (detail, deploy_id)
        )
        conn.commit()
        return {
            "deploy_id": deploy_id,
            "environment": env,
            "status": row["status"],
            "published": False,
            "verified": False,
            "detail": detail,
        }
    try:
        outcome = dict(publisher(build_dir, base_url, env) or {})
    except Exception as exc:  # noqa: BLE001 - a publisher failure is reported, never hidden
        outcome = {"ok": False, "detail": f"publisher raised: {exc}"}
    if not outcome.get("ok"):
        detail = str(outcome.get("detail") or "publisher reported failure")
        conn.execute(
            """
            UPDATE site_deploys
               SET status = 'failed', detail = ?, approval_ref = ?, approved_by = ?,
                   completed_at = ?
             WHERE deploy_id = ?
            """,
            (detail, effective_ref, effective_by, stamp, deploy_id),
        )
        audit.record(
            conn,
            "site.deploy.failed",
            actor=actor,
            entity_type="site_deploy",
            entity_id=deploy_id,
            detail={"environment": env, "detail": detail},
            created_at=stamp,
        )
        conn.commit()
        return {
            "deploy_id": deploy_id,
            "environment": env,
            "status": "failed",
            "published": False,
            "verified": False,
            "detail": detail,
        }
    publish_detail = str(outcome.get("detail") or "publisher reported success")
    conn.execute(
        """
        UPDATE site_deploys
           SET status = 'deployed', detail = ?, approval_ref = ?, approved_by = ?
         WHERE deploy_id = ?
        """,
        (publish_detail, effective_ref, effective_by, deploy_id),
    )
    verify_fn = verifier or _default_verifier(conn)
    try:
        checked = dict(verify_fn(build_dir, base_url) or {})
    except Exception as exc:  # noqa: BLE001
        checked = {"ok": False, "detail": f"verifier raised: {exc}"}
    verify_detail = str(checked.get("detail") or "")
    if not checked.get("ok"):
        detail = f"{publish_detail}; verification failed: {verify_detail}"
        conn.execute(
            "UPDATE site_deploys SET status = 'failed', detail = ?, completed_at = ? WHERE deploy_id = ?",
            (detail, stamp, deploy_id),
        )
        audit.record(
            conn,
            "site.deploy.failed",
            actor=actor,
            entity_type="site_deploy",
            entity_id=deploy_id,
            detail={"environment": env, "detail": detail},
            created_at=stamp,
        )
        conn.commit()
        return {
            "deploy_id": deploy_id,
            "environment": env,
            "status": "failed",
            "published": True,
            "verified": False,
            "detail": detail,
        }
    detail = f"{publish_detail}; {verify_detail}"
    conn.execute(
        "UPDATE site_deploys SET status = 'verified', detail = ?, completed_at = ? WHERE deploy_id = ?",
        (detail, stamp, deploy_id),
    )
    if env == "production":
        conn.execute(
            """
            UPDATE site_deploys
               SET status = 'rolled_back',
                   detail = CASE WHEN detail = '' THEN 'superseded by a newer production release'
                                 ELSE detail END
             WHERE environment = 'production' AND status = 'verified' AND deploy_id <> ?
            """,
            (deploy_id,),
        )
    audit.record(
        conn,
        "site.deploy.verified",
        actor=actor,
        entity_type="site_deploy",
        entity_id=deploy_id,
        detail={"environment": env, "detail": detail},
        created_at=stamp,
    )
    conn.commit()
    return {
        "deploy_id": deploy_id,
        "environment": env,
        "status": "verified",
        "published": True,
        "verified": True,
        "detail": detail,
    }


def rollback_to(
    conn: sqlite3.Connection,
    target_deploy_id: str,
    *,
    publisher: Publisher | None = None,
    verifier: Verifier | None = None,
    approval_ref: str = "",
    approved_by: str = "",
    actor: str = "owner",
    at: str = "",
) -> dict[str, Any]:
    """Republish the stored build directory of a previously verified release.

    A new ``site_deploys`` row is created with ``restored_from`` naming the target, then the
    normal :func:`publish_release` path applies (including the production approval gate and
    the verifier). The target must have been verified at least once and its build directory
    must still exist on disk.
    """
    target = _one(conn, "SELECT * FROM site_deploys WHERE deploy_id = ?", (target_deploy_id,))
    if target is None:
        raise WebsiteError(f"no deploy with id {target_deploy_id!r}")
    if target["status"] not in ("verified", "rolled_back"):
        raise WebsiteError(
            f"only a previously verified release can be rolled back to (status is {target['status']!r})"
        )
    if not str(target["completed_at"] or "").strip():
        raise WebsiteError("the target release was never completed, so it cannot be a rollback target")
    build_dir = str(target["build_dir"] or "")
    if not build_dir or not Path(build_dir).is_dir():
        raise WebsiteError("the target release's build directory no longer exists on disk")
    stamp = at or utc_now()
    deploy_id = deterministic_id("dep", "rollback", target_deploy_id, stamp)
    existing = _one(conn, "SELECT * FROM site_deploys WHERE deploy_id = ?", (deploy_id,))
    if existing is None:
        conn.execute(
            """
            INSERT INTO site_deploys (
                deploy_id, environment, status, manifest_json, manifest_sha256,
                file_count, bytes, build_dir, base_url, restored_from, created_by, created_at
            ) VALUES (?, ?, 'built', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                deploy_id,
                target["environment"],
                target["manifest_json"],
                target["manifest_sha256"],
                int(target["file_count"] or 0),
                int(target["bytes"] or 0),
                build_dir,
                target["base_url"],
                target_deploy_id,
                actor,
                stamp,
            ),
        )
        conn.commit()
    result = publish_release(
        conn,
        deploy_id,
        publisher=publisher,
        verifier=verifier,
        approval_ref=approval_ref,
        approved_by=approved_by,
        actor=actor,
        at=stamp,
    )
    result["restored_from"] = target_deploy_id
    return result


def current_release(conn: sqlite3.Connection, environment: str = "production") -> dict[str, Any] | None:
    row = _one(
        conn,
        "SELECT * FROM site_deploys WHERE environment = ? AND status = 'verified'"
        " ORDER BY completed_at DESC, created_at DESC, deploy_id DESC LIMIT 1",
        (environment,),
    )
    return _deploy_dict(row) if row is not None else None


def list_deploys(conn: sqlite3.Connection, *, environment: str = "") -> list[dict[str, Any]]:
    sql = "SELECT * FROM site_deploys"
    params: list[Any] = []
    if environment:
        sql += " WHERE environment = ?"
        params.append(environment)
    sql += " ORDER BY created_at ASC, deploy_id ASC"
    return [_deploy_dict(row) for row in _query(conn, sql, params)]
