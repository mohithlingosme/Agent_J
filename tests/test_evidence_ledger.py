"""The evidence ledger: statuses that are earned, and an owner's word that outranks them.

Two rules are load-bearing here and every test below is about one of them:

1. *A claim may only be as strong as the check that supports it.* :func:`derive_status` is pure,
   so its truth table can be pinned without a database — and the pinned answer is the worst
   evidence in the set, never the best.
2. *The owner's word outranks the machine.* A rationale beginning ``owner:`` survives every
   recomputation, and the recompute says so out loud instead of silently agreeing with itself.

Everything that writes goes through :class:`EvidenceLedger`, so the idempotency of ids is tested
too: a backfill that doubled the ledger on a second run would be worse than no ledger.
"""

from __future__ import annotations

import sqlite3

import pytest

from lexbrief.evidence import identifiers
from lexbrief.evidence.ledger import (
    CITATION_NOT_FOUND,
    CITATION_PARTIAL,
    CITATION_VERIFIED,
    CLAIM_STATUSES,
    CONTEXT,
    CONTRADICTS,
    EXACT_METHODS,
    SUPPORTS,
    STATUS_CONFLICTING,
    STATUS_OUTDATED,
    STATUS_PARTIALLY_VERIFIED,
    STATUS_REQUIRES_HUMAN_REVIEW,
    STATUS_UNVERIFIED,
    STATUS_VERIFIED,
    WEAK_STATUSES,
    EvidenceError,
    EvidenceLedger,
    claim_id_for,
    claim_speaker_from_entry,
    claim_text_from_entry,
    citation_id_for,
    derive_status,
    ledger_totals,
    match_sources,
    strength,
    verify_quote,
)
from lexbrief.storage.repo import connect

NOW = "2026-12-11T09:00:00+00:00"

BODY = (
    "NEW DELHI: A bench of the Delhi High Court on Tuesday in Rural Machinery Ltd v. Kiran "
    "Steels Pvt Ltd (2024) 3 SCR 456 read Section 37 of the Arbitration Act, 1996 and ordered "
    "a refund of 8.7 per cent, saying: \u201cThe creditor cannot be made to wait.\u201d The order is at "
    "https://example.com/orders/rural-machinery."
)


@pytest.fixture()
def conn():
    connection = connect(":memory:")
    yield connection
    connection.close()


@pytest.fixture()
def ledger(conn):
    _seed(conn)
    return EvidenceLedger(conn, now=NOW)


def _seed(
    conn: sqlite3.Connection,
    *,
    item_id: str = "itm_a",
    event_id: str = "evt_a",
    body: str = BODY,
    title: str = "High Court orders refund in Rural Machinery case",
    url: str = "https://example.com/orders/rural-machinery",
) -> None:
    """One event, one stored article behind it, and the content item claims attach to."""
    conn.execute(
        "INSERT INTO events (event_id, domain, title, event_date, article_count, status,"
        " created_at, updated_at) VALUES (?, 'courts', ?, '2026-12-11', 1, 'briefed', ?, ?)",
        (event_id, title, NOW, NOW),
    )
    conn.execute(
        """
        INSERT INTO articles (article_id, source, domain, url, title, cleaned_text,
            content_hash, content_chars, ingested_at, summary, fetched_at, published_at)
        VALUES (?, 'pti', 'courts', ?, ?, ?, ?, ?, ?, ?, ?, '2026-12-11T08:00:00+00:00')
        """,
        (
            f"art_{event_id}",
            url,
            title,
            body,
            f"hash_{event_id}",
            len(body),
            NOW,
            "",
            NOW,
        ),
    )
    conn.execute(
        "INSERT INTO event_sources (event_id, article_id, url, source, title, similarity,"
        " added_at) VALUES (?, ?, ?, 'pti', ?, 0.9, ?)",
        (event_id, f"art_{event_id}", url, title, NOW),
    )
    conn.execute(
        "INSERT INTO content_items (item_id, kind, domain, title, event_id, created_at,"
        " updated_at) VALUES (?, 'brief', 'courts', ?, ?, ?, ?)",
        (item_id, title, event_id, NOW, NOW),
    )
    conn.commit()


def _link(method: str = "exact-text-match", *, support: str = SUPPORTS,
          citation_status: str = CITATION_VERIFIED) -> dict:
    return {"support": support, "method": method,
            "citation_verification_status": citation_status}


