"""R11 production hardening: SLOs, security posture, traceability, release checklist and sign-off.

Every test runs against a temporary data root and temporary database. The live database is never
opened, no network or model call is made, and no owner sign-off is written outside ``tmp_path``.
"""

from __future__ import annotations

import dataclasses
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from lexbrief import backup, hardening, hosting_costs, offsite, restore
from lexbrief.config import Settings
from lexbrief.jobs import JobStore
from lexbrief.storage.repo import connect
from lexbrief.studio import audit, publishing, schedules

NOW = "2026-12-17T06:00:00+00:00"
MONTH = "2026-12"


def _ts(stamp: str) -> float:
    return datetime.fromisoformat(stamp).timestamp()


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
        yield settings, connection, tmp_path
    finally:
        connection.close()


def _slo_map(report: dict) -> dict:
    return {item["id"]: item for item in report["items"]}


def _item_map(report: dict) -> dict:
    return {item["id"]: item for item in report["items"]}


def _evidence() -> dict:
    return {
        "gate": {
            "schema": "mohithbrief-release-gate-v1",
            "result": "pass",
            "exit_code": 0,
            "generated_at": NOW,
            "collected": 3533,
            "counts": {"passed": 3532, "skipped": 1, "failed": 0},
            "checks_passed": 9,
            "checks_total": 9,
            "critical_files": ["tests/test_r11_hardening.py", "tests/test_secret_scan.py"],
            "critical_failed": [],
            "critical_skipped_unexpected": [],
            "failed": [],
        },
        "hardening": {
            "generated_at": NOW,
            "evaluation": "r11_hardening",
            "passed": True,
            "failed_metrics": [],
            "metrics": {"slo_accuracy": 1.0},
            "scenarios": [{"id": "slo", "checks": 5, "passed": True, "failed_checks": []}],
            "model_calls": 0,
            "network_calls": 0,
        },
        "restore_drill": {"ok": True, "generated_at": NOW},
    }


def _fresh_backup(settings: Settings) -> Path:
    directory = Path(settings.backups_root)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "lexbrief-20261217T050000Z.db"
    path.write_bytes(b"placeholder backup file")
    return path


def test_single_tenant_schema_has_no_tenant_scoped_columns(env) -> None:
    settings, connection, _ = env
    posture = hardening.security_posture(connection, settings)
    assert posture["by_id"]["single_tenant"] == "ok"
    check = next(c for c in posture["checks"] if c["id"] == "single_tenant")
    assert "none tenant-scoped" in check["detail"]
    assert "single-tenant" in check["detail"]

    # A table that did carry a tenant column is caught, not waved through.
    connection.execute("CREATE TABLE r11_tenant_probe (id TEXT PRIMARY KEY, tenant_id TEXT)")
    posture = hardening.security_posture(connection, settings)
    assert posture["by_id"]["single_tenant"] == "fail"
    assert posture["state"] == "fail"
    check = next(c for c in posture["checks"] if c["id"] == "single_tenant")
    assert "r11_tenant_probe.tenant_id" in check["detail"]
    connection.execute("DROP TABLE r11_tenant_probe")


def test_empty_install_slos_are_unmeasured_not_met(env) -> None:
    settings, connection, _ = env
    report = hardening.evaluate_slos(connection, settings, now=NOW)
    slos = _slo_map(report)
    assert slos["backup_freshness"]["state"] == "breached"
    assert slos["queue_backlog"]["state"] == "met"
    assert slos["ai_budget"]["state"] == "met"
    for key in (
        "restore_drill",
        "schedule_overdue",
        "source_freshness",
        "hosting_budget",
        "offsite_copy",
    ):
        assert slos[key]["state"] == "unmeasured", key
    assert report["overall"] == "breached"
    assert report["counts"] == {"met": 2, "at_risk": 0, "breached": 1, "unmeasured": 5}
    assert report["by_state"]["breached"] == ["backup_freshness"]
    assert report["model_calls"] == 0 and report["network_calls"] == 0
    assert set(report["specs"]) == set(hardening.SLO_SPECS)


