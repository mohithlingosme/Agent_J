"""R2: observability snapshot, metrics endpoint and panel health header (FR-075).

All tests use a temporary data root and temporary database; the live database is never opened.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from lexbrief import budget, hosting_costs, observability, offsite
from lexbrief.admin import auth
from lexbrief.admin.panel import create_app
from lexbrief.config import Settings
from lexbrief.jobs import JobStore
from lexbrief.storage.repo import connect
from lexbrief.studio import schedules, secret_backends
from lexbrief import worker

NOW = "2026-12-17T06:00:00+00:00"
MONTH = "2026-12"
PASSWORD = "correct horse battery"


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
    monkeypatch.delenv("LEXBRIEF_OFFSITE_ROOT", raising=False)
    settings = Settings.from_env()
    connection = connect(settings.database_file)
    try:
        yield settings, connection
    finally:
        connection.close()


def _areas(snapshot: dict) -> list[str]:
    return [alert["area"] for alert in snapshot["alerts"]]


def test_empty_install_reports_every_area_and_the_missing_off_disk_copy(env) -> None:
    settings, connection = env
    snapshot = observability.health_snapshot(connection, settings, now=NOW)
    for key in (
        "queue",
        "workers",
        "provider",
        "schedules",
        "sources",
        "connectors",
        "cost",
        "security",
        "alerts",
        "errors",
    ):
        assert key in snapshot, key
    assert snapshot["errors"] == []
    assert snapshot["queue"]["total"] == 0
    assert snapshot["queue"]["by_status"]["queued"] == 0
    assert snapshot["workers"]["count"] == 0
    assert snapshot["schedules"]["total"] == 0
    assert snapshot["sources"]["recorded"] == 0
    assert "youtube" in snapshot["connectors"]["platforms"]
    assert "no adapter is probed" in snapshot["connectors"]["note"]
    assert snapshot["cost"]["api"]["inr"] == 0.0
    assert snapshot["cost"]["hosting"]["entries"] == 0
    assert snapshot["cost"]["hosting"]["recorded"] is False
    assert snapshot["security"]["secret_backend"] == "local"
    assert snapshot["security"]["offsite"]["configured"] is False
    # The only alert on a quiet, unconfigured install is the honest backup warning.
    assert _areas(snapshot) == ["backup"]
    assert "LEXBRIEF_OFFSITE_ROOT" in snapshot["alerts"][0]["message"]
    assert snapshot["status"] == "degraded"


def test_queue_worker_alerts_appear_and_clear(env) -> None:
    settings, connection = env
    store = JobStore(connection)
    job = store.create("publish.dispatch", "due now", run_after="2026-12-16T00:00:00+00:00", now=NOW)
    snapshot = observability.health_snapshot(connection, settings, now=NOW)
    assert snapshot["queue"]["open"] == 1
    assert snapshot["queue"]["due_now"] == 1
    messages = " | ".join(alert["message"] for alert in snapshot["alerts"])
    assert "no worker is alive" in messages

    # An alive worker clears the "no worker" warning.
    worker.register_worker(connection, "wrk_test", status="idle", now=NOW)
    snapshot = observability.health_snapshot(connection, settings, now=NOW)
    assert snapshot["workers"]["alive"] == 1
    assert "no worker is alive" not in " | ".join(a["message"] for a in snapshot["alerts"])

    # A running job with an expired lease is a stalled lease until recovery requeues it.
    connection.execute(
        "UPDATE jobs SET status = 'running', lease_owner = 'wrk_dead',"
        " lease_expires_at = '2026-12-17T05:00:00+00:00' WHERE job_id = ?",
        (job["job_id"],),
    )
    snapshot = observability.health_snapshot(connection, settings, now=NOW)
    assert snapshot["queue"]["stalled_leases"] == 1
    assert any("expired lease" in alert["message"] for alert in snapshot["alerts"])

    recovered = store.recover_stale_leases(now=NOW)
    assert [item["job_id"] for item in recovered] == [job["job_id"]]
    snapshot = observability.health_snapshot(connection, settings, now=NOW)
    assert snapshot["queue"]["stalled_leases"] == 0
    assert snapshot["queue"]["by_status"]["queued"] == 1


def test_stale_worker_is_reported(env) -> None:
    settings, connection = env
    worker.register_worker(
        connection, "wrk_old", status="running", now="2026-12-17T05:00:00+00:00"
    )
    snapshot = observability.health_snapshot(connection, settings, now=NOW)
    assert snapshot["workers"]["alive"] == 0
    assert snapshot["workers"]["stale"] == ["wrk_old"]
    assert any("stopped heartbeating" in alert["message"] for alert in snapshot["alerts"])


def test_schedule_section_shows_last_success_and_overdue(env) -> None:
    settings, connection = env
    created = schedules.create_schedule(
        connection,
        task="discovery",
        at_local="06:00",
        tz="Asia/Kolkata",
        name="morning discovery",
        settings=settings,
        now="2026-12-16T03:00:00+00:00",
    )
    assert created["created"] is True
    schedule_id = created["schedule"]["schedule_id"]
    job = JobStore(connection).get(schedule_id)
    payload = dict(job["payload"])
    payload["history"] = [
        {
            "at": "2026-12-16T00:30:00+00:00",
            "task": "discovery",
            "run_id": "run_abc",
            "created": True,
            "run_status": "completed",
            "waiting": False,
            "executed": ["discovery"],
            "outcome": "completed",
            "message": "done",
            "scheduled_for": "2026-12-16T00:30:00+00:00",
            "missed_count": 0,
            "missed": [],
            "caught_up": False,
        }
    ]
    connection.execute(
        "UPDATE jobs SET payload_json = ?, status = 'queued', run_after = ?, finished_at = '',"
        " lease_owner = '', lease_expires_at = '', heartbeat_at = '', claimed_by = ''"
        " WHERE job_id = ?",
        (
            json.dumps(payload),
            "2026-12-17T00:30:00+00:00",  # past relative to NOW: the schedule is overdue
            schedule_id,
        ),
    )
    snapshot = observability.health_snapshot(connection, settings, now=NOW)
    section = snapshot["schedules"]
    assert section["total"] == 1 and section["enabled"] == 1
    assert section["due_now"] == 1
    item = section["items"][0]
    assert item["task"] == "discovery"
    assert item["last_outcome"] == "completed"
    assert item["last_run_id"] == "run_abc"
    assert item["last_run_at"] == "2026-12-16T00:30:00+00:00"
    assert section["last_success_by_task"]["discovery"]["last_run_id"] == "run_abc"
    assert any(
        alert["area"] == "schedules" and schedule_id in alert["message"]
        for alert in snapshot["alerts"]
    )


def test_failing_and_stale_sources_are_reported(env) -> None:
    settings, connection = env
    connection.execute(
        "INSERT INTO source_health (source, checked_at, status, http_status, items,"
        " new_items, failures, detail) VALUES ('pib', ?, 'failing', 500, 0, 0, 3, 'server error')",
        (NOW,),
    )
    connection.execute(
        "INSERT INTO source_health (source, checked_at, status, http_status, items,"
        " new_items, failures, detail) VALUES ('mea', ?, 'stale', 200, 0, 0, 0, '')",
        (NOW,),
    )
    snapshot = observability.health_snapshot(connection, settings, now=NOW)
    section = snapshot["sources"]
    assert section["recorded"] == 2
    assert section["tally"]["failing"] == 1
    assert section["tally"]["stale"] == 1
    assert {item["source"] for item in section["items"]} == {"mea", "pib"}
    failing_alert = [a for a in snapshot["alerts"] if a["area"] == "sources" and "failing" in a["message"]]
    assert failing_alert and "pib" in failing_alert[0]["message"]
    assert any("stale" in a["message"] and "mea" in a["message"] for a in snapshot["alerts"])


def test_cost_section_warns_and_stops_with_the_ledger(env) -> None:
    settings, connection = env
    hosting_costs.record_cost(
        connection, category="compute", amount_inr=520.0, month=MONTH, vendor="vm"
    )
    connection.execute(
        "INSERT INTO budget_ledger (entry_id, month, provider, model, usd, fx_rate, inr,"
        " created_at) VALUES ('led_test', ?, 'p', 'm', 8.4, 83.0, 697.2, ?)",
        (MONTH, NOW),
    )
    snapshot = observability.health_snapshot(connection, settings, now=NOW)
    api = snapshot["cost"]["api"]
    assert api["month"] == MONTH
    assert api["inr"] == pytest.approx(697.2)
    assert api["state"] == budget.WARN
    assert api["remaining_automation_inr"] == pytest.approx(800.0 - 697.2)
    assert snapshot["cost"]["hosting"]["over_budget"] is True
    assert snapshot["cost"]["hosting"]["spent_inr"] == pytest.approx(520.0)
    messages = " | ".join(alert["message"] for alert in snapshot["alerts"])
    assert "warning band" in messages
    assert "exceeds the INR 500 monthly line" in messages

    connection.execute(
        "UPDATE budget_ledger SET inr = 830.0 WHERE entry_id = 'led_test'"
    )
    snapshot = observability.health_snapshot(connection, settings, now=NOW)
    assert snapshot["cost"]["api"]["state"] == budget.REFUSE
    assert any(
        alert["level"] == "critical" and alert["area"] == "cost" for alert in snapshot["alerts"]
    )
    assert snapshot["status"] == "critical"


def test_provider_and_secret_health_are_flagged_without_reading_values(env, monkeypatch) -> None:
    settings, connection = env
    monkeypatch.setenv("LEXBRIEF_MODEL_PROVIDER", "cloud")
    cloud_settings = Settings.from_env()
    snapshot = observability.health_snapshot(connection, cloud_settings, now=NOW)
    messages = " | ".join(alert["message"] for alert in snapshot["alerts"])
    assert "cloud_model/cloud_base_url is not set" in messages
    assert snapshot["provider"]["note"] == (
        "names and flags only; no credential value is read or returned here"
    )

    monkeypatch.delenv("LEXBRIEF_SECRET_TEST_TOKEN", raising=False)
    secret_backends.register_cloud_secret(
        connection, cloud_settings, "test_token", provider="example", storage="cloud_env"
    )
    snapshot = observability.health_snapshot(connection, cloud_settings, now=NOW)
    assert snapshot["security"]["secret_counts"]["unresolved"] == 1
    assert snapshot["security"]["unresolved_secrets"] == ["test_token"]
    assert any("do not resolve" in alert["message"] for alert in snapshot["alerts"])
    dumped = json.dumps(snapshot)
    assert "•" not in dumped


def test_configured_offsite_copy_clears_the_backup_alert_and_cli_reports_ok(
    env, monkeypatch, tmp_path, capsys
) -> None:
    settings, connection = env
    monkeypatch.setenv("LEXBRIEF_OFFSITE_ROOT", str(tmp_path / "offsite"))
    fresh = Settings.from_env()
    copy = offsite.backup_offsite(fresh, now=NOW, reason="test")
    assert copy["ok"] is True
    snapshot = observability.health_snapshot(connection, fresh, now=NOW)
    assert snapshot["status"] == "ok", snapshot["alerts"]
    assert snapshot["alerts"] == []
    assert snapshot["security"]["offsite"]["copies"] == 1

    assert observability.main(["--json"]) == 0  # CLI reads Settings.from_env()
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["status"] == "ok"
    assert data["alerts"] == []
    assert data["security"]["offsite"]["copies"] == 1


def test_cli_reports_degraded_when_offsite_is_missing(env, capsys) -> None:
    code = observability.main(["--json"])
    assert code == 1
    data = json.loads(capsys.readouterr().out)
    assert data["status"] == "degraded"
    assert "backup" in [alert["area"] for alert in data["alerts"]]
    assert observability.main([]) == 1
    text = capsys.readouterr().out
    assert "health degraded" in text
    assert "queue:" in text and "cost:" in text


def test_a_missing_table_is_reported_without_breaking_the_snapshot(env) -> None:
    settings, connection = env
    connection.execute("DROP TABLE workers")
    snapshot = observability.health_snapshot(connection, settings, now=NOW)
    assert snapshot["workers"] is None
    assert any(error.startswith("workers:") for error in snapshot["errors"])
    assert snapshot["queue"]["total"] == 0
    assert snapshot["provider"]["model_provider"]
    assert snapshot["status"] in ("degraded", "critical")


def test_render_text_leads_with_status_and_alerts(env) -> None:
    settings, connection = env
    snapshot = observability.health_snapshot(connection, settings, now=NOW)
    text = observability.render_text(snapshot)
    assert text.splitlines()[0].startswith("health degraded at 2026-12-17T06:00:00+00:00")
    assert "[warn] backup:" in text
    assert "workers: 0 alive of 0 registered" in text
    assert "cost: AI INR 0.00 of INR 1000" in text


# -- panel and JSON endpoint -------------------------------------------------


def _panel_client(settings: Settings):
    app = create_app(settings)
    app.testing = True
    app.config["STUDIO_ENV_PATH"] = str(Path(settings.data_root) / "studio.env")
    client = app.test_client()
    client.environ_base["REMOTE_ADDR"] = "127.0.0.1"
    return client


def _login(client, settings: Settings) -> None:
    auth.create_admin(settings, "editor", PASSWORD, totp_secret="")
    page = client.get("/login")
    assert page.status_code == 200
    match = re.search(r'name="csrf" value="([^"]+)"', page.text)
    assert match
    response = client.post(
        "/login", data={"csrf": match.group(1), "admin_id": "editor", "password": PASSWORD}
    )
    assert response.status_code == 302


def test_metrics_endpoint_requires_a_session_and_returns_the_snapshot(env) -> None:
    settings, connection = env
    client = _panel_client(settings)
    anonymous = client.get("/studio/api/metrics")
    assert anonymous.status_code == 302
    assert "/login" in anonymous.headers["Location"]

    _login(client, settings)
    reply = client.get("/studio/api/metrics")
    assert reply.status_code == 200
    body = reply.get_json()
    assert body["ok"] is True and body["error"] is None
    data = body["data"]
    for key in (
        "queue",
        "workers",
        "provider",
        "schedules",
        "sources",
        "connectors",
        "cost",
        "security",
        "alerts",
        "status",
    ):
        assert key in data, key
    assert data["cost"]["api"]["budget_inr"] == 1000.0
    assert data["cost"]["hosting"]["budget_inr"] == 500.0


def test_healthz_stays_plain_ok_and_adds_an_additive_summary_header(env) -> None:
    settings, connection = env
    client = _panel_client(settings)
    reply = client.get("/healthz")
    assert reply.status_code == 200
    assert reply.get_data(as_text=True) == "ok"
    assert reply.mimetype == "text/plain"
    assert reply.headers.get("X-LexBrief-Health") in ("ok", "degraded", "unknown")
    assert reply.headers.get("X-LexBrief-Alerts", "").isdigit()


def test_healthz_does_not_create_a_database_file(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LEXBRIEF_DB_FILE", str(tmp_path / "absent.db"))
    monkeypatch.setenv("LEXBRIEF_DEPLOY_MODE", "none")
    settings = Settings.from_env()
    app = create_app(settings)
    app.testing = True
    app.config["STUDIO_ENV_PATH"] = str(Path(settings.data_root) / "studio.env")
    # create_app itself opens the job connection, which creates the database file. Close it and
    # remove the file so the probe is the only thing that could recreate it.
    connection = app.extensions["lexbrief"].get("job_connection")
    if connection is not None:
        connection.close()
    for suffix in ("", "-wal", "-shm"):
        target = Path(str(settings.database_file) + suffix)
        if target.exists():
            target.unlink()
    client = app.test_client()
    client.environ_base["REMOTE_ADDR"] = "127.0.0.1"
    reply = client.get("/healthz")
    assert reply.status_code == 200 and reply.get_data(as_text=True) == "ok"
    assert not Path(settings.database_file).exists()
    assert reply.headers.get("X-LexBrief-Health") in (None, "unknown")