# -- the quote-level check -------------------------------------------------


def test_verify_quote_distinguishes_verbatim_from_near_from_absent() -> None:
    assert verify_quote("The creditor cannot be made to wait.", BODY)["status"] == CITATION_VERIFIED
    near = verify_quote("The creditor must not be kept waiting.", BODY)
    assert near["status"] in {CITATION_PARTIAL, CITATION_NOT_FOUND}
    assert verify_quote("quantum tunnelling was observed", BODY)["status"] == CITATION_NOT_FOUND
    assert verify_quote("", BODY)["status"] == "unverified"
    assert verify_quote("anything", "")["status"] == "unverified"


def test_a_verified_quote_shows_the_reader_where_it_came_from() -> None:
    check = verify_quote("The creditor cannot be made to wait.", BODY)
    assert check["method"] == "exact-text-match"
    assert "creditor" in check["snippet"]


def test_quote_checking_folds_case_and_quote_marks_but_not_words() -> None:
    assert verify_quote("THE CREDITOR CANNOT BE MADE TO WAIT", BODY)["status"] == CITATION_VERIFIED
    assert verify_quote("\u201cTHE CREDITOR cannot be made to WAIT.\u201d", BODY)["status"] == (
        CITATION_VERIFIED
    )
    # The enclosing quote marks are not part of the words; a word changed inside them is.
    assert verify_quote("The creditor cannot be made to pay.", BODY)["status"] != CITATION_VERIFIED


# -- matching stored sources (pure, so a dry run can use it) ---------------


def test_match_sources_finds_the_article_that_carries_the_claim() -> None:
    matches = match_sources(
        [{"article_id": "art_1", "url": "https://e.com/a", "title": "t",
          "cleaned_text": BODY}],
        "The creditor cannot be made to wait.",
    )
    assert [m["method"] for m in matches] == ["exact-text-match"]
    assert matches[0]["article_id"] == "art_1"
    assert matches[0]["locator"], "a reader needs to know where in the source to look"


def test_match_sources_is_pure_and_says_nothing_it_did_not_find() -> None:
    assert match_sources([], "anything at all") == []
    assert match_sources([{"title": "unrelated", "cleaned_text": "nothing"}],
                         "the price of crude fell sharply") == []
    assert match_sources([{"title": "x", "cleaned_text": "y"}], "") == []


# -- derive_status: the truth table ----------------------------------------


def test_no_citation_means_unverified_not_something_flattering() -> None:
    status, reason = derive_status("factual", [])
    assert status == STATUS_UNVERIFIED
    assert "no citation" in reason


def test_a_quote_nobody_stored_is_a_human_review_not_a_gap() -> None:
    # The two kinds of "nothing found" are different claims about the world, and this is the
    # one an approval must not walk past.
    status, reason = derive_status(
        "quote", [], corpus_empty=False
    )
    assert status == STATUS_REQUIRES_HUMAN_REVIEW
    assert "model" in reason
    assert derive_status("quote", [], corpus_empty=True)[0] == STATUS_UNVERIFIED
    assert derive_status("factual", [], corpus_empty=False)[0] == STATUS_UNVERIFIED


def test_verbatim_support_with_nothing_loose_is_verified() -> None:
    status, _ = derive_status("factual", [_link()])
    assert status == STATUS_VERIFIED


def test_a_loose_identifier_holds_verified_down_to_partial() -> None:
    findings = [{"status": identifiers.STATUS_WEAK, "severity": "review", "kind": "court"}]
    status, _ = derive_status("factual", [_link()], identifier_findings=findings)
    assert status == STATUS_PARTIALLY_VERIFIED
    clean = [{"status": identifiers.STATUS_GROUNDED, "severity": "fabrication_risk",
              "kind": "url"}]
    assert derive_status("factual", [_link()], identifier_findings=clean)[0] == STATUS_VERIFIED


def test_a_paraphrase_link_never_reaches_verified() -> None:
    status, reason = derive_status(
        "factual", [_link("token-overlap", citation_status=CITATION_PARTIAL)]
    )
    assert status == STATUS_PARTIALLY_VERIFIED
    assert "partial match" in reason
    assert "token-overlap" not in EXACT_METHODS


