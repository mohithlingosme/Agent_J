"""Phase 8 Studio pages: Start Newsroom Run / retry, agent registry, knowledge base, schedules.

* ``/studio/operations`` and ``/studio/knowledge`` require login, write nothing on GET,
  show honest empty states and keep every control labelled with no inline style/script.
* Start Newsroom Run executes the full workflow through the shared executor and stops at
  owner approval; retry re-runs a stopped stage and reports a missing run honestly.
* Agent registration, toggling, knowledge notes, search, rebuild, schedule create/toggle
  and the due tick all persist and flash honest messages.
* The legacy ``/studio/newsroom/run`` route and newsroom page still work.
"""

from __future__ import annotations

import re
import sqlite3
from html.parser import HTMLParser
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


def _counts(settings: Settings, tables: list[str]) -> dict[str, int]:
    connection = sqlite3.connect(settings.database_file)
    try:
        return {
            table: connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            for table in tables
        }
    finally:
        connection.close()


def _rows(settings: Settings, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    connection = sqlite3.connect(settings.database_file)
    connection.row_factory = sqlite3.Row
    try:
        return connection.execute(sql, params).fetchall()
    finally:
        connection.close()


def _exec(settings: Settings, sql: str, params: tuple = ()) -> None:
    connection = sqlite3.connect(settings.database_file)
    try:
        connection.execute(sql, params)
        connection.commit()
    finally:
        connection.close()


class Auditor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.label_for = set()
        self.controls = []
        self.stack = []
        self.positive_tabindex = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "label" and values.get("for"):
            self.label_for.add(values["for"])
        if tag in {"input", "select", "textarea"} and values.get("type") not in {
            "hidden",
            "submit",
            "button",
        }:
            self.controls.append(
                (tag, values.get("id", ""), values.get("aria-label", ""), "label" in self.stack)
            )
        if "tabindex" in values and int(values["tabindex"]) > 0:
            self.positive_tabindex.append(tag)
        if tag not in {"input", "br", "img", "hr", "meta", "link"}:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index] == tag:
                del self.stack[index:]
                break


def _audit_page(html: str) -> None:
    assert "style=" not in html
    assert "<script>" not in html
    auditor = Auditor()
    auditor.feed(html)
    assert auditor.positive_tabindex == []
    unlabeled = [
        control
        for control in auditor.controls
        if not control[2]
        and not (control[1] and control[1] in auditor.label_for)
        and not control[3]
    ]
    assert unlabeled == []


# -- pages ---------------------------------------------------------------------


