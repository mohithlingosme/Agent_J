"""What :mod:`lexbrief.analytics.store` promises, and the lies it makes impossible.

The migration plan names the failure mode for this table in five words — *"a hand-typed number
presented as if the platform reported it"* — and this module is the machinery that keeps that
sentence untrue. Thirteen things are tested here.

1. **A source is one of three words, and the schema says so.** ``api``, ``manual``, ``imported`` are
   a ``CHECK`` constraint rather than a convention, so a raw insert cannot talk its way past the
   distinction. The refusal message points at :func:`store.record_rollup`, because the caller who
   reaches for a fourth word is almost always trying to store this database's own row counts.
2. **A metric has to exist before it can be stored.** Every field in :data:`store.METRICS` declares
   its unit, which channels report it, whether up or down is good, and where a bound follows from
   the definition rather than from taste.
3. **A percentage typed into a ratio column is refused and told what to write instead.** ``3.4`` is
   not a bad CTR, it is ``3.4%`` in the wrong unit, and the refusal says ``0.034``.
4. **A number for a channel that has no such field is refused.** ``position`` belongs to Search
   Console alone; storing it against ``rss`` would be an invented number wearing a real label.
5. **Re-collecting a day updates its row; a different source is a different row.** The identity
   carries the source on purpose, so an API answer that contradicts what a person typed leaves both
   on the record instead of quietly overwriting the evidence.
6. **NaN and infinity are refused, not stored.** A spreadsheet that divides by zero impressions
   produces exactly those, and a poisoned mean looks identical to a real one in every listing.
7. **A bad line refuses itself instead of refusing the file**, with its row number and reason.
8. **Every aggregation prints its ``n``**, and mixing sources across one number is labelled rather
   than hidden — the caller's decision, stated.
9. **``group_by`` accepts column names, not expressions.** Grouping by ``day`` is a report; grouping
   by an arbitrary expression is how a ``position`` ends up averaged with a ``ctr`` and printed as a
   score.
10. **The rollup table stays separate**, defaults to ``local-db``, and never counts as an observation.
11. **Coverage is computed from the rows**, so a channel whose only numbers were written down reads
    as owner-supplied rather than as data.
12. **A search query is part of a row's identity, and a row without one is a different claim.** Two
    queries that brought traffic to one page are two facts; a page's total and one query's slice of
    it are not one number, so an aggregate says which of the two it added up.
13. **Nothing here reaches a network, a provider or an owner's real ``data/`` directory.** Every
    number in this file is a fake, and every database is in memory.

``cost_inr`` defaults to zero and refuses a negative value on the observations table, and that is
asserted below rather than assumed from the migration. (v6 lifted the zero pin so a metered amount
could be stored; the rows this module writes still carry zero.)
"""

from __future__ import annotations

import sqlite3

import pytest

from lexbrief.analytics import store
from lexbrief.storage.repo import connect

DAY = "2026-12-10"
LATER = "2026-12-11"
ITEM = "art_analytics01"
BRIEF = "brf_analytics01"


@pytest.fixture()
def conn():
    """The real v5 schema, empty. :func:`repo.connect` runs ``initialize_schema`` on open."""
    connection = connect(":memory:")
    yield connection
    connection.close()


def put(conn, **kwargs):
    """``store.record`` with the four fields every case below repeats."""
    values = {
        "day": DAY,
        "metric": "impressions",
        "value": 100,
        "source": "api",
        "platform": "search",
        "item_id": ITEM,
    }
    values.update(kwargs)
    return store.record(conn, **values)


def kind(fn, *args, **kwargs):
    """Run something expected to refuse, and hand back the ``kind`` it named.

    Asserting the kind rather than a phrase is the difference between a test that follows the code
    and a test that has to be rewritten every time a sentence is improved.
    """
    with pytest.raises(store.AnalyticsError) as excinfo:
        fn(*args, **kwargs)
    return excinfo.value


# --------------------------------------------------------------------- the metric allow-list


def test_every_metric_declares_the_four_things_a_report_needs():
    """A field nobody defined cannot be ranked on, so the table is checked against itself first."""
    assert store.METRICS, "an empty allow-list would refuse every real number"
    for name, spec in store.METRICS.items():
        assert name == name.strip().lower()
        assert spec["unit"], f"{name} has no unit"
        assert spec["meaning"], f"{name} has no description"
        assert spec["better"] in store.BETTER_MEANING, f"{name} does not say which way is good"
        assert spec["platforms"], f"{name} is not attributed to any channel"
        assert set(spec["platforms"]) <= set(store.PLATFORMS), f"{name} names a channel that is not one"
        bounds = spec.get("bounds")
        if bounds:
            low, high = bounds
            assert low is None or high is None or low <= high, f"{name} has inverted bounds"


