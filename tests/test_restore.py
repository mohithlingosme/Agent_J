"""The promises :mod:`lexbrief.restore` makes about other people's data.

Fourteen copies of this database exist on the live install and, until this module, nothing had read
one back. The claims below are the reason that was worth fixing, and each one is a sentence the
module docstring says out loud:

1. **A read stays a read.** :func:`inspect_copy` opens ``mode=ro``: checking a backup must not add a
   journal beside it, change its modification time, or alter its hash. Asserted by hashing the folder
   before and after.
2. **A restore copies the live database before it replaces it, and keeps what it replaced.** Both
   files are on disk afterwards, with the old database's own hash.
3. **An action refuses before it costs anything.** A restore that is going to refuse -- locked
   database, unreadable copy -- returns before :func:`lexbrief.backup.backup_database` runs, because
   every safety copy pushes one real backup out of the ``KEEP`` rotation.
4. **A dry run writes nothing** and still exits ``0``; ``ok`` answers "is anything in the way" and
   ``performed`` answers "did files move", so a caller never has to guess which one it is reading.
5. **The lock is tested, not assumed.** A written-to ``-wal`` is the trigger and ``BEGIN IMMEDIATE``
   is the verdict: a panel that is actually holding the database is refused, a log left behind by a
   process that ended is not.
6. **A copy of a secret is treated as a secret.** ``snapshot`` prints file names, sizes and hashes and
   never a value from inside ``admin.json``, refuses a target inside ``data``, and refuses a
   cloud-synced target until the owner says what that means.

Everything here runs against temporary databases built through the platform's own
:func:`lexbrief.storage.repo.connect`, so the schema, the WAL and the migration path are the real
ones rather than a sketch of them.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from lexbrief import backup, restore
from lexbrief.config import Settings
from lexbrief.storage.repo import Repository, connect

STAMP = "20261201T000000000000Z"


def _settings(monkeypatch, tmp_path) -> Settings:
    # ``data_root`` is a folder of its own, so a test can name a target that is outside it -- which is
    # the whole point of ``snapshot --to`` and the thing its first refusal protects.
    data = tmp_path / "data"
    for name in ("logs", "reports", "exports", "social", "backups", "admin", "raw"):
        (data / name).mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(data))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(data / "lexbrief.db"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(data / "logs"))
    monkeypatch.setenv("LEXBRIEF_REPORTS_ROOT", str(data / "reports"))
    monkeypatch.setenv("LEXBRIEF_EXPORTS_ROOT", str(data / "exports"))
    monkeypatch.setenv("LEXBRIEF_SOCIAL_ROOT", str(data / "social"))
    monkeypatch.setenv("LEXBRIEF_BACKUPS_ROOT", str(data / "backups"))
    monkeypatch.setenv("LEXBRIEF_ADMIN_ROOT", str(data / "admin"))
    return Settings.from_env()


def _database(path: Path, events: int = 2) -> Path:
    """A real database, through the real schema, with ``events`` pending rows in it.

    ``status = 'pending'`` because two of the readings below go through the panel's own counts, and
    :meth:`lexbrief.storage.repo.Repository.pending_event_count` counts that word.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = connect(path)
    for index in range(events):
        connection.execute(
            "INSERT INTO events (event_id, domain, title, event_date, article_count, status,"
            " created_at, updated_at) VALUES (?, 'courts', ?, '2026-11-08', 1, 'pending', ?, ?)",
            (f"evt_seed{index:06d}", f"Seed headline {index}", "2026-11-08T12:00:00+00:00",
             "2026-11-08T12:00:00+00:00"),
        )
    connection.commit()
    connection.close()
    return path


def _backup_named(settings: Settings, name: str, events: int = 2, *, age_seconds: int | None = None) -> Path:
    """Build a copy in the backup folder with a chosen name, aged to match.

    A ``lexbrief-<stamp>.db`` name already carries its own age, and :func:`lexbrief.restore` reads
    mtime rather than the filename -- so leaving the stamp alone here would produce a folder where the
    name says six hours and the file says this second. Pass ``age_seconds`` to disagree with the name.
    """
    staging = Path(settings.data_root) / "staging" / name
    _database(staging, events)
    target = Path(settings.backups_root) / name
    staging.replace(target)
    if age_seconds is None:
        age_seconds = _age_from_name(name)
    if age_seconds:
        when = time.time() - age_seconds
        os.utime(target, (when, when))
    return target


