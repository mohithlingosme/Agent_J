"""Phase 9 (MB9-02): a stored secret never reaches a log, an audit row, an API body or a file.

Brief section 9 requires encrypted secrets, secret rotation and revocation, redacted logs and an
audit trail. The vault tests in ``test_studio_secrets.py`` prove the value is encrypted at rest and
masked in views; this file proves the other half: after the secret is set, listed, rotated, used by
a publishing account through a completed newsroom run and revoked, its plaintext is absent from

* every HTTP response body the Studio API and settings page return,
* ``logs/actions.jsonl`` and every other file under the temporary data root (database, WAL, vault
  ciphertext, media, reports, exports, admin files),
* every row of every SQLite table (``audit_logs``, ``secret_refs``, workflow rows, and the rest).
"""

from __future__ import annotations

import json
import os
import re
import sqlite3

import pytest

from lexbrief.admin import auth
from lexbrief.admin.panel import SESSION_COOKIE, create_app
from lexbrief.config import Settings
from lexbrief.storage.repo import connect
from lexbrief.studio import approval, audit, newsroom, publishing, secrets

WINDOWS_ONLY = pytest.mark.skipif(os.name != "nt", reason="DPAPI is a Windows facility")
PASSWORD = "correct horse battery"
DISCLOSURE = "AI-assisted drafting; reviewed and approved by the editor before publishing."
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
NOW_START = "2026-12-17T02:00:00+00:00"
NOW_DUE = "2026-12-17T05:00:00+00:00"


@pytest.fixture(autouse=True)
def _fresh_adapters():
    publishing.reset_adapters()
    try:
        yield
    finally:
        publishing.reset_adapters()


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


# -- scanning helpers -------------------------------------------------------


def _files_containing(root, needles: list[tuple[str, str]]) -> list[str]:
    """Every file under ``root`` whose raw bytes contain one of the needle values."""
    hits: list[str] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        for label, needle in needles:
            if needle.encode("utf-8") in data:
                hits.append(f"{path.relative_to(root)} :: {label}")
    return hits


def _db_text_containing(settings: Settings, needles: list[tuple[str, str]]) -> list[str]:
    """Every SQLite cell in every table that contains one of the needle values."""
    connection = sqlite3.connect(settings.database_file)
    hits: list[str] = []
    try:
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        for table in tables:
            try:
                rows = connection.execute(f'SELECT * FROM "{table}"').fetchall()
            except sqlite3.Error:
                continue
            for row in rows:
                blob = " ".join("" if cell is None else str(cell) for cell in row)
                for label, needle in needles:
                    if needle in blob:
                        hits.append(f"table {table} :: {label}")
    finally:
        connection.close()
    return hits


def _client(settings: Settings, tmp_path):
    app = create_app(settings)
    app.testing = True
    app.config["STUDIO_ENV_PATH"] = str(tmp_path / "studio.env")
    client = app.test_client()
    client.environ_base["REMOTE_ADDR"] = "127.0.0.1"
    return client


def _token(html: str) -> str:
    match = re.search(r'name="csrf" value="([^"]+)"', html)
    assert match, "csrf token missing"
    return match.group(1)