def test_the_allow_list_is_printed_sorted():
    assert store.metric_names() == tuple(sorted(store.METRICS))
    assert store.require_metric("  CTR ") == "ctr", "a header's casing is not a new metric"


def test_an_undefined_metric_is_refused_with_the_list_attached(conn):
    """The refusal has to be self-teaching, or the caller guesses at spellings forever."""
    error = kind(store.record, conn, day=DAY, metric="engagement_score", value=7, source="api")
    assert error.kind == "unknown_metric"
    for name in store.metric_names():
        assert name in str(error)


def test_a_ratio_refuses_a_percentage_and_says_the_fix(conn):
    error = kind(store.check_value, "ctr", 3.4, platform="search")
    assert error.kind == "bad_value"
    assert "0.034" in str(error), "the refusal is useless unless it states the unit it wanted"
    assert store.check_value("ctr", 0.034, platform="search") == pytest.approx(0.034)
    assert store.check_value("ctr", 0, platform="search") == 0.0
    assert store.check_value("ctr", 1, platform="search") == 1.0
    assert kind(store.check_value, "ctr", 1.0001, platform="search").kind == "bad_value"


def test_a_rank_starts_at_one_and_belongs_to_search_only(conn):
    assert kind(store.check_value, "position", 0, platform="search").kind == "bad_value"
    assert store.check_value("position", 8.4, platform="search") == pytest.approx(8.4)
    error = kind(store.check_value, "position", 8.4, platform="website")
    assert error.kind == "metric_not_for_platform"
    assert "search" in str(error)


def test_counts_cannot_be_negative(conn):
    assert kind(store.check_value, "clicks", -4).kind == "bad_value"
    assert kind(store.check_value, "saves", -0.5, platform="instagram").kind == "bad_value"
    assert store.check_value("likes", 0, platform="instagram") == 0.0, "zero reactions is a real day"


def test_a_non_finite_number_is_refused_rather_than_stored(conn):
    """A divided-by-zero result in an imported CSV must not become a permanent poisoned mean."""
    for bad in (float("nan"), float("inf"), float("-inf")):
        assert kind(store.check_value, "impressions", bad).kind == "bad_value"
    assert kind(store.record, conn, day=DAY, metric="ctr", value=float("nan"), source="api")
    assert store.counts(conn)["total"] == 0, "a refused write leaves no row behind"


def test_a_missing_or_non_numeric_value_is_refused(conn):
    for bad in (None, "", "   ", True, False, "three"):
        error = kind(store.check_value, "clicks", bad)
        assert error.kind == "bad_value", f"{bad!r} should not read as a number"
    assert store.check_value("clicks", "12") == 12.0, "a CSV cell arrives as text and is still 12"


def test_a_metric_only_some_channels_report_cannot_be_stated_elsewhere(conn):
    error = kind(store.record, conn, day=DAY, metric="saves", value=4, source="manual", platform="rss")
    assert error.kind == "metric_not_for_platform"
    assert "instagram" in str(error)
    assert store.record(conn, day=DAY, metric="saves", value=4, source="manual", platform="instagram")


# --------------------------------------------------------------------------------- the source column


def test_a_source_is_one_of_three_words(conn):
    error = kind(store.record, conn, day=DAY, metric="clicks", value=3, source="confident_guess")
    assert error.kind == "unknown_source"
    assert "record_rollup" in str(error), "the usual reason for a fourth word is our own row counts"
    for name in store.SOURCES:
        assert store.require_source(name) == name


def test_the_schema_check_holds_without_the_module_agreeing(conn):
    """The distinction has to survive a caller who bypasses :func:`record` entirely."""
    for name in store.SOURCES:
        assert name in store.SOURCE_MEANING
    assert "local-db" in store.SOURCE_MEANING
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO analytics_observations"
            " (observation_id, day, metric, value, source, collected_at)"
            " VALUES ('obs_raw1', ?, 'clicks', 1, 'probably', '2026-12-10T00:00:00+00:00')",
            (DAY,),
        )


