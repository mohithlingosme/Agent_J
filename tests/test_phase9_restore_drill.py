"""Phase 9 (MB9-02): the restore drill counts the Phase 7 and 8 tables."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from lexbrief import backup, restore
from lexbrief.config import Settings
from lexbrief.storage.repo import connect
from lexbrief.studio import experiments, goals, knowledge

NEW_TABLES = (
    "goals",
    "goal_measurements",
    "experiments",
    "agents",
    "workflow_runs",
    "workflow_stages",
    "agent_runs",
    "knowledge_entries",
)


def _settings(monkeypatch, tmp_path) -> Settings:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(tmp_path / "logs"))
    monkeypatch.setenv("LEXBRIEF_BACKUPS_ROOT", str(tmp_path / "backups"))
    monkeypatch.setenv("LEXBRIEF_ADMIN_ROOT", str(tmp_path / "admin"))
    return Settings.from_env()


def test_the_drill_counts_and_restores_the_phase7_and_phase8_tables(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    for table in NEW_TABLES:
        assert table in restore.TABLES_TO_COUNT, table

    connection = connect(settings.database_file)
    try:
        goal = goals.create_goal(connection, title="Drill goal", measurement_source="manual count", metric="clicks")
        goals.record_measurement(connection, goal["goal_id"], value=12)
        experiments.create_experiment(connection, name="Drill experiment")
        knowledge.upsert_entry(connection, kind="note", title="Drill note", body="body", actor="owner")
    finally:
        connection.close()

    copy = backup.backup_database(settings, reason="drill test")
    report = restore.rehearse(settings)
    assert report["ok"] is True, report.get("refusals")
    rebuilt = report["rebuilt"]
    assert rebuilt["ok"] is True
    assert rebuilt["schema_version"] == "17"
    assert rebuilt["missing_tables"] == []
    assert rebuilt["rows"]["goals"] == 1
    assert rebuilt["rows"]["goal_measurements"] == 1
    assert rebuilt["rows"]["experiments"] == 1
    assert rebuilt["rows"]["knowledge_entries"] == 1
    assert rebuilt["rows"]["goals"] == report["copy"]["rows"]["goals"]
    assert report["copy"]["sha256"] == report["copy"]["sha256"]
    assert Path(copy).is_file()


def test_a_copy_without_the_phase7_and_phase8_tables_reports_them_missing(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    connection = connect(settings.database_file)
    connection.close()
    copy = backup.backup_database(settings, reason="drill test")
    raw = sqlite3.connect(copy)
    try:
        for table in ("goals", "experiments", "agent_runs", "knowledge_entries"):
            raw.execute(f"DROP TABLE {table}")
        raw.commit()
    finally:
        raw.close()
    inspected = restore.inspect_copy(copy)
    assert inspected["ok"] is True
    missing = set(inspected["missing_tables"])
    assert {"goals", "experiments", "agent_runs", "knowledge_entries"} <= missing
    for table in ("goal_measurements", "agents", "workflow_runs", "workflow_stages"):
        assert table not in missing