def _logged_in(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    client = _client(settings, tmp_path)
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    page = client.get("/login")
    response = client.post(
        "/login",
        data={"csrf": _token(page.text), "admin_id": "editor", "password": PASSWORD},
    )
    assert response.status_code == 302
    assert client.get_cookie(SESSION_COOKIE) is not None
    return settings, client


# -- tests ------------------------------------------------------------------


@WINDOWS_ONLY
def test_a_vault_secret_never_reaches_responses_logs_audit_or_database_files(monkeypatch, tmp_path):
    settings, client = _logged_in(monkeypatch, tmp_path)
    page = client.get("/studio/settings")
    assert page.status_code == 200
    csrf = {"X-CSRF-Token": _token(page.text)}
    form_csrf = csrf["X-CSRF-Token"]
    values = [
        # Deliberately not token-shaped: this test checks that values stay out of logs, and a
        # provider-shaped string would trip scripts/secret_scan.py for no benefit.
        ("first", "phase9-fixture-first-secret-0123456789"),
        ("rotated", "phase9-fixture-rotated-secret-0123456789"),
        ("form", "phase9-fixture-web-form-secret-0123456789"),
    ]

    created = client.post(
        "/studio/api/secrets",
        json={"name": "phase9_token", "value": values[0][1], "provider": "mock", "purpose": "log test"},
        headers=csrf,
    )
    assert created.status_code == 201
    body = created.get_data(as_text=True)
    assert values[0][1] not in body
    view = created.get_json()["data"]
    assert view["masked"].endswith("6789") and view["name"] == "phase9_token"

    listed = client.get("/studio/api/secrets")
    assert listed.status_code == 200
    list_body = listed.get_data(as_text=True)
    assert "phase9_token" in list_body and values[0][1] not in list_body

    rotated = client.post("/studio/api/secrets/phase9_token/rotate", json={"value": values[1][1]}, headers=csrf)
    assert rotated.status_code == 200
    rotated_body = rotated.get_data(as_text=True)
    assert values[0][1] not in rotated_body and values[1][1] not in rotated_body

    form = client.post(
        "/studio/settings/secret",
        data={
            "csrf": form_csrf,
            "name": "phase9_web_token",
            "value": values[2][1],
            "provider": "mock",
            "purpose": "form test",
        },
        follow_redirects=True,
    )
    assert form.status_code == 200
    form_body = form.get_data(as_text=True)
    assert "phase9_web_token" in form_body and values[2][1] not in form_body

    revoked_web = client.post(
        "/studio/settings/secret/revoke", data={"csrf": form_csrf, "name": "phase9_web_token"}
    )
    assert revoked_web.status_code == 302
    revoked_api = client.post("/studio/api/secrets/phase9_token/revoke", headers=csrf)
    assert revoked_api.status_code == 200

    # the actions log and the audit chain recorded the operations, without the values
    log_file = settings.logs_root / "actions.jsonl"
    assert log_file.is_file()
    log_text = log_file.read_text(encoding="utf-8")
    for action in ("secret.set", "secret.revoke"):
        assert action in log_text, action
    connection = sqlite3.connect(settings.database_file)
    try:
        actions = {row[0] for row in connection.execute("SELECT action FROM audit_logs")}
    finally:
        connection.close()
    assert {"secret.set", "secret.rotate", "secret.revoke"} <= actions

    assert _db_text_containing(settings, values) == []
    assert _files_containing(tmp_path, values) == []


@WINDOWS_ONLY
def test_a_newsroom_publish_with_a_vault_secret_leaves_no_plaintext_anywhere(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    db = connect(settings.database_file)
    secret_value = "mock-phase9-secret-value-0123456789"
    needles = [("mock_token", secret_value)]
    try:
        secrets.set_secret(db, settings, "mock_token", secret_value, provider="mock", purpose="publish test")
        account = publishing.register_account(
            db,
            platform="mock",
            account_name="Mock channel",
            external_account_id="mock-ext-1",
            secret_ref="mock_token",
            scopes=["mock.publish"],
            actor="owner",
        )
        assert account  # registered; storage shape is covered by test_studio_publishing.py
        publishing.set_automatic(
            db, "mock", enabled=True, actor="owner", confirm=True, reason="Phase 9 log test"
        )
        first = newsroom.start_newsroom_run(db, settings=settings, input=dict(TOPIC_INPUT), now=NOW_START)
        run = first["run"]
        context = (run.get("detail") or {}).get("context") or {}
        refs = [{"item_id": context["brief_item_id"], "version": 1}] + [
            {"item_id": sid, "version": 1} for sid in context["script_item_ids"]
        ]
        frozen = approval.freeze_campaign(
            db,
            context["campaign_id"],
            content_refs=refs,
            platform_targets=["mock"],
            disclosures=[DISCLOSURE],
            media_refs=list(context["media_asset_ids"]),
            schedule_at="2026-12-17T09:30",
            schedule_tz="Asia/Kolkata",
            actor="owner",
        )
        assert frozen["campaign"]["state"] == "APPROVED"
        adapter = publishing.MockAdapter(outcome="accepted")
        publishing.register_adapter("mock", adapter)
        resumed = newsroom.execute_run(
            db, run["run_id"], settings=settings, adapter=adapter, now=NOW_DUE
        )
        assert resumed["run"]["status"] == "completed"
        assert len(adapter.sent) == 1
        assert secret_value not in json.dumps(adapter.sent, default=str)
        assert audit.verify_chain(db)["ok"] is True
        assert _db_text_containing(settings, needles) == []
    finally:
        db.close()

    log_file = settings.logs_root / "actions.jsonl"
    assert log_file.is_file() and log_file.read_text(encoding="utf-8").strip()
    assert _files_containing(tmp_path, needles) == []