def test_an_unmatched_hard_identifier_outranks_a_verbatim_quote() -> None:
    findings = [{"status": identifiers.STATUS_UNMATCHED, "severity": "fabrication_risk",
                 "kind": "statutory_provision"}]
    status, reason = derive_status("legal", [_link()], identifier_findings=findings)
    assert status == STATUS_REQUIRES_HUMAN_REVIEW
    assert "statutory_provision" in reason


def test_supporting_and_contradicting_together_is_conflicting() -> None:
    status, reason = derive_status(
        "factual",
        [
            _link(),
            {"support": CONTRADICTS, "method": "exact-text-match",
             "citation_verification_status": CITATION_VERIFIED},
        ],
    )
    assert status == STATUS_CONFLICTING
    assert "disagreement" in reason


def test_a_context_only_link_does_not_support_a_claim() -> None:
    assert derive_status(
        "factual", [{"support": CONTEXT, "method": "exact-text-match"}]
    )[0] == STATUS_UNVERIFIED


def test_an_exception_state_is_held_rather_than_dropped_when_its_link_disappears() -> None:
    status, reason = derive_status("factual", [], current=STATUS_CONFLICTING)
    assert status == STATUS_CONFLICTING
    assert "held as recorded" in reason


def test_a_soft_identifier_cannot_block_a_verified_claim() -> None:
    findings = [{"status": identifiers.STATUS_UNMATCHED, "severity": "review", "kind": "court"}]
    assert derive_status("factual", [_link()], identifier_findings=findings)[0] == STATUS_VERIFIED


def test_strength_orders_the_states_a_reviewer_reads_in() -> None:
    assert strength(STATUS_UNVERIFIED) < strength(STATUS_PARTIALLY_VERIFIED) < strength(
        STATUS_VERIFIED
    )
    assert strength(STATUS_REQUIRES_HUMAN_REVIEW) == -1, "a hold is read before a gap"
    assert strength("nonsense") == 0


# -- writing claims --------------------------------------------------------


def test_add_claim_is_idempotent_and_stable(ledger: EvidenceLedger) -> None:
    first = ledger.add_claim(item_id="itm_a", text="Brent fell below $94.", kind="factual")
    again = ledger.add_claim(item_id="itm_a", text="Brent fell below $94.", kind="factual")
    assert first["created"] is True and again["created"] is False
    assert first["claim_id"] == again["claim_id"] == claim_id_for("itm_a", "factual",
                                                                  "Brent fell below $94.")
    assert ledger.tally["claims"] == 1


def test_claim_ids_ignore_the_punctuation_a_second_pass_would_add() -> None:
    assert claim_id_for("itm_a", "factual", "  Brent fell below $94. ") == claim_id_for(
        "itm_a", "factual", "Brent fell below $94."
    )


def test_the_ledger_refuses_to_invent_a_row_it_cannot_place(ledger: EvidenceLedger) -> None:
    with pytest.raises(EvidenceError):
        ledger.add_claim(item_id="itm_missing", text="Orphan claim.")
    with pytest.raises(EvidenceError):
        ledger.add_claim(item_id="itm_a", text="")
    with pytest.raises(EvidenceError):
        ledger.add_claim(item_id="itm_a", text="x", kind="made-up")
    with pytest.raises(EvidenceError):
        ledger.add_claim(item_id="itm_a", text="x", status="published")
    with pytest.raises(EvidenceError):
        ledger.link(claim_id="clm_nope", citation_id="cit_nope")


def test_context_entries_become_their_sentence_not_their_repr() -> None:
    entry = {"text": "Increased profitability this quarter.", "speaker": "LG Electronics India"}
    assert claim_text_from_entry(entry) == "Increased profitability this quarter."
    assert claim_speaker_from_entry(entry) == "LG Electronics India"
    assert claim_text_from_entry("a plain string") == "a plain string"
    # Regression: the dict used to be str()'d, so the ledger held Python syntax as the quote and
    # every one of those claims failed a check it could not pass.
    assert "{" not in claim_text_from_entry(entry)
    assert claim_text_from_entry({"speaker": "nobody"}) == ""
    assert claim_text_from_entry(None) == ""


# -- citations and links ---------------------------------------------------


