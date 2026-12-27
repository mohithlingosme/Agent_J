"""What :mod:`lexbrief.analytics.reports` promises, and the recommendations it makes impossible.

The plan's Phase 7 asks for editorial reports "each with the sample size shown, and the rule from §19
that a single post proves nothing enforced by a minimum-n threshold before any recommendation appears".
Every test below holds one half of that sentence — most of them hold the half about *not* appearing.

1. **The window is arithmetic, not a guess.** A daily covers one day, a weekly seven ending on the day
   the caller names, and a ``window`` report refuses instead of inventing a span.
2. **Rows are sorted by whether a report may use them.** A row naming a gone piece, or naming an
   address no piece owns, is counted and excluded rather than dropped silently.
3. **Every row is read.** The store's listing defaults to fifty rows; a report that inherited that
   default would print a sample size it had not measured, which undoes the gate it is enforcing.
4. **A page total and one query's slice of it are never added.** The basis is chosen per metric and
   printed, so the number beside a topic is one kind of claim.
5. **Nothing is ranked on a number that cannot be summed.** ``ctr`` and ``position`` are absent from the
   ranking metric by definition, and a window holding only those holds no recommendation.
6. **Three separate gates, each with its own sentence.** Too few rows (§19), too few things to compare,
   and evidence that is nothing but a person's memory. Raising ``minimum_n`` moves only the first.
7. **Underperformers is ranked on the mean, worst first** — so a piece published twice today is not
   buried by a piece measured for a week, and a piece measured once is withheld as new rather than bad.
   A piece that has not gone out is withheld as unpublished.
8. **Refresh candidates come from ``position`` only**, on their own basis, past a printed threshold,
   with the stored title tag beside them and the mean never added up.
9. **The sample size is never more than one edit away from a claim.** Every printed line carries its
   ``n``; a derived rate prints what it divided; an empty window prints what is missing instead of a
   table.
10. **Building is read-only and generating is idempotent.** :func:`reports.build` writes nothing,
    :func:`reports.generate` files one row per window and replaces it on a re-run, every row is ₹0, and
    no content row or provider ledger row is touched anywhere.

The autouse fixture patches the transport and :func:`urllib.request.urlopen` to raise, so "a report
makes no request" is an assertion about a module that was really given the chance to fail.
"""

from __future__ import annotations

import inspect
import json
import re
import sqlite3
import urllib.parse
import urllib.request

import pytest

from lexbrief.analytics import reports, store
from lexbrief.config import Settings
from lexbrief.distribute import http
from lexbrief.storage import repo

TODAY = "2026-12-11"
STAMP = "2026-12-11T09:00:00+00:00"
WEEK = [f"2026-12-{day:02d}" for day in range(5, 12)]
LOOPS = {"127.0.0.1", "localhost", "::1"}


@pytest.fixture(autouse=True)
def nothing_leaves_this_machine(monkeypatch):
    """No socket for any reason: a report is arithmetic over rows this machine already holds."""
    real = urllib.request.urlopen

    def guarded_transport(*args, **kwargs):  # noqa: ANN001, ARG001
        raise AssertionError("a report opened a real socket")

    def guarded_urlopen(url, *args, **kwargs):  # noqa: ANN001
        host = urllib.parse.urlsplit(str(getattr(url, "full_url", url))).hostname or ""
        if host in LOOPS:
            return real(url, *args, **kwargs)
        raise AssertionError(f"a report tried to fetch {host!r}")

    monkeypatch.setattr(http, "_urlopen", guarded_transport)
    monkeypatch.setattr(urllib.request, "urlopen", guarded_urlopen)


@pytest.fixture()
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path / "data"))
    return Settings.from_env()


@pytest.fixture()
def conn():
    connection = repo.connect(":memory:")
    yield connection
    connection.close()


def publish(conn, item_id, *, domain="courts", kind="brief", state="published"):
    """A real ``content_items`` row, with the event and brief its foreign key depends on."""
    short = item_id[4:]
    brief_id, event_id = f"brf_{short}", f"evt_{short}"
    conn.execute(
        "INSERT INTO events (event_id, domain, title, article_count, status, event_date,"
        " created_at, updated_at) VALUES (?, ?, ?, 1, 'new', '2026-12-07', ?, ?)",
        (event_id, domain, f"{short} event", STAMP, STAMP),
    )
    conn.execute(
        "INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, headline, body,"
        " review_status, publish_status, published_at, word_count, created_at, updated_at)"
        " VALUES (?, ?, 'deepseek-r1', 'v3', 'ok', ?, 'Body.', 'approved', 'published', ?, 588,"
        " ?, ?)",
        (brief_id, event_id, f"{short} headline", STAMP, STAMP, STAMP),
    )
    conn.execute(
        "INSERT INTO content_items (item_id, kind, domain, title, slug, state, brief_id,"
        " current_version, locked, created_at, updated_at, archived_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, 1, 0, ?, ?, '')",
        (item_id, kind, domain, f"{short} title", f"{short}.html", state, brief_id, STAMP, STAMP),
    )
    conn.commit()
    return item_id


