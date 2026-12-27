"""Website and CMS (spec §12): pages, workflow, revisions, redirects, build, audit and deploys."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from lexbrief import website
from lexbrief.storage.schema import initialize_schema

NOW = "2026-12-18T02:30:00+00:00"
LATER = "2026-12-18T03:00:00+00:00"
BASE = "https://mohithsbrief.example"


def _conn() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    initialize_schema(connection)
    return connection


def _published(connection: sqlite3.Connection, **fields) -> dict:
    page = website.create_page(connection, at=NOW, **fields)
    pid = page["page_id"]
    website.submit_page(connection, pid, actor="editor", at=NOW)
    website.approve_page(connection, pid, actor="owner", at=NOW)
    return website.publish_page(connection, pid, actor="owner", at=NOW)


def _article(connection: sqlite3.Connection, slug: str = "a-brief", **extra) -> dict:
    return _published(
        connection,
        page_type="article",
        slug=slug,
        title="A brief on motor accident compensation",
        body_markdown="## Holding\n\n- First point\n- Second point\n",
        summary="What the court decided.",
        meta_description="A short summary of the motor accident compensation ruling.",
        tags=["motor-accidents"],
        categories=["legal"],
        author="Mohith",
        **extra,
    )


def test_required_pages_bootstrap_publishes_the_twelve_public_pages() -> None:
    connection = _conn()
    try:
        created = website.bootstrap_required_pages(connection, at=NOW)
        assert len(website.REQUIRED_PAGES) == 12
        assert len(created) == 12
        assert all(item["status"] == "published" for item in created)
        paths = {item["path"] for item in created}
        assert paths == {
            "/",
            "/about/",
            "/articles/",
            "/legal-briefings/",
            "/business-technology/",
            "/research/",
            "/projects/",
            "/newsletter/",
            "/contact/",
            "/privacy/",
            "/policies/editorial-policy/",
            "/policies/corrections-policy/",
        }
        again = website.bootstrap_required_pages(connection, at=LATER)
        assert [item["page_id"] for item in again] == [item["page_id"] for item in created]
        assert len(website.list_pages(connection)) == 12
    finally:
        connection.close()


def test_canonical_paths_and_page_identity_rules() -> None:
    connection = _conn()
    try:
        assert website.canonical_path("home", "home") == "/"
        assert website.canonical_path("about", "about") == "/about/"
        assert website.canonical_path("policy", "editorial-policy") == "/policies/editorial-policy/"
        assert website.canonical_path("article", "a-brief") == "/articles/a-brief/"
        assert website.canonical_path("series", "the-bench") == "/series/the-bench/"
        assert website.canonical_path("tag", "motor-accidents") == "/tags/motor-accidents/"
        assert website.canonical_path("category", "legal") == "/categories/legal/"
        with pytest.raises(website.WebsiteError):
            website.create_page(connection, page_type="home", slug="start", title="Home")
        with pytest.raises(website.WebsiteError):
            website.create_page(connection, page_type="article", slug="Bad Slug", title="Bad")
        with pytest.raises(website.WebsiteError):
            website.create_page(connection, page_type="article", slug="x", title="   ")
        with pytest.raises(website.WebsiteError):
            website.create_page(
                connection, page_type="article", slug="x", title="X", canonical_override="/elsewhere/"
            )
        website.create_page(connection, page_type="article", slug="a-brief", title="A brief")
        with pytest.raises(website.WebsiteError):
            website.create_page(connection, page_type="article", slug="a-brief", title="Again")
    finally:
        connection.close()


def test_create_page_starts_as_draft_at_revision_one() -> None:
    connection = _conn()
    try:
        sources = [{"title": "Supreme Court of India", "url": "https://www.sci.gov.in/x"}]
        page = website.create_page(
            connection,
            page_type="article",
            slug="a-brief",
            title="A brief",
            body_markdown="Body text.",
            summary="Summary.",
            meta_description="Meta description.",
            sources=sources,
            tags=["motor-accidents"],
            categories=["legal"],
            author="Mohith",
            editor="Desk",
            change_note="First draft",
            at=NOW,
        )
        assert page["status"] == "draft"
        assert page["current_revision"] == 1
        assert page["approved_revision"] == 0
        assert page["published_revision"] == 0
        assert page["path"] == "/articles/a-brief/"
        revision = page["revision"]
        assert revision["revision_number"] == 1
        assert revision["sources"] == sources
        assert revision["tags"] == ["motor-accidents"]
        assert revision["categories"] == ["legal"]
        assert revision["author"] == "Mohith"
        assert revision["editor"] == "Desk"
        assert revision["autosaved"] == 0
        audit = connection.execute(
            "SELECT action FROM audit_logs WHERE entity_type = 'site_page' AND entity_id = ?",
            (page["page_id"],),
        ).fetchall()
        assert [row["action"] for row in audit] == ["site.page.created"]
    finally:
        connection.close()


def test_workflow_enforces_review_owner_approval_and_publish_order() -> None:
    connection = _conn()
    try:
        empty = website.create_page(
            connection, page_type="article", slug="empty", title="Empty", at=NOW
        )
        with pytest.raises(website.WebsiteError):
            website.submit_page(connection, empty["page_id"], actor="editor", at=NOW)
        website.edit_page(
            connection, empty["page_id"], body_markdown="Now with a body.", at=NOW
        )
        with pytest.raises(website.WebsiteError):
            website.publish_page(connection, empty["page_id"], actor="owner", at=NOW)
        submitted = website.submit_page(connection, empty["page_id"], actor="editor", at=NOW)
        assert submitted["status"] == "in_review"
        with pytest.raises(website.WebsiteError):
            website.approve_page(connection, empty["page_id"], actor="editor", at=NOW)
        assert website.get_page(connection, empty["page_id"])["status"] == "in_review"
        approved = website.approve_page(connection, empty["page_id"], actor="owner", at=NOW)
        assert approved["status"] == "approved"
        assert approved["approved_revision"] == 2
        published = website.publish_page(connection, empty["page_id"], actor="owner", at=NOW)
        assert published["status"] == "published"
        assert published["published_revision"] == 2
        assert published["published_at"] == NOW
        assert published["first_published_at"] == NOW
        with pytest.raises(website.WebsiteError):
            website.publish_page(connection, empty["page_id"], actor="owner", at=LATER)
        with pytest.raises(website.WebsiteError):
            website.submit_page(connection, empty["page_id"], actor="editor", at=LATER)
    finally:
        connection.close()


def test_editing_a_published_page_keeps_the_published_revision_live() -> None:
    connection = _conn()
    try:
        page = _published(
            connection,
            page_type="article",
            slug="a-brief",
            title="A brief",
            body_markdown="Version one.",
            summary="Summary.",
            meta_description="Meta description.",
        )
        pid = page["page_id"]
        edited = website.edit_page(
            connection, pid, body_markdown="Version two.", change_note="Second pass",
            editor="Desk", at=LATER,
        )
        assert edited["status"] == "draft"
        assert edited["current_revision"] == 2
        assert edited["approved_revision"] == 0
        assert edited["published_revision"] == 1
        live = {item["page_id"]: item for item in website.live_pages(connection)}
        assert live[pid]["revision"]["revision_number"] == 1
        assert live[pid]["revision"]["body_markdown"] == "Version one."
        with pytest.raises(website.WebsiteError):
            website.publish_page(connection, pid, actor="owner", at=LATER)
        website.submit_page(connection, pid, actor="editor", at=LATER)
        website.approve_page(connection, pid, actor="owner", at=LATER)
        republished = website.publish_page(connection, pid, actor="owner", at=LATER)
        assert republished["published_revision"] == 2
        assert republished["first_published_at"] == NOW
        assert republished["published_at"] == LATER
    finally:
        connection.close()


def test_autosave_creates_flagged_revision_and_demotes_to_draft() -> None:
    connection = _conn()
    try:
        page = _published(
            connection,
            page_type="article",
            slug="a-brief",
            title="A brief",
            body_markdown="Published body.",
            meta_description="Meta description.",
        )
        pid = page["page_id"]
        autosaved = website.autosave_draft(
            connection, pid, body_markdown="Unfinished draft text.", actor="editor", at=LATER
        )
        assert autosaved["status"] == "draft"
        assert autosaved["current_revision"] == 2
        assert autosaved["approved_revision"] == 0
        assert autosaved["published_revision"] == 1
        revisions = website.page_revisions(connection, pid)
        assert [r["revision_number"] for r in revisions] == [1, 2]
        assert [r["autosaved"] for r in revisions] == [0, 1]
        assert revisions[1]["change_note"] == "Autosave"
        assert revisions[0]["body_markdown"] == "Published body."
    finally:
        connection.close()


def test_archive_requires_owner_confirmation_and_restore_returns_draft() -> None:
    connection = _conn()
    try:
        page = _article(connection)
        pid = page["page_id"]
        with pytest.raises(website.WebsiteError):
            website.archive_page(connection, pid, actor="owner", at=NOW)
        with pytest.raises(website.WebsiteError):
            website.archive_page(connection, pid, actor="editor", confirm=True, at=NOW)
        archived = website.archive_page(
            connection, pid, actor="owner", confirm=True, reason="superseded", at=LATER
        )
        assert archived["status"] == "archived"
        assert archived["archived_at"] == LATER
        assert archived["published_revision"] == 0
        assert pid not in {item["page_id"] for item in website.live_pages(connection)}
        with pytest.raises(website.WebsiteError):
            website.edit_page(connection, pid, summary="x", at=LATER)
        with pytest.raises(website.WebsiteError):
            website.archive_page(connection, pid, actor="owner", confirm=True, at=LATER)
        restored = website.restore_page(connection, pid, actor="owner", at=LATER)
        assert restored["status"] == "draft"
        assert restored["approved_revision"] == 0
        assert restored["published_revision"] == 0
        assert restored["archived_at"] == ""
        with pytest.raises(website.WebsiteError):
            website.restore_page(connection, pid, actor="owner", at=LATER)
    finally:
        connection.close()


def test_featured_media_needs_alt_text_for_approval() -> None:
    connection = _conn()
    try:
        page = website.create_page(
            connection,
            page_type="article",
            slug="a-brief",
            title="A brief",
            body_markdown="Body.",
            featured_media_id="med_1",
            featured_media_alt="",
            at=NOW,
        )
        pid = page["page_id"]
        website.submit_page(connection, pid, actor="editor", at=NOW)
        with pytest.raises(website.WebsiteError):
            website.approve_page(connection, pid, actor="owner", at=NOW)
        website.edit_page(
            connection, pid, featured_media_alt="A courtroom sketch of the bench", at=NOW
        )
        website.submit_page(connection, pid, actor="editor", at=NOW)
        approved = website.approve_page(connection, pid, actor="owner", at=NOW)
        assert approved["status"] == "approved"
        assert approved["revision"]["featured_media_alt"] == "A courtroom sketch of the bench"
    finally:
        connection.close()


def test_unpublish_and_republish_keep_approval_and_first_published_date() -> None:
    connection = _conn()
    try:
        page = _article(connection)
        pid = page["page_id"]
        unpublished = website.unpublish_page(
            connection, pid, actor="owner", reason="withdrawn", at=LATER
        )
        assert unpublished["status"] == "unpublished"
        assert unpublished["published_revision"] == 0
        assert unpublished["approved_revision"] == 1
        assert pid not in {item["page_id"] for item in website.live_pages(connection)}
        with pytest.raises(website.WebsiteError):
            website.unpublish_page(connection, pid, actor="owner", at=LATER)
        republished = website.publish_page(connection, pid, actor="owner", at=LATER)
        assert republished["status"] == "published"
        assert republished["published_revision"] == 1
        assert republished["first_published_at"] == NOW
        assert republished["published_at"] == LATER
    finally:
        connection.close()


def test_revisions_are_numbered_and_history_is_kept() -> None:
    connection = _conn()
    try:
        page = website.create_page(
            connection, page_type="article", slug="a-brief", title="A brief",
            body_markdown="One.", at=NOW,
        )
        pid = page["page_id"]
        website.edit_page(connection, pid, body_markdown="Two.", change_note="Second", at=NOW)
        website.edit_page(connection, pid, body_markdown="Three.", change_note="Third", at=NOW)
        website.autosave_draft(connection, pid, body_markdown="Four (auto).", at=NOW)
        revisions = website.page_revisions(connection, pid)
        assert [r["revision_number"] for r in revisions] == [1, 2, 3, 4]
        assert [r["body_markdown"] for r in revisions] == ["One.", "Two.", "Three.", "Four (auto)."]
        assert [r["autosaved"] for r in revisions] == [0, 0, 0, 1]
        assert revisions[1]["change_note"] == "Second"
        assert revisions[2]["change_note"] == "Third"
        assert website.get_revision(connection, pid, 99) is None
        assert website.get_page(connection, pid)["current_revision"] == 4
    finally:
        connection.close()


def test_redirects_validate_sources_targets_and_chains() -> None:
    connection = _conn()
    try:
        website.bootstrap_required_pages(connection, at=NOW)
        redirect = website.add_redirect(
            connection, "/old-about/", "/about/", status_code=301, reason="moved", at=NOW
        )
        assert redirect["from_path"] == "/old-about/"
        assert redirect["to_path"] == "/about/"
        assert redirect["active"] == 1
        assert website.resolve_redirect(connection, "/old-about/") == "/about/"
        assert website.resolve_redirect(connection, "/nowhere/") is None
        with pytest.raises(website.WebsiteError):
            website.add_redirect(connection, "/about/", "/", at=NOW)
        with pytest.raises(website.WebsiteError):
            website.add_redirect(connection, "/same/", "/same/", at=NOW)
        with pytest.raises(website.WebsiteError):
            website.add_redirect(connection, "/chain/", "/old-about/", at=NOW)
        with pytest.raises(website.WebsiteError):
            website.add_redirect(connection, "/old-about/", "/contact/", at=NOW)
        with pytest.raises(website.WebsiteError):
            website.add_redirect(connection, "/bad/", "/about/", status_code=200, at=NOW)
        with pytest.raises(website.WebsiteError):
            website.add_redirect(connection, "no-slash", "/about/", at=NOW)
    finally:
        connection.close()


def test_deactivated_redirects_stop_resolving_and_can_be_reactivated() -> None:
    connection = _conn()
    try:
        website.bootstrap_required_pages(connection, at=NOW)
        redirect = website.add_redirect(connection, "/old-contact/", "/contact/", at=NOW)
        deactivated = website.deactivate_redirect(
            connection, redirect["redirect_id"], actor="owner", at=LATER
        )
        assert deactivated["active"] == 0
        assert website.resolve_redirect(connection, "/old-contact/") is None
        assert website.list_redirects(connection, active_only=True) == []
        assert len(website.list_redirects(connection, active_only=False)) == 1
        revived = website.add_redirect(connection, "/old-contact/", "/contact/", at=LATER)
        assert revived["redirect_id"] == redirect["redirect_id"]
        assert revived["active"] == 1
        assert website.resolve_redirect(connection, "/old-contact/") == "/contact/"
    finally:
        connection.close()


def test_production_build_and_site_audit_pass_every_check(tmp_path: Path) -> None:
    connection = _conn()
    try:
        article = _article(
            connection,
            sources=[
                {"title": "Supreme Court of India", "url": "https://www.sci.gov.in/judgment"}
            ],
        )
        website.bootstrap_required_pages(connection, at=NOW)
        website.add_redirect(connection, "/old-about/", "/about/", at=NOW)
        tag = _published(
            connection,
            page_type="tag",
            slug="motor-accidents",
            title="Motor accidents",
            body_markdown="Articles on motor accidents.",
            summary="Motor accidents",
            meta_description="Articles about motor accident compensation.",
        )
        out = tmp_path / "site"
        manifest = website.build_site(
            connection, out, base_url=BASE, environment="production", at=NOW
        )
        assert manifest["schema"] == "lexbrief-site-manifest-v1"
        assert manifest["pages"] == len(website.live_pages(connection)) == 14
        assert manifest["articles"] == 1
        assert manifest["file_count"] == len(manifest["files"])
        assert len(manifest["manifest_sha256"]) == 64
        for name in ("404.html", "sitemap.xml", "robots.txt", "feed.xml", "_redirects",
                     "manifest.json"):
            assert (out / name).is_file(), name
        article_html = (out / "articles" / "a-brief" / "index.html").read_text(encoding="utf-8")
        assert 'rel="canonical"' in article_html
        assert 'application/ld+json' in article_html
        assert "NewsArticle" in article_html
        assert '# ' not in article_html
        assert "<h2>Holding</h2>" in article_html
        assert '<section aria-label="Sources">' in article_html
        assert "https://www.sci.gov.in/judgment" in article_html
        assert article["path"] == "/articles/a-brief/"
        assert tag["path"] == "/tags/motor-accidents/"
        assert "/tags/motor-accidents/" in article_html
        audit = website.site_audit(connection, out, base_url=BASE)
        assert audit["passed"] is True, audit["findings"]
        names = {check["name"] for check in audit["checks"]}
        assert names == {
            "required_pages_present",
            "titles_present",
            "meta_descriptions",
            "canonical_urls",
            "og_tags",
            "jsonld_valid",
            "images_alt",
            "internal_links",
            "sitemap",
            "robots",
            "robots_meta_policy",
            "redirects",
            "routes_match_published_pages",
        }
        assert audit["counts"]["redirects"] == 1
        assert audit["counts"]["broken_links"] == 0
        robots = (out / "robots.txt").read_text(encoding="utf-8")
        assert "Allow: /" in robots
        assert f"Sitemap: {BASE}/sitemap.xml" in robots
        assert 'name="robots" content="noindex"' in (out / "404.html").read_text(encoding="utf-8")
        feed = (out / "feed.xml").read_text(encoding="utf-8")
        assert f"{BASE}/articles/a-brief/" in feed
    finally:
        connection.close()


def test_preview_build_is_noindex_and_disallowed_from_crawling(tmp_path: Path) -> None:
    connection = _conn()
    try:
        website.bootstrap_required_pages(connection, at=NOW)
        out = tmp_path / "preview"
        website.build_site(
            connection, out, base_url="https://preview.example", environment="preview", at=NOW
        )
        assert "Disallow: /" in (out / "robots.txt").read_text(encoding="utf-8")
        assert "Allow: /" not in (out / "robots.txt").read_text(encoding="utf-8")
        pages = sorted(out.rglob("*.html"))
        assert len(pages) == 13
        for path in pages:
            assert 'name="robots" content="noindex"' in path.read_text(encoding="utf-8"), path
        audit = website.site_audit(connection, out, base_url="https://preview.example")
        assert audit["passed"] is True, audit["findings"]
        assert audit["environment"] == "preview"
    finally:
        connection.close()


def test_site_audit_detects_tampering_and_broken_links(tmp_path: Path) -> None:
    connection = _conn()
    try:
        website.bootstrap_required_pages(connection, at=NOW)
        clean = tmp_path / "clean"
        website.build_site(connection, clean, base_url=BASE, environment="production", at=NOW)
        assert website.site_audit(connection, clean, base_url=BASE)["passed"] is True
        broken = tmp_path / "broken"
        shutil.copytree(clean, broken)
        about = broken / "about" / "index.html"
        text = about.read_text(encoding="utf-8")
        text = text.replace(
            '<meta name="description" content="', '<meta name="x-description" content="', 1
        ).replace("</main>", '<p><a href="/missing-page/">Read more</a></p></main>', 1)
        about.write_text(text, encoding="utf-8")
        (broken / "sitemap.xml").write_text("<urlset></urlset>", encoding="utf-8")
        audit = website.site_audit(connection, broken, base_url=BASE)
        assert audit["passed"] is False
        failed = {check["name"] for check in audit["checks"] if not check["passed"]}
        assert {"meta_descriptions", "internal_links", "sitemap"} <= failed
        links = website.broken_links(broken)
        assert {"page": "about/index.html", "href": "/missing-page/"} in links
    finally:
        connection.close()


def test_link_suggestions_rank_by_word_overlap_and_exclude_self() -> None:
    connection = _conn()
    try:
        first = _article(connection, slug="motor-compensation-ruling")
        second = _published(
            connection,
            page_type="article",
            slug="motor-accidents-explained",
            title="Motor accidents explained by the Supreme Court",
            body_markdown="Body.",
            summary="Summary.",
            meta_description="Screening of the motor accidents ruling.",
            tags=["motor-accidents"],
        )
        suggestions = website.link_suggestions(connection, first["page_id"], limit=5)
        paths = [item["path"] for item in suggestions]
        assert "/articles/motor-accidents-explained/" in paths
        assert "/articles/motor-compensation-ruling/" not in paths
        assert all(set(item) == {"path", "title", "score"} for item in suggestions)
        assert suggestions[0]["path"] == second["path"]
        assert suggestions[0]["score"] >= 2
        assert website.link_suggestions(connection, first["page_id"], limit=0) == []
    finally:
        connection.close()


def test_record_build_is_idempotent_and_approve_release_requires_owner_reference(
    tmp_path: Path,
) -> None:
    connection = _conn()
    try:
        website.bootstrap_required_pages(connection, at=NOW)
        out = tmp_path / "stage"
        manifest = website.build_site(
            connection, out, base_url=BASE, environment="staging", at=NOW
        )
        deploy = website.record_build(
            connection, manifest, out, environment="staging", base_url=BASE, at=NOW
        )
        again = website.record_build(
            connection, manifest, out, environment="staging", base_url=BASE, at=NOW
        )
        assert deploy["status"] == "built"
        assert deploy["manifest_sha256"] == manifest["manifest_sha256"]
        assert again["deploy_id"] == deploy["deploy_id"]
        assert len(website.list_deploys(connection)) == 1
        with pytest.raises(website.WebsiteError):
            website.approve_release(
                connection, deploy["deploy_id"], approved_by="editor", approval_ref="REF-1"
            )
        with pytest.raises(website.WebsiteError):
            website.approve_release(
                connection, deploy["deploy_id"], approved_by="owner", approval_ref="  "
            )
        approved = website.approve_release(
            connection, deploy["deploy_id"], approved_by="owner", approval_ref="REF-1", at=NOW
        )
        assert approved["status"] == "built"
        assert approved["approval_ref"] == "REF-1"
        assert approved["approved_by"] == "owner"
    finally:
        connection.close()


def test_publish_release_without_publisher_and_with_fake_publisher(tmp_path: Path) -> None:
    connection = _conn()
    try:
        website.bootstrap_required_pages(connection, at=NOW)
        out = tmp_path / "stage"
        manifest = website.build_site(
            connection, out, base_url=BASE, environment="staging", at=NOW
        )
        deploy = website.record_build(
            connection, manifest, out, environment="staging", base_url=BASE, at=NOW
        )
        staged = website.publish_release(connection, deploy["deploy_id"], at=NOW)
        assert staged["published"] is False
        assert staged["verified"] is False
        assert staged["status"] == "built"
        assert "no deploy publisher configured" in staged["detail"]
        calls: list[tuple[str, str, str]] = []

        def publisher(build_dir: str, base_url: str, environment: str) -> dict:
            calls.append((build_dir, base_url, environment))
            return {"ok": True, "detail": "copied to the staging root"}

        verified = website.publish_release(
            connection, deploy["deploy_id"], publisher=publisher, at=NOW
        )
        assert verified["published"] is True
        assert verified["verified"] is True
        assert verified["status"] == "verified"
        assert len(calls) == 1
        assert Path(calls[0][0]) == out
        assert calls[0][1:] == (BASE, "staging")
        assert "site audit 13/13 checks passed" in verified["detail"]
        current = website.current_release(connection, "staging")
        assert current is not None and current["deploy_id"] == deploy["deploy_id"]
        with pytest.raises(website.WebsiteError):
            website.publish_release(
                connection, deploy["deploy_id"], publisher=publisher, at=NOW
            )
    finally:
        connection.close()


def test_publish_release_failed_publisher_and_failed_verifier(tmp_path: Path) -> None:
    connection = _conn()
    try:
        website.bootstrap_required_pages(connection, at=NOW)
        out = tmp_path / "stage"
        manifest = website.build_site(
            connection, out, base_url=BASE, environment="staging", at=NOW
        )
        first = website.record_build(
            connection, manifest, out, environment="staging", base_url=BASE, at=NOW
        )
        failed = website.publish_release(
            connection,
            first["deploy_id"],
            publisher=lambda build_dir, base_url, environment: {"ok": False, "detail": "disk full"},
            at=NOW,
        )
        assert failed["status"] == "failed"
        assert failed["published"] is False
        assert failed["verified"] is False
        assert "disk full" in failed["detail"]
        second = website.record_build(
            connection, manifest, out, environment="staging", base_url=BASE, at=LATER
        )
        verify_failed = website.publish_release(
            connection,
            second["deploy_id"],
            publisher=lambda build_dir, base_url, environment: {"ok": True, "detail": "sent"},
            verifier=lambda build_dir, base_url: {"ok": False, "detail": "smoke check failed"},
            at=LATER,
        )
        assert verify_failed["status"] == "failed"
        assert verify_failed["published"] is True
        assert verify_failed["verified"] is False
        assert "verification failed: smoke check failed" in verify_failed["detail"]
        with pytest.raises(website.WebsiteError):
            website.rollback_to(
                connection,
                second["deploy_id"],
                publisher=lambda build_dir, base_url, environment: {"ok": True, "detail": "x"},
            )
    finally:
        connection.close()


def test_production_publish_blocked_without_approval_then_verified_and_superseded(
    tmp_path: Path,
) -> None:
    connection = _conn()
    try:
        website.bootstrap_required_pages(connection, at=NOW)

        def publisher(build_dir: str, base_url: str, environment: str) -> dict:
            return {"ok": True, "detail": f"published to {environment}"}

        out1 = tmp_path / "prod-1"
        manifest1 = website.build_site(
            connection, out1, base_url=BASE, environment="production", at=NOW
        )
        deploy1 = website.record_build(
            connection, manifest1, out1, environment="production", base_url=BASE, at=NOW
        )
        with pytest.raises(website.PublishBlocked):
            website.publish_release(
                connection, deploy1["deploy_id"], publisher=publisher, at=NOW
            )
        assert website.list_deploys(connection, environment="production")[0]["status"] == "built"
        website.approve_release(
            connection, deploy1["deploy_id"], approved_by="owner", approval_ref="OWNER-1", at=NOW
        )
        first = website.publish_release(
            connection, deploy1["deploy_id"], publisher=publisher, at=NOW
        )
        assert first["verified"] is True
        assert website.current_release(connection, "production")["deploy_id"] == deploy1["deploy_id"]

        about = website.get_page_by_type(connection, "about", "about")
        assert about is not None
        website.edit_page(
            connection, about["page_id"], body_markdown="A changed about page.", at=LATER
        )
        website.submit_page(connection, about["page_id"], actor="editor", at=LATER)
        website.approve_page(connection, about["page_id"], actor="owner", at=LATER)
        website.publish_page(connection, about["page_id"], actor="owner", at=LATER)
        out2 = tmp_path / "prod-2"
        manifest2 = website.build_site(
            connection, out2, base_url=BASE, environment="production", at=LATER
        )
        deploy2 = website.record_build(
            connection, manifest2, out2, environment="production", base_url=BASE, at=LATER
        )
        assert deploy2["manifest_sha256"] != deploy1["manifest_sha256"]
        website.approve_release(
            connection, deploy2["deploy_id"], approved_by="owner", approval_ref="OWNER-2", at=LATER
        )
        second = website.publish_release(
            connection, deploy2["deploy_id"], publisher=publisher, at=LATER
        )
        assert second["verified"] is True
        rows = {row["deploy_id"]: row for row in website.list_deploys(connection)}
        assert rows[deploy1["deploy_id"]]["status"] == "rolled_back"
        assert rows[deploy2["deploy_id"]]["status"] == "verified"
        assert website.current_release(connection, "production")["deploy_id"] == deploy2["deploy_id"]

        with pytest.raises(website.PublishBlocked):
            website.rollback_to(connection, deploy1["deploy_id"], publisher=publisher, at=LATER)
        rolled = website.rollback_to(
            connection,
            deploy1["deploy_id"],
            publisher=publisher,
            approval_ref="OWNER-ROLLBACK-1",
            approved_by="owner",
            at=LATER,
        )
        assert rolled["restored_from"] == deploy1["deploy_id"]
        assert rolled["verified"] is True
        assert website.current_release(connection, "production")["deploy_id"] == rolled["deploy_id"]
    finally:
        connection.close()


def test_rollback_republishes_the_earlier_build(tmp_path: Path) -> None:
    connection = _conn()
    try:
        website.bootstrap_required_pages(connection, at=NOW)
        calls: list[str] = []

        def publisher(build_dir: str, base_url: str, environment: str) -> dict:
            calls.append(build_dir)
            return {"ok": True, "detail": "sent"}

        out1 = tmp_path / "one"
        manifest1 = website.build_site(connection, out1, base_url=BASE, environment="staging", at=NOW)
        deploy1 = website.record_build(
            connection, manifest1, out1, environment="staging", base_url=BASE, at=NOW
        )
        website.publish_release(connection, deploy1["deploy_id"], publisher=publisher, at=NOW)

        about = website.get_page_by_type(connection, "about", "about")
        assert about is not None
        website.edit_page(connection, about["page_id"], body_markdown="New about.", at=LATER)
        website.submit_page(connection, about["page_id"], actor="editor", at=LATER)
        website.approve_page(connection, about["page_id"], actor="owner", at=LATER)
        website.publish_page(connection, about["page_id"], actor="owner", at=LATER)
        out2 = tmp_path / "two"
        manifest2 = website.build_site(connection, out2, base_url=BASE, environment="staging", at=LATER)
        deploy2 = website.record_build(
            connection, manifest2, out2, environment="staging", base_url=BASE, at=LATER
        )
        website.publish_release(connection, deploy2["deploy_id"], publisher=publisher, at=LATER)

        rolled = website.rollback_to(connection, deploy1["deploy_id"], publisher=publisher, at=LATER)
        assert rolled["restored_from"] == deploy1["deploy_id"]
        assert rolled["status"] == "verified"
        assert calls[-1] == deploy1["build_dir"]
        assert website.current_release(connection, "staging")["deploy_id"] == rolled["deploy_id"]
        row = next(
            item
            for item in website.list_deploys(connection, environment="staging")
            if item["deploy_id"] == rolled["deploy_id"]
        )
        assert row["restored_from"] == deploy1["deploy_id"]
        assert row["manifest_sha256"] == deploy1["manifest_sha256"]
    finally:
        connection.close()