def test_a_citation_is_keyed_on_its_normalised_url(ledger: EvidenceLedger) -> None:
    first = ledger.add_citation("https://WWW.Example.com/orders/rural-machinery/")
    second = ledger.add_citation("https://example.com/orders/rural-machinery")
    assert first["created"] is True and second["created"] is False
    assert first["citation_id"] == citation_id_for("example.com/orders/rural-machinery")
    assert ledger.tally["citations"] == 1


def test_a_citation_without_a_url_has_no_identity(ledger: EvidenceLedger) -> None:
    with pytest.raises(EvidenceError):
        ledger.add_citation("   ")


def test_a_citation_carries_the_quote_check_not_a_flattering_default(ledger: EvidenceLedger) -> None:
    good = ledger.add_citation("https://example.com/a", quote="The creditor cannot be made to wait.",
                               source_text=BODY)
    assert good["verification_status"] == CITATION_VERIFIED
    bad = ledger.add_citation("https://example.com/b", quote="invented words entirely",
                              source_text=BODY)
    assert bad["verification_status"] == CITATION_NOT_FOUND
    bare = ledger.add_citation("https://example.com/c")
    assert bare["verification_status"] == "unverified"


def test_relinking_the_same_locator_updates_rather_than_duplicates(ledger: EvidenceLedger) -> None:
    claim = ledger.add_claim(item_id="itm_a", text="Section 37 was read.")["claim_id"]
    citation = ledger.add_citation("https://example.com/orders/rural-machinery")["citation_id"]
    ledger.link(claim_id=claim, citation_id=citation, locator="at the hearing")
    again = ledger.link(claim_id=claim, citation_id=citation, locator="at the hearing",
                        support=CONTRADICTS)
    assert again["created"] is False
    assert len(ledger.links_for(claim)) == 1
    assert ledger.links_for(claim)[0]["support"] == CONTRADICTS
    with pytest.raises(EvidenceError):
        ledger.link(claim_id=claim, citation_id=citation, support="maybe")


# -- verify_claim ----------------------------------------------------------


def test_confidence_is_the_share_of_identifiers_the_sources_carry(
    ledger: EvidenceLedger,
) -> None:
    text = "read Section 37 of the Arbitration Act, 1996"
    claim = ledger.add_claim(item_id="itm_a", text=text, kind="legal")["claim_id"]
    outcome = ledger.verify_claim(claim)
    assert outcome["status"] == STATUS_VERIFIED, outcome["reason"]
    assert outcome["identifiers"]["identifiers"] > 0, "the claim has an identifier to check"
    assert ledger.claim(claim)["confidence"] == pytest.approx(1.0)


def test_a_claim_the_source_carries_becomes_verified_and_gains_its_citation(
    ledger: EvidenceLedger,
) -> None:
    claim = ledger.add_claim(
        item_id="itm_a", text="The creditor cannot be made to wait.", kind="quote"
    )["claim_id"]
    outcome = ledger.verify_claim(claim)
    assert outcome["status"] == STATUS_VERIFIED, outcome["reason"]
    assert outcome["linked"], "the ledger records which stored article carries it"
    assert ledger.links_for(claim)[0]["method"] == "exact-text-match"
    # 0.9, not 1.0: this claim's text carries no identifier to ground, so the confidence
    # reports what was checked rather than the maximum available.
    assert ledger.claim(claim)["confidence"] == pytest.approx(0.9)
    # Idempotent: a second pass finds the same rows rather than a second copy of them.
    before = ledger_totals(ledger.conn)
    ledger.verify_claim(claim)
    assert ledger_totals(ledger.conn) == before


def test_a_claim_with_an_invented_section_is_held_even_when_its_words_are_sourced(
    ledger: EvidenceLedger,
) -> None:
    # The whole point of the two halves: prose can paraphrase a stored article perfectly and
    # still name a provision nobody wrote.
    claim = ledger.add_claim(
        item_id="itm_a",
        text="The creditor cannot be made to wait, per Section 999 of the Arbitration Act, 1996.",
        kind="legal",
    )["claim_id"]
    outcome = ledger.verify_claim(claim)
    assert outcome["status"] == STATUS_REQUIRES_HUMAN_REVIEW
    assert outcome["identifier_verdict"] == identifiers.VERDICT_BLOCKED
    assert any(row["kind"] == "statutory_provision" for row in outcome["identifiers"]["blockers"])