def test_the_row_defaults_to_zero_cost_and_refuses_a_negative_one(conn):
    row = put(conn)["row"]
    assert row["cost_inr"] == 0
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO analytics_observations"
            " (observation_id, day, metric, value, source, collected_at, cost_inr)"
            " VALUES ('obs_raw2', ?, 'clicks', 1, 'api', '2026-12-10T00:00:00+00:00', -5)",
            (DAY,),
        ), "v6 lifted the zero pin but a negative cost is still a bug, not a value"
    # A rollup has no cost column to write, which is the strongest form of the same rule: the
    # table that counts this machine's own rows cannot even record that it cost something.
    def columns_of(table):
        return [item[1] for item in conn.execute(f"PRAGMA table_info({table})").fetchall()]

    assert "cost_inr" in columns_of("analytics_observations")
    assert "cost_inr" not in columns_of("analytics_snapshots")


def test_the_plan_documented_trend_index_lands_where_its_columns_are(conn):
    """``DATABASE_MIGRATION_PLAN.md`` §4 wants ``(item_id, platform, observed_at)`` for trends.

    Those three columns live on the observations table rather than the day/scope rollup, so that is
    where the index is checked — a trend needs one row per measurement, not one per day.
    """
    shapes = [
        tuple(line[2] for line in conn.execute(f"PRAGMA index_info('{row[1]}')").fetchall())
        for row in conn.execute("PRAGMA index_list(analytics_observations)").fetchall()
    ]
    assert ("item_id", "platform", "observed_at") in shapes
    assert (
        "day", "item_id", "brief_id", "term", "page", "platform", "metric", "source"
    ) in shapes, (
        "the natural key is a uniqueness constraint, not just a convention inside record(). "
        "``term`` is in it because Search Console reports one row per query per page per day, and "
        "``page`` because it reports rows for URLs this database has no piece for — without either, "
        "the second one overwrites the first."
    )


def test_a_typed_number_and_a_platform_answer_are_two_rows(conn):
    """Collapsing them would delete the only evidence that the typed one was wrong."""
    typed = put(conn, value=42, source="manual")
    answered = put(conn, value=120, source="api")
    assert typed["created"] is True and answered["created"] is True
    assert typed["row"]["observation_id"] != answered["row"]["observation_id"]
    assert len(store.for_item(conn, ITEM)) == 2
    mixed = store.aggregate(conn, "impressions", platform="search")
    assert mixed["n"] == 2 and mixed["sources"] == ["api", "manual"] and mixed["mixed_sources"] is True


# ------------------------------------------------------------------------- identity and re-collection


def test_the_identity_is_a_pure_function_of_the_natural_key(conn):
    identity = store.observation_identity(
        day=DAY, metric="clicks", platform="search", item_id=ITEM, source="api"
    )
    again = store.observation_identity(
        day=DAY, metric="clicks", platform="search", item_id=ITEM, source="api"
    )
    assert identity == again and identity.startswith("obs_")
    assert put(conn, metric="clicks")["row"]["observation_id"] == identity
    other = store.observation_identity(
        day=LATER, metric="clicks", platform="search", item_id=ITEM, source="api"
    )
    assert other != identity, "a different day is a different measurement"
    named = store.observation_identity(
        day=DAY, metric="clicks", platform="search", item_id=ITEM, page="https://a.example/x",
        source="api",
    )
    assert named != identity, (
        "a row that says which address it came from is a different claim from one that does not, "
        "so the address belongs in the key rather than only in the printed detail"
    )


def test_recollecting_a_day_replaces_the_value_and_keeps_one_row(conn):
    first = put(conn, value=1000, collected_at="2026-12-10T06:00:00+00:00")
    second = put(conn, value=1100, collected_at="2026-12-11T06:00:00+00:00")
    assert first["created"] is True and second["created"] is False
    row = second["row"]
    assert row["value"] == 1100.0, "a corrected export is the normal reason for a second write"
    assert row["collected_at"] == "2026-12-11T06:00:00+00:00"
    assert store.counts(conn)["total"] == 1


def test_the_unit_and_provider_are_filled_from_the_declaration(conn):
    row = put(conn)["row"]
    assert row["unit"] == "count"
    assert row["provider_id"] == "search-console"
    assert store.provider_for("youtube") == "youtube-upload"
    local = put(conn, platform="website", item_id="")["row"]
    assert local["provider_id"] == "", "a locally counted number has no provider to name"