def test_backup_freshness_ages_move_through_the_three_states(env) -> None:
    settings, connection, _ = env
    path = _fresh_backup(settings)
    base = _ts(NOW)
    for hours, expected in ((20, "met"), (40, "at_risk"), (60, "breached")):
        stamp = base - hours * 3600
        os.utime(path, (stamp, stamp))
        slo = _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["backup_freshness"]
        assert slo["state"] == expected, hours
        assert slo["measured"]["age_hours"] == pytest.approx(float(hours), abs=0.02)


def test_restore_drill_states_come_from_the_drill_record(env) -> None:
    settings, connection, _ = env
    directory = Path(settings.backups_root)
    directory.mkdir(parents=True, exist_ok=True)
    record = directory / restore.DRILL_RECORD
    base = _ts(NOW)

    def _write(ok: str, days: int) -> None:
        record.write_text(
            f"drilled_at: 2026-12-01T00:00:00+00:00\nok: {ok}\nschema_version: 17\n",
            encoding="utf-8",
        )
        stamp = base - days * 86400
        os.utime(record, (stamp, stamp))

    _write("yes", 10)
    assert _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["restore_drill"]["state"] == "met"
    _write("yes", 38)
    assert _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["restore_drill"]["state"] == "at_risk"
    _write("yes", 50)
    assert _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["restore_drill"]["state"] == "breached"
    _write("no", 1)
    slo = _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["restore_drill"]
    assert slo["state"] == "breached"
    assert "did not succeed" in slo["detail"]
    record.unlink()
    assert _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["restore_drill"]["state"] == "unmeasured"


def test_real_backup_and_rehearsal_prove_two_objectives(env) -> None:
    settings, connection, _ = env
    backup.backup_database(settings, reason="r11 test")
    report = restore.rehearse(settings)
    assert report["ok"] is True
    assert restore.last_drill(settings)["ok"] is True

    slos = _slo_map(hardening.evaluate_slos(connection, settings))
    assert slos["backup_freshness"]["state"] == "met"
    assert slos["restore_drill"]["state"] == "met"
    assert slos["restore_drill"]["measured"]["schema_version"] == "17"


def test_queue_backlog_oldest_job_and_stalled_lease(env) -> None:
    settings, connection, _ = env
    store = JobStore(connection)
    job = store.create("publish.dispatch", "due now", run_after="2026-12-16T00:00:00+00:00", now=NOW)

    slo = _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["queue_backlog"]
    assert slo["state"] == "met"

    connection.execute("UPDATE jobs SET created_at = ? WHERE job_id = ?", ("2026-12-16T00:00:00+00:00", job["job_id"]))
    slo = _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["queue_backlog"]
    assert slo["state"] == "at_risk"

    connection.execute("UPDATE jobs SET created_at = ? WHERE job_id = ?", ("2026-12-14T18:00:00+00:00", job["job_id"]))
    slo = _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["queue_backlog"]
    assert slo["state"] == "breached"

    # A fresh job with an expired lease is at_risk even when its age is small.
    connection.execute("UPDATE jobs SET created_at = ?, status = 'running', lease_owner = 'wrk_dead',"
                       " lease_expires_at = '2026-12-17T05:00:00+00:00' WHERE job_id = ?",
                       (NOW, job["job_id"]))
    slo = _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["queue_backlog"]
    assert slo["state"] == "at_risk"
    assert slo["measured"]["stalled_leases"] == 1


def test_schedule_overdue_counts(env) -> None:
    settings, connection, _ = env
    later = schedules.create_schedule(
        connection,
        task="discovery",
        at_local="23:00",
        tz="Asia/Kolkata",
        name="night discovery",
        settings=settings,
        now="2026-12-17T05:00:00+00:00",
    )
    assert later["created"] is True
    slo = _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["schedule_overdue"]
    assert slo["state"] == "met"
    assert slo["measured"]["total"] == 1 and slo["measured"]["due_now"] == 0

    for index, at in enumerate(("06:00", "07:00"), start=1):
        created = schedules.create_schedule(
            connection,
            task="discovery",
            at_local=at,
            tz="Asia/Kolkata",
            name=f"morning discovery {index}",
            settings=settings,
            now="2026-12-16T03:00:00+00:00",
        )
        assert created["created"] is True
        slo = _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["schedule_overdue"]
        assert slo["state"] == "at_risk", at

    schedules.create_schedule(
        connection,
        task="discovery",
        at_local="08:00",
        tz="Asia/Kolkata",
        name="morning discovery 3",
        settings=settings,
        now="2026-12-16T03:00:00+00:00",
    )
    slo = _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["schedule_overdue"]
    assert slo["state"] == "breached"
    assert slo["measured"]["due_now"] == 3


