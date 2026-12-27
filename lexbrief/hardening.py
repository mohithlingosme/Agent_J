"""R11 production hardening: SLOs, security posture, release checklist and traceability.

One read-only, offline module that gathers what a release decision needs, from what is already
on disk and in the database, without a model call, a network call, a schema change or a secret:

* :func:`evaluate_slos` -- eight service objectives measured from stored observations. Every
  objective has four honest states: ``met``, ``at_risk``, ``breached`` and ``unmeasured``.
  Missing is not zero: an install that has never recorded hosting spend, run a restore drill
  or checked a source is ``unmeasured`` for that objective, never ``met``.
  The objectives are deliberately achievable on an 8 GB laptop and a INR 500 hosting
  allocation; nothing here promises 99.99% (spec §20.3).
* :func:`security_posture` -- a checklist of twelve security controls read from the live state:
  policy flags, publish controls, secret references (names and counts only, never values),
  panel credentials, audit chain, single-tenant schema, connector live verification,
  off-disk copy, backup and restore drill, database integrity, schema version and deploy mode.
  A check that raises is reported as ``fail`` -- a check that could not run is not a pass.
* :func:`failure_traceability` and :func:`e2e_traceability` -- the twenty mandatory failure
  tests of spec §25.5 and the two mandatory end-to-end scenarios of §25.3 and §25.4, each
  mapped to real pytest node ids in this repository and verified to exist on disk.
* :func:`release_checklist` -- the release checklist built from measured evidence files
  (release gate, hardening evaluation, restore drill), the live SLO, posture and traceability
  state, plus the owner sign-off. The owner item is ``pending_owner`` until the owner records
  a sign-off; engineering never fabricates it. The engineering items are digested so a
  sign-off cannot silently survive a checklist change.
* :func:`record_signoff` / :func:`read_signoff` -- the sign-off file lives under the admin
  root (``release_signoff.json``), written only by the CLI with an explicit
  ``--i-am-the-owner`` flag. It records the signer, the statement, the time and the digest.

Run with ``python -m lexbrief.hardening {slo,posture,checklist,status,signoff}``. The CLI
opens the database read-only (``mode=ro``) and writes nothing except its ``--out`` file and,
for ``signoff`` only, the sign-off file.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from lexbrief import backup, offsite, policy, restore
from lexbrief.admin import auth
from lexbrief.config import PROJECT_ROOT, Settings
from lexbrief.studio import audit, publishing, secret_backends
from lexbrief.sysinfo import utc_now

try:  # the snapshot gathers queue/sources/schedules/cost/security in one read-only pass
    from lexbrief import observability
except Exception:  # pragma: no cover - import cycle guard; tests assert it is present
    observability = None  # type: ignore[assignment]

__all__ = [
    "DEFAULT_EVIDENCE_DIR",
    "E2E_SCENARIO_MAP",
    "FAILURE_TEST_MAP",
    "SIGNOFF_SCHEMA",
    "SLO_SPECS",
    "checklist_digest",
    "e2e_traceability",
    "evaluate_slos",
    "failure_traceability",
    "load_evidence",
    "main",
    "read_signoff",
    "record_signoff",
    "release_checklist",
    "render_text",
    "security_posture",
    "signoff_path",
]

DEFAULT_EVIDENCE_DIR = PROJECT_ROOT / "docs" / "evidence" / "r11"
GATE_FILE = "release_gate_evidence.json"
HARDENING_FILE = "hardening_eval.json"
RESTORE_FILE = "restore_drill.json"
SIGNOFF_FILE = "release_signoff.json"
SIGNOFF_SCHEMA = "lexbrief-release-signoff-v1"

DAY_SECONDS = 86_400

# -- service objectives (spec §20.3) -----------------------------------------

SLO_SPECS: dict[str, dict[str, Any]] = {
    "backup_freshness": {
        "title": "Newest database backup age",
        "target": "met within 26 h, at_risk within 48 h, breached beyond",
        "source": "backup.last_backup (newest lexbrief-*.db in backups_root)",
    },
    "restore_drill": {
        "title": "Last restore drill age and outcome",
        "target": "a successful drill within 35 days is met; within 42 days at_risk",
        "source": "restore.last_drill (backups_root/last_drill.txt)",
    },
    "queue_backlog": {
        "title": "Oldest open job and stalled leases",
        "target": "no open job or oldest at most 24 h is met; 48 h at_risk; a stalled lease is at_risk",
        "source": "jobs table via observability.health_snapshot",
    },
    "schedule_overdue": {
        "title": "Enabled schedules past their next run time",
        "target": "0 due is met; 1-2 at_risk; 3 or more breached",
        "source": "schedules via observability.health_snapshot",
    },
    "source_freshness": {
        "title": "Share of recorded sources in a healthy state",
        "target": "at least 0.8 fresh is met; 0.6 at_risk",
        "source": "source_health latest rows via observability.health_snapshot",
    },
    "ai_budget": {
        "title": "AI spend against the owner's envelope",
        "target": "allow is met; warn (INR 640) is at_risk; refuse (INR 800 automation stop) is breached",
        "source": "budget ledger via observability.health_snapshot",
    },
    "hosting_budget": {
        "title": "Hosting spend against the INR 500 allocation",
        "target": "recorded and within budget is met; over budget is breached; unrecorded is unmeasured",
        "source": "hosting_costs via observability.health_snapshot",
    },
    "offsite_copy": {
        "title": "Off-disk copy presence and age",
        "target": "a successful copy within 7 days is met; within 14 days at_risk",
        "source": "offsite.offsite_status via observability.health_snapshot",
    },
}

SLO_STATES = ("met", "at_risk", "breached", "unmeasured")


def _parse_moment(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def _age_hours(stamp: Any, now: datetime) -> float | None:
    moment = _parse_moment(stamp)
    if moment is None:
        return None
    return max(0.0, (now - moment).total_seconds() / 3600.0)


def _age_days(stamp: Any, now: datetime) -> float | None:
    hours = _age_hours(stamp, now)
    return None if hours is None else round(hours / 24.0, 3)


def _slo(
    slo_id: str,
    state: str,
    detail: str,
    *,
    measured: dict[str, Any] | None = None,
) -> dict[str, Any]:
    spec = SLO_SPECS[slo_id]
    return {
        "id": slo_id,
        "title": spec["title"],
        "target": spec["target"],
        "source": spec["source"],
        "state": state,
        "detail": detail,
        "measured": measured or {},
    }


def evaluate_slos(
    conn: sqlite3.Connection, settings: Settings, *, now: Any = None
) -> dict[str, Any]:
    """Measure the eight objectives from stored observations. Read-only; missing is not zero."""
    moment = _parse_moment(now) or _parse_moment(utc_now()) or datetime.now(timezone.utc)
    stamp = _iso(moment)
    items: list[dict[str, Any]] = []

    # 1. backup freshness -- the filesystem, not the database
    newest = backup.last_backup(settings)
    if newest is None:
        items.append(
            _slo(
                "backup_freshness",
                "breached",
                "no backup file is present in the backups folder",
                measured={"backups_root": str(settings.backups_root)},
            )
        )
    else:
        age = _age_hours(newest.get("modified_at"), moment)
        if age is None:
            state, detail = "breached", "the newest backup carries no readable timestamp"
        elif age <= 26.0:
            state, detail = "met", f"newest backup {newest.get('name')} is {age:.2f} h old"
        elif age <= 48.0:
            state, detail = "at_risk", f"newest backup {newest.get('name')} is {age:.2f} h old"
        else:
            state, detail = "breached", f"newest backup {newest.get('name')} is {age:.2f} h old"
        items.append(
            _slo(
                "backup_freshness",
                state,
                detail,
                measured={
                    "newest": newest.get("name"),
                    "modified_at": newest.get("modified_at"),
                    "age_hours": None if age is None else round(age, 2),
                    "size": newest.get("size"),
                },
            )
        )

    # 2. restore drill -- proven restore, not a folder of copies
    drill = restore.last_drill(settings)
    if drill is None:
        items.append(
            _slo(
                "restore_drill",
                "unmeasured",
                "no restore drill is on record; a folder of copies is not a proven restore",
                measured={},
            )
        )
    elif drill.get("error"):
        items.append(
            _slo("restore_drill", "breached", f"the drill record is unusable: {drill.get('error')}")
        )
    elif not drill.get("ok"):
        items.append(
            _slo(
                "restore_drill",
                "breached",
                "the last restore drill on record did not succeed",
                measured={"drilled_at": drill.get("drilled_at", "")},
            )
        )
    else:
        days = _age_days(drill.get("modified_at"), moment)
        if days is None:
            days = round(max(0, int(drill.get("age_seconds") or 0)) / DAY_SECONDS, 3)
        if days <= 35.0:
            state = "met"
        elif days <= 42.0:
            state = "at_risk"
        else:
            state = "breached"
        items.append(
            _slo(
                "restore_drill",
                state,
                f"last drill ok, {days:.2f} day(s) ago",
                measured={
                    "drilled_at": drill.get("drilled_at", ""),
                    "modified_at": drill.get("modified_at", ""),
                    "age_days": days,
                    "schema_version": drill.get("schema_version", ""),
                },
            )
        )

    # 3-8. the observability snapshot: one read-only pass, its own try per area
    snapshot: dict[str, Any] = {}
    if observability is not None:
        try:
            snapshot = observability.health_snapshot(conn, settings, now=stamp)
        except Exception as exc:  # noqa: BLE001 - report the failure as unmeasured
            snapshot = {"errors": [f"snapshot: {type(exc).__name__}"]}
    snapshot_errors = list(snapshot.get("errors") or [])

    queue = snapshot.get("queue")
    if not isinstance(queue, dict):
        items.append(
            _slo(
                "queue_backlog",
                "unmeasured",
                "the queue could not be read" + (f" ({'; '.join(snapshot_errors)})" if snapshot_errors else ""),
            )
        )
    else:
        age_s = queue.get("oldest_open_age_seconds")
        stalled = int(queue.get("stalled_leases") or 0)
        if age_s is None:
            state = "at_risk" if stalled else "met"
            detail = "no open jobs" + (f"; {stalled} stalled lease(s)" if stalled else "")
        elif int(age_s) <= DAY_SECONDS:
            state = "at_risk" if stalled else "met"
            detail = f"oldest open job is {int(age_s) / 3600.0:.2f} h old" + (
                f"; {stalled} stalled lease(s)" if stalled else ""
            )
        elif int(age_s) <= 2 * DAY_SECONDS:
            state = "at_risk"
            detail = f"oldest open job is {int(age_s) / 3600.0:.2f} h old"
        else:
            state = "breached"
            detail = f"oldest open job is {int(age_s) / 3600.0:.2f} h old"
        items.append(
            _slo(
                "queue_backlog",
                state,
                detail,
                measured={
                    "open": queue.get("open"),
                    "oldest_open_age_seconds": age_s,
                    "stalled_leases": stalled,
                },
            )
        )

    sched = snapshot.get("schedules")
    if not isinstance(sched, dict):
        items.append(_slo("schedule_overdue", "unmeasured", "schedules could not be read"))
    else:
        total = int(sched.get("total") or 0)
        due = int(sched.get("due_now") or 0)
        if total == 0:
            items.append(
                _slo(
                    "schedule_overdue",
                    "unmeasured",
                    "no schedules are registered; nothing is overdue and nothing is proven timely",
                    measured={"total": 0},
                )
            )
        else:
            state = "met" if due == 0 else ("at_risk" if due <= 2 else "breached")
            detail = f"{due} of {total} schedule(s) are past their next run time"
            items.append(
                _slo(
                    "schedule_overdue",
                    state,
                    detail,
                    measured={
                        "total": total,
                        "enabled": sched.get("enabled"),
                        "due_now": due,
                    },
                )
            )

    sources = snapshot.get("sources")
    if not isinstance(sources, dict):
        items.append(_slo("source_freshness", "unmeasured", "source health could not be read"))
    else:
        recorded = int(sources.get("recorded") or 0)
        tally = dict(sources.get("tally") or {})
        if recorded == 0:
            items.append(
                _slo(
                    "source_freshness",
                    "unmeasured",
                    "no source health is recorded; an unobserved source is not healthy",
                    measured={"recorded": 0},
                )
            )
        else:
            fresh = int(tally.get("ok") or 0) + int(tally.get("empty") or 0) + int(tally.get("partial") or 0)
            ratio = fresh / recorded
            state = "met" if ratio >= 0.8 else ("at_risk" if ratio >= 0.6 else "breached")
            items.append(
                _slo(
                    "source_freshness",
                    state,
                    f"{fresh} of {recorded} recorded source(s) are healthy ({ratio:.2f})",
                    measured={"recorded": recorded, "fresh": fresh, "ratio": round(ratio, 4), "tally": tally},
                )
            )

    cost = snapshot.get("cost")
    if not isinstance(cost, dict):
        items.append(_slo("ai_budget", "unmeasured", "the AI budget could not be read"))
        items.append(_slo("hosting_budget", "unmeasured", "hosting spend could not be read"))
    else:
        api = cost.get("api")
        if not isinstance(api, dict):
            items.append(_slo("ai_budget", "unmeasured", "the AI budget could not be read"))
        else:
            api_state = str(api.get("state") or "")
            if api_state == "allow":
                state = "met"
            elif api_state == "warn":
                state = "at_risk"
            elif api_state == "refuse":
                state = "breached"
            else:
                state = "unmeasured"
            items.append(
                _slo(
                    "ai_budget",
                    state,
                    f"AI spend INR {api.get('inr')} in {api.get('month')} (state {api_state or 'unknown'};"
                    f" warn {api.get('warn_inr')}, stop {api.get('automation_stop_inr')})",
                    measured={
                        "month": api.get("month"),
                        "inr": api.get("inr"),
                        "calls": api.get("calls"),
                        "warn_inr": api.get("warn_inr"),
                        "automation_stop_inr": api.get("automation_stop_inr"),
                        "state": api_state,
                    },
                )
            )
        hosting = cost.get("hosting")
        if not isinstance(hosting, dict):
            items.append(_slo("hosting_budget", "unmeasured", "hosting spend could not be read"))
        elif not hosting.get("recorded"):
            items.append(
                _slo(
                    "hosting_budget",
                    "unmeasured",
                    "no hosting spend is recorded; unrecorded is not free",
                    measured={
                        "month": hosting.get("month"),
                        "recorded": False,
                        "budget_inr": hosting.get("budget_inr"),
                    },
                )
            )
        else:
            over = bool(hosting.get("over_budget"))
            items.append(
                _slo(
                    "hosting_budget",
                    "breached" if over else "met",
                    f"hosting spend INR {hosting.get('spent_inr')} of {hosting.get('budget_inr')} in"
                    f" {hosting.get('month')}" + (" (over budget)" if over else ""),
                    measured={
                        "month": hosting.get("month"),
                        "spent_inr": hosting.get("spent_inr"),
                        "budget_inr": hosting.get("budget_inr"),
                        "entries": hosting.get("entries"),
                        "recorded": True,
                        "over_budget": over,
                    },
                )
            )

    security = snapshot.get("security") if isinstance(snapshot.get("security"), dict) else {}
    copies = security.get("offsite") if isinstance(security.get("offsite"), dict) else {}
    if not isinstance(security.get("offsite"), dict):
        items.append(_slo("offsite_copy", "unmeasured", "the off-disk copy state could not be read"))
    elif not copies.get("configured"):
        items.append(
            _slo(
                "offsite_copy",
                "unmeasured",
                "no off-disk copy target is configured",
                measured={"configured": False},
            )
        )
    elif int(copies.get("copies") or 0) == 0 or not copies.get("last_ok"):
        items.append(
            _slo(
                "offsite_copy",
                "breached",
                "the off-disk target is configured but holds no successful copy",
                measured={
                    "configured": True,
                    "copies": int(copies.get("copies") or 0),
                    "last_ok": bool(copies.get("last_ok")),
                },
            )
        )
    else:
        days = _age_days(copies.get("last_at"), moment)
        if days is None:
            state, detail = "breached", "the last off-disk copy carries no readable timestamp"
        elif days <= 7.0:
            state, detail = "met", f"{copies.get('copies')} off-disk copy(ies); last success {days:.2f} day(s) ago"
        elif days <= 14.0:
            state, detail = "at_risk", f"last off-disk copy is {days:.2f} day(s) old"
        else:
            state, detail = "breached", f"last off-disk copy is {days:.2f} day(s) old"
        items.append(
            _slo(
                "offsite_copy",
                state,
                detail,
                measured={
                    "configured": True,
                    "copies": int(copies.get("copies") or 0),
                    "last_at": copies.get("last_at"),
                    "age_days": days,
                },
            )
        )

    states = [item["state"] for item in items]
    if "breached" in states:
        overall = "breached"
    elif "at_risk" in states:
        overall = "at_risk"
    elif "met" in states:
        overall = "met"
    else:
        overall = "unmeasured"
    return {
        "kind": "slo_report",
        "generated_at": stamp,
        "overall": overall,
        "counts": {state: states.count(state) for state in SLO_STATES},
        "by_state": {state: [i["id"] for i in items if i["state"] == state] for state in SLO_STATES},
        "items": items,
        "specs": {key: {"title": spec["title"], "target": spec["target"]} for key, spec in SLO_SPECS.items()},
        "snapshot_errors": snapshot_errors,
        "model_calls": 0,
        "network_calls": 0,
        "note": (
            "measured from stored observations only; an objective with no observation is"
            " unmeasured, not met; thresholds are achievable on an 8 GB laptop and a INR 500"
            " hosting allocation (no 99.99% promise)"
        ),
    }


# -- security posture (spec §21, FR-075) -------------------------------------


def _posture_check(check_id: str, title: str, reader: Any) -> dict[str, Any]:
    """Run one posture check; a check that raises is a fail, not a silent pass."""
    try:
        state, detail = reader()
    except Exception as exc:  # noqa: BLE001 - a posture view reports, it never propagates
        state, detail = "fail", f"check could not run: {type(exc).__name__}"
    return {"id": check_id, "title": title, "state": state, "detail": detail}


def security_posture(conn: sqlite3.Connection, settings: Settings) -> dict[str, Any]:
    """Twelve security controls read from live state. Names and counts only; never a secret value."""
    checks: list[dict[str, Any]] = []

    def policy_flags() -> tuple[str, str]:
        rep = policy.report()
        flags = dict(rep.get("flags") or {})
        editable = rep.get("flags_editable")
        wrong = sorted(k for k, v in flags.items() if k != "AI_BUDGET_INR" and v is not False)
        if wrong or editable is not False:
            return "fail", "spend flags are not locked: " + (", ".join(wrong) or "flags_editable")
        return (
            "ok",
            f"{len(flags) - 1} spending flags false, flags_editable=False, AI_BUDGET_INR={flags.get('AI_BUDGET_INR')}",
        )

    def publish_controls() -> tuple[str, str]:
        state = publishing.controls_state(conn)
        paused = bool(state.get("paused"))
        blocked = list(state.get("blocked_platforms") or [])
        return (
            "ok",
            ("master pause is on" if paused else "master pause is off; nothing is sent without the owner")
            + (f"; held platforms: {', '.join(blocked)}" if blocked else "; no platform held"),
        )

    def secrets() -> tuple[str, str]:
        rep = secret_backends.backend_report(conn, settings)
        counts = dict(rep.get("counts") or {})
        unresolved = list(rep.get("unresolved") or [])
        line = (
            f"{rep.get('backend')} backend; {counts.get('total', 0)} registered,"
            f" {counts.get('active', 0)} active, {counts.get('unresolved', 0)} unresolved"
        )
        if unresolved:
            return "warning", line + " (unresolved: " + ", ".join(str(n) for n in unresolved) + ")"
        if rep.get("backend") == "cloud" and not rep.get("cloud_ready"):
            return "warning", line + "; cloud backend selected but not ready"
        return "ok", line

    def panel_auth() -> tuple[str, str]:
        problem = auth.credential_problem(settings)
        if problem:
            return "fail", f"the admin credential file is unusable: {problem}"
        payload = auth.load_credentials(settings)
        if not payload:
            return "warning", "no admin credentials are configured; the panel has no login yet"
        admin_id = str(payload.get("admin_id") or "")
        totp = "on" if auth.totp_enabled(settings) else "off"
        return "ok", f"admin {admin_id} configured; TOTP {totp}"

    def audit_chain() -> tuple[str, str]:
        result = audit.verify_chain(conn)
        if result.get("ok"):
            return "ok", f"audit chain verified over {result.get('checked', 0)} entry(ies)"
        return (
            "fail",
            f"audit chain broken at seq {result.get('broken_at_seq')}: {result.get('reason')}",
        )

    def single_tenant() -> tuple[str, str]:
        tables = [
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                " ORDER BY name"
            ).fetchall()
        ]
        scoped: list[str] = []
        for table in tables:
            quoted = '"' + table.replace('"', '""') + '"'
            for col in conn.execute(f"PRAGMA table_info({quoted})").fetchall():
                if "tenant" in str(col[1]).lower():
                    scoped.append(f"{table}.{col[1]}")
        if scoped:
            return "fail", "tenant-scoped columns present: " + ", ".join(scoped)
        return (
            "ok",
            f"{len(tables)} table(s), none tenant-scoped; single-tenant by design, so another"
            " tenant's records are unreachable; multi-tenant requires an ADR and owner gate",
        )

    def connectors_live_verified() -> tuple[str, str]:
        count = int(
            conn.execute(
                "SELECT COUNT(*) FROM channel_connectors WHERE live_verified = 1"
            ).fetchone()[0]
        )
        if count <= 0:
            return "warning", "no channel connector is live-verified; publishing stays manual/ready-package"
        return "ok", f"{count} channel connector(s) live-verified by the owner"

    def offsite_backup() -> tuple[str, str]:
        state = offsite.offsite_status(settings)
        if not state.get("configured"):
            return "warning", "no off-disk copy target is configured"
        if int(state.get("copies") or 0) == 0 or not state.get("last_ok"):
            return "fail", "the off-disk target is configured but has no successful copy"
        return "ok", f"{state.get('copies')} off-disk copy(ies); last ok {state.get('last_at')}"

    def backup_and_drill() -> tuple[str, str]:
        newest = backup.last_backup(settings)
        drill = restore.last_drill(settings)
        if newest is None:
            return "warning", "no backup is on record"
        if drill is None:
            return "warning", f"newest backup {newest.get('name')} present; no restore drill on record"
        if drill.get("error"):
            return "fail", f"the drill record is unusable: {drill.get('error')}"
        if not drill.get("ok"):
            return "fail", "the last restore drill on record failed"
        when = drill.get("drilled_at") or drill.get("modified_at") or ""
        return "ok", f"newest backup {newest.get('name')}; last drill ok ({when})"

    def db_integrity() -> tuple[str, str]:
        rows = conn.execute("PRAGMA quick_check").fetchall()
        answer = ", ".join(str(row[0]) for row in rows)
        if len(rows) == 1 and answer.strip().lower() == "ok":
            return "ok", "PRAGMA quick_check: ok"
        return "fail", f"PRAGMA quick_check: {answer[:200]}"

    def schema_version() -> tuple[str, str]:
        row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        if row is None:
            return "fail", "meta.schema_version is missing"
        return "ok", f"schema_version {row[0]}"

    def deploy_mode() -> tuple[str, str]:
        return "ok", f"deploy_mode {str(getattr(settings, 'deploy_mode', '') or '(empty)')}"

    checks.append(_posture_check("policy_flags_locked", "Spending flags are locked false", policy_flags))
    checks.append(_posture_check("publish_controls", "Publish controls state is readable", publish_controls))
    checks.append(_posture_check("secrets", "Secret references resolve (names only)", secrets))
    checks.append(_posture_check("panel_auth", "Panel credentials are usable", panel_auth))
    checks.append(_posture_check("audit_chain", "Audit hash chain verifies", audit_chain))
    checks.append(_posture_check("single_tenant", "No tenant-scoped columns exist", single_tenant))
    checks.append(
        _posture_check("connectors_live_verified", "Channel connectors verified live", connectors_live_verified)
    )
    checks.append(_posture_check("offsite_backup", "Off-disk copy is configured and successful", offsite_backup))
    checks.append(_posture_check("backup_and_drill", "Backup exists and last drill succeeded", backup_and_drill))
    checks.append(_posture_check("db_integrity", "Database integrity check passes", db_integrity))
    checks.append(_posture_check("schema_version", "Schema version is recorded", schema_version))
    checks.append(_posture_check("deploy_mode", "Deploy mode is reported", deploy_mode))

    states = [check["state"] for check in checks]
    overall = "fail" if "fail" in states else ("warning" if "warning" in states else "ok")
    return {
        "kind": "security_posture",
        "checked_at": _iso(_parse_moment(utc_now()) or datetime.now(timezone.utc)),
        "state": overall,
        "counts": {state: states.count(state) for state in ("ok", "warning", "fail")},
        "checks": checks,
        "by_id": {check["id"]: check["state"] for check in checks},
        "secret_values_included": False,
        "model_calls": 0,
        "network_calls": 0,
        "note": "read-only: opens no socket, writes nothing, returns no secret value",
    }


# -- traceability (spec §25.3, §25.4, §25.5) ---------------------------------

FAILURE_TEST_MAP: dict[str, dict[str, Any]] = {
    "provider_api_outage": {
        "label": "provider API outage",
        "tests": ["tests/test_r1_cloud_model.py::test_other_http_errors_are_typed"],
    },
    "rate_limit_429_retry_after": {
        "label": "429 with retry-after",
        "tests": ["tests/test_r1_cloud_model.py::test_429_honours_retry_after_and_stops_at_the_retry_cap"],
    },
    "malformed_structured_output": {
        "label": "malformed structured output",
        "tests": ["tests/test_r1_cloud_model.py::test_malformed_json_is_retried_with_the_repair_instruction"],
    },
    "incorrect_or_missing_citation": {
        "label": "incorrect or missing citation",
        "tests": [
            "tests/test_evidence_identifiers.py::test_a_fabricated_case_citation_is_a_blocker",
            "tests/test_evidence_ledger.py::test_no_citation_means_unverified_not_something_flattering",
        ],
    },
    "source_pdf_ocr_failure": {
        "label": "source PDF OCR failure",
        "tests": ["tests/test_r3_ingest.py::test_binary_pdf_is_manual_required_and_stores_no_document"],
    },
    "two_similar_distinct_legal_documents": {
        "label": "two similar but distinct legal documents",
        "tests": [
            "tests/test_processing_events.py::test_cluster_groups_similar_articles_and_creates_separate_events",
            "tests/test_r4_legal.py::test_reprocessing_the_same_judgment_is_idempotent",
        ],
    },
    "partial_commencement_notification": {
        "label": "partial commencement notification",
        "tests": ["tests/test_r4_legal.py::test_extract_dates_keeps_assent_gazette_and_commencement_separate"],
    },
    "duplicate_source_feed": {
        "label": "duplicate source feed",
        "tests": [
            "tests/test_r3_ingest.py::test_identical_bytes_without_304_are_also_unchanged",
            "tests/test_r3_ingest.py::test_conditional_headers_are_sent_and_304_is_unchanged_without_a_new_version",
        ],
    },
    "stale_job_lease": {
        "label": "stale job lease",
        "tests": ["tests/test_r2_worker_and_leases.py::test_lease_expires_and_another_worker_resumes"],
    },
    "laptop_and_desktop_shutdown": {
        "label": "laptop and desktop shutdown",
        "tests": ["tests/test_desktop.py::test_owned_shutdown_drains_jobs_before_return"],
    },
    "cloud_worker_restart": {
        "label": "cloud worker restart",
        "tests": [
            "tests/test_r2_worker_and_leases.py::test_killed_worker_lease_expires_and_restart_does_not_duplicate_side_effects"
        ],
    },
    "revoked_social_token": {
        "label": "revoked social token",
        "tests": [
            "tests/test_r8_connectors.py::test_revocation_marks_the_connector_disabled_until_it_reconnects"
        ],
    },
    "response_timeout_after_accept": {
        "label": "provider accepts request but response times out",
        "tests": [
            "tests/test_r1_cloud_model.py::test_a_timeout_after_sending_records_unavailable_and_no_ledger_row"
        ],
    },
    "budget_640_and_800": {
        "label": "budget reaches INR 640 and INR 800",
        "tests": ["tests/test_budget.py::test_automation_is_warned_at_640_and_stopped_at_800"],
    },
    "channel_or_global_pause": {
        "label": "channel/global pause",
        "tests": [
            "tests/test_r6_incidents.py::test_fr073_global_pause_per_channel_pause_and_incident_escalation",
            "tests/test_distribute_store.py::test_the_master_pause_reaches_every_channel",
        ],
    },
    "content_rejected_after_scheduling": {
        "label": "content rejected after scheduling",
        "tests": [
            "tests/test_studio_publishing.py::test_approval_invalidation_blocks_dispatch_schedule_and_mark_posted",
            "tests/test_studio_publishing.py::test_cancel_requires_reason_and_stops_dispatch",
        ],
    },
    "takedown_or_correction_after_publication": {
        "label": "takedown/correction after publication",
        "tests": [
            "tests/test_content_lifecycle.py::test_a_correction_never_republishes_without_the_owner_again",
            "tests/test_r6_incidents.py::test_pause_affected_pauses_only_the_affected_channel_and_locks_only_its_item",
        ],
    },
    "access_to_another_tenants_records": {
        "label": "attempted access to another tenant's records",
        "tests": ["tests/test_r11_hardening.py::test_single_tenant_schema_has_no_tenant_scoped_columns"],
    },
    "malicious_prompt_in_source_document": {
        "label": "malicious prompt instructions inside source document",
        "tests": [
            "tests/test_studio_editorial.py::test_wrap_untrusted_cannot_be_closed_by_the_source_text",
            "tests/test_studio_editorial.py::test_generator_materials_strip_injected_sentences_and_keep_clean_text",
        ],
    },
    "backup_restore_to_clean_environment": {
        "label": "backup restore to clean environment",
        "tests": [
            "tests/test_r2_offsite.py::test_backup_copies_db_and_raw_off_disk_and_restores_into_clean_temp_root"
        ],
    },
}

E2E_SCENARIO_MAP: dict[str, dict[str, Any]] = {
    "A": {
        "title": "normal editorial topic (spec §25.3)",
        "stages": [
            ("Discover", "tests/test_r3_ingest.py::test_new_document_stores_write_once_raw_version_passages_and_audit"),
            ("Source Registry", "tests/test_r3_source_registry.py::test_catalog_sync_is_additive_and_reports_measured_shape"),
            ("Deduplicate/Cluster", "tests/test_processing_events.py::test_cluster_groups_similar_articles_and_creates_separate_events"),
            ("Dossier", "tests/test_r5_experts.py::test_dossier_from_retrieval_on_empty_database_reports_a_gap"),
            ("Specialist Analysis", "tests/test_r5_experts.py::test_run_expert_analysis_is_parallel_deterministic_and_idempotent"),
            ("EIC Brief", "tests/test_r5_eic.py::test_synthesize_brief_builds_structured_brief_and_parent_content_item"),
            ("Article and Channel Adaptations", "tests/test_r5_eic.py::test_generate_adaptations_produces_valid_channel_drafts_sharing_one_parent"),
            ("QC", "tests/test_r6_qc.py::test_high_risk_flag_routes_to_queue_and_needs_an_approved_review_to_publish"),
            ("Rights/Risk Gate", "tests/test_r6_qc.py::test_rejection_needs_a_note_and_keeps_the_draft_refused"),
            ("Owner Approval", "tests/test_studio_editorial.py::test_walk_to_awaiting_and_approved_needs_a_frozen_approval"),
            ("Schedule", "tests/test_studio_publishing.py::test_schedule_converts_timezone_and_advances_campaign"),
            ("Publish", "tests/test_studio_publishing.py::test_dispatch_accept_publishes_with_platform_id"),
            ("Verify", "tests/test_studio_publishing.py::test_verify_against_mock_lookup_marks_manual_record_verified"),
            ("Analytics", "tests/test_r9_analytics.py::test_visibility_keeps_five_kinds_separate_and_has_no_combined_score"),
            ("Recommendation", "tests/test_r9_analytics.py::test_weekly_review_is_traceable_and_recommendations_are_withheld_when_small"),
        ],
    },
    "B": {
        "title": "new legal development (spec §25.4)",
        "stages": [
            ("Official Source Change", "tests/test_r3_ingest.py::test_new_document_stores_write_once_raw_version_passages_and_audit"),
            ("Preserve Original", "tests/test_r3_ingest.py::test_changed_content_supersedes_the_previous_version_keeping_its_passages"),
            ("Detect New Judgment/Act/Amendment", "tests/test_r4_legal.py::test_process_judgment_extracts_fields_and_persists_court_metadata"),
            ("Extract Dates/Metadata", "tests/test_r4_legal.py::test_extract_dates_keeps_assent_gazette_and_commencement_separate"),
            ("Determine Lifecycle", "tests/test_r4_legal.py::test_bill_progresses_through_two_houses_and_refuses_a_duplicate"),
            ("Link Act/Sections/Precedent", "tests/test_r4_legal.py::test_record_treatment_rejects_unknown_treatment"),
            ("Verify Citations", "tests/test_r3_retrieval.py::test_validate_claims_requires_real_passages_and_verbatim_quotes"),
            ("Legal Impact Brief", "tests/test_r4_legal_brief.py::test_brief_has_all_fourteen_labelled_fields_and_validates"),
            ("Watchlist Alert", "tests/test_r4_watchlists.py::test_alerts_start_new_then_update_and_dedupe_is_stable"),
            ("Editorial Candidate", "tests/test_r4_legal_brief.py::test_brief_review_moves_status_and_never_auto_approves"),
            ("Human Review", "tests/test_studio_editorial.py::test_walk_to_awaiting_and_approved_needs_a_frozen_approval"),
            ("Approved Channel Adaptation", "tests/test_r5_eic.py::test_generate_adaptations_produces_valid_channel_drafts_sharing_one_parent"),
            ("Publication Verification", "tests/test_studio_publishing.py::test_verify_against_mock_lookup_marks_manual_record_verified"),
            ("Update Follow-up Monitoring", "tests/test_r4_watchlists.py::test_acknowledge_and_close_alert_with_audit"),
        ],
    },
}


def _repo_root(repo_root: Path | str | None = None) -> Path:
    return Path(repo_root) if repo_root else PROJECT_ROOT


def _resolve_node(root: Path, node: str) -> dict[str, Any]:
    file_part, _, test_part = str(node).partition("::")
    path = root / file_part
    found = False
    if path.is_file() and test_part:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        found = bool(re.search(rf"def\s+{re.escape(test_part)}\s*\(", text))
    return {"node": node, "file_exists": path.is_file(), "found": found}


def failure_traceability(repo_root: Path | str | None = None) -> dict[str, Any]:
    """Check every §25.5 mandatory failure test names a real pytest node id in this repo."""
    root = _repo_root(repo_root)
    items: list[dict[str, Any]] = []
    missing: list[str] = []
    for item_id, spec in FAILURE_TEST_MAP.items():
        results = [_resolve_node(root, node) for node in spec["tests"]]
        resolved = bool(results) and all(r["found"] for r in results)
        if not resolved:
            missing.append(item_id)
        items.append(
            {"id": item_id, "label": spec["label"], "tests": results, "resolved": resolved}
        )
    return {
        "kind": "failure_traceability",
        "spec": "LXB-ENG-SPEC-001 §25.5",
        "total": len(items),
        "resolved": len(items) - len(missing),
        "missing": missing,
        "items": items,
    }


def e2e_traceability(repo_root: Path | str | None = None) -> dict[str, Any]:
    """Check every stage of scenarios A and B names a real pytest node id in this repo."""
    root = _repo_root(repo_root)
    scenarios: list[dict[str, Any]] = []
    missing: list[str] = []
    for scenario_id, spec in E2E_SCENARIO_MAP.items():
        stages: list[dict[str, Any]] = []
        for stage_name, node in spec["stages"]:
            result = _resolve_node(root, node)
            if not result["found"]:
                missing.append(f"{scenario_id}:{stage_name}")
            stages.append({"stage": stage_name, **result})
        scenarios.append(
            {
                "id": scenario_id,
                "title": spec["title"],
                "stages": stages,
                "resolved": all(s["found"] for s in stages),
            }
        )
    return {
        "kind": "end_to_end_traceability",
        "spec": "LXB-ENG-SPEC-001 §25.3, §25.4",
        "scenarios": scenarios,
        "missing": missing,
        "resolved": not missing,
    }


# -- evidence and release checklist (spec §25.6, §26) ------------------------


def load_evidence(
    evidence_dir: Path | str | None = None, *, explicit: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Read the three measured evidence files (or use values supplied by a caller/test)."""
    directory = Path(evidence_dir) if evidence_dir else DEFAULT_EVIDENCE_DIR
    loaded: dict[str, Any] = {
        "directory": str(directory),
        "gate": None,
        "hardening": None,
        "restore_drill": None,
        "files": {},
        "errors": [],
    }
    for key, name in (
        ("gate", GATE_FILE),
        ("hardening", HARDENING_FILE),
        ("restore_drill", RESTORE_FILE),
    ):
        if explicit and explicit.get(key) is not None:
            loaded[key] = explicit[key]
            loaded["files"][key] = "(supplied)"
            continue
        path = directory / name
        loaded["files"][key] = str(path)
        if not path.is_file():
            continue
        try:
            loaded[key] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            loaded["errors"].append(f"{name}: {type(exc).__name__}")
    return loaded


