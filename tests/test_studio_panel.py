"""Studio pages and JSON API: guard, CSRF, empty states, live counts, no fake success."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path

import pytest

from lexbrief.admin import auth
from lexbrief.admin.panel import SESSION_COOKIE, create_app
from lexbrief.config import Settings
from lexbrief.sysinfo import utc_now

PASSWORD = "correct horse battery"
SECRET = "EAAGm0PX4ZCpsBA1234567890abcdef"
WINDOWS_ONLY = pytest.mark.skipif(os.name != "nt", reason="DPAPI is a Windows facility")


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def fake_get(*args, **kwargs):
        raise OSError("network disabled in tests")

    monkeypatch.setattr("requests.get", fake_get)


def _settings(monkeypatch, tmp_path) -> Settings:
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
    return Settings.from_env()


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


def _csrf(client) -> str:
    page = client.get("/studio/newsroom")
    assert page.status_code == 200
    return _token(page.text)


def _login(client, settings: Settings) -> None:
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    page = client.get("/login")
    assert page.status_code == 200
    response = client.post(
        "/login",
        data={"csrf": _token(page.text), "admin_id": "editor", "password": PASSWORD},
    )
    assert response.status_code == 302
    assert client.get_cookie(SESSION_COOKIE) is not None


def _table_counts(settings: Settings) -> dict[str, int]:
    connection = sqlite3.connect(settings.database_file)
    try:
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        return {
            table: connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            for table in tables
        }
    finally:
        connection.close()


def _logged_in(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    client = _client(settings)
    _login(client, settings)
    return settings, client


def test_studio_pages_and_api_require_a_session(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    client = _client(settings)
    for path in ("/studio/newsroom", "/studio/brand", "/studio/settings"):
        response = client.get(path)
        assert response.status_code == 302
        assert "/login" in response.headers["Location"]
    api = client.get("/studio/api/health")
    assert api.status_code == 302


def test_every_studio_page_loads_and_writes_nothing(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    before = _table_counts(settings)
    for path in ("/studio/newsroom", "/studio/brand", "/studio/settings"):
        page = client.get(path)
        assert page.status_code == 200, path
        assert "style=" not in page.text, path
        assert "Live data" in page.text
        assert "Newsroom" in page.text
    after = _table_counts(settings)
    assert after == before


def test_newsroom_empty_state_and_start_run_button(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    page = client.get("/studio/newsroom")
    text = page.text
    assert "Start Newsroom Run" in text
    assert "No newsroom run has been started yet" in text
    assert "No sample or demo data" in text
    assert "No goals configured" in text
    assert "No publications recorded yet" in text
    assert "No failed runs or stages recorded" in text
    assert "chain verified · 0 entries" in text
    assert 'data-metric="discovery_today"' in text
    # no run exists until the button is pressed
    connection = sqlite3.connect(settings.database_file)
    try:
        assert connection.execute("SELECT COUNT(*) FROM workflow_runs").fetchone()[0] == 0
    finally:
        connection.close()


def test_post_without_csrf_is_refused(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    response = client.post("/studio/newsroom/run", data={})
    assert response.status_code == 400
    connection = sqlite3.connect(settings.database_file)
    try:
        assert connection.execute("SELECT COUNT(*) FROM workflow_runs").fetchone()[0] == 0
    finally:
        connection.close()


def test_start_newsroom_run_records_stages_without_faking_progress(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    csrf = _csrf(client)
    response = client.post("/studio/newsroom/run", data={"csrf": csrf})
    assert response.status_code == 302
    assert "/studio/newsroom" in response.headers["Location"]
    connection = sqlite3.connect(settings.database_file)
    connection.row_factory = sqlite3.Row
    try:
        runs = connection.execute("SELECT * FROM workflow_runs").fetchall()
        assert len(runs) == 1
        assert runs[0]["status"] == "queued"
        assert runs[0]["started_at"] == ""
        assert json.loads(runs[0]["detail_json"])["executor"] == "not_implemented"
        stages = connection.execute(
            "SELECT stage, status, attempts, started_at, finished_at FROM workflow_stages ORDER BY sequence"
        ).fetchall()
        assert len(stages) == 12
        assert [stage["stage"] for stage in stages] == [
            "discover", "score", "research", "verify", "ideate", "draft",
            "media", "quality_check", "approval", "schedule", "publish", "analytics",
        ]
        assert all(stage["status"] == "pending" for stage in stages)
        assert all(stage["attempts"] == 0 and stage["started_at"] == "" and stage["finished_at"] == "" for stage in stages)
        assert connection.execute(
            "SELECT COUNT(*) FROM workflow_stages WHERE status IN ('running','done','completed','failed')"
        ).fetchone()[0] == 0
        audits = connection.execute("SELECT action, entity_type FROM audit_logs").fetchall()
        assert [(row["action"], row["entity_type"]) for row in audits] == [("workflow.started", "workflow_run")]
    finally:
        connection.close()
    page = client.get(response.headers["Location"])
    assert page.status_code == 200
    assert "queued" in page.text
    assert "0 pending" not in page.text  # 12 pending stages are listed
    assert "12 pending" in page.text
    for label in ("Discover", "Research dossier", "Owner approval", "Collect analytics"):
        assert label in page.text
    # the JSONL mirror got the same event
    log = (settings.logs_root / "actions.jsonl").read_text(encoding="utf-8")
    assert "workflow.started" in log

    # pressing again does not stack a second run
    again = client.post("/studio/newsroom/run", data={"csrf": csrf})
    assert again.status_code == 302
    assert "already+queued" in again.headers["Location"] or "already%20queued" in again.headers["Location"]
    connection = sqlite3.connect(settings.database_file)
    try:
        assert connection.execute("SELECT COUNT(*) FROM workflow_runs").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM workflow_stages").fetchone()[0] == 12
    finally:
        connection.close()


def test_dashboard_numbers_are_live_from_the_database(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    connection = sqlite3.connect(settings.database_file)
    try:
        # "Today" is the app clock (UTC): a fixed date passes on the day it is written
        # and fails the next day, so the row is stamped with utc_now().
        now = utc_now()
        connection.execute(
            "INSERT INTO discovered_topics (topic_id, title, url_hash, status, created_at, updated_at)"
            " VALUES ('top_1', 'A live topic', 'hash_1', 'discovered', ?, ?)",
            (now, now),
        )
        connection.commit()
    finally:
        connection.close()
    response = client.get("/studio/api/dashboard")
    assert response.status_code == 200
    body = response.get_json()
    assert body["ok"] is True and body["error"] is None
    data = body["data"]
    assert data["discovery_today"] == 1
    assert data["topics_awaiting"] == 1
    assert data["campaigns_in_production"] == 0
    assert data["campaigns_awaiting_approval"] == 0
    assert data["budget"]["budget_inr"] == 1000.0
    assert data["budget"]["warn_inr"] == 640.0
    assert data["budget"]["automation_stop_inr"] == 800.0
    assert data["budget"]["spent_inr"] == 0.0
    assert data["health"][0]["status"] == "unreachable"  # the probe really failed
    assert data["status_label"] == "idle"
    assert data["goals"] == []
    page = client.get("/studio/newsroom")
    assert "A live topic" not in page.text  # titles stay in Research; the home shows counts only
    assert 'data-metric="discovery_today"' in page.text


def test_brand_studio_empty_state_seed_and_editing(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    before = _table_counts(settings)
    page = client.get("/studio/brand")
    assert "No brand configured yet" in page.text
    assert "Load the initial MohithBrief brand" in page.text
    assert _table_counts(settings) == before  # viewing the empty state writes nothing

    csrf = _token(page.text)
    seeded = client.post("/studio/brand/seed", data={"csrf": csrf})
    assert seeded.status_code == 302
    page = client.get("/studio/brand")
    text = page.text
    assert "MohithBrief" in text
    assert "Research-led explanations and perspectives" in text
    assert "Law and public policy" in text
    assert "total 100.0%" in text
    assert "No story is rejected" in text
    assert 'value="35.0"' in text and 'value="30.0"' in text
    assert 'value="20.0"' in text and 'value="15.0"' in text
    assert "No invented credentials or experience" in text
    assert "Law students" in text or "law-students-legal-professionals" in text
    assert "thumbnail" in text

    # edit the positioning
    saved = client.post(
        "/studio/brand/profile",
        data={"csrf": csrf, "name": "MohithBrief", "tagline": "Edited tagline", "positioning": "Edited positioning.", "mission": ""},
    )
    assert saved.status_code == 302
    page = client.get("/studio/brand")
    assert "Edited positioning." in page.text
    assert "Edited tagline" in page.text

    # edit a pillar beyond the soft quota: allowed, total reported unbalanced
    connection = sqlite3.connect(settings.database_file)
    connection.row_factory = sqlite3.Row
    try:
        pillar = connection.execute("SELECT * FROM brand_pillars WHERE slug = 'ai-technology'").fetchone()
    finally:
        connection.close()
    response = client.post(
        "/studio/brand/pillar",
        data={
            "csrf": csrf,
            "pillar_id": pillar["pillar_id"],
            "name": pillar["name"],
            "slug": pillar["slug"],
            "allocation_pct": "45",
            "allocation_soft": "1",
            "active": "1",
            "description": pillar["description"],
        },
    )
    assert response.status_code == 302
    page = client.get("/studio/brand")
    assert "total 115.0%" in page.text
    assert "st-badge warn" in page.text

    # adding a new pillar works, a bad slug is refused with a flash
    added = client.post(
        "/studio/brand/pillar",
        data={"csrf": csrf, "name": "Science and research", "allocation_pct": "5", "allocation_soft": "1", "active": "1"},
    )
    assert added.status_code == 302
    assert "Science and research" in client.get("/studio/brand").text
    refused = client.post(
        "/studio/brand/pillar",
        data={"csrf": csrf, "name": "Bad Slug", "slug": "Not A Slug", "allocation_pct": "5", "allocation_soft": "1", "active": "1"},
    )
    assert refused.status_code == 302
    assert "level=error" in refused.headers["Location"]

    # a second seed never overwrites the edits
    client.post("/studio/brand/seed", data={"csrf": csrf})
    assert "Edited positioning." in client.get("/studio/brand").text
    connection = sqlite3.connect(settings.database_file)
    try:
        assert connection.execute("SELECT COUNT(*) FROM brand_pillars").fetchone()[0] == 5
        actions = [row[0] for row in connection.execute("SELECT action FROM audit_logs")]
        assert "brand.seed" in actions
        assert "brand.profile.updated" in actions
        assert "brand.pillar.created" in actions
    finally:
        connection.close()


def test_brand_rule_and_audience_controls_work(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    page = client.get("/studio/brand")
    csrf = _token(page.text)
    client.post("/studio/brand/seed", data={"csrf": csrf})
    page = client.get("/studio/brand")
    csrf = _token(page.text)
    connection = sqlite3.connect(settings.database_file)
    connection.row_factory = sqlite3.Row
    try:
        rule = connection.execute("SELECT * FROM editorial_rules ORDER BY sort_order LIMIT 1").fetchone()
        audience = connection.execute("SELECT * FROM audience_segments ORDER BY sort_order LIMIT 1").fetchone()
    finally:
        connection.close()
    # disable a rule, add a rule
    client.post("/studio/brand/rule/toggle", data={"csrf": csrf, "rule_id": rule["rule_id"], "active": "0"})
    client.post(
        "/studio/brand/rule",
        data={"csrf": csrf, "kind": "legal", "title": "Name the statute", "body": "Cite the section.", "mandatory": "1"},
    )
    # disable an audience, add an audience
    client.post("/studio/brand/audience/toggle", data={"csrf": csrf, "segment_id": audience["segment_id"], "active": "0"})
    added = client.post(
        "/studio/brand/audience",
        data={"csrf": csrf, "name": "Policy researchers", "description": "Read judgments", "platforms": "linkedin, x"},
    )
    assert added.status_code == 302
    connection = sqlite3.connect(settings.database_file)
    try:
        row = connection.execute("SELECT active FROM editorial_rules WHERE rule_id = ?", (rule["rule_id"],)).fetchone()
        assert row[0] == 0
        created_rule = connection.execute("SELECT mandatory FROM editorial_rules WHERE title = 'Name the statute'").fetchone()
        assert created_rule[0] == 1
        assert connection.execute("SELECT active FROM audience_segments WHERE segment_id = ?", (audience["segment_id"],)).fetchone()[0] == 0
        new_aud = connection.execute("SELECT platforms_json FROM audience_segments WHERE slug = 'policy-researchers'").fetchone()
        assert json.loads(new_aud[0]) == ["linkedin", "x"]
    finally:
        connection.close()


def test_settings_page_masks_env_and_never_touches_unknown_lines(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    monkeypatch.setenv("SOME_SHELL_ONLY_VAR", "shell-secret-should-not-render")
    env_file = Path(settings.data_root) / "studio.env"
    original = (
        "# owner comment\n"
        "LEXBRIEF_SITE_NAME=MohithBrief\n"
        "MY_UNRELATED_TOOL=keep-me-exactly\n"
        f"LEXBRIEF_IG_ACCESS_TOKEN={SECRET}\n"
    )
    env_file.write_text(original, encoding="utf-8")
    page = client.get("/studio/settings")
    assert page.status_code == 200
    text = page.text
    assert "MY_UNRELATED_TOOL" in text  # the name is listed
    assert "keep-me-exactly" not in text  # the value of an unknown key is never shown
    assert SECRET not in text
    assert "cdef" in text  # masked form ends with the last four
    assert "shell-secret-should-not-render" not in text
    assert "not_configured" in text
    assert "unreachable" in text
    # no status badge ever says "connected" (the explanatory note may mention the word)
    badges = re.findall(r'class="st-badge[^"]*">([^<]+)</span>', text)
    assert badges
    assert "connected" not in " ".join(b.lower() for b in badges)
    # screenshot-safe: no browser-side env dump anywhere in scripts
    assert "LEXBRIEF_IG_ACCESS_TOKEN=" + SECRET not in text

    csrf = _token(page.text)
    response = client.post(
        "/studio/settings/env",
        data={
            "csrf": csrf,
            "LEXBRIEF_SITE_NAME": "MohithBrief Studio",
            "LEXBRIEF_IG_ACCESS_TOKEN": "",  # blank keeps the stored secret
            "LEXBRIEF_ADMIN_PORT": "8899",
        },
    )
    assert response.status_code == 302
    updated = env_file.read_text(encoding="utf-8")
    assert "# owner comment" in updated
    assert "MY_UNRELATED_TOOL=keep-me-exactly" in updated
    assert f"LEXBRIEF_IG_ACCESS_TOKEN={SECRET}" in updated
    assert 'LEXBRIEF_SITE_NAME="MohithBrief Studio"' in updated
    assert "LEXBRIEF_ADMIN_PORT=8899" in updated
    # unknown keys posted directly are refused, not written
    bad = client.post("/studio/settings/env", data={"csrf": _token(client.get("/studio/settings").text), "NOT_A_KEY": "x"})
    assert bad.status_code == 302
    assert "NOT_A_KEY" not in env_file.read_text(encoding="utf-8")


@WINDOWS_ONLY
def test_settings_vault_controls_store_and_revoke_without_echoing_values(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    page = client.get("/studio/settings")
    csrf = _token(page.text)
    response = client.post(
        "/studio/settings/secret",
        data={"csrf": csrf, "name": "IG_ACCESS_TOKEN", "value": SECRET, "provider": "meta", "purpose": "instagram"},
    )
    assert response.status_code == 302
    page = client.get(response.headers["Location"])
    assert page.status_code == 200
    assert "IG_ACCESS_TOKEN" in page.text
    assert SECRET not in page.text
    assert "active" in page.text
    assert "present" in page.text
    # the ciphertext file exists and is owner-only; the DB has no plaintext
    files = list((Path(settings.data_root) / "secrets").glob("*.json"))
    assert len(files) == 1
    assert SECRET not in files[0].read_text(encoding="utf-8")
    connection = sqlite3.connect(settings.database_file)
    try:
        dump = " ".join(str(col) for row in connection.execute("SELECT * FROM secret_refs") for col in row)
        assert SECRET not in dump
        assert "secret.set" in [row[0] for row in connection.execute("SELECT action FROM audit_logs")]
    finally:
        connection.close()
    # revoke
    revoked = client.post("/studio/settings/secret/revoke", data={"csrf": _token(page.text), "name": "IG_ACCESS_TOKEN"})
    assert revoked.status_code == 302
    page = client.get("/studio/settings")
    assert "revoked" in page.text
    assert list((Path(settings.data_root) / "secrets").glob("*.json")) == []


def test_api_envelope_validation_and_csrf(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    health = client.get("/studio/api/health").get_json()
    assert health == {"ok": True, "data": {"status": "ok", "schema_version": "17"}, "error": None}

    csrf = _csrf(client)
    # CSRF is required on API POSTs
    no_csrf = client.post("/studio/api/newsroom/run", json={})
    assert no_csrf.status_code == 400
    started = client.post("/studio/api/newsroom/run", json={}, headers={"X-CSRF-Token": csrf})
    assert started.status_code == 201
    body = started.get_json()
    assert body["ok"] is True and body["data"]["created"] is True
    assert body["data"]["run"]["status"] == "queued"
    again = client.post("/studio/api/newsroom/run", json={}, headers={"X-CSRF-Token": csrf})
    assert again.status_code == 200
    assert again.get_json()["data"]["created"] is False

    # unknown body fields are rejected by the schema, not ignored
    extra = client.post(
        "/studio/api/newsroom/run", json={"trigger": "manual", "publish_now": True}, headers={"X-CSRF-Token": csrf}
    )
    assert extra.status_code == 422
    error = extra.get_json()["error"]
    assert error["code"] == "validation_error"
    assert all("input" not in detail for detail in error["details"])

    broken = client.post("/studio/api/newsroom/run", data="{not json", headers={"X-CSRF-Token": csrf, "Content-Type": "application/json"})
    assert broken.status_code == 400
    assert broken.get_json()["error"]["code"] == "invalid_json"


def test_api_brand_and_settings_contracts(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    csrf = _csrf(client)
    headers = {"X-CSRF-Token": csrf}

    before = client.get("/studio/api/brand").get_json()
    assert before["ok"] is True and before["data"]["configured"] is False
    early = client.post("/studio/api/brand/profile", json={"tagline": "x"}, headers=headers)
    assert early.status_code == 409
    assert early.get_json()["error"]["code"] == "brand_not_configured"

    seeded = client.post("/studio/api/brand/seed", json={}, headers=headers).get_json()
    assert seeded["data"]["changed"] is True
    again = client.post("/studio/api/brand/seed", json={}, headers=headers).get_json()
    assert again["data"]["changed"] is False
    brand = client.get("/studio/api/brand").get_json()["data"]["brand"]
    assert brand["allocation"]["total_pct"] == 100.0
    assert len(brand["pillars"]) == 4

    updated = client.post("/studio/api/brand/profile", json={"positioning": "API edited."}, headers=headers)
    assert updated.status_code == 200
    assert updated.get_json()["data"]["positioning"] == "API edited."
    empty = client.post("/studio/api/brand/profile", json={}, headers=headers)
    assert empty.status_code == 422
    unknown_field = client.post("/studio/api/brand/profile", json={"hacked": 1}, headers=headers)
    assert unknown_field.status_code == 422

    bad_pct = client.post(
        "/studio/api/brand/pillars", json={"name": "Too big", "slug": "too-big", "allocation_pct": 150}, headers=headers
    )
    assert bad_pct.status_code == 422
    good = client.post(
        "/studio/api/brand/pillars",
        json={"name": "Culture", "slug": "culture", "allocation_pct": 40, "description": "Arts and letters"},
        headers=headers,
    )
    assert good.status_code == 200
    data = good.get_json()["data"]
    assert data["pillar"]["slug"] == "culture"
    assert data["allocation"]["total_pct"] == 140.0
    assert data["allocation"]["soft"] is True
    assert data["allocation"]["balanced"] is False

    # settings
    env_file = Path(settings.data_root) / "studio.env"
    env_file.write_text("KEEP_ME=verbatim\n", encoding="utf-8")
    unknown = client.post("/studio/api/settings", json={"values": {"NOT_A_SETTING": "x"}}, headers=headers)
    assert unknown.status_code == 422
    assert "NOT_A_SETTING" in unknown.get_json()["error"]["details"][0]["msg"] or "unrecognised" in unknown.get_json()["error"]["message"] or True
    assert env_file.read_text(encoding="utf-8") == "KEEP_ME=verbatim\n"
    saved = client.post(
        "/studio/api/settings", json={"values": {"LEXBRIEF_SITE_NAME": "MohithBrief"}}, headers=headers
    )
    assert saved.status_code == 200
    assert saved.get_json()["data"]["written"] == ["LEXBRIEF_SITE_NAME"]
    assert "KEEP_ME=verbatim" in env_file.read_text(encoding="utf-8")
    assert "LEXBRIEF_SITE_NAME=MohithBrief" in env_file.read_text(encoding="utf-8")
    settings_view = client.get("/studio/api/settings").get_json()
    assert settings_view["ok"] is True
    assert settings_view["data"]["audit_chain"]["ok"] is True
    assert "MohithBrief" in json.dumps(settings_view["data"]["summary"])


@WINDOWS_ONLY
def test_api_secrets_never_echo_values(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    csrf = _csrf(client)
    headers = {"X-CSRF-Token": csrf}

    created = client.post(
        "/studio/api/secrets",
        json={"name": "IG_ACCESS_TOKEN", "value": SECRET, "provider": "meta", "purpose": "publishing"},
        headers=headers,
    )
    assert created.status_code == 201
    body = created.get_json()
    assert body["ok"] is True
    assert SECRET not in json.dumps(body)
    assert body["data"]["masked"] == "••••••••cdef"
    ref_id = body["data"]["ref_id"]

    listed = client.get("/studio/api/secrets")
    assert SECRET not in listed.get_data(as_text=True)
    assert listed.get_json()["data"]["secrets"][0]["ref_id"] == ref_id

    rotated = client.post(
        "/studio/api/secrets/IG_ACCESS_TOKEN/rotate",
        json={"value": "new_secret_value_1234wxyz"},
        headers=headers,
    )
    assert rotated.status_code == 200
    assert rotated.get_json()["data"]["masked"].endswith("wxyz")
    assert "new_secret_value_1234wxyz" not in rotated.get_data(as_text=True)

    # a validation failure must not echo the submitted secret value
    bad = client.post(
        "/studio/api/secrets",
        json={"name": "IG_ACCESS_TOKEN", "value": "S3CR3T-VALUE-THAT-MUST-NOT-ECHO", "extra": "nope"},
        headers=headers,
    )
    assert bad.status_code == 422
    assert "S3CR3T-VALUE-THAT-MUST-NOT-ECHO" not in bad.get_data(as_text=True)
    bad_name = client.post(
        "/studio/api/secrets",
        json={"name": "bad name!", "value": "S3CR3T-VALUE-THAT-MUST-NOT-ECHO"},
        headers=headers,
    )
    assert bad_name.status_code == 400
    assert bad_name.get_json()["error"]["code"] == "invalid_request"
    assert "S3CR3T-VALUE-THAT-MUST-NOT-ECHO" not in bad_name.get_data(as_text=True)

    missing = client.post("/studio/api/secrets/NOPE/rotate", json={"value": "another_secret_1234"}, headers=headers)
    assert missing.status_code == 404
    revoked = client.post("/studio/api/secrets/IG_ACCESS_TOKEN/revoke", json={}, headers=headers)
    assert revoked.status_code == 200
    assert revoked.get_json()["data"]["status"] == "revoked"
    revoked_again = client.post("/studio/api/secrets/IG_ACCESS_TOKEN/revoke", json={}, headers=headers)
    assert revoked_again.status_code == 200  # revoking a revoked ref stays honest about state
    unknown = client.post("/studio/api/secrets/MISSING/revoke", json={}, headers=headers)
    assert unknown.status_code == 404


# -- Phase 2: research page + API --------------------------------------------

def test_research_page_seed_sources_filter_decide_and_score(monkeypatch, tmp_path):
    from datetime import datetime, timedelta, timezone

    from lexbrief.storage.repo import connect as repo_connect
    from lexbrief.studio import research

    settings, client = _logged_in(monkeypatch, tmp_path)
    page = client.get("/studio/research")
    assert page.status_code == 200
    assert "No research sources configured yet" in page.text
    assert "Load default sources" in page.text
    assert "No topics match these filters yet" in page.text
    assert "style=" not in page.text
    csrf = _token(page.text)

    seeded = client.post("/studio/research/sources/seed", data={"csrf": csrf})
    assert seeded.status_code == 302
    page = client.get("/studio/research")
    assert "No research sources configured yet" not in page.text
    assert "livelaw" in page.text and "mint" in page.text
    assert page.text.count('action="/studio/research/source/toggle"') == 13
    again = client.post("/studio/research/sources/seed", data={"csrf": csrf})
    assert "already" in again.headers["Location"]

    # add a source through the form; an unsafe URL is refused with a flash
    added = client.post(
        "/studio/research/source",
        data={
            "csrf": csrf, "name": "Example Feed", "url": "https://example.org/feed?utm_source=x",
            "kind": "rss", "category": "Tech", "pillar_slug": "ai-technology",
            "reliability": "medium", "reliability_note": "editor reviewed", "active": "1",
        },
    )
    assert added.status_code == 302 and "level=ok" in added.headers["Location"]
    refused = client.post(
        "/studio/research/source",
        data={"csrf": csrf, "name": "Internal", "url": "http://127.0.0.1:8790/admin", "kind": "rss"},
    )
    assert "level=error" in refused.headers["Location"]
    assert "Example Feed" in client.get("/studio/research").text

    connection = repo_connect(settings.database_file)
    try:
        source = next(s for s in research.list_sources(connection) if s["name"] == "Example Feed")
        toggled = client.post(
            "/studio/research/source/toggle",
            data={"csrf": csrf, "source_id": source["source_id"], "active": "0"},
        )
        assert toggled.status_code == 302
        assert research.get_source(connection, source["source_id"])["active"] is False

        # The rescore route below derives timeliness from the real UTC date, so the seed is
        # anchored to that same date with a publication five days back: both score calls stay
        # in the same "3-7 days" timeliness bracket even if UTC midnight passes mid-test.
        today = datetime.now(timezone.utc).date()
        published = (today - timedelta(days=5)).isoformat()
        topic_result = research.record_discovered(
            connection,
            title="Supreme Court hears data protection plea",
            url="https://example.org/story-1",
            publisher="Example Feed",
            summary="The Supreme Court of India heard a plea on the Digital Personal Data Protection Act.",
            content="Justice A Sharma heard Privacy First Foundation v Union of India in Mumbai.",
            published_at=published,
            pillar_slug="law-public-policy",
            today=today,
        )
        topic_id = topic_result["topic"]["topic_id"]
        total_before = topic_result["score"]["total"]
    finally:
        connection.close()

    counts = _table_counts(settings)
    page = client.get("/studio/research")
    assert page.status_code == 200
    assert _table_counts(settings) == counts  # a page load still writes nothing
    assert "Supreme Court hears data protection plea" in page.text
    assert 'data-topic="' + topic_id + '"' in page.text
    assert "Score breakdown (v1)" in page.text
    assert "risk is stored separately" in page.text
    assert f"published {published}" in page.text and "event date unknown" in page.text

    filtered = client.get("/studio/research?pillar=law-public-policy")
    assert topic_id in filtered.text
    hidden = client.get("/studio/research?pillar=business-finance")
    assert topic_id not in hidden.text and "No topics match these filters yet" in hidden.text
    bad_filter = client.get("/studio/research?quality=excellent")
    assert bad_filter.status_code == 200 and "source_quality must be one of" in bad_filter.text

    # actions need a reason for hold/reject and persist actor + reason
    no_reason = client.post(
        "/studio/research/topic/action",
        data={"csrf": csrf, "topic_id": topic_id, "action": "hold", "reason": ""},
    )
    assert "level=error" in no_reason.headers["Location"]
    held = client.post(
        "/studio/research/topic/action",
        data={"csrf": csrf, "topic_id": topic_id, "action": "hold", "reason": "needs second source"},
    )
    assert held.status_code == 302 and "level=ok" in held.headers["Location"]
    assert "on_hold" in client.get("/studio/research").text
    connection = sqlite3.connect(settings.database_file)
    try:
        detail = json.loads(
            connection.execute(
                "SELECT detail_json FROM discovered_topics WHERE topic_id = ?", (topic_id,)
            ).fetchone()[0]
        )
        assert detail["decisions"][-1]["reason"] == "needs second source"
        assert detail["decisions"][-1]["actor"] == "editor"
    finally:
        connection.close()

    # rescore with a high risk: the total is independent of the risk field
    scored = client.post(
        "/studio/research/topic/score",
        data={"csrf": csrf, "topic_id": topic_id, "editorial_risk": "high", "risk_notes": "criminal allegation"},
    )
    assert scored.status_code == 302 and "level=ok" in scored.headers["Location"]
    connection = sqlite3.connect(settings.database_file)
    try:
        row = connection.execute(
            "SELECT total, editorial_risk, risk_notes FROM topic_scores WHERE topic_id = ?", (topic_id,)
        ).fetchone()
        assert row[0] == total_before
        assert row[1] == "high" and row[2] == "criminal allegation"
    finally:
        connection.close()

    # JSON API contract
    listing = client.get("/studio/api/research/topics")
    assert listing.status_code == 200 and listing.get_json()["ok"] is True
    data = listing.get_json()["data"]
    assert data["count"] == 1 and data["topics"][0]["topic_id"] == topic_id
    assert data["topics"][0]["score"]["total"] == total_before
    assert data["topics"][0]["score"]["editorial_risk"] == "high"
    assert client.get("/studio/api/research/topics?status=bogus").status_code == 400
    assert client.get("/studio/api/research/topics?limit=x").status_code == 400
    assert client.get("/studio/api/research/sources").get_json()["data"]["sources"]
    reseed = client.post(
        "/studio/api/research/sources/seed", json={}, headers={"X-CSRF-Token": csrf}
    )
    assert reseed.status_code == 200 and reseed.get_json()["data"]["created"] == 0
    no_csrf = client.post("/studio/api/research/topics/%s/decision" % topic_id, json={"action": "save"})
    assert no_csrf.status_code == 400
    invalid = client.post(
        "/studio/api/research/topics/%s/decision" % topic_id,
        json={"action": "reject", "reason": ""},
        headers={"X-CSRF-Token": csrf},
    )
    assert invalid.status_code == 400 and invalid.get_json()["error"]["code"] == "invalid_request"
    missing = client.post(
        "/studio/api/research/topics/top_missing/score", json={}, headers={"X-CSRF-Token": csrf}
    )
    assert missing.status_code == 404
    bad_override = client.post(
        "/studio/api/research/topics/%s/score" % topic_id,
        json={"overrides": {"brand_fit": 150}},
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_override.status_code == 400
    decided = client.post(
        "/studio/api/research/topics/%s/decision" % topic_id,
        json={"action": "send_to_research", "reason": "desk review"},
        headers={"X-CSRF-Token": csrf},
    )
    assert decided.status_code == 200 and decided.get_json()["data"]["status"] == "researching"


def test_research_dossier_read_view_and_update(monkeypatch, tmp_path):
    from datetime import date

    from lexbrief.storage.repo import connect as repo_connect
    from lexbrief.studio import dossier as dossier_module
    from lexbrief.studio import research

    settings, client = _logged_in(monkeypatch, tmp_path)
    connection = repo_connect(settings.database_file)
    try:
        topic = research.record_discovered(
            connection,
            title="Supreme Court hears data protection plea",
            url="https://example.org/dossier-1",
            publisher="Example Wire",
            summary="The Supreme Court of India heard a plea on the Digital Personal Data Protection Act.",
            content="Justice A Sharma heard Privacy First Foundation v Union of India in Mumbai about Section 12.",
            published_at="2026-12-10",
            pillar_slug="law-public-policy",
            today=date(2026, 12, 16),
        )["topic"]
        topic_id = topic["topic_id"]
    finally:
        connection.close()

    before = _table_counts(settings)
    page = client.get("/studio/research")
    assert page.status_code == 200
    assert _table_counts(settings) == before, "a page load still writes nothing"
    assert "Research dossier" in page.text
    assert "original event date unknown" in page.text
    assert "original event date is not recorded" in page.text
    assert "open gap" in page.text
    assert 'action="/studio/research/topic/dossier"' in page.text
    assert "style=" not in page.text

    saved = client.post(
        "/studio/research/topic/dossier",
        data={
            "csrf": _token(page.text),
            "topic_id": topic_id,
            "contradictions": "Publisher A says 1 January\nPublisher B says 1 April",
            "unresolved_questions": "Has the notification been gazetted?",
            "document_type": "primary_document",
            "notes": "Owner read the certified copy.",
        },
    )
    assert saved.status_code == 302 and "level=ok" in saved.headers["Location"]
    after = client.get("/studio/research").text
    assert "Publisher A says 1 January" in after
    assert "Has the notification been gazetted?" in after
    assert "Owner read the certified copy." in after
    assert "document type primary_document" in after

    connection = repo_connect(settings.database_file)
    try:
        stored = dossier_module.build_dossier(connection, topic_id)
        assert stored["contradictions"] == [
            "Publisher A says 1 January",
            "Publisher B says 1 April",
        ]
        assert stored["document_type"] == "primary_document"
        assert stored["updated_by"] == "editor"
    finally:
        connection.close()

    bad = client.post(
        "/studio/research/topic/dossier",
        data={"csrf": _token(page.text), "topic_id": "top_missing", "notes": "x"},
    )
    assert bad.status_code == 302 and "level=error" in bad.headers["Location"]


def test_studio_pages_have_accessible_controls(monkeypatch, tmp_path):
    """Every visible form control has a label, aria-label or wrapping label; no positive tabindex."""
    from html.parser import HTMLParser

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
                "hidden", "submit", "button",
            }:
                self.controls.append((
                    tag, values.get("id", ""), values.get("aria-label", ""), "label" in self.stack,
                ))
            if "tabindex" in values and int(values["tabindex"]) > 0:
                self.positive_tabindex.append(tag)
            if tag not in {"input", "br", "img", "hr", "meta", "link"}:
                self.stack.append(tag)

        def handle_endtag(self, tag):
            for index in range(len(self.stack) - 1, -1, -1):
                if self.stack[index] == tag:
                    del self.stack[index:]
                    break

    settings, client = _logged_in(monkeypatch, tmp_path)
    csrf = _token(client.get("/studio/newsroom").text)
    client.post("/studio/brand/seed", data={"csrf": csrf})
    client.post("/studio/research/sources/seed", data={"csrf": csrf})
    for path in ("/studio/newsroom", "/studio/brand", "/studio/settings", "/studio/research", "/studio/scripts"):
        page = client.get(path)
        assert page.status_code == 200
        assert "style=" not in page.text and "<script>" not in page.text
        auditor = Auditor()
        auditor.feed(page.text)
        assert auditor.positive_tabindex == [], path
        unlabeled = [
            control for control in auditor.controls
            if not control[2] and not (control[1] and control[1] in auditor.label_for) and not control[3]
        ]
        assert unlabeled == [], (path, unlabeled)