def record(conn, item_id, *, metric="clicks", value=4.0, day=WEEK[0], source="imported",
           platform="search", term="", page=None, brief_id=""):
    store.record(
        conn,
        day=day,
        metric=metric,
        value=value,
        source=source,
        platform=platform,
        item_id=item_id,
        brief_id=brief_id,
        term=term,
        page=(f"https://lexbrief.test/{item_id}/" if platform == "search" else "")
        if page is None
        else page,
    )


def every_day(conn, item_id, value, days=WEEK, **kwargs):
    for day in days:
        record(conn, item_id, value=value, day=day, **kwargs)
    conn.commit()


def build(conn, **kwargs):
    kwargs.setdefault("kind", "weekly")
    kwargs.setdefault("today", TODAY)
    return reports.build(conn, **kwargs)


def section(report, name):
    return report["sections"][name]


def ranked_lines(lines):
    """The printed entries of a rendered report, which is where the sample size has to appear."""
    return [line for line in lines if line.startswith("  ") and line[2:3].isdigit()]


# ------------------------------------------------------------------------------------------ window


def test_a_daily_covers_one_day_and_a_weekly_seven_ending_when_the_caller_says():
    daily = reports.window("daily", today=TODAY)
    weekly = reports.window("weekly", today=TODAY)
    assert (daily["start"], daily["end"], daily["days"]) == (TODAY, TODAY, 1)
    assert (weekly["start"], weekly["end"], weekly["days"]) == ("2026-12-05", TODAY, 7)
    assert daily["label"] == TODAY and weekly["label"] == "2026-12-05 to 2026-12-11"


def test_a_named_day_overrides_the_anchor_and_a_window_takes_both_ends():
    assert reports.window("weekly", day="2026-11-20")["end"] == "2026-11-20"
    assert reports.window("weekly", day="2026-11-20")["start"] == "2026-11-14"
    span = reports.window("window", day_from="2026-10-01", day_to="2026-10-09")
    assert (span["start"], span["days"]) == ("2026-10-01", 9)


def test_a_window_report_refuses_to_invent_the_span_it_was_asked_for():
    with pytest.raises(reports.ReportError) as refused:
        reports.window("window", day_to="2026-10-09")
    assert refused.value.kind == "bad_window"
    assert "both ends" in str(refused.value)


def test_a_backwards_window_refuses_because_an_empty_range_would_read_as_a_quiet_week():
    with pytest.raises(reports.ReportError) as refused:
        reports.window("window", day_from="2026-10-09", day_to="2026-10-01")
    assert refused.value.kind == "bad_window" and "backwards" in str(refused.value)


def test_an_unknown_kind_names_the_three_it_knows():
    with pytest.raises(reports.ReportError) as refused:
        reports.window("monthly")
    assert refused.value.kind == "bad_kind"
    assert "monthly" in str(refused.value) and "weekly" in str(refused.value)


def test_the_report_kinds_are_the_ones_the_schema_will_accept(conn):
    """The CHECK on ``analytics_reports.kind`` and :data:`reports.KINDS` must never diverge."""
    schema = str(
        conn.execute("SELECT sql FROM sqlite_master WHERE name = 'analytics_reports'").fetchone()[0]
    )
    clause = re.search(r"CHECK \(kind IN \(([^)]*)\)\)", schema)
    assert clause is not None, "analytics_reports.kind has no IN(...) CHECK to agree with"
    allowed = {value.strip().strip("'") for value in clause.group(1).split(",")}
    assert set(reports.KINDS) == allowed


def test_an_unknown_section_refuses_before_any_number_is_read(conn):
    with pytest.raises(reports.ReportError) as refused:
        build(conn, sections=["audience"])
    assert refused.value.kind == "bad_section"
    assert "refresh" in str(refused.value)


# --------------------------------------------------------------------------------------- gathering