def test_source_freshness_ratio_thresholds(env) -> None:
    settings, connection, _ = env
    for index in range(5):
        connection.execute(
            "INSERT INTO source_health (source, checked_at, status, http_status, items,"
            " new_items, failures, detail) VALUES (?, ?, 'ok', 200, 3, 1, 0, '')",
            (f"good{index}", NOW),
        )
    slo = _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["source_freshness"]
    assert slo["state"] == "met"
    assert slo["measured"]["ratio"] == pytest.approx(1.0)

    for index in range(2):
        connection.execute(
            "INSERT INTO source_health (source, checked_at, status, http_status, items,"
            " new_items, failures, detail) VALUES (?, ?, 'failing', 500, 0, 0, 2, 'err')",
            (f"bad{index}", NOW),
        )
    slo = _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["source_freshness"]
    assert slo["state"] == "at_risk"  # 5/7

    for index in range(2, 4):
        connection.execute(
            "INSERT INTO source_health (source, checked_at, status, http_status, items,"
            " new_items, failures, detail) VALUES (?, ?, 'failing', 500, 0, 0, 2, 'err')",
            (f"bad{index}", NOW),
        )
    slo = _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["source_freshness"]
    assert slo["state"] == "breached"  # 5/9


def test_ai_budget_walk_from_allow_to_warn_to_refuse(env) -> None:
    settings, connection, _ = env
    connection.execute(
        "INSERT INTO budget_ledger (entry_id, month, provider, model, usd, fx_rate, inr,"
        " created_at) VALUES ('led_r11', ?, 'p', 'm', 8.4, 83.0, 697.2, ?)",
        (MONTH, NOW),
    )
    slo = _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["ai_budget"]
    assert slo["state"] == "at_risk"
    assert slo["measured"]["state"] == "warn"

    connection.execute("UPDATE budget_ledger SET inr = 830.0 WHERE entry_id = 'led_r11'")
    slo = _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["ai_budget"]
    assert slo["state"] == "breached"
    assert slo["measured"]["state"] == "refuse"

    connection.execute("DELETE FROM budget_ledger WHERE entry_id = 'led_r11'")
    slo = _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["ai_budget"]
    assert slo["state"] == "met"


def test_hosting_budget_unrecorded_is_not_free(env) -> None:
    settings, connection, _ = env
    slo = _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["hosting_budget"]
    assert slo["state"] == "unmeasured"
    assert "unrecorded is not free" in slo["detail"]

    hosting_costs.record_cost(connection, category="compute", amount_inr=120.0, month=MONTH, vendor="vm")
    slo = _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["hosting_budget"]
    assert slo["state"] == "met"

    hosting_costs.record_cost(connection, category="compute", amount_inr=400.0, month=MONTH, vendor="vm")
    slo = _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["hosting_budget"]
    assert slo["state"] == "breached"
    assert slo["measured"]["over_budget"] is True


