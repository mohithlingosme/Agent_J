"""Maintenance triage: orphan locks, dead run rows, unbounded raw copies."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from lexbrief.config import Settings
from lexbrief import maintenance
from lexbrief.locks import acquire, read_holder, release
from lexbrief.storage.repo import Repository, connect

DEAD_PID = 2_000_000_000
NOW = datetime.now(timezone.utc)


def iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


@pytest.fixture()
def settings(tmp_path, monkeypatch) -> Settings:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(tmp_path / "logs"))
    monkeypatch.setenv("LEXBRIEF_REPORTS_ROOT", str(tmp_path / "reports"))
    return Settings.from_env()


@pytest.fixture()
def repo(tmp_path):
    connection = connect(tmp_path / "maintenance.db")
    yield Repository(connection)
    connection.close()


def _insert_run(repo: Repository, run_id: str, started_at: str, status: str = "running") -> None:
    repo.start_run(run_id, "run-journalist", started_at)
    if status != "running":
        repo.conn.execute("UPDATE runs SET status = ? WHERE run_id = ?", (status, run_id))


def _write_lock(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


# -- locks ----------------------------------------------------------------


def test_absent_locks_need_no_action(settings: Settings) -> None:
    findings = maintenance.inspect_locks(settings)
    assert [entry["name"] for entry in findings] == ["journalist", "scraper", "ai"]
    assert all(entry["action"] == "none" for entry in findings)


def test_live_own_lock_is_left_alone(settings: Settings) -> None:
    lock = maintenance.lock_files(settings)["journalist"]
    acquire(lock)
    try:
        findings = {e["name"]: e for e in maintenance.inspect_locks(settings)}
        assert findings["journalist"]["action"] == "held"
        assert findings["journalist"]["owner_alive"] is True
        result = maintenance.reclaim_stale_locks(settings)
        assert result["reclaimed"] == 0
        assert result["held"] == 1
        assert lock.exists()
    finally:
        release(lock)


def test_dead_owner_lock_is_reclaimed(settings: Settings) -> None:
    lock = maintenance.lock_files(settings)["ai"]
    _write_lock(lock, {"pid": DEAD_PID, "started_at": iso(NOW - timedelta(days=1))})
    result = maintenance.reclaim_stale_locks(settings)
    assert result["reclaimed"] == 1
    assert not lock.exists()


def test_dry_run_reports_without_deleting(settings: Settings) -> None:
    lock = maintenance.lock_files(settings)["scraper"]
    _write_lock(lock, {"pid": DEAD_PID, "started_at": iso(NOW - timedelta(days=1))})
    result = maintenance.reclaim_stale_locks(settings, apply=False)
    assert result["reclaimed"] == 1
    assert lock.exists(), "dry run must not delete anything"
    assert result["actions"][0]["action"] == "would remove"


# -- run rows -------------------------------------------------------------


def test_recent_running_row_is_not_abandoned(repo: Repository) -> None:
    _insert_run(repo, "run_fresh", iso(NOW - timedelta(minutes=5)))
    result = maintenance.reconcile_runs(repo, grace_seconds=3 * 3600)
    assert result == {
        "checked": 0,
        "abandoned": 0,
        "run_ids": [],
        "apply": True,
    }
    row = repo.conn.execute("SELECT status FROM runs WHERE run_id='run_fresh'").fetchone()
    assert row["status"] == "running"


def test_dead_running_row_becomes_abandoned(repo: Repository) -> None:
    _insert_run(repo, "run_old", iso(NOW - timedelta(days=2)))
    _insert_run(repo, "run_other", iso(NOW - timedelta(days=3)), status="ok")
    result = maintenance.reconcile_runs(repo, grace_seconds=3 * 3600)
    assert result["checked"] == 1
    assert result["abandoned"] == 1
    assert result["run_ids"] == ["run_old"]
    row = repo.conn.execute("SELECT * FROM runs WHERE run_id='run_old'").fetchone()
    assert row["status"] == "abandoned"
    assert row["finished_at"]
    assert "no live process" in row["error"]
    assert json.loads(row["stats_json"])["abandoned_by"] == "maintenance"
    untouched = repo.conn.execute("SELECT status FROM runs WHERE run_id='run_other'").fetchone()
    assert untouched["status"] == "ok"


def test_reconcile_is_idempotent(repo: Repository) -> None:
    _insert_run(repo, "run_old", iso(NOW - timedelta(days=2)))
    assert maintenance.reconcile_runs(repo)["abandoned"] == 1
    second = maintenance.reconcile_runs(repo)
    assert second["checked"] == 0
    assert second["abandoned"] == 0


def test_existing_error_text_is_preserved(repo: Repository) -> None:
    _insert_run(repo, "run_old", iso(NOW - timedelta(days=2)))
    repo.conn.execute("UPDATE runs SET error = 'model load timed out' WHERE run_id='run_old'")
    maintenance.reconcile_runs(repo)
    row = repo.conn.execute("SELECT error FROM runs WHERE run_id='run_old'").fetchone()
    assert row["error"].startswith("model load timed out")
    assert "marked abandoned" in row["error"]


def test_unparsable_start_time_counts_as_stale(repo: Repository) -> None:
    _insert_run(repo, "run_bad", "not-a-timestamp")
    result = maintenance.reconcile_runs(repo)
    assert result["abandoned"] == 1


def test_dry_run_leaves_rows_running(repo: Repository) -> None:
    _insert_run(repo, "run_old", iso(NOW - timedelta(days=2)))
    result = maintenance.reconcile_runs(repo, apply=False)
    assert result["checked"] == 1 and result["abandoned"] == 0
    row = repo.conn.execute("SELECT status FROM runs WHERE run_id='run_old'").fetchone()
    assert row["status"] == "running"


# -- raw backups ----------------------------------------------------------


def _seed_backups(root: Path, source: str, count: int, size: int = 10) -> list[Path]:
    directory = root / "raw_backups" / source
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    for index in range(count):
        file = directory / f"articles-2026110{index}T000000Z.json"
        file.write_bytes(b"x" * size)
        stamp = (NOW - timedelta(days=index)).timestamp()
        import os

        os.utime(file, (stamp, stamp))
        written.append(file)
    return written


def test_prune_keeps_newest_copies(settings: Settings, tmp_path: Path) -> None:
    files = _seed_backups(tmp_path, "mint", 9, size=100)
    result = maintenance.prune_raw_backups(settings, keep=3, max_bytes=10_000)
    assert result["removed_files"] == 6
    assert result["freed_bytes"] == 600
    survivors = sorted(p.name for p in files if p.exists())
    assert len(survivors) == 3
    # newest three by mtime are index 0,1,2 (day offsets 0..2)
    assert survivors == ["articles-20261100T000000Z.json", "articles-20261101T000000Z.json", "articles-20261102T000000Z.json"]


def test_prune_byte_cap_drops_newest_copy_over_budget(settings: Settings, tmp_path: Path) -> None:
    files = _seed_backups(tmp_path, "mint", 2, size=1000)
    result = maintenance.prune_raw_backups(settings, keep=5, max_bytes=1000)
    assert result["removed_files"] == 1
    # files[0] is the newest by mtime and is the one that fits the budget
    assert [f for f in files if f.exists()] == [files[0]]


def test_prune_dry_run_changes_nothing(settings: Settings, tmp_path: Path) -> None:
    files = _seed_backups(tmp_path, "mint", 5)
    result = maintenance.prune_raw_backups(settings, keep=1, max_bytes=10_000, apply=False)
    assert result["removed_files"] == 4
    assert all(f.exists() for f in files)


def test_prune_directory_helpers(settings: Settings, tmp_path: Path) -> None:
    files = _seed_backups(tmp_path, "mint", 4, size=50)
    freed = maintenance.backup_articles(settings, "mint", keep=2, max_bytes=10_000)
    assert freed == 100
    assert len([f for f in files if f.exists()]) == 2
    assert maintenance.backup_articles(settings, "missing-source") == 0


# -- whole pass -----------------------------------------------------------


def test_run_maintenance_applies_all_triages(settings: Settings, repo: Repository) -> None:
    _insert_run(repo, "run_old", iso(NOW - timedelta(days=2)))
    _seed_backups(Path(settings.data_root), "mint", 5, size=20)
    _write_lock(
        maintenance.lock_files(settings)["journalist"],
        {"pid": DEAD_PID, "started_at": iso(NOW - timedelta(days=1))},
    )
    report = maintenance.run_maintenance(settings, repo, keep=2, max_bytes=10_000)
    assert report["status"] == "ok"
    assert report["locks"]["reclaimed"] == 1
    assert report["runs"]["abandoned"] == 1
    assert report["raw_backups"]["removed_files"] == 3
    text = maintenance.format_report(report)
    assert "1 reclaimed" in text
    assert "abandoned" in text


def test_summarize_is_read_only(settings: Settings, repo: Repository) -> None:
    _insert_run(repo, "run_old", iso(NOW - timedelta(days=2)))
    files = _seed_backups(Path(settings.data_root), "mint", 9)
    _write_lock(
        maintenance.lock_files(settings)["ai"],
        {"pid": DEAD_PID, "started_at": iso(NOW - timedelta(days=1))},
    )
    summary = maintenance.summarize(settings, repo)
    assert summary["lock_actions"] == ["ai"]
    assert summary["runs"]["abandoned_candidates"] == 1
    assert summary["runs"]["status_counts"]["running"] == 1
    assert (
        summary["raw_backups"]["removed_files"]
        == 9 - maintenance.RAW_BACKUP_KEEP_DEFAULT
    )
    assert all(f.exists() for f in files)


def test_run_maintenance_skips_when_locked(settings: Settings) -> None:
    lock = maintenance.maintenance_lock_path(settings)
    acquire(lock)
    try:
        report = maintenance.run_maintenance(settings, None)
        assert report["status"] == "skipped"
        assert "another maintenance pass" in report["reason"]
    finally:
        release(lock)


def test_lock_files_are_the_three_serialised_activities(settings: Settings) -> None:
    paths = maintenance.lock_files(settings)
    assert paths["journalist"].name == "journalist.lock"
    assert paths["scraper"].name == "controller.lock"
    assert paths["ai"].name == "generate.lock"
    assert all(str(path).startswith(str(Path(settings.logs_root))) for path in paths.values())
