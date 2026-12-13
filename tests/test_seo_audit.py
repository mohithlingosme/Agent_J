"""The file-level audit: what a crawler receives, read off the disk.

These tests exist for one line in the Phase 3 acceptance criteria — *a seeded broken link and a
duplicate slug are both detected* — and for the guarantee underneath it: `audit` only reports what
it can see in the files, so it never needs a network and never claims to have checked one.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lexbrief.seo import audit, onpage, structured

BASE = "https://mohitsbrief.example"


def _bundle(brief, sources=(), *, filename="", markdown=""):
    return structured.export_bundle(
        brief, sources, base_url=BASE, filename=filename, markdown=markdown,
        now="2026-12-12T00:00:00+00:00",
    )


def _page(brief, sources, *, filename, body, include_jsonld=True, extra_seo=None):
    """A file in the shape the exporter writes: front matter, body, JSON-LD."""
    bundle = _bundle(brief, sources, filename=filename, markdown=body)
    record = bundle["record"]
    if extra_seo:
        record.update(extra_seo)
        bundle["front_matter"] = structured.front_matter_lines(record)
    lines = ["---", f"brief_id: {brief['brief_id']}", f"headline: {brief['headline']!r}"]
    lines += list(bundle["front_matter"])
    lines += ["---", "", body.rstrip()]
    if include_jsonld:
        lines += ["", bundle["jsonld_block"]]
    return "\n".join(lines) + "\n"


BRIEF_A = {
    "brief_id": "brf_a",
    "headline": "Court refuses review of the award",
    "lead": "A division bench refused the review petition, holding the tribunal was not perverse.",
    "domain": "courts",
    "published_at": "2026-11-04T09:30:00+00:00",
}
BRIEF_B = {
    "brief_id": "brf_b",
    "headline": "Tribunal upholds the contract",
    "lead": "A single-member tribunal upheld the contract and awarded costs to the contractor.",
    "domain": "courts",
    "published_at": "2026-11-05T09:30:00+00:00",
}
SOURCES_A = [{"url": "https://pti.example/a", "source": "pti", "title": "PTI report"}]


def _body(*, link="brf_b.md", h1="# Court refuses review of the award"):
    return (
        f"{h1}\n\n## What happened\n\nSee the [companion piece]({link}).\n\n"
        "![Chart of the award](award-chart.png)\n"
    )


@pytest.fixture
def exports(tmp_path: Path) -> Path:
    """A clean two-page export directory, with the files a page links to present."""
    root = tmp_path / "exports"
    root.mkdir()
    (root / "award-chart.png").write_bytes(b"\x89PNG")
    (root / "brf_b.md").write_text(
        _page(BRIEF_B, SOURCES_A, filename="brf_b.md", body=_body(link="brf_a.md")),
        encoding="utf-8",
    )
    (root / "brf_a.md").write_text(
        _page(BRIEF_A, SOURCES_A, filename="brf_a.md", body=_body()),
        encoding="utf-8",
    )
    entries = structured.sitemap_entries(
        [
            {"filename": "brf_a.md", "published_at": BRIEF_A["published_at"]},
            {"filename": "brf_b.md", "published_at": BRIEF_B["published_at"]},
        ],
        base_url=BASE,
    )
    (root / "sitemap.xml").write_text(structured.sitemap(entries, base_url=BASE), encoding="utf-8")
    (root / "feed.xml").write_text(
        "<rss><channel><link>"
        f"{BASE}/</link><item><link>{BASE}/brief/brf_a.md</link></item>"
        f"<item><link>{BASE}/brief/brf_b.md</link></item></channel></rss>",
        encoding="utf-8",
    )
    return root


# -- front matter reader -----------------------------------------------------


def test_split_front_matter_reads_flat_scalars_and_skips_nested_children():
    markup = '---\nbrief_id: brf_a\nseo_slug: "award"\nsources:\n  - url: https://x.test\n---\n# Hi\n'
    fields, body = audit.split_front_matter(markup)
    assert fields["brief_id"] == "brf_a"
    assert fields["seo_slug"] == "award"
    assert fields["sources"] == "", "the key is real; its children are not parsed"
    assert "url" not in fields
    assert body.strip() == "# Hi"


def test_a_file_with_no_fence_is_returned_whole_with_no_fields():
    fields, body = audit.split_front_matter("# Just a page\n")
    assert fields == {}
    assert body.startswith("# Just")
    assert audit.split_front_matter("") == ({}, "")


def test_an_unterminated_fence_is_not_treated_as_front_matter():
    fields, body = audit.split_front_matter("---\nbrief_id: brf_a\nno closing fence\n")
    assert fields == {}, "guessing where the block ended would invent metadata"
    assert "brief_id" in body


# -- one file ----------------------------------------------------------------


def test_a_well_formed_export_page_passes(exports):
    findings = audit.audit_file(exports / "brf_a.md", base_url=BASE)
    codes = {f["code"] for f in findings}
    blocking = codes & audit.BLOCKING_CODES
    assert not blocking, f"the fixture is meant to be clean: {findings}"


def test_a_page_without_front_matter_reports_the_missing_block(tmp_path):
    path = tmp_path / "raw.md"
    path.write_text("# Headed page\n\nNo front matter at all.\n", encoding="utf-8")
    findings = audit.audit_file(path, base_url=BASE)
    assert [f["code"] for f in findings] == ["missing_front_matter"]
    assert findings[0]["severity"] == audit.SEVERITY_BLOCKER


def test_a_page_missing_one_seo_key_names_that_key(exports, tmp_path):
    text = (exports / "brf_a.md").read_text(encoding="utf-8")
    stripped = "\n".join(
        line for line in text.splitlines() if not line.startswith("seo_description:")
    )
    path = tmp_path / "brf_a.md"
    path.write_text(stripped + "\n", encoding="utf-8")
    findings = [f for f in audit.audit_file(path, base_url=BASE) if f["code"] == "missing_front_matter"]
    assert [f["value"] for f in findings] == ["seo_description"]


def test_a_page_with_two_h1s_is_warned_and_with_none_is_blocked(exports, tmp_path):
    text = (exports / "brf_a.md").read_text(encoding="utf-8")
    doubled = text.replace("## What happened", "# What happened")
    path = tmp_path / "double.md"
    path.write_text(doubled, encoding="utf-8")
    codes = {f["code"] for f in audit.audit_file(path, base_url=BASE)}
    assert "multiple_h1" in codes
    assert "no_h1" not in codes

    headless = "\n".join(
        line for line in text.splitlines() if not line.startswith("# Court refuses")
    )
    path2 = tmp_path / "headless.md"
    path2.write_text(headless + "\n", encoding="utf-8")
    findings = [f for f in audit.audit_file(path2, base_url=BASE) if f["code"] == "no_h1"]
    assert findings and findings[0]["severity"] == audit.SEVERITY_BLOCKER


def test_a_heading_that_skips_a_level_reports_the_line_it_happens_on(exports, tmp_path):
    body = "# Top\n\n### Deep\n"
    path = tmp_path / "skip.md"
    path.write_text(
        _page(BRIEF_A, SOURCES_A, filename="skip.md", body=body, include_jsonld=False),
        encoding="utf-8",
    )
    finding = next(f for f in audit.audit_file(path, base_url=BASE) if f["code"] == "heading_skip")
    assert finding["severity"] == audit.SEVERITY_WARNING
    assert finding["line"] > 3, "the line number points into the page, not the front matter"


def test_an_image_without_alt_reports_its_line(tmp_path):
    body = "# Top\n\n![](no-alt.png)\n"
    path = tmp_path / "img.md"
    path.write_text(
        _page(BRIEF_A, SOURCES_A, filename="img.md", body=body, include_jsonld=False),
        encoding="utf-8",
    )
    finding = next(f for f in audit.audit_file(path, base_url=BASE) if f["code"] == "image_alt_missing")
    assert finding["value"] == "no-alt.png"


# -- links -------------------------------------------------------------------


def test_a_seeded_broken_internal_link_is_detected(exports, tmp_path):
    """The first half of the Phase 3 acceptance line."""
    body = _body(link="no-such-page.md")
    path = exports / "brf_broken.md"
    path.write_text(
        _page(
            {**BRIEF_A, "brief_id": "brf_broken"},
            SOURCES_A,
            filename="brf_broken.md",
            body=body,
            include_jsonld=False,
        ),
        encoding="utf-8",
    )
    findings = [f for f in audit.audit_file(path, base_url=BASE) if f["code"] == "broken_internal_link"]
    assert findings, "a link to a page that is not there has to be a blocker"
    assert findings[0]["severity"] == audit.SEVERITY_BLOCKER
    assert "no-such-page.md" in findings[0]["message"]
    markup = path.read_text(encoding="utf-8")
    expected = markup[: markup.index("[companion piece]")].count("\n") + 1
    assert findings[0]["line"] == expected, "the line number is the one an editor jumps to"
    assert findings[0]["line"] > 13, "line numbers count the whole file, front matter included"


def test_a_broken_link_inside_the_directory_is_resolved_relative_to_the_file(exports, tmp_path):
    nested = tmp_path / "sub"
    nested.mkdir()
    path = nested / "page.md"
    body = "# Top\n\n[two up](../elsewhere.md)\n\n[two levels](../../gone.md)\n"
    path.write_text(
        _page(BRIEF_A, SOURCES_A, filename="page.md", body=body, include_jsonld=False),
        encoding="utf-8",
    )
    codes = [f for f in audit.audit_file(path, base_url=BASE) if f["code"] == "broken_internal_link"]
    assert len(codes) == 2, "neither ../ target exists beside the file"


def test_a_root_relative_link_is_info_not_a_broken_link(tmp_path):
    body = "# Top\n\n[site root](/brief/other.md)\n"
    path = tmp_path / "rootrel.md"
    path.write_text(
        _page(BRIEF_A, SOURCES_A, filename="rootrel.md", body=body, include_jsonld=False),
        encoding="utf-8",
    )
    findings = audit.audit_file(path, base_url=BASE)
    codes = {f["code"] for f in findings}
    assert "root_relative_link" in codes
    assert "broken_internal_link" not in codes, "it resolves once deployed; nothing here can prove it"


def test_an_external_link_is_never_reported_as_broken_because_it_was_never_fetched(tmp_path):
    body = "# Top\n\n[a dead-looking link](https://example.invalid/gone)\n"
    path = tmp_path / "ext.md"
    path.write_text(
        _page(BRIEF_A, SOURCES_A, filename="ext.md", body=body, include_jsonld=False),
        encoding="utf-8",
    )
    codes = {f["code"] for f in audit.audit_file(path, base_url=BASE)}
    assert not codes & {"broken_internal_link", "link_dead", "link_unreachable"}, (
        "the audit does not go online, so it must not pretend to know about someone else's server"
    )


def test_a_fragment_link_is_not_treated_as_a_file(tmp_path):
    body = "# Top\n\n[back to the top](#top)\n"
    path = tmp_path / "frag.md"
    path.write_text(
        _page(BRIEF_A, SOURCES_A, filename="frag.md", body=body, include_jsonld=False),
        encoding="utf-8",
    )
    codes = {f["code"] for f in audit.audit_file(path, base_url=BASE)}
    assert "broken_internal_link" not in codes, "#top is a place on the page, not a file"
    assert codes == {"jsonld_missing"}, "the fixture page asks for nothing else"


# -- the JSON-LD block -------------------------------------------------------


def test_a_broken_jsonld_block_is_a_blocker(exports, tmp_path):
    path = tmp_path / "broken-json.md"
    text = (exports / "brf_a.md").read_text(encoding="utf-8")
    path.write_text(
        text.replace('"@type": "NewsArticle"', '"@type": "NewsArticle",'), encoding="utf-8"
    )
    codes = {f["code"] for f in audit.audit_file(path, base_url=BASE)}
    assert "jsonld_unreadable" in codes
    assert "jsonld_unreadable" in audit.BLOCKING_CODES
    assert "jsonld_missing" not in codes, "the block is there, it just cannot be parsed"


def test_a_block_with_no_jsonld_is_flagged_once(tmp_path):
    body = "# Top\n\n[sibling](brf_b.md)\n\n![chart](award-chart.png)\n"
    path = tmp_path / "nold.md"
    path.write_text(
        _page(BRIEF_A, SOURCES_A, filename="nold.md", body=body, include_jsonld=False),
        encoding="utf-8",
    )
    codes = [f["code"] for f in audit.audit_file(path, base_url=BASE)]
    assert codes.count("jsonld_missing") == 1
    assert codes.count("image_alt_missing") == 0


def test_a_block_pointing_at_another_site_is_a_blocker(exports, tmp_path):
    text = (exports / "brf_a.md").read_text(encoding="utf-8").replace(
        f"{BASE}/brief/brf_a.md", "https://someone-else.example/brf_a.md"
    )
    path = tmp_path / "wrong-base.md"
    path.write_text(text, encoding="utf-8")
    findings = [f for f in audit.audit_file(path, base_url=BASE) if f["code"] == "jsonld_url_base"]
    assert findings and findings[0]["severity"] == audit.SEVERITY_BLOCKER


def test_a_block_of_the_wrong_type_or_without_a_context_is_warned(tmp_path):
    block = {"@type": "Article", "headline": "x", "url": f"{BASE}/brief/a.md",
             "datePublished": "2026-11-04T09:30:00+00:00"}
    body = "# Top\n\n[sibling](brf_b.md)\n"
    page = _page(BRIEF_A, SOURCES_A, filename="type.md", body=body, include_jsonld=False)
    path = tmp_path / "type.md"
    path.write_text(page + "\n" + structured.render_jsonld(block) + "\n", encoding="utf-8")
    codes = {f["code"] for f in audit.audit_file(path, base_url=BASE)}
    assert "jsonld_type" in codes
    assert "jsonld_context" in codes


def test_a_non_iso_publish_date_in_the_block_is_warned(tmp_path):
    block = {"@context": "https://schema.org", "@type": "NewsArticle", "headline": "x",
             "url": f"{BASE}/brief/a.md", "datePublished": "4 November 2026"}
    body = "# Top\n\n[sibling](brf_b.md)\n"
    page = _page(BRIEF_A, SOURCES_A, filename="date.md", body=body, include_jsonld=False)
    path = tmp_path / "date.md"
    path.write_text(page + "\n" + structured.render_jsonld(block) + "\n", encoding="utf-8")
    assert "jsonld_date" in {f["code"] for f in audit.audit_file(path, base_url=BASE)}


# -- the directory -----------------------------------------------------------


def test_a_clean_export_directory_reports_no_blockers(exports):
    report = audit.audit_exports(exports, base_url=BASE)
    assert report["files_checked"] == 2
    assert report["ok"] is True, f"the fixture must be clean: {report['findings']}"
    assert report["summary"]["blockers"] == 0


def test_a_seeded_duplicate_slug_is_detected(exports):
    """The second half of the Phase 3 acceptance line."""
    slug_a = _bundle(BRIEF_A, filename="brf_a.md")["record"]["slug"]
    text = (exports / "brf_b.md").read_text(encoding="utf-8")
    # Two live pages claiming one slug: the URL a crawler resolves is ambiguous, so this is a blocker.
    (exports / "brf_b.md").write_text(
        "\n".join(
            f"seo_slug: {json.dumps(slug_a)}" if line.startswith("seo_slug:") else line
            for line in text.splitlines()
        )
        + "\n",
        encoding="utf-8",
    )
    report = audit.audit_exports(exports, base_url=BASE)
    dupes = [f for f in report["findings"] if f["code"] == "duplicate_slug"]
    assert dupes, "two pages claiming one slug is the failure this check exists for"
    assert dupes[0]["severity"] == audit.SEVERITY_BLOCKER
    assert dupes[0]["value"] == slug_a
    assert "brf_a.md" in dupes[0]["message"] and "brf_b.md" in dupes[0]["message"]
    assert report["ok"] is False


def test_a_missing_sitemap_is_a_blocker(exports):
    (exports / "sitemap.xml").unlink()
    report = audit.audit_exports(exports, base_url=BASE)
    assert "sitemap_missing" in {f["code"] for f in report["findings"]}
    assert report["ok"] is False


def test_a_sitemap_that_lists_a_deleted_page_is_a_blocker(exports):
    (exports / "brf_b.md").unlink()
    report = audit.audit_exports(exports, base_url=BASE)
    dead = [f for f in report["findings"] if f["code"] == "sitemap_dead_entry"]
    assert dead and dead[0]["severity"] == audit.SEVERITY_BLOCKER


def test_a_sitemap_that_omits_an_exported_page_is_a_warning(exports):
    entries = structured.sitemap_entries(
        [{"filename": "brf_a.md", "published_at": BRIEF_A["published_at"]}], base_url=BASE
    )
    (exports / "sitemap.xml").write_text(structured.sitemap(entries, base_url=BASE), encoding="utf-8")
    report = audit.audit_exports(exports, base_url=BASE)
    missing = [f for f in report["findings"] if f["code"] == "sitemap_missing_entry"]
    assert [f["value"] for f in missing] == ["brf_b.md"]
    assert missing[0]["severity"] == audit.SEVERITY_WARNING


def test_an_empty_sitemap_is_unreadable_rather_than_empty_and_fine(exports):
    (exports / "sitemap.xml").write_text("<urlset></urlset>", encoding="utf-8")
    report = audit.audit_exports(exports, base_url=BASE)
    assert "sitemap_unreadable" in {f["code"] for f in report["findings"]}


def test_an_empty_sitemap_in_an_empty_directory_is_not_a_problem(exports):
    """A fresh install writes the sitemap before it writes its first brief; nothing disagrees."""
    for path in exports.glob("*.md"):
        path.unlink()
    (exports / "sitemap.xml").write_text("<urlset></urlset>", encoding="utf-8")
    report = audit.audit_exports(exports, base_url=BASE)
    assert "sitemap_unreadable" not in {f["code"] for f in report["findings"]}
    assert report["files_checked"] == 0


def test_a_sitemap_of_unmatched_urls_is_flagged_when_no_base_is_configured(exports):
    report = audit.audit_exports(exports, base_url="")
    assert "sitemap_relative_urls" in {f["code"] for f in report["findings"]}


def test_a_feed_pointing_at_a_deleted_page_is_a_blocker(exports):
    (exports / "brf_b.md").unlink()
    report = audit.audit_exports(exports, base_url=BASE)
    dead = [f for f in report["findings"] if f["code"] == "feed_dead_item"]
    assert dead and dead[0]["severity"] == audit.SEVERITY_BLOCKER


def test_a_feed_with_no_file_is_only_info(exports):
    (exports / "feed.xml").unlink()
    report = audit.audit_exports(exports, base_url=BASE)
    codes = {f["code"]: f["severity"] for f in report["findings"]}
    assert codes.get("feed_missing") == audit.SEVERITY_INFO
    assert report["ok"] is True


def test_published_briefs_with_no_file_and_files_with_no_brief_are_both_found(exports):
    rows = [
        {"brief_id": "brf_a", "headline": BRIEF_A["headline"]},
        {"brief_id": "brf_gone", "headline": "Withdrawn story"},
    ]
    report = audit.audit_exports(exports, base_url=BASE, briefs=rows)
    codes = {f["code"] for f in report["findings"]}
    assert "export_missing" in codes, "a published brief with no page is a hole in the site"
    assert "stale_export" in codes, "a page whose brief is no longer published should not be live"


def test_index_pages_are_skipped_unless_asked_for(exports):
    (exports / "index-2026-11.md").write_text("# LexBrief\n\n- [Court](brf_a.md)\n", encoding="utf-8")
    assert audit.audit_exports(exports, base_url=BASE)["files_checked"] == 2
    assert audit.audit_exports(exports, base_url=BASE, include_indexes=True)["files_checked"] == 3


def test_a_missing_export_directory_is_a_single_blocker(tmp_path):
    report = audit.audit_exports(tmp_path / "nope", base_url=BASE)
    assert report["ok"] is False
    assert [f["code"] for f in report["findings"]] == ["missing_exports"]
    assert report["files_checked"] == 0


def test_the_summary_counts_match_the_findings(exports):
    (exports / "brf_b.md").unlink()
    report = audit.audit_exports(exports, base_url=BASE)
    counts = report["summary"]
    assert counts["blockers"] == sum(
        1 for f in report["findings"] if f["severity"] == audit.SEVERITY_BLOCKER
    )
    assert counts["by_code"] == onpage.findings_by_code(report["findings"])


# -- the ledger-side duplicate check ----------------------------------------


def test_duplicate_slugs_groups_owners_and_ignores_blanks():
    rows = [
        {"item_id": "itm_1", "slug": "award-refused"},
        {"item_id": "itm_2", "slug": "award-refused"},
        {"item_id": "itm_3", "slug": "tribunal-upholds"},
        {"item_id": "itm_4", "slug": ""},
    ]
    assert audit.duplicate_slugs(rows) == [
        {"slug": "award-refused", "owners": ["itm_1", "itm_2"], "count": 2}
    ]
    assert audit.duplicate_slugs([]) == []


def test_duplicate_slugs_can_count_any_key():
    rows = [{"item_id": "a", "canonical_url": "u"}, {"item_id": "b", "canonical_url": "u"}]
    assert audit.duplicate_slugs(rows, key="canonical_url")[0]["count"] == 2


def test_json_ready_serialises_paths_and_stays_readable():
    payload = audit.json_ready({"path": Path("a/b"), "findings": [{"code": "x"}]})
    assert json.loads(payload)["path"] == str(Path("a/b")), "default=str keeps a Path serialisable"
    assert "\n  " in payload