def test_offsite_copy_states_and_age(env, tmp_path) -> None:
    settings, connection, _ = env
    slo = _slo_map(hardening.evaluate_slos(connection, settings, now=NOW))["offsite_copy"]
    assert slo["state"] == "unmeasured"

    configured = dataclasses.replace(settings, offsite_root=str(tmp_path / "offsite"))
    slo = _slo_map(hardening.evaluate_slos(connection, configured, now=NOW))["offsite_copy"]
    assert slo["state"] == "breached"  # configured but no successful copy

    (Path(configured.raw_root)).mkdir(parents=True, exist_ok=True)
    recent = offsite.backup_offsite(configured, now=NOW)
    assert recent["ok"] is True
    slo = _slo_map(hardening.evaluate_slos(connection, configured, now=NOW))["offsite_copy"]
    assert slo["state"] == "met"
    assert slo["measured"]["copies"] == 1

    old = "2026-12-07T06:00:00+00:00"  # 10 days before NOW
    assert offsite.backup_offsite(configured, now=old)["ok"] is True
    slo = _slo_map(hardening.evaluate_slos(connection, configured, now=NOW))["offsite_copy"]
    assert slo["state"] == "at_risk"

    older = "2026-12-01T06:00:00+00:00"  # 16 days before NOW
    assert offsite.backup_offsite(configured, now=older)["ok"] is True
    slo = _slo_map(hardening.evaluate_slos(connection, configured, now=NOW))["offsite_copy"]
    assert slo["state"] == "breached"


def test_security_posture_is_read_only_and_never_carries_a_secret(env) -> None:
    settings, connection, _ = env
    before = connection.total_changes
    posture = hardening.security_posture(connection, settings)
    assert connection.total_changes == before
    assert posture["secret_values_included"] is False
    assert posture["model_calls"] == 0 and posture["network_calls"] == 0
    ids = [check["id"] for check in posture["checks"]]
    assert ids == [
        "policy_flags_locked",
        "publish_controls",
        "secrets",
        "panel_auth",
        "audit_chain",
        "single_tenant",
        "connectors_live_verified",
        "offsite_backup",
        "backup_and_drill",
        "db_integrity",
        "schema_version",
        "deploy_mode",
    ]
    assert posture["by_id"]["policy_flags_locked"] == "ok"
    assert posture["by_id"]["db_integrity"] == "ok"
    assert posture["by_id"]["schema_version"] == "ok"
    assert posture["by_id"]["audit_chain"] == "ok"
    assert posture["by_id"]["secrets"] == "ok"
    # An unconfigured install is honest: warnings, not a silent pass.
    assert posture["by_id"]["panel_auth"] == "warning"
    assert posture["by_id"]["offsite_backup"] == "warning"
    assert posture["by_id"]["backup_and_drill"] == "warning"
    assert posture["state"] == "warning"
    dumped = json.dumps(posture, sort_keys=True)
    for forbidden in ("password_hash", "totp_secret", '"secret_value"', '"api_key"'):
        assert forbidden not in dumped


def test_posture_audit_chain_tamper_turns_fail(env) -> None:
    settings, connection, _ = env
    audit.record(connection, "r11.probe", actor="owner", detail={"ok": True}, created_at=NOW)
    audit.record(connection, "r11.probe.two", actor="owner", detail={"ok": True}, created_at=NOW)
    posture = hardening.security_posture(connection, settings)
    assert posture["by_id"]["audit_chain"] == "ok"

    seq = int(connection.execute("SELECT MAX(seq) FROM audit_logs").fetchone()[0])
    connection.execute("UPDATE audit_logs SET detail_json = ? WHERE seq = ?", ('{"ok": false}', seq))
    posture = hardening.security_posture(connection, settings)
    assert posture["by_id"]["audit_chain"] == "fail"
    assert posture["state"] == "fail"
    check = next(c for c in posture["checks"] if c["id"] == "audit_chain")
    assert "broken at seq" in check["detail"]


def test_posture_on_a_closed_connection_reports_fail_not_raises(env) -> None:
    settings, connection, _ = env
    connection.close()
    posture = hardening.security_posture(connection, settings)
    assert posture["state"] == "fail"
    for failing in ("publish_controls", "secrets", "audit_chain", "db_integrity", "schema_version"):
        assert posture["by_id"][failing] == "fail", failing
    # Settings-only checks still answer.
    assert posture["by_id"]["policy_flags_locked"] == "ok"


