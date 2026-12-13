"""The database half of the SEO studio.

Three promises are worth pinning here, because everything downstream (the CLI, the panel, the
RUNBOOK) rests on them:

* ``seo_records.keyword_data`` and ``ranking_data`` cannot be written to anything but
  ``'not_connected'``, whatever a caller passes;
* a stored record reads back as the same facts it was built from, and does not gain a URL it never
  had;
* moving an item to ``seo_ready`` goes through the lifecycle machine, and refuses rather than
  rewriting history.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from lexbrief.content import lifecycle
from lexbrief.content.items import ContentStore, slugify
from lexbrief.seo import audit, onpage, studio
from lexbrief.storage.repo import connect

NOW = "2026-12-12T09:00:00+00:00"
HEADLINE = "Bombay High Court upholds the arbitral award"
LEAD = (
    "A division bench of the Bombay High Court refused to set aside the award, reading Section 37"
    " of the Arbitration and Conciliation Act, 1996."
)
URL = "https://pti.example/meridian-award"


def article_url(article_id: str) -> str:
    """`articles.url` is unique, so every seeded article needs its own."""
    return URL if article_id == "art_r" else f"https://pti.example/{article_id}.html"


@pytest.fixture()
def conn():
    connection = connect(":memory:")
    yield connection
    connection.close()


def seed(
    conn: sqlite3.Connection,
    *,
    item_id: str = "itm_r",
    brief_id: str = "brf_r",
    event_id: str = "evt_r",
    article_id: str = "art_r",
    headline: str = HEADLINE,
    lead: str = LEAD,
    state: str = lifecycle.DRAFTING,
    with_brief: bool = True,
    with_version: bool = False,
) -> str:
    """One event, one stored article, one brief, one content item — the shape the pipeline leaves.

    Seeding twice on the same ``article_id`` is how the shared-source case is built, so the article
    insert is an ignore rather than a second row.
    """
    url = article_url(article_id)
    conn.execute(
        "INSERT INTO events (event_id, domain, title, event_date, article_count, status,"
        " created_at, updated_at) VALUES (?, 'courts', ?, '2026-12-11', 1, 'briefed', ?, ?)",
        (event_id, headline, NOW, NOW),
    )
    conn.execute(
        "INSERT OR IGNORE INTO articles (article_id, source, domain, url, title, cleaned_text,"
        " content_hash, content_chars, ingested_at, summary, fetched_at, published_at)"
        " VALUES (?, 'pti', 'courts', ?, ?, ?, ?, 40, ?, '', ?, ?)",
        (article_id, url, headline, "body text", f"hash_{article_id}", NOW, NOW, NOW),
    )
    conn.execute(
        "INSERT INTO event_sources (event_id, article_id, url, source, title, similarity,"
        " added_at) VALUES (?, ?, ?, 'pti', ?, 0.9, ?)",
        (event_id, article_id, url, headline, NOW),
    )
    if with_brief:
        conn.execute(
            """
            INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, headline, lead,
                what_happened, body, why_it_matters, key_points_json, caveats_json, created_at,
                updated_at, published_at)
            VALUES (?, ?, 'deepseek-r1:latest', 'brief-v3', 'ok', ?, ?, ?, ?, ?, '[]', '[]', ?, ?, ?)
            """,
            (
                brief_id,
                event_id,
                headline,
                lead,
                "The bench refused to set aside the award.",
                "The tribunal was not guilty of misconduct.",
                "Section 37 challenges rarely succeed.",
                NOW,
                NOW,
                NOW,
            ),
        )
    conn.execute(
        "INSERT INTO content_items (item_id, kind, domain, title, slug, state, event_id, brief_id,"
        " current_version, locked, created_at, updated_at)"
        " VALUES (?, 'brief', 'courts', ?, ?, ?, ?, ?, ?, 0, ?, ?)",
        (
            item_id,
            headline,
            slugify(headline, limit=onpage.SLUG_BUDGET_CHARS) if headline else "",
            state,
            event_id,
            brief_id if with_brief else None,
            1 if with_version else 0,
            NOW,
            NOW,
        ),
    )
    if with_version:
        conn.execute(
            "INSERT INTO content_versions (item_id, version, state, headline, lead, body,"
            " created_at) VALUES (?, 1, ?, ?, ?, ?, ?)",
            (item_id, state, headline or "Draft only", lead, "Written without a brief row.", NOW),
        )
    conn.commit()
    return item_id


# -- reading the piece -------------------------------------------------------


def test_a_record_is_built_from_the_brief_and_the_item_together(conn):
    seed(conn)
    record = studio.build_for_item(conn, "itm_r", base_url="https://mohitsbrief.example", now=NOW)
    assert record["item_id"] == "itm_r"
    assert record["brief_id"] == "brf_r"
    assert record["headline"] == HEADLINE
    assert record["item_state"] == lifecycle.DRAFTING
    assert record["slug"] == slugify(HEADLINE, limit=onpage.SLUG_BUDGET_CHARS)
    assert record["keyword_data"] == "not_connected"
    assert record["ranking_data"] == "not_connected"
    assert record["measured_with"] == "local-deterministic"


def test_the_stored_item_slug_wins_over_one_derived_from_the_headline(conn):
    seed(conn)
    conn.execute("UPDATE content_items SET slug = 'the-award-was-upheld' WHERE item_id = 'itm_r'")
    conn.commit()
    record = studio.build_for_item(conn, "itm_r")
    assert record["slug"] == "the-award-was-upheld"


def test_a_piece_with_no_brief_falls_back_to_its_current_version(conn):
    seed(conn, with_brief=False, with_version=True)
    record = studio.build_for_item(conn, "itm_r")
    assert record["slug"], "the item is still the unit the table keys on"
    assert record["meta_description"]["text"], "the version carries the lead"


def test_an_unknown_item_is_an_error_rather_than_an_empty_record(conn):
    with pytest.raises(studio.SeoError):
        studio.build_for_item(conn, "itm_missing")


def test_the_outbound_links_are_the_sources_the_synthesis_read(conn):
    seed(conn)
    record = studio.build_for_item(conn, "itm_r")
    assert [row["url"] for row in record["outbound_links"]] == [URL]
    assert record["jsonld"]["isBasedOn"] == [URL]


def test_the_jsonld_claims_no_page_url_until_a_file_exists(conn):
    seed(conn)
    record = studio.build_for_item(conn, "itm_r", base_url="https://mohitsbrief.example")
    assert record["canonical_url"] == ""
    assert "url" not in record["jsonld"], "there is no page to describe yet, so say nothing"
    assert record["jsonld"]["headline"] == HEADLINE


def test_a_record_reads_the_exported_file_when_the_directory_is_given(conn, tmp_path):
    seed(conn)
    body = "# Bombay High Court upholds the arbitral award\n\n## What happened\n\nText.\n"
    (tmp_path / "2026-12-11-award-brf_r.md").write_text(body, encoding="utf-8")
    record = studio.build_for_item(conn, "itm_r", exports_dir=tmp_path)
    assert record["file_read"] is True
    assert record["filename"] == "2026-12-11-award-brf_r.md"
    assert [h["level"] for h in record["headings"]] == [1, 2]


def test_export_file_for_follows_the_brief_id_not_the_slug(conn, tmp_path):
    seed(conn)
    (tmp_path / "index-2026-12.md").write_text("# Index\n", encoding="utf-8")
    path = tmp_path / "2026-11-07-old-slug-brf_r.md"
    path.write_text("# Old\n", encoding="utf-8")
    found = studio.export_file_for(tmp_path, "brf_r")
    assert found is not None and found[0] == path
    assert studio.export_file_for(tmp_path, "brf_nope") is None
    assert studio.export_file_for(tmp_path / "nowhere", "brf_r") is None
    assert studio.export_file_for(tmp_path, "") is None


# -- storing ---------------------------------------------------------------


def test_store_reports_created_unchanged_and_updated(conn):
    seed(conn)
    record = studio.build_for_item(conn, "itm_r", now=NOW)
    assert studio.store(conn, record) == "created"
    assert studio.store(conn, record) == "unchanged"
    changed = {**record, "slug": "a-different-slug"}
    assert studio.store(conn, changed) == "updated"
    assert studio.load(conn, "itm_r")["slug"] == "a-different-slug"


def test_a_record_with_no_item_id_cannot_be_stored(conn):
    with pytest.raises(studio.SeoError):
        studio.store(conn, {"slug": "x"})


def test_the_demand_columns_cannot_be_written_through_the_store(conn):
    """The structural half of the no-fabricated-numbers rule.

    A caller can put anything in the record dict — the columns ignore it, because the only writer
    passes literals.
    """
    seed(conn)
    record = {
        **studio.build_for_item(conn, "itm_r", now=NOW),
        "keyword_data": "12400",
        "ranking_data": "3",
        "volume": 12400,
        "position": 3,
    }
    studio.store(conn, record)
    row = conn.execute("SELECT * FROM seo_records WHERE item_id = 'itm_r'").fetchone()
    assert row["keyword_data"] == "not_connected"
    assert row["ranking_data"] == "not_connected"
    assert row["measured_with"] == "local-deterministic"


def test_a_stored_record_reads_back_the_same_facts_and_claims_no_url(conn):
    seed(conn)
    built = studio.build_for_item(conn, "itm_r", base_url="https://mohitsbrief.example", now=NOW)
    studio.store(conn, built)
    loaded = studio.load(conn, "itm_r")
    assert loaded["slug"] == built["slug"]
    assert loaded["title_tag"]["text"] == built["title_tag"]["text"]
    assert loaded["title_tag"]["budget_chars"] == onpage.TITLE_BUDGET_CHARS
    assert loaded["meta_description"]["text"] == built["meta_description"]["text"]
    assert loaded["focus_terms"] == built["focus_terms"]
    assert loaded["score"] == built["score"]
    assert [f["code"] for f in loaded["checks"]] == [f["code"] for f in built["checks"]]
    assert loaded["counts"]["blockers"] == built["counts"]["blockers"]
    assert loaded["stored"] is True
    assert "canonical_url" not in loaded, (
        "seo_records stores the logical slug, not the dated export filename"
    )


def test_loading_an_item_with_no_record_returns_none(conn):
    seed(conn)
    assert studio.load(conn, "itm_r") is None


def test_deleting_the_item_takes_its_seo_record_with_it(conn):
    seed(conn)
    studio.store(conn, studio.build_for_item(conn, "itm_r", now=NOW))
    conn.execute("DELETE FROM content_items WHERE item_id = 'itm_r'")
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM seo_records").fetchone()[0] == 0


# -- building the corpus ----------------------------------------------------


def test_build_all_previews_without_writing_anything(conn):
    seed(conn)
    outcome = studio.build_all(conn, now=NOW, dry_run=True)
    assert outcome["dry_run"] is True
    assert outcome["items"] == 1
    assert outcome["planned"] == 1
    assert outcome["created"] == 0
    assert conn.execute("SELECT COUNT(*) FROM seo_records").fetchone()[0] == 0


def test_build_all_stores_and_is_idempotent(conn):
    seed(conn)
    first = studio.build_all(conn, now=NOW)
    assert first["created"] == 1 and first["updated"] == 0
    second = studio.build_all(conn, now=NOW)
    assert second["unchanged"] == 1 and second["created"] == 0


def test_only_missing_leaves_an_existing_record_alone(conn):
    seed(conn)
    studio.build_all(conn, now=NOW)
    outcome = studio.build_all(conn, now=NOW, only_missing=True)
    assert outcome["items"] == 0


def test_build_all_stamps_when_no_clock_value_is_passed(conn):
    seed(conn)
    studio.build_all(conn)
    row = conn.execute("SELECT updated_at FROM seo_records").fetchone()
    assert row["updated_at"], "a record that never says when it was computed cannot be trusted"


def test_a_second_item_on_the_same_slug_is_reported_as_a_duplicate(conn):
    seed(conn)
    seed(
        conn,
        item_id="itm_t",
        brief_id="brf_t",
        event_id="evt_t",
        article_id="art_t",
        headline=HEADLINE,
    )
    outcome = studio.build_all(conn, now=NOW)
    assert outcome["duplicates"] == [
        {"slug": slugify(HEADLINE, limit=60), "owners": ["itm_r", "itm_t"], "count": 2}
    ]
    assert len(studio.duplicate_report(conn)) == 1


def test_build_all_carries_on_when_one_piece_cannot_be_built(conn, monkeypatch):
    seed(conn)
    seed(conn, item_id="itm_t", brief_id="brf_t", event_id="evt_t", article_id="art_t")
    real = studio.build_for_item

    def flaky(connection, item_id, **kwargs):
        if item_id == "itm_t":
            raise studio.SeoError("simulated")
        return real(connection, item_id, **kwargs)

    monkeypatch.setattr(studio, "build_for_item", flaky)
    outcome = studio.build_all(conn, now=NOW)
    assert outcome["failed"] == 1
    assert outcome["created"] == 1, "one bad piece does not stop the rest of the corpus"
    assert any("simulated" in note for note in outcome["notes"])


def test_items_without_record_is_the_queue_build_works_through(conn):
    seed(conn)
    assert [row["item_id"] for row in studio.items_without_record(conn)] == ["itm_r"]
    studio.build_all(conn, now=NOW)
    assert studio.items_without_record(conn) == []


# -- questions the owner asks ----------------------------------------------


def test_overlaps_reports_a_pair_and_says_which_terms_they_share(conn):
    seed(conn)
    seed(
        conn,
        item_id="itm_t",
        brief_id="brf_t",
        event_id="evt_t",
        article_id="art_t",
        headline="Bombay High Court hears the Meridian award appeal",
    )
    studio.build_all(conn, now=NOW)
    pairs = studio.overlaps(conn, min_shared=2)
    assert pairs, "two pieces about the same court should surface"
    top = pairs[0]
    assert {"Bombay High Court"} <= set(top["shared_terms"])
    assert top["shared"] == len(top["shared_terms"])
    assert 0 < top["jaccard"] <= 1
    assert all("volume" not in row for row in top)


def test_overlaps_respects_the_threshold_it_was_given(conn):
    seed(conn)
    studio.build_all(conn, now=NOW)
    assert studio.overlaps(conn, min_shared=1) == []
    assert studio.overlaps(conn, min_shared=10 ** 6) == []


def test_link_suggestions_lead_with_a_shared_source_article_and_say_why(conn):
    seed(conn)
    other = seed(conn, item_id="itm_t", brief_id="brf_t", event_id="evt_t", article_id="art_r")
    studio.build_all(conn, now=NOW)
    suggestions = studio.link_suggestions(conn, other)
    assert suggestions
    first = suggestions[0]
    assert first["item_id"] == "itm_r"
    assert "shared source article" in first["why"]
    assert first["shared_articles"] >= 1


def test_link_suggestions_exclude_pieces_that_were_rejected(conn):
    seed(conn)
    other = seed(conn, item_id="itm_t", brief_id="brf_t", event_id="evt_t", article_id="art_r")
    studio.build_all(conn, now=NOW)
    conn.execute("UPDATE content_items SET state = 'rejected' WHERE item_id = 'itm_r'")
    conn.commit()
    assert studio.link_suggestions(conn, other) == []


def test_link_suggestions_for_an_unknown_item_raise(conn):
    with pytest.raises(studio.SeoError):
        studio.link_suggestions(conn, "itm_nope")


def test_the_summary_counts_records_findings_and_what_is_missing(conn):
    seed(conn)
    seed(conn, item_id="itm_t", brief_id="brf_t", event_id="evt_t", article_id="art_t")
    studio.build_all(conn, now=NOW)
    conn.execute(
        "INSERT INTO content_items (item_id, kind, domain, title, state, created_at, updated_at)"
        " VALUES ('itm_u', 'brief', 'courts', 'Untitled', 'idea', ?, ?)",
        (NOW, NOW),
    )
    conn.commit()
    data = studio.summary(conn)
    assert data["records"] == 2
    assert data["content_items"] == 3
    assert data["missing"] == 1
    assert data["not_connected"]["keyword_data"] == "not_connected"
    assert data["not_connected"]["note"] == studio.HONEST_NOTE
    assert data["findings"]["by_code"] == onpage.findings_by_code(
        [f for row in studio.stored_rows(conn) for f in json.loads(row["checks_json"])]
    )
    assert [row["score"] for row in data["lowest"]] == sorted(
        row["score"] for row in data["lowest"]
    )


def test_an_empty_database_summarises_without_dividing_by_zero(conn):
    data = studio.summary(conn)
    assert data["records"] == 0
    assert data["score_average"] == 0
    assert data["duplicates"] == []
    assert studio.stored_rows(conn) == []


# -- moving an item ---------------------------------------------------------


def test_mark_ready_walks_the_lifecycle_instead_of_jumping_it(conn):
    seed(conn)
    outcome = studio.mark_ready(conn, "itm_r", reason="titles fixed", actor="owner", now=NOW)
    assert outcome["moved"] is True
    assert outcome["from"] == lifecycle.DRAFTING
    assert [step["to"] for step in outcome["steps"]] == [lifecycle.EDITING, lifecycle.SEO_READY]
    item = ContentStore(conn).require("itm_r")
    assert item["state"] == lifecycle.SEO_READY
    log = [
        row["to_state"]
        for row in conn.execute(
            "SELECT to_state FROM content_states WHERE item_id = 'itm_r' ORDER BY rowid"
        ).fetchall()
    ]
    assert log == [lifecycle.EDITING, lifecycle.SEO_READY], "every hop is in the record"


def test_mark_ready_refuses_a_piece_that_cannot_reach_the_state(conn):
    seed(conn, state=lifecycle.PUBLISHED)
    outcome = studio.mark_ready(conn, "itm_r")
    assert outcome["moved"] is False
    assert "no forward route" in outcome["reason"]
    assert ContentStore(conn).require("itm_r")["state"] == lifecycle.PUBLISHED


def test_mark_ready_refuses_while_a_blocker_is_open(conn):
    seed(conn, headline="", lead="", brief_id="brf_e", event_id="evt_e", article_id="art_e")
    conn.execute("UPDATE briefs SET headline = '', lead = '', what_happened = '', body = ''")
    conn.commit()
    outcome = studio.mark_ready(conn, "itm_r")
    assert outcome["moved"] is False
    assert "blocker" in outcome["reason"]
    codes = [f["code"] for f in outcome["blockers"]]
    assert onpage.CHECK_TITLE_BUDGET in codes, "an empty headline is the blocker being refused"
    assert all(f["severity"] == audit.SEVERITY_BLOCKER for f in outcome["blockers"])


def test_mark_ready_is_a_no_op_when_the_item_is_already_there(conn):
    seed(conn, state=lifecycle.SEO_READY)
    outcome = studio.mark_ready(conn, "itm_r")
    assert outcome["moved"] is False
    assert outcome["reason"] == "already seo_ready"
    assert conn.execute("SELECT COUNT(*) FROM content_states").fetchone()[0] == 0


def test_mark_ready_on_an_unknown_item_raises(conn):
    with pytest.raises(Exception):
        studio.mark_ready(conn, "itm_nope")


# -- rendering -------------------------------------------------------------


def test_rendered_output_carries_the_honest_note_and_no_invented_numbers(conn):
    seed(conn)
    record = studio.build_for_item(conn, "itm_r", now=NOW)
    text = studio.render_markdown(record)
    assert studio.HONEST_NOTE in text
    assert "keyword_data: `not_connected`" in text
    assert "Occurrences" in text, "a focus term is shown as a count in this page, nothing more"
    summary_text = studio.render_summary(studio.summary(conn))
    assert studio.HONEST_NOTE in summary_text
    assert "not connected" in summary_text.lower()


def test_the_lowest_table_names_the_piece_so_two_untitled_rows_are_not_one(conn):
    seed(conn)
    seed(
        conn,
        item_id="itm_u",
        brief_id="brf_u",
        event_id="evt_u",
        article_id="art_u",
        headline="Untitled ruling nobody titled",
    )
    studio.build_all(conn, now=NOW)
    data = studio.summary(conn)
    row = next(r for r in data["lowest"] if r["item_id"] == "itm_u")
    assert row["title"] == "Untitled ruling nobody titled"
    text = studio.render_summary(data)
    assert "| Score | Blockers | Warnings | Piece | Slug |" in text
    assert "Untitled ruling nobody titled" in text

    # Six failed briefs all fall back to the same ``brief`` slug, so the title — or the item id
    # when there is not even one — is the only thing that separates them on the screen.
    conn.execute("UPDATE content_items SET title = '' WHERE item_id = 'itm_u'")
    assert "`itm_u`" in studio.render_summary(studio.summary(conn))


def test_render_export_lists_candidates_with_their_reasons(conn):
    seed(conn)
    seed(conn, item_id="itm_t", brief_id="brf_t", event_id="evt_t", article_id="art_r")
    studio.build_all(conn, now=NOW)
    text = studio.render_export(
        {
            "overlaps": studio.overlaps(conn, min_shared=2),
            "suggestions": [
                {"from": "itm_r", "title": "Other", "why": "1 shared source article(s)"}
            ],
        }
    )
    assert "Cannibalisation candidates" in text
    assert "shared source article" in text


def test_render_export_says_so_when_there_is_nothing_to_show():
    text = studio.render_export({"overlaps": [], "suggestions": []})
    assert "No two stored pieces share" in text
    assert "None, because no stored record" in text


def test_the_file_audit_and_the_stored_rows_agree_about_duplicates(conn):
    seed(conn)
    seed(conn, item_id="itm_t", brief_id="brf_t", event_id="evt_t", article_id="art_t")
    studio.build_all(conn, now=NOW)
    from_ledger = studio.duplicate_report(conn)
    from_rows = audit.duplicate_slugs(studio.stored_rows(conn))
    assert from_ledger == from_rows
