"""The identifier validator: what it extracts, and what it refuses to claim.

The property the whole project depends on is stated in the module's own docstring — a validator
on one laptop cannot prove a citation is real, only whether the stored sources carry it. So the
tests below split three ways:

* **It must catch invented identifiers** against a real corpus, because that is the failure this
  exists to prevent (₹0, offline, deterministic).
* **It must not invent findings** — an empty corpus yields ``unchecked``, never a blocker, and a
  year is not a section.
* **Regression pins** for the shapes that were once read wrong: a quotation with an apostrophe
  inside it, a provision phrase that ran to the end of its sentence, and a plural provision word.
"""

from __future__ import annotations

from lexbrief.evidence import identifiers as I

STORY = (
    "MUMBAI: A division bench of the Bombay High Court on Tuesday in Rural Machinery Ltd v. "
    "Kiran Steels Pvt Ltd (2024) 3 SCR 456 read Section 37 of the Arbitration and Conciliation "
    "Act, 1996 with Article 226 of the Constitution and directed the refund of 8.7 per cent of "
    "the dues, stating: “The creditor cannot be made to wait for the debtor's convenience.” The "
    "order is at https://www.bombayhighcourt.nic.in/orders/rural-machinery."
)

SOURCE = {
    "article_id": "art_1",
    "title": "Bombay HC order on Rural Machinery Ltd v. Kiran Steels Pvt Ltd",
    "url": "https://www.bombayhighcourt.nic.in/orders/rural-machinery",
    "cleaned_text": STORY,
}


def _corpus(*sources: dict) -> I.Corpus:
    return I.build_corpus(list(sources))


def _finding(check: dict, kind: str, fragment: str = "") -> dict:
    for row in check["findings"]:
        if row["kind"] == kind and (not fragment or fragment.lower() in row["text"].lower()):
            return row
    raise AssertionError(f"no {kind} finding containing {fragment!r}: "
                         f"{[(r['kind'], r['text']) for r in check['findings']]}")


# -- extraction ------------------------------------------------------------


def test_every_hard_identifier_in_a_legal_lead_is_found() -> None:
    found = {identifier.kind for identifier in I.extract(STORY)}
    assert {
        I.KIND_URL,
        I.KIND_CASE,
        I.KIND_REPORT,
        I.KIND_PROVISION,
        I.KIND_LAW,
        I.KIND_QUOTE,
        I.KIND_COURT,
    } == found


def test_extraction_carries_the_parsed_parts_a_check_needs() -> None:
    parts: dict[str, list] = {}
    for identifier in I.extract(STORY):
        if identifier.kind != I.KIND_COURT:
            parts.setdefault(identifier.kind, []).append(identifier.parts)
    assert parts[I.KIND_CASE][0]["petitioner"].startswith("Rural Machinery")
    assert parts[I.KIND_REPORT][0]["reporter"] == "SCR"
    assert parts[I.KIND_REPORT][0]["year"] == "2024"
    assert [row["number"] for row in parts[I.KIND_PROVISION]] == ["37", "226"]
    assert parts[I.KIND_LAW][0]["name"] == "Arbitration and Conciliation Act"
    assert parts[I.KIND_LAW][0]["year"] == "1996"


def test_citation_shapes_the_indian_reports_actually_use() -> None:
    for text in (
        "(2024) 3 SCR 456",
        "[2019] 2 SCC 118",
        "AIR 2019 SC 1234",
        "5 SCC 678",
        "(2021) 1 CLT 900",
    ):
        found = [row for row in I.extract(f"The bench relied on {text} today.")]
        assert [row.kind for row in found] == [I.KIND_REPORT], text


def test_a_quotation_with_an_apostrophe_inside_is_one_quote() -> None:
    # Regression: the closing curly apostrophe in "Unity's" used to end the span, turning a real
    # 90-character quotation into a 13-character one that could never be found in a source.
    text = "“We urge Unity’s board to complete the settlement before the next hearing,” she said."
    quotes = [row for row in I.extract(text) if row.kind == I.KIND_QUOTE]
    assert len(quotes) == 1
    assert "board" in quotes[0].text
    assert "settlement" in quotes[0].text


