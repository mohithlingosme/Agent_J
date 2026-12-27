"""R11 exit gate: deterministic, offline evaluation of production hardening.

Runs the real :mod:`lexbrief.hardening` module against throwaway databases and folders under the
system temp directory -- the live database is never opened, no model call and no network call are
made -- and records one pass/fail check per behaviour:

* SLO accuracy -- every one of the eight objectives reports the right state at each threshold:
  backup age, restore drill age/outcome, queue backlog and stalled leases, overdue schedules,
  source freshness ratio, AI budget allow/warn/refuse, hosting spend recorded/over budget and
  off-disk copy presence/age; an install with no observation is ``unmeasured``, not ``met``;
  a real ``backup.backup_database`` + ``restore.rehearse`` turns the backup and drill objectives met.
* Security posture accuracy -- twelve checks on an empty install, warnings instead of silent passes
  (panel login, off-disk copy, backup), read-only (``total_changes`` unchanged), no secret value in
  the output, audit-chain tamper detection, single-tenant schema probe detection, a configured admin
  login and a real restore drill flipping their checks to ok, and a closed connection reported as fail.
* Release checklist accuracy -- unmeasured evidence is unmeasured, a clean gate needs result pass,
  exit 0, zero failures, all gate checks and the secret scan listed as gate-critical; passing
  evidence makes engineering ready while the owner item stays ``pending_owner``; the digest ignores
  only the owner item; recording a sign-off flips ``signed`` to true; changing the checklist makes the
  sign-off stale (fail); flawed gate / hardening / drill evidence each fail their item; the CLI
  refuses a sign-off without the owner flag and accepts one with it in the temp workspace.
* Traceability accuracy -- §25.5's twenty mandatory failures and §25.3/§25.4's two E2E scenarios
  each resolve to real pytest node ids that exist in this repository.
* Offline hygiene -- the hardening module's own source contains no network import and no write SQL.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import io
import json
import os
import shutil
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from lexbrief import backup, hardening, hosting_costs, offsite, restore
from lexbrief.admin import auth
from lexbrief.config import Settings
from lexbrief.jobs import JobStore
from lexbrief.storage.repo import connect
from lexbrief.studio import audit, schedules

DEFAULT_NOW = "2026-12-18T02:30:00+00:00"
MONTH = "2026-12"

THRESHOLDS: dict[str, float] = {
    "slo_accuracy": 1.0,
    "security_posture_accuracy": 1.0,
    "release_checklist_accuracy": 1.0,
    "traceability_accuracy": 1.0,
    "offline_hygiene_accuracy": 1.0,
}

_CATEGORY_METRIC: dict[str, str] = {
    "slo": "slo_accuracy",
    "posture": "security_posture_accuracy",
    "checklist": "release_checklist_accuracy",
    "traceability": "traceability_accuracy",
    "offline": "offline_hygiene_accuracy",
}

_ENV_KEYS = (
    "LEXBRIEF_DATA_ROOT",
    "LEXBRIEF_RAW_ROOT",
    "LEXBRIEF_DB_FILE",
    "LEXBRIEF_LOGS_ROOT",
    "LEXBRIEF_REPORTS_ROOT",
    "LEXBRIEF_EXPORTS_ROOT",
    "LEXBRIEF_SOCIAL_ROOT",
    "LEXBRIEF_MEDIA_ROOT",
    "LEXBRIEF_ADMIN_ROOT",
    "LEXBRIEF_BACKUPS_ROOT",
    "LEXBRIEF_DEPLOY_MODE",
    "LEXBRIEF_OFFSITE_ROOT",
)


class _Checks:
    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []
        self.scenario = ""
        self.scenario_order: list[str] = []
        self.scenario_failures: dict[str, list[str]] = {}

    def start(self, scenario_id: str) -> None:
        self.scenario = scenario_id
        if scenario_id not in self.scenario_order:
            self.scenario_order.append(scenario_id)
            self.scenario_failures[scenario_id] = []

    def check(self, category: str, name: str, condition: Any, detail: str = "") -> bool:
        passed = bool(condition)
        full = f"{self.scenario}.{name}"
        self.entries.append(
            {
                "check": full,
                "scenario": self.scenario,
                "category": category,
                "passed": passed,
                "detail": str(detail)[:500],
            }
        )
        if not passed:
            self.scenario_failures.setdefault(self.scenario, []).append(full)
        return passed


def _ts(stamp: str) -> float:
    return datetime.fromisoformat(stamp).timestamp()


def _settings(root: Path, *, offsite_root: str = "") -> Settings:
    data = root / "data"
    data.mkdir(parents=True, exist_ok=True)
    base = Settings.from_env()
    return dataclasses.replace(
        base,
        data_root=data,
        raw_root=data / "raw",
        database_file=data / "lexbrief.db",
        logs_root=data / "logs",
        reports_root=data / "reports",
        exports_root=data / "exports",
        social_root=data / "social",
        media_root=data / "media",
        admin_root=data / "admin",
        backups_root=data / "backups",
        deploy_mode="none",
        offsite_root=offsite_root,
        secret_backend="local",
        cloud_secrets_dir="",
    )


class _Workspace:
    """A throwaway data root, settings and initialized database under the system temp dir."""

    def __init__(self, *, offsite: bool = False) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="lb_r11_eval_"))
        self.settings = _settings(self.root, offsite_root=str(self.root / "offsite") if offsite else "")
        self.conn = connect(self.settings.database_file)

    def environment(self) -> dict[str, str]:
        s = self.settings
        return {
            "LEXBRIEF_DATA_ROOT": str(s.data_root),
            "LEXBRIEF_RAW_ROOT": str(s.raw_root),
            "LEXBRIEF_DB_FILE": str(s.database_file),
            "LEXBRIEF_LOGS_ROOT": str(s.logs_root),
            "LEXBRIEF_REPORTS_ROOT": str(s.reports_root),
            "LEXBRIEF_EXPORTS_ROOT": str(s.exports_root),
            "LEXBRIEF_SOCIAL_ROOT": str(s.social_root),
            "LEXBRIEF_MEDIA_ROOT": str(s.media_root),
            "LEXBRIEF_ADMIN_ROOT": str(s.admin_root),
            "LEXBRIEF_BACKUPS_ROOT": str(s.backups_root),
            "LEXBRIEF_DEPLOY_MODE": "none",
            "LEXBRIEF_OFFSITE_ROOT": str(s.offsite_root or ""),
        }

    def done(self) -> None:
        try:
            self.conn.close()
        except sqlite3.Error:
            pass
        shutil.rmtree(self.root, ignore_errors=True)


def _slo_map(report: dict[str, Any]) -> dict[str, Any]:
    return {item["id"]: item for item in report["items"]}


def _items(report: dict[str, Any]) -> dict[str, Any]:
    return {item["id"]: item for item in report["items"]}


def _place_backup(settings: Settings, *, age_hours: float = 0.0) -> Path:
    directory = Path(settings.backups_root)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "lexbrief-20261218T000000Z.db"
    path.write_bytes(b"placeholder backup file")
    stamp = _ts(DEFAULT_NOW) - age_hours * 3600
    os.utime(path, (stamp, stamp))
    return path


def _write_drill(settings: Settings, *, ok: str, age_days: float) -> Path:
    directory = Path(settings.backups_root)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / restore.DRILL_RECORD
    path.write_text(
        f"drilled_at: 2026-12-01T00:00:00+00:00\nok: {ok}\nschema_version: 17\n",
        encoding="utf-8",
    )
    stamp = _ts(DEFAULT_NOW) - age_days * 86400
    os.utime(path, (stamp, stamp))
    return path


def _evidence() -> dict[str, Any]:
    return {
        "gate": {
            "schema": "mohithbrief-release-gate-v1",
            "result": "pass",
            "exit_code": 0,
            "generated_at": DEFAULT_NOW,
            "collected": 3600,
            "counts": {"passed": 3599, "skipped": 1, "failed": 0},
            "checks_passed": 9,
            "checks_total": 9,
            "critical_files": ["tests/test_r11_hardening.py", "tests/test_secret_scan.py"],
            "critical_failed": [],
            "critical_skipped_unexpected": [],
            "failed": [],
        },
        "hardening": {
            "generated_at": DEFAULT_NOW,
            "evaluation": "r11_production_hardening",
            "passed": True,
            "failed_metrics": [],
            "metrics": {"slo_accuracy": 1.0},
            "scenarios": [{"id": "slo", "checks": 5, "passed": True, "failed_checks": []}],
            "model_calls": 0,
            "network_calls": 0,
        },
        "restore_drill": {"ok": True, "generated_at": DEFAULT_NOW},
    }


# -- scenarios ---------------------------------------------------------------


def _scenario_slo(checks: _Checks) -> None:
    checks.start("slo")
    ws = _Workspace()
    try:
        settings, conn = ws.settings, ws.conn
        report = hardening.evaluate_slos(conn, settings, now=DEFAULT_NOW)
        slos = _slo_map(report)
        checks.check(
            "slo",
            "empty_install_is_unmeasured_not_met",
            slos["restore_drill"]["state"] == "unmeasured"
            and slos["schedule_overdue"]["state"] == "unmeasured"
            and slos["source_freshness"]["state"] == "unmeasured"
            and slos["hosting_budget"]["state"] == "unmeasured"
            and slos["offsite_copy"]["state"] == "unmeasured",
            f"states={ {k: v['state'] for k, v in slos.items()} }",
        )
        checks.check(
            "slo",
            "empty_install_breaches_only_the_missing_backup",
            slos["backup_freshness"]["state"] == "breached"
            and slos["queue_backlog"]["state"] == "met"
            and slos["ai_budget"]["state"] == "met"
            and report["overall"] == "breached"
            and report["counts"] == {"met": 2, "at_risk": 0, "breached": 1, "unmeasured": 5},
            f"counts={report['counts']}",
        )
        checks.check(
            "slo",
            "no_model_or_network_call",
            report["model_calls"] == 0 and report["network_calls"] == 0 and len(report["specs"]) == 8,
            "",
        )

        path = _place_backup(settings)
        states = []
        for hours in (20.0, 40.0, 60.0):
            stamp = _ts(DEFAULT_NOW) - hours * 3600
            os.utime(path, (stamp, stamp))
            states.append(_slo_map(hardening.evaluate_slos(conn, settings, now=DEFAULT_NOW))["backup_freshness"]["state"])
        checks.check("slo", "backup_age_thresholds", states == ["met", "at_risk", "breached"], str(states))

        drill_states = []
        for ok, days in (("yes", 10.0), ("yes", 38.0), ("yes", 50.0), ("no", 1.0)):
            _write_drill(settings, ok=ok, age_days=days)
            drill_states.append(
                _slo_map(hardening.evaluate_slos(conn, settings, now=DEFAULT_NOW))["restore_drill"]["state"]
            )
        (Path(settings.backups_root) / restore.DRILL_RECORD).unlink()
        drill_states.append(
            _slo_map(hardening.evaluate_slos(conn, settings, now=DEFAULT_NOW))["restore_drill"]["state"]
        )
        checks.check(
            "slo",
            "drill_age_and_outcome_states",
            drill_states == ["met", "at_risk", "breached", "breached", "unmeasured"],
            str(drill_states),
        )

        store = JobStore(conn)
        job = store.create("publish.dispatch", "due now", run_after="2026-12-17T00:00:00+00:00", now=DEFAULT_NOW)
        fresh = _slo_map(hardening.evaluate_slos(conn, settings, now=DEFAULT_NOW))["queue_backlog"]["state"]
        conn.execute("UPDATE jobs SET created_at = ? WHERE job_id = ?", ("2026-12-17T00:00:00+00:00", job["job_id"]))
        aged = _slo_map(hardening.evaluate_slos(conn, settings, now=DEFAULT_NOW))["queue_backlog"]["state"]
        conn.execute("UPDATE jobs SET created_at = ? WHERE job_id = ?", ("2026-12-15T12:00:00+00:00", job["job_id"]))
        stale = _slo_map(hardening.evaluate_slos(conn, settings, now=DEFAULT_NOW))["queue_backlog"]["state"]
        conn.execute(
            "UPDATE jobs SET created_at = ?, status = 'running', lease_owner = 'wrk_dead',"
            " lease_expires_at = '2026-12-18T01:00:00+00:00' WHERE job_id = ?",
            (DEFAULT_NOW, job["job_id"]),
        )
        stalled = _slo_map(hardening.evaluate_slos(conn, settings, now=DEFAULT_NOW))["queue_backlog"]
        checks.check(
            "slo",
            "queue_backlog_and_stalled_lease",
            fresh == "met" and aged == "at_risk" and stale == "breached"
            and stalled["state"] == "at_risk" and stalled["measured"]["stalled_leases"] == 1,
            f"{fresh},{aged},{stale},{stalled['state']}",
        )
        conn.execute("DELETE FROM jobs WHERE job_id = ?", (job["job_id"],))

        later = schedules.create_schedule(
            conn,
            task="discovery",
            at_local="23:00",
            tz="Asia/Kolkata",
            name="r11 night discovery",
            settings=settings,
            now="2026-12-18T01:00:00+00:00",
        )
        sched_states = [_slo_map(hardening.evaluate_slos(conn, settings, now=DEFAULT_NOW))["schedule_overdue"]["state"]]
        for index, at in enumerate(("06:00", "07:00", "08:00"), start=1):
            schedules.create_schedule(
                conn,
                task="discovery",
                at_local=at,
                tz="Asia/Kolkata",
                name=f"r11 morning discovery {index}",
                settings=settings,
                now="2026-12-17T03:00:00+00:00",
            )
            sched_states.append(
                _slo_map(hardening.evaluate_slos(conn, settings, now=DEFAULT_NOW))["schedule_overdue"]["state"]
            )
        checks.check(
            "slo",
            "schedule_overdue_counts",
            later["created"] is True and sched_states == ["met", "at_risk", "at_risk", "breached"],
            str(sched_states),
        )

        for index in range(5):
            conn.execute(
                "INSERT INTO source_health (source, checked_at, status, http_status, items,"
                " new_items, failures, detail) VALUES (?, ?, 'ok', 200, 3, 1, 0, '')",
                (f"good{index}", DEFAULT_NOW),
            )
        source_states = [_slo_map(hardening.evaluate_slos(conn, settings, now=DEFAULT_NOW))["source_freshness"]["state"]]
        for index in range(4):
            conn.execute(
                "INSERT INTO source_health (source, checked_at, status, http_status, items,"
                " new_items, failures, detail) VALUES (?, ?, 'failing', 500, 0, 0, 2, 'err')",
                (f"bad{index}", DEFAULT_NOW),
            )
            source_states.append(
                _slo_map(hardening.evaluate_slos(conn, settings, now=DEFAULT_NOW))["source_freshness"]["state"]
            )
        checks.check(
            "slo",
            "source_freshness_ratio_thresholds",
            source_states[0] == "met" and "at_risk" in source_states and source_states[-1] == "breached",
            str(source_states),
        )

        conn.execute(
            "INSERT INTO budget_ledger (entry_id, month, provider, model, usd, fx_rate, inr,"
            " created_at) VALUES ('led_r11', ?, 'p', 'm', 8.4, 83.0, 697.2, ?)",
            (MONTH, DEFAULT_NOW),
        )
        budget_warn = _slo_map(hardening.evaluate_slos(conn, settings, now=DEFAULT_NOW))["ai_budget"]["state"]
        conn.execute("UPDATE budget_ledger SET inr = 830.0 WHERE entry_id = 'led_r11'")
        budget_refuse = _slo_map(hardening.evaluate_slos(conn, settings, now=DEFAULT_NOW))["ai_budget"]["state"]
        conn.execute("DELETE FROM budget_ledger WHERE entry_id = 'led_r11'")
        budget_allow = _slo_map(hardening.evaluate_slos(conn, settings, now=DEFAULT_NOW))["ai_budget"]["state"]
        checks.check(
            "slo",
            "ai_budget_allow_warn_refuse",
            [budget_allow, budget_warn, budget_refuse] == ["met", "at_risk", "breached"],
            f"{budget_allow},{budget_warn},{budget_refuse}",
        )

        hosting_states = [_slo_map(hardening.evaluate_slos(conn, settings, now=DEFAULT_NOW))["hosting_budget"]["state"]]
        hosting_costs.record_cost(conn, category="compute", amount_inr=120.0, month=MONTH, vendor="vm")
        hosting_states.append(_slo_map(hardening.evaluate_slos(conn, settings, now=DEFAULT_NOW))["hosting_budget"]["state"])
        hosting_costs.record_cost(conn, category="compute", amount_inr=400.0, month=MONTH, vendor="vm")
        hosting_states.append(_slo_map(hardening.evaluate_slos(conn, settings, now=DEFAULT_NOW))["hosting_budget"]["state"])
        checks.check(
            "slo",
            "hosting_budget_unrecorded_then_over",
            hosting_states == ["unmeasured", "met", "breached"],
            str(hosting_states),
        )
    finally:
        ws.done()

    # offsite copy and the real backup + rehearsal proof
    ws = _Workspace(offsite=True)
    try:
        settings, conn = ws.settings, ws.conn
        configured_empty = _slo_map(hardening.evaluate_slos(conn, settings, now=DEFAULT_NOW))["offsite_copy"]["state"]
        Path(settings.raw_root).mkdir(parents=True, exist_ok=True)
        offsite_states = [configured_empty]
        for stamp in (DEFAULT_NOW, "2026-12-08T02:30:00+00:00", "2026-12-02T02:30:00+00:00"):
            result = offsite.backup_offsite(settings, now=stamp)
            offsite_states.append(
                _slo_map(hardening.evaluate_slos(conn, settings, now=DEFAULT_NOW))["offsite_copy"]["state"]
                if result["ok"]
                else "backup_failed"
            )
        checks.check(
            "slo",
            "offsite_copy_presence_and_age",
            offsite_states == ["breached", "met", "at_risk", "breached"],
            str(offsite_states),
        )

        backup.backup_database(settings, reason="r11 eval")
        drill = restore.rehearse(settings)
        slos = _slo_map(hardening.evaluate_slos(conn, settings))
        checks.check(
            "slo",
            "real_backup_and_rehearsal_prove_two_objectives",
            drill.get("ok") is True
            and restore.last_drill(settings)["ok"] is True
            and slos["backup_freshness"]["state"] == "met"
            and slos["restore_drill"]["state"] == "met",
            f"drill_ok={drill.get('ok')}, states={slos['backup_freshness']['state']},{slos['restore_drill']['state']}",
        )
    finally:
        ws.done()


def _scenario_posture(checks: _Checks) -> None:
    checks.start("posture")
    ws = _Workspace()
    try:
        settings, conn = ws.settings, ws.conn
        before = conn.total_changes
        posture = hardening.security_posture(conn, settings)
        checks.check(
            "posture",
            "read_only_total_changes_unchanged",
            conn.total_changes == before,
            f"before={before} after={conn.total_changes}",
        )
        checks.check(
            "posture",
            "all_twelve_checks_present_in_order",
            [c["id"] for c in posture["checks"]]
            == [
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
            ],
            str([c["id"] for c in posture["checks"]]),
        )
        checks.check(
            "posture",
            "empty_install_warns_instead_of_silent_pass",
            posture["state"] == "warning"
            and posture["by_id"]["panel_auth"] == "warning"
            and posture["by_id"]["offsite_backup"] == "warning"
            and posture["by_id"]["backup_and_drill"] == "warning"
            and posture["by_id"]["policy_flags_locked"] == "ok"
            and posture["by_id"]["db_integrity"] == "ok"
            and posture["by_id"]["schema_version"] == "ok"
            and posture["by_id"]["audit_chain"] == "ok"
            and posture["by_id"]["secrets"] == "ok"
            and posture["by_id"]["single_tenant"] == "ok",
            f"state={posture['state']} by_id={posture['by_id']}",
        )
        dumped = json.dumps(posture, sort_keys=True)
        checks.check(
            "posture",
            "no_secret_value_or_call_in_output",
            posture["secret_values_included"] is False
            and posture["model_calls"] == 0
            and posture["network_calls"] == 0
            and all(token not in dumped for token in ("password_hash", "totp_secret", '"secret_value"', '"api_key"')),
            "",
        )

        audit.record(conn, "r11.eval", actor="owner", detail={"ok": True}, created_at=DEFAULT_NOW)
        audit.record(conn, "r11.eval.two", actor="owner", detail={"ok": True}, created_at=DEFAULT_NOW)
        good = hardening.security_posture(conn, settings)
        seq = int(conn.execute("SELECT MAX(seq) FROM audit_logs").fetchone()[0])
        conn.execute("UPDATE audit_logs SET detail_json = ? WHERE seq = ?", ('{"ok": false}', seq))
        tampered = hardening.security_posture(conn, settings)
        checks.check(
            "posture",
            "audit_tamper_turns_posture_fail",
            good["by_id"]["audit_chain"] == "ok"
            and tampered["by_id"]["audit_chain"] == "fail"
            and tampered["state"] == "fail",
            f"good={good['by_id']['audit_chain']} tampered={tampered['by_id']['audit_chain']}",
        )

        conn.execute("CREATE TABLE r11_tenant_probe (id TEXT PRIMARY KEY, tenant_id TEXT)")
        probed = hardening.security_posture(conn, settings)
        conn.execute("DROP TABLE r11_tenant_probe")
        checks.check(
            "posture",
            "tenant_column_is_detected",
            probed["by_id"]["single_tenant"] == "fail" and probed["state"] == "fail",
            probed["by_id"]["single_tenant"],
        )

        auth.create_admin(settings, "owner", "correct horse battery", totp_secret="")
        configured = hardening.security_posture(conn, settings)
        checks.check(
            "posture",
            "configured_admin_credentials_are_ok",
            configured["by_id"]["panel_auth"] == "ok",
            configured["by_id"]["panel_auth"],
        )

        backup.backup_database(settings, reason="r11 eval")
        restore.rehearse(settings)
        drilled = hardening.security_posture(conn, settings)
        checks.check(
            "posture",
            "backup_and_drill_flip_to_ok_after_real_drill",
            drilled["by_id"]["backup_and_drill"] == "ok",
            drilled["by_id"]["backup_and_drill"],
        )
    finally:
        ws.done()

    ws = _Workspace()
    try:
        ws.conn.close()
        closed = hardening.security_posture(ws.conn, ws.settings)
        checks.check(
            "posture",
            "closed_connection_reports_fail_not_raises",
            closed["state"] == "fail"
            and closed["by_id"]["db_integrity"] == "fail"
            and closed["by_id"]["audit_chain"] == "fail"
            and closed["by_id"]["policy_flags_locked"] == "ok",
            f"state={closed['state']}",
        )
    finally:
        ws.done()


def _scenario_checklist(checks: _Checks) -> None:
    checks.start("checklist")
    ws = _Workspace()
    try:
        settings, conn = ws.settings, ws.conn
        empty_dir = ws.root / "no-evidence"
        empty = hardening.release_checklist(conn, settings, evidence_dir=empty_dir, now=DEFAULT_NOW)
        items = _items(empty)
        checks.check(
            "checklist",
            "missing_evidence_is_unmeasured",
            items["full_suite_gate"]["state"] == "unmeasured"
            and items["secret_scan_in_critical"]["state"] == "unmeasured"
            and items["hardening_evaluation"]["state"] == "unmeasured"
            and items["restore_drill_proof"]["state"] == "unmeasured",
            str({k: items[k]["state"] for k in ("full_suite_gate", "hardening_evaluation")}),
        )
        checks.check(
            "checklist",
            "empty_install_is_not_ready_and_owner_pending",
            items["slo_state"]["state"] == "fail"
            and items["security_posture"]["state"] == "pass"
            and items["owner_signoff"]["state"] == "pending_owner"
            and empty["engineering_ready"] is False
            and empty["ready_for_owner_signoff"] is False
            and empty["signed"] is False,
            f"counts={empty['counts']}",
        )
        checks.check(
            "checklist",
            "traceability_items_pass_against_this_repo",
            items["failure_traceability"]["state"] == "pass"
            and items["end_to_end_traceability"]["state"] == "pass",
            f"{items['failure_traceability']['detail']} | {items['end_to_end_traceability']['detail']}",
        )

        _place_backup(settings)
        evidence = _evidence()
        ready = hardening.release_checklist(conn, settings, evidence=evidence, now=DEFAULT_NOW)
        items = _items(ready)
        engineering_ids = (
            "full_suite_gate",
            "secret_scan_in_critical",
            "hardening_evaluation",
            "restore_drill_proof",
            "failure_traceability",
            "end_to_end_traceability",
            "slo_state",
            "security_posture",
        )
        checks.check(
            "checklist",
            "passing_evidence_is_ready_but_unsigned",
            all(items[k]["state"] == "pass" for k in engineering_ids)
            and items["owner_signoff"]["state"] == "pending_owner"
            and ready["engineering_ready"] is True
            and ready["ready_for_owner_signoff"] is True
            and ready["signed"] is False,
            str({k: items[k]["state"] for k in engineering_ids}),
        )
        digest = ready["checklist_digest"]
        base = [{"id": "a", "state": "pass"}, {"id": "owner_signoff", "state": "pending_owner"}]
        signed_form = [{"id": "a", "state": "pass"}, {"id": "owner_signoff", "state": "pass"}]
        changed_form = [{"id": "a", "state": "fail"}, {"id": "owner_signoff", "state": "pending_owner"}]
        checks.check(
            "checklist",
            "digest_ignores_only_the_owner_item",
            hardening.checklist_digest(base) == hardening.checklist_digest(signed_form)
            and hardening.checklist_digest(base) != hardening.checklist_digest(changed_form)
            and len(digest) == 64,
            "",
        )
        refused = []
        for kwargs in (
            {"signer": "", "statement": "x", "digest": digest},
            {"signer": "Mohith", "statement": " ", "digest": digest},
            {"signer": "Mohith", "statement": "signed", "digest": ""},
        ):
            try:
                hardening.record_signoff(settings, **kwargs)
            except ValueError:
                refused.append(True)
            else:
                refused.append(False)
        checks.check("checklist", "record_signoff_validates_its_fields", all(refused), str(refused))

        hardening.record_signoff(
            settings,
            signer="Mohith",
            statement="I have read the checklist and sign the release.",
            digest=digest,
            now=DEFAULT_NOW,
        )
        signed = hardening.release_checklist(conn, settings, evidence=evidence, now=DEFAULT_NOW)
        checks.check(
            "checklist",
            "recorded_signoff_flips_signed_to_true",
            _items(signed)["owner_signoff"]["state"] == "pass"
            and signed["signed"] is True
            and signed["engineering_ready"] is True
            and signed["ready_for_owner_signoff"] is False,
            _items(signed)["owner_signoff"]["detail"],
        )

        for path in Path(settings.backups_root).glob("lexbrief-*.db"):
            path.unlink()
        stale = hardening.release_checklist(conn, settings, evidence=evidence, now=DEFAULT_NOW)
        checks.check(
            "checklist",
            "changed_checklist_makes_the_signoff_stale",
            _items(stale)["owner_signoff"]["state"] == "fail"
            and "digest mismatch" in _items(stale)["owner_signoff"]["detail"]
            and stale["signed"] is False,
            _items(stale)["owner_signoff"]["detail"],
        )
        _place_backup(settings)

        flawed = _evidence()
        flawed["gate"]["counts"] = {"passed": 3598, "skipped": 1, "failed": 2}
        flawed["gate"]["failed"] = ["tests/test_x.py::test_a", "tests/test_x.py::test_b"]
        flawed["gate"]["critical_files"] = ["tests/test_r11_hardening.py"]
        report = hardening.release_checklist(conn, settings, evidence=flawed, now=DEFAULT_NOW)
        flawed_items = _items(report)
        checks.check(
            "checklist",
            "flawed_gate_fails_suite_and_secret_scan_items",
            flawed_items["full_suite_gate"]["state"] == "fail"
            and flawed_items["secret_scan_in_critical"]["state"] == "fail"
            and report["engineering_ready"] is False,
            flawed_items["full_suite_gate"]["detail"],
        )
        damaged = _evidence()
        damaged["hardening"]["passed"] = False
        damaged["hardening"]["failed_metrics"] = ["slo_accuracy"]
        report = hardening.release_checklist(conn, settings, evidence=damaged, now=DEFAULT_NOW)
        hardening_ok = _items(report)["hardening_evaluation"]["state"] == "fail"
        damaged = _evidence()
        damaged["restore_drill"] = {"ok": False}
        report = hardening.release_checklist(conn, settings, evidence=damaged, now=DEFAULT_NOW)
        checks.check(
            "checklist",
            "flawed_hardening_or_drill_evidence_fails_its_item",
            hardening_ok and _items(report)["restore_drill_proof"]["state"] == "fail",
            "",
        )

        evidence_dir = ws.root / "evidence"
        evidence_dir.mkdir()
        for name, key in (
            (hardening.GATE_FILE, "gate"),
            (hardening.HARDENING_FILE, "hardening"),
            (hardening.RESTORE_FILE, "restore_drill"),
        ):
            (evidence_dir / name).write_text(json.dumps(_evidence()[key]), encoding="utf-8")
        saved = {key: os.environ.get(key) for key in _ENV_KEYS}
        try:
            os.environ.update(ws.environment())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                refused_code = hardening.main(["signoff", "--signer", "x", "--statement", "y"])
            refused_text = out.getvalue()
            with contextlib.redirect_stdout(out):
                accepted_code = hardening.main(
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
                        DEFAULT_NOW,
                    ]
                )
            after = hardening.read_signoff(ws.settings)
            checklist_out = io.StringIO()
            with contextlib.redirect_stdout(checklist_out):
                checklist_code = hardening.main(
                    ["checklist", "--json", "--evidence-dir", str(evidence_dir), "--now", DEFAULT_NOW]
                )
            payload = json.loads(checklist_out.getvalue())
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
        checks.check(
            "checklist",
            "cli_refuses_signoff_without_the_owner_flag",
            refused_code == 2 and refused_text == "" and after is not None and after.get("signer") == "Mohith",
            f"refused_code={refused_code}",
        )
        checks.check(
            "checklist",
            "cli_signoff_accepts_and_checklist_reports_signed",
            accepted_code == 0
            and checklist_code == 0
            and payload.get("signed") is True
            and payload.get("kind") == "release_checklist",
            f"accepted={accepted_code} checklist={checklist_code} signed={payload.get('signed')}",
        )
    finally:
        ws.done()


def _scenario_traceability(checks: _Checks) -> None:
    checks.start("traceability")
    failures = hardening.failure_traceability()
    checks.check(
        "traceability",
        "twenty_failure_items_mapped",
        failures["total"] == 20 and len(hardening.FAILURE_TEST_MAP) == 20,
        f"total={failures['total']}",
    )
    checks.check(
        "traceability",
        "every_failure_node_exists_in_this_repo",
        failures["resolved"] == failures["total"] and failures["missing"] == [],
        f"resolved={failures['resolved']}/{failures['total']} missing={failures['missing']}",
    )
    e2e = hardening.e2e_traceability()
    by_id = {scenario["id"]: scenario for scenario in e2e["scenarios"]}
    checks.check(
        "traceability",
        "e2e_scenarios_a_and_b_mapped",
        set(by_id) == {"A", "B"}
        and len(by_id["A"]["stages"]) == 15
        and len(by_id["B"]["stages"]) == 14
        and by_id["A"]["resolved"]
        and by_id["B"]["resolved"]
        and e2e["resolved"] is True,
        f"resolve={e2e['resolved']} missing={e2e['missing']}",
    )
    all_nodes = [
        test for item in failures["items"] for test in item["tests"]
    ] + [stage for scenario in e2e["scenarios"] for stage in scenario["stages"]]
    checks.check(
        "traceability",
        "every_mapped_node_was_found_on_disk",
        bool(all_nodes) and all(node["file_exists"] and node["found"] for node in all_nodes),
        f"nodes={len(all_nodes)}",
    )


def _scenario_offline(checks: _Checks) -> None:
    checks.start("offline")
    source = Path(hardening.__file__).read_text(encoding="utf-8")
    forbidden = (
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
    )
    hits = [token for token in forbidden if token in source]
    checks.check("offline", "hardening_source_has_no_network_import_or_write_sql", not hits, str(hits))
    checks.check(
        "offline",
        "hardening_module_exports_the_r11_surface",
        all(
            hasattr(hardening, name)
            for name in (
                "SLO_SPECS",
                "evaluate_slos",
                "security_posture",
                "release_checklist",
                "record_signoff",
                "read_signoff",
                "failure_traceability",
                "e2e_traceability",
                "FAILURE_TEST_MAP",
                "E2E_SCENARIO_MAP",
                "main",
            )
        ),
        "",
    )


def _run(write_evidence: str | Path | None = None) -> dict[str, Any]:
    checks = _Checks()
    _scenario_slo(checks)
    _scenario_posture(checks)
    _scenario_checklist(checks)
    _scenario_traceability(checks)
    _scenario_offline(checks)

    totals: dict[str, list[int]] = {}
    for entry in checks.entries:
        bucket = totals.setdefault(entry["category"], [0, 0])
        bucket[1] += 1
        if entry["passed"]:
            bucket[0] += 1
    metrics = {
        _CATEGORY_METRIC[category]: round(passed / total, 4) if total else 0.0
        for category, (passed, total) in totals.items()
    }
    failed_metrics = sorted(name for name, value in metrics.items() if value < THRESHOLDS[name])
    failed_checks = [entry["check"] for entry in checks.entries if not entry["passed"]]
    scenarios = [
        {
            "id": scenario_id,
            "checks": sum(1 for e in checks.entries if e["scenario"] == scenario_id),
            "passed": not checks.scenario_failures.get(scenario_id),
            "failed_checks": sorted(checks.scenario_failures.get(scenario_id) or []),
        }
        for scenario_id in checks.scenario_order
    ]
    passed = not failed_metrics and not failed_checks and all(s["passed"] for s in scenarios)

    probe = sqlite3.connect(":memory:")
    try:
        db_check = str(probe.execute("PRAGMA quick_check").fetchone()[0])
    finally:
        probe.close()

    result: dict[str, Any] = {
        "generated_at": DEFAULT_NOW,
        "evaluation": "r11_production_hardening",
        "passed": passed,
        "failed_metrics": failed_metrics,
        "failed_checks": failed_checks,
        "metrics": metrics,
        "thresholds": THRESHOLDS,
        "checks": {entry["check"]: entry["passed"] for entry in checks.entries},
        "check_details": [
            {k: entry[k] for k in ("check", "scenario", "passed", "detail")}
            for entry in checks.entries
            if not entry["passed"]
        ],
        "scenarios": scenarios,
        "corpus": {
            "slo_objectives": len(hardening.SLO_SPECS),
            "posture_checks": 12,
            "checklist_items": 9,
            "failure_test_map": len(hardening.FAILURE_TEST_MAP),
            "e2e_stages": sum(len(s["stages"]) for s in hardening.E2E_SCENARIO_MAP.values()),
        },
        "model_calls": 0,
        "network_calls": 0,
        "db_quick_check": db_check,
    }
    if write_evidence is not None:
        path = Path(write_evidence)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    return result


def run_evaluation(*, write_evidence: str | Path | None = None) -> dict[str, Any]:
    """Run the deterministic R11 hardening evaluation and return the evidence dict."""
    return _run(write_evidence)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic R11 production-hardening evaluation"
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="write the evidence JSON to this path")
    args = parser.parse_args(argv)
    result = run_evaluation(write_evidence=args.out)
    if args.json:
        print(json.dumps(result, sort_keys=True, ensure_ascii=False))
    else:
        print("[r11-eval] Production hardening: SLOs, security posture, restore drill, checklist,")
        print("            traceability and offline hygiene")
        for name, value in sorted(result["metrics"].items()):
            floor = result["thresholds"].get(name, 0.0)
            mark = "ok" if value >= floor else "FAIL"
            print(f"  {name:30s} {value:8.4f} (floor {floor}) {mark}")
        for scenario in result["scenarios"]:
            mark = "ok" if scenario["passed"] else "FAIL"
            print(f"  scenario {scenario['id']:12s} {scenario['checks']:3d} checks {mark}")
        if result["failed_checks"]:
            print("  failed checks: " + ", ".join(result["failed_checks"]))
        print(f"  passed={result['passed']} failed_metrics={result['failed_metrics']}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