def test_checklist_on_empty_install_is_honest(env, tmp_path) -> None:
    settings, connection, _ = env
    report = hardening.release_checklist(
        connection, settings, evidence_dir=tmp_path / "no-evidence", now=NOW
    )
    items = _item_map(report)
    assert items["full_suite_gate"]["state"] == "unmeasured"
    assert items["secret_scan_in_critical"]["state"] == "unmeasured"
    assert items["hardening_evaluation"]["state"] == "unmeasured"
    assert items["restore_drill_proof"]["state"] == "unmeasured"
    assert items["failure_traceability"]["state"] == "pass"
    assert items["end_to_end_traceability"]["state"] == "pass"
    assert items["slo_state"]["state"] == "fail"  # no backup exists yet
    assert items["security_posture"]["state"] == "pass"
    assert items["owner_signoff"]["state"] == "pending_owner"
    assert report["engineering_ready"] is False
    assert report["ready_for_owner_signoff"] is False
    assert report["signed"] is False
    assert report["counts"]["pending_owner"] == 1
    assert report["model_calls"] == 0 and report["network_calls"] == 0


def test_checklist_with_passing_evidence_waits_for_owner_then_accepts_signoff(env) -> None:
    settings, connection, _ = env
    _fresh_backup(settings)
    report = hardening.release_checklist(
        connection,
        settings,
        evidence=_evidence(),
        evidence_dir=Path(settings.backups_root),  # unused: evidence is supplied
        now=NOW,
    )
    items = _item_map(report)
    for key in (
        "full_suite_gate",
        "secret_scan_in_critical",
        "hardening_evaluation",
        "restore_drill_proof",
        "failure_traceability",
        "end_to_end_traceability",
        "slo_state",
        "security_posture",
    ):
        assert items[key]["state"] == "pass", key
    assert items["owner_signoff"]["state"] == "pending_owner"
    assert report["engineering_ready"] is True
    assert report["ready_for_owner_signoff"] is True
    assert report["signed"] is False

    digest = report["checklist_digest"]
    with pytest.raises(ValueError):
        hardening.record_signoff(settings, signer="", statement="x", digest=digest)
    with pytest.raises(ValueError):
        hardening.record_signoff(settings, signer="Mohith", statement="  ", digest=digest)
    with pytest.raises(ValueError):
        hardening.record_signoff(settings, signer="Mohith", statement="x", digest="")

    recorded = hardening.record_signoff(
        settings,
        signer="Mohith",
        statement="I have read the checklist and sign the release.",
        digest=digest,
        now=NOW,
    )
    assert recorded["schema"] == hardening.SIGNOFF_SCHEMA
    assert recorded["signed_at"] == NOW
    assert hardening.signoff_path(settings).is_file()

    signed = hardening.release_checklist(
        connection, settings, evidence=_evidence(), evidence_dir=settings.backups_root, now=NOW
    )
    items = _item_map(signed)
    assert items["owner_signoff"]["state"] == "pass"
    assert signed["engineering_ready"] is True
    assert signed["signed"] is True
    assert signed["ready_for_owner_signoff"] is False


def test_signoff_digest_goes_stale_when_the_checklist_changes(env) -> None:
    settings, connection, _ = env
    _fresh_backup(settings)
    first = hardening.release_checklist(
        connection, settings, evidence=_evidence(), evidence_dir=settings.backups_root, now=NOW
    )
    hardening.record_signoff(
        settings, signer="Mohith", statement="signed", digest=first["checklist_digest"], now=NOW
    )
    # Removing the backup changes the SLO item, so the recorded digest no longer matches.
    for path in Path(settings.backups_root).glob("lexbrief-*.db"):
        path.unlink()
    stale = hardening.release_checklist(
        connection, settings, evidence=_evidence(), evidence_dir=settings.backups_root, now=NOW
    )
    assert stale["checklist_digest"] != first["checklist_digest"]
    assert _item_map(stale)["owner_signoff"]["state"] == "fail"
    assert "digest mismatch" in _item_map(stale)["owner_signoff"]["detail"]
    assert stale["signed"] is False

    # A sign-off file that is not valid JSON is a fail, not a crash or a pass.
    hardening.signoff_path(settings).write_text("{not json", encoding="utf-8")
    broken = hardening.release_checklist(
        connection, settings, evidence=_evidence(), evidence_dir=settings.backups_root, now=NOW
    )
    assert _item_map(broken)["owner_signoff"]["state"] == "fail"


