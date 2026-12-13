"""Structured data, front matter and the sitemap.

The behaviours that matter here are the ones that would otherwise let a lie into a published page:

* a `NewsArticle` block contains only fields this build can support — no author, no image, no
  publisher logo, no word count invented to satisfy a validator;
* a date the piece does not have is left out rather than filled in with today;
* the escaped `<script>` block cannot be broken out of by a quote in a headline;
* the sitemap is byte-stable, so a rebuild of unchanged exports produces no deploy.
"""

from __future__ import annotations

import json

from lexbrief.seo import onpage, structured

BASE = "https://mohitsbrief.example"
BRIEF = {
    "brief_id": "brf_s",
    "headline": 'Court says "no" to review — appeal <filed>',
    "lead": "A bench refused the review petition on 3 November 2026.",
    "what_happened": "The review was refused.",
    "domain": "courts",
    "published_at": "2026-11-04T09:30:00+00:00",
}
SOURCES = [
    {"url": "https://pti.example/a", "source": "pti", "title": "PTI report"},
    {"url": "https://livelaw.example/b", "source": "livelaw", "title": "LiveLaw order"},
    {"url": "not-a-url", "source": "x", "title": "junk"},
    {"url": "", "source": "y", "title": "no url"},
]
FILENAME = "2026-11-04-court-says-no-brf_s.md"


def _record(brief=None, **kwargs):
    kwargs.setdefault("base_url", BASE)
    kwargs.setdefault("filename", FILENAME)
    kwargs.setdefault("sources", SOURCES)
    return onpage.build(
        brief_id=str((brief or BRIEF).get("brief_id") or ""),
        brief=brief or BRIEF,
        **kwargs,
    )


# -- the JSON-LD block -------------------------------------------------------


def test_the_block_declares_itself_a_news_article_at_the_page_url():
    record = _record()
    block = structured.news_article(
        BRIEF, base_url=BASE, filename=FILENAME, url=record["canonical_url"], seo=record
    )
    assert block["@context"] == "https://schema.org"
    assert block["@type"] == "NewsArticle"
    assert block["url"] == f"{BASE}/brief/{FILENAME}"
    assert block["mainEntityOfPage"]["@id"] == block["url"]


def test_an_explicit_url_wins_over_rebuilding_from_the_filename():
    block = structured.news_article(BRIEF, base_url=BASE, filename=FILENAME, url="https://x.test/p")
    assert block["url"] == "https://x.test/p"


def test_the_filename_is_url_quoted_so_spaces_cannot_break_the_block():
    record = onpage.build(
        brief_id="brf_sp",
        brief={**BRIEF, "brief_id": "brf_sp"},
        base_url=BASE,
        filename="a b & c.md",
    )
    assert record["canonical_url"] == f"{BASE}/brief/a%20b%20%26%20c.md"


def test_fields_this_build_cannot_support_are_absent_rather_than_guessed():
    record = _record()
    block = structured.news_article(
        BRIEF, base_url=BASE, filename=FILENAME, url=record["canonical_url"], seo=record
    )
    for absent in ("author", "image", "wordCount", "articleBody", "keywords"):
        assert absent not in block, f"{absent} would be a claim about a page nothing has measured"
    assert "logo" not in json.dumps(block["publisher"])


def test_the_description_and_about_terms_come_from_the_same_record_as_seo_records():
    record = _record()
    block = structured.news_article(
        BRIEF, base_url=BASE, filename=FILENAME, url=record["canonical_url"], seo=record
    )
    assert block["description"] == record["meta_description"]["text"]
    assert [row["name"] for row in block["about"]] == [
        row["term"] for row in record["focus_terms"]
    ]


def test_a_brief_without_a_readable_date_omits_it_instead_of_using_today():
    brief = {k: v for k, v in BRIEF.items() if k != "published_at"}
    record = _record(brief=brief)
    block = structured.news_article(
        brief, base_url=BASE, filename=FILENAME, url=record["canonical_url"], seo=record
    )
    assert "datePublished" not in block
    assert "dateModified" not in block, "a date the piece does not have is worse than a gap"


