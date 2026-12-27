"""Phase 8 HTTP API: newsroom executor, agent registry, knowledge base and schedules.

Every route sits behind the panel guard (session + CSRF) and answers in the standard
``{"ok", "data", "error"}`` envelope. The tests also prove a scheduled run reaches owner
approval through the API and publishes nothing.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest

from lexbrief.admin import auth
from lexbrief.admin.panel import SESSION_COOKIE, create_app
from lexbrief.config import Settings
from lexbrief.studio import publishing

PASSWORD = "correct horse battery"
TOPIC_INPUT = {
    "title": "Supreme Court hearing on environmental penalties",
    "url": "https://example.test/news/environmental-penalties-hearing",
    "publisher": "Example Law Reporter",
    "summary": (
        "The Supreme Court heard argument on how environmental penalties are calculated under"
        " the statute. The written order is expected within two weeks."
    ),
    "pillar_slug": "law-public-policy",
    "published_at": "2026-12-15",
}


@pytest.fixture(autouse=True)
def _fresh_adapters():
    publishing.reset_adapters()
    try:
        yield
    finally:
        publishing.reset_adapters()


def _client(settings: Settings):
    app = create_app(settings)
    app.testing = True
    app.config["STUDIO_ENV_PATH"] = str(Path(settings.data_root) / "studio.env")
    client = app.test_client()
    client.environ_base["REMOTE_ADDR"] = "127.0.0.1"
    return client


def _token(html: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    assert match, "csrf token missing"
    return match.group(1)


def _login(client, settings: Settings) -> None:
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    page = client.get("/login")
    response = client.post(
        "/login",
        data={"csrf": _token(page.text), "admin_id": "editor", "password": PASSWORD},
    )
    assert response.status_code == 302
    assert client.get_cookie(SESSION_COOKIE) is not None


def _logged_in(monkeypatch, tmp_path):
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setenv("LEXBRIEF_MEDIA_ROOT", str(tmp_path / "media"))
    monkeypatch.setenv("LEXBRIEF_LOGS_ROOT", str(tmp_path / "logs"))
    monkeypatch.setenv("LEXBRIEF_REPORTS_ROOT", str(tmp_path / "reports"))
    monkeypatch.setenv("LEXBRIEF_EXPORTS_ROOT", str(tmp_path / "exports"))
    monkeypatch.setenv("LEXBRIEF_SOCIAL_ROOT", str(tmp_path / "social"))
    monkeypatch.setenv("LEXBRIEF_BACKUPS_ROOT", str(tmp_path / "backups"))
    monkeypatch.setenv("LEXBRIEF_ADMIN_ROOT", str(tmp_path / "admin"))
    monkeypatch.setenv("LEXBRIEF_DEPLOY_MODE", "none")
    settings = Settings.from_env()
    client = _client(settings)
    _login(client, settings)
    return settings, client


def _csrf(client) -> dict[str, str]:
    page = client.get("/studio/newsroom")
    assert page.status_code == 200
    return {"X-CSRF-Token": _token(page.text)}


def _scalar(settings: Settings, sql: str, params: tuple = ()) -> int:
    connection = sqlite3.connect(settings.database_file)
    try:
        return int(connection.execute(sql, params).fetchone()[0])
    finally:
        connection.close()


def test_phase8_api_requires_login_and_csrf(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    anon = _client(settings)
    for path in (
        "/studio/api/agents",
        "/studio/api/knowledge/stats",
        "/studio/api/schedules",
        "/studio/api/newsroom/runs",
    ):
        assert anon.get(path).status_code in (302, 401), path
    no_csrf = client.post("/studio/api/knowledge/rebuild", json={})
    assert no_csrf.status_code == 400
    assert _scalar(settings, "SELECT COUNT(*) FROM knowledge_entries") == 0
    assert client.get("/studio/api/agents").status_code == 200


def test_agents_api_registers_lists_and_toggles(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    headers = _csrf(client)
    empty = client.get("/studio/api/agents").get_json()["data"]
    assert empty["agents"] == []
    assert empty["count"] == 0
    assert empty["registered"] is False
    assert "register" in empty["message"]
    assert "approval.approve" in empty["protected_scopes"]

    registered = client.post("/studio/api/agents/register", json={}, headers=headers)
    assert registered.status_code == 201
    body = registered.get_json()["data"]
    assert body["count"] == 9
    assert body["created"] is True
    assert [row["name"] for row in body["agents"]][0] == "Researcher"
    again = client.post("/studio/api/agents/register", json={}, headers=headers)
    assert again.status_code == 200
    assert again.get_json()["data"]["created"] is False

    listed = client.get("/studio/api/agents").get_json()["data"]
    assert listed["registered"] is True
    assert listed["stages"]["discover"] == "Researcher"
    writer = next(row for row in listed["agents"] if row["name"] == "Writer")
    assert writer["enabled"] is True
    assert writer["scopes"] == ["content.draft"]

    disabled = client.post(
        "/studio/api/agents/Writer/toggle",
        json={"enabled": False, "reason": "API test"},
        headers=headers,
    )
    assert disabled.status_code == 200
    assert disabled.get_json()["data"]["agent"]["enabled"] is False
    assert _scalar(
        settings, "SELECT COUNT(*) FROM audit_logs WHERE action = 'agents.disabled'"
    ) == 1

    missing = client.post(
        "/studio/api/agents/Nobody/toggle", json={"enabled": False}, headers=headers
    )
    assert missing.status_code == 404
    bad = client.post("/studio/api/agents/Writer/toggle", json={}, headers=headers)
    assert bad.status_code == 422


def test_newsroom_execute_runs_to_approval_and_reads_runs(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    headers = _csrf(client)
    started = client.post("/studio/api/newsroom/execute", json=TOPIC_INPUT, headers=headers)
    assert started.status_code == 201
    data = started.get_json()["data"]
    assert data["created"] is True
    assert data["status"] == "awaiting_approval"
    assert data["waiting"] is True
    assert "approval" in data["executed"]
    run_id = data["run"]["run_id"]
    assert data["run"]["trigger"] == "manual"

    second = client.post("/studio/api/newsroom/execute", json=TOPIC_INPUT, headers=headers)
    assert second.status_code == 200
    assert second.get_json()["data"]["created"] is False
    assert second.get_json()["data"]["run"]["run_id"] == run_id

    listed = client.get("/studio/api/newsroom/runs?limit=5").get_json()["data"]
    assert listed["count"] == 1
    assert listed["runs"][0]["run_id"] == run_id
    one = client.get(f"/studio/api/newsroom/runs/{run_id}")
    assert one.status_code == 200
    assert one.get_json()["data"]["run"]["run_id"] == run_id
    assert client.get("/studio/api/newsroom/runs/wfr_missing").status_code == 404

    missing_retry = client.post(
        "/studio/api/newsroom/runs/wfr_missing/retry", json={}, headers=headers
    )
    assert missing_retry.status_code == 404
    extra = client.post(
        "/studio/api/newsroom/execute",
        json={**TOPIC_INPUT, "unexpected": "field"},
        headers=headers,
    )
    assert extra.status_code == 422

    # Nothing was approved or published by starting the run.
    assert _scalar(settings, "SELECT COUNT(*) FROM publications") == 0
    assert _scalar(settings, "SELECT COUNT(*) FROM campaign_approvals") == 0


def test_knowledge_api_stats_notes_search_and_rebuild(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    headers = _csrf(client)
    stats = client.get("/studio/api/knowledge/stats").get_json()["data"]
    assert stats["total"] == 0
    assert "note" in stats["kinds"]
    assert stats["routes"]["dossier"] == "/studio/research"

    created = client.post(
        "/studio/api/knowledge/entries",
        json={
            "title": "House style",
            "body": "Keep headlines factual about environmental penalties.",
            "tags": ["style", "Law"],
            "campaign_id": "cmp_note",
        },
        headers=headers,
    )
    assert created.status_code == 201
    entry = created.get_json()["data"]["entry"]
    assert entry["kind"] == "note"
    assert entry["tags"] == ["Law", "style"]
    assert entry["campaign_id"] == "cmp_note"

    blank = client.post("/studio/api/knowledge/entries", json={"title": ""}, headers=headers)
    assert blank.status_code == 422

    search = client.get("/studio/api/knowledge/search?q=environmental").get_json()["data"]
    assert search["count"] == 1
    hit = search["results"][0]
    assert hit["entry_id"] == entry["entry_id"]
    assert hit["kind"] == "note"
    assert hit["links"]["route"] == "/studio/knowledge"
    assert hit["links"]["campaign_id"] == "cmp_note"

    bad_kind = client.get("/studio/api/knowledge/search?q=environmental&kinds=bogus")
    assert bad_kind.status_code == 422
    assert bad_kind.get_json()["error"]["code"] == "bad_kind"

    entries = client.get("/studio/api/knowledge/entries?kind=note").get_json()["data"]
    assert entries["count"] == 1
    rebuilt = client.post("/studio/api/knowledge/rebuild", json={}, headers=headers)
    assert rebuilt.status_code == 200
    body = rebuilt.get_json()["data"]
    assert body["counts"]["note"] == 1
    assert body["entries"] == 1


def test_schedules_api_creates_toggles_and_runs_due_to_approval(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    headers = _csrf(client)
    listed = client.get("/studio/api/schedules").get_json()["data"]
    assert listed["schedules"] == []
    assert listed["tasks"] == ["discovery", "research", "production"]
    assert "never publishes" in listed["note"]

    created = client.post(
        "/studio/api/schedules",
        json={
            "task": "discovery",
            "at_local": "06:00",
            "tz": "Asia/Kolkata",
            "name": "Morning discovery",
            "input": TOPIC_INPUT,
        },
        headers=headers,
    )
    assert created.status_code == 201
    schedule = created.get_json()["data"]["schedule"]
    schedule_id = schedule["schedule_id"]
    assert schedule["enabled"] is True
    assert schedule["next_run_at"].endswith("+00:00")
    assert schedule["input"] == TOPIC_INPUT

    duplicate = client.post(
        "/studio/api/schedules",
        json={
            "task": "discovery",
            "at_local": "06:00",
            "tz": "Asia/Kolkata",
            "name": "Morning discovery",
            "input": TOPIC_INPUT,
        },
        headers=headers,
    )
    assert duplicate.status_code == 200
    assert duplicate.get_json()["data"]["created"] is False

    for bad_body in (
        {"task": "publishing", "at_local": "06:00", "tz": "Asia/Kolkata"},
        {"task": "discovery", "at_local": "25:00", "tz": "Asia/Kolkata"},
        {"task": "discovery", "at_local": "06:00", "tz": "Europe/London"},
        {"task": "discovery", "at_local": "06:00", "tz": "UTC", "input": {"bogus": "x"}},
    ):
        response = client.post("/studio/api/schedules", json=bad_body, headers=headers)
        assert response.status_code == 422, bad_body

    off = client.post(
        f"/studio/api/schedules/{schedule_id}/toggle", json={"enabled": False}, headers=headers
    )
    assert off.status_code == 200
    assert off.get_json()["data"]["schedule"]["enabled"] is False
    assert off.get_json()["data"]["schedule"]["status"] == "cancelled"
    missing = client.post(
        "/studio/api/schedules/sch_missing/toggle", json={"enabled": True}, headers=headers
    )
    assert missing.status_code == 404
    on = client.post(
        f"/studio/api/schedules/{schedule_id}/toggle", json={"enabled": True}, headers=headers
    )
    assert on.status_code == 200
    assert on.get_json()["data"]["schedule"]["enabled"] is True
    assert on.get_json()["data"]["schedule"]["next_run_at"]

    # Nothing due yet.
    idle = client.post("/studio/api/schedules/due", json={}, headers=headers)
    assert idle.status_code == 200
    assert idle.get_json()["data"]["processed"] == 0

    # Make the row due in the past, then let the queue run it through the API.
    connection = sqlite3.connect(settings.database_file)
    try:
        connection.execute(
            "UPDATE jobs SET run_after = '2020-01-01T00:00:00+00:00' WHERE job_id = ?",
            (schedule_id,),
        )
        connection.commit()
    finally:
        connection.close()
    due = client.post("/studio/api/schedules/due", json={}, headers=headers)
    assert due.status_code == 200
    result = due.get_json()["data"]
    assert result["processed"] == 1
    occurrence = result["results"][0]["occurrence"]
    assert occurrence["outcome"] == "awaiting_approval"
    assert occurrence["waiting"] is True
    assert occurrence["created"] is True

    runs = client.get("/studio/api/newsroom/runs?limit=5").get_json()["data"]["runs"]
    assert runs[0]["run_id"] == occurrence["run_id"]
    assert runs[0]["trigger"] == "schedule:discovery"
    assert runs[0]["status"] == "awaiting_approval"
    assert _scalar(settings, "SELECT COUNT(*) FROM publications") == 0
    assert _scalar(settings, "SELECT COUNT(*) FROM campaign_approvals") == 0