def test_flawed_gate_evidence_fails_the_checklist(env) -> None:
    settings, connection, _ = env
    _fresh_backup(settings)
    evidence = _evidence()
    evidence["gate"]["counts"] = {"passed": 3530, "skipped": 1, "failed": 2}
    evidence["gate"]["failed"] = ["tests/test_x.py::test_a", "tests/test_x.py::test_b"]
    evidence["gate"]["critical_files"] = ["tests/test_r11_hardening.py"]
    report = hardening.release_checklist(
        connection, settings, evidence=evidence, evidence_dir=settings.backups_root, now=NOW
    )
    items = _item_map(report)
    assert items["full_suite_gate"]["state"] == "fail"
    assert items["secret_scan_in_critical"]["state"] == "fail"
    assert report["engineering_ready"] is False
    assert report["ready_for_owner_signoff"] is False

    evidence = _evidence()
    evidence["hardening"]["passed"] = False
    evidence["hardening"]["failed_metrics"] = ["slo_accuracy"]
    report = hardening.release_checklist(
        connection, settings, evidence=evidence, evidence_dir=settings.backups_root, now=NOW
    )
    assert _item_map(report)["hardening_evaluation"]["state"] == "fail"

    evidence = _evidence()
    evidence["restore_drill"] = {"ok": False}
    report = hardening.release_checklist(
        connection, settings, evidence=evidence, evidence_dir=settings.backups_root, now=NOW
    )
    assert _item_map(report)["restore_drill_proof"]["state"] == "fail"


def test_checklist_digest_ignores_only_the_owner_item() -> None:
    base = [
        {"id": "full_suite_gate", "state": "pass"},
        {"id": "slo_state", "state": "pass"},
        {"id": "owner_signoff", "state": "pending_owner"},
    ]
    signed = [dict(base[0]), dict(base[1]), {"id": "owner_signoff", "state": "pass"}]
    changed = [dict(base[0]), {"id": "slo_state", "state": "fail"}, dict(base[2])]
    assert hardening.checklist_digest(base) == hardening.checklist_digest(signed)
    assert hardening.checklist_digest(base) != hardening.checklist_digest(changed)
    assert len(hardening.checklist_digest(base)) == 64


def test_cli_posture_sees_publish_controls_rows_on_a_readonly_connection(env, capsys) -> None:
    """A real publish_controls row must not turn the read-only posture check into a TypeError."""
    settings, connection, _ = env
    publishing.pause_control(connection, actor="owner", reason="r11 regression", at=NOW)

    code = hardening.main(["posture", "--json"])
    payload = json.loads(capsys.readouterr().out)

    assert code == 0
    assert payload["by_id"]["publish_controls"] == "ok"
    detail = next(c["detail"] for c in payload["checks"] if c["id"] == "publish_controls")
    assert "master pause is on" in detail