def test_detail_is_kept_as_a_mapping_and_text_is_trimmed(conn):
    row = put(
        conn,
        item_id=f"  {ITEM}\n",
        origin="data/imports/" + "x" * 600,
        detail={"query": "ai regulation india", "rows": 12},
    )["row"]
    assert row["item_id"] == ITEM, "an id with whitespace in it would never match again"
    assert len(row["origin"]) == 500
    assert row["detail"] == {"query": "ai regulation india", "rows": 12}
    assert row["metric_meaning"] and row["source_meaning"] and row["better_meaning"]


def test_a_row_without_a_day_is_refused(conn):
    for bad in ("", "10-12-2026", "2026/12/10", "2026-12", "yesterday"):
        assert kind(store.record, conn, day=bad, metric="clicks", value=1, source="api").kind == "bad_day"
    assert store.require_day(" 2026-12-10T06:00:00+00:00 ") == "2026-12-10"


# ---------------------------------------------------------------------------- the search query column


def test_two_queries_on_one_page_are_two_rows(conn):
    """The reason ``term`` joined the natural key: Search Console answers per query, per page, per day.

    Before the column existed the six-column UNIQUE let one page/day/metric hold a single row, so a
    second query's number overwrote the first and the store kept whichever write arrived last. That is
    not a rounding error; it is one query's traffic reported as another's.
    """
    total = put(conn, metric="impressions", value=400)
    other = put(conn, metric="clicks", value=12)
    query_a = put(conn, metric="impressions", value=90, term="ai regulation india")
    query_b = put(conn, metric="impressions", value=40, term="data protection act")
    assert query_a["created"] is True, "a per-query row is not the total row"
    assert query_b["created"] is True, "a second query is not the first query"
    ids = {row["observation_id"] for row in (total["row"], other["row"], query_a["row"], query_b["row"])}
    assert len(ids) == 4
    rows = store.list_rows(conn, metric="impressions")
    assert sorted(str(row["term"]) for row in rows) == [
        "",
        "ai regulation india",
        "data protection act",
    ]
    corrected = put(conn, metric="impressions", value=95, term="ai regulation india")
    assert corrected["created"] is False, "re-collecting one query still updates one row"
    assert corrected["row"]["value"] == 95.0
    assert len(store.list_rows(conn, metric="impressions")) == 3


def test_a_query_is_normalised_before_it_identifies_a_row(conn):
    assert store._term("  ai   regulation\tindia ") == "ai regulation india"
    assert store._term("SEO Tools") == "SEO Tools", "case is what the platform answered with"
    assert store._term(None) == ""
    assert "|" not in store._term("a|b|c"), (
        "deterministic_id joins the key parts with a pipe, so a query holding one could hash to an"
        " unrelated row's id and overwrite it"
    )
    assert store._term("x" * 900) == "x" * 200
    padded = put(conn, metric="clicks", value=7, term="  ai regulation india  ")
    plain = put(conn, metric="clicks", value=9, term="ai regulation india")
    assert padded["created"] is True and plain["created"] is False
    assert plain["row"]["value"] == 9.0, "padding must not make a second record of one query"


def test_a_page_total_and_a_query_slice_are_not_added_as_if_one_number(conn):
    put(conn, metric="impressions", value=400)
    put(conn, metric="impressions", value=90, term="ai regulation india")
    mixed = store.aggregate(conn, "impressions", platform="search")
    assert mixed["n"] == 2 and mixed["sum"] == 490.0
    assert mixed["term_rows"] == 1 and mixed["total_rows"] == 1 and mixed["terms"] == 1
    assert mixed["mixed_terms"] is True and "added together" in mixed["terms_note"]
    totals = store.aggregate(conn, "impressions", platform="search", totals_only=True)
    assert totals["n"] == 1 and totals["sum"] == 400.0 and totals["mixed_terms"] is False
    assert totals["terms"] == 0, "an empty term is not a query and must not count as one"
    assert totals["terms_note"] == store.TERM_MEANING["total"]
    slices = store.aggregate(conn, "impressions", platform="search", terms_only=True)
    assert slices["n"] == 1 and slices["sum"] == 90.0
    assert slices["terms_note"] == store.TERM_MEANING["slice"]
    assert len(store.values_for(conn, "impressions", totals_only=True)) == 1
    assert len(store.values_for(conn, "impressions", terms_only=True)) == 1
    one = store.aggregate(conn, "impressions", term="ai regulation india")
    assert one["sum"] == 90.0 and one["term_rows"] == 1 and one["total_rows"] == 0