def test_a_readable_date_is_normalised_to_utc_iso():
    record = _record()
    block = structured.news_article(
        BRIEF, base_url=BASE, filename=FILENAME, url=record["canonical_url"], seo=record
    )
    assert block["datePublished"] == "2026-11-04T09:30:00+00:00"


def test_is_based_on_lists_the_sources_the_synthesis_read():
    record = _record()
    block = structured.news_article(
        BRIEF, base_url=BASE, filename=FILENAME, url=record["canonical_url"],
        sources=SOURCES, seo=record
    )
    assert block["isBasedOn"] == ["https://pti.example/a", "https://livelaw.example/b"]


def test_rendered_jsonld_cannot_be_broken_out_of_by_a_headline():
    record = _record()
    block = structured.news_article(
        BRIEF, base_url=BASE, filename=FILENAME, url=record["canonical_url"], seo=record
    )
    markup = structured.render_jsonld(block)
    body = markup.split("\n", 1)[1].rsplit("</script>", 1)[0]
    assert "<" not in body and ">" not in body, "a raw angle bracket would end the script tag"
    assert "&" not in body
    assert '"headline"' in markup


def test_a_rendered_block_reads_back_as_the_same_object():
    record = _record()
    block = structured.news_article(
        BRIEF, base_url=BASE, filename=FILENAME, url=record["canonical_url"], seo=record
    )
    assert structured.jsonld_from_script(structured.render_jsonld(block)) == block
    assert structured.jsonld_from_script("no script here") is None
    assert structured.jsonld_from_script(
        '<script type="application/ld+json">{ broken</script>'
    ) is None


def test_the_block_is_byte_identical_when_rebuilt():
    first = structured.render_jsonld(
        structured.news_article(
            BRIEF, base_url=BASE, filename=FILENAME, url=_record()["canonical_url"], seo=_record()
        )
    )
    second = structured.render_jsonld(
        structured.news_article(
            BRIEF, base_url=BASE, filename=FILENAME, url=_record()["canonical_url"], seo=_record()
        )
    )
    assert first == second


# -- front matter ------------------------------------------------------------


def test_front_matter_names_the_honest_fields_and_prefixes_the_rest():
    record = _record()
    lines = dict(
        line.split(": ", 1) for line in structured.front_matter_lines(record) if ": " in line
    )
    assert lines["seo_keyword_data"] == "not_connected"
    assert lines["seo_ranking_data"] == "not_connected"
    assert lines["seo_measured_with"] == '"local-deterministic"'
    assert int(lines["seo_score"]) == record["score"]
    assert lines["seo_canonical"].strip('"') == record["canonical_url"]
    assert lines["seo_slug"].strip('"') == record["slug"]
    # Bare `title` / `slug` belong to the static site generator, not to this module.
    assert not any(line.startswith(("title:", "slug:", "description:")) for line in
                   structured.front_matter_lines(record))


def test_front_matter_quotes_values_a_yaml_parser_would_otherwise_misread():
    record = _record(brief={**BRIEF, "lead": "It said: no — 100% certain, maybe."})
    lines = structured.front_matter_lines(record)
    pairs = {}
    for line in lines:
        key, sep, value = line.partition(": ")
        assert sep and key.startswith("seo_"), f"every line is a seo_* key: {line!r}"
        if not value.startswith("["):
            # Quoted values are JSON strings, so a colon inside a description survives the parse;
            # `not_connected` is a plain YAML scalar and needs no quotes to read back correctly.
            pairs[key] = json.loads(value) if value.startswith('"') else value
    assert pairs["seo_description"].startswith("It said: no")
    assert "\n" not in pairs["seo_description"]
    assert isinstance(pairs["seo_title"], str)


def test_front_matter_survives_an_empty_record():
    lines = structured.front_matter_lines({"slug": "", "score": None})
    assert any(line.startswith("seo_slug:") for line in lines)
    assert any(line == "seo_score: 0" for line in lines)


