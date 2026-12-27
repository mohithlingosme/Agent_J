"""Newsroom run records: one primary action, twelve pending stages, nothing faked."""

from __future__ import annotations

from lexbrief.config import Settings
from lexbrief.storage.repo import connect
from lexbrief.studio import workflow


def _settings(monkeypatch, tmp_path) -> Settings:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(tmp_path / "logs"))
    return Settings.from_env()


def test_start_records_one_queued_run_with_every_stage_pending(tmp_path):
    connection = connect(tmp_path / "workflow.db")
    result = workflow.start_newsroom_run(connection)
    assert result["created"] is True
    run = result["run"]
    assert run["status"] == "queued"
    assert run["kind"] == "newsroom_run"
    assert run["trigger"] == "manual"
    assert run["actor"] == "owner"
    assert run["started_at"] == "" and run["finished_at"] == ""
    assert [stage["stage"] for stage in run["stages"]] == list(workflow.NEWSROOM_STAGE_KEYS)
    assert [stage["sequence"] for stage in run["stages"]] == list(range(1, 13))
    assert all(stage["status"] == "pending" for stage in run["stages"])
    assert all(stage["attempts"] == 0 for stage in run["stages"])
    assert all(stage["started_at"] == "" and stage["finished_at"] == "" for stage in run["stages"])
    assert run["stage_summary"] == {"pending": 12}
    assert run["detail"]["executor"] == "not_implemented"
    assert run["detail"]["stage_count"] == 12
    assert "no stage has run" in run["detail"]["note"]


def test_a_second_press_returns_the_same_queued_run(tmp_path):
    connection = connect(tmp_path / "workflow.db")
    first = workflow.start_newsroom_run(connection)
    second = workflow.start_newsroom_run(connection)
    assert second["created"] is False
    assert second["run"]["run_id"] == first["run"]["run_id"]
    assert connection.execute("SELECT COUNT(*) FROM workflow_runs").fetchone()[0] == 1
    assert connection.execute("SELECT COUNT(*) FROM workflow_stages").fetchone()[0] == 12


def test_starting_the_run_is_audited_and_mirrored(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    connection = connect(settings.database_file)
    result = workflow.start_newsroom_run(connection, settings=settings)
    rows = connection.execute("SELECT action, entity_type, entity_id, detail_json FROM audit_logs").fetchall()
    assert len(rows) == 1
    assert rows[0][0] == "workflow.started"
    assert rows[0][1] == "workflow_run"
    assert rows[0][2] == result["run"]["run_id"]
    assert "newsroom_run" in rows[0][3]
    log_file = settings.logs_root / "actions.jsonl"
    assert log_file.is_file()
    assert "workflow.started" in log_file.read_text(encoding="utf-8")


def test_a_finished_run_does_not_block_a_new_one(tmp_path):
    connection = connect(tmp_path / "workflow.db")
    first = workflow.start_newsroom_run(connection)
    connection.execute(
        "UPDATE workflow_runs SET status = 'completed', finished_at = '2026-12-16T08:00:00+00:00' WHERE run_id = ?",
        (first["run"]["run_id"],),
    )
    second = workflow.start_newsroom_run(connection)
    assert second["created"] is True
    assert second["run"]["run_id"] != first["run"]["run_id"]
    runs = workflow.list_runs(connection)
    assert len(runs) == 2
    assert workflow.queued_run(connection)["run_id"] == second["run"]["run_id"]
    assert workflow.get_run(connection, "wfr_missing") is None


def test_stage_keys_cover_the_briefs_pipeline_in_order():
    assert workflow.NEWSROOM_STAGE_KEYS == (
        "discover",
        "score",
        "research",
        "verify",
        "ideate",
        "draft",
        "media",
        "quality_check",
        "approval",
        "schedule",
        "publish",
        "analytics",
    )