def _age_from_name(name: str) -> int:
    """Seconds between now and the stamp inside a ``lexbrief-<stamp>.db`` name."""
    try:
        stamp = datetime.strptime(Path(name).stem.removeprefix("lexbrief-"), "%Y%m%dT%H%M%S%fZ")
    except ValueError:
        return 0
    return max(0, int(datetime.now(timezone.utc).timestamp() - stamp.replace(tzinfo=timezone.utc).timestamp()))


def _rotating(age_seconds: int = 0, offset: int = 0) -> str:
    """A file name in the shape ``lexbrief.backup`` writes, aged to suit."""
    stamp = (datetime.now(timezone.utc) - timedelta(seconds=age_seconds) + timedelta(microseconds=offset))
    return f"lexbrief-{stamp:%Y%m%dT%H%M%S%f}Z.db"


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _listing(directory: Path) -> dict[str, str]:
    return {item.name: _hash(item) for item in sorted(directory.glob("*.db"))}


# -- reading the folder -------------------------------------------------------------


def test_copy_backups_separates_the_rotation_from_the_hand_named_files(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), 1)
    rotated = _backup_named(settings, _rotating(600), 1)
    kept = _backup_named(settings, "phase5-verify.db", 4, age_seconds=60)
    rows = restore.copy_backups(settings)
    assert [row["name"] for row in rows] == [kept.name, rotated.name]  # newest first
    assert rows[0]["kind"] == "hand-named" and rows[0]["subject_to_rotation"] is False
    assert rows[1]["kind"] == "rotating" and rows[1]["subject_to_rotation"] is True
    # The hand-named file is newer, and it is still not the one a plain restore is allowed to pick.
    assert rows[0]["newest_rotating"] is False
    assert rows[1]["newest_rotating"] is True


def test_copy_backups_reports_the_taken_at_time_only_for_names_it_can_read(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), 1)
    rotated = _backup_named(settings, _rotating(120), 1)
    _backup_named(settings, "manual-whatever.db", 1)
    rows = {row["name"]: row for row in restore.copy_backups(settings)}
    assert rows[rotated.name]["taken_at"].startswith("20")
    assert rows["manual-whatever.db"]["taken_at"] == ""


def test_describe_measures_the_gap_against_the_copy_a_restore_would_pick(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), 9)
    # The rotation's newest copy is 6 hours old and holds 2 events; a hand-named leftover from an hour
    # ago holds 3. A plain restore picks the 6-hour-old one, so that is the gap that gets reported.
    rotated = _backup_named(settings, _rotating(6 * 3600), 2)
    _backup_named(settings, "phase5-verify.db", 3, age_seconds=3600)
    info = restore.describe(settings)
    assert info["restore_picks"] == rotated.name
    assert info["gap_seconds"] > 5 * 3600
    assert info["gap_vs_newest_file"] < info["gap_seconds"]
    assert info["copies"] == 2 and info["rotating"] == 1 and info["keep"] == backup.KEEP


def test_describe_reports_credentials_and_the_live_file_without_touching_them(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    live = _database(Path(settings.database_file), 3)
    before = _hash(live)
    (Path(settings.admin_root) / "admin.json").write_text('{"admin_id": "editor"}', encoding="utf-8")
    info = restore.describe(settings)
    assert info["credential_exists"] is True
    assert info["live_bytes"] > 0
    assert _hash(live) == before


def test_a_stale_folder_reports_a_day_of_gap_rather_than_zero(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), 5)
    _backup_named(settings, _rotating(12 * 3600), 1)
    info = restore.describe(settings)
    assert 11 * 3600 < info["gap_seconds"] < 13 * 3600


# -- reading one copy ---------------------------------------------------------------