def test_rows_are_sorted_by_whether_a_report_is_allowed_to_use_them(conn):
    here = publish(conn, "itm_here")
    publish(conn, "itm_other", domain="policy")
    record(conn, here, value=9, day="2026-12-10")
    record(conn, "itm_deleted", value=5, day="2026-12-10")
    record(conn, "", value=7, day="2026-12-10", page="https://lexbrief.test/tag/bail/")
    data = reports.sample(conn, reports.window("daily", day="2026-12-10"))
    assert (data["rows"], data["attributed"], data["orphans"], data["unattributed"]) == (3, 1, 1, 1)
    assert data["pieces"] == 1 and data["domains"] == 1
    # Every address the window mentions, whoever owns it. A report may speak about only one of these
    # three, and ``pieces`` says so; counting only the matchable URLs would describe the database
    # rather than the import, which is the thing an owner is trying to judge.
    assert data["urls"] == 3
    assert [row["piece"] for row in data["attributed_rows"]] == [here]
    assert data["orphan_examples"][0]["item_id"] == "itm_deleted"
    assert data["unattributed_examples"][0]["page"] == "https://lexbrief.test/tag/bail/"
    assert data["stored_domains"] == ["courts", "policy"]


def test_a_window_with_sixty_rows_reports_sixty_rather_than_the_stores_default_fifty(conn):
    item = publish(conn, "itm_wide")
    for index in range(60):
        record(conn, item, value=index + 1, day="2026-12-10",
               page=f"https://lexbrief.test/p{index}")
    data = reports.sample(conn, reports.window("daily", day="2026-12-10"))
    assert data["rows"] == 60 == data["attributed"]
    assert data["metrics"]["clicks"] == 60


def test_a_row_naming_a_brief_rather_than_an_item_still_belongs_to_that_piece(conn):
    item = publish(conn, "itm_mirrored")
    brief = conn.execute(
        "SELECT brief_id FROM content_items WHERE item_id = ?", (item,)
    ).fetchone()[0]
    store.record(conn, day=TODAY, metric="clicks", value=3, source="api", platform="website",
                 brief_id=brief)
    data = reports.sample(conn, reports.window("daily", day=TODAY))
    assert data["attributed"] == 1 and data["orphans"] == 0
    assert data["attributed_rows"][0]["piece"] == item


def test_a_query_slice_is_never_added_to_the_page_total_it_came_from(conn):
    first, second = publish(conn, "itm_pages"), publish(conn, "itm_pages2")
    every_day(conn, first, 10)
    every_day(conn, second, 5)
    record(conn, first, value=6, day="2026-12-10", term="court notice")
    top = section(build(conn), "topics")
    assert top["basis"] == "totals" and "left out" in top["basis_note"]
    entry = top["entries"][0]
    assert (entry["sum"], entry["n"], entry["pieces"]) == (105, 14, 2)
    assert entry["sum"] != 111


def test_a_window_holding_only_query_rows_ranks_on_them_and_says_so(conn):
    item = publish(conn, "itm_slices")
    every_day(conn, item, 2, days=WEEK[:5], term="bail hearing")
    report = build(conn)
    top = section(report, "topics")
    assert top["basis"] == "queries" and "share of a page" in top["basis_note"]
    assert top["withheld"][0]["sum"] == 10
    text = reports.markdown(report)
    assert "one query's slice" in text or "share" in text


# ---------------------------------------------------------------------------------- metric choice


def test_the_ranking_metric_prefers_the_closer_claim_when_both_are_measured(conn):
    item = publish(conn, "itm_choice", domain="policy")
    every_day(conn, item, 4)
    every_day(conn, item, 400, metric="reach", platform="instagram")
    pick = reports.primary(reports.sample(conn, reports.window("weekly", today=TODAY)))
    assert pick["metric"] == "clicks" and pick["rows"] == 7
    assert "preference" in pick["why"]


def test_a_rate_and_a_rank_are_never_offered_as_ranking_metrics():
    assert "ctr" not in reports.PRIMARY_ORDER and "position" not in reports.PRIMARY_ORDER
    assert not {"ratio", "rank"} & set(reports.SUMMABLE_UNITS)


def test_a_metric_the_platform_never_stated_loses_to_one_it_did_even_when_it_is_louder(conn):
    loud = publish(conn, "itm_loud", domain="policy")
    quiet = publish(conn, "itm_quiet", domain="courts")
    every_day(conn, loud, 500, source="manual", metric="reach", platform="instagram")
    every_day(conn, quiet, 1, source="api", platform="website")
    pick = reports.primary(reports.sample(conn, reports.window("weekly", today=TODAY)))
    assert pick["metric"] == "clicks"
    assert pick["stated_rows"] == 7 and pick["rows"] == 7