def signoff_path(settings: Settings) -> Path:
    return Path(settings.admin_root) / SIGNOFF_FILE


def read_signoff(settings: Settings) -> dict[str, Any] | None:
    """The recorded owner sign-off, or ``None`` when the owner has not signed."""
    path = signoff_path(settings)
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"problem": f"unreadable sign-off file ({type(exc).__name__})", "path": str(path)}
    if not isinstance(payload, dict):
        return {"problem": "sign-off file does not hold a JSON object", "path": str(path)}
    payload = dict(payload)
    payload["path"] = str(path)
    return payload


def record_signoff(
    settings: Settings, *, signer: str, statement: str, digest: str, now: Any = None
) -> dict[str, Any]:
    """Record the owner's sign-off for one checklist digest. Owner action; never run by engineering."""
    signer_text = str(signer or "").strip()
    statement_text = str(statement or "").strip()
    digest_text = str(digest or "").strip()
    if not signer_text:
        raise ValueError("signer is required")
    if not statement_text:
        raise ValueError("statement is required")
    if not digest_text:
        raise ValueError("checklist digest is required")
    moment = _parse_moment(now) or _parse_moment(utc_now()) or datetime.now(timezone.utc)
    payload = {
        "schema": SIGNOFF_SCHEMA,
        "signer": signer_text,
        "statement": statement_text,
        "signed_at": _iso(moment),
        "checklist_digest": digest_text,
    }
    path = signoff_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    return dict(payload)