def test_a_caller_cannot_ask_for_a_query_and_a_total_at_once(conn):
    put(conn, metric="impressions", value=400)
    put(conn, metric="impressions", value=90, term="ai regulation india")
    asks = (
        (store.aggregate, ("impressions",), {"term": "ai regulation india", "totals_only": True}),
        (store.aggregate, ("impressions",), {"totals_only": True, "terms_only": True}),
        (store.values_for, ("impressions",), {"term": "x", "terms_only": True}),
        (store.list_rows, (), {"term": "x", "totals_only": True}),
    )
    for fn, args, kwargs in asks:
        assert kind(fn, conn, *args, **kwargs).kind == "bad_term_filter"
    assert store.aggregate(conn, "impressions")["n"] == 2, (
        "no filter at all is a legitimate third answer; a contradictory one is not"
    )


def test_grouping_by_term_splits_the_page_from_its_queries(conn):
    for term, value in (("ai regulation india", 90), ("data protection act", 40), ("", 400)):
        put(conn, metric="impressions", value=value, term=term)
    out = store.aggregate(conn, "impressions", group_by="term")
    assert out["group_by"] == "term" and out["n"] == 3
    assert sum(int(group["n"]) for group in out["groups"]) == out["n"]
    by_term = {str(group["grouped"]): group for group in out["groups"]}
    assert by_term[""]["sum"] == 400.0 and by_term[""]["term_rows"] == 0
    assert by_term["ai regulation india"]["sum"] == 90.0
    assert by_term["ai regulation india"]["terms"] == 1
    assert out["total_rows"] == 1 and out["term_rows"] == 2


def test_coverage_sees_that_a_query_is_a_number_only_a_platform_can_give(conn):
    put(conn, metric="impressions", value=400)
    put(conn, metric="clicks", value=12, term="ai regulation india")
    cov = store.coverage(conn)
    assert cov["search"]["rows"] == 2 and cov["search"]["query_rows"] == 1
    assert cov["search"]["state"] == "api"
    assert cov["youtube"]["query_rows"] == 0, "no rows means no query rows, not unknown"


def test_a_printed_row_says_which_query_it_measures(conn):
    put(conn, metric="impressions", value=400)
    put(conn, metric="impressions", value=90, term="ai regulation india")
    lines = store.render_rows(store.list_rows(conn, metric="impressions"))
    assert "query" in lines[0], "the column header has to promise what the cells then say"
    shown = [line for line in lines[1:] if "ai regulation india" in line]
    assert len(shown) == 1 and len(lines) == 3, (
        "the total row prints without a query rather than borrowing the other one's label"
    )


# --------------------------------------------------------------------------------------- batches


def test_a_bad_line_refuses_itself_not_the_file(conn):
    outcome = store.record_many(
        conn,
        [
            dict(day=DAY, metric="clicks", value=10, source="api", platform="search", item_id=ITEM),
            dict(day=LATER, metric="clicks", value=20, source="api", platform="search", item_id=ITEM),
            dict(day=DAY, metric="vibes", value=3, source="api", platform="search", item_id=ITEM),
            dict(day=DAY, metric="ctr", value=41.5, source="api", platform="search", item_id=ITEM),
            dict(day=DAY, metric="clicks", value=1, source="telegram", platform="search"),
        ],
    )
    assert (outcome["created"], outcome["updated"]) == (2, 0)
    assert outcome["refused_count"] == 3 and outcome["attempted"] == 5
    assert [entry["row"] for entry in outcome["refused"]] == [3, 4, 5]
    assert [entry["kind"] for entry in outcome["refused"]] == [
        "unknown_metric",
        "bad_value",
        "unknown_source",
    ]
    assert store.counts(conn)["total"] == 2


def test_a_batch_reports_which_lines_it_updated(conn):
    store.record_many(
        conn,
        [
            dict(day=DAY, metric="clicks", value=10, source="api", platform="search", item_id=ITEM),
            dict(day=DAY, metric="clicks", value=14, source="api", platform="search", item_id=ITEM),
        ],
    )
    assert store.counts(conn)["total"] == 1
    empty = store.record_many(conn, [])
    assert empty["attempted"] == 0 and empty["refused"] == []


# ---------------------------------------------------------------------------- reads and aggregates