def test_phase8_pages_require_login_render_empty_states_and_write_nothing(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    anon = _client(settings)
    for path in ("/studio/operations", "/studio/knowledge"):
        assert anon.get(path).status_code in (302, 401)

    tracked = ["workflow_runs", "workflow_stages", "agents", "knowledge_entries", "jobs", "audit_logs"]
    before = _counts(settings, tracked)

    operations = client.get("/studio/operations")
    assert operations.status_code == 200
    text = operations.text
    assert "Operations" in text
    assert "Start Newsroom Run" in text
    assert "No newsroom run has been started yet" in text
    assert "No agents are registered yet" in text
    assert "Register the nine agents" in text
    assert "No schedule exists yet" in text
    assert "Run due schedules now" in text
    assert "never approves and never publishes" in text
    assert 'href="/studio/operations"' in text
    assert 'href="/studio/knowledge"' in text
    _audit_page(text)

    knowledge = client.get("/studio/knowledge")
    assert knowledge.status_code == 200
    text = knowledge.text
    assert "Knowledge Base" in text
    assert "Rebuild knowledge index" in text
    assert "Save an owner note" in text
    assert "No knowledge entries match" in text
    assert "0 entries" in text
    _audit_page(text)

    assert _counts(settings, tracked) == before


def test_operations_page_executes_newsroom_run_and_lists_stages(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    csrf = _token(client.get("/studio/operations").text)

    started = client.post("/studio/newsroom/execute", data={"csrf": csrf, **TOPIC_INPUT})
    assert started.status_code == 302
    location = started.headers["Location"]
    assert location.startswith("/studio/operations")
    assert "level=ok" in location
    run_id = re.search(r"run=(wfr_[a-z0-9_]+)", location).group(1)

    runs = _rows(settings, "SELECT run_id, trigger, actor, status FROM workflow_runs")
    assert len(runs) == 1
    assert runs[0]["run_id"] == run_id
    assert runs[0]["trigger"] == "manual"
    assert runs[0]["actor"] == "owner"
    assert runs[0]["status"] == "awaiting_approval"

    stages = _rows(
        settings, "SELECT stage, status FROM workflow_stages WHERE run_id = ? ORDER BY sequence", (run_id,)
    )
    assert len(stages) == 12
    by_stage = {row["stage"]: row["status"] for row in stages}
    assert by_stage["approval"] == "waiting"
    assert by_stage["publish"] == "pending"

    followed = client.get(location)
    assert followed.status_code == 200
    text = followed.text
    assert run_id in text
    assert "awaiting_approval" in text
    assert "approval" in text
    assert "No stage is failed or blocked" in text
    _audit_page(text)

    duplicate = client.post("/studio/newsroom/execute", data={"csrf": csrf, **TOPIC_INPUT})
    assert duplicate.status_code == 302
    assert "level=warn" in duplicate.headers["Location"]
    assert _counts(settings, ["workflow_runs"])["workflow_runs"] == 1
    assert _counts(settings, ["publications", "campaign_approvals"]) == {
        "publications": 0,
        "campaign_approvals": 0,
    }

    listed = client.get("/studio/operations")
    assert listed.status_code == 200
    assert run_id in listed.text
    assert "1 shown" in listed.text


def test_retry_route_reruns_stopped_stage_and_reports_missing_run(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    csrf = _token(client.get("/studio/operations").text)

    failed = client.post(
        "/studio/newsroom/execute", data={"csrf": csrf, "topic_id": "dsc_missing_topic"}
    )
    assert failed.status_code == 302
    location = failed.headers["Location"]
    run_id = re.search(r"run=(wfr_[a-z0-9_]+)", location).group(1)
    rows = _rows(settings, "SELECT status FROM workflow_runs WHERE run_id = ?", (run_id,))
    assert rows[0]["status"] == "failed"
    stage = _rows(
        settings, "SELECT status, attempts FROM workflow_stages WHERE run_id = ? AND stage = 'discover'", (run_id,)
    )[0]
    assert stage["status"] == "failed"
    assert stage["attempts"] == 1

    page = client.get(f"/studio/operations?run={run_id}")
    assert page.status_code == 200
    assert "Retry run" in page.text
    _audit_page(page.text)

    retried = client.post(f"/studio/newsroom/runs/{run_id}/retry", data={"csrf": csrf})
    assert retried.status_code == 302
    assert "level=warn" in retried.headers["Location"]
    assert f"run={run_id}" in retried.headers["Location"]
    stage = _rows(
        settings, "SELECT status, attempts FROM workflow_stages WHERE run_id = ? AND stage = 'discover'", (run_id,)
    )[0]
    assert stage["status"] == "failed"
    assert stage["attempts"] == 2
    actions = [row["action"] for row in _rows(settings, "SELECT action FROM audit_logs")]
    assert "workflow.retried" in actions

    missing = client.post("/studio/newsroom/runs/wfr_missing/retry", data={"csrf": csrf})
    assert missing.status_code == 302
    assert "level=error" in missing.headers["Location"]


def test_operations_page_registers_lists_and_toggles_agents(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    csrf = _token(client.get("/studio/operations").text)

    registered = client.post("/studio/agents/register", data={"csrf": csrf})
    assert registered.status_code == 302
    assert "level=ok" in registered.headers["Location"]
    assert _counts(settings, ["agents"])["agents"] == 9
    again = client.post("/studio/agents/register", data={"csrf": csrf})
    assert again.status_code == 302
    assert "level=warn" in again.headers["Location"]
    assert _counts(settings, ["agents"])["agents"] == 9

    page = client.get("/studio/operations")
    assert page.status_code == 200
    text = page.text
    assert "Researcher" in text
    assert "Writer" in text
    assert "Disable Writer" in text
    assert "approval.approve" in text
    assert "registered" in text
    _audit_page(text)

    writer = _rows(settings, "SELECT agent_id, enabled FROM agents WHERE name = 'Writer'")[0]
    assert writer["enabled"] == 1
    toggled = client.post(
        f"/studio/agents/{writer['agent_id']}/toggle",
        data={"csrf": csrf, "enabled": "0", "reason": "pilot pause"},
    )
    assert toggled.status_code == 302
    assert "level=ok" in toggled.headers["Location"]
    row = _rows(settings, "SELECT enabled FROM agents WHERE agent_id = ?", (writer["agent_id"],))[0]
    assert row["enabled"] == 0
    disabled_audit = _rows(settings, "SELECT detail_json FROM audit_logs WHERE action = 'agents.disabled'")
    assert len(disabled_audit) == 1
    assert "pilot pause" in disabled_audit[0]["detail_json"]

    page = client.get("/studio/operations")
    assert "Enable Writer" in page.text
    assert "disabled" in page.text

    missing = client.post(
        "/studio/agents/agt_missing/toggle", data={"csrf": csrf, "enabled": "1", "reason": "x"}
    )
    assert missing.status_code == 302
    assert "level=error" in missing.headers["Location"]


def test_knowledge_page_saves_notes_searches_and_rebuilds(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    csrf = _token(client.get("/studio/knowledge").text)

    blank = client.post(
        "/studio/knowledge/notes", data={"csrf": csrf, "title": "   ", "body": "no title"}
    )
    assert blank.status_code == 302
    assert "level=error" in blank.headers["Location"]
    assert _counts(settings, ["knowledge_entries"])["knowledge_entries"] == 0

    saved = client.post(
        "/studio/knowledge/notes",
        data={
            "csrf": csrf,
            "title": "House style",
            "body": "Use environmental penalties precisely; never paraphrase the statute.",
            "tags": "style, Law",
            "campaign_id": "cmp_note",
        },
    )
    assert saved.status_code == 302
    assert "level=ok" in saved.headers["Location"]
    rows = _rows(settings, "SELECT kind, title, tags_json FROM knowledge_entries")
    assert len(rows) == 1
    assert rows[0]["kind"] == "note"
    assert rows[0]["title"] == "House style"
    assert "Law" in rows[0]["tags_json"] and "style" in rows[0]["tags_json"]

    found = client.get("/studio/knowledge?q=environmental")
    assert found.status_code == 200
    text = found.text
    assert "House style" in text
    assert "environmental penalties" in text
    assert "open /studio/knowledge" in text
    assert "cmp_note" in text
    assert "Save an owner note" in text
    _audit_page(text)

    bad_kind = client.get("/studio/knowledge?kind=bogus")
    assert bad_kind.status_code == 200
    assert 'role="alert"' in bad_kind.text
    assert "unknown knowledge kind" in bad_kind.text

    rebuilt = client.post("/studio/knowledge/rebuild", data={"csrf": csrf})
    assert rebuilt.status_code == 302
    assert "level=ok" in rebuilt.headers["Location"]
    assert _counts(settings, ["knowledge_entries"])["knowledge_entries"] == 1
    page = client.get("/studio/knowledge")
    assert "1 entries" in page.text
    assert "note" in page.text


def test_schedule_routes_create_toggle_run_due_and_stop_at_approval(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    csrf = _token(client.get("/studio/operations").text)

    invalid = client.post(
        "/studio/schedules/create",
        data={"csrf": csrf, "task": "publishing", "at_local": "06:00", "tz": "Asia/Kolkata"},
    )
    assert invalid.status_code == 302
    assert "level=error" in invalid.headers["Location"]
    assert _counts(settings, ["jobs"])["jobs"] == 0

    created = client.post(
        "/studio/schedules/create",
        data={
            "csrf": csrf,
            "task": "discovery",
            "at_local": "06:00",
            "tz": "Asia/Kolkata",
            "name": "Morning discovery",
            "enabled": "1",
            **TOPIC_INPUT,
        },
    )
    assert created.status_code == 302
    assert "level=ok" in created.headers["Location"]
    jobs = _rows(settings, "SELECT job_id, kind, status, run_after FROM jobs")
    assert len(jobs) == 1
    assert jobs[0]["kind"] == "newsroom.schedule"
    assert jobs[0]["status"] == "queued"
    assert jobs[0]["run_after"].endswith("+00:00")
    schedule_id = jobs[0]["job_id"]

    duplicate = client.post(
        "/studio/schedules/create",
        data={
            "csrf": csrf,
            "task": "discovery",
            "at_local": "06:00",
            "tz": "Asia/Kolkata",
            "name": "Morning discovery",
            "enabled": "1",
        },
    )
    assert duplicate.status_code == 302
    assert "level=warn" in duplicate.headers["Location"]
    assert _counts(settings, ["jobs"])["jobs"] == 1

    page = client.get("/studio/operations")
    assert page.status_code == 200
    text = page.text
    assert "Morning discovery" in text
    assert "06:00" in text
    assert "Asia/Kolkata" in text
    assert "Disable" in text
    assert "not run yet" in text
    _audit_page(text)

    disabled = client.post(
        f"/studio/schedules/{schedule_id}/toggle", data={"csrf": csrf, "enabled": "0"}
    )
    assert disabled.status_code == 302
    assert "level=ok" in disabled.headers["Location"]
    assert _rows(settings, "SELECT status FROM jobs WHERE job_id = ?", (schedule_id,))[0]["status"] == "cancelled"
    assert "Enable" in client.get("/studio/operations").text

    enabled = client.post(
        f"/studio/schedules/{schedule_id}/toggle", data={"csrf": csrf, "enabled": "1"}
    )
    assert enabled.status_code == 302
    assert "level=ok" in enabled.headers["Location"]
    row = _rows(settings, "SELECT status, run_after FROM jobs WHERE job_id = ?", (schedule_id,))[0]
    assert row["status"] == "queued"
    assert row["run_after"] > "2026-12-16"

    early = client.post("/studio/schedules/due", data={"csrf": csrf})
    assert early.status_code == 302
    assert "level=warn" in early.headers["Location"]
    assert _counts(settings, ["workflow_runs"])["workflow_runs"] == 0

    _exec(settings, "UPDATE jobs SET run_after = '2020-01-01T00:00:00+00:00' WHERE job_id = ?", (schedule_id,))
    due = client.post("/studio/schedules/due", data={"csrf": csrf})
    assert due.status_code == 302
    assert "level=ok" in due.headers["Location"]
    runs = _rows(settings, "SELECT run_id, trigger, actor, status FROM workflow_runs")
    assert len(runs) == 1
    assert runs[0]["trigger"] == "schedule:discovery"
    assert runs[0]["actor"] == "owner"
    assert runs[0]["status"] == "awaiting_approval"
    rearmed = _rows(settings, "SELECT status, run_after, attempts FROM jobs WHERE job_id = ?", (schedule_id,))[0]
    assert rearmed["status"] == "queued"
    assert rearmed["run_after"] != "2020-01-01T00:00:00+00:00"
    assert rearmed["attempts"] == 1
    assert _counts(settings, ["publications", "campaign_approvals"]) == {
        "publications": 0,
        "campaign_approvals": 0,
    }
    after = client.get("/studio/operations")
    assert "awaiting_approval" in after.text
    assert "not run yet" not in after.text

    missing = client.post(
        "/studio/schedules/sch_missing/toggle", data={"csrf": csrf, "enabled": "1"}
    )
    assert missing.status_code == 302
    assert "level=error" in missing.headers["Location"]


def test_phase8_legacy_newsroom_routes_still_work(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    page = client.get("/studio/newsroom")
    assert page.status_code == 200
    csrf = _token(page.text)
    legacy = client.post("/studio/newsroom/run", data={"csrf": csrf})
    assert legacy.status_code == 302
    assert legacy.headers["Location"].startswith("/studio/newsroom")
    runs = _rows(settings, "SELECT actor, status FROM workflow_runs")
    assert len(runs) == 1
    assert runs[0]["actor"] == "editor"
    assert runs[0]["status"] == "queued"
    assert client.get("/studio/newsroom").status_code == 200
    operations = client.get("/studio/operations")
    assert operations.status_code == 200
    assert "queued" in operations.text
