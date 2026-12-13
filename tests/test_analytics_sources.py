"""What :mod:`lexbrief.analytics.sources` will and will not claim about a publisher.

The phase-7 rule this file exists to enforce is that source health is *derived from recorded
outcomes*, never from a fresh probe. Ten promises are tested.

1. **A check opens no socket.** ``socket.socket`` is patched to raise for the whole test, so the
   suite fails loudly if health ever decides to go and look.
2. **A source nobody crawled is ``unobserved``, not ``ok``** — the registry is the list of things this
   build *could* crawl, and an empty answer is stated as an empty answer.
3. **The newest recorded attempt decides**, and an older failure does not haunt a newer success.
4. **``partial`` breaks a failure streak** — a source that stored 3 of 12 URLs is reachable, and
   calling it failing would bury the one signal a streak carries.
5. **Old evidence is ``stale``, not healthy**, and the window is a parameter rather than an opinion.
6. **An HTTP code is printed only when a failure named one** — ``0`` means "no code was recorded",
   and the renderers print it as ``—`` so an unknown never reads as a real status.
7. **A file that cannot be read is reported as a gap**, not as zero articles.
8. **Every state names the evidence it rests on**, and the evidence paths are the real ones.
9. **``observe`` stores one row per check and history survives**, because a fortnight of failures is
   only visible if each day's row was kept.
10. **A streak never outruns the reports that were read** — a run that fills the read window prints
    as ``12+``, because the build knows it stopped looking, not that nothing happened before.

Nothing here touches ``data/``: reports and raw files are written into ``tmp_path``, and the
database is in memory.
"""

from __future__ import annotations

import json
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest

from lexbrief.analytics import sources
from lexbrief.storage.repo import connect

NOW = "2026-12-10T09:00:00+00:00"
REGISTRY = {
    "mint": {"source": "mint", "display_name": "Mint", "domain": "mint.live", "kind": "rss",
             "base_url": "https://mint.live"},
    "rbi": {"source": "rbi", "display_name": "RBI", "domain": "rbi.org.in", "kind": "html",
            "base_url": "https://rbi.org.in"},
    "livelaw": {"source": "livelaw", "display_name": "Live Law", "domain": "livelaw.in",
                "kind": "rss", "base_url": "https://livelaw.in"},
}


@pytest.fixture()
def conn():
    connection = connect(":memory:")
    yield connection
    connection.close()


@pytest.fixture()
def world(tmp_path, monkeypatch):
    """A data tree in a temp directory, and a three-source registry that is not the real one.

    The registry is replaced so the states below are countable; one later test runs against the real
    registry to prove the module reads that list rather than a copy of its own.
    """
    root = tmp_path / "data"
    (root / "reports" / "scraper").mkdir(parents=True)
    (root / "reports" / "journalist").mkdir(parents=True)
    (root / "raw").mkdir(parents=True)
    settings = SimpleNamespace(reports_root=root / "reports", raw_root=root / "raw")
    monkeypatch.setattr(sources, "registry", lambda: dict(REGISTRY))
    return settings


def write_report(settings, run_id, at, entries):
    """A scraper report in the shape ``controller.run_selection`` really writes."""
    path = Path(settings.reports_root) / "scraper" / f"{run_id}.json"
    path.write_text(
        json.dumps(
            {
                "run_id": run_id,
                "started_at": at,
                "finished_at": at,
                "sources": [
                    {
                        "name": name,
                        "domain": REGISTRY.get(name, {}).get("domain", "example.com"),
                        "status": row.get("status", "ok"),
                        "engine": "rss",
                        "discovered": row.get("discovered", 10),
                        "attempted": row.get("attempted", 10),
                        "stored": row.get("stored", 5),
                        "merged_total": row.get("merged_total", 100),
                        "failures": [
                            {"stage": "article", "url": "https://x/1", "reason": reason}
                            for reason in row.get("reasons", [])
                        ],
                    }
                    for name, row in entries.items()
                ],
            }
        ),
        encoding="utf-8",
    )
    return path


def write_raw(settings, name, articles=(), failures=None):
    """``data/raw/<name>/articles.json`` and ``failed.json``, exactly as the crawler leaves them."""
    directory = Path(settings.raw_root) / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "articles.json").write_text(json.dumps(list(articles)), encoding="utf-8")
    if failures is not None:
        (directory / "failed.json").write_text(json.dumps(list(failures)), encoding="utf-8")
    return directory