# -- the sitemap -------------------------------------------------------------


def test_the_sitemap_lists_every_export_and_nothing_else():
    entries = structured.sitemap_entries(
        [
            {"filename": "a.md", "published_at": "2026-11-04T09:30:00+00:00"},
            {"filename": "b b.md", "published_at": "2026-11-06T00:00:00Z"},
            {"filename": "", "published_at": "2026-11-07T00:00:00Z"},
        ],
        base_url=BASE,
    )
    xml = structured.sitemap(entries, base_url=BASE)
    rows = structured.parse_sitemap(xml)
    assert [row["loc"] for row in rows] == [
        f"{BASE}/brief/b%20b.md",
        f"{BASE}/brief/a.md",
    ]
    assert rows[0]["lastmod"] == "2026-11-06"


def test_a_page_with_no_date_gets_no_lastmod():
    entries = structured.sitemap_entries([{"filename": "a.md"}], base_url=BASE)
    assert entries == [{"loc": f"{BASE}/brief/a.md", "lastmod": ""}]
    xml = structured.sitemap(entries, base_url=BASE)
    assert "lastmod" not in xml, "the generation date is not the page's date"


def test_the_sitemap_is_stable_so_a_rebuild_of_unchanged_exports_changes_nothing():
    rows = [
        {"filename": "a.md", "published_at": "2026-11-04T09:30:00+00:00"},
        {"filename": "b.md", "published_at": "2026-11-06T00:00:00Z"},
    ]
    first = structured.sitemap(structured.sitemap_entries(rows, base_url=BASE), base_url=BASE)
    second = structured.sitemap(
        structured.sitemap_entries(list(reversed(rows)), base_url=BASE), base_url=BASE
    )
    assert first == second


def test_a_url_with_an_ampersand_is_escaped_once_and_reads_back_clean():
    xml = structured.sitemap([{"loc": "https://x.test/a?b=1&c=2", "lastmod": ""}], base_url="")
    assert "&amp;" in xml
    assert structured.parse_sitemap(xml)[0]["loc"] == "https://x.test/a?b=1&c=2"


def test_an_empty_sitemap_is_still_a_valid_document():
    xml = structured.sitemap([], base_url=BASE)
    assert xml.startswith("<?xml")
    assert xml.rstrip().endswith("</urlset>")
    assert structured.parse_sitemap(xml) == []


# -- the bundle and the site name -------------------------------------------


def test_the_export_bundle_holds_the_three_things_an_export_needs():
    bundle = structured.export_bundle(
        BRIEF, SOURCES, base_url=BASE, filename=FILENAME, now="2026-12-12T00:00:00+00:00"
    )
    assert set(bundle) == {"record", "front_matter", "jsonld_block", "jsonld"}
    assert bundle["record"]["canonical_url"] == bundle["jsonld"]["url"]
    assert bundle["front_matter"] == structured.front_matter_lines(bundle["record"])
    assert structured.jsonld_from_script(bundle["jsonld_block"]) == bundle["jsonld"]


def test_the_bundle_does_not_require_a_database_or_a_clock():
    bundle = structured.export_bundle({"headline": "Only a headline"}, base_url=BASE)
    assert bundle["record"]["slug"]
    assert bundle["jsonld"]["headline"] == "Only a headline"


def test_the_site_name_defaults_and_can_be_overridden_without_config(monkeypatch):
    monkeypatch.delenv("LEXBRIEF_SITE_NAME", raising=False)
    assert structured.site_name() == structured.DEFAULT_SITE_NAME
    monkeypatch.setenv("LEXBRIEF_SITE_NAME", "  Mohith's Brief  ")
    assert structured.site_name() == "Mohith's Brief"
    monkeypatch.setenv("LEXBRIEF_SITE_NAME", "   ")
    assert structured.site_name() == structured.DEFAULT_SITE_NAME


def test_base_host_reads_only_the_origin():
    assert structured.base_host(f"{BASE}/brief/a.md") == "mohitsbrief.example"
    assert structured.base_host("") == ""