def test_cli_slo_posture_checklist_status_and_signoff(env, capsys, tmp_path) -> None:
    settings, connection, _ = env
    evidence_dir = tmp_path / "evidence"
    evidence_dir.mkdir()
    for name, key in (
        (hardening.GATE_FILE, "gate"),
        (hardening.HARDENING_FILE, "hardening"),
        (hardening.RESTORE_FILE, "restore_drill"),
    ):
        (evidence_dir / name).write_text(json.dumps(_evidence()[key]), encoding="utf-8")

    # Empty install: no backup, so the SLO report is breached and exits 1 with JSON on stdout.
    code = hardening.main(["slo", "--json", "--now", NOW])
    payload = json.loads(capsys.readouterr().out)
    assert code == 1
    assert payload["kind"] == "slo_report"
    assert payload["overall"] == "breached"

    # Posture prints text and exits 0 on warnings.
    code = hardening.main(["posture", "--now", NOW])
    text = capsys.readouterr().out
    assert code == 0
    assert "security posture" in text and "policy_flags_locked" in text

    # Sign-off without the owner flag is refused before anything is written.
    code = hardening.main(["signoff", "--signer", "x", "--statement", "y"])
    captured = capsys.readouterr()
    assert code == 2
    assert "--i-am-the-owner" in captured.err
    assert hardening.read_signoff(settings) is None

    # With a fresh backup the engineering checklist is ready and exits 0, owner still pending.
    _fresh_backup(settings)
    out_path = tmp_path / "checklist.json"
    code = hardening.main(
        ["checklist", "--json", "--evidence-dir", str(evidence_dir), "--out", str(out_path), "--now", NOW]
    )
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["engineering_ready"] is True
    assert payload["signed"] is False
    assert json.loads(out_path.read_text(encoding="utf-8"))["checklist_digest"] == payload["checklist_digest"]

    # status combines all three reports.
    code = hardening.main(["status", "--json", "--evidence-dir", str(evidence_dir), "--now", NOW])
    status = json.loads(capsys.readouterr().out)
    assert code == 0
    assert status["kind"] == "hardening_status"
    assert status["checklist"]["engineering_ready"] is True

    # The owner's sign-off records the digest and flips signed to True.
    code = hardening.main(
        [
            "signoff",
            "--signer",
            "Mohith",
            "--statement",
            "I have read the checklist.",
            "--i-am-the-owner",
            "--evidence-dir",
            str(evidence_dir),
            "--now",
            NOW,
        ]
    )
    assert code == 0
    capsys.readouterr()
    recorded = hardening.read_signoff(settings)
    assert recorded is not None
    assert recorded["signer"] == "Mohith"
    assert recorded["checklist_digest"] == payload["checklist_digest"]

    code = hardening.main(
        ["checklist", "--json", "--evidence-dir", str(evidence_dir), "--now", NOW]
    )
    signed = json.loads(capsys.readouterr().out)
    assert code == 0
    assert signed["signed"] is True


def test_failure_traceability_maps_all_twenty_mandatory_failures() -> None:
    assert len(hardening.FAILURE_TEST_MAP) == 20
    report = hardening.failure_traceability()
    assert report["total"] == 20
    assert report["resolved"] == 20
    assert report["missing"] == []
    for item in report["items"]:
        assert item["resolved"] is True, item["id"]
        assert item["tests"], item["id"]
        for test in item["tests"]:
            assert test["file_exists"] and test["found"], test["node"]


def test_e2e_traceability_covers_both_mandatory_scenarios() -> None:
    report = hardening.e2e_traceability()
    assert report["resolved"] is True
    assert report["missing"] == []
    by_id = {scenario["id"]: scenario for scenario in report["scenarios"]}
    assert set(by_id) == {"A", "B"}
    assert len(by_id["A"]["stages"]) == 15
    assert len(by_id["B"]["stages"]) == 14
    assert by_id["A"]["stages"][0]["stage"] == "Discover"
    assert by_id["B"]["stages"][0]["stage"] == "Official Source Change"
    for scenario in by_id.values():
        assert scenario["resolved"] is True
        for stage in scenario["stages"]:
            assert stage["found"] is True, stage["node"]


def test_hardening_module_is_offline_read_only_source() -> None:
    source = Path(hardening.__file__).read_text(encoding="utf-8")
    for forbidden in (
        "import requests",
        "import urllib",
        "from urllib",
        "import http.client",
        "import socket",
        "import httpx",
        "import ollama",
        "lexbrief.gateway",
        "INSERT INTO",
        "UPDATE ",
        "DELETE FROM",
        "CREATE TABLE",
        "DROP TABLE",
        "ALTER TABLE",
    ):
        assert forbidden not in source, forbidden


def test_render_text_handles_every_report_kind(env) -> None:
    settings, connection, _ = env
    slo = hardening.evaluate_slos(connection, settings, now=NOW)
    posture = hardening.security_posture(connection, settings)
    checklist = hardening.release_checklist(
        connection, settings, evidence=_evidence(), evidence_dir=settings.backups_root, now=NOW
    )
    status = {"kind": "hardening_status", "slo": slo, "posture": posture, "checklist": checklist}
    assert "[r11] SLOs" in hardening.render_text(slo)
    assert "[r11] security posture" in hardening.render_text(posture)
    assert "[r11] release checklist" in hardening.render_text(checklist)
    combined = hardening.render_text(status)
    assert "PENDING_OWNER" in combined
    assert json.loads(hardening.render_text({"kind": "other", "x": 1})) == {"kind": "other", "x": 1}