_COUNTER = 0


def add_article(conn, url, source="mint", ingested_at=NOW, published_at="2026-12-09"):
    global _COUNTER
    _COUNTER += 1
    slot = _COUNTER
    conn.execute(
        """
        INSERT INTO articles (article_id, source, domain, url, title, cleaned_text,
                              content_hash, published_at, ingested_at)
        VALUES (?, ?, ?, ?, 'A headline', 'Body text long enough to store.', ?, ?, ?)
        """,
        (f"art_{slot:05d}", source, REGISTRY.get(source, {}).get("domain", "x"),
         url, f"hash_{slot:05d}", published_at, ingested_at),
    )
    conn.commit()


def row_for(rows, name):
    return next(row for row in rows if row["source"] == name)


# ------------------------------------------------------------------------ nothing reaches the network


def test_a_health_check_cannot_open_a_socket(conn, world, monkeypatch):
    tried: list[str] = []

    def refuse(*args, **kwargs):
        tried.append(str(args[:1]))
        raise AssertionError("source health is not allowed to go and look")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    rows = sources.derive(conn, world, at=NOW)
    assert len(rows) == 3
    assert sources.observe(conn, world, at=NOW)["written"] == 3
    assert sources.history(conn, "mint")
    assert tried == [], "not one attempt to reach a host"


def test_the_module_names_no_way_to_reach_a_host():
    """Checked against the source text, because "it never calls that" should not need trusting.

    A reader of the RUNBOOK is told this check costs no request; this test is what makes that
    sentence expensive to break.
    """
    text = Path(sources.__file__).read_text(encoding="utf-8")
    for forbidden in ("urlopen", "create_connection", "socket.socket", "http.client", "urllib"):
        assert forbidden not in text, f"{sources.__name__} mentions {forbidden}"


def test_the_real_registry_is_the_list_that_gets_checked(conn, world, monkeypatch):
    """A private copy of the source list is exactly the drift this test forbids."""
    monkeypatch.undo()
    from lexbrief.scraper import registry as scraper_registry

    names = sources.source_names()
    assert names == scraper_registry.source_names()
    assert "mint" in names and len(names) >= 13
    rows = sources.derive(conn, world, at=NOW)
    assert {row["source"] for row in rows} == set(names)


# ------------------------------------------------------------------------------------- unobserved


def test_a_source_nobody_crawled_is_unobserved_rather_than_fine(conn, world):
    result = sources.observe(conn, world, at=NOW)
    assert result["summary"]["unobserved"] == 3
    for row in result["rows"]:
        assert row["state"] == "unobserved"
        assert row["age_days"] == -1
        assert row["evidence"] == []
        assert "no crawl report" in row["why"]
    stored = sources.latest(conn)
    assert {name: item["status"] for name, item in stored.items()} == {
        "mint": "unobserved", "rbi": "unobserved", "livelaw": "unobserved",
    }


def test_the_unobserved_answer_names_the_command_that_would_change_it(conn, world):
    steps = sources.steps(sources.derive(conn, world, at=NOW))
    assert len(steps) == 3
    assert all(step.startswith("scripts\\scrape.cmd --source ") for step in steps)
    assert not any("--verbose" in step for step in steps), "only flags the real CLI has"


def test_an_empty_articles_file_is_not_evidence_of_a_crawl(conn, world):
    write_raw(world, "mint", articles=[])
    row = row_for(sources.derive(conn, world, at=NOW), "mint")
    assert row["state"] == "unobserved"
    assert row["items"] == 0
    assert "no fetched article" in row["why"]


# -------------------------------------------------------------------------------- last attempt wins


def test_the_newest_recorded_attempt_decides_the_state(conn, world):
    write_report(world, "scr_old", "2026-12-06T09:00:00+00:00", {"mint": {"status": "failed", "stored": 0}})
    write_report(world, "scr_new", "2026-12-09T09:00:00+00:00", {"mint": {"status": "ok", "stored": 7}})
    row = row_for(sources.derive(conn, world, at=NOW), "mint")
    assert row["state"] == "ok"
    assert row["attempts"] == 2
    assert row["consecutive_failures"] == 0
    assert row["report_run"] == "scr_new"
    assert row["stored"] == 7
    assert "scr_new.json" in row["why"]


