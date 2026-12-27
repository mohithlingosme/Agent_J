"""Hash-chained audit log: sequence, tamper detection and the JSONL mirror."""

from __future__ import annotations

import json

import pytest

from lexbrief.actionlog import read_actions
from lexbrief.config import Settings
from lexbrief.storage.repo import connect
from lexbrief.studio import audit


def _settings(monkeypatch, tmp_path) -> Settings:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(tmp_path / "logs"))
    return Settings.from_env()


def _db(tmp_path):
    return connect(tmp_path / "audit.db")


def test_an_empty_chain_verifies():
    # verify on a connection needs a database; build one through the real schema
    import sqlite3
    from lexbrief.storage.schema import initialize_schema

    connection = sqlite3.connect(":memory:", isolation_level=None)
    initialize_schema(connection)
    result = audit.verify_chain(connection)
    assert result == {"ok": True, "checked": 0, "broken_at_seq": None, "reason": ""}


def test_each_entry_chains_to_the_one_before_it(tmp_path):
    connection = _db(tmp_path)
    first = audit.record(connection, "brand.seed", actor="owner", entity_type="brand_profile", entity_id="brand_x", detail={"a": 1})
    second = audit.record(connection, "workflow.started", actor="owner", entity_type="workflow_run", entity_id="wfr_1", detail="queued")
    third = audit.record(connection, "secret.set", actor="editor", entity_type="secret_ref", entity_id="sec_1", detail={"name": "X"})
    assert first["prev_hash"] == audit.GENESIS_HASH
    assert second["prev_hash"] == first["entry_hash"]
    assert third["prev_hash"] == second["entry_hash"]
    assert audit.verify_chain(connection)["ok"] is True
    assert audit.verify_chain(connection)["checked"] == 3
    # canonical detail: sorted keys, compact separators
    stored = connection.execute("SELECT detail_json FROM audit_logs WHERE seq = ?", (first["seq"],)).fetchone()[0]
    assert stored == '{"a":1}'
    assert first["audit_id"].startswith("aud_")


def test_an_empty_action_is_refused(tmp_path):
    connection = _db(tmp_path)
    with pytest.raises(ValueError):
        audit.record(connection, "   ")
    assert connection.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] == 0


def test_editing_a_detail_is_detected(tmp_path):
    connection = _db(tmp_path)
    audit.record(connection, "one", detail={"amount": 1})
    middle = audit.record(connection, "two", detail={"amount": 2})
    audit.record(connection, "three", detail={"amount": 3})
    connection.execute("UPDATE audit_logs SET detail_json = ? WHERE seq = ?", ('{"amount":99}', middle["seq"]))
    result = audit.verify_chain(connection)
    assert result["ok"] is False
    assert result["broken_at_seq"] == middle["seq"]
    assert "entry_hash" in result["reason"]


def test_editing_an_entry_hash_is_detected_on_that_row(tmp_path):
    connection = _db(tmp_path)
    first = audit.record(connection, "one")
    audit.record(connection, "two")
    connection.execute("UPDATE audit_logs SET entry_hash = ? WHERE seq = ?", ("f" * 64, first["seq"]))
    result = audit.verify_chain(connection)
    assert result["ok"] is False
    assert result["broken_at_seq"] == first["seq"]
    assert "entry_hash" in result["reason"]


def test_editing_a_prev_hash_breaks_the_link_at_that_row(tmp_path):
    connection = _db(tmp_path)
    audit.record(connection, "one")
    second = audit.record(connection, "two")
    connection.execute("UPDATE audit_logs SET prev_hash = ? WHERE seq = ?", ("f" * 64, second["seq"]))
    result = audit.verify_chain(connection)
    assert result["ok"] is False
    assert result["broken_at_seq"] == second["seq"]
    assert "prev_hash" in result["reason"]


def test_deleting_a_middle_row_is_detected(tmp_path):
    connection = _db(tmp_path)
    audit.record(connection, "one")
    middle = audit.record(connection, "two")
    audit.record(connection, "three")
    connection.execute("DELETE FROM audit_logs WHERE seq = ?", (middle["seq"],))
    result = audit.verify_chain(connection)
    assert result["ok"] is False
    assert result["broken_at_seq"] == middle["seq"] + 1


def test_recent_returns_newest_first(tmp_path):
    connection = _db(tmp_path)
    audit.record(connection, "first")
    audit.record(connection, "second")
    audit.record(connection, "third")
    rows = audit.recent(connection, limit=2)
    assert [row["action"] for row in rows] == ["third", "second"]


def test_record_and_mirror_writes_the_same_event_to_actions_jsonl(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    connection = connect(settings.database_file)
    entry = audit.record_and_mirror(
        settings,
        connection,
        "workflow.started",
        actor="owner",
        entity_type="workflow_run",
        entity_id="wfr_x",
        detail={"kind": "newsroom_run"},
        status="queued",
    )
    assert entry["mirrored"] is True
    actions = read_actions(settings, limit=10)
    assert len(actions) == 1
    assert actions[0]["action"] == "workflow.started"
    assert actions[0]["audit_id"] == entry["audit_id"]
    assert actions[0]["status"] == "queued"
    assert json.loads(actions[0]["detail"]) == {"kind": "newsroom_run"}
    # the chain itself still verifies after mirroring
    assert audit.verify_chain(connection)["ok"] is True
