"""On-page SEO fields, built from the words already in the brief.

Everything in :mod:`lexbrief.seo.onpage` is pure, so these tests pass dicts and strings and never
open a database. The behaviour worth defending is narrow and specific:

* a headline is never rewritten to fit a budget — it ships whole and the miss is reported;
* a byte or character budget is judged and stated, with its basis named as a proxy;
* a focus term is a count of *this page's* text and the record says so;
* a record built without the exported file does not claim the file has no links.
"""

from __future__ import annotations

import json

import pytest

from lexbrief.seo import onpage

HEADLINE = "Bombay High Court Upholds Arbitral Award Under Section 37"
LEAD = (
    "A division bench of the Bombay High Court refused to set aside the award, reading Section 37"
    " of the Arbitration and Conciliation Act, 1996."
)
BODY = (
    "## What happened\n\n"
    "The bench held the tribunal was not guilty of misconduct. Meridian Ships Ltd had argued the "
    "award was patently illegal.\n\n"
    "![Chart of the award](award-chart.png)\n\n"
    "See also [the earlier order](2026-11-01-earlier-order-brf_old.md) and "
    "[the order online](https://example.com/orders/meridian-ships).\n"
)
BRIEF = {
    "brief_id": "brf_r",
    "headline": HEADLINE,
    "lead": LEAD,
    "what_happened": "The bench refused to set aside the award.",
    "body": BODY,
    "why_it_matters": "Section 37 challenges rarely succeed after the 2015 amendment.",
    "key_points_json": json.dumps(
        ["The Bombay High Court heard Meridian Ships Ltd.", "No costs were awarded."]
    ),
    "caveats_json": "[]",
    "domain": "courts",
}
SOURCES = [
    {"url": "https://example.com/orders/meridian-ships", "source": "pti", "title": "Order copy"},
    {"url": "", "source": "livelaw", "title": "No url here"},
]


def _record(**overrides):
    kwargs = {
        "brief_id": "brf_r",
        "brief": BRIEF,
        "base_url": "https://mohitsbrief.example",
        "filename": "2026-11-07-bombay-brf_r.md",
        "markdown": BODY,
        "sources": SOURCES,
        "now": "2026-12-12T09:00:00+00:00",
    }
    kwargs.update(overrides)
    return onpage.build(**kwargs)


# -- budgets ---------------------------------------------------------------


def test_a_budget_reports_characters_bytes_and_says_its_basis():
    measured = onpage.measure("Section 37 challenge", budget=60)
    assert measured["chars"] == 20
    assert measured["bytes"] == 20
    assert measured["within_budget"] is True
    # The basis is part of the value, not a comment: 60 characters is a proxy for the pixel width
    # a search result actually truncates at, and nothing here can measure that offline.
    assert measured["basis"] == "character proxy"


def test_a_multi_word_headline_is_never_cut_to_fit():
    long = {"headline": "Tamil Nadu Discontinues High-Level Committee on Union-State Relations"}
    title = onpage.title_tag(long)
    assert title["text"] == long["headline"], "the headline is the owner's sentence, not ours"
    assert title["within_budget"] is False
    assert title["how"] == "over_budget"


def test_a_missing_headline_is_reported_as_missing_rather_than_filled_in():
    title = onpage.title_tag({"headline": "   "})
    assert title["how"] == "missing"
    assert title["text"] == "Untitled brief", "a placeholder for display, never for storage"
    findings = onpage.audit_of({"title_tag": title, "meta_description": {"text": "x", "from": "lead"}})
    assert any(
        f["code"] == onpage.CHECK_TITLE_BUDGET and f["severity"] == onpage.SEVERITY_BLOCKER
        for f in findings
    )


def test_fit_prefers_a_real_boundary_and_reports_which_one_it_used():
    text = "The bench refused to set aside the award. It cited the 2015 amendment instead."
    value, how = onpage.fit(text, 60)
    assert how == "trimmed", "a sentence end was available inside the budget"
    assert value == "The bench refused to set aside the award"
    assert not value.endswith(" ")
    assert "2015" not in value, "the cut happened at a sentence end"

    value, how = onpage.fit("alpha beta gamma delta epsilon zeta eta theta", 20)
    assert how == "truncated"
    assert value == "alpha beta gamma"


