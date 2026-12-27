"""R2: off-disk backup copy and restore drill (FR-074, spec §20.3).

All tests run on temporary roots: a temporary data root with a small database and raw
file, and a temporary "offsite" directory standing in for object storage. The real live
database is never opened.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lexbrief import offsite
from lexbrief.config import Settings
from lexbrief.storage.repo import connect

NOW_1 = "2026-12-17T03:00:00+00:00"
NOW_2 = "2026-12-17T04:00:00+00:00"
NOW_3 = "2026-12-18T04:00:00+00:00"
RAW_ONE = b"raw article one\n"
RAW_TWO = b"raw article two with more text\n"


@pytest.fixture()
def env(monkeypatch, tmp_path):
    data_root = tmp_path / "data"
    data_root.mkdir()
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(data_root))
    monkeypatch.setenv("LEXBRIEF_RAW_ROOT", str(data_root / "raw"))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(data_root / "lexbrief.db"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(data_root / "logs"))
    monkeypatch.setenv("LEXBRIEF_REPORTS_ROOT", str(data_root / "reports"))
    monkeypatch.setenv("LEXBRIEF_EXPORTS_ROOT", str(data_root / "exports"))
    monkeypatch.setenv("LEXBRIEF_SOCIAL_ROOT", str(data_root / "social"))
    monkeypatch.setenv("LEXBRIEF_MEDIA_ROOT", str(data_root / "media"))
    monkeypatch.setenv("LEXBRIEF_ADMIN_ROOT", str(data_root / "admin"))
    monkeypatch.setenv("LEXBRIEF_BACKUPS_ROOT", str(data_root / "backups"))
    monkeypatch.setenv("LEXBRIEF_DEPLOY_MODE", "none")
    monkeypatch.setenv("LEXBRIEF_OFFSITE_ROOT", str(tmp_path / "offsite"))
    settings = Settings.from_env()
    connection = connect(settings.database_file)
    try:
        connection.execute(
            "INSERT INTO meta(key, value) VALUES('r2_probe', 'present')"
        )
    finally:
        connection.close()
    raw = Path(settings.raw_root) / "sources"
    raw.mkdir(parents=True, exist_ok=True)
    (raw / "one.txt").write_bytes(RAW_ONE)
    (raw / "two.txt").write_bytes(RAW_TWO)
    return settings


def test_unconfigured_offsite_reports_honestly(monkeypatch, tmp_path) -> None:
    data_root = tmp_path / "data"
    data_root.mkdir()
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(data_root))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(data_root / "lexbrief.db"))
    monkeypatch.delenv("LEXBRIEF_OFFSITE_ROOT", raising=False)
    settings = Settings.from_env()
    connection = connect(settings.database_file)
    connection.close()
    report = offsite.backup_offsite(settings, now=NOW_1)
    assert report["ok"] is False
    assert report["backend"] == "none"
    assert any("LEXBRIEF_OFFSITE_ROOT" in item for item in report["refusals"])
    listing = offsite.list_offsite(settings)
    assert listing["ok"] is False
    drill = offsite.restore_offsite(settings)
    assert drill["ok"] is False
    status = offsite.offsite_status(settings)
    assert status["configured"] is False
    assert status["last_ok"] is False
    assert status["object_storage"] is False


def test_backup_copies_db_and_raw_off_disk_and_restores_into_clean_temp_root(env, tmp_path) -> None:
    report = offsite.backup_offsite(env, now=NOW_1, reason="test")
    assert report["ok"] is True, report["refusals"]
    assert report["backend"] == "local_directory"
    assert report["object_storage"] is False
    manifest = report["manifest"]
    db_meta = manifest["db"]
    raw_meta = manifest["raw"]
    assert manifest["stamp"] == "20261217T030000000000Z"
    assert manifest["schema_version"] == "17"
    assert db_meta["size"] > 0 and len(db_meta["sha256"]) == 64
    assert raw_meta["files"] == 2
    assert raw_meta["bytes"] == len(RAW_ONE) + len(RAW_TWO)
    root = tmp_path / "offsite"
    assert (root / db_meta["key"]).is_file()
    assert (root / raw_meta["key"]).is_file()
    assert (root / report["manifest_key"]).is_file()
    assert (root / offsite.LATEST_KEY).is_file()
    record = json.loads(offsite.record_path(env).read_text(encoding="utf-8"))
    assert record["ok"] is True and record["stamp"] == manifest["stamp"]

    listing = offsite.list_offsite(env)
    assert listing["ok"] is True and listing["count"] == 1
    assert listing["copies"][0]["stamp"] == manifest["stamp"]
    assert listing["copies"][0]["db"]["sha256"] == db_meta["sha256"]

    drill = offsite.restore_offsite(env, now=NOW_2)
    assert drill["ok"] is True, drill["refusals"]
    assert drill["backend"] == "local_directory"
    assert drill["stamp"] == manifest["stamp"]
    assert drill["db"]["ok"] is True
    assert drill["db"]["schema_version"] == "17"
    assert drill["db"]["sha256"] == db_meta["sha256"]
    assert drill["raw"]["files"] == 2
    assert drill["raw"]["bytes"] == len(RAW_ONE) + len(RAW_TWO)
    assert all(check["ok"] for check in drill["checks"])
    assert isinstance(drill["app_reads"]["pending events"], int)
    assert isinstance(drill["app_reads"]["pending publications"], int)
    assert "live database was never opened" in drill["note"]
    assert drill["target_root"] == "", "the temporary root is cleaned up after the drill"

    # A chosen clean target is restored into and kept, with the raw files intact.
    chosen = tmp_path / "restored"
    kept = offsite.restore_offsite(env, target_root=chosen, keep_workspace=True)
    assert kept["ok"] is True, kept["refusals"]
    assert kept["target_root"] == str(chosen.resolve())
    assert (chosen / "lexbrief.db").is_file()
    assert (chosen / "raw" / "sources" / "one.txt").read_bytes() == RAW_ONE
    assert (chosen / "raw" / "sources" / "two.txt").read_bytes() == RAW_TWO

    # A non-empty target is refused rather than overwritten.
    busy = offsite.restore_offsite(env, target_root=chosen, keep_workspace=True)
    assert busy["ok"] is False
    assert any("not empty" in item for item in busy["refusals"])


def test_a_tampered_copy_fails_its_checksum_and_never_restores(env, tmp_path) -> None:
    report = offsite.backup_offsite(env, now=NOW_1, reason="test")
    assert report["ok"] is True
    db_path = tmp_path / "offsite" / report["manifest"]["db"]["key"]
    db_path.write_bytes(db_path.read_bytes() + b"tampered")
    drill = offsite.restore_offsite(env, keep_workspace=True)
    assert drill["ok"] is False
    assert any("sha256" in item for item in drill["refusals"])
    assert drill["target_root"] == ""
    # Re-copy fresh, then damage the raw archive instead: refused at its own checksum.
    offsite.backup_offsite(env, now=NOW_2, reason="test")
    raw_path = tmp_path / "offsite" / report["manifest"]["raw"]["key"]
    raw_alt = raw_path.with_name("raw.tar.gz")
    _ = raw_alt
    latest = json.loads(
        (tmp_path / "offsite" / offsite.LATEST_KEY).read_text(encoding="utf-8")
    )
    second_manifest = json.loads(
        (tmp_path / "offsite" / latest["manifest_key"]).read_text(encoding="utf-8")
    )
    second_raw = tmp_path / "offsite" / second_manifest["raw"]["key"]
    second_raw.write_bytes(b"not a tar archive")
    drill2 = offsite.restore_offsite(env, stamp=second_manifest["stamp"], keep_workspace=True)
    assert drill2["ok"] is False
    assert any("raw archive" in item for item in drill2["refusals"])


def test_retention_keeps_only_the_newest_copies(env, tmp_path) -> None:
    stamps = []
    for moment in (NOW_1, NOW_2, "2026-12-17T05:00:00+00:00"):
        report = offsite.backup_offsite(env, now=moment, reason="test", keep=2)
        assert report["ok"] is True
        stamps.append(report["stamp"])
    listing = offsite.list_offsite(env)
    assert listing["count"] == 2
    assert [copy["stamp"] for copy in listing["copies"]] == [stamps[2], stamps[1]]
    root = tmp_path / "offsite"
    assert not (root / offsite.PREFIX / stamps[0]).exists()
    assert (root / offsite.PREFIX / stamps[1]).is_dir()
    assert (root / offsite.PREFIX / stamps[2]).is_dir()


def test_if_due_runs_once_per_window(env) -> None:
    first = offsite.run_offsite_backup_if_due(env, now=NOW_1, max_age_hours=24.0)
    assert first["ran"] is True and first["ok"] is True
    assert first["report"]["ok"] is True
    again = offsite.run_offsite_backup_if_due(env, now=NOW_2, max_age_hours=24.0)
    assert again["ran"] is False
    assert again["due"] is False
    assert again["age_hours"] == pytest.approx(1.0)
    nxt = offsite.run_offsite_backup_if_due(env, now=NOW_3, max_age_hours=24.0)
    assert nxt["ran"] is True and nxt["report"]["ok"] is True
    assert offsite.list_offsite(env)["count"] == 2
    status = offsite.offsite_status(env)
    assert status["configured"] is True
    assert status["last_ok"] is True
    assert status["last_at"] == NOW_3
    assert status["copies"] == 2
    assert status["object_storage"] is False
    assert "no cloud bucket" in status["note"]


def test_restore_refuses_to_overwrite_the_live_database(env, tmp_path) -> None:
    report = offsite.backup_offsite(env, now=NOW_1, reason="test")
    assert report["ok"] is True
    live_dir = tmp_path / "fresh_live"
    live_dir.mkdir()
    live_settings = Settings.from_env()
    live_settings = type(live_settings)(
        **{
            **live_settings.__dict__,
            "data_root": live_dir,
            "database_file": live_dir / "lexbrief.db",
        }
    )
    drill = offsite.restore_offsite(live_settings, target_root=live_dir, keep_workspace=True)
    assert drill["ok"] is False
    assert any("live database" in item for item in drill["refusals"])


def test_cli_backup_list_restore_and_status(env, capsys) -> None:
    assert offsite.main(["backup", "--json", "--reason", "cli-test"]) == 0
    backup_out = json.loads(capsys.readouterr().out)
    assert backup_out["ok"] is True
    assert offsite.main(["list", "--json"]) == 0
    listing = json.loads(capsys.readouterr().out)
    assert listing["count"] == 1
    assert offsite.main(["restore", "--json", "--keep"]) == 0
    drill = json.loads(capsys.readouterr().out)
    assert drill["ok"] is True
    assert drill["raw"]["files"] == 2
    assert offsite.main(["status", "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["configured"] is True
    assert status["last_ok"] is True