def test_a_window_whose_only_evidence_is_hand_typed_ranks_on_nothing_at_all(conn):
    first, second = publish(conn, "itm_hand1"), publish(conn, "itm_hand2")
    for item in (first, second):
        every_day(conn, item, 8, source="manual")
    report = build(conn)
    pick = report["primary"]
    assert pick["metric"] == "" and pick["rows"] == 14 and pick["stated_rows"] == 0
    assert "not one of them was stated" in pick["why"]
    assert section(report, "topics")["entries"] == []
    assert "nothing rankable" in report["headline"]


# ------------------------------------------------------------------------------------------- gates


def test_four_rows_behind_a_subject_is_not_yet_a_finding_about_it(conn):
    first, second = publish(conn, "itm_g1", domain="elections"), publish(conn, "itm_g2",
                                                                         domain="elections")
    every_day(conn, first, 6, days=WEEK[:2])
    every_day(conn, second, 6, days=WEEK[2:4])
    top = section(build(conn), "topics")
    assert top["entries"] == []
    assert top["withheld"][0]["reason"] == (
        "4 stored row(s) of clicks behind it, and this report needs 5 before it recommends anything"
        " (§19)"
    )
    assert top["withheld"][0]["n"] == 4


def test_the_gate_is_the_owners_number_and_lowering_it_moves_the_line(conn):
    first, second = publish(conn, "itm_l1", domain="elections"), publish(conn, "itm_l2",
                                                                        domain="elections")
    every_day(conn, first, 6, days=WEEK[:2])
    every_day(conn, second, 6, days=WEEK[2:4])
    strict = build(conn)
    assert section(strict, "topics")["entries"] == []
    assert section(strict, "topics")["withheld"][0]["reason"].startswith("4 stored row(s)")
    loose = build(conn, minimum_n=3)
    # Two pieces × two days × 6 clicks: the subject's total, with n and the comparison count beside it.
    assert [(e["sum"], e["n"], e["pieces"]) for e in section(loose, "topics")["entries"]] == [
        (24, 4, 2)
    ]
    assert section(loose, "topics")["withheld"] == []
    assert loose["minimum_n"] == 3


def test_five_rows_from_one_article_is_a_measurement_of_that_article_not_of_its_topic(conn):
    item = publish(conn, "itm_solo", domain="tax")
    for index, day in enumerate(WEEK[:5]):
        record(conn, item, value=9, day=day, page=f"https://lexbrief.test/a{index}")
    top = section(build(conn), "topics")
    assert top["entries"] == []
    reason = top["withheld"][0]["reason"]
    assert "1 piece(s)" in reason and "rather than a comparison" in reason
    assert top["withheld"][0]["n"] == 5


def test_a_second_article_turns_the_same_numbers_into_a_comparison(conn):
    first, second = publish(conn, "itm_pair1", domain="tax"), publish(conn, "itm_pair2",
                                                                     domain="tax")
    for item, value in ((first, 9), (second, 3)):
        every_day(conn, item, value)
    entry = section(build(conn), "topics")["entries"][0]
    assert entry["subject"] == "tax" and (entry["pieces"], entry["n"], entry["sum"]) == (2, 14, 84)


def test_rows_nobody_checked_against_a_dashboard_recommend_nothing_even_when_there_are_plenty(conn):
    """Twenty-eight manual rows are still twenty-eight rows nobody verified against a dashboard."""
    first, second = publish(conn, "itm_m1", domain="parliament"), publish(conn, "itm_m2",
                                                                         domain="parliament")
    for item in (first, second):
        every_day(conn, item, 12, source="manual")
    report = build(conn)
    top = section(report, "topics")
    # The refusal is one sentence about the whole window rather than fourteen about one bucket each,
    # and it is printed: an empty section that does not say why reads like a week with no traffic.
    assert top["entries"] == [] and top["withheld"] == []
    assert "tagged manual" in top["empty_reason"]
    assert store.SOURCE_MEANING["manual"] in report["primary"]["why"]
    assert store.SOURCE_MEANING["manual"] in reports.markdown(report)


def test_a_subject_whose_rows_are_all_hand_typed_is_withheld_beside_one_that_is_not(conn):
    """The provenance gate runs per subject: the report may speak, but not about that topic."""
    for ident in ("itm_typed1", "itm_typed2"):
        every_day(conn, publish(conn, ident, domain="parliament"), 12, source="manual")
    for ident in ("itm_stated1", "itm_stated2"):
        every_day(conn, publish(conn, ident, domain="courts"), 4, source="api")
    top = section(build(conn), "topics")
    assert [entry["subject"] for entry in top["entries"]] == ["courts"]
    held = top["withheld"][0]
    assert held["subject"] == "parliament"
    assert (held["n"], held["pieces"], held["stated"]) == (14, 2, 0)
    assert store.SOURCE_MEANING["manual"] in held["reason"]