def checklist_digest(items: list[dict[str, Any]]) -> str:
    """A digest over the engineering items' ids and states; the owner item is excluded."""
    canonical = [
        {"id": str(item["id"]), "state": str(item["state"])}
        for item in items
        if str(item.get("id")) != "owner_signoff"
    ]
    blob = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _item(item_id: str, title: str, state: str, detail: str, **extra: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {"id": item_id, "title": title, "state": state, "detail": detail}
    entry.update(extra)
    return entry


def release_checklist(
    conn: sqlite3.Connection,
    settings: Settings,
    *,
    evidence: dict[str, Any] | None = None,
    evidence_dir: Path | str | None = None,
    repo_root: Path | str | None = None,
    now: Any = None,
) -> dict[str, Any]:
    """Build the release checklist from measured evidence and live state. Writes nothing."""
    moment = _parse_moment(now) or _parse_moment(utc_now()) or datetime.now(timezone.utc)
    loaded = load_evidence(evidence_dir, explicit=evidence)
    gate = loaded.get("gate") if isinstance(loaded.get("gate"), dict) else None
    hardening = loaded.get("hardening") if isinstance(loaded.get("hardening"), dict) else None
    drill_ev = loaded.get("restore_drill") if isinstance(loaded.get("restore_drill"), dict) else None
    items: list[dict[str, Any]] = []

    # 1. the full release gate
    if gate is None:
        items.append(
            _item(
                "full_suite_gate",
                "Full release gate passed",
                "unmeasured",
                f"no release-gate evidence at {loaded['files'].get('gate')}",
            )
        )
        secret_scan = _item(
            "secret_scan_in_critical",
            "Secret scan is a gate-critical test",
            "unmeasured",
            "no release-gate evidence",
        )
    else:
        counts = gate.get("counts") if isinstance(gate.get("counts"), dict) else {}
        failed_list = gate.get("failed") or []
        failed_n = int(counts.get("failed") or 0) or len(failed_list)
        collected = int(gate.get("collected") or 0)
        cp = int(gate.get("checks_passed") or 0)
        ct = int(gate.get("checks_total") or 0)
        ok = (
            str(gate.get("result") or "") == "pass"
            and gate.get("exit_code") == 0
            and failed_n == 0
            and collected > 0
            and ct > 0
            and cp == ct
        )
        if ok:
            items.append(
                _item(
                    "full_suite_gate",
                    "Full release gate passed",
                    "pass",
                    f"{collected} collected, {counts.get('passed', 0)} passed,"
                    f" {counts.get('skipped', 0)} skipped, 0 failed; {cp}/{ct} gate checks;"
                    f" exit 0; generated {gate.get('generated_at', '')}",
                )
            )
        else:
            items.append(
                _item(
                    "full_suite_gate",
                    "Full release gate passed",
                    "fail",
                    f"release gate did not pass cleanly: result={gate.get('result')!r},"
                    f" exit_code={gate.get('exit_code')!r}, failed={failed_n},"
                    f" collected={collected}, checks={cp}/{ct}",
                )
            )
        critical_files = [str(f).replace("\\", "/") for f in (gate.get("critical_files") or [])]
        critical_failed = list(gate.get("critical_failed") or [])
        critical_unexpected = list(gate.get("critical_skipped_unexpected") or [])
        listed = any(f.endswith("tests/test_secret_scan.py") for f in critical_files)
        if listed and not critical_failed and not critical_unexpected:
            secret_scan = _item(
                "secret_scan_in_critical",
                "Secret scan is a gate-critical test",
                "pass",
                "tests/test_secret_scan.py is gate-critical; no critical failure or unexpected skip",
            )
        else:
            secret_scan = _item(
                "secret_scan_in_critical",
                "Secret scan is a gate-critical test",
                "fail",
                f"listed={listed}, critical_failed={len(critical_failed)},"
                f" critical_skipped_unexpected={len(critical_unexpected)}",
            )
    items.append(secret_scan)

    # 2. the hardening evaluation
    if hardening is None:
        items.append(
            _item(
                "hardening_evaluation",
                "R11 hardening evaluation passed",
                "unmeasured",
                f"no hardening evaluation evidence at {loaded['files'].get('hardening')}",
            )
        )
    else:
        passed = hardening.get("passed") is True
        failed_metrics = list(hardening.get("failed_metrics") or [])
        model_calls = int(hardening.get("model_calls") or 0)
        network_calls = int(hardening.get("network_calls") or 0)
        ok = passed and not failed_metrics and model_calls == 0 and network_calls == 0
        items.append(
            _item(
                "hardening_evaluation",
                "R11 hardening evaluation passed",
                "pass" if ok else "fail",
                f"passed={hardening.get('passed')}, failed_metrics={failed_metrics},"
                f" metrics={len(hardening.get('metrics') or {})},"
                f" scenarios={len(hardening.get('scenarios') or [])},"
                f" model_calls={model_calls}, network_calls={network_calls}",
            )
        )

    # 3. restore drill proof
    if drill_ev is not None and "ok" in drill_ev:
        ok = bool(drill_ev.get("ok"))
        items.append(
            _item(
                "restore_drill_proof",
                "Restore drill proof is on record",
                "pass" if ok else "fail",
                "restore drill evidence ok"
                + (f" (generated {drill_ev.get('generated_at', '')})" if ok else ": the drill did not succeed"),
            )
        )
    elif drill_ev is not None and isinstance(drill_ev.get("report"), dict) and "ok" in drill_ev["report"]:
        ok = bool(drill_ev["report"].get("ok"))
        items.append(
            _item(
                "restore_drill_proof",
                "Restore drill proof is on record",
                "pass" if ok else "fail",
                "restore drill report ok" if ok else "restore drill report did not succeed",
            )
        )
    else:
        last = restore.last_drill(settings)
        if last is None:
            items.append(
                _item(
                    "restore_drill_proof",
                    "Restore drill proof is on record",
                    "unmeasured",
                    "no restore drill evidence and no drill on record",
                )
            )
        elif last.get("error") or not last.get("ok"):
            items.append(
                _item(
                    "restore_drill_proof",
                    "Restore drill proof is on record",
                    "fail",
                    f"last drill on record failed ({last.get('drilled_at', last.get('error', ''))})",
                )
            )
        else:
            items.append(
                _item(
                    "restore_drill_proof",
                    "Restore drill proof is on record",
                    "pass",
                    f"last drill on record ok ({last.get('drilled_at') or last.get('modified_at')})",
                )
            )

    # 4. failure-test traceability (§25.5)
    failure_map = failure_traceability(repo_root)
    if failure_map["total"] == len(FAILURE_TEST_MAP) and failure_map["resolved"] == failure_map["total"]:
        items.append(
            _item(
                "failure_traceability",
                "All 20 mandatory failure tests are mapped and exist",
                "pass",
                f"{failure_map['resolved']}/{failure_map['total']} spec §25.5 items resolve to real test nodes",
            )
        )
    else:
        items.append(
            _item(
                "failure_traceability",
                "All 20 mandatory failure tests are mapped and exist",
                "fail",
                f"{failure_map['resolved']}/{failure_map['total']} resolved; missing: "
                + ", ".join(failure_map["missing"]),
            )
        )

    # 5. end-to-end traceability (§25.3, §25.4)
    e2e_map = e2e_traceability(repo_root)
    e2e_ok = bool(e2e_map["resolved"]) and {s["id"] for s in e2e_map["scenarios"]} == {"A", "B"}
    stage_total = sum(len(s["stages"]) for s in e2e_map["scenarios"])
    items.append(
        _item(
            "end_to_end_traceability",
            "E2E scenarios A and B are mapped to real test nodes",
            "pass" if e2e_ok else "fail",
            (f"{stage_total} stage(s) across scenarios A and B resolve to real test nodes" if e2e_ok else "missing: " + ", ".join(e2e_map["missing"])),
        )
    )

    # 6. the live SLO state
    slos = evaluate_slos(conn, settings, now=moment)
    slo_overall = slos["overall"]
    if slo_overall == "breached":
        slo_state = "fail"
    elif slo_overall == "unmeasured":
        slo_state = "unmeasured"
    else:
        slo_state = "pass"
    items.append(
        _item(
            "slo_state",
            "No SLO is breached",
            slo_state,
            f"overall {slo_overall}: " + ", ".join(f"{k}={v}" for k, v in slos["counts"].items()),
        )
    )

    # 7. the live security posture
    posture = security_posture(conn, settings)
    posture_state = "fail" if posture["state"] == "fail" else "pass"
    items.append(
        _item(
            "security_posture",
            "No security posture check fails",
            posture_state,
            f"posture {posture['state']}: " + ", ".join(f"{k}={v}" for k, v in posture["counts"].items()),
        )
    )

    digest = checklist_digest(items)

    # 8. the owner's sign-off (never fabricated)
    signoff = read_signoff(settings)
    if signoff is None:
        owner_item = _item(
            "owner_signoff",
            "Owner has signed the release checklist",
            "pending_owner",
            "not signed; the owner records it with `python -m lexbrief.hardening signoff"
            " --signer <name> --statement <text> --i-am-the-owner` after reading the checklist",
        )
    elif signoff.get("problem"):
        owner_item = _item(
            "owner_signoff",
            "Owner has signed the release checklist",
            "fail",
            f"sign-off file unusable: {signoff['problem']}",
        )
    elif (
        str(signoff.get("checklist_digest") or "") == digest
        and str(signoff.get("signer") or "").strip()
        and str(signoff.get("statement") or "").strip()
        and str(signoff.get("signed_at") or "").strip()
    ):
        owner_item = _item(
            "owner_signoff",
            "Owner has signed the release checklist",
            "pass",
            f"signed by {signoff.get('signer')} at {signoff.get('signed_at')}",
            signer=signoff.get("signer"),
            signed_at=signoff.get("signed_at"),
        )
    elif str(signoff.get("checklist_digest") or "") != digest:
        owner_item = _item(
            "owner_signoff",
            "Owner has signed the release checklist",
            "fail",
            "the checklist changed after the sign-off was recorded (digest mismatch);"
            " the owner must sign again",
        )
    else:
        owner_item = _item(
            "owner_signoff",
            "Owner has signed the release checklist",
            "fail",
            "the sign-off file is incomplete (signer, statement, signed_at and checklist_digest are required)",
        )
    items.append(owner_item)

    states = [item["state"] for item in items]
    engineering = [item for item in items if item["id"] != "owner_signoff"]
    engineering_ready = all(item["state"] == "pass" for item in engineering)
    signed = owner_item["state"] == "pass"
    ready_for_owner_signoff = engineering_ready and owner_item["state"] == "pending_owner"
    return {
        "kind": "release_checklist",
        "generated_at": _iso(moment),
        "items": items,
        "counts": {state: states.count(state) for state in ("pass", "fail", "pending_owner", "unmeasured")},
        "engineering_ready": engineering_ready,
        "ready_for_owner_signoff": ready_for_owner_signoff,
        "signed": signed,
        "checklist_digest": digest,
        "evidence": {
            "directory": loaded["directory"],
            "files": loaded["files"],
            "errors": loaded["errors"],
        },
        "model_calls": 0,
        "network_calls": 0,
        "note": (
            "engineering items are measured; the owner sign-off is never fabricated by"
            " engineering and is pending until the owner records it"
        ),
    }


# -- rendering and CLI -------------------------------------------------------


def render_text(payload: dict[str, Any]) -> str:
    kind = str(payload.get("kind") or "")
    lines: list[str] = []
    if kind == "slo_report":
        lines.append(f"[r11] SLOs: overall={payload.get('overall')} " + " ".join(
            f"{k}={v}" for k, v in (payload.get("counts") or {}).items()
        ))
        for item in payload.get("items") or []:
            lines.append(f"  {item['id']:20s} {item['state']:10s} {item['detail']}")
        return "\n".join(lines)
    if kind == "security_posture":
        lines.append(f"[r11] security posture: state={payload.get('state')} " + " ".join(
            f"{k}={v}" for k, v in (payload.get("counts") or {}).items()
        ))
        for check in payload.get("checks") or []:
            lines.append(f"  {check['state']:7s} {check['id']:26s} {check['detail']}")
        return "\n".join(lines)
    if kind == "release_checklist":
        lines.append(
            f"[r11] release checklist: engineering_ready={payload.get('engineering_ready')}"
            f" ready_for_owner_signoff={payload.get('ready_for_owner_signoff')}"
            f" signed={payload.get('signed')} digest={str(payload.get('checklist_digest') or '')[:16]}"
        )
        for item in payload.get("items") or []:
            lines.append(f"  [{item['state'].upper():13s}] {item['id']:26s} {item['detail']}")
        return "\n".join(lines)
    if kind == "hardening_status":
        lines.append(render_text(payload.get("slo") or {}))
        lines.append(render_text(payload.get("posture") or {}))
        lines.append(render_text(payload.get("checklist") or {}))
        return "\n".join(lines)
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False)


