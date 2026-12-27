"""R7 exit gate: deterministic, offline evaluation of the website, CMS, SEO, newsletter and DNS gate.

Runs the real modules against an in-memory SQLite database and temporary build directories:
the §12.2 public page set, the §12.3 CMS lifecycle with owner approval, revision history and
autosaves, the §12.5 SEO and accessibility audit for production and preview builds, the
FR-048 newsletter consent lifecycle (double opt-in, unsubscribe, deletion), the FR-049
staging deployment and rollback path, and the §12.6 DNS change gate that blocks any change
until an owner approval and a zone backup exist (FR-050). No model call and no network call
is made, and no publisher or DNS provider is contacted: publishers and verifiers are local
functions.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sqlite3
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable

from lexbrief import dns_gate, newsletter, website
from lexbrief.seo.structured import jsonld_from_script
from lexbrief.storage.schema import initialize_schema

DEFAULT_NOW = "2026-12-18T02:30:00+00:00"
FROM_NOW = "2026-12-18T03:00:00+00:00"

BASE_URL = "https://mohithsbrief.example"
STAGING_URL = "https://staging.mohithsbrief.example"
PREVIEW_URL = "https://preview.mohithsbrief.example"
ZONE = "mohithsbrief.example"

ARTICLE_SLUG = "motor-compensation-ruling"
BODY_V1 = (
    "## Holding\n\n"
    "The Supreme Court held that compensation must reflect the victim's income.\n\n"
    "- Tribunals must record the basis for the award.\n"
)
BODY_V2 = BODY_V1 + "\nThe case number is Civil Appeal 1234 of 2026.\n"
CORRECTION = "Corrected the case number in paragraph two."

AUDIT_CHECKS = {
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

THRESHOLDS: dict[str, float] = {
    "public_page_set_accuracy": 1.0,
    "cms_lifecycle_accuracy": 1.0,
    "revision_history_accuracy": 1.0,
    "seo_audit_accuracy": 1.0,
    "newsletter_lifecycle_accuracy": 1.0,
    "deploy_rollback_accuracy": 1.0,
    "dns_gate_accuracy": 1.0,
}

_CATEGORY_METRIC: dict[str, str] = {
    "pages": "public_page_set_accuracy",
    "cms": "cms_lifecycle_accuracy",
    "revisions": "revision_history_accuracy",
    "seo": "seo_audit_accuracy",
    "newsletter": "newsletter_lifecycle_accuracy",
    "deploy": "deploy_rollback_accuracy",
    "dns": "dns_gate_accuracy",
}


class _Checks:
    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []
        self.scenario = ""
        self.scenario_order: list[str] = []
        self.scenario_failures: dict[str, list[str]] = {}

    def start(self, scenario_id: str) -> None:
        self.scenario = scenario_id
        if scenario_id not in self.scenario_order:
            self.scenario_order.append(scenario_id)
            self.scenario_failures[scenario_id] = []

    def check(self, category: str, name: str, condition: Any, detail: str = "") -> bool:
        passed = bool(condition)
        full = f"{self.scenario}.{name}"
        self.entries.append(
            {
                "check": full,
                "scenario": self.scenario,
                "category": category,
                "passed": passed,
                "detail": str(detail)[:500],
            }
        )
        if not passed:
            self.scenario_failures.setdefault(self.scenario, []).append(full)
        return passed


def _new_connection() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    initialize_schema(connection)
    return connection


def _raises(fn: Callable[[], Any], exc: type[BaseException]) -> bool:
    try:
        fn()
    except exc:
        return True
    except Exception:  # noqa: BLE001 - an unexpected exception type is not a clean refusal
        return False
    return False


def _check_names(audit: dict[str, Any]) -> set[str]:
    return {str(check["name"]) for check in audit["checks"]}


def _failed_names(audit: dict[str, Any]) -> set[str]:
    return {str(check["name"]) for check in audit["checks"] if not check["passed"]}


def _run(connection: sqlite3.Connection, write_evidence: str | Path | None) -> dict[str, Any]:
    checks = _Checks()
    tmp_root = Path(tempfile.mkdtemp(prefix="lexbrief-r7-eval-"))
    try:
        # ------------------------------------------------------------------
        # 1. §12.2 public page set, production build, sitemap and robots
        # ------------------------------------------------------------------
        checks.start("pages")
        created = website.bootstrap_required_pages(connection, at=DEFAULT_NOW)
        expected_paths = {
            website.canonical_path(spec["page_type"], spec["slug"])
            for spec in website.REQUIRED_PAGES
        }
        checks.check(
            "pages",
            "required_page_set_is_created_and_published",
            len(website.REQUIRED_PAGES) == 12
            and len(created) == 12
            and all(item["status"] == "published" for item in created)
            and {item["path"] for item in created} == expected_paths
            and {"/", "/about/", "/articles/", "/legal-briefings/", "/business-technology/",
                 "/research/", "/projects/", "/newsletter/", "/contact/", "/privacy/",
                 "/policies/editorial-policy/", "/policies/corrections-policy/"}
            <= expected_paths,
            f"published={len(created)} paths={len(expected_paths)}",
        )

        prod_dir = tmp_root / "prod"
        manifest = website.build_site(
            connection, prod_dir, base_url=BASE_URL, environment="production", at=DEFAULT_NOW
        )
        generated = {path.name for path in prod_dir.iterdir() if path.is_file()}
        checks.check(
            "pages",
            "production_build_emits_every_page_and_generated_file",
            manifest["schema"] == "lexbrief-site-manifest-v1"
            and manifest["environment"] == "production"
            and manifest["pages"] == 12
            and len(manifest["routes"]) == 12
            and {route["path"] for route in manifest["routes"]} == expected_paths
            and all((prod_dir / route["file"]).is_file() for route in manifest["routes"])
            and {"404.html", "sitemap.xml", "robots.txt", "feed.xml", "_redirects",
                 "manifest.json"} <= generated
            and manifest["file_count"] == len(manifest["files"])
            and len(manifest["manifest_sha256"]) == 64
            and all(item["path"] != "manifest.json" for item in manifest["files"]),
            f"pages={manifest['pages']} files={manifest['file_count']}",
        )

        audit = website.site_audit(connection, prod_dir, base_url=BASE_URL)
        passed_checks = sum(1 for check in audit["checks"] if check["passed"])
        checks.check(
            "pages",
            "production_site_audit_passes_every_check",
            audit["passed"] is True
            and _check_names(audit) == AUDIT_CHECKS
            and passed_checks == len(audit["checks"]) == 13
            and audit["findings"] == []
            and audit["counts"]["routes"] == 12
            and audit["counts"]["broken_links"] == 0,
            f"passed={passed_checks}/{len(audit['checks'])} findings={audit['findings'][:3]}",
        )

        sitemap_text = (prod_dir / "sitemap.xml").read_text(encoding="utf-8")
        locs = re.findall(r"<loc>(.*?)</loc>", sitemap_text, re.S)
        checks.check(
            "pages",
            "sitemap_lists_every_route_once_as_an_absolute_url",
            sorted(locs) == sorted(BASE_URL + path for path in expected_paths)
            and len(locs) == len(set(locs)) == 12,
            f"urls={len(locs)}",
        )

        robots_text = (prod_dir / "robots.txt").read_text(encoding="utf-8")
        not_found_html = (prod_dir / "404.html").read_text(encoding="utf-8")
        checks.check(
            "pages",
            "production_robots_allows_crawling_and_names_the_sitemap",
            "User-agent: *" in robots_text
            and "Allow: /" in robots_text
            and "Disallow: /" not in robots_text
            and f"Sitemap: {BASE_URL}/sitemap.xml" in robots_text
            and 'name="robots" content="noindex"' in not_found_html,
            f"robots={robots_text.strip().replace(chr(10), ' | ')[:120]}",
        )

        # ------------------------------------------------------------------
        # 2. §12.3 CMS workflow with owner approval gates
        # ------------------------------------------------------------------
        checks.start("cms")
        sources = [
            {
                "title": "Supreme Court of India",
                "url": "https://www.sci.gov.in/judgment-motor-compensation",
            }
        ]
        article = website.create_page(
            connection,
            page_type="article",
            slug=ARTICLE_SLUG,
            title="Supreme Court explains motor accident compensation",
            body_markdown=BODY_V1,
            summary="The court tied compensation to the victim's income.",
            meta_description="How the Supreme Court calculates motor accident compensation.",
            sources=sources,
            tags=["motor-accidents"],
            categories=["legal"],
            author="Mohith",
            editor="Desk",
            change_note="First draft",
            at=DEFAULT_NOW,
        )
        article_pid = str(article["page_id"])
        checks.check(
            "cms",
            "article_draft_created_with_revision_and_sources",
            article["status"] == "draft"
            and article["current_revision"] == 1
            and article["revision"]["revision_number"] == 1
            and article["revision"]["sources"] == sources
            and article["revision"]["tags"] == ["motor-accidents"]
            and article["revision"]["categories"] == ["legal"]
            and article["revision"]["author"] == "Mohith"
            and article["revision"]["editor"] == "Desk"
            and article["path"] == f"/articles/{ARTICLE_SLUG}/",
            f"status={article['status']} path={article['path']}",
        )
        checks.check(
            "cms",
            "duplicate_identity_and_unsafe_slug_are_refused",
            _raises(
                lambda: website.create_page(
                    connection, page_type="article", slug=ARTICLE_SLUG, title="Duplicate"
                ),
                website.WebsiteError,
            )
            and _raises(
                lambda: website.create_page(
                    connection, page_type="article", slug="Bad Slug", title="Bad"
                ),
                website.WebsiteError,
            ),
            "duplicate and unsafe slug refused",
        )

        submitted = website.submit_page(
            connection, article_pid, actor="editor", at=DEFAULT_NOW
        )
        premature_publish = _raises(
            lambda: website.publish_page(connection, article_pid, actor="owner", at=DEFAULT_NOW),
            website.WebsiteError,
        )
        non_owner_approve = _raises(
            lambda: website.approve_page(
                connection, article_pid, actor="editor", at=DEFAULT_NOW
            ),
            website.WebsiteError,
        )
        checks.check(
            "cms",
            "editor_submits_and_premature_or_non_owner_approval_is_refused",
            submitted["status"] == "in_review"
            and premature_publish
            and non_owner_approve
            and website.get_page(connection, article_pid)["status"] == "in_review",
            f"status={submitted['status']} premature={premature_publish} non_owner={non_owner_approve}",
        )

        approved = website.approve_page(connection, article_pid, actor="owner", at=DEFAULT_NOW)
        published = website.publish_page(connection, article_pid, actor="owner", at=DEFAULT_NOW)
        checks.check(
            "cms",
            "owner_approval_then_publication_records_revisions_and_dates",
            approved["status"] == "approved"
            and approved["approved_revision"] == 1
            and published["status"] == "published"
            and published["published_revision"] == 1
            and published["published_at"] == DEFAULT_NOW
            and published["first_published_at"] == DEFAULT_NOW,
            f"approved_rev={approved['approved_revision']} published_rev={published['published_revision']}",
        )

        edited = website.edit_page(
            connection,
            article_pid,
            body_markdown=BODY_V2,
            correction_note=CORRECTION,
            change_note="Add case number and correction",
            editor="Desk",
            at=FROM_NOW,
        )
        live_after_edit = {page["page_id"]: page for page in website.live_pages(connection)}
        publish_unapproved = _raises(
            lambda: website.publish_page(connection, article_pid, actor="owner", at=FROM_NOW),
            website.WebsiteError,
        )
        checks.check(
            "cms",
            "editing_a_published_page_drafts_revision_two_while_revision_one_stays_live",
            edited["status"] == "draft"
            and edited["current_revision"] == 2
            and edited["approved_revision"] == 0
            and edited["published_revision"] == 1
            and publish_unapproved
            and live_after_edit[article_pid]["revision"]["revision_number"] == 1
            and "Civil Appeal 1234 of 2026" not in live_after_edit[article_pid]["revision"]["body_markdown"],
            f"status={edited['status']} live_rev={live_after_edit[article_pid]['revision']['revision_number']}",
        )

        website.submit_page(connection, article_pid, actor="editor", at=FROM_NOW)
        website.approve_page(connection, article_pid, actor="owner", at=FROM_NOW)
        republished = website.publish_page(connection, article_pid, actor="owner", at=FROM_NOW)
        live_after_republish = {
            page["page_id"]: page for page in website.live_pages(connection)
        }
        checks.check(
            "cms",
            "second_revision_republished_after_reapproval_keeps_first_published_date",
            republished["status"] == "published"
            and republished["published_revision"] == 2
            and republished["current_revision"] == 2
            and republished["first_published_at"] == DEFAULT_NOW
            and republished["published_at"] == FROM_NOW
            and live_after_republish[article_pid]["revision"]["revision_number"] == 2
            and "Civil Appeal 1234 of 2026"
            in live_after_republish[article_pid]["revision"]["body_markdown"],
            f"published_rev={republished['published_revision']} first={republished['first_published_at']}",
        )

        unpublished = website.unpublish_page(
            connection, article_pid, actor="owner", reason="withdrawn for a correction", at=FROM_NOW
        )
        off_site = article_pid not in {page["page_id"] for page in website.live_pages(connection)}
        restored_publish = website.publish_page(
            connection, article_pid, actor="owner", at=FROM_NOW
        )
        checks.check(
            "cms",
            "unpublish_takes_the_page_off_the_site_and_republish_restores_it",
            unpublished["status"] == "unpublished"
            and unpublished["published_revision"] == 0
            and off_site
            and restored_publish["status"] == "published"
            and restored_publish["published_revision"] == 2
            and restored_publish["first_published_at"] == DEFAULT_NOW,
            f"unpublished={unpublished['status']} off_site={off_site}",
        )

        no_confirm = _raises(
            lambda: website.archive_page(connection, article_pid, actor="owner", at=FROM_NOW),
            website.WebsiteError,
        )
        non_owner_archive = _raises(
            lambda: website.archive_page(
                connection, article_pid, actor="editor", confirm=True, at=FROM_NOW
            ),
            website.WebsiteError,
        )
        archived = website.archive_page(
            connection, article_pid, actor="owner", confirm=True, reason="superseded", at=FROM_NOW
        )
        edit_archived = _raises(
            lambda: website.edit_page(connection, article_pid, summary="x", at=FROM_NOW),
            website.WebsiteError,
        )
        restored = website.restore_page(connection, article_pid, actor="owner", at=FROM_NOW)
        checks.check(
            "cms",
            "archive_requires_owner_and_confirmation_and_restore_returns_a_draft",
            no_confirm
            and non_owner_archive
            and archived["status"] == "archived"
            and archived["archived_at"] == FROM_NOW
            and archived["published_revision"] == 0
            and edit_archived
            and restored["status"] == "draft"
            and restored["approved_revision"] == 0
            and restored["published_revision"] == 0
            and restored["archived_at"] == "",
            f"no_confirm={no_confirm} non_owner={non_owner_archive} restored={restored['status']}",
        )
        # Republish the restored article so later builds include it with its correction note.
        website.submit_page(connection, article_pid, actor="editor", at=FROM_NOW)
        website.approve_page(connection, article_pid, actor="owner", at=FROM_NOW)
        website.publish_page(connection, article_pid, actor="owner", at=FROM_NOW)

        media_page = website.create_page(
            connection,
            page_type="article",
            slug="courthouse-sketch",
            title="Courthouse sketch from the hearing",
            body_markdown="A sketch from the hearing.",
            summary="A sketch from the hearing.",
            meta_description="A courtroom artist's sketch from the compensation hearing.",
            featured_media_id="med_sketch_1",
            featured_media_alt="",
            at=DEFAULT_NOW,
        )
        website.submit_page(connection, media_page["page_id"], actor="editor", at=DEFAULT_NOW)
        alt_refused = _raises(
            lambda: website.approve_page(
                connection, media_page["page_id"], actor="owner", at=DEFAULT_NOW
            ),
            website.WebsiteError,
        )
        website.edit_page(
            connection,
            media_page["page_id"],
            featured_media_alt="A courtroom artist's sketch of the bench",
            change_note="Add alt text",
            at=FROM_NOW,
        )
        website.submit_page(connection, media_page["page_id"], actor="editor", at=FROM_NOW)
        media_approved = website.approve_page(
            connection, media_page["page_id"], actor="owner", at=FROM_NOW
        )
        checks.check(
            "cms",
            "featured_media_requires_alt_text_before_approval",
            alt_refused
            and media_approved["status"] == "approved"
            and media_approved["revision"]["featured_media_alt"]
            == "A courtroom artist's sketch of the bench",
            f"refused={alt_refused} status={media_approved['status']}",
        )

        home_misplaced = _raises(
            lambda: website.create_page(
                connection, page_type="home", slug="start", title="Home alt"
            ),
            website.WebsiteError,
        )
        checks.check(
            "cms",
            "canonical_paths_follow_the_page_type",
            website.canonical_path("home", "home") == "/"
            and website.canonical_path("about", "about") == "/about/"
            and website.canonical_path("policy", "editorial-policy") == "/policies/editorial-policy/"
            and website.canonical_path("article", ARTICLE_SLUG) == f"/articles/{ARTICLE_SLUG}/"
            and website.canonical_path("tag", "motor-accidents") == "/tags/motor-accidents/"
            and home_misplaced,
            f"home_slug_refused={home_misplaced}",
        )

        # ------------------------------------------------------------------
        # 3. Revision history, autosaves and the audit trail
        # ------------------------------------------------------------------
        checks.start("revisions")
        notes = website.create_page(
            connection,
            page_type="article",
            slug="evidence-notes",
            title="Evidence notes",
            body_markdown="Version one body.",
            summary="Working notes on evidence.",
            meta_description="Working notes on how evidence is graded.",
            tags=["evidence"],
            at=DEFAULT_NOW,
        )
        notes_pid = str(notes["page_id"])
        website.edit_page(
            connection, notes_pid, body_markdown="Version two body.",
            change_note="Second pass", editor="Desk", at=DEFAULT_NOW,
        )
        website.edit_page(
            connection, notes_pid, body_markdown="Version three body.",
            change_note="Third pass", editor="Senior Editor", at=DEFAULT_NOW,
        )
        autosaved = website.autosave_draft(
            connection, notes_pid, body_markdown="Autosaved working text.",
            actor="editor", at=DEFAULT_NOW,
        )
        revisions = website.page_revisions(connection, notes_pid)
        numbers = [rev["revision_number"] for rev in revisions]
        flags = [rev["autosaved"] for rev in revisions]
        checks.check(
            "revisions",
            "revision_numbers_are_monotonic_and_autosaves_are_flagged",
            numbers == [1, 2, 3, 4]
            and flags == [0, 0, 0, 1]
            and autosaved["current_revision"] == 4
            and autosaved["status"] == "draft",
            f"numbers={numbers} flags={flags}",
        )
        first = website.get_revision(connection, notes_pid, 1) or {}
        second = website.get_revision(connection, notes_pid, 2) or {}
        third = website.get_revision(connection, notes_pid, 3) or {}
        fourth = website.get_revision(connection, notes_pid, 4) or {}
        checks.check(
            "revisions",
            "earlier_revisions_are_kept_unchanged_with_editor_and_change_note",
            first.get("body_markdown") == "Version one body."
            and second.get("body_markdown") == "Version two body."
            and third.get("body_markdown") == "Version three body."
            and third.get("editor") == "Senior Editor"
            and third.get("change_note") == "Third pass"
            and fourth.get("body_markdown") == "Autosaved working text."
            and fourth.get("autosaved") == 1
            and fourth.get("change_note") == "Autosave",
            f"rev1={str(first.get('body_markdown'))[:24]!r} rev3_editor={third.get('editor')!r}",
        )

        website.submit_page(connection, notes_pid, actor="editor", at=DEFAULT_NOW)
        website.approve_page(connection, notes_pid, actor="owner", at=DEFAULT_NOW)
        notes_published = website.publish_page(connection, notes_pid, actor="owner", at=DEFAULT_NOW)
        website.edit_page(
            connection, notes_pid, body_markdown="Version five body.",
            change_note="Post-publish edit", editor="Desk", at=FROM_NOW,
        )
        live_notes = {page["page_id"]: page for page in website.live_pages(connection)}
        checks.check(
            "revisions",
            "published_revision_keeps_serving_while_an_edit_is_drafted",
            notes_published["published_revision"] == 4
            and len(website.page_revisions(connection, notes_pid)) == 5
            and live_notes[notes_pid]["revision"]["revision_number"] == 4
            and live_notes[notes_pid]["revision"]["body_markdown"]
            == "Autosaved working text."
            and website.get_page(connection, notes_pid)["status"] == "draft"
            and website.get_page(connection, notes_pid)["published_revision"] == 4,
            f"live_rev={live_notes[notes_pid]['revision']['revision_number']} total_revs=5",
        )
        trail = connection.execute(
            "SELECT action, actor FROM audit_logs WHERE entity_type = 'site_page'"
            " AND entity_id = ? ORDER BY seq ASC",
            (notes_pid,),
        ).fetchall()
        actions = [str(row["action"]) for row in trail]
        actors = {str(row["actor"]) for row in trail}
        checks.check(
            "revisions",
            "workflow_actions_are_written_to_the_audit_log",
            actions[:12]
            == [
                "site.page.created",
                "site.page.edited",
                "site.page.edited",
                "site.page.autosaved",
                "site.page.submitted",
                "site.page.approved",
                "site.page.published",
                "site.page.edited",
            ]
            and {"owner", "editor"} <= actors,
            f"actions={actions[:8]}",
        )

        # ------------------------------------------------------------------
        # 4. §12.5 SEO, structured data, preview noindex, audit detection, redirects
        # ------------------------------------------------------------------
        checks.start("seo")
        redirect = website.add_redirect(
            connection, "/old-about/", "/about/", status_code=301,
            reason="About page moved", at=DEFAULT_NOW,
        )
        extra_redirect = website.add_redirect(
            connection, "/old-contact/", "/contact/", status_code=302,
            reason="Temporary contact URL", at=DEFAULT_NOW,
        )
        website.deactivate_redirect(
            connection, extra_redirect["redirect_id"], actor="owner", at=DEFAULT_NOW
        )
        checks.check(
            "seo",
            "redirects_are_added_resolved_and_unsafe_sources_refused",
            redirect["active"] == 1
            and redirect["from_path"] == "/old-about/"
            and redirect["to_path"] == "/about/"
            and redirect["status_code"] == 301
            and website.resolve_redirect(connection, "/old-about/") == "/about/"
            and website.resolve_redirect(connection, "/missing-page/") is None
            and _raises(
                lambda: website.add_redirect(connection, "/about/", "/"),
                website.WebsiteError,
            )
            and _raises(
                lambda: website.add_redirect(connection, "/loop/", "/loop/"),
                website.WebsiteError,
            )
            and _raises(
                lambda: website.add_redirect(connection, "/chain/", "/old-about/"),
                website.WebsiteError,
            )
            and _raises(
                lambda: website.add_redirect(connection, "/old-about/", "/contact/"),
                website.WebsiteError,
            ),
            f"active={len(website.list_redirects(connection, active_only=True))}",
        )
        checks.check(
            "seo",
            "deactivated_redirects_stop_resolving_but_stay_in_the_record",
            website.resolve_redirect(connection, "/old-contact/") is None
            and extra_redirect["redirect_id"]
            not in {
                item["redirect_id"]
                for item in website.list_redirects(connection, active_only=True)
            }
            and extra_redirect["redirect_id"]
            in {item["redirect_id"] for item in website.list_redirects(connection, active_only=False)},
            "deactivated redirect kept inactive",
        )

        def _publish_landing(page_type: str, slug: str, title: str) -> dict[str, Any]:
            page = website.create_page(
                connection,
                page_type=page_type,
                slug=slug,
                title=title,
                body_markdown=f"Every article filed under {title}.",
                summary=title,
                meta_description=f"{title} on Mohith's Brief.",
                at=FROM_NOW,
            )
            website.submit_page(connection, page["page_id"], actor="editor", at=FROM_NOW)
            website.approve_page(connection, page["page_id"], actor="owner", at=FROM_NOW)
            return website.publish_page(connection, page["page_id"], actor="owner", at=FROM_NOW)

        tag_page = _publish_landing("tag", "motor-accidents", "Motor accidents")
        evidence_page = _publish_landing("tag", "evidence", "Evidence")
        category_page = _publish_landing("category", "legal", "Legal")
        checks.check(
            "seo",
            "tag_and_category_landing_pages_list_their_articles",
            tag_page["status"] == "published"
            and evidence_page["status"] == "published"
            and category_page["status"] == "published"
            and tag_page["path"] == "/tags/motor-accidents/"
            and category_page["path"] == "/categories/legal/",
            f"tag={tag_page['path']} category={category_page['path']}",
        )

        final_dir = tmp_root / "prod-final"
        final_manifest = website.build_site(
            connection, final_dir, base_url=BASE_URL, environment="production", at=FROM_NOW
        )
        final_audit = website.site_audit(connection, final_dir, base_url=BASE_URL)
        live_count = len(website.live_pages(connection))
        checks.check(
            "seo",
            "production_build_with_article_and_redirect_audits_clean",
            final_audit["passed"] is True
            and _check_names(final_audit) == AUDIT_CHECKS
            and all(check["passed"] for check in final_audit["checks"])
            and final_audit["counts"]["redirects"] == 1
            and final_audit["counts"]["broken_links"] == 0
            and final_audit["counts"]["routes"] == live_count
            and final_manifest["articles"] >= 2,
            f"passed={final_audit['passed']} routes={final_audit['counts']['routes']} "
            f"redirects={final_audit['counts']['redirects']} articles={final_manifest['articles']}",
        )

        article_html = (
            final_dir / "articles" / ARTICLE_SLUG / "index.html"
        ).read_text(encoding="utf-8")
        block = jsonld_from_script(article_html) or {}
        checks.check(
            "seo",
            "article_page_carries_sources_author_dates_correction_and_article_jsonld",
            f'<link rel="canonical" href="{BASE_URL}/articles/{ARTICLE_SLUG}/">' in article_html
            and '<meta property="og:type" content="article">' in article_html
            and block.get("@type") == "NewsArticle"
            and block.get("headline") == "Supreme Court explains motor accident compensation"
            and block.get("datePublished") == DEFAULT_NOW
            and block.get("dateModified") == FROM_NOW
            and block.get("correction") == CORRECTION
            and block.get("author", {}).get("name") == "Mohith"
            and block.get("mainEntityOfPage") == f"{BASE_URL}/articles/{ARTICLE_SLUG}/"
            and "</script>" in article_html
            and 'rel="author"' in article_html
            and 'Published <time datetime="' in article_html
            and 'Updated <time datetime="' in article_html
            and f'<aside role="note" class="correction"><strong>Correction:</strong> {CORRECTION}</aside>'
            in article_html
            and '<section aria-label="Sources"><h2>Sources</h2><ol>' in article_html
            and "https://www.sci.gov.in/judgment-motor-compensation" in article_html
            and 'href="/tags/motor-accidents/"' in article_html
            and "<h2>Holding</h2>" in article_html
            and "<li>Tribunals must record the basis for the award.</li>" in article_html,
            f"jsonld_type={block.get('@type')} correction={bool(block.get('correction'))}",
        )

        feed_root = ET.fromstring((final_dir / "feed.xml").read_text(encoding="utf-8").encode("utf-8"))
        feed_items = feed_root.findall("./channel/item")
        feed_links = [str(item.findtext("link") or "") for item in feed_items]
        checks.check(
            "seo",
            "feed_lists_published_articles_with_absolute_links",
            feed_root.tag == "rss"
            and len(feed_items) == final_manifest["articles"] >= 2
            and f"{BASE_URL}/articles/{ARTICLE_SLUG}/" in feed_links
            and f"{BASE_URL}/articles/evidence-notes/" in feed_links
            and all(link.startswith(BASE_URL + "/") for link in feed_links),
            f"items={len(feed_items)} links={feed_links}",
        )

        preview_dir = tmp_root / "preview"
        website.build_site(
            connection, preview_dir, base_url=PREVIEW_URL, environment="preview", at=FROM_NOW
        )
        preview_audit = website.site_audit(connection, preview_dir, base_url=PREVIEW_URL)
        preview_html = sorted(preview_dir.rglob("*.html"))
        preview_robots = (preview_dir / "robots.txt").read_text(encoding="utf-8")
        checks.check(
            "seo",
            "preview_build_is_noindex_and_disallowed_from_crawling",
            preview_audit["passed"] is True
            and len(preview_html) == live_count + 1
            and all(
                '<meta name="robots" content="noindex">' in path.read_text(encoding="utf-8")
                for path in preview_html
            )
            and "Disallow: /" in preview_robots
            and "Allow: /" not in preview_robots
            and (preview_dir / "sitemap.xml").is_file()
            and preview_audit["environment"] == "preview",
            f"pages={len(preview_html)} passed={preview_audit['passed']}",
        )

        tampered_dir = tmp_root / "tampered"
        shutil.copytree(final_dir, tampered_dir)
        about_file = tampered_dir / "about" / "index.html"
        about_text = about_file.read_text(encoding="utf-8")
        tampered_about = re.sub(
            r'<meta name="description" content="[^"]*">', "", about_text, count=1
        ).replace("</main>", '<p><a href="/does-not-exist/">Read more</a></p></main>', 1)
        about_file.write_text(tampered_about, encoding="utf-8")
        (tampered_dir / "sitemap.xml").write_text("<urlset></urlset>", encoding="utf-8")
        tampered = website.site_audit(connection, tampered_dir, base_url=BASE_URL)
        broken = website.broken_links(tampered_dir)
        checks.check(
            "seo",
            "site_audit_detects_missing_meta_broken_links_and_sitemap_gaps",
            tampered["passed"] is False
            and {"meta_descriptions", "internal_links", "sitemap"} <= _failed_names(tampered)
            and {"about/index.html", "/does-not-exist/"}
            == {broken[0]["page"], broken[0]["href"]}
            and len(broken) == 1
            and tampered["counts"]["broken_links"] == 1,
            f"failed={sorted(_failed_names(tampered))} broken={broken}",
        )

        related = website.create_page(
            connection,
            page_type="article",
            slug="supreme-court-motor-accidents-explained",
            title="Supreme Court motor accident compensation: what changed",
            body_markdown="What changed after the motor accident compensation ruling.",
            summary="What changed for motor accident compensation.",
            meta_description="What changed for Supreme Court motor accident compensation.",
            tags=["motor-accidents"],
            at=FROM_NOW,
        )
        website.submit_page(connection, related["page_id"], actor="editor", at=FROM_NOW)
        website.approve_page(connection, related["page_id"], actor="owner", at=FROM_NOW)
        website.publish_page(connection, related["page_id"], actor="owner", at=FROM_NOW)
        suggestions = website.link_suggestions(connection, article_pid, limit=5)
        suggestion_paths = [item["path"] for item in suggestions]
        checks.check(
            "seo",
            "internal_link_suggestions_rank_live_pages_by_word_overlap",
            len(suggestions) >= 1
            and f"/articles/supreme-court-motor-accidents-explained/" in suggestion_paths
            and f"/articles/{ARTICLE_SLUG}/" not in suggestion_paths
            and all(set(item) == {"path", "title", "score"} for item in suggestions)
            and all(int(item["score"]) > 0 for item in suggestions)
            and suggestions == sorted(suggestions, key=lambda item: (-item["score"], item["path"])),
            f"suggestions={[(item['path'], item['score']) for item in suggestions]}",
        )

        # ------------------------------------------------------------------
        # 5. FR-048 newsletter consent lifecycle
        # ------------------------------------------------------------------
        checks.start("newsletter")
        sub = newsletter.subscribe(
            connection, "Reader@Example.com", consent_source="website-form",
            consent_text_version="consent-v1", at=DEFAULT_NOW,
        )
        sub_row = connection.execute(
            "SELECT * FROM newsletter_subscribers WHERE subscriber_id = ?",
            (sub["subscriber_id"],),
        ).fetchone()
        checks.check(
            "newsletter",
            "subscription_starts_pending_and_stores_only_a_token_hash",
            sub["status"] == "pending"
            and sub["created"] is True
            and sub["confirmation_required"] is True
            and len(sub["confirmation_token"]) >= 20
            and sub["confirmation_delivered"] is False
            and sub_row["email_norm"] == "reader@example.com"
            and sub_row["status"] == "pending"
            and sub_row["consent_source"] == "website-form"
            and sub_row["consent_text_version"] == "consent-v1"
            and len(sub_row["token_hash"]) == 64
            and sub_row["token_hash"]
            == hashlib.sha256(sub["confirmation_token"].encode("utf-8")).hexdigest()
            and sub["confirmation_token"] not in tuple(sub_row)
            and newsletter.is_opted_in(connection, "reader@example.com") is False,
            f"status={sub['status']} token_len={len(sub['confirmation_token'])}",
        )

        newsletter.mark_confirmation_sent(connection, sub["subscriber_id"], at=DEFAULT_NOW)
        confirmed = newsletter.confirm_subscription(
            connection, sub["confirmation_token"], at=FROM_NOW
        )
        sub_row = connection.execute(
            "SELECT * FROM newsletter_subscribers WHERE subscriber_id = ?",
            (sub["subscriber_id"],),
        ).fetchone()
        events = [event["event"] for event in newsletter.subscriber_events(connection, sub["subscriber_id"])]
        checks.check(
            "newsletter",
            "double_opt_in_confirms_and_issues_a_separate_unsubscribe_token",
            confirmed["status"] == "confirmed"
            and bool(confirmed["unsubscribe_token"])
            and confirmed["unsubscribe_token"] != sub["confirmation_token"]
            and confirmed["confirmed_at"] == FROM_NOW
            and sub_row["status"] == "confirmed"
            and sub_row["token_hash"]
            == hashlib.sha256(confirmed["unsubscribe_token"].encode("utf-8")).hexdigest()
            and events == ["consent", "opt_in_sent", "confirmed"]
            and newsletter.is_opted_in(connection, "reader@example.com") is True
            and "token_hash" not in (newsletter.subscriber_status(connection, "reader@example.com") or {}),
            f"events={events} opted_in={newsletter.is_opted_in(connection, 'reader@example.com')}",
        )

        count_before = len(newsletter.list_subscribers(connection))
        wrong_token = _raises(
            lambda: newsletter.confirm_subscription(connection, "not-a-real-token", at=FROM_NOW),
            newsletter.NewsletterError,
        )
        reused_token = _raises(
            lambda: newsletter.confirm_subscription(
                connection, sub["confirmation_token"], at=FROM_NOW
            ),
            newsletter.NewsletterError,
        )
        repeat_sub = newsletter.subscribe(
            connection, "reader@example.com", consent_source="website-form",
            consent_text_version="consent-v1", at=FROM_NOW,
        )
        checks.check(
            "newsletter",
            "wrong_used_and_repeat_confirmation_are_refused_without_duplication",
            wrong_token
            and reused_token
            and repeat_sub["status"] == "confirmed"
            and repeat_sub["created"] is False
            and repeat_sub["confirmation_required"] is False
            and repeat_sub["confirmation_token"] == ""
            and len(newsletter.list_subscribers(connection)) == count_before,
            f"wrong={wrong_token} reused={reused_token} repeat_created={repeat_sub['created']}",
        )

        now3 = "2026-12-18T04:00:00+00:00"
        unsub = newsletter.unsubscribe_by_token(
            connection, confirmed["unsubscribe_token"], at=now3
        )
        events = [event["event"] for event in newsletter.subscriber_events(connection, sub["subscriber_id"])]
        again_by_email = newsletter.unsubscribe_by_email(
            connection, "reader@example.com", at=now3
        )
        token_after_unsub = _raises(
            lambda: newsletter.unsubscribe_by_token(
                connection, confirmed["unsubscribe_token"], at=now3
            ),
            newsletter.NewsletterError,
        )
        checks.check(
            "newsletter",
            "unsubscribe_by_token_stops_delivery_and_is_idempotent_by_email",
            unsub["status"] == "unsubscribed"
            and unsub["changed"] is True
            and events == ["consent", "opt_in_sent", "confirmed", "unsubscribed"]
            and newsletter.is_opted_in(connection, "reader@example.com") is False
            and again_by_email["status"] == "unsubscribed"
            and again_by_email["changed"] is False
            and token_after_unsub,
            f"events={events} changed={unsub['changed']}",
        )

        sub2 = newsletter.subscribe(
            connection, "delete@example.com", consent_source="import",
            consent_text_version="consent-v1", at=DEFAULT_NOW,
        )
        newsletter.confirm_subscription(connection, sub2["confirmation_token"], at=FROM_NOW)
        deleted = newsletter.delete_subscriber(
            connection, sub2["subscriber_id"], actor="owner", at=now3
        )
        deleted_row = connection.execute(
            "SELECT * FROM newsletter_subscribers WHERE subscriber_id = ?",
            (sub2["subscriber_id"],),
        ).fetchone()
        deleted_events = newsletter.subscriber_events(connection, sub2["subscriber_id"])
        checks.check(
            "newsletter",
            "deleting_a_subscriber_keeps_a_tombstone_and_scrubs_the_email",
            deleted["status"] == "deleted"
            and deleted["email_removed"] is True
            and deleted_row["status"] == "deleted"
            and deleted_row["email"] == ""
            and deleted_row["email_norm"] is None
            and deleted_row["token_hash"] == ""
            and deleted_row["consent_source"] == ""
            and bool(deleted_row["deleted_at"])
            and newsletter.subscriber_status(connection, "delete@example.com") is None
            and [event["event"] for event in deleted_events]
            == ["consent", "confirmed", "deleted"]
            and deleted_events[-1]["detail"].get("previous_status") == "confirmed"
            and newsletter.list_subscribers(connection, status="confirmed") == [],
            f"events={[e['event'] for e in deleted_events]} email_norm={deleted_row['email_norm']!r}",
        )

        counts = newsletter.newsletter_counts(connection)
        total_rows = connection.execute(
            "SELECT COUNT(*) FROM newsletter_subscribers"
        ).fetchone()[0]
        audit_actions = {
            str(row[0])
            for row in connection.execute(
                "SELECT DISTINCT action FROM audit_logs"
                " WHERE entity_type = 'newsletter_subscriber'"
            ).fetchall()
        }
        checks.check(
            "newsletter",
            "counts_and_audit_trail_cover_the_whole_lifecycle",
            set(counts) == set(newsletter.STATUSES)
            and sum(counts.values()) == int(total_rows) == 2
            and counts["unsubscribed"] == 1
            and counts["deleted"] == 1
            and counts["pending"] == 0
            and counts["confirmed"] == 0
            and {
                "newsletter.subscriber.created",
                "newsletter.subscriber.confirmed",
                "newsletter.subscriber.unsubscribed",
                "newsletter.subscriber.deleted",
            }
            <= audit_actions,
            f"counts={counts} audit={sorted(audit_actions)}",
        )

        # ------------------------------------------------------------------
        # 6. FR-049 staging deployment, verification, rollback and approval gate
        # ------------------------------------------------------------------
        checks.start("deploy")
        now4 = "2026-12-18T05:00:00+00:00"
        now5 = "2026-12-18T05:10:00+00:00"
        now6 = "2026-12-18T05:20:00+00:00"
        now7 = "2026-12-18T05:30:00+00:00"
        now8 = "2026-12-18T05:40:00+00:00"
        now9 = "2026-12-18T05:50:00+00:00"

        stage_dir1 = tmp_root / "stage-1"
        stage_manifest1 = website.build_site(
            connection, stage_dir1, base_url=STAGING_URL, environment="staging", at=now4
        )
        deploy1 = website.record_build(
            connection, stage_manifest1, stage_dir1, environment="staging",
            base_url=STAGING_URL, at=now4,
        )
        deploy1_again = website.record_build(
            connection, stage_manifest1, stage_dir1, environment="staging",
            base_url=STAGING_URL, at=now4,
        )
        checks.check(
            "deploy",
            "a_build_is_recorded_once_with_its_manifest_digest",
            deploy1["status"] == "built"
            and deploy1["environment"] == "staging"
            and deploy1["manifest_sha256"] == stage_manifest1["manifest_sha256"]
            and len(deploy1["manifest_sha256"]) == 64
            and deploy1["file_count"] == stage_manifest1["file_count"]
            and deploy1_again["deploy_id"] == deploy1["deploy_id"]
            and connection.execute("SELECT COUNT(*) FROM site_deploys").fetchone()[0] == 1,
            f"deploy={deploy1['deploy_id'][:16]} files={deploy1['file_count']}",
        )

        staged = website.publish_release(connection, deploy1["deploy_id"], at=now4)
        checks.check(
            "deploy",
            "with_no_publisher_nothing_is_sent_and_the_release_stays_staged",
            staged["published"] is False
            and staged["verified"] is False
            and staged["status"] == "built"
            and "no deploy publisher configured" in staged["detail"]
            and (website.list_deploys(connection, environment="staging")[0]["status"] == "built"),
            f"status={staged['status']} detail={staged['detail'][:60]}",
        )

        calls: list[tuple[str, str, str]] = []

        def publisher(build_dir: str, base_url: str, environment: str) -> dict[str, Any]:
            calls.append((build_dir, base_url, environment))
            return {"ok": True, "detail": f"copied build to {environment} root"}

        verified1 = website.publish_release(
            connection, deploy1["deploy_id"], publisher=publisher, at=now4
        )
        deploy1_row = next(
            row
            for row in website.list_deploys(connection, environment="staging")
            if row["deploy_id"] == deploy1["deploy_id"]
        )
        deploy_audit = {
            str(row[0])
            for row in connection.execute(
                "SELECT DISTINCT action FROM audit_logs WHERE entity_type = 'site_deploy'"
            ).fetchall()
        }
        checks.check(
            "deploy",
            "staging_release_publishes_verifies_and_records_the_audit_result",
            verified1["published"] is True
            and verified1["verified"] is True
            and verified1["status"] == "verified"
            and len(calls) == 1
            and Path(calls[0][0]).resolve() == stage_dir1.resolve()
            and calls[0][1] == STAGING_URL
            and calls[0][2] == "staging"
            and "site audit 13/13 checks passed" in verified1["detail"]
            and deploy1_row["status"] == "verified"
            and deploy1_row["completed_at"] == now4
            and {"site.deploy.built", "site.deploy.verified"} <= deploy_audit
            and website.current_release(connection, "staging")["deploy_id"]
            == deploy1["deploy_id"],
            f"detail={verified1['detail']}",
        )
        re_verified = _raises(
            lambda: website.publish_release(
                connection, deploy1["deploy_id"], publisher=publisher, at=now4
            ),
            website.WebsiteError,
        )

        fail_dir = tmp_root / "stage-fail"
        fail_manifest = website.build_site(
            connection, fail_dir, base_url=STAGING_URL, environment="staging", at=now5
        )
        deploy_fail = website.record_build(
            connection, fail_manifest, fail_dir, environment="staging",
            base_url=STAGING_URL, at=now5,
        )
        failed_release = website.publish_release(
            connection,
            deploy_fail["deploy_id"],
            publisher=publisher,
            verifier=lambda build_dir, base_url: {"ok": False, "detail": "smoke check failed"},
            at=now5,
        )
        rollback_failed_target = _raises(
            lambda: website.rollback_to(
                connection, deploy_fail["deploy_id"], publisher=publisher, at=now5
            ),
            website.WebsiteError,
        )
        checks.check(
            "deploy",
            "a_failing_verifier_marks_the_release_failed_and_it_cannot_be_a_rollback_target",
            re_verified
            and failed_release["published"] is True
            and failed_release["verified"] is False
            and failed_release["status"] == "failed"
            and "verification failed: smoke check failed" in failed_release["detail"]
            and rollback_failed_target
            and next(
                row
                for row in website.list_deploys(connection, environment="staging")
                if row["deploy_id"] == deploy_fail["deploy_id"]
            )["status"]
            == "failed",
            f"status={failed_release['status']} rollback_refused={rollback_failed_target}",
        )

        # Publish the drafted revision of the notes page so the next build's content changes.
        website.submit_page(connection, notes_pid, actor="editor", at=now5)
        website.approve_page(connection, notes_pid, actor="owner", at=now5)
        website.publish_page(connection, notes_pid, actor="owner", at=now5)
        stage_dir2 = tmp_root / "stage-2"
        stage_manifest2 = website.build_site(
            connection, stage_dir2, base_url=STAGING_URL, environment="staging", at=now6
        )
        deploy2 = website.record_build(
            connection, stage_manifest2, stage_dir2, environment="staging",
            base_url=STAGING_URL, at=now6,
        )
        verified2 = website.publish_release(
            connection, deploy2["deploy_id"], publisher=publisher, at=now6
        )
        checks.check(
            "deploy",
            "a_second_staging_release_with_changed_content_is_verified",
            verified2["verified"] is True
            and deploy2["manifest_sha256"] != deploy1["manifest_sha256"]
            and website.current_release(connection, "staging")["deploy_id"]
            == deploy2["deploy_id"],
            f"sha_changed={deploy2['manifest_sha256'] != deploy1['manifest_sha256']}",
        )

        rolled = website.rollback_to(
            connection, deploy1["deploy_id"], publisher=publisher, at=now7
        )
        rolled_row = next(
            row
            for row in website.list_deploys(connection, environment="staging")
            if row["deploy_id"] == rolled["deploy_id"]
        )
        checks.check(
            "deploy",
            "rollback_republishes_the_earlier_build_and_records_restored_from",
            rolled["restored_from"] == deploy1["deploy_id"]
            and rolled["status"] == "verified"
            and rolled["verified"] is True
            and rolled_row["restored_from"] == deploy1["deploy_id"]
            and rolled_row["build_dir"] == deploy1_row["build_dir"]
            and rolled_row["manifest_sha256"] == deploy1["manifest_sha256"]
            and website.current_release(connection, "staging")["deploy_id"]
            == rolled["deploy_id"]
            and rolled["deploy_id"] != deploy1["deploy_id"],
            f"restored_from={rolled['restored_from'][:16]} status={rolled['status']}",
        )

        prod_gate_dir = tmp_root / "prod-gate"
        prod_gate_manifest = website.build_site(
            connection, prod_gate_dir, base_url=BASE_URL, environment="production", at=now7
        )
        prod_gate = website.record_build(
            connection, prod_gate_manifest, prod_gate_dir, environment="production",
            base_url=BASE_URL, at=now7,
        )
        calls_before = len(calls)
        blocked = _raises(
            lambda: website.publish_release(
                connection, prod_gate["deploy_id"], publisher=publisher, at=now7
            ),
            website.PublishBlocked,
        )
        non_owner_release = _raises(
            lambda: website.approve_release(
                connection, prod_gate["deploy_id"], approved_by="editor",
                approval_ref="OWNER-PROD-2026-12-18", at=now7,
            ),
            website.WebsiteError,
        )
        blank_release = _raises(
            lambda: website.approve_release(
                connection, prod_gate["deploy_id"], approved_by="owner",
                approval_ref="   ", at=now7,
            ),
            website.WebsiteError,
        )
        approved_release = website.approve_release(
            connection, prod_gate["deploy_id"], approved_by="owner",
            approval_ref="OWNER-PROD-2026-12-18", at=now7,
        )
        checks.check(
            "deploy",
            "production_publication_is_blocked_without_owner_approval_reference",
            blocked
            and len(calls) == calls_before
            and non_owner_release
            and blank_release
            and approved_release["status"] == "built"
            and approved_release["approval_ref"] == "OWNER-PROD-2026-12-18"
            and approved_release["approved_by"] == "owner",
            f"blocked={blocked} calls_unchanged={len(calls) == calls_before}",
        )
        prod_verified = website.publish_release(
            connection, prod_gate["deploy_id"], publisher=publisher, at=now7
        )
        checks.check(
            "deploy",
            "approved_production_release_is_published_and_verified",
            prod_verified["verified"] is True
            and prod_verified["status"] == "verified"
            and len(calls) == calls_before + 1
            and calls[-1][2] == "production"
            and website.current_release(connection, "production")["deploy_id"]
            == prod_gate["deploy_id"],
            f"detail={prod_verified['detail']}",
        )

        # Change live content again and publish a second production release.
        website.edit_page(
            connection, article_pid, summary="Updated summary after the hearing.",
            change_note="Summary refresh", at=now7,
        )
        website.submit_page(connection, article_pid, actor="editor", at=now7)
        website.approve_page(connection, article_pid, actor="owner", at=now8)
        website.publish_page(connection, article_pid, actor="owner", at=now8)
        prod_gate_dir2 = tmp_root / "prod-gate-2"
        prod_gate_manifest2 = website.build_site(
            connection, prod_gate_dir2, base_url=BASE_URL, environment="production", at=now8
        )
        prod_gate2 = website.record_build(
            connection, prod_gate_manifest2, prod_gate_dir2, environment="production",
            base_url=BASE_URL, at=now8,
        )
        website.approve_release(
            connection, prod_gate2["deploy_id"], approved_by="owner",
            approval_ref="OWNER-PROD-2-2026-12-18", at=now8,
        )
        prod_verified2 = website.publish_release(
            connection, prod_gate2["deploy_id"], publisher=publisher, at=now8
        )
        prod_rows = {
            row["deploy_id"]: row
            for row in website.list_deploys(connection, environment="production")
        }
        checks.check(
            "deploy",
            "a_newer_production_release_supersedes_the_previous_verified_one",
            prod_verified2["verified"] is True
            and prod_rows[prod_gate["deploy_id"]]["status"] == "rolled_back"
            and prod_rows[prod_gate2["deploy_id"]]["status"] == "verified"
            and website.current_release(connection, "production")["deploy_id"]
            == prod_gate2["deploy_id"],
            f"previous_status={prod_rows[prod_gate['deploy_id']]['status']}",
        )

        calls_before_rb = len(calls)
        prod_rb_blocked = _raises(
            lambda: website.rollback_to(
                connection, prod_gate["deploy_id"], publisher=publisher, at=now9
            ),
            website.PublishBlocked,
        )
        prod_rolled = website.rollback_to(
            connection, prod_gate["deploy_id"], publisher=publisher,
            approval_ref="OWNER-ROLLBACK-1", approved_by="owner", at=now9,
        )
        checks.check(
            "deploy",
            "production_rollback_needs_approval_and_restores_the_older_release",
            prod_rb_blocked
            and len(calls) == calls_before_rb + 1
            and prod_rolled["restored_from"] == prod_gate["deploy_id"]
            and prod_rolled["status"] == "verified"
            and prod_rolled["verified"] is True
            and website.current_release(connection, "production")["deploy_id"]
            == prod_rolled["deploy_id"]
            and {
                row["deploy_id"]: row for row in website.list_deploys(connection, environment="production")
            }[prod_gate2["deploy_id"]]["status"]
            == "rolled_back",
            f"blocked={prod_rb_blocked} restored_from={prod_rolled['restored_from'][:16]}",
        )

        # ------------------------------------------------------------------
        # 7. §12.6 / FR-050 DNS change gate: backup first, owner approval, mail flag
        # ------------------------------------------------------------------
        checks.start("dns")
        change = dns_gate.request_change(
            connection, zone=ZONE, record_type="A", record_name="@",
            current_value="203.0.113.10", proposed_value="198.51.100.20",
            reason="move hosting", requested_by="owner", at=DEFAULT_NOW,
        )
        change_id = str(change["request_id"])
        assessment = dns_gate.assess_request(connection, change_id)
        checks.check(
            "dns",
            "a_dns_change_starts_blocked_and_reports_its_blockers",
            change["status"] == "blocked_no_backup"
            and assessment["ready_to_apply"] is False
            and assessment["status"] == "blocked_no_backup"
            and assessment["latest_backup_id"] == ""
            and assessment["mail_record"] is False
            and any("no DNS zone backup" in item for item in assessment["blockers"])
            and any("no owner approval reference" in item for item in assessment["blockers"])
            and len(assessment["blockers"]) == 2,
            f"status={change['status']} blockers={assessment['blockers']}",
        )

        no_backup_refused = _raises(
            lambda: dns_gate.approve_change(
                connection, change_id, approved_by="owner", approval_ref="OWNER-DNS-1",
                at=DEFAULT_NOW,
            ),
            dns_gate.DnsGateError,
        )
        row_after = dns_gate.get_change(connection, change_id) or {}
        noop_refused = _raises(
            lambda: dns_gate.request_change(
                connection, zone=ZONE, record_type="A", record_name="@",
                current_value="203.0.113.10", proposed_value="203.0.113.10",
                at=DEFAULT_NOW,
            ),
            dns_gate.DnsGateError,
        )
        bad_type_refused = _raises(
            lambda: dns_gate.request_change(
                connection, zone=ZONE, record_type="PTR", record_name="1",
                proposed_value="host.example", at=DEFAULT_NOW,
            ),
            dns_gate.DnsGateError,
        )
        checks.check(
            "dns",
            "approval_without_backup_and_invalid_requests_are_refused",
            no_backup_refused
            and row_after.get("status") == "blocked_no_backup"
            and row_after.get("approved_by") == ""
            and row_after.get("approval_ref") == ""
            and noop_refused
            and bad_type_refused,
            f"no_backup_refused={no_backup_refused} noop={noop_refused} bad_type={bad_type_refused}",
        )

        zone_records = [
            {"type": "A", "name": "@", "value": "203.0.113.10", "ttl": 3600},
            {"type": "MX", "name": "@", "value": "10 mail.example.com", "ttl": 3600},
            {"type": "TXT", "name": "@", "value": "v=spf1 -all", "ttl": 3600},
        ]
        backup = dns_gate.backup_zone(
            connection, zone=ZONE, records=zone_records, actor="owner", at=DEFAULT_NOW
        )
        backup_again = dns_gate.backup_zone(
            connection, zone=ZONE, records=list(reversed(zone_records)), actor="owner",
            at=DEFAULT_NOW,
        )
        latest = dns_gate.latest_backup(connection, ZONE) or {}
        checks.check(
            "dns",
            "a_zone_backup_is_content_addressed_and_idempotent",
            backup["created"] is True
            and len(backup["digest"]) == 64
            and backup["record_count"] == 3
            and backup["zone"] == ZONE
            and backup_again["created"] is False
            and backup_again["backup_id"] == backup["backup_id"]
            and latest.get("backup_id") == backup["backup_id"]
            and len(dns_gate.list_backups(connection, zone=ZONE)) == 1,
            f"backup={backup['backup_id'][:16]} count={backup['record_count']}",
        )

        non_owner_dns = _raises(
            lambda: dns_gate.approve_change(
                connection, change_id, approved_by="editor", approval_ref="OWNER-DNS-1",
                at=FROM_NOW,
            ),
            dns_gate.DnsGateError,
        )
        blank_ref_dns = _raises(
            lambda: dns_gate.approve_change(
                connection, change_id, approved_by="owner", approval_ref="   ",
                at=FROM_NOW,
            ),
            dns_gate.DnsGateError,
        )
        approved_change = dns_gate.approve_change(
            connection, change_id, approved_by="owner", approval_ref="OWNER-DNS-1",
            at=FROM_NOW,
        )
        ready = dns_gate.assess_request(connection, change_id)
        checks.check(
            "dns",
            "owner_approval_with_a_recorded_backup_unblocks_the_change",
            non_owner_dns
            and blank_ref_dns
            and approved_change["status"] == "approved"
            and approved_change["backup_id"] == backup["backup_id"]
            and approved_change["approved_by"] == "owner"
            and approved_change["approval_ref"] == "OWNER-DNS-1"
            and approved_change["approved_at"] == FROM_NOW
            and ready["ready_to_apply"] is True
            and ready["blockers"] == [],
            f"status={approved_change['status']} ready={ready['ready_to_apply']}",
        )

        now3 = "2026-12-18T04:00:00+00:00"
        mail_change = dns_gate.request_change(
            connection, zone=ZONE, record_type="MX", record_name="@",
            current_value="10 mail.example.com", proposed_value="10 mail2.example.com",
            reason="new mail host", at=FROM_NOW,
        )
        mail_id = str(mail_change["request_id"])
        mail_assessment = dns_gate.assess_request(connection, mail_id)
        apply_before_approval = _raises(
            lambda: dns_gate.record_applied(connection, mail_id, detail="too early", at=now3),
            dns_gate.DnsGateError,
        )
        dns_gate.approve_change(
            connection, mail_id, approved_by="owner", approval_ref="OWNER-MX-1", at=FROM_NOW
        )
        applied = dns_gate.record_applied(
            connection, mail_id, detail="updated at the registrar by the owner", at=now3
        )
        cancel_applied = _raises(
            lambda: dns_gate.cancel_change(connection, mail_id, reason="late", at=now3),
            dns_gate.DnsGateError,
        )
        checks.check(
            "dns",
            "mail_record_changes_are_flagged_and_only_applied_after_approval",
            mail_change["status"] == "blocked_no_backup"
            and mail_assessment["mail_record"] is True
            and apply_before_approval
            and applied["status"] == "applied"
            and applied["applied_at"] == now3
            and applied["apply_detail"] == "updated at the registrar by the owner"
            and cancel_applied
            and dns_gate.assess_request(connection, mail_id)["ready_to_apply"] is False,
            f"status={applied['status']} early_apply_refused={apply_before_approval}",
        )
        dns_audit = {
            str(row[0])
            for row in connection.execute(
                "SELECT DISTINCT action FROM audit_logs"
                " WHERE entity_type IN ('dns_zone_backup', 'dns_change_request')"
            ).fetchall()
        }
        checks.check(
            "dns",
            "dns_gate_actions_are_audited",
            {
                "dns.backup.taken",
                "dns.change.requested",
                "dns.change.approved",
                "dns.change.applied",
            }
            <= dns_audit
            and len(dns_gate.list_changes(connection)) == 2
            and len(dns_gate.list_changes(connection, status="applied")) == 1,
            f"audit={sorted(dns_audit)}",
        )

        # ------------------------------------------------------------------
        # Metrics, scenarios and evidence
        # ------------------------------------------------------------------
        totals: dict[str, list[int]] = {name: [0, 0] for name in THRESHOLDS}
        for entry in checks.entries:
            bucket = totals[_CATEGORY_METRIC[entry["category"]]]
            bucket[1] += 1
            if entry["passed"]:
                bucket[0] += 1
        metrics = {
            name: round(passed / total, 4) if total else 0.0
            for name, (passed, total) in totals.items()
        }
        failed_metrics = sorted(
            name for name, value in metrics.items() if value < THRESHOLDS[name]
        )
        failed_checks = [entry["check"] for entry in checks.entries if not entry["passed"]]
        scenarios = [
            {
                "id": scenario_id,
                "checks": sum(1 for e in checks.entries if e["scenario"] == scenario_id),
                "passed": not checks.scenario_failures.get(scenario_id),
                "failed_checks": sorted(checks.scenario_failures.get(scenario_id) or []),
            }
            for scenario_id in checks.scenario_order
        ]
        passed = not failed_metrics and not failed_checks and all(
            scenario["passed"] for scenario in scenarios
        )

        def _count(table: str) -> int:
            return int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])

        db_check = str(connection.execute("PRAGMA quick_check").fetchone()[0])
        result: dict[str, Any] = {
            "generated_at": DEFAULT_NOW,
            "evaluation": "website_cms",
            "passed": passed,
            "failed_metrics": failed_metrics,
            "failed_checks": failed_checks,
            "metrics": metrics,
            "thresholds": THRESHOLDS,
            "checks": {entry["check"]: entry["passed"] for entry in checks.entries},
            "check_details": [
                {k: entry[k] for k in ("check", "scenario", "passed", "detail")}
                for entry in checks.entries
                if not entry["passed"]
            ],
            "scenarios": scenarios,
            "corpus": {
                "site_pages": _count("site_pages"),
                "site_page_revisions": _count("site_page_revisions"),
                "site_redirects": _count("site_redirects"),
                "site_deploys": _count("site_deploys"),
                "newsletter_subscribers": _count("newsletter_subscribers"),
                "newsletter_events": _count("newsletter_events"),
                "dns_zone_backups": _count("dns_zone_backups"),
                "dns_change_requests": _count("dns_change_requests"),
            },
            "model_calls": 0,
            "network_calls": 0,
            "db_quick_check": db_check,
        }
        if write_evidence is not None:
            path = Path(write_evidence)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        return result
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


def run_evaluation(*, write_evidence: str | Path | None = None) -> dict[str, Any]:
    """Run the deterministic website/CMS evaluation and return the evidence dict."""
    connection = _new_connection()
    try:
        return _run(connection, write_evidence)
    finally:
        connection.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic website, CMS, SEO, newsletter, deploy and DNS evaluation (R7)"
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="write the evidence JSON to this path")
    args = parser.parse_args(argv)
    result = run_evaluation(write_evidence=args.out)
    if args.json:
        print(json.dumps(result, sort_keys=True, ensure_ascii=False))
    else:
        print("[r7-eval] Website, CMS, SEO, newsletter, deploy/rollback and DNS gate")
        for name, value in sorted(result["metrics"].items()):
            floor = result["thresholds"].get(name, 0.0)
            mark = "ok" if value >= floor else "FAIL"
            print(f"  {name:34s} {value:8.4f} (floor {floor}) {mark}")
        for scenario in result["scenarios"]:
            mark = "ok" if scenario["passed"] else "FAIL"
            print(f"  scenario {scenario['id']:12s} {scenario['checks']:3d} checks {mark}")
        if result["failed_checks"]:
            print("  failed checks: " + ", ".join(result["failed_checks"]))
        print(f"  passed={result['passed']} failed_metrics={result['failed_metrics']}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