def test_a_pair_of_plain_apostrophes_is_not_treated_as_a_quotation() -> None:
    text = "The witness said didn't know that they won't appear again before the tribunal."
    assert [row for row in I.extract(text) if row.kind == I.KIND_QUOTE] == []


def test_short_quoted_phrases_are_not_claims_about_verbatim_words() -> None:
    assert [row for row in I.extract('He called it "a very bad day at the office".')] != []
    assert [row for row in I.extract('The court noted "no jurisdiction".')] == []


def test_a_run_of_provision_numbers_is_checked_number_by_number() -> None:
    # Regression: only the first number used to be extracted, so an invented second section in
    # "Sections 302 and 306" passed unseen.
    found = [
        row.parts["number"]
        for row in I.extract("Sections 302 and 306 of the IPC were pressed.")
        if row.kind == I.KIND_PROVISION
    ]
    assert found == ["302", "306"]


def test_plural_provision_words_are_still_provisions() -> None:
    # Regression: a duplicated filter dropped plural words, so "Articles 12 and 14" produced
    # nothing at all.
    kinds = [(row.kind, row.parts.get("word")) for row in I.extract("Articles 12 and 14 apply.")]
    assert [I.KIND_PROVISION, I.KIND_PROVISION] == [kind for kind, _ in kinds]
    assert {word for _, word in kinds} == {"Articles"}


def test_a_provision_phrase_stops_at_the_instrument_not_at_the_sentence() -> None:
    (provision,) = [
        row
        for row in I.extract("Section 14 of the Act applies and cited the Delhi High Court.")
        if row.kind == I.KIND_PROVISION
    ]
    # Regression: the whole tail used to be read as the citation's instrument, which then matched
    # nothing and showed the owner a sentence where a section number should be.
    assert provision.text == "Section 14 of the Act"
    assert provision.parts["law"] == "the Act"


def test_a_provision_phrase_stops_where_the_prose_resumes() -> None:
    provisions = [
        row
        for row in I.extract("Sections 302 and 306 of the IPC were pressed against the accused.")
        if row.kind == I.KIND_PROVISION
    ]
    assert [row.parts["number"] for row in provisions] == ["302", "306"]
    assert {row.parts["law"] for row in provisions} == {"the IPC"}
    assert provisions[1].text == "Sections 306 of the IPC"


def test_a_lone_year_after_a_provision_word_is_not_a_provision() -> None:
    assert [
        row for row in I.extract("The Rules 2015 were notified in 2015.")
        if row.kind == I.KIND_PROVISION
    ] == []
    named = [
        row
        for row in I.extract("Rule 12 of the CGST Rules, 2017 applies.")
        if row.kind == I.KIND_PROVISION
    ]
    assert named and named[0].parts["number"] == "12"


def test_law_names_are_strong_only_when_they_look_like_an_instrument() -> None:
    for text, strong in (
        ("Negotiable Instruments Act, 1881 covers the cheque.", True),
        ("The company follows a strict compensation policy.", False),
        ("Trump Admits Deportation Policy", False),
        ("RERA requires registration.", True),
        ("The Delhi High Court heard the plea.", True),
    ):
        names = [row for row in I.extract(text) if row.kind == I.KIND_LAW]
        assert all(row.strong is strong for row in names), text


def test_a_date_word_is_not_a_statute() -> None:
    assert [
        row for row in I.extract("March Regulations were notified on Tuesday.")
        if row.kind == I.KIND_LAW
    ] == []


def test_the_new_criminal_codes_read_as_instruments() -> None:
    names = [
        row
        for row in I.extract("The Bharatiya Nyaya Sanhita replaced the IPC in 2023.")
        if row.kind == I.KIND_LAW
    ]
    assert any(row.text.endswith("Bharatiya Nyaya Sanhita") for row in names)
    assert all(row.strong for row in names), "an enacted code is a citable instrument"


def test_a_cause_title_is_found_even_when_a_report_citation_follows_it() -> None:
    # Regression: the title used to have to end at punctuation, so the commonest written form —
    # name, then the year in brackets — produced no case finding at all.
    (case,) = [
        row
        for row in I.extract("Rural Machinery Ltd v. Kiran Steels Pvt Ltd (2024) 3 SCR 456 stands.")
        if row.kind == I.KIND_CASE
    ]
    assert case.parts["petitioner"].startswith("Rural Machinery")
    assert case.parts["respondent"].startswith("Kiran")