def test_a_source_whose_newest_attempt_stored_nothing_is_failing(conn, world):
    for run_id, day in (("scr_1", "2026-12-07"), ("scr_2", "2026-12-08"), ("scr_3", "2026-12-09")):
        write_report(
            world,
            run_id,
            f"{day}T09:00:00+00:00",
            {"rbi": {"status": "failed", "stored": 0, "reasons": ["HTTP 403"]}},
        )
    row = row_for(sources.derive(conn, world, at=NOW), "rbi")
    assert row["state"] == "failing"
    assert row["consecutive_failures"] == 3
    assert row["http_status"] == 403
    assert "3 attempts in a row" in row["why"]


def test_a_partial_attempt_breaks_a_failure_streak(conn, world):
    write_report(world, "scr_1", "2026-12-07T09:00:00+00:00", {"mint": {"status": "failed", "stored": 0}})
    write_report(world, "scr_2", "2026-12-08T09:00:00+00:00", {"mint": {"status": "failed", "stored": 0}})
    write_report(world, "scr_3", "2026-12-09T09:00:00+00:00", {"mint": {"status": "partial", "stored": 3}})
    row = row_for(sources.derive(conn, world, at=NOW), "mint")
    assert row["state"] == "partial"
    assert row["consecutive_failures"] == 0, "a source that stored 3 of 12 URLs is reachable"


def test_an_attempt_that_was_clean_but_found_nothing_is_empty(conn, world):
    write_report(world, "scr_1", NOW, {"livelaw": {"status": "empty", "stored": 0}})
    row = row_for(sources.derive(conn, world, at=NOW), "livelaw")
    assert row["state"] == "empty"
    assert "0 stored" in row["why"]


def test_only_the_newest_reports_are_read(conn, world, monkeypatch):
    monkeypatch.setattr(sources, "REPORTS_READ", 2)
    for index in range(5):
        write_report(
            world,
            f"scr_{index}",
            f"2026-12-0{index + 1}T09:00:00+00:00",
            {"mint": {"status": "failed", "stored": 0}},
        )
    row = row_for(sources.derive(conn, world, at=NOW), "mint")
    assert row["attempts"] == 2, "the window is a real limit, not a suggestion"


# ------------------------------------------------------------------------------------------- staleness


def test_evidence_older_than_the_window_is_stale(conn, world):
    write_report(world, "scr_old", "2026-09-01T09:00:00+00:00", {"mint": {"status": "ok", "stored": 4}})
    row = row_for(sources.derive(conn, world, at=NOW), "mint")
    assert row["state"] == "stale"
    assert row["age_days"] == 100
    assert "100 day" in row["why"]
    wide = row_for(sources.derive(conn, world, stale_days=200, at=NOW), "mint")
    assert wide["state"] == "ok", "the window is a parameter the caller sets, not a hidden opinion"