def test_fit_never_returns_a_half_word():
    value, how = onpage.fit("extraordinary claims require extraordinary evidence", 20)
    assert not value.endswith(("x", "rdina"))
    assert value in ("extraordinary", "extraordinary claims")
    assert how == "truncated"


# -- the description -------------------------------------------------------


def test_the_description_comes_from_the_lead_when_there_is_one():
    record = _record(markdown="")
    description = record["meta_description"]
    assert description["from"] == "lead"
    assert description["within_budget"] is True
    assert description["text"].startswith("A division bench")


def test_a_brief_with_no_lead_falls_back_and_says_so():
    brief = {k: v for k, v in BRIEF.items() if k != "lead"}
    record = _record(brief=brief, markdown="")
    assert record["meta_description"]["from"] == "what_happened"
    finding = next(
        f for f in record["checks"] if f["code"] == onpage.CHECK_DESCRIPTION_SOURCE
    )
    assert "what_happened" in finding["message"], "a fallback is a fact about the draft"
    assert finding["severity"] == onpage.SEVERITY_INFO, "the field it fell back to is still factual"

    brief = {"headline": "Bombay High Court Upholds Award", "body": LEAD}
    record = _record(brief=brief, markdown="")
    finding = next(
        f for f in onpage.audit_of(record) if f["code"] == onpage.CHECK_DESCRIPTION_SOURCE
    )
    assert finding["severity"] == onpage.SEVERITY_WARNING, "assembling from the body reads worse"


def test_markdown_syntax_does_not_leak_into_the_description():
    brief = {
        "headline": "A **bold** headline",
        "lead": "The court said `[see the order](https://example.com/x)` and upheld `the award`.",
    }
    record = _record(brief=brief, markdown="")
    text = record["meta_description"]["text"]
    assert "**" not in text and "`" not in text
    assert "https://example.com/x" not in text
    assert "see the order" in text


# -- focus terms -----------------------------------------------------------


def test_focus_terms_are_phrases_counted_in_the_page():
    terms = onpage.focus_terms(BRIEF)
    by_term = {row["term"]: row for row in terms}
    assert "Bombay High Court" in by_term, "a capitalised run is what someone would search"
    bombay = by_term["Bombay High Court"]
    assert bombay["kind"] == "phrase"
    body = onpage.body_of(BRIEF, include_headline=False)
    assert bombay["occurrences"] == 2
    assert bombay["occurrences"] == body.count("Bombay High Court"), "counted in this page, nowhere else"
    assert bombay["measured_on"] == "this page"
    assert all(row["occurrences"] >= 1 for row in terms)


def test_a_name_keeps_its_lowercase_connective():
    brief = {
        "headline": "Award upheld",
        "lead": "The bench read Section 37 of the Arbitration and Conciliation Act, 1996.",
    }
    terms = {row["term"] for row in onpage.focus_terms(brief)}
    assert "Arbitration and Conciliation Act" in terms, "cutting at 'and' yields a fragment"
    assert "Conciliation Act" not in terms


def test_a_connective_does_not_fuse_two_separate_entities():
    brief = {
        "headline": "Two bodies",
        "lead": "The High-Level Committee and the State Law Commission disagreed on the point.",
    }
    terms = {row["term"] for row in onpage.focus_terms(brief)}
    assert "High-Level Committee" in terms
    assert "State Law Commission" in terms
    assert not any(" and " in term for term in terms), (
        "the next capital came after 'the', so the run had to stop"
    )


def test_a_run_of_capitals_cannot_cross_a_sentence_end():
    brief = {
        "headline": "Committee wound up",
        "lead": "The Tamil Nadu government dissolved the High-Level Committee. This Ends a channel.",
    }
    terms = {row["term"] for row in onpage.focus_terms(brief)}
    assert "High-Level Committee" in terms
    assert not any(" This" in term for term in terms), "the full stop has to be respected"
    assert not any("This Ends a channel" == term for term in terms)