def test_list_rows_filters_and_orders_newest_first(conn):
    put(conn, day=DAY, metric="clicks", value=10)
    put(conn, day=LATER, metric="clicks", value=30)
    put(conn, day=LATER, metric="impressions", value=900, source="manual", item_id="art_other")
    assert [row["day"] for row in store.list_rows(conn)] == [LATER, LATER, DAY]
    assert len(store.list_rows(conn, metric="clicks")) == 2
    assert len(store.list_rows(conn, source="manual")) == 1
    assert len(store.list_rows(conn, item_id=ITEM)) == 2
    assert len(store.list_rows(conn, day_from=LATER)) == 2
    assert len(store.list_rows(conn, day_to=DAY)) == 1
    assert len(store.list_rows(conn, limit=2)) == 2
    assert store.list_rows(conn, brief_id="brf_missing") == []
    assert kind(store.list_rows, conn, metric="vibes").kind == "unknown_metric"
    assert kind(store.list_rows, conn, platform="tiktok").kind == "unknown_platform"


def test_a_piece_reads_in_chronological_order(conn):
    for day, value in ((DAY, 10), (LATER, 20), ("2026-12-12", 30)):
        put(conn, day=day, metric="clicks", value=value, brief_id=BRIEF)
    rows = store.for_item(conn, ITEM)
    assert [row["day"] for row in rows] == ["2026-12-10", "2026-12-11", "2026-12-12"]
    assert all(row["brief_id"] == BRIEF for row in rows)
    assert store.for_item(conn, ITEM, platform="youtube") == []
    assert store.for_item(conn, "art_missing") == []


def test_an_aggregate_always_prints_its_sample_size(conn):
    for day, value in ((DAY, 100), (LATER, 300), ("2026-12-12", 200)):
        put(conn, day=day, metric="clicks", value=value)
    out = store.aggregate(conn, "clicks", platform="search")
    assert out["n"] == 3 and out["days"] == 3
    assert out["sum"] == 600 and out["mean"] == pytest.approx(200)
    assert (out["low"], out["high"]) == (100.0, 300.0)
    assert (out["first_day"], out["last_day"]) == (DAY, "2026-12-12")
    assert out["unit"] == "count" and out["better"] == "higher"
    assert out["sources"] == ["api"] and out["mixed_sources"] is False


def test_an_aggregate_of_nothing_says_zero_rather_than_crashing(conn):
    out = store.aggregate(conn, "clicks", platform="search")
    assert out["n"] == 0 and out["sum"] == 0.0 and out["mean"] == 0.0
    assert out["sources"] == [] and out["days"] == 0
    assert store.aggregate(conn, "clicks", group_by="day")["groups"] == []


def test_grouping_only_accepts_names_and_the_groups_add_up(conn):
    put(conn, day=DAY, metric="clicks", value=10, platform="search")
    put(conn, day=DAY, metric="clicks", value=40, platform="website", item_id="art_b")
    put(conn, day=LATER, metric="clicks", value=7, platform="search", item_id="art_b")
    grouped = store.aggregate(conn, "clicks", group_by="platform")
    assert grouped["group_by"] == "platform"
    assert grouped["n"] == 3 and grouped["n"] == sum(g["n"] for g in grouped["groups"])
    assert {g["grouped"]: g["sum"] for g in grouped["groups"]} == {"search": 17.0, "website": 40.0}
    assert [g["grouped"] for g in grouped["groups"]][0] == "search", "the bigger sample leads the print"
    for name in ("platform", "source", "day", "item_id", "brief_id"):
        assert store.aggregate(conn, "clicks", group_by=name)["group_by"] == name
    for bad in ("value", "1", "platform || metric", "count(*)", "value DESC"):
        assert kind(store.aggregate, conn, "clicks", group_by=bad).kind == "bad_group"


def test_a_site_total_does_not_dilute_a_per_piece_mean(conn):
    """``item_only`` exists so a day's site-wide figure cannot be averaged with one article's."""
    put(conn, day=DAY, metric="impressions", value=100, item_id=ITEM)
    put(conn, day=LATER, metric="impressions", value=100, item_id="")
    per_piece = store.aggregate(conn, "impressions", platform="search")
    everything = store.aggregate(conn, "impressions", platform="search", item_only=False)
    assert per_piece["n"] == 1 and per_piece["sum"] == 100.0
    assert everything["n"] == 2 and everything["sum"] == 200.0
    assert len(store.values_for(conn, "impressions", platform="search")) == 1
    assert len(store.values_for(conn, "impressions", platform="search", item_only=False)) == 2


def test_the_rows_behind_a_statistic_are_reachable(conn):
    for day, value in ((DAY, 1), (LATER, 2)):
        put(conn, day=day, metric="clicks", value=value)
    rows = store.values_for(conn, "clicks", platform="search")
    assert [row["value"] for row in rows] == [1.0, 2.0]
    assert all(row["source"] == "api" for row in rows)