def test_a_run_that_named_a_source_as_failing_decides_when_no_report_does(conn, world):
    conn.execute(
        "INSERT INTO runs (run_id, command, started_at, finished_at, status, stats_json, error)"
        " VALUES ('run_journal', 'run-journalist', '2026-12-09T02:00:00+00:00',"
        " '2026-12-09T03:00:00+00:00', 'partial',"
        " '{\"stages\": {\"scrape\": \"partial\", \"briefs\": \"ok\"}}', '')"
    )
    report = Path(world.reports_root) / "journalist" / "run_journal.json"
    report.write_text(
        json.dumps(
            {
                "run_id": "run_journal",
                "stages": {
                    "scrape": {
                        "status": "partial",
                        "sources": 3,
                        "stored": 11,
                        "failures": 4,
                        "failed_sources": ["rbi"],
                        "report_file": str(Path(world.reports_root) / "scraper" / "run_journal.json"),
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    row = row_for(sources.derive(conn, world, at=NOW), "rbi")
    assert row["state"] == "failing"
    assert "run_journal" in row["why"]
    assert row["evidence"], "the run row is itself the evidence and is named as such"
    assert row_for(sources.derive(conn, world, at=NOW), "mint")["state"] == "unobserved"


def test_a_run_row_without_a_scrape_stage_is_not_a_crawl(conn, world):
    conn.execute(
        "INSERT INTO runs (run_id, command, started_at, finished_at, status, stats_json, error)"
        " VALUES ('run_briefs', 'generate-briefs', '2026-12-09T02:00:00+00:00',"
        " '2026-12-09T03:00:00+00:00', 'ok', '{\"stages\": {\"briefs\": \"ok\"}}', '')"
    )
    assert sources.last_crawl_run(conn, world) == {}
    assert row_for(sources.derive(conn, world, at=NOW), "mint")["state"] == "unobserved"


# ------------------------------------------------------------------------------- the failure details


def test_an_http_code_is_only_printed_when_a_failure_named_one(conn, world):
    write_report(
        world, "scr_a", NOW, {"mint": {"status": "failed", "stored": 0, "reasons": ["HTTP 503"]}}
    )
    write_report(world, "scr_b", NOW, {"rbi": {"status": "failed", "stored": 0, "reasons": ["timed out"]}})
    rows = sources.derive(conn, world, at=NOW)
    assert row_for(rows, "mint")["http_status"] == 503
    assert row_for(rows, "rbi")["http_status"] == 0
    lines = sources.render_rows(rows)
    body = "\n".join(lines)
    assert "503" in body
    assert body.splitlines()[2].count("—") >= 1, "no code is printed as a dash, never as 0"


def test_a_status_is_read_from_the_failure_file_when_no_report_exists(conn, world):
    write_raw(world, "mint", articles=[], failures=[{"stage": "discover", "url": "https://x",
                                                     "reason": "HTTP 429 Too Many Requests"}])
    row = row_for(sources.derive(conn, world, at=NOW), "mint")
    assert row["state"] == "failing"
    assert row["http_status"] == 429
    assert row["failures"] == 1


def test_the_state_words_are_printed_from_one_table():
    assert set(sources.STATE_MEANING) == set(sources.STATES)
    assert all(sources.STATE_MEANING[state] for state in sources.STATES)


# ------------------------------------------------------------------------------------ the two counters


def test_items_and_new_items_are_different_numbers(conn, world):
    write_raw(world, "mint", articles=[{"url": f"https://mint.live/{i}", "title": "t",
                                        "published_at": "2026-12-08"} for i in range(40)])
    write_report(world, "scr_1", NOW, {"mint": {"status": "ok", "stored": 5, "merged_total": 45}})
    row = row_for(sources.derive(conn, world, at=NOW), "mint")
    assert row["items"] == 40, "what the source has on disk"
    assert row["new_items"] == 5, "what the deciding attempt stored"
    assert row["newest_article_date"] == "2026-12-08"


def test_the_database_is_evidence_in_its_own_right(conn, world):
    add_article(conn, "https://mint.live/a", source="mint", ingested_at="2026-12-09T05:00:00+00:00")
    add_article(conn, "https://mint.live/b", source="mint", ingested_at="2026-12-08T05:00:00+00:00")
    row = row_for(sources.derive(conn, world, at=NOW), "mint")
    assert row["db_rows"] == 2
    assert row["state"] == "ok", "articles stored without a report are still a recorded outcome"
    assert row["evidence"] == ["articles table"]
    assert "articles table" in row["evidence"]


def test_a_source_name_is_matched_whatever_case_it_was_stored_in(conn, world):
    add_article(conn, "https://MINT.live/c", source="MINT")
    assert row_for(sources.derive(conn, world, at=NOW), "mint")["db_rows"] == 1


# ------------------------------------------------------------------------------------------------ gaps


def test_an_unreadable_file_is_reported_as_a_gap_not_as_zero(conn, world):
    directory = write_raw(world, "mint", articles=[{"url": "https://mint.live/a"}])
    (directory / "articles.json").write_text("{ not json", encoding="utf-8")
    (directory / "failed.json").write_text("nope", encoding="utf-8")
    row = row_for(sources.derive(conn, world, at=NOW), "mint")
    assert row["items"] == 0
    assert len(row["gaps"]) == 2
    assert all("not a readable" in gap for gap in row["gaps"])
    assert row["state"] == "unobserved", "an unreadable file is not evidence of an empty source"


def test_a_corrupt_report_is_skipped_and_named(world):
    path = Path(world.reports_root) / "scraper" / "bad.json"
    path.write_text('{"sources": [', encoding="utf-8")
    write_report(world, "good", NOW, {"mint": {"status": "ok", "stored": 2}})
    out = sources.report_history(Path(world.reports_root))
    assert [Path(name).name for name in out["files"]] == ["good.json"]
    assert [Path(name).name for name in out["unreadable"]] == ["bad.json"]
    assert list(out["entries"]) == ["mint"]


def test_a_missing_directory_is_an_empty_answer_not_an_error(conn, world, tmp_path):
    settings = SimpleNamespace(reports_root=tmp_path / "nowhere", raw_root=tmp_path / "nothing")
    rows = sources.derive(conn, settings, at=NOW)
    assert [row["state"] for row in rows] == ["unobserved"] * 3
    assert sources.report_history(Path(settings.reports_root)) == {
        "entries": {}, "files": [], "unreadable": [], "truncated": False
    }


def test_a_streak_that_fills_the_window_is_printed_as_a_minimum(conn, world, monkeypatch):
    """Twelve reports read, twelve failures: the streak is *at least* twelve, and says so.

    Without the plus sign the number is a lie of the friendliest kind — it looks like knowledge of
    the fourth week of failures when the build never opened those files.
    """
    monkeypatch.setattr(sources, "REPORTS_READ", 2)
    for index in range(3):
        write_report(
            world,
            f"scr_{index}",
            NOW,
            {"mint": {"status": "failed", "stored": 0, "reasons": ["HTTP 503"]}},
        )
    history = sources.report_history(Path(world.reports_root))
    assert history["truncated"] is True, "a third report exists and was not read"
    row = row_for(sources.derive(conn, world, at=NOW), "mint")
    assert row["consecutive_failures"] == 2
    assert row["streak_capped"] is True
    assert row["streak_text"] == "2+"
    assert "2+ attempts in a row" in row["why"]
    body = "\n".join(sources.render_rows([row]))
    assert "2+ attempts in a row" in body
    assert body.count("attempts in a row") == 1, "the narrow cell moves the streak, not repeats it"
    assert "\n".join(sources.steps([row])).count("2+ in a row stored nothing") == 1
    markdown = sources.render_markdown([row], tally_out=sources.tally([row]))
    assert "×2+" in markdown
    assert "A `+` means" in markdown, "the marker is defined where it is printed"
    stored = sources.observe(conn, world, at=NOW)
    assert row_for(stored["rows"], "mint")["streak_capped"] is True
    row = conn.execute("SELECT detail FROM source_health WHERE source = 'mint'").fetchone()
    assert "so it is a minimum" in row["detail"]
    again = sources.history(conn, "mint")[0]
    assert "attempts in a row" in again["detail"], "the streak survives being read back"
    assert "2+ attempts in a row" in sources.render_rows([again])[1]


def test_a_streak_shorter_than_the_window_is_printed_as_an_exact_count(conn, world, monkeypatch):
    """Two failures behind a third report that broke the run: the number is a fact, not a floor."""
    monkeypatch.setattr(sources, "REPORTS_READ", 3)
    write_report(world, "scr_0", "2026-12-08T09:00:00+00:00", {"mint": {"status": "partial",
                                                                       "stored": 3}})
    write_report(world, "scr_1", "2026-12-09T09:00:00+00:00", {"mint": {"status": "failed",
                                                                       "stored": 0}})
    write_report(world, "scr_2", NOW, {"mint": {"status": "failed", "stored": 0}})
    row = row_for(sources.derive(conn, world, at=NOW), "mint")
    assert row["consecutive_failures"] == 2
    assert row["streak_capped"] is False
    assert row["streak_text"] == "2"
    assert "2 attempts in a row" in row["why"]
    assert "+ attempts" not in row["why"], "an exact count earns no plus"


def test_a_fresh_file_date_does_not_hide_an_old_record(conn, world):
    """Copying a data tree refreshes mtimes; it must not make a dead source read as just checked.

    The date the crawler wrote inside the report is the one staleness is measured against, so a
    restored backup cannot reset the clock on a source that stopped answering months ago.
    """
    write_report(world, "scr_old", "2026-06-01T09:00:00+00:00", {"mint": {"status": "ok", "stored": 4}})
    row = row_for(sources.derive(conn, world, at=NOW), "mint")
    assert row["state"] == "stale"
    assert row["newest_evidence"] == "2026-06-01T09:00:00"
    assert row["age_days"] > 150


# ---------------------------------------------------------------------------------------- stored history


def test_observe_stores_one_row_per_check_and_keeps_history(conn, world):
    first = sources.observe(conn, world, at="2026-12-08T09:00:00+00:00")
    assert first["written"] == 3 and sorted(first["changed"]) == ["livelaw", "mint", "rbi"]
    write_report(world, "scr_1", "2026-12-09T09:00:00+00:00", {"mint": {"status": "ok", "stored": 6}})
    second = sources.observe(conn, world, at="2026-12-09T09:30:00+00:00")
    assert second["changed"] == ["mint"], "only the source whose state moved is reported as changed"
    assert sources.stored(conn) == {
        "rows": 6,
        "sources": 3,
        "first_check": "2026-12-08T09:00:00",
        "last_check": "2026-12-09T09:30:00",
    }
    history = sources.history(conn, "mint")
    assert [item["checked_at"] for item in history] == ["2026-12-09T09:30:00", "2026-12-08T09:00:00"]
    assert history[0]["status"] == "ok" and history[1]["status"] == "unobserved"
    assert history[0]["state_meaning"] == sources.STATE_MEANING["ok"]
    assert len(sources.history(conn, "mint", limit=1)) == 1


def test_a_repeated_check_is_written_but_not_counted_as_a_change(conn, world):
    sources.observe(conn, world, at="2026-12-08T09:00:00+00:00")
    again = sources.observe(conn, world, at="2026-12-09T09:00:00+00:00")
    assert again["changed"] == []
    assert sources.stored(conn)["rows"] == 6


def test_the_same_check_twice_in_one_second_replaces_rather_than_dupes(conn, world):
    sources.observe(conn, world, at=NOW)
    write_report(world, "scr_1", NOW, {"mint": {"status": "ok", "stored": 6}})
    sources.observe(conn, world, at=NOW)
    assert sources.stored(conn)["rows"] == 3
    assert sources.latest(conn)["mint"]["status"] == "ok"


def test_a_stored_row_carries_the_numbers_and_the_sentence(conn, world):
    write_report(
        world, "scr_1", NOW, {"mint": {"status": "partial", "stored": 3, "reasons": ["HTTP 500"]}}
    )
    write_raw(world, "mint", articles=[{"url": f"https://mint.live/{i}"} for i in range(9)])
    sources.observe(conn, world, at=NOW)
    row = conn.execute("SELECT * FROM source_health WHERE source = 'mint'").fetchone()
    assert row["status"] == "partial"
    assert (row["http_status"], row["items"], row["new_items"], row["failures"]) == (500, 9, 3, 1)
    assert "mint.live/8" not in row["detail"]
    assert "9 article(s) on disk" in row["detail"]


def test_health_history_does_not_reach_into_the_analytics_tables(conn, world):
    """source_health is its own ledger; an observation row must not change a health verdict."""
    from lexbrief.analytics import store

    store.record(conn, day="2026-12-10", metric="impressions", value=500, source="api",
                 platform="website", item_id="art_x")
    assert all(row["state"] == "unobserved" for row in sources.derive(conn, world, at=NOW))


# ------------------------------------------------------------------------------------- for a screen


def test_tally_counts_every_state_including_zero(conn, world):
    write_report(world, "scr_1", NOW, {"mint": {"status": "ok", "stored": 2}})
    write_report(world, "scr_2", NOW, {"rbi": {"status": "failed", "stored": 0}})
    out = sources.tally(sources.derive(conn, world, at=NOW))
    assert out["ok"] == 1 and out["failing"] == 1 and out["unobserved"] == 1
    assert out["partial"] == 0 and out["stale"] == 0 and out["empty"] == 0
    assert out["sources"] == 3
    assert out["recorded_attempts"] == 2
    assert out["worst_streak"] == [("rbi", "1")]


def test_rows_are_printed_worst_first_with_the_reason_attached(conn, world):
    write_report(world, "scr_1", NOW, {"mint": {"status": "ok", "stored": 2}})
    write_report(world, "scr_2", NOW, {"rbi": {"status": "failed", "stored": 0, "reasons": ["HTTP 503"]}})
    rows = sources.derive(conn, world, at=NOW)
    assert [row["state"] for row in rows] == ["failing", "unobserved", "ok"]
    assert [row["source"] for row in rows] == ["rbi", "livelaw", "mint"]
    lines = sources.render_rows(rows)
    assert lines[0].startswith("source")
    assert len(lines) == 4
    markdown = sources.render_markdown(rows, tally_out=sources.tally(rows))
    assert markdown.count("\n| ") >= 3
    assert "what it rests on" in markdown
    assert "503" in markdown
    assert "Longest runs" in markdown


def test_the_severity_order_covers_every_state():
    assert set(sources.SEVERITY) == set(sources.STATES)
    assert sources.SEVERITY[0] == "failing", "a health table leads with what needs attention"


def test_rendering_nothing_says_so_rather_than_printing_a_header_only():
    assert sources.render_rows([]) == ["no sources in the registry"]