def test_a_court_is_never_a_blocker() -> None:
    found = [row for row in I.extract("The Supreme Court of India reserved judgment.") if row.kind == I.KIND_COURT]
    assert found and all(row.severity == "review" for row in found)


def test_extraction_deduplicates_and_prefers_the_entry_with_parts() -> None:
    rows = I.extract("Section 43A of the IT Act, Section 43A of the IT Act and the IT Act.")
    texts = [row.text for row in rows]
    assert texts.count("Section 43A of the IT Act") == 1


# -- url form --------------------------------------------------------------


def test_normalise_url_removes_the_noise_a_stored_url_carries() -> None:
    assert I.normalise_url("https://WWW.Example.com/a/") == "https://example.com/a"
    assert I.normalise_url("example.com/x).") == "https://example.com/x"
    assert I.normalise_url("") == ""
    assert I.normalise_url("http://example.com/a?utm_source=x") == "http://example.com/a?utm_source=x"


# -- corpus ----------------------------------------------------------------


def test_an_empty_corpus_checks_nothing_and_blames_nothing() -> None:
    corpus = _corpus()
    assert corpus.empty and corpus.summary()["units"] == 0
    check = I.check_fields({"claim": STORY}, corpus=corpus)
    assert check["verdict"] == I.VERDICT_REVIEW
    assert check["blockers"] == [], "absence of evidence is not evidence of invention"
    assert all(row["status"] == I.STATUS_UNCHECKED for row in check["findings"])
    assert check["unchecked"]


def test_titles_and_urls_count_as_the_corpus() -> None:
    corpus = _corpus({"title": "Rural Machinery Ltd v. Kiran Steels", "cleaned_text": ""})
    assert not corpus.empty
    finding = _finding(
        I.check_fields({"x": "Rural Machinery Ltd v. Kiran Steels"}, corpus=corpus), I.KIND_CASE
    )
    assert finding["status"] == I.STATUS_GROUNDED


def test_citation_rows_feed_the_corpus_too() -> None:
    corpus = I.build_corpus([], [{"url": "https://www.sebi.gov.in/order", "quote": "8.7 per cent"}])
    assert corpus.urls == {"https://sebi.gov.in/order"}, "the www. is normalised away on both sides"
    assert "8.7 per cent" in corpus.folded


# -- grounding -------------------------------------------------------------


def test_the_story_checks_clean_against_its_own_source() -> None:
    check = I.check_fields({"lead": STORY}, corpus=_corpus(SOURCE))
    assert check["verdict"] == I.VERDICT_CLEAN, [
        (row["kind"], row["text"], row["status"]) for row in check["findings"]
    ]
    assert check["blockers"] == []


def test_a_fabricated_url_is_a_blocker() -> None:
    check = I.check_fields(
        {"lead": "Details are at https://www.delhihighcourt.nic.in/orders/ghost-matter."},
        corpus=_corpus(SOURCE),
    )
    assert check["verdict"] == I.VERDICT_BLOCKED
    blocker = _finding(check, I.KIND_URL)
    assert blocker["status"] == I.STATUS_UNMATCHED
    assert blocker["severity"] == "fabrication_risk"
    assert check["blockers"][0]["text"].endswith("ghost-matter")


def test_a_fabricated_case_citation_is_a_blocker() -> None:
    check = I.check_fields(
        {"lead": "In Zenith Alloys Ltd v. Mercury Traders (2031) 9 SCR 999 the court agreed."},
        corpus=_corpus(SOURCE),
    )
    assert check["verdict"] == I.VERDICT_BLOCKED
    assert {row["kind"] for row in check["blockers"]} == {I.KIND_CASE}
    assert _finding(check, I.KIND_CASE)["status"] == I.STATUS_UNMATCHED
    # The reporter is a real one and "9" occurs inside a stored number, so the citation string
    # alone only earns a look — which is the honest reading of a partial match.
    assert _finding(check, I.KIND_REPORT)["status"] == I.STATUS_WEAK


def test_a_fabricated_section_is_a_blocker() -> None:
    check = I.check_fields(
        {"lead": "The bench invoked Section 482 of the Arbitration Act."},
        corpus=_corpus(SOURCE),
    )
    assert _finding(check, I.KIND_PROVISION)["status"] == I.STATUS_UNMATCHED