def test_a_refused_metric_or_day_is_named_before_the_query_runs(conn):
    assert kind(store.values_for, conn, "vibes").kind == "unknown_metric"
    assert kind(store.values_for, conn, "clicks", day_from="2026/12/01").kind == "bad_day"
    assert kind(store.aggregate, conn, "clicks", source="guess").kind == "unknown_source"
    assert kind(store.aggregate, conn, "clicks", platform="myspace").kind == "unknown_platform"


# --------------------------------------------------------------------------------------- the rollup


def test_a_rollup_defaults_to_local_db_and_is_not_reported(conn):
    outcome = store.record_rollup(conn, day=DAY, metrics={"briefs_written": 4, "approved": 3})
    row = outcome["row"]
    assert outcome["created"] is True
    assert row["source"] == "local-db"
    assert row["is_reported"] is False
    assert row["source_meaning"] == store.SOURCE_MEANING["local-db"]
    assert row["metrics"] == {"briefs_written": 4, "approved": 3}
    assert store.counts(conn)["total"] == 0, "a rollup is not an observation and is not counted as one"


def test_one_rollup_per_day_and_scope(conn):
    store.record_rollup(conn, day=DAY, metrics={"briefs_written": 4})
    again = store.record_rollup(conn, day=DAY, metrics={"briefs_written": 6})
    assert again["created"] is False
    assert again["row"]["metrics"] == {"briefs_written": 6}
    store.record_rollup(conn, day=DAY, scope="platform:search", metrics={"x": 1})
    assert len(store.list_rollups(conn)) == 2
    assert [row["scope"] for row in store.list_rollups(conn, scope="site")] == ["site"]


def test_a_rollup_cannot_be_given_a_new_kind_of_authority(conn):
    error = kind(store.record_rollup, conn, day=DAY, metrics={"a": 1}, source="industry_benchmark")
    assert error.kind == "unknown_source"
    for name in store.ROLLUP_SOURCES:
        assert store.record_rollup(conn, day=DAY, scope=name, metrics={"a": 1}, source=name)
    assert store.list_rollups(conn, scope="api")[0]["is_reported"] is True
    assert store.list_rollups(conn, scope="manual")[0]["is_reported"] is False


def test_a_rollup_keeps_only_values_json_can_hold(conn):
    row = store.record_rollup(
        conn, day=DAY, metrics={"good": 1, "text": "ok", "flag": True, "bad": object()}
    )["row"]
    assert "bad" not in row["metrics"]
    assert row["metrics"]["good"] == 1


# ------------------------------------------------------------------- counts, coverage, removal


def test_counts_names_the_window_the_data_covers(conn):
    put(conn, day=DAY, metric="clicks", value=1)
    put(conn, day="2026-12-12", metric="clicks", value=2, source="manual")
    put(conn, day=DAY, metric="impressions", value=90, platform="website", item_id="")
    store.record_rollup(conn, day=DAY, metrics={"briefs_written": 1})
    out = store.counts(conn)
    assert out["total"] == 3 and out["rollups"] == 1
    assert out["by_metric"] == {"clicks": 2, "impressions": 1}
    assert out["by_source"] == {"api": 2, "manual": 1}
    assert out["by_platform"] == {"search": 2, "website": 1}
    assert out["reported"] == 2, "only an api row is a platform's own answer"
    assert out["items"] == 1 and out["days"] == 2
    assert (out["first_day"], out["last_day"]) == ("2026-12-10", "2026-12-12")
    assert store.counts(conn)["reported"] == out["reported"]


def test_empty_database_reads_as_empty_rather_than_zero_rows(conn):
    out = store.counts(conn)
    assert out["total"] == 0 and out["by_metric"] == {} and out["by_source"] == {}
    assert out["first_day"] == "" and out["days"] == 0


def test_coverage_distinguishes_a_platform_answer_from_a_transcription(conn):
    cov = store.coverage(conn)
    assert cov["search"]["state"] == "no data" and cov["search"]["rows"] == 0
    put(conn, metric="reach", value=0, platform="instagram", source="manual", item_id="")
    cov = store.coverage(conn)
    assert cov["instagram"] == {
        "rows": 1,
        "reported": 0,
        "query_rows": 0,
        "urls": 0,
        "unattributed": 0,
        "last_day": DAY,
        "state": "owner-supplied only",
    }
    put(conn, metric="clicks", value=5, platform="search", source="api", item_id="")
    assert store.coverage(conn)["search"]["state"] == "api"
    assert set(store.coverage(conn)) == set(store.PLATFORMS)