def test_one_platform_stated_row_out_of_fourteen_is_enough_to_speak_and_is_labelled(conn):
    first, second = publish(conn, "itm_mix1", domain="parliament"), publish(conn, "itm_mix2",
                                                                           domain="parliament")
    every_day(conn, first, 12, source="manual")
    every_day(conn, second, 4, source="imported")
    entry = section(build(conn), "topics")["entries"][0]
    assert entry["sources"] == ["imported", "manual"] and entry["stated"] == 7
    assert "hand-typed and unverified" in reports.markdown(build(conn))


def test_the_header_defines_the_source_tag_a_gate_refuses_on(conn):
    """"manual" is a word the report uses as a reason, so it cannot be left undefined.

    The definition belongs in the header rather than only inside one withheld line a reader may never
    reach, because the tag decides whether a section is allowed to recommend anything at all.
    """
    typed, stated = publish(conn, "itm_hdr1"), publish(conn, "itm_hdr2", domain="policy")
    every_day(conn, typed, 12, source="manual")
    every_day(conn, stated, 4, source="imported")
    report = build(conn)
    text = reports.markdown(report)
    assert store.SOURCE_MEANING["manual"] in text.split("## ")[0]
    assert "manual means" in text
    # Every refusal path names the metric it refused on, so an empty section is never unexplained.
    assert report["primary"]["refusal"] == ""
    empty = reports.primary({"attributed_rows": []})
    assert empty["metric"] == "" and empty["refusal"] and empty["stated_rows"] == 0


# -------------------------------------------------------------------------------- per-piece sections


def test_underperformers_ranks_the_quiet_page_not_the_short_lived_one(conn):
    """The whole reason this section is a mean: a two-day run outscores a quiet week on a total."""
    short = publish(conn, "itm_brief_run", domain="courts")
    steady = publish(conn, "itm_steady", domain="courts")
    for day in WEEK[:2]:
        for page in ("x", "y", "z"):
            record(conn, short, value=20, day=day, page=f"https://lexbrief.test/{page}{day}")
    every_day(conn, steady, 18)
    under = section(build(conn), "underperformers")
    sums = {entry["label"]: entry["sum"] for entry in under["entries"]}
    assert sums[f"{short[4:]} title"] < sums[f"{steady[4:]} title"]
    assert [entry["label"] for entry in under["entries"]] == [
        f"{steady[4:]} title",
        f"{short[4:]} title",
    ]
    assert under["entries"][0]["rank"] == 1 and under["entries"][0]["mean"] < 20


def test_a_piece_measured_on_one_day_is_new_rather_than_underperforming(conn):
    launch = publish(conn, "itm_launch")
    for page in ("a", "b", "c"):
        record(conn, launch, value=2, day=WEEK[3], page=f"https://lexbrief.test/{page}")
    record(conn, launch, value=2, day=WEEK[3], platform="website", page="")
    record(conn, launch, value=2, day=WEEK[3], platform="linkedin", page="")
    other = publish(conn, "itm_other_side", domain="policy")
    every_day(conn, other, 5)
    under = section(build(conn), "underperformers")
    withheld = {entry["label"]: entry["reason"] for entry in under["withheld"]}
    assert withheld[f"{launch[4:]} title"].startswith("its 5 row(s) come from 1 measured day(s)")
    assert [entry["label"] for entry in under["entries"]] == [f"{other[4:]} title"]


def test_a_draft_is_not_an_underperformer_it_is_unpublished(conn):
    draft, live = publish(conn, "itm_draft", state="drafting"), publish(conn, "itm_live")
    for item in (draft, live):
        every_day(conn, item, 1)
    under = section(build(conn), "underperformers")
    withheld = [entry for entry in under["withheld"] if entry["label"] == f"{draft[4:]} title"]
    assert len(withheld) == 1
    assert "has not gone out" in withheld[0]["reason"] and "Drafting" in withheld[0]["reason"]
    assert [entry["label"] for entry in under["entries"]] == [f"{live[4:]} title"]


def test_the_pieces_behind_a_topic_that_have_not_gone_out_are_counted_not_hidden(conn):
    live, draft = publish(conn, "itm_pub"), publish(conn, "itm_unpub", state="editing")
    for item in (live, draft):
        every_day(conn, item, 5)
    entry = section(build(conn), "topics")["entries"][0]
    assert entry["pieces"] == 2 and entry["unpublished_pieces"] == 1
    assert "1 of which has not gone out" in reports.markdown(build(conn))


# ------------------------------------------------------------------------------ refresh candidates