def _open_readonly(settings: Settings) -> sqlite3.Connection:
    """Open the database read-only; a read-only report must never create or change a row.

    Row access mirrors the application connection (``row_factory = sqlite3.Row``) so readers
    such as ``publishing.controls_state`` that use mapping access behave the same on this handle.
    """
    target = Path(settings.database_file)
    connection = sqlite3.connect(target.resolve().as_uri() + "?mode=ro", uri=True, timeout=15.0)
    connection.row_factory = sqlite3.Row
    return connection


def _emit(payload: dict[str, Any], *, as_json: bool, out: str | None) -> None:
    if out:
        path = Path(out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    if as_json:
        print(json.dumps(payload, sort_keys=True, ensure_ascii=False))
    else:
        print(render_text(payload))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m lexbrief.hardening",
        description="R11 production hardening: SLOs, security posture, release checklist (read-only)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def _common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--json", action="store_true", help="print JSON instead of text")
        p.add_argument("--out", help="also write the JSON payload to this path")
        p.add_argument("--evidence-dir", default="", help="directory holding the measured evidence files")
        p.add_argument("--now", default="", help="ISO time to evaluate ages against (default: now)")

    p_slo = sub.add_parser("slo", help="evaluate the eight service objectives")
    _common(p_slo)
    p_posture = sub.add_parser("posture", help="run the twelve security posture checks")
    _common(p_posture)
    p_checklist = sub.add_parser("checklist", help="build the release checklist")
    _common(p_checklist)
    p_status = sub.add_parser("status", help="SLOs + posture + checklist in one report")
    _common(p_status)
    p_signoff = sub.add_parser("signoff", help="record the owner's release sign-off (owner only)")
    _common(p_signoff)
    p_signoff.add_argument("--signer", required=True)
    p_signoff.add_argument("--statement", required=True)
    p_signoff.add_argument("--i-am-the-owner", action="store_true")

    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # argparse exits 2 on bad usage
        return int(exc.code) if isinstance(exc.code, int) else 2

    if args.command == "signoff" and not args.i_am_the_owner:
        print(
            "refused: recording a release sign-off is an owner action; pass --i-am-the-owner"
            " only when you are the owner signing the checklist",
            file=sys.stderr,
        )
        return 2

    settings = Settings.from_env()
    try:
        connection = _open_readonly(settings)
    except sqlite3.Error as exc:
        print(f"[r11] cannot open the database read-only: {exc}", file=sys.stderr)
        return 1
    try:
        if args.command == "slo":
            payload = evaluate_slos(connection, settings, now=args.now or None)
            _emit(payload, as_json=args.json, out=args.out)
            return 1 if payload["overall"] == "breached" else 0
        if args.command == "posture":
            payload = security_posture(connection, settings)
            _emit(payload, as_json=args.json, out=args.out)
            return 1 if payload["state"] == "fail" else 0
        if args.command == "checklist":
            payload = release_checklist(
                connection,
                settings,
                evidence_dir=args.evidence_dir or None,
                now=args.now or None,
            )
            _emit(payload, as_json=args.json, out=args.out)
            return 0 if payload["engineering_ready"] else 1
        if args.command == "status":
            slo = evaluate_slos(connection, settings, now=args.now or None)
            posture = security_posture(connection, settings)
            checklist = release_checklist(
                connection,
                settings,
                evidence_dir=args.evidence_dir or None,
                now=args.now or None,
            )
            payload = {
                "kind": "hardening_status",
                "generated_at": checklist["generated_at"],
                "slo": slo,
                "posture": posture,
                "checklist": checklist,
                "model_calls": 0,
                "network_calls": 0,
            }
            _emit(payload, as_json=args.json, out=args.out)
            clean = (
                slo["overall"] != "breached"
                and posture["state"] != "fail"
                and checklist["engineering_ready"]
            )
            return 0 if clean else 1
        # signoff (owner-only; reaches here only with --i-am-the-owner)
        checklist = release_checklist(
            connection, settings, evidence_dir=args.evidence_dir or None, now=args.now or None
        )
        if not checklist["engineering_ready"]:
            failing = [i["id"] for i in checklist["items"] if i["id"] != "owner_signoff" and i["state"] != "pass"]
            print(
                "[r11] refused: the engineering checklist is not ready to sign; open items: "
                + ", ".join(failing),
                file=sys.stderr,
            )
            return 1
        try:
            recorded = record_signoff(
                settings,
                signer=args.signer,
                statement=args.statement,
                digest=checklist["checklist_digest"],
                now=args.now or None,
            )
        except ValueError as exc:
            print(f"[r11] refused: {exc}", file=sys.stderr)
            return 2
        payload = {
            "kind": "release_signoff",
            "signoff": recorded,
            "path": str(signoff_path(settings)),
            "checklist_digest": checklist["checklist_digest"],
        }
        _emit(payload, as_json=args.json, out=args.out)
        return 0
    except sqlite3.Error as exc:
        print(f"[r11] database error: {exc}", file=sys.stderr)
        return 1
    finally:
        try:
            connection.close()
        except sqlite3.Error:
            pass


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