def test_a_real_section_in_a_different_order_still_matches() -> None:
    check = I.check_fields({"lead": "Section 37 was read alone."}, corpus=_corpus(SOURCE))
    assert _finding(check, I.KIND_PROVISION)["status"] == I.STATUS_GROUNDED


def test_a_quote_that_is_only_a_paraphrase_is_a_warning_not_a_clearance() -> None:
    check = I.check_fields(
        {"lead": "The bench said: “The creditor must not be kept waiting by the debtor.”"},
        corpus=_corpus(SOURCE),
    )
    quote = _finding(check, I.KIND_QUOTE)
    assert quote["status"] in {I.STATUS_WEAK, I.STATUS_UNMATCHED}
    if quote["status"] == I.STATUS_WEAK:
        assert "verbatim" in quote["note"]


def test_a_host_that_was_stored_but_not_this_address_is_weak() -> None:
    check = I.check_fields(
        {"lead": "See https://www.bombayhighcourt.nic.in/static/blank.pdf."},
        corpus=_corpus(SOURCE),
    )
    url = _finding(check, I.KIND_URL)
    assert url["status"] == I.STATUS_WEAK
    assert url["method"] == "host-only"
    assert check["verdict"] == I.VERDICT_REVIEW


def test_a_cause_title_with_only_one_party_is_weak() -> None:
    check = I.check_fields(
        {"lead": "Rural Machinery Ltd v. Anvil Heavy Industries was decided together."},
        corpus=_corpus(SOURCE),
    )
    case = _finding(check, I.KIND_CASE)
    assert case["status"] == I.STATUS_WEAK
    assert case["method"] == "one-party"


def test_a_reported_citation_with_only_its_number_is_weak() -> None:
    check = I.check_fields({"lead": "Reported at (2024) 7 SCR 111."}, corpus=_corpus(SOURCE))
    assert _finding(check, I.KIND_REPORT)["status"] == I.STATUS_WEAK


def test_findings_are_ordered_so_the_owner_reads_the_worst_first() -> None:
    check = I.check_fields(
        {
            "lead": "In Zenith Alloys Ltd v. Mercury Traders the court noted “a very odd "
                    "state of affairs indeed” at https://example.org/nothing.",
        },
        corpus=_corpus(SOURCE),
    )
    statuses = [row["status"] for row in check["findings"]]
    assert statuses == sorted(statuses, key=lambda s: {I.STATUS_UNMATCHED: 0, I.STATUS_WEAK: 1,
                                                       I.STATUS_UNCHECKED: 2, I.STATUS_GROUNDED: 3}[s])


# -- the entry point -------------------------------------------------------


def test_list_fields_are_flattened_and_labelled() -> None:
    check = I.check_fields(
        {"key_points": ["Section 37 of the Arbitration Act", "nothing legal here"]},
        corpus=_corpus(SOURCE),
    )
    origins = {row["origin"] for row in check["findings"]}
    assert "key_points[0]" in origins
    # Each entry is labelled with its index, because a reviewer has to know *which* point to fix.
    assert check["checked_fields"] == ["key_points[0]", "key_points[1]"]


def test_a_weak_law_name_can_warn_but_never_block() -> None:
    check = I.check_fields(
        {"headline": "Aditya Birla Group Announces New Compensation Policy"},
        corpus=_corpus({"title": "Unrelated wire copy", "cleaned_text": "Nothing about policy."}),
    )
    assert check["verdict"] in {I.VERDICT_CLEAN, I.VERDICT_REVIEW}
    assert check["blockers"] == []


def test_check_fields_counts_everything_it_saw() -> None:
    check = I.check_fields({"lead": STORY}, corpus=_corpus(SOURCE))
    assert check["identifiers"] == sum(check["counts"].values())
    assert check["identifiers"] == sum(check["status_counts"].values())
    assert check["corpus"]["units"] == 1


def test_builds_a_corpus_from_sources_when_none_is_passed() -> None:
    check = I.check_fields({"lead": "Section 37 of the Arbitration Act"}, sources=[SOURCE])
    assert check["verdict"] == I.VERDICT_CLEAN
    assert check["corpus"]["chars"] > 0