def test_inspect_copy_reads_rows_and_the_real_schema_marker(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    source = _database(Path(settings.database_file), 4)
    report = restore.inspect_copy(source)
    assert report["ok"] is True
    assert report["integrity"] == "ok"
    assert report["rows"]["events"] == 4
    assert report["schema_version"] == "17"
    # ``PRAGMA user_version`` is 0 on every LexBrief database: reporting it alone would make every
    # copy look ancient to anyone who knows SQLite.
    assert report["user_version"] == 0
    assert set(report["missing_tables"]) <= set(restore.TABLES_TO_COUNT)


def test_inspect_copy_leaves_the_file_and_the_folder_exactly_as_it_found_them(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    source = _backup_named(settings, _rotating(60), 2)
    directory = Path(settings.backups_root)
    names_before = sorted(item.name for item in directory.iterdir())
    hash_before, mtime_before = _hash(source), source.stat().st_mtime
    report = restore.inspect_copy(source)
    assert report["ok"] is True
    assert _hash(source) == hash_before
    assert source.stat().st_mtime == mtime_before
    assert sorted(item.name for item in directory.iterdir()) == names_before


def test_inspect_copy_of_a_file_that_is_not_a_database_says_so(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    fake = Path(settings.backups_root) / "lexbrief-notadatabase.db"
    fake.write_bytes(b"this is a text file pretending to be SQLite" * 40)
    report = restore.inspect_copy(fake)
    assert report["ok"] is False
    assert report["error"]
    assert report["rows"] == {}


def test_inspect_copy_of_a_missing_file_is_a_finding_not_a_crash(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    report = restore.inspect_copy(Path(settings.backups_root) / "nope.db")
    assert report["exists"] is False
    assert report["error"] == "no such file"
    assert report["ok"] is False


def test_a_copy_with_pages_still_in_its_log_is_flagged_by_name(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    source = _backup_named(settings, _rotating(60), 2)
    # Opened the way the app opens anything: WAL on, then a write, so a real non-empty -wal appears
    # beside the copy -- which is exactly the state a verification script left on the live install.
    holder = connect(source)
    try:
        holder.execute(
            "INSERT INTO events (event_id, domain, title, event_date, article_count, status,"
            " created_at, updated_at) VALUES ('evt_extra00001', 'courts', 'Extra', "
            "'2026-11-08', 1, 'briefed', '2026-11-08T12:00:00+00:00', '2026-11-08T12:00:00+00:00')"
        )
        report = restore.inspect_copy(source)
        assert report["sidecars"], "the -wal should be listed"
        assert "holds" in report["note"]
    finally:
        holder.close()


# -- restore ------------------------------------------------------------------------


def test_a_dry_run_writes_nothing_and_still_exits_as_a_valid_plan(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    live = _database(Path(settings.database_file), 8)
    source = _backup_named(settings, _rotating(3600), 2)
    directory = Path(settings.backups_root)
    names_before = sorted(item.name for item in directory.iterdir())
    live_hash = _hash(live)
    plan = restore.restore(settings)
    assert plan["ok"] is True
    assert plan["performed"] is False
    assert plan["refusals"] == []
    assert plan["source"] == str(source)
    steps = [step["step"] for step in plan["steps"]]
    assert "inspect source" in steps and "would write" in steps
    # Nothing moved: no safety copy, no staging file, no journal beside the copy that was inspected.
    assert sorted(item.name for item in directory.iterdir()) == names_before
    assert _hash(live) == live_hash
    assert list(Path(settings.data_root).glob(f"{live.name}.*")) == []
    assert list(Path(settings.data_root).glob(f"{live.name}-*")) == []


def test_the_source_is_the_newest_rotating_copy_even_when_a_newer_leftover_exists(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), 8)
    rotated = _backup_named(settings, _rotating(3600), 2)
    _backup_named(settings, "phase5-verify.db", 3, age_seconds=60)
    plan = restore.restore(settings)
    assert plan["source"] == str(rotated)


def test_a_folder_of_leftovers_only_refuses_until_one_is_named(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), 8)
    leftover = _backup_named(settings, "phase5-verify.db", 3)
    plan = restore.restore(settings)
    assert plan["ok"] is False
    assert "--from" in plan["refusals"][0]
    named = restore.restore(settings, source=leftover.name)
    assert named["ok"] is True
    assert named["source"] == str(leftover)


def test_an_empty_folder_refuses_with_the_command_that_fixes_it(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), 8)
    plan = restore.restore(settings)
    assert plan["ok"] is False
    assert "publish.cmd" in plan["refusals"][0]


def test_restore_refuses_a_copy_that_does_not_open_and_touches_nothing(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    live = _database(Path(settings.database_file), 8)
    before = _hash(live)
    junk = Path(settings.backups_root) / _rotating(30)
    junk.write_bytes(b"not sqlite at all" * 200)
    plan = restore.restore(settings, apply=True)
    assert plan["ok"] is False and plan["performed"] is False
    assert "quick_check" in " ".join(plan["refusals"])
    assert _hash(live) == before
    # Refused before the safety copy: a restore that never happened must not spend a rotation slot, so
    # the folder holds exactly the file it was refused for.
    assert [item.name for item in Path(settings.backups_root).glob("lexbrief-*.db")] == [junk.name]
    assert plan["kept_previous"] == ""  # nothing was replaced, so nothing was kept


def test_restore_refuses_while_a_process_holds_the_database_and_copies_nothing(
    monkeypatch, tmp_path
):
    settings = _settings(monkeypatch, tmp_path)
    live = _database(Path(settings.database_file), 8)
    _backup_named(settings, _rotating(30), 2)
    directory = Path(settings.backups_root)
    copies_before = sorted(item.name for item in directory.glob("lexbrief-*.db"))
    holder = sqlite3.connect(str(live), isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")  # what the panel does mid-transaction
    try:
        plan = restore.restore(settings, apply=True)
        assert plan["ok"] is False and plan["performed"] is False
        assert "database is locked" in " ".join(plan["refusals"]).lower()
        assert "Ctrl+C" in " ".join(plan["refusals"])
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    assert sorted(item.name for item in directory.glob("lexbrief-*.db")) == copies_before


def test_a_dry_run_does_not_probe_the_lock_even_while_the_database_is_held(monkeypatch, tmp_path):
    """Planning is a read, and a probe is a write-capable open, so a dry run must not do one.

    :func:`_live_is_busy` asks ``BEGIN IMMEDIATE``, which on the last close can fold a ``-wal`` into
    the main file. A status check that quietly rewrote the database it was checking would be the same
    class of surprise the platform has already been bitten by once, so the holder below is refused by
    an applied restore and merely described by a dry run.
    """
    settings = _settings(monkeypatch, tmp_path)
    live = _database(Path(settings.database_file), 8)
    _backup_named(settings, _rotating(30), 2)
    holder = sqlite3.connect(str(live), isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")
    try:
        plan = restore.restore(settings)
        assert plan["ok"] is True and plan["refusals"] == []
        assert [step["step"] for step in plan["steps"]][0] == "inspect source"
        # The holder is visible on disk -- a ``-shm`` at least -- and a dry run still says nothing is
        # in the way, because asking the question is the write it promised not to do.
        state = restore.describe(settings)["live_open"]
        assert state["shm_bytes"] or state["wal_bytes"], "the holder should leave a trace"
        assert restore.restore(settings, apply=True)["refusals"], "the same holder does refuse apply"
    finally:
        holder.execute("ROLLBACK")
        holder.close()


def test_a_log_left_behind_without_a_holder_is_reported_and_not_refused(monkeypatch, tmp_path):
    """The other half of the promise: a written-to ``-wal`` is the trigger, not the verdict.

    :func:`lexbrief.storage.repo.connect` runs in autocommit, so a committed write lands in the log
    and the file is still free. Treating that as a lock would make the restore path unusable on every
    install where the panel has ever run -- which is all of them.
    """
    settings = _settings(monkeypatch, tmp_path)
    live = _database(Path(settings.database_file), 8)
    _backup_named(settings, _rotating(30), 2)
    holder = connect(live)
    holder.execute(
        "INSERT INTO events (event_id, domain, title, event_date, article_count, status,"
        " created_at, updated_at) VALUES ('evt_held00001', 'courts', 'Held', '2026-11-08', 1,"
        " 'pending', '2026-11-08T12:00:00+00:00', '2026-11-08T12:00:00+00:00')"
    )
    try:
        assert Path(str(live) + "-wal").stat().st_size > 0, "the write should sit in the log"
        plan = restore.restore(settings)
        assert plan["ok"] is True and plan["refusals"] == [] and plan["notes"]
        assert restore._live_is_busy(settings, probe=True) == ""
    finally:
        holder.close()


def test_a_log_left_by_a_killed_process_does_not_refuse_the_swap(monkeypatch, tmp_path):
    """A process that died holding the database leaves a log and no lock; a restore must go ahead.

    This is the state the panel is in after Ctrl+C in the middle of a run, and it is the state in
    which an owner is most likely to be reading this output.
    """
    import subprocess

    settings = _settings(monkeypatch, tmp_path)
    live = _database(Path(settings.database_file), 6)
    _backup_named(settings, _rotating(30), 2)
    ready = tmp_path / "holder-ready.txt"
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import sqlite3, sys, time\n"
            "from pathlib import Path\n"
            "db = sqlite3.connect(sys.argv[1], isolation_level=None, timeout=30.0)\n"
            "db.execute('PRAGMA journal_mode = WAL')\n"
            "db.execute('CREATE TABLE IF NOT EXISTS hold_me (v)')\n"
            "db.execute('INSERT INTO hold_me VALUES (1)')\n"
            "Path(sys.argv[2]).write_text('committed', encoding='utf-8')\n"
            "time.sleep(120)\n",
            str(live),
            str(ready),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.time() + 20.0
        while not ready.is_file() and time.time() < deadline:
            time.sleep(0.1)
        assert ready.is_file(), "the child never got as far as a committed write"
    finally:
        child.kill()
        child.wait(timeout=15)
    assert Path(str(live) + "-wal").exists(), "the killed holder should have left its log behind"
    assert restore._live_is_busy(settings, probe=True) == ""


def test_apply_replaces_the_database_keeps_the_old_one_and_backs_up_first(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    live = _database(Path(settings.database_file), 8)
    live_hash = _hash(live)
    source = _backup_named(settings, _rotating(30), 2)
    directory = Path(settings.backups_root)
    plan = restore.restore(settings, source=source, apply=True)
    assert plan["ok"] is True and plan["performed"] is True
    # The database on disk is the copy: the row count proves it, since the bytes need not be identical.
    reopened = restore.inspect_copy(Path(settings.database_file))
    assert reopened["rows"]["events"] == 2
    assert reopened["ok"] is True
    # What it replaced is still there, unchanged.
    kept = Path(plan["kept_previous"])
    assert kept.is_file() and _hash(kept) == live_hash
    # And the newest file in the rotation is the safety copy, holding the eight events that were live.
    newest = sorted(directory.glob("lexbrief-*.db"))[-1]
    note = (directory / "last_backup.txt").read_text(encoding="utf-8")
    assert note.splitlines() == [newest.name, f"before restore of {source.name}"]
    assert restore.inspect_copy(newest)["rows"]["events"] == 8
    # Reading a clean copy must not turn it into a three-file database.
    assert not restore._sidecars(source)


def test_the_restored_database_opens_through_the_app_and_answers(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), 8)
    source = _backup_named(settings, _rotating(30), 3)
    restore.restore(settings, source=source, apply=True)
    connection = connect(Path(settings.database_file))
    try:
        assert Repository(connection).pending_event_count() == 3
    finally:
        connection.close()


def test_restoring_a_copy_from_before_the_publish_tables_still_comes_up(monkeypatch, tmp_path):
    """The Phase 6 and 7 tables are added on open, so an old backup is not an unusable backup."""
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), 8)
    staging = Path(settings.data_root) / "old.db"
    _database(staging, 1)
    connection = sqlite3.connect(staging)
    connection.execute("DROP TABLE publications")
    connection.execute("DROP TABLE analytics_observations")
    connection.commit()
    connection.close()
    source = Path(settings.backups_root) / _rotating(30)
    staging.replace(source)
    report = restore.inspect_copy(source)
    assert set(report["missing_tables"]) == {"publications", "analytics_observations"}
    plan = restore.restore(settings, source=source, apply=True)
    assert plan["ok"] is True
    reopened = connect(Path(settings.database_file))
    try:
        assert Repository(reopened).pending_publication_count() == 0  # table exists again
    finally:
        reopened.close()


# -- the drill ---------------------------------------------------------------------


def test_last_drill_is_absent_before_the_first_drill(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    assert restore.last_drill(settings) is None


def test_the_drill_restores_and_uses_a_copy_without_leaving_anything_behind(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    live = _database(Path(settings.database_file), 8)
    live_hash = _hash(live)
    _backup_named(settings, _rotating(30), 2)
    report = restore.rehearse(settings)
    assert report["ok"] is True
    assert report["workspace"] == ""
    assert report["app_reads"]["pending events"] == 2
    assert report["deltas"]["events"] == -6  # 2 in the copy against 8 live: restoring loses six
    assert Path(report["record"]).is_file()
    assert _hash(live) == live_hash


def test_the_drill_record_is_readable_and_names_what_the_copy_lacks(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), 4)
    source = _backup_named(settings, _rotating(30), 1)
    restore.rehearse(settings, source=source)
    record = restore.last_drill(settings)
    assert record["ok"] is True
    assert record["source"] == str(source)
    assert "publications" in record["missing_tables"] or record["missing_tables"] == "none"
    assert record["rows"].startswith("events=1")
    assert int(record["age_seconds"]) < 60


def test_the_drill_can_keep_its_rebuilt_file_for_a_person_to_look_at(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), 4)
    _backup_named(settings, _rotating(30), 1)
    report = restore.rehearse(settings, keep_workspace=True)
    kept = Path(report["kept"])
    assert kept.is_file() and restore.inspect_copy(kept)["rows"]["events"] == 1
    assert kept.parent.is_dir()  # --keep-workspace means it, so the caller can go and look
    import shutil

    shutil.rmtree(kept.parent, ignore_errors=True)


def test_the_drill_leaves_the_backup_folder_exactly_as_it_found_it(monkeypatch, tmp_path):
    """The drill is run on the real folder, so a drill that dirtied it would be its own worst feature.

    On this install a verification script opened the newest copy through the app and left a ``-wal``
    and a ``-shm`` behind; the copy stopped being one file, and its ``sha256`` stopped describing it.
    Every read in this module goes through :func:`_open_for_reading` so that cannot happen again from
    the inside.
    """
    settings = _settings(monkeypatch, tmp_path)
    live = _database(Path(settings.database_file), 4)
    source = _backup_named(settings, _rotating(30), 1)
    directory = Path(settings.backups_root)
    # ``*.db*`` rather than everything: the drill's own record in the same folder is the one file it
    # is allowed to write, and the module docstring says so.
    listing = sorted((item.name, _hash(item)) for item in directory.glob("*.db*"))
    live_hash = _hash(live)
    report = restore.rehearse(settings)
    assert report["ok"] is True
    assert report["source_read"] == "read-only and immutable"
    assert sorted((item.name, _hash(item)) for item in directory.glob("*.db*")) == listing
    assert _hash(live) == live_hash


def test_reading_a_copy_whose_pages_are_still_in_its_log_stages_it_instead(monkeypatch, tmp_path):
    """A copy with committed pages in its log cannot be read by ignoring the log, and must not be
    read by writing beside it either -- so the read happens on a temporary copy and the counts the
    caller gets include the log."""
    settings = _settings(monkeypatch, tmp_path)
    source = _backup_named(settings, _rotating(60), 2)
    directory = Path(settings.backups_root)
    listing = sorted(item.name for item in directory.iterdir())
    holder = connect(source)
    holder.execute(
        "INSERT INTO events (event_id, domain, title, event_date, article_count, status,"
        " created_at, updated_at) VALUES ('evt_log000001', 'courts', 'In the log', '2026-11-08', 1,"
        " 'pending', '2026-11-08T12:00:00+00:00', '2026-11-08T12:00:00+00:00')"
    )
    assert Path(str(source) + "-wal").stat().st_size > 0
    report = restore.inspect_copy(source)
    holder.close()
    assert report["read_as"] == "staged copy of the main file and its log"
    assert report["rows"]["events"] == 3, "the page still in the log is part of the backup"
    assert sorted(item.name for item in directory.iterdir()) == listing


def test_the_drill_refuses_a_copy_that_is_not_a_database(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), 4)
    junk = Path(settings.backups_root) / _rotating(30)
    junk.write_bytes(b"\x00" * 4096)
    report = restore.rehearse(settings)
    assert report["ok"] is False
    findings = " ".join(report["refusals"])
    # The reason, not just the verdict: "not readable" and "file is not a database" are different
    # next steps for the person reading them.
    assert "not a readable database" in findings and "--from" in findings
    assert report["copy"]["error"], "the copy's own error should be reported"


# -- the credential file, which no database backup has ever held ---------------------


SECRET = "JBSWY3DPEHPK3PXP-THROWAWAY-SEED"


def _credentials(settings: Settings) -> Path:
    root = Path(settings.admin_root)
    root.mkdir(parents=True, exist_ok=True)
    (root / "admin.json").write_text(
        '{"admin_id": "editor", "totp_secret": "%s"}' % SECRET, encoding="utf-8"
    )
    (root / "totp_seen.json").write_text('{"used": []}', encoding="utf-8")
    return root / "admin.json"


def test_a_snapshot_refuses_a_target_inside_the_data_folder_it_is_meant_to_survive(
    monkeypatch, tmp_path
):
    settings = _settings(monkeypatch, tmp_path)
    _credentials(settings)
    plan = restore.snapshot_credentials(settings, target=Path(settings.data_root) / "keys")
    assert plan["ok"] is False
    assert "--inside-data" in " ".join(plan["refusals"])


def test_a_snapshot_refuses_a_synced_folder_until_the_owner_says_what_that_means(
    monkeypatch, tmp_path
):
    settings = _settings(monkeypatch, tmp_path)
    _credentials(settings)
    target = tmp_path.parent / "OneDrive" / "keys"
    plan = restore.snapshot_credentials(settings, target=target)
    assert plan["ok"] is False
    assert "--cloud-acknowledged" in " ".join(plan["refusals"])
    assert any("uploaded" in line for line in plan["warnings"])
    acknowledged = restore.snapshot_credentials(
        settings, target=target, acknowledge_cloud=True
    )
    assert acknowledged["ok"] is True and acknowledged["steps"]
    assert acknowledged["performed"] is False  # still a dry run


def test_a_snapshot_writes_owner_only_copies_and_a_manifest_of_hashes(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _credentials(settings)
    target = tmp_path / "off-disk"
    plan = restore.snapshot_credentials(settings, target=target, apply=True)
    assert plan["ok"] is True and plan["performed"] is True
    assert sorted(item.name for item in target.iterdir()) == [
        "admin.json",
        "lexbrief-credentials.txt",
        "totp_seen.json",
    ]
    for name in ("admin.json", "totp_seen.json"):
        assert privatefile_is_protected(target / name)
    manifest = (target / "lexbrief-credentials.txt").read_text(encoding="utf-8")
    assert SECRET not in manifest
    assert "admin.json sha256=" in manifest


def test_a_snapshot_never_prints_a_secret_value(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _credentials(settings)
    target = tmp_path / "off-disk"
    plan = restore.snapshot_credentials(settings, target=target, apply=True)
    dumped = repr(plan) + repr(restore.verify_snapshot(settings, target=target))
    assert SECRET not in dumped


def test_verify_passes_a_bundle_and_then_notices_every_way_it_can_be_wrong(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _credentials(settings)
    target = tmp_path / "off-disk"
    restore.snapshot_credentials(settings, target=target, apply=True)
    assert restore.verify_snapshot(settings, target=target)["ok"] is True
    # 1. the secret changed under the manifest
    (target / "admin.json").write_text('{"admin_id": "someone-else"}', encoding="utf-8")
    tampered = restore.verify_snapshot(settings, target=target)
    assert tampered["ok"] is False and "no longer hashes" in " ".join(tampered["findings"])
    # 2. the file is gone
    (target / "admin.json").unlink()
    missing = restore.verify_snapshot(settings, target=target)
    assert "is listed but not in the folder" in " ".join(missing["findings"])
    # 3. something unmanifested is sitting in the bundle
    (target / "surprise.json").write_text("{}", encoding="utf-8")
    _credentials(settings)
    restore.snapshot_credentials(settings, target=target, apply=True)
    (target / "surprise.json").write_text("{}", encoding="utf-8")
    extra = restore.verify_snapshot(settings, target=target)
    assert "in no manifest" in " ".join(extra["findings"])


def test_verify_of_a_folder_that_was_never_written_is_a_finding_not_a_crash(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    report = restore.verify_snapshot(settings, target=tmp_path / "nothing-here")
    assert report["ok"] is False
    assert report["findings"] == ["the folder is not there"]


def test_a_snapshot_without_a_target_asks_for_the_one_thing_it_cannot_guess(
    monkeypatch, tmp_path
):
    settings = _settings(monkeypatch, tmp_path)
    _credentials(settings)
    plan = restore.snapshot_credentials(settings, target="")
    assert plan["ok"] is False
    assert "--to" in " ".join(plan["refusals"])


def privatefile_is_protected(path: Path) -> bool:
    from lexbrief import privatefile

    return privatefile.is_protected(privatefile.acl_state(path))


# -- the folder, and the logs the rotation used to orphan ---------------------------


def test_pruning_a_copy_takes_its_write_ahead_log_with_it(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), 1)
    directory = Path(settings.backups_root)
    for index in range(backup.KEEP + 2):
        fake = directory / _rotating(1000 * (index + 1), offset=index)
        fake.write_bytes(b"%SQLite format 3\x00" + bytes(4096))
        Path(str(fake) + "-wal").write_bytes(b"leftover log")
        Path(str(fake) + "-shm").write_bytes(b"leftover index")
    before = sorted(item.name for item in directory.glob("lexbrief-*.db"))
    # ``backup_database`` lands its own copy and then sweeps, so the victims are the oldest
    # ``len + 1 - KEEP`` of what was already there.
    victims = before[: len(before) + 1 - backup.KEEP]
    assert len(victims) == 3
    backup.backup_database(settings, reason="probe")
    remaining = sorted(item.name for item in directory.glob("lexbrief-*.db"))
    assert len(remaining) == backup.KEEP
    for name in victims:
        assert not (directory / name).exists(), f"{name} is past KEEP and should be gone"
        assert not Path(str(directory / name) + "-wal").exists()
        assert not Path(str(directory / name) + "-shm").exists()
    # The promise is that no log outlives its database. A survivor keeping its own sidecars is a
    # different finding -- reported by ``describe`` as ``with_sidecars``, and not this test's business.
    known = set(remaining)
    orphans = [
        item.name
        for item in list(directory.glob("*.db-wal")) + list(directory.glob("*.db-shm"))
        if item.name[:-4] not in known
    ]
    assert orphans == []


def test_describe_tells_the_two_kinds_of_sidecar_apart(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), 1)
    directory = Path(settings.backups_root)
    owned = _backup_named(settings, _rotating(60), 1)
    Path(str(owned) + "-wal").write_bytes(b"")
    Path(str(owned) + "-shm").write_bytes(b"index")
    (directory / "lexbrief-20260101T000000000000Z.db-wal").write_bytes(b"orphan")
    info = restore.describe(settings)
    assert info["with_sidecars"] == 1
    assert info["with_pending_wal"] == 0, "an empty log holds nothing, whatever its size says"
    assert info["orphan_sidecars"] == ["lexbrief-20260101T000000000000Z.db-wal"]


def test_describe_counts_a_log_whose_database_is_already_gone(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), 1)
    directory = Path(settings.backups_root)
    (directory / "lexbrief-20260101T000000000000Z.db-wal").write_bytes(b"orphan")
    info = restore.describe(settings)
    assert info["orphan_sidecars"] == ["lexbrief-20260101T000000000000Z.db-wal"]


def test_restore_picks_a_copy_by_path_as_well_as_by_name(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), 5)
    source = _backup_named(settings, _rotating(30), 2)
    assert restore.restore(settings, source=source)["source"] == str(source)
    assert restore.restore(settings, source=source.name)["source"] == str(source)


def test_the_module_needs_no_network_and_no_model(monkeypatch, tmp_path):
    """A recovery path that phoned home, or waited on Ollama, would be useless at 2 a.m."""
    import socket

    def bomb(*_args, **_kwargs):
        raise AssertionError("the recovery path opened a socket")

    monkeypatch.setattr(socket.socket, "connect", bomb)
    monkeypatch.setattr(socket, "create_connection", bomb)
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), 2)
    _backup_named(settings, _rotating(30), 1)
    assert restore.describe(settings)["copies"] == 1
    assert restore.rehearse(settings)["ok"] is True
    assert restore.restore(settings)["ok"] is True


def test_a_drill_on_a_fresh_install_with_nothing_to_drill_reports_it(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    _database(Path(settings.database_file), 2)
    report = restore.rehearse(settings)
    assert report["ok"] is False and report["refusals"]