def test_a_page_search_put_on_page_two_is_a_candidate_with_its_stored_title(conn):
    item = publish(conn, "itm_deep")
    for day in WEEK:
        record(conn, item, value=18.0, day=day, metric="position")
        record(conn, item, value=2.0, day=day, metric="clicks")
        record(conn, item, value=300.0, day=day, metric="impressions")
    conn.execute(
        "INSERT INTO seo_records (item_id, slug, title_tag, meta_description, score, updated_at)"
        " VALUES (?, 'deep', 'Notice and the court', 'd', 71, ?)",
        (item, STAMP),
    )
    conn.commit()
    candidates = section(build(conn), "refresh")
    assert [entry["label"] for entry in candidates["entries"]] == [f"{item[4:]} title"]
    assert candidates["metric"] == "position" and candidates["threshold"] == 10.0
    assert candidates["entries"][0]["title_tag"] == "Notice and the court"
    assert candidates["entries"][0]["mean"] == pytest.approx(18.0)
    text = reports.markdown(build(conn))
    assert "derived click-through 0.67%" in text and "divided here" in text


def test_a_page_still_on_the_first_results_page_is_not_offered_as_a_refresh_job(conn):
    item = publish(conn, "itm_high")
    every_day(conn, item, 3.0, metric="position")
    candidates = section(build(conn), "refresh")
    assert candidates["entries"] == []
    reason = candidates["withheld"][0]["reason"]
    assert "still on the first results page" in reason and "worse than 10" in reason


def test_positions_are_averaged_and_never_added_up(conn):
    item = publish(conn, "itm_ranks")
    for index, day in enumerate(WEEK):
        record(conn, item, value=12.0 + index, day=day, metric="position")
    entry = section(build(conn), "refresh")["entries"][0]
    assert entry["mean"] == pytest.approx(15.0) and entry["sum"] == pytest.approx(105.0)
    text = reports.markdown(build(conn))
    assert "15.0 position" in text and "105" not in text


def test_the_refresh_section_speaks_even_when_nothing_in_the_window_can_be_summed(conn):
    item = publish(conn, "itm_only_rank")
    every_day(conn, item, 22.0, metric="position")
    report = build(conn)
    assert report["primary"]["metric"] == ""
    assert section(report, "topics")["entries"] == []
    assert [entry["mean"] for entry in section(report, "refresh")["entries"]] == [pytest.approx(22.0)]


def test_a_window_with_no_position_row_says_where_a_position_could_come_from(conn):
    every_day(conn, publish(conn, "itm_nosearch"), 4)
    refresh = section(build(conn), "refresh")
    assert refresh["entries"] == [] and refresh["considered"] == 0
    assert "Search Console" in refresh["empty_reason"]


# ---------------------------------------------------------------------------- printed claims and n


def test_every_recommendation_prints_the_number_of_rows_behind_it(conn):
    first, second = publish(conn, "itm_print1"), publish(conn, "itm_print2")
    every_day(conn, first, 9)
    every_day(conn, second, 4, platform="website")
    report = build(conn)
    assert report["recommendations"] and all(rec["n"] >= reports.DEFAULT_MINIMUM_N
                                             for rec in report["recommendations"])
    printed = ranked_lines(reports.render(report))
    assert printed and all(f"n={report['sections'][name]['entries'][0]['n']}" in "\n".join(printed)
                           for name in ("topics", "formats"))
    text = reports.markdown(report)
    for rec in report["recommendations"]:
        assert f"**{rec['subject']}**" in text
    assert all("row(s)" in line for line in text.split("\n") if line[:2].isdigit())


def test_a_derived_rate_prints_what_it_divided_rather_than_a_bare_percentage(conn):
    first, second = publish(conn, "itm_der1"), publish(conn, "itm_der2")
    for day in WEEK:
        record(conn, first, value=10, day=day)
        record(conn, first, value=200, day=day, metric="impressions")
        record(conn, second, value=5, day=day, platform="website")
    entry = section(build(conn), "topics")["entries"][0]
    assert entry["derived"] == {"clicks": 105.0, "impressions": 1400.0, "ctr": 0.075}
    assert "derived click-through 7.50% from 105 clicks over 1,400 impressions" in reports.markdown(
        build(conn)
    )


def test_a_subject_with_no_impressions_gets_no_rate_at_all(conn):
    first, second = publish(conn, "itm_norate1"), publish(conn, "itm_norate2")
    for item, value in ((first, 6), (second, 2)):
        every_day(conn, item, value)
    assert section(build(conn), "topics")["entries"][0]["derived"]["ctr"] is None
    assert "derived click-through" not in reports.markdown(build(conn))