def test_the_headline_is_not_counted_as_an_entity():
    brief = {
        "headline": "MakeMyTrip Secures Sebi Approval for India Subsidiary's IPO",
        "lead": "The securities regulator cleared the listing.",
    }
    terms = {row["term"] for row in onpage.focus_terms(brief)}
    assert "MakeMyTrip Secures Sebi Approval for India Subsidiary's IPO" not in terms


def test_no_focus_term_carries_a_search_volume_field():
    terms = onpage.focus_terms(BRIEF)
    for row in terms:
        assert set(row) == {"term", "kind", "occurrences", "in_headline", "measured_on"}
        assert "volume" not in row and "difficulty" not in row and "cpc" not in row


def test_a_term_appearing_once_in_a_phrase_is_not_double_counted_as_a_word():
    brief = {"headline": "Regulator", "lead": "The SEBI order landed on Monday.", "body": ""}
    terms = {row["term"]: row for row in onpage.focus_terms(brief)}
    assert "sebi" not in terms, "the phrase already carries the word"


def test_focus_terms_are_deterministic_and_capped():
    assert onpage.focus_terms(BRIEF) == onpage.focus_terms(BRIEF)
    assert len(onpage.focus_terms(BRIEF)) <= onpage.FOCUS_TERMS_MAX


# -- structure, links, images ---------------------------------------------


def test_headings_keep_document_order_and_level():
    headings = onpage.extract_headings("# A\n\ntext\n\n## B\n\n### C\n")
    assert [(h["level"], h["text"]) for h in headings] == [(1, "A"), (2, "B"), (3, "C")]


def test_a_heading_inside_a_code_fence_is_not_a_heading():
    headings = onpage.extract_headings("```\n# not a heading\n```\n\n## real\n")
    assert [h["text"] for h in headings] == ["real"]


def test_links_are_typed_and_carried_their_line():
    links = onpage.extract_links("see [a](https://x.test/1) and [b](other.md) and [c](#frag)\n")
    assert [row["kind"] for row in links] == ["external", "internal", "fragment"]
    assert links[0]["line"] == 1
    assert links[0]["url"] == "https://x.test/1"


def test_an_image_without_alt_is_listed_and_one_with_it_is_not():
    markup = "![ ](a.png)\n![done](b.png)\n![](c.png)\n"
    missing = onpage.images_without_alt(markup)
    assert [row["url"] for row in missing] == ["a.png", "c.png"]
    assert missing[0]["line"] == 1


# -- the record ------------------------------------------------------------


def test_a_record_built_from_a_row_does_not_invent_link_findings():
    record = _record(markdown="")
    assert record["file_read"] is False
    codes = {f["code"] for f in record["checks"]}
    assert onpage.CHECK_INTERNAL_LINKS not in codes
    assert onpage.CHECK_OUTBOUND_SOURCES not in codes, "no file read means no evidence about links"
    # The planned outbound links still come from the source rows, tagged as a plan.
    assert record["outbound_links"][0]["from"] == "source record"


def test_a_record_read_from_the_file_reports_what_the_file_says():
    record = _record()
    assert record["file_read"] is True
    assert [row["url"] for row in record["internal_links"]] == [
        "2026-11-01-earlier-order-brf_old.md"
    ]
    assert [row["url"] for row in record["image_links"]] == ["award-chart.png"], (
        "an asset is not a link a reader follows"
    )
    assert "https://example.com/orders/meridian-ships" in {
        row["url"] for row in record["outbound_links"]
    }
    assert record["images_missing_alt"] == [], "the fixture image carries alt text"
    codes = {f["code"] for f in record["checks"]}
    assert onpage.CHECK_IMAGE_ALT not in codes


def test_an_image_without_alt_reaches_the_record_as_a_finding():
    markup = "![](award-chart.png)\n\n# Award upheld\n\n[earlier](other.md)\n"
    record = _record(markdown=markup)
    assert record["images_missing_alt"] == [{"url": "award-chart.png", "line": 1}]
    finding = next(f for f in record["checks"] if f["code"] == onpage.CHECK_IMAGE_ALT)
    assert finding["severity"] == onpage.SEVERITY_WARNING


