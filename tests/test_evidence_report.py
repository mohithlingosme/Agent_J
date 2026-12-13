"""The verification report and the approval gate that reads it.

The report is the last thing standing between this system and a published fabrication, so the
tests here are less about formatting than about *which findings are allowed to stop an approval*:

* an identifier the stored sources do not carry blocks, and says so as ``fabrication_risk``;
* a material claim the ledger has not verified blocks as ``unverified_claims`` — a different
  question, asked in a different sentence;
* an empty ledger, an empty corpus and a loosely-matched identifier do **not** block, because
  each is a gap in the record rather than a claim about the world, and a report that cries wolf
  gets switched off.

A report is also stored, so the round-trip is tested: what a panel reads back months later has to
be the numbers the owner was shown, decoded under the keys the reader asked for.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from lexbrief.evidence import identifiers
from lexbrief.evidence.ledger import (
    STATUS_CONFLICTING,
    STATUS_OUTDATED,
    STATUS_PARTIALLY_VERIFIED,
    STATUS_REQUIRES_HUMAN_REVIEW,
    STATUS_UNVERIFIED,
    STATUS_VERIFIED,
    EvidenceLedger,
)
from lexbrief.evidence.report import (
    FIELD_ORDER,
    GATE_UNVERIFIED_STATUSES,
    approval_gate,
    build_report,
    latest_report,
    piece_fields,
    render_markdown,
    report_for_brief,
    report_for_item,
    store_report,
)
from lexbrief.storage.repo import connect

NOW = "2026-12-11T09:00:00+00:00"
URL = "https://example.com/orders/meridian-ships"

SOURCE = (
    "MUMBAI: A division bench of the Bombay High Court on Monday in Meridian Ships Ltd v. Port of "
    "Mumbai Trust (2024) 3 SCR 456 read Section 37 of the Arbitration and Conciliation Act, 1996 "
    "and refused to set aside the award, saying: \u201cThe tribunal was not guilty of misconduct.\u201d "
    f"A copy of the order is at {URL}."
)

CLEAN_LEAD = (
    "The Bombay High Court refused to interfere with an award in Meridian Ships Ltd v. Port of"
    " Mumbai Trust (2024) 3 SCR 456, reading Section 37 of the Arbitration and Conciliation Act,"
    " 1996."
)
FABRICATED_LEAD = (
    "The Bombay High Court refused to interfere with an award in Vodafone Satellite Ltd v."
    " Indian Railways Finance Corp (2031) 9 SCR 999, reading Section 99 of the Arbitration and"
    " Conciliation Act, 1996."
)


def _seed(
    conn: sqlite3.Connection,
    *,
    lead: str = CLEAN_LEAD,
    body: str = "The award was upheld and no costs were awarded.",
    with_source: bool = True,
    with_item: bool = True,
) -> None:
    """One event, one stored article, the brief written from it, and the item they share."""
    conn.execute(
        "INSERT INTO events (event_id, domain, title, event_date, article_count, status,"
        " created_at, updated_at) VALUES ('evt_r', 'courts', 'High Court upholds award',"
        " '2026-12-11', 1, 'briefed', ?, ?)",
        (NOW, NOW),
    )
    if with_source:
        conn.execute(
            "INSERT INTO articles (article_id, source, domain, url, title, cleaned_text,"
            " content_hash, content_chars, ingested_at, summary, fetched_at, published_at)"
            " VALUES ('art_r', 'pti', 'courts', ?, ?, ?, 'hash_r', ?, ?, '', ?, ?)",
            (URL, "Bombay HC upholds arbitral award", SOURCE, len(SOURCE), NOW, NOW,
             "2026-12-11T08:00:00+00:00"),
        )
        conn.execute(
            "INSERT INTO event_sources (event_id, article_id, url, source, title, similarity,"
            " added_at) VALUES ('evt_r', 'art_r', ?, 'pti', ?, 0.9, ?)",
            (URL, "Bombay HC upholds arbitral award", NOW),
        )
    conn.execute(
        """
        INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, headline, lead,
            what_happened, body, why_it_matters, key_points_json, caveats_json, created_at,
            updated_at)
        VALUES ('brf_r', 'evt_r', 'deepseek-r1:latest', 'brief-v3', 'ok', ?, ?, ?, ?, ?, ?, ?,
            ?, ?)
        """,
        (
            "High Court upholds award in Meridian Ships case",
            lead,
            f"\u201cThe tribunal was not guilty of misconduct,\u201d the bench said, per {URL}.",
            body,
            "Why it matters for arbitrators.",
            '["The bench read Section 37"]',
            '["Only one source was stored"]',
            NOW,
            NOW,
        ),
    )
    if with_item:
        conn.execute(
            "INSERT INTO content_items (item_id, kind, domain, title, state, event_id, brief_id,"
            " created_at, updated_at) VALUES ('itm_r', 'brief', 'courts', ?, 'verified', 'evt_r',"
            " 'brf_r', ?, ?)",
            ("High Court upholds award in Meridian Ships case", NOW, NOW),
        )
    conn.commit()


@pytest.fixture()
def conn():
    connection = connect(":memory:")
    yield connection
    connection.close()


@pytest.fixture()
def seeded(conn):
    """The clean brief, with the quotation it carries entered and verified in the ledger."""
    _seed(conn)
    store = EvidenceLedger(conn, now=NOW)
    claim = store.add_claim(
        item_id="itm_r", kind="quote", text="The tribunal was not guilty of misconduct."
    )["claim_id"]
    store.verify_claim(claim)
    return store


def _report(conn: sqlite3.Connection, **kwargs) -> dict:
    return build_report(conn, ledger=EvidenceLedger(conn, now=NOW), **kwargs)


# -- piece_fields ----------------------------------------------------------


def test_piece_fields_reads_the_prose_a_reviewer_sees(conn) -> None:
    _seed(conn)
    row = dict(conn.execute("SELECT * FROM briefs WHERE brief_id = 'brf_r'").fetchone())
    fields = piece_fields(row)
    assert set(fields) == {key for key, _ in FIELD_ORDER} | {"Key points", "Caveats"}
    assert fields["Key points"] == ["The bench read Section 37"]
    assert fields["Caveats"] == ["Only one source was stored"]
    assert fields["lead"] == CLEAN_LEAD


def test_piece_fields_survives_the_json_a_model_actually_wrote() -> None:
    assert piece_fields({"key_points_json": '"a bare string"'})["Key points"] == ["a bare string"]
    assert piece_fields({"key_points_json": "not json at all"})["Key points"] == []
    assert piece_fields({})["Key points"] == [] and piece_fields({})["headline"] == ""
    # An empty entry is not a key point worth a line of the report.
    assert piece_fields({"caveats_json": '["", "  ", "real"]'})["Caveats"] == ["real"]


# -- approval_gate: the truth table ---------------------------------------


def test_an_ungrounded_identifier_refuses_approval_as_fabrication_risk() -> None:
    gate = approval_gate(
        check_verdict=identifiers.VERDICT_BLOCKED,
        blockers=[{"kind": "case_name"}, {"kind": "statutory_provision"}],
        material_status_counts={STATUS_VERIFIED: 4},
    )
    assert gate["ready_for_approval"] is False
    assert gate["override_for"] == "fabrication_risk"
    # The kinds are named, because "2 identifiers" alone does not tell an owner what to go read.
    assert "case_name, statutory_provision" in gate["reason"]
    assert "override" in gate["reason"]


def test_a_weak_identifier_is_a_warning_and_not_a_gate() -> None:
    gate = approval_gate(
        check_verdict=identifiers.VERDICT_REVIEW, blockers=[],
        material_status_counts={STATUS_VERIFIED: 2},
    )
    assert gate["ready_for_approval"] is True


def test_unverified_material_claims_refuse_approval_as_a_separate_reason() -> None:
    gate = approval_gate(
        check_verdict=identifiers.VERDICT_CLEAN, blockers=[],
        material_status_counts={
            STATUS_UNVERIFIED: 2, STATUS_CONFLICTING: 1, STATUS_VERIFIED: 5
        },
    )
    assert gate["ready_for_approval"] is False
    assert gate["override_for"] == "unverified_claims"
    assert "3 of 8 material claim(s)" in gate["reason"]
    assert gate["reason"].index("2 unverified") < gate["reason"].index("1 conflicting"), (
        "the breakdown is ordered by how much of it there is, not alphabetically"
    )


def test_an_empty_ledger_warns_but_does_not_refuse() -> None:
    gate = approval_gate(
        check_verdict=identifiers.VERDICT_CLEAN, blockers=[], material_status_counts={}
    )
    assert gate["ready_for_approval"] is True
    assert gate["override_for"] == ""
    assert "nothing here has been checked" in gate["reason"]


def test_not_consulting_the_ledger_is_not_the_same_as_an_empty_one() -> None:
    # ``None`` means "this check looked only at identifiers": the gate must not invent a claim
    # verdict for a ledger it never read.
    gate = approval_gate(
        check_verdict=identifiers.VERDICT_CLEAN, blockers=[], material_status_counts=None
    )
    assert gate["ready_for_approval"] is True
    assert "identifier" in gate["reason"]
    assert approval_gate(
        check_verdict=identifiers.VERDICT_BLOCKED, blockers=[{"kind": "url"}],
        material_status_counts=None,
    )["override_for"] == "fabrication_risk"


def test_a_loosely_matched_source_does_not_demand_an_override() -> None:
    # Deliberate: partially_verified means the words are in a stored source and only an
    # identifier matched loosely. Making that an override every time would train the owner to
    # type a reason without reading it.
    assert "partially_verified" not in GATE_UNVERIFIED_STATUSES
    assert approval_gate(
        check_verdict=identifiers.VERDICT_CLEAN, blockers=[],
        material_status_counts={STATUS_PARTIALLY_VERIFIED: 3},
    )["ready_for_approval"] is True
    for status in (
        STATUS_UNVERIFIED, STATUS_CONFLICTING, STATUS_OUTDATED, STATUS_REQUIRES_HUMAN_REVIEW
    ):
        assert approval_gate(
            check_verdict=identifiers.VERDICT_CLEAN, blockers=[],
            material_status_counts={status: 1},
        )["ready_for_approval"] is False


def test_fabrication_is_the_reason_reported_when_both_halves_fail() -> None:
    # The two failures ask the owner for different work, and the one that says "go check the
    # identifier" outranks the one that says "go check the claim".
    gate = approval_gate(
        check_verdict=identifiers.VERDICT_BLOCKED, blockers=[{"kind": "quote"}],
        material_status_counts={STATUS_UNVERIFIED: 3},
    )
    assert gate["override_for"] == "fabrication_risk"


# -- build_report ---------------------------------------------------------


def test_a_piece_the_sources_carry_is_ready_for_approval(seeded) -> None:
    report = _report(seeded.conn, item_id="itm_r")
    assert report["verdict"] == identifiers.VERDICT_REVIEW, "one quotation matched loosely"
    assert report["blockers"] == []
    assert report["ready_for_approval"] is True
    assert report["override_for"] == ""
    assert report["material_status_counts"] == {STATUS_VERIFIED: 1}
    assert report["identifiers"]["status_counts"]["grounded"] >= 5
    assert report["ledger"]["claims"] == 1
    assert report["corpus"]["empty"] is False
    assert report["sources"][0]["article_id"] == "art_r"


def test_a_cause_title_nobody_stored_blocks_the_approval_and_names_the_kind(conn) -> None:
    _seed(conn, lead=FABRICATED_LEAD)
    report = _report(conn, item_id="itm_r")
    assert {row["kind"] for row in report["blockers"]} == {
        identifiers.KIND_CASE, identifiers.KIND_PROVISION
    }
    assert report["verdict"] == identifiers.VERDICT_BLOCKED
    assert report["ready_for_approval"] is False
    assert report["override_for"] == "fabrication_risk"
    # The reporter citation is *near* a real one, so it warns: the reporter and some numbers
    # exist, the pairing does not. A wall of blockers would bury the two that matter.
    assert any(
        row["kind"] == identifiers.KIND_REPORT and row["status"] == identifiers.STATUS_WEAK
        for row in report["warnings"]
    )
    assert all("is not in the stored sources" in row["message"] for row in report["blockers"])


def test_the_body_field_is_deliberately_not_reported(conn) -> None:
    # In this build ``body`` duplicates ``what_happened``; reporting both would double every
    # finding without adding a thing for the owner to look at.
    _seed(conn, body="In Vodafone Satellite Ltd v. Indian Railways Finance Corp (2031) 9 SCR 999.")
    report = _report(conn, item_id="itm_r")
    assert "body" not in report["identifiers"]["checked_fields"]
    assert report["blockers"] == []


def test_a_brief_id_and_an_item_id_reach_the_same_report(seeded) -> None:
    by_item = _report(seeded.conn, item_id="itm_r")
    by_brief = _report(seeded.conn, brief_id="brf_r")
    assert by_brief["brief_id"] == by_item["brief_id"] == "brf_r"
    assert by_brief["item_id"] == by_item["item_id"] == "itm_r"
    assert by_brief["report_id"] == by_item["report_id"]


def test_an_unverified_claim_refuses_without_bearding_as_a_fabrication(conn) -> None:
    _seed(conn)
    store = EvidenceLedger(conn, now=NOW)
    claim = store.add_claim(
        item_id="itm_r", kind="factual", text="The court heard the matter for four hours."
    )["claim_id"]
    store.verify_claim(claim)
    report = build_report(conn, item_id="itm_r", ledger=store)
    assert report["material_status_counts"] == {STATUS_UNVERIFIED: 1}
    assert report["ready_for_approval"] is False
    assert report["override_for"] == "unverified_claims"
    assert report["blockers"] == [], "an unsourced claim is not an invented identifier"
    assert not any(row["kind"] == "claim" for row in report["warnings"]), (
        "only a hold or a conflict earns a named line; the counts already say unverified"
    )
    assert report["weakest_claims"][0]["claim_id"] == claim


def test_a_claim_on_hold_and_a_conflict_are_both_named_for_the_owner(conn) -> None:
    _seed(conn)
    store = EvidenceLedger(conn, now=NOW)
    held = store.add_claim(item_id="itm_r", kind="legal",
                           text="Section 999 was invoked.")["claim_id"]
    store.verify_claim(held)
    disputed = store.add_claim(
        item_id="itm_r", kind="factual", text="The tribunal was not guilty of misconduct."
    )["claim_id"]
    store.verify_claim(disputed)
    store.conn.execute(
        "UPDATE evidence_claims SET status = ? WHERE claim_id = ?",
        (STATUS_CONFLICTING, disputed),
    )
    report = build_report(conn, item_id="itm_r", ledger=store)
    messages = [str(row["message"]) for row in report["warnings"] if row["kind"] == "claim"]
    assert any("claim on hold" in message for message in messages)
    assert any("sources disagree" in message for message in messages)
    assert report["override_for"] == "unverified_claims"
    assert [row["claim_id"] for row in report["weakest_claims"]] == [held, disputed], (
        "the owner reads the hold before the merely unsourced"
    )


def test_no_stored_source_is_reported_as_unchecked_rather_than_cleared(conn) -> None:
    _seed(conn, with_source=False)
    report = _report(conn, item_id="itm_r")
    assert report["corpus"]["empty"] is True
    assert report["verdict"] != identifiers.VERDICT_BLOCKED, "nothing compared, so nothing failed"
    assert report["identifiers"]["status_counts"].get("unchecked", 0) > 0
    assert any(row["kind"] == "corpus" for row in report["warnings"])
    assert any(row["kind"] == "ledger" for row in report["warnings"])
    assert report["ready_for_approval"] is True, "an empty ledger is not a fabrication"
    assert "no claim is recorded" in report["reason"]


def test_a_piece_with_no_row_at_all_still_gets_a_report(conn) -> None:
    # This is the case an owner most needs a report for, so it has to answer rather than raise.
    report = _report(conn, item_id="itm_missing")
    assert report["verdict"] == identifiers.VERDICT_CLEAN
    assert report["blockers"] == [] and report["warnings"]
    assert report["identifiers"]["total"] == 0
    assert report["corpus"]["empty"] is True
    assert report["item_id"] == "itm_missing" and report["brief_id"] == ""


def test_findings_are_ordered_so_a_reader_meets_the_worst_first(conn) -> None:
    _seed(conn, lead=FABRICATED_LEAD)
    report = _report(conn, item_id="itm_r")
    order = {
        identifiers.STATUS_UNMATCHED: 0, identifiers.STATUS_WEAK: 1,
        identifiers.STATUS_UNCHECKED: 2, identifiers.STATUS_GROUNDED: 3,
    }
    ranks = [order[row["status"]] for row in report["findings"]]
    assert ranks == sorted(ranks)
    assert len(report["findings"]) <= 40
    assert all(
        len(row["text"]) <= 160 and len(row["note"]) <= 240 for row in report["findings"]
    )
    assert report["identifiers"]["counts"][identifiers.KIND_CASE] == 1, "deduped per field"


def test_an_uncertainty_is_a_claim_but_not_a_material_one(conn) -> None:
    _seed(conn)
    store = EvidenceLedger(conn, now=NOW)
    store.add_claim(item_id="itm_r", kind="uncertain", text="The award may be appealed.")
    report = build_report(conn, item_id="itm_r", ledger=store)
    assert report["material_status_counts"] == {}
    assert report["ledger"]["claims"] == 1 and report["ledger"]["material"] == 0
    assert report["ready_for_approval"] is True


# -- storing and reading back --------------------------------------------


def test_a_report_round_trips_under_the_keys_a_reader_asks_for(seeded) -> None:
    report = _report(seeded.conn, item_id="itm_r")
    assert store_report(seeded.conn, report)["created"] is True
    seeded.conn.commit()
    assert store_report(seeded.conn, report)["created"] is False
    read = latest_report(seeded.conn, item_id="itm_r")
    # Regression: ``rstrip("_json")`` strips *characters*, not a suffix, and renamed every
    # decoded list to something no reader had asked for.
    for key in ("blockers", "warnings", "ledger", "identifiers", "corpus"):
        assert key in read, f"{key} did not survive the round-trip"
        assert f"{key}_json" in read
    assert read["ready_for_approval"] is True
    assert read["warnings"] == report["warnings"]
    assert read["verdict"] == report["verdict"]
    assert f"{report['identifiers']['total']} identifier(s)" in read["summary"]


def test_storing_a_report_costs_nothing(seeded) -> None:
    report = _report(seeded.conn, item_id="itm_r")
    store_report(seeded.conn, report)
    row = seeded.conn.execute(
        "SELECT cost_inr FROM verification_reports WHERE report_id = ?",
        (report["report_id"],),
    ).fetchone()
    assert float(row[0]) == 0.0, "the report is generated locally, so storing it is free"


def test_a_blocked_report_reads_back_as_blocked(conn) -> None:
    _seed(conn, lead=FABRICATED_LEAD)
    report = _report(conn, item_id="itm_r")
    store_report(conn, report)
    conn.commit()
    read = latest_report(conn, brief_id="brf_r")
    assert read["ready_for_approval"] is False
    assert read["override_for"] == "fabrication_risk"
    assert len(json.loads(read["blockers_json"])) == len(report["blockers"])


def test_a_report_with_nothing_to_decode_does_not_break_the_read(conn) -> None:
    _seed(conn)
    conn.execute(
        "INSERT INTO verification_reports (report_id, item_id, brief_id, verdict, created_at,"
        " blockers_json, ledger_json) VALUES ('ver_broken', 'itm_r', 'brf_r', 'review', ?,"
        " 'not json', '')",
        (NOW,),
    )
    conn.commit()
    read = latest_report(conn, item_id="itm_r")
    # A row written by an older build, or truncated by hand, must read as "nothing recorded"
    # rather than raise in front of the owner.
    assert read["blockers"] == [] and read["ledger"] == {} and read["corpus"] == {}


def test_latest_report_needs_something_to_look_for(conn) -> None:
    assert latest_report(conn) is None
    assert latest_report(conn, item_id="itm_nope") is None


def test_the_helpers_store_unless_told_otherwise(seeded) -> None:
    dry = report_for_item(seeded.conn, "itm_r", store=False)
    assert "stored" not in dry
    assert latest_report(seeded.conn, item_id="itm_r") is None
    seeded.conn.commit()


def test_the_stored_report_is_the_brief_level_entry_point(seeded) -> None:
    wet = report_for_brief(seeded.conn, "brf_r")
    assert wet["stored"]["created"] is True
    seeded.conn.commit()
    assert latest_report(seeded.conn, item_id="itm_r")["report_id"] == wet["report_id"]


def test_a_report_id_follows_the_finding_it_stands_for(seeded) -> None:
    clean = _report(seeded.conn, item_id="itm_r")
    other = connect(":memory:")
    try:
        _seed(other, lead=FABRICATED_LEAD)
        blocked = _report(other, item_id="itm_r")
        assert clean["report_id"] != blocked["report_id"]
        assert clean["report_id"].startswith("ver_")
        assert _report(other, item_id="itm_r")["report_id"] == blocked["report_id"], (
            "the same numbers must not become a second row"
        )
    finally:
        other.close()


# -- render_markdown ------------------------------------------------------


def test_markdown_leads_with_the_answer_the_owner_came_for(seeded) -> None:
    report = _report(seeded.conn, item_id="itm_r")
    text = render_markdown(report)
    assert text.startswith("# Verification report — High Court upholds award")
    assert "Verdict: **review**" in text
    assert "Ready for approval: yes" in text
    assert "Override required for" not in text
    assert "## Blockers (0)" in text
    assert "Nothing in this piece claims an identifier" in text
    assert "## Warnings (1)" in text
    assert "may be entirely correct" in text, "the report has to say what it cannot know"


def test_a_blocked_markdown_shows_the_blockers_and_escapes_the_table(conn) -> None:
    _seed(conn, lead=FABRICATED_LEAD)
    report = _report(conn, item_id="itm_r")
    text = render_markdown(report)
    assert "Verdict: **blocked**" in text
    assert "Override required for: fabrication_risk" in text
    assert "## Blockers (2)" in text
    assert "**case_name** in `lead`" in text
    # A pipe inside a claim would otherwise split the cell it sits in, so every row keeps the
    # header's shape.
    rows = [line for line in text.splitlines() if line.startswith("| ") and "unmatched" in line]
    assert rows and all(line.count("|") == 6 for line in rows)
    table = [line for line in text.splitlines() if line.startswith("| ")]
    assert table, "the blocked findings are listed for reading, not just counted"
    assert all("grounded" not in line for line in table), "grounded rows are counted, not listed"
    assert '"grounded": 5' in text, "the count line still says how many were cleared"


def test_a_pipe_in_a_claim_cannot_split_its_table_row(conn) -> None:
    _seed(conn)
    report = _report(conn, item_id="itm_r")
    rendered = render_markdown({
        **report,
        "blockers": [],
        "findings": [
            {"kind": "url", "text": "https://example.com/a|b", "origin": "lead",
             "status": identifiers.STATUS_UNMATCHED, "method": "host-only", "note": "",
             "snippet": ""},
        ],
    })
    assert "https://example.com/a/b" in rendered
    assert "a|b" not in rendered


def test_a_clean_verdict_that_still_refuses_says_which_question_it_answered(conn) -> None:
    """``clean`` beside ``no`` is a legitimate pair, and a reader must not have to guess that.

    The verdict answers "does anything here look invented?"; the approval line answers "is there
    enough on the ledger to publish against?". A piece with no legal identifiers and one unsourced
    factual claim is genuinely both — so the line that could be misread names what it measured.
    """
    _seed(conn, lead="The committee was wound up on Monday.")
    # The shared seed carries a quotation, a section and a URL, so it can never read as clean.
    # Clearing the rest of the prose is what produces the pair this test is about: a piece with no
    # identifier to invent *and* no source behind its claim.
    conn.execute(
        "UPDATE briefs SET headline = 'Committee wound up', what_happened = 'The order was sent',"
        " why_it_matters = 'Nothing follows from it.',"
        " key_points_json = '[\"Nine recommendations were made\"]', caveats_json = '[]'"
        " WHERE brief_id = 'brf_r'"
    )
    store = EvidenceLedger(conn)
    store.add_claim(
        item_id="itm_r", kind="factual", text="The panel submitted nine recommendations."
    )
    report = _report(conn, item_id="itm_r")
    assert report["verdict"] == identifiers.VERDICT_CLEAN, "there is no identifier to invent"
    assert report["ready_for_approval"] is False, "and still nothing supports the claim"
    text = render_markdown(report)
    assert "Verdict: **clean** — nothing looks invented here" in text
    assert "Override required for: unverified_claims" in text
    # The aside is only for the pair that reads as a contradiction; a cleared piece says nothing more.
    assert "nothing looks invented" not in render_markdown({**report, "ready_for_approval": True})