def test_an_empty_window_prints_what_is_missing_instead_of_a_table_of_nothings(conn):
    report = build(conn, kind="daily", day=TODAY)
    assert report["sample"]["rows"] == 0 and report["recommendations"] == []
    assert "0 recommendation(s)" in report["headline"]
    text = reports.markdown(report)
    assert "Nothing was measured between" in text
    assert "nothing to report on yet" in "\n".join(report["next_steps"])
    for name in reports.SECTION_ORDER:
        assert section(report, name)["entries"] == []
        assert section(report, name)["empty_reason"]


def test_a_window_of_rows_that_belong_to_no_stored_piece_ranks_nothing(conn):
    record(conn, "itm_gone1", value=9, day=TODAY)
    record(conn, "itm_gone2", value=4, day=TODAY, platform="website")
    report = build(conn, kind="daily", day=TODAY)
    assert report["sample"]["rows"] == 2 and report["sample"]["attributed"] == 0
    assert report["recommendations"] == []
    assert not any(section(report, name)["entries"] for name in reports.SECTION_ORDER)
    assert "attached to a stored piece" in "\n".join(report["next_steps"])


def test_the_days_a_window_never_reached_are_named_rather_than_averaged_away(conn):
    first, other = publish(conn, "itm_gap"), publish(conn, "itm_far", domain="policy")
    for day in WEEK[:2]:
        record(conn, first, value=5, day=day)
        record(conn, first, value=5, day=day, platform="website")
        record(conn, other, value=5, day=day)
    report = build(conn, kind="window", day_from=WEEK[0], day_to=TODAY)
    joined = "\n".join(report["notes"])
    assert "newest stored row is 2026-12-06" in joined
    assert "5 of the 7 day(s) in the window hold no stored row" in joined


# ------------------------------------------------------------------------------------ filed reports


def test_generating_writes_one_markdown_per_window_and_replaces_it_on_a_rerun(conn, settings):
    every_day(conn, publish(conn, "itm_file"), 6)
    outcome = reports.generate(conn, settings, kind="weekly", today=TODAY, actor="owner")
    path = outcome["path"]
    assert path.endswith("weekly-2026-12-05_2026-12-11.md")
    assert reports.REPORTS_DIRNAME in path
    assert open(path, encoding="utf-8").read().startswith("# LexBrief weekly report")
    open(path, "a", encoding="utf-8").write("\nan edit nobody made\n")
    again = reports.generate(conn, settings, kind="weekly", today=TODAY)
    assert again["path"] == path and again["record"]["replaced"] is True
    assert "an edit nobody made" not in open(path, encoding="utf-8").read()
    assert conn.execute("SELECT COUNT(*) FROM analytics_reports").fetchone()[0] == 1


def test_a_daily_and_a_weekly_window_are_filed_as_different_reports(conn, settings):
    every_day(conn, publish(conn, "itm_two"), 3)
    reports.generate(conn, settings, kind="weekly", today=TODAY)
    reports.generate(conn, settings, kind="daily", day=TODAY)
    filed = reports.list_reports(conn)
    assert sorted(row["kind"] for row in filed) == ["daily", "weekly"]
    assert len({row["report_id"] for row in filed}) == 2


def test_a_dry_run_produces_the_whole_report_and_touches_neither_disk_nor_database(conn, settings):
    every_day(conn, publish(conn, "itm_dry"), 6)
    before = conn.execute("SELECT COUNT(*) FROM analytics_reports").fetchone()[0]
    outcome = reports.generate(conn, settings, kind="weekly", today=TODAY, dry_run=True)
    assert outcome["written"] is False and outcome["record"] is None
    assert "# LexBrief weekly report" in outcome["markdown"]
    assert not (settings.reports_root / reports.REPORTS_DIRNAME).exists()
    assert conn.execute("SELECT COUNT(*) FROM analytics_reports").fetchone()[0] == before


def test_building_a_report_writes_no_file_and_changes_no_row(conn, settings):
    every_day(conn, publish(conn, "itm_readonly"), 6)
    reports.generate(conn, settings, kind="weekly", today=TODAY)
    listed = sorted(str(path) for path in settings.reports_root.rglob("*"))
    counts = {
        table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in ("content_items", "content_versions", "analytics_reports", "provider_calls")
    }
    for _ in range(3):
        build(conn)
    assert sorted(str(path) for path in settings.reports_root.rglob("*")) == listed
    assert counts == {
        table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in counts
    }