def test_an_image_does_not_on_its_own_satisfy_the_internal_link_check():
    markup = "![Chart of the award](award-chart.png)\n\n## What happened\n\nNothing to click.\n"
    record = _record(markdown=markup)
    assert record["internal_links"] == []
    assert record["image_links"], "the asset is still reported, just not as a link"
    assert onpage.CHECK_INTERNAL_LINKS in {f["code"] for f in record["checks"]}


def test_the_slug_matches_the_one_the_item_store_would_have_chosen():
    from lexbrief.content.items import slugify

    record = _record(brief={**BRIEF, "slug": ""})
    assert record["slug"] == slugify(HEADLINE, limit=onpage.SLUG_BUDGET_CHARS)
    assert len(record["slug"]) <= onpage.SLUG_BUDGET_CHARS


def test_a_stored_item_slug_wins_over_a_rederived_one():
    record = _record(brief={**BRIEF, "slug": "committee-on-union-state-relations"})
    assert record["slug"] == "committee-on-union-state-relations"


def test_the_canonical_url_is_the_one_the_feed_uses():
    record = _record()
    assert record["canonical_url"] == (
        "https://mohitsbrief.example/brief/2026-11-07-bombay-brf_r.md"
    )
    assert _record(base_url="")["canonical_url"] == ""


def test_a_relative_canonical_is_a_blocker():
    record = _record()
    record["canonical_url"] = "/brief/x.md"
    findings = onpage.audit_of(record)
    blocker = next(f for f in findings if f["code"] == onpage.CHECK_CANONICAL)
    assert blocker["severity"] == onpage.SEVERITY_BLOCKER


def test_a_sourceless_page_is_flagged_because_exports_always_have_sources():
    record = _record(markdown="## What happened\n\nNothing linked here.\n", sources=[])
    assert record["outbound_links"] == []
    assert onpage.CHECK_OUTBOUND_SOURCES in {f["code"] for f in record["checks"]}


def test_a_page_too_short_to_carry_its_claim_is_warned_about():
    record = _record(brief={"headline": "Brief", "lead": "One sentence only."}, markdown="")
    assert onpage.CHECK_THIN in {f["code"] for f in record["checks"]}


def test_the_score_counts_blockers_harder_than_warnings():
    blocker = [{"severity": onpage.SEVERITY_BLOCKER}]
    warning = [{"severity": onpage.SEVERITY_WARNING}]
    assert onpage.score_of(blocker) == 80
    assert onpage.score_of(warning) == 95
    assert onpage.score_of([{"severity": onpage.SEVERITY_INFO}]) == 100
    assert onpage.score_of([]) == 100
    assert onpage.score_of(blocker * 6) == 0, "it bottoms out rather than going negative"


def test_a_record_is_self_consistent_and_carries_the_not_connected_flags():
    record = _record()
    assert record["keyword_data"] == "not_connected"
    assert record["ranking_data"] == "not_connected"
    assert record["measured_with"] == "local-deterministic"
    assert record["score"] == onpage.score_of(record["checks"])
    assert record["counts"]["blockers"] == sum(
        1 for f in record["checks"] if f["severity"] == onpage.SEVERITY_BLOCKER
    )


def test_every_finding_names_a_code_a_severity_and_a_readable_message():
    record = _record(
        brief={"headline": "x" * 90, "lead": "", "what_happened": "", "body": ""},
        markdown="",
    )
    assert record["checks"], "this input is deliberately bad"
    for finding in record["checks"]:
        assert finding["code"] and finding["severity"] and len(finding["message"]) > 10
        assert finding["severity"] in ("blocker", "warning", "info")


def test_finding_codes_can_be_counted_without_string_matching():
    counts = onpage.findings_by_code(
        [
            {"code": "a", "severity": "warning"},
            {"code": "a", "severity": "warning"},
            {"code": "b", "severity": "info"},
        ]
    )
    assert counts == {"a": 2, "b": 1}
    assert list(counts) == sorted(counts)


@pytest.mark.parametrize("value", [None, "", "   ", 0, [], {}])
def test_empty_input_produces_a_record_rather_than_an_exception(value):
    record = _record(brief=value if isinstance(value, dict) else {}, markdown="")
    assert record["slug"]
    assert record["title_tag"]["text"] in ("Untitled brief", "0")