def test_a_number_about_an_unmatchable_url_is_kept_and_counted(conn):
    """Two addresses this database knows nothing about must not share a row.

    An export is full of them — a tag page, a brief rejected before it was stored, a path that predates
    ``content_items`` — and the alternative to a ``page`` column was the first page's number silently
    becoming the second's. ``unattributed`` is what tells an owner how much of an import is like this.
    """
    first = "https://mohiths-brief.example/tag/bail/"
    second = "https://mohiths-brief.example/2024/05/older-piece/"
    put(conn, metric="clicks", value=7, item_id="", page=first)
    put(conn, metric="clicks", value=9, item_id="", page=second)
    assert store.counts(conn)["total"] == 2
    assert store.counts(conn)["pages"] == 2
    assert store.counts(conn)["items"] == 0, "two real URLs with no piece behind them"
    rows = store.values_for(conn, "clicks", platform="search", item_only=False)
    assert sorted(row["page"] for row in rows) == sorted([first, second])
    cov = store.coverage(conn)["search"]
    assert cov["urls"] == 2 and cov["unattributed"] == 2
    grouped = store.aggregate(
        conn, "clicks", item_only=False, group_by="page", totals_only=True
    )
    assert [entry["grouped"] for entry in grouped["groups"]] in ([first, second], [second, first])
    assert store.aggregate(conn, "clicks", page=first, item_only=False)["sum"] == 7.0


def test_a_page_normalises_only_whitespace_because_a_url_is_the_platforms_word(conn):
    """``http`` and ``https`` are two listings to Google, so they stay two rows here."""
    spaced = put(conn, metric="clicks", value=4, item_id="", page="  https://a.example/x  ")
    plain = put(conn, metric="clicks", value=5, item_id="", page="https://a.example/x")
    assert spaced["created"] is True and plain["created"] is False
    assert plain["row"]["page"] == "https://a.example/x"
    other = put(conn, metric="clicks", value=6, item_id="", page="http://a.example/x")
    assert other["created"] is True, "a different scheme is a different listing, not a typo to merge"
    with_pipe = put(conn, metric="clicks", value=7, item_id="", page="https://a.example/x|y")
    assert "|" not in with_pipe["row"]["page"], (
        "deterministic_id joins the key on a pipe, so a URL holding one could hash onto another row"
    )


def test_removing_a_rejected_piece_takes_its_numbers_with_it(conn):
    put(conn, metric="clicks", value=5, brief_id=BRIEF)
    put(conn, day=LATER, metric="clicks", value=6, brief_id=BRIEF)
    put(conn, day=DAY, metric="clicks", value=7, item_id="art_keep", brief_id="brf_keep")
    assert store.remove_for_item(conn, ITEM) == 2
    assert store.counts(conn)["total"] == 1
    assert store.aggregate(conn, "clicks", platform="search")["n"] == 1
    assert store.remove_for_item(conn, ITEM) == 0
    assert store.remove_for_item(conn, "brf_keep") == 1, "a brief id reaches the same rows"


# ------------------------------------------------------------------------------------- rendering


def test_the_printed_allow_list_is_the_enforced_one():
    lines = store.render_metrics()
    assert lines[0].startswith("metric")
    assert len(lines) == 1 + len(store.METRICS)
    for name, spec in store.METRICS.items():
        line = next(line for line in lines if line.startswith(name))
        assert spec["unit"] in line
        assert store.BETTER_MEANING[spec["better"]] in line
        assert ", ".join(spec["platforms"]) in line


def test_rendered_rows_always_show_where_a_number_came_from(conn):
    assert store.render_rows([]) == ["no analytics observations"]
    put(conn, metric="position", value=8.5, source="imported", origin="data/imports/gsc.csv")
    put(conn, metric="clicks", value=120, source="api")
    lines = store.render_rows(store.list_rows(conn))
    assert len(lines) == 3
    assert "api" in lines[1] and "imported" in lines[2]
    assert "position" in "".join(lines) and ITEM in "".join(lines)


def test_a_hydrated_row_carries_the_words_the_panel_prints(conn):
    row = put(conn, metric="ctr", value=0.041, source="manual")["row"]
    assert row["better"] == "higher"
    assert row["better_meaning"] == "up is good"
    assert "fraction" in row["metric_meaning"]
    assert row["source_meaning"] == "a person wrote this down; nobody checked it against a dashboard"
    assert row["is_reported"] is False, "manual is the one source that is never a platform's answer"