def test_a_filed_report_is_free_and_keeps_every_refusal_it_made(conn, settings):
    thin = publish(conn, "itm_thin", domain="tax")
    record(conn, thin, value=3, day=TODAY)
    outcome = reports.generate(conn, settings, kind="daily", day=TODAY)
    row = conn.execute(
        "SELECT * FROM analytics_reports WHERE report_id = ?", (outcome["record"]["report_id"],)
    ).fetchone()
    assert row["cost_inr"] == 0
    assert row["kind"] == "daily" and row["minimum_n"] == reports.DEFAULT_MINIMUM_N
    assert (row["window_start"], row["window_end"]) == (TODAY, TODAY)
    assert row["summary"] == outcome["report"]["headline"]
    assert row["summary"].startswith("daily 2026-12-11:")
    withheld = json.loads(row["withheld_json"])
    assert withheld[0]["section"] == "topics" and "needs 5" in withheld[0]["reason"]
    assert json.loads(row["sample_json"])["sample"]["rows"] == 1


def test_an_actor_is_recorded_and_a_blank_rerun_does_not_erase_it(conn, settings):
    every_day(conn, publish(conn, "itm_actor"), 6)
    ident = reports.generate(conn, settings, kind="weekly", today=TODAY, actor="owner")["record"][
        "report_id"
    ]
    assert conn.execute(
        "SELECT actor FROM analytics_reports WHERE report_id = ?", (ident,)
    ).fetchone()[0] == "owner"
    reports.generate(conn, settings, kind="weekly", today=TODAY)
    assert conn.execute(
        "SELECT actor FROM analytics_reports WHERE report_id = ?", (ident,)
    ).fetchone()[0] == "owner"


def test_the_schema_takes_a_metered_report_row_but_refuses_a_negative_one(conn):
    conn.execute(
        "INSERT INTO analytics_reports (report_id, kind, minimum_n, sample_json,"
        " withheld_json, path, summary, actor, created_at, cost_inr) VALUES ('rpt_costly',"
        " 'daily', 5, '{}', '[]', '', '', '', '2026-12-11T09:00:00+00:00', 12)"
    )
    assert conn.execute(
        "SELECT cost_inr FROM analytics_reports WHERE report_id = 'rpt_costly'"
    ).fetchone()[0] == 12
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO analytics_reports (report_id, kind, minimum_n, sample_json,"
            " withheld_json, path, summary, actor, created_at, cost_inr) VALUES ('rpt_neg',"
            " 'daily', 5, '{}', '[]', '', '', '', '2026-12-11T09:00:00+00:00', -12)"
        )


def test_nothing_a_report_needs_has_been_charged_to_a_provider(conn, settings):
    every_day(conn, publish(conn, "itm_nocost"), 6)
    build(conn)
    reports.generate(conn, settings, kind="weekly", today=TODAY)
    assert conn.execute("SELECT COUNT(*) FROM provider_calls").fetchone()[0] == 0


def test_listing_and_latest_find_the_filed_reports_and_say_when_there_is_none(conn, settings):
    every_day(conn, publish(conn, "itm_list"), 6)
    reports.generate(conn, settings, kind="weekly", today=TODAY)
    reports.generate(conn, settings, kind="daily", day=TODAY)
    filed = reports.list_reports(conn)
    assert sorted(row["kind"] for row in filed) == ["daily", "weekly"]
    weekly = reports.latest(conn, kind="weekly")
    assert weekly["found"] is True and weekly["rows"] == 7 and weekly["path"].endswith(".md")
    assert weekly["withheld_count"] >= 1
    assert reports.latest(conn, kind="daily")["rows"] == 1
    missing = reports.latest(conn, kind="window")
    assert missing["found"] is False and "window report" in missing["why"]


def test_a_filed_report_survives_being_read_back_on_a_fresh_connection(conn, settings, tmp_path):
    path = tmp_path / "filed.db"
    writer = repo.connect(path)
    every_day(writer, publish(writer, "itm_durable"), 6)
    reports.generate(writer, settings, kind="weekly", today=TODAY)
    writer.close()
    reader = repo.connect(path)
    row = reports.latest(reader, kind="weekly")
    assert row["found"] is True
    assert row["payload"]["sample"]["rows"] == 7
    assert row["payload"]["primary"]["metric"] == "clicks"
    assert set(row["payload"]["counts"]) == set(reports.SECTION_ORDER)
    reader.close()


def test_the_reports_module_reaches_for_no_gateway_no_socket_and_no_ledger():
    """A report has to run while a brief is being written, so it may not queue anything at all."""
    source = inspect.getsource(reports)
    for banned in ("import socket", "urlopen", "gateway", "ollama", "record_call", "requests"):
        assert banned not in source, banned
    assert "import json" in source and "sqlite3.Connection" in source