def test_a_claim_is_checked_only_against_its_own_item(ledger: EvidenceLedger) -> None:
    _seed(ledger.conn, item_id="itm_b", event_id="evt_b",
          body="The Senate confirmed the nominee 51-49.", url="https://example.com/other")
    claim = ledger.add_claim(item_id="itm_b", text="The creditor cannot be made to wait.")["claim_id"]
    assert ledger.verify_claim(claim)["status"] == STATUS_UNVERIFIED
    assert ledger.claims_for("itm_a") == []


def test_verify_claim_can_run_without_creating_links(ledger: EvidenceLedger) -> None:
    claim = ledger.add_claim(
        item_id="itm_a", text="The creditor cannot be made to wait.", kind="quote"
    )["claim_id"]
    outcome = ledger.verify_claim(claim, create_links=False)
    assert outcome["status"] == STATUS_REQUIRES_HUMAN_REVIEW
    assert ledger.links_for(claim) == [], "nothing was written"


def test_a_preview_predicts_the_real_pass_exactly(ledger: EvidenceLedger) -> None:
    sources = ledger.sources_for_item("itm_a")
    for text, kind in (
        ("The creditor cannot be made to wait.", "quote"),
        ("Section 37 of the Arbitration Act, 1996 was read.", "legal"),
        ("Section 999 of the Arbitration Act, 1996 was read.", "legal"),
        ("A sentence nobody stored.", "factual"),
    ):
        preview = ledger.preview(kind=kind, text=text, sources=sources)
        claim = ledger.add_claim(item_id="itm_a", text=text, kind=kind)["claim_id"]
        real = ledger.verify_claim(claim)
        assert real["status"] == preview["status"], (text, preview["status"], real["status"])
    assert ledger.claims_for("itm_a"), "the preview itself stored nothing"


def test_a_preview_with_no_sources_writes_nothing(ledger: EvidenceLedger) -> None:
    preview = ledger.preview(kind="factual", text="Anything.", sources=[])
    assert preview["status"] == STATUS_UNVERIFIED
    assert preview["corpus"]["empty"] is True
    assert preview["links"] == []


# -- the owner's word ------------------------------------------------------


def test_a_manual_status_needs_a_reason_and_says_who_gave_it(ledger: EvidenceLedger) -> None:
    claim = ledger.add_claim(item_id="itm_a", text="Brent fell below $94.")["claim_id"]
    with pytest.raises(EvidenceError):
        ledger.set_status(claim, STATUS_VERIFIED, reason="   ")
    outcome = ledger.set_status(claim, STATUS_VERIFIED, reason="Confirmed against the wire copy",
                                actor="mohit")
    assert outcome["manual"] is True and ledger.is_manual(claim)
    rationale = str(ledger.claim(claim)["rationale"])
    assert rationale.startswith("owner:")
    assert rationale.count("owner:") == 1
    assert "mohit" in rationale


def test_a_reason_that_repeats_the_marker_does_not_stack_it(ledger: EvidenceLedger) -> None:
    claim = ledger.add_claim(item_id="itm_a", text="Brent fell below $94.")["claim_id"]
    ledger.set_status(claim, STATUS_VERIFIED, reason="owner: checked by hand")
    ledger.set_status(claim, STATUS_VERIFIED, reason="owner: checked by hand, again")
    rationale = str(ledger.claim(claim)["rationale"])
    assert rationale.count("owner:") == 1, rationale


def test_recompute_leaves_an_owners_decision_alone_and_reports_that_it_did(
    ledger: EvidenceLedger,
) -> None:
    claim = ledger.add_claim(
        item_id="itm_a", text="The creditor cannot be made to wait.", kind="quote"
    )["claim_id"]
    ledger.verify_claim(claim)
    ledger.set_status(claim, STATUS_OUTDATED, reason="The order was stayed in November")
    result = ledger.recompute(item_id="itm_a")
    assert result["held_for_owner"] == [claim]
    assert ledger.claim(claim)["status"] == STATUS_OUTDATED
    assert "owner" in str(ledger.claim(claim)["rationale"])


def test_only_a_person_can_mark_a_claim_outdated(ledger: EvidenceLedger) -> None:
    claim = ledger.add_claim(item_id="itm_a", text="Brent fell below $94.")["claim_id"]
    ledger.verify_claim(claim)
    assert ledger.claim(claim)["status"] != STATUS_OUTDATED, "age is not evidence of being wrong"
    assert ledger.set_outdated(claim, reason="Superseded by the January order")["status"] == (
        STATUS_OUTDATED
    )


