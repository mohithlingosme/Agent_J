"""R7 exit gate: the deterministic website, CMS, SEO, newsletter, deploy and DNS evaluation."""

from __future__ import annotations

import json

from lexbrief import website_eval


def test_evaluation_passes_every_threshold_with_zero_model_and_network_calls() -> None:
    report = website_eval.run_evaluation()
    assert report["passed"] is True
    assert report["failed_metrics"] == []
    assert report["failed_checks"] == []
    assert report["evaluation"] == "website_cms"
    assert report["network_calls"] == 0
    assert report["model_calls"] == 0
    assert report["db_quick_check"] == "ok"

    metrics = report["metrics"]
    assert set(metrics) == set(website_eval.THRESHOLDS)
    for name, threshold in website_eval.THRESHOLDS.items():
        assert metrics[name] >= threshold, f"{name}={metrics[name]} < {threshold}"
        assert metrics[name] == 1.0

    checks = report["checks"]
    assert checks
    assert all(checks.values()), checks
    assert report["check_details"] == []
    assert len(report["scenarios"]) == 7
    for scenario in report["scenarios"]:
        assert scenario["passed"] is True
        assert scenario["failed_checks"] == []
        assert scenario["checks"] > 0


def test_scenarios_cover_pages_cms_revisions_seo_newsletter_deploy_and_dns() -> None:
    report = website_eval.run_evaluation()
    assert [scenario["id"] for scenario in report["scenarios"]] == [
        "pages",
        "cms",
        "revisions",
        "seo",
        "newsletter",
        "deploy",
        "dns",
    ]

    corpus = report["corpus"]
    assert corpus["site_pages"] >= 19
    assert corpus["site_page_revisions"] >= 26
    assert corpus["site_redirects"] >= 2
    assert corpus["site_deploys"] >= 7
    assert corpus["newsletter_subscribers"] == 2
    assert corpus["newsletter_events"] >= 7
    assert corpus["dns_zone_backups"] == 1
    assert corpus["dns_change_requests"] >= 2


def test_checks_include_every_named_requirement() -> None:
    report = website_eval.run_evaluation()
    checks = report["checks"]
    for name in (
        "pages.production_site_audit_passes_every_check",
        "cms.editing_a_published_page_drafts_revision_two_while_revision_one_stays_live",
        "cms.archive_requires_owner_and_confirmation_and_restore_returns_a_draft",
        "revisions.published_revision_keeps_serving_while_an_edit_is_drafted",
        "seo.preview_build_is_noindex_and_disallowed_from_crawling",
        "seo.site_audit_detects_missing_meta_broken_links_and_sitemap_gaps",
        "seo.redirects_are_added_resolved_and_unsafe_sources_refused",
        "newsletter.double_opt_in_confirms_and_issues_a_separate_unsubscribe_token",
        "newsletter.deleting_a_subscriber_keeps_a_tombstone_and_scrubs_the_email",
        "deploy.production_publication_is_blocked_without_owner_approval_reference",
        "deploy.rollback_republishes_the_earlier_build_and_records_restored_from",
        "dns.a_dns_change_starts_blocked_and_reports_its_blockers",
        "dns.mail_record_changes_are_flagged_and_only_applied_after_approval",
    ):
        assert checks.get(name) is True, name


def test_evaluation_writes_its_evidence_file(tmp_path) -> None:
    target = tmp_path / "nested" / "website_eval.json"
    assert website_eval.main(["--out", str(target)]) == 0
    assert target.exists()
    written = json.loads(target.read_text(encoding="utf-8"))
    assert written["passed"] is True
    assert written["failed_metrics"] == []
    assert set(written["metrics"]) == set(website_eval.THRESHOLDS)
