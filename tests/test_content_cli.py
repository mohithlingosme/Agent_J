"""The content command, exercised in-process against a sandbox database.

These exist because the phase-2 rule is that a module must be usable, not merely importable:
every subcommand here has to actually read or change what it claims to, and the ones that
write have to refuse when they should. A test that only checks ``--help`` would prove nothing.

The sandbox matters. ``backfill`` takes a real database backup before it writes, so running
it against ``C:\\LexBrief\\data`` from a test suite would put scratch rows and backup files in
front of the owner. Each test points ``LEXBRIEF_DATA_ROOT`` at its own temporary directory.
"""

from __future__ import annotations

import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def script():
    spec = importlib.util.spec_from_file_location(
        "lexbrief_content_script", ROOT / "scripts" / "content.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def sandbox(script, tmp_path, monkeypatch):
    """A fresh database with two briefs and their events, plus a store over it."""
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    from lexbrief.config import Settings
    from lexbrief.content.items import ContentStore
    from lexbrief.storage.repo import connect

    settings = Settings.from_env()
    connection = connect(settings.database_file)
    _seed(connection)
    yield {"conn": connection, "store": ContentStore(connection), "settings": settings,
           "root": tmp_path}
    connection.close()


def _seed(conn: sqlite3.Connection) -> None:
    from lexbrief.content.items import ContentStore  # noqa: F401  (import cost only)

    for index, (brief_id, event_id, publish) in enumerate(
        (
            ("brf_one0000001", "evt_one0000001", "pending"),
            ("brf_two0000002", "evt_two0000002", "published"),
        )
    ):
        conn.execute(
            """
            INSERT INTO events (event_id, domain, title, event_date, article_count, status,
                created_at, updated_at)
            VALUES (?, 'courts', ?, '2026-11-08', 1, 'briefed', ?, ?)
            """,
            (event_id, f"Headline number {index}", "2026-11-08T12:00:00+00:00",
             "2026-11-08T12:00:00+00:00"),
        )
        conn.execute(
            """
            INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, headline,
                lead, body, why_it_matters, key_points_json, caveats_json, word_count,
                context_json, raw_output, error, created_at, updated_at, what_happened,
                review_status, reviewed_at, source_count, publish_status, published_at)
            VALUES (?, ?, 'deepseek-r1:latest', 'extract-v3+brief-v3', 'ok', ?, 'lead text',
                'body body body.', 'why', '["point"]', '["caveat"]', 3, '{}', '', '',
                '2026-11-08T12:00:00+00:00', '2026-11-08T12:00:00+00:00', 'what',
                'draft', '', 1, ?, '')
            """,
            (brief_id, event_id, f"Headline number {index}", publish),
        )
    conn.commit()


# -- reading ---------------------------------------------------------------


def test_states_prints_the_machine_rather_than_a_placeholder(script, sandbox, capsys) -> None:
    assert script.main(["states"]) == 0
    out = capsys.readouterr().out
    assert "mainline path" in out
    assert "drafting" in out and "approval" in out
    assert "nothing (terminal)" in out


def test_states_json_lists_every_edge(script, sandbox, capsys) -> None:
    assert script.main(["states", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["mainline"][0] == "idea"
    assert "published" in payload["transitions"]["approval"]
    assert payload["transitions"]["archived"] == []


def test_list_says_how_to_get_started_when_there_is_nothing_yet(
    script, sandbox, capsys
) -> None:
    assert script.main(["list"]) == 0
    assert "backfill --dry-run" in capsys.readouterr().out


def test_backfill_then_list_shows_the_items_with_their_word_counts(
    script, sandbox, capsys
) -> None:
    script.main(["backfill"])
    capsys.readouterr()
    assert script.main(["list"]) == 0
    out = capsys.readouterr().out
    assert "drafting" in out and "published" in out
    assert "brf" not in out  # the listing leads on item ids, not brief ids
    assert "itm_" in out


def test_show_prints_the_history_that_explains_the_state(script, sandbox, capsys) -> None:
    script.main(["backfill"])
    capsys.readouterr()
    store = sandbox["store"]
    item = store.list_items()[0]
    assert script.main(["show", item["item_id"]]) == 0
    out = capsys.readouterr().out
    assert "history" in out
    assert "backfilled from brief" in out


def test_show_reports_no_version_rather_than_an_empty_lie(script, sandbox, capsys) -> None:
    store = sandbox["store"]
    item = store.create(title="Nothing written yet")
    capsys.readouterr()
    assert script.main(["show", item["item_id"]]) == 0
    assert "no version stored yet" in capsys.readouterr().out


def test_an_unknown_item_is_an_error_exit_not_a_traceback(script, sandbox, capsys) -> None:
    assert script.main(["show", "itm_000000000000"]) == 1
    assert "no content item" in capsys.readouterr().err


def test_a_state_that_does_not_exist_is_refused_on_list(script, sandbox, capsys) -> None:
    assert script.main(["list", "--state", "reviewed_and_nice"]) == 1
    assert "unknown state" in capsys.readouterr().err


# -- writing ---------------------------------------------------------------


def test_backfill_dry_run_writes_nothing_at_all(script, sandbox, capsys) -> None:
    assert script.main(["backfill", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "would create 2 item(s)" in out
    assert "dry run: nothing was written" in out
    assert sandbox["store"].list_items() == []
    backups = list((sandbox["root"] / "backups").glob("*.db")) if (
        sandbox["root"] / "backups"
    ).exists() else []
    assert backups == []  # a dry run has no reason to touch the backup directory


def test_backfill_backs_up_before_it_writes(script, sandbox, capsys) -> None:
    assert script.main(["backfill"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("backup: lexbrief-")
    assert list((sandbox["root"] / "backups").glob("*.db"))
    assert len(sandbox["store"].list_items(include_archived=True)) == 2


def test_backfill_is_idempotent_through_the_command_too(script, sandbox, capsys) -> None:
    script.main(["backfill"])
    capsys.readouterr()
    assert script.main(["backfill"]) == 0
    assert "created 0 item(s)" in capsys.readouterr().out
    assert len(sandbox["store"].list_items(include_archived=True)) == 2


def test_move_performs_the_transition_it_advertises(script, sandbox, capsys) -> None:
    store = sandbox["store"]
    item = store.create(title="A story", state="drafting")
    capsys.readouterr()
    assert script.main(["move", item["item_id"], "editing", "--reason", "structural edit"]) == 0
    assert "drafting → editing" in capsys.readouterr().out
    assert store.get(item["item_id"])["state"] == "editing"


def test_move_refuses_an_illegal_jump_and_leaves_the_row_alone(
    script, sandbox, capsys
) -> None:
    store = sandbox["store"]
    item = store.create(title="A story")
    capsys.readouterr()
    assert script.main(["move", item["item_id"], "published", "--reason", "because"]) == 1
    assert "not an allowed move" in capsys.readouterr().err
    assert store.get(item["item_id"])["state"] == "idea"
    assert store.history(item["item_id"]) == []


def test_move_demands_the_reason_a_rejection_needs(script, sandbox, capsys) -> None:
    store = sandbox["store"]
    item = store.create(title="A story", state="drafting")
    store.transition(item["item_id"], "editing")
    capsys.readouterr()
    assert script.main(["move", item["item_id"], "cancelled"]) == 1
    assert "needs a written reason" in capsys.readouterr().err
    assert store.get(item["item_id"])["state"] == "editing"


def test_moving_to_where_it_already_is_says_so_instead_of_faking_work(
    script, sandbox, capsys
) -> None:
    store = sandbox["store"]
    item = store.create(title="A story")
    capsys.readouterr()
    assert script.main(["move", item["item_id"], "idea"]) == 0
    assert "already idea; nothing written" in capsys.readouterr().out
    assert store.history(item["item_id"]) == []


def test_lock_stops_a_move_until_the_reason_is_given(script, sandbox, capsys) -> None:
    store = sandbox["store"]
    item = store.create(title="A story")
    capsys.readouterr()
    assert script.main(["lock", item["item_id"]]) == 0
    assert "locked=True" in capsys.readouterr().out
    assert script.main(["move", item["item_id"], "researching"]) == 1
    assert "is locked" in capsys.readouterr().err
    assert script.main(
        ["move", item["item_id"], "researching", "--force", "--reason", "owner override"]
    ) == 0
    capsys.readouterr()
    # --force overrides the lock, never the lifecycle.
    assert script.main(
        ["move", item["item_id"], "published", "--force", "--reason", "skip everything"]
    ) == 1
    assert "not an allowed move" in capsys.readouterr().err


def test_unlocking_without_a_reason_fails_through_the_command(script, sandbox, capsys) -> None:
    store = sandbox["store"]
    item = store.create(title="A story")
    script.main(["lock", item["item_id"]])
    capsys.readouterr()
    assert script.main(["lock", item["item_id"], "--unlock"]) == 1
    assert "unlocking requires a reason" in capsys.readouterr().err
    assert script.main(["lock", item["item_id"], "--unlock", "--reason", "review done"]) == 0
    assert not int(store.get(item["item_id"])["locked"] or 0)


# -- reporting -------------------------------------------------------------


def test_gaps_names_the_inconsistency_and_changes_nothing(script, sandbox, capsys) -> None:
    from lexbrief.content.backfill import brief_link_gaps

    conn = sandbox["conn"]
    before = dict(conn.execute("SELECT * FROM briefs ORDER BY brief_id").fetchall().__iter__().__next__())
    assert script.main(["gaps"]) == 0
    # Nothing backfilled yet, so every brief is simply missing an item.
    assert "no_item" in capsys.readouterr().out or "inconsistency" in capsys.readouterr().out
    script.main(["backfill"])
    capsys.readouterr()
    assert script.main(["gaps"]) == 0
    out = capsys.readouterr().out
    assert "approved_flag_missing" in out
    assert "Nothing here is repaired automatically" in out
    after = dict(conn.execute("SELECT * FROM briefs ORDER BY brief_id").fetchone())
    assert after == before


def test_list_json_carries_both_the_rows_and_the_state_totals(
    script, sandbox, capsys
) -> None:
    script.main(["backfill"])
    capsys.readouterr()
    assert script.main(["list", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert len(payload["items"]) == 2
    assert set(payload["counts"]) >= {"drafting", "published", "failed"}
    assert payload["counts"]["drafting"] == 1
    assert payload["counts"]["published"] == 1


def test_filters_narrow_the_listing_without_inventing_rows(
    script, sandbox, capsys
) -> None:
    script.main(["backfill"])
    capsys.readouterr()
    assert script.main(["list", "--state", "published", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [row["state"] for row in payload["items"]] == ["published"]
    assert script.main(["list", "--domain", "business", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["items"] == []


# -- the mirror the pipeline relies on -------------------------------------


def test_sync_dry_run_plans_without_touching_anything(script, sandbox, capsys) -> None:
    assert script.main(["sync", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "brf_one0000001" in out
    assert "create item in drafting" in out
    assert "dry run: nothing was written" in out
    assert sandbox["store"].list_items() == []


def test_sync_creates_the_items_the_pipeline_missed_and_backs_up_first(
    script, sandbox, capsys
) -> None:
    assert script.main(["sync"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("backup: lexbrief-")
    assert "2 brief(s) synced" in out and "2 item(s) created" in out
    items = sandbox["store"].list_items(include_archived=True)
    assert sorted(str(row["state"]) for row in items) == ["drafting", "published"]


def test_sync_reports_nothing_to_do_once_the_items_exist(script, sandbox, capsys) -> None:
    script.main(["sync"])
    capsys.readouterr()
    assert script.main(["sync"]) == 0
    assert "nothing to sync" in capsys.readouterr().out


def test_sync_one_re_examines_a_brief_that_already_has_an_item(
    script, sandbox, capsys
) -> None:
    script.main(["sync"])
    capsys.readouterr()
    sandbox["conn"].execute(
        "UPDATE briefs SET headline = ? WHERE brief_id = ?",
        ("Rewritten after the first pass", "brf_one0000001"),
    )
    assert script.main(["sync", "--brief", "brf_one0000001", "--reason", "owner edit"]) == 0
    out = capsys.readouterr().out
    assert "1 brief(s) synced" in out and "1 version(s) written" in out
    item = sandbox["store"].by_brief("brf_one0000001")
    assert sandbox["store"].current_version(item["item_id"])["headline"] == (
        "Rewritten after the first pass"
    )
    assert len(sandbox["store"].versions(item["item_id"])) == 2, "the first text is still there"


def test_sync_json_carries_one_report_per_brief(script, sandbox, capsys) -> None:
    assert script.main(["sync", "--json"]) == 0
    captured = capsys.readouterr()
    # The backup note has to stay off stdout or nothing downstream can parse this.
    assert captured.out.lstrip().startswith("{")
    assert "backup: lexbrief-" in captured.err
    payload = json.loads(captured.out)
    assert [row["brief_id"] for row in payload["reports"]] == [
        "brf_one0000001",
        "brf_two0000002",
    ]
    assert all(row["created"] and row["version"] == 1 for row in payload["reports"])


def test_backfill_json_is_parseable_despite_the_backup_note(script, sandbox, capsys) -> None:
    assert script.main(["backfill", "--json"]) == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["items_created"] == 2
    assert "backup: lexbrief-" in captured.err


def test_sync_refuses_to_write_when_the_backup_fails(script, sandbox, capsys, monkeypatch) -> None:
    def no_backup(*args, **kwargs):
        raise OSError("volume is full")

    monkeypatch.setattr(script, "backup_database", no_backup)
    assert script.main(["sync"]) == 1
    assert "refusing to write" in capsys.readouterr().err
    assert sandbox["store"].list_items() == []


def test_sync_of_a_brief_that_does_not_exist_reports_it_rather_than_crashing(
    script, sandbox, capsys
) -> None:
    assert script.main(["sync", "--brief", "brf_ghost"]) == 0
    out = capsys.readouterr().out
    assert "brf_ghost: no such brief" in out
    assert "0 item(s) created" in out


def test_the_script_reaches_the_same_tables_as_the_library(
    script, sandbox, capsys
) -> None:
    """The command is a thin skin over ContentStore, not a parallel implementation."""
    assert script.main(["backfill", "--limit", "1"]) == 0
    capsys.readouterr()
    assert len(sandbox["store"].list_items(include_archived=True)) == 1
    assert script.main(["list", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)["items"]) == 1