def test_recompute_reports_what_moved(ledger: EvidenceLedger) -> None:
    ledger.add_claim(item_id="itm_a", text="The creditor cannot be made to wait.", kind="quote")
    result = ledger.recompute(item_id="itm_a")
    assert result["claims"] == 1
    assert result["moved"] == {f"{STATUS_UNVERIFIED} → {STATUS_VERIFIED}": 1}
    assert result["totals"][STATUS_VERIFIED] == 1


# -- reading the ledger back ----------------------------------------------


def test_the_summary_separates_material_claims_from_admitted_uncertainty(
    ledger: EvidenceLedger,
) -> None:
    ledger.add_claim(item_id="itm_a", text="The creditor cannot be made to wait.", kind="quote")
    ledger.add_claim(item_id="itm_a", text="It may be appealed.", kind="uncertain")
    ledger.recompute(item_id="itm_a")
    summary = ledger.summary("itm_a")
    assert summary["claims"] == 2 and summary["material"] == 1
    assert summary["verified"] == 1
    assert summary["unverified_material"] == 0, "an uncertainty is not a gap in the record"
    assert summary["citations"] == 1 and summary["links"] == 1
    assert [row["kind"] for row in ledger.material_claims("itm_a")] == ["quote"]


def test_weak_claims_are_ordered_so_the_hold_is_read_first(ledger: EvidenceLedger) -> None:
    ledger.add_claim(item_id="itm_a", text="The creditor cannot be made to wait.", kind="quote")
    # A section number the stored sources never mention: the words may be nobody's, but the
    # identifier is what pulls this claim to the top of the list a reviewer reads.
    hold = ledger.add_claim(item_id="itm_a", text="Section 999 was invoked.", kind="legal")["claim_id"]
    ledger.add_claim(item_id="itm_a", text="The bench heard the matter in August.", kind="factual")
    result = ledger.recompute(item_id="itm_a")
    assert result["claims"] == 3
    assert ledger.claim(hold)["status"] == STATUS_REQUIRES_HUMAN_REVIEW
    weak = ledger.weak_claims("itm_a")
    statuses = [str(row["status"]) for row in weak]
    assert statuses[0] == STATUS_REQUIRES_HUMAN_REVIEW
    assert STATUS_VERIFIED not in statuses, "a verified claim is not something to look at"
    assert statuses == sorted(statuses, key=strength)


def test_an_outdated_claim_is_still_a_claim_someone_has_to_look_at(ledger: EvidenceLedger) -> None:
    """The list a reviewer reads is the same set the panel counts as weak (#125).

    ``outdated`` was the one status the studio page tallied as weak that :meth:`weak_claims`
    filtered out, so a piece holding a stale quote reported "1 weak" over an empty table. It belongs
    with the other two exception states, which is what :func:`strength` already says: a claim the
    ledger still asserts, from material it has stopped trusting, is worse than one never checked.
    """
    stale = ledger.add_claim(
        item_id="itm_a", text="The petition was filed in 2021.", kind="factual"
    )["claim_id"]
    ledger.set_status(stale, STATUS_OUTDATED, reason="the filing has since been amended")
    assert ledger.claim(stale)["status"] == STATUS_OUTDATED
    assert [str(row["claim_id"]) for row in ledger.weak_claims("itm_a")] == [stale]
    assert strength(STATUS_OUTDATED) == strength(STATUS_CONFLICTING) < strength(STATUS_UNVERIFIED)
    assert set(WEAK_STATUSES) == set(CLAIM_STATUSES) - {STATUS_VERIFIED}


def test_ledger_totals_count_every_row(ledger: EvidenceLedger) -> None:
    ledger.add_claim(item_id="itm_a", text="The creditor cannot be made to wait.", kind="quote")
    ledger.verify_claim(claim_id_for("itm_a", "quote",
                                     "The creditor cannot be made to wait."))
    totals = ledger_totals(ledger.conn)
    assert totals == {"claims": 1, "citations": 1, "links": 1}
    # Totals are a count of rows, not a judgement: how strong they are is the item's own story.
    assert ledger.counts("itm_a") == {STATUS_VERIFIED: 1}
