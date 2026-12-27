"""System health snapshot: queue, provider, source, connector, cost and security state (R2, FR-075).

FR-075 asks that system health include queue, provider, source, connector, cost and security
state. One function, :func:`health_snapshot`, gathers those six areas from what is already on
disk -- it opens no socket, fetches nothing, publishes nothing and returns no secret value.
Read-only queries only; the caller owns the connection.

Every area is collected in its own ``try`` block. A health view that dies because one
optional table is missing is worse than a partial answer: a failed area is reported under
``errors`` with the section named, and the rest of the snapshot still stands.

``alerts`` carries what a reader should act on, each with a level (``warn`` or ``critical``)
and an area:

* a running job whose lease expired and was not recovered (stalled lease);
* work is due on an enabled schedule or in the queue but no worker is alive;
* a schedule whose next run time has passed without running;
* a source whose last stored check is failing or stale;
* AI spend in the warning band or at the automation stop, hosting spend over the INR 500
  line, or a cloud provider selected without its endpoint, model or exchange rate;
* secret references that do not resolve or an off-disk backup that is missing or failed.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone
from typing import Any

from lexbrief import budget, hosting_costs, offsite
from lexbrief.analytics import sources as source_health
from lexbrief.jobs import JOB_STATUSES
from lexbrief.studio import publishing, schedules, secret_backends
from lexbrief.sysinfo import utc_now
from lexbrief.worker import worker_health

__all__ = ["health_snapshot", "main", "render_text"]


def _parse(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def _age_seconds(stamp: Any, now: datetime) -> int | None:
    seen = _parse(stamp)
    if seen is None:
        return None
    return max(0, int((now - seen).total_seconds()))


# -- areas -------------------------------------------------------------------


def _queue(conn: sqlite3.Connection, now: datetime, stamp: str) -> dict[str, Any]:
    counts = {status: 0 for status in JOB_STATUSES}
    for row in conn.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status").fetchall():
        counts[str(row[0])] = int(row[1])
    due = int(
        conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE status IN ('queued', 'deferred')"
            " AND run_after <= ?",
            (stamp,),
        ).fetchone()[0]
    )
    stalled = int(
        conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE status = 'running'"
            " AND lease_expires_at <> '' AND lease_expires_at <= ?",
            (stamp,),
        ).fetchone()[0]
    )
    oldest = conn.execute(
        "SELECT MIN(created_at) FROM jobs WHERE status IN ('queued', 'deferred')"
    ).fetchone()[0]
    open_count = counts.get("queued", 0) + counts.get("running", 0) + counts.get("deferred", 0)
    return {
        "total": sum(counts.values()),
        "open": open_count,
        "due_now": due,
        "stalled_leases": stalled,
        "oldest_open_at": str(oldest or ""),
        "oldest_open_age_seconds": _age_seconds(oldest, now),
        "by_status": counts,
    }


def _workers(conn: sqlite3.Connection, stamp: str) -> dict[str, Any]:
    return worker_health(conn, now=stamp)


def _provider(settings: Any) -> dict[str, Any]:
    cloud_model = str(getattr(settings, "cloud_model", "") or "")
    cloud_base = str(getattr(settings, "cloud_base_url", "") or "")
    return {
        "model_provider": str(getattr(settings, "model_provider", "") or ""),
        "ollama_base_url": str(getattr(settings, "ollama_base_url", "") or ""),
        "cloud_model": cloud_model,
        "cloud_base_url": cloud_base,
        "cloud_configured": bool(cloud_model and cloud_base),
        "fx_inr_per_usd": float(getattr(settings, "fx_inr_per_usd", 0.0) or 0.0),
        "note": "names and flags only; no credential value is read or returned here",
    }


def _schedules(conn: sqlite3.Connection, stamp: str) -> dict[str, Any]:
    rows = schedules.list_schedules(conn, actor="owner", limit=200)
    items: list[dict[str, Any]] = []
    last_success: dict[str, dict[str, Any]] = {}
    due = 0
    for row in rows:
        last = row.get("last_occurrence") or {}
        outcome = str(last.get("outcome") or "")
        next_run = str(row.get("next_run_at") or "")
        is_due = bool(row.get("enabled")) and bool(next_run) and next_run <= stamp
        if is_due:
            due += 1
        item = {
            "schedule_id": str(row.get("schedule_id") or ""),
            "name": str(row.get("name") or ""),
            "task": str(row.get("task") or ""),
            "enabled": bool(row.get("enabled")),
            "status": str(row.get("status") or ""),
            "next_run_at": next_run,
            "due_now": is_due,
            "last_run_at": str(last.get("at") or ""),
            "last_scheduled_for": str(last.get("scheduled_for") or ""),
            "last_outcome": outcome,
            "last_run_id": str(last.get("run_id") or ""),
            "last_caught_up": bool(last.get("caught_up")),
            "last_missed": int(last.get("missed_count") or 0),
            "occurrences": int(row.get("occurrences") or 0),
        }
        items.append(item)
        if outcome not in ("", "error", "skipped"):
            task = item["task"]
            seen = last_success.get(task)
            if seen is None or item["last_run_at"] > seen["last_run_at"]:
                last_success[task] = {
                    "schedule_id": item["schedule_id"],
                    "last_run_at": item["last_run_at"],
                    "last_outcome": outcome,
                    "last_run_id": item["last_run_id"],
                }
    return {
        "total": len(items),
        "enabled": sum(1 for item in items if item["enabled"]),
        "due_now": due,
        "last_success_by_task": last_success,
        "items": items,
        "note": (
            "the last successful occurrence per schedule task; a missed window is caught up on the"
            " next run and recorded in its history, never silently discarded"
        ),
    }


def _sources(conn: sqlite3.Connection) -> dict[str, Any]:
    rows = source_health.latest(conn)
    tally = source_health.tally(rows.values())
    items = [
        {
            "source": name,
            "state": str(item.get("state") or ""),
            "checked_at": str(item.get("checked_at") or ""),
            "http_status": int(item.get("http_status") or 0),
            "items": int(item.get("items") or 0),
            "new_items": int(item.get("new_items") or 0),
            "failures": int(item.get("failures") or 0),
            "detail": str(item.get("detail") or "")[:200],
        }
        for name, item in sorted(rows.items())
    ]
    return {
        "recorded": len(items),
        "tally": tally,
        "items": items,
        "note": "only stored observations appear; a source with no row is unobserved, not healthy",
    }


def _connectors(conn: sqlite3.Connection) -> dict[str, Any]:
    matrix = publishing.capability_matrix(conn, refresh=False)
    platforms: dict[str, Any] = {}
    for name, info in (matrix.get("platforms") or {}).items():
        status = str(info.get("status") or "")
        platforms[str(name)] = {
            "status": status,
            "label": publishing.STATUS_LABELS.get(status, status),
        }
    return {
        "platforms": platforms,
        "counts": matrix.get("counts") or {},
        "connected": list(matrix.get("connected") or []),
        "any_connected": bool(matrix.get("any_connected")),
        "master_paused": bool(matrix.get("master_paused")),
        "note": (
            "capability state only: no adapter is probed, no credential is read and nothing is"
            " published from a health read"
        ),
    }


def _cost(conn: sqlite3.Connection, now: datetime, month: str) -> dict[str, Any]:
    spend = budget.month_spend(conn, month=month)
    decision = budget.decide(conn, estimated_inr=0.0, actor="automation", month=month)
    api = {
        "month": spend["month"],
        "inr": spend["inr"],
        "usd": spend["usd"],
        "calls": spend["calls"],
        "budget_inr": budget.BUDGET_INR,
        "warn_inr": budget.WARN_INR,
        "automation_stop_inr": budget.AUTOMATION_STOP_INR,
        "owner_reserve_inr": budget.OWNER_RESERVE_INR,
        "state": decision.state,
        "remaining_automation_inr": max(0.0, budget.AUTOMATION_STOP_INR - spend["inr"]),
        "remaining_total_inr": max(0.0, budget.BUDGET_INR - spend["inr"]),
        "note": "ledger figures for the current IST month; no call is priced here",
    }
    hosting = hosting_costs.month_report(conn, now=now)
    hosting_view = {
        "month": hosting["month"],
        "budget_inr": hosting["budget_inr"],
        "spent_inr": hosting["spent_inr"],
        "remaining_inr": hosting["remaining_inr"],
        "entries": hosting["entries"],
        "recorded": hosting["recorded"],
        "over_budget": hosting["over_budget"],
        "state": hosting["state"],
        "warning": hosting["warning"],
        "note": hosting["note"],
    }
    return {"api": api, "hosting": hosting_view}


def _security(conn: sqlite3.Connection, settings: Any) -> dict[str, Any]:
    backend = secret_backends.backend_report(conn, settings)
    copies = offsite.offsite_status(settings)
    return {
        "deploy_mode": str(getattr(settings, "deploy_mode", "") or ""),
        "secret_backend": backend.get("backend", ""),
        "cloud_ready": bool(backend.get("cloud_ready")),
        "secret_counts": dict(backend.get("counts") or {}),
        "unresolved_secrets": list(backend.get("unresolved") or []),
        "offsite": {
            "configured": bool(copies.get("configured")),
            "object_storage": bool(copies.get("object_storage")),
            "last_ok": bool(copies.get("last_ok")),
            "last_at": str(copies.get("last_at") or ""),
            "copies": int(copies.get("copies") or 0),
            "note": str(copies.get("note") or ""),
        },
    }


# -- snapshot ----------------------------------------------------------------


def health_snapshot(
    conn: sqlite3.Connection, settings: Any, *, now: Any = None
) -> dict[str, Any]:
    """Queue, provider, source, connector, cost and security state plus derived alerts."""
    moment = _parse(now) or _parse(utc_now()) or datetime.now(timezone.utc)
    stamp = _iso(moment)
    month = budget.month_key(moment)
    alerts: list[dict[str, str]] = []
    errors: list[str] = []
    snapshot: dict[str, Any] = {
        "generated_at": stamp,
        "status": "ok",
        "alerts": alerts,
        "errors": errors,
    }

    def _warn(area: str, message: str) -> None:
        alerts.append({"level": "warn", "area": area, "message": message})

    def _critical(area: str, message: str) -> None:
        alerts.append({"level": "critical", "area": area, "message": message})

    def _collect(area: str, reader: Any) -> Any:
        try:
            return reader()
        except Exception as exc:  # noqa: BLE001 - a health view reports, it never propagates
            errors.append(f"{area}: {type(exc).__name__}: {exc}")
            return None

    queue = _collect("queue", lambda: _queue(conn, moment, stamp))
    snapshot["queue"] = queue
    workers = _collect("workers", lambda: _workers(conn, stamp))
    snapshot["workers"] = workers
    snapshot["provider"] = _collect("provider", lambda: _provider(settings))
    sched = _collect("schedules", lambda: _schedules(conn, stamp))
    snapshot["schedules"] = sched
    source_view = _collect("sources", lambda: _sources(conn))
    snapshot["sources"] = source_view
    connectors = _collect("connectors", lambda: _connectors(conn))
    snapshot["connectors"] = connectors
    cost = _collect("cost", lambda: _cost(conn, moment, month))
    snapshot["cost"] = cost
    security = _collect("security", lambda: _security(conn, settings))
    snapshot["security"] = security

    alive_workers = int((workers or {}).get("alive") or 0)
    if queue is not None:
        if queue["stalled_leases"]:
            _warn(
                "queue",
                f"{queue['stalled_leases']} running job(s) hold an expired lease and await"
                " recovery",
            )
        if queue["by_status"].get("abandoned"):
            _warn(
                "queue",
                f"{queue['by_status']['abandoned']} job(s) were abandoned after exhausting their"
                " attempts",
            )
        if queue["open"] and alive_workers == 0:
            _warn(
                "queue",
                f"{queue['open']} job(s) are open but no worker is alive; start"
                " python -m lexbrief.worker --drain",
            )
        if queue["due_now"] and alive_workers == 0:
            _warn("queue", f"{queue['due_now']} job(s) are due now and no worker is alive")
        age = queue["oldest_open_age_seconds"]
        if age is not None and age > 24 * 3600:
            _warn(
                "queue",
                f"the oldest open job has waited {age // 3600} h since {queue['oldest_open_at']}",
            )
    if workers is not None and workers.get("stale"):
        _warn(
            "workers",
            f"{len(workers['stale'])} worker(s) stopped heartbeating: "
            + ", ".join(workers["stale"][:5]),
        )
    provider = snapshot["provider"]
    if provider is not None and provider["model_provider"] == "cloud":
        if not provider["cloud_configured"]:
            _warn(
                "provider",
                "the cloud model provider is selected but cloud_model/cloud_base_url is not set",
            )
        if provider["fx_inr_per_usd"] <= 0:
            _warn(
                "provider",
                "the cloud model provider is selected but fx_inr_per_usd is not set, so no call"
                " can be priced into the ledger",
            )
    if sched is not None:
        overdue = [item for item in sched["items"] if item["due_now"]]
        if overdue:
            _warn(
                "schedules",
                f"{len(overdue)} enabled schedule(s) are past their next run time: "
                + ", ".join(item["schedule_id"] for item in overdue[:5]),
            )
        for item in sched["items"]:
            if item["enabled"] and item["last_outcome"] == "error":
                _warn(
                    "schedules",
                    f"the last run of schedule {item['schedule_id']} ended in error: "
                    f"{item['last_run_at']}",
                )
    if source_view is not None:
        failing = [item["source"] for item in source_view["items"] if item["state"] == "failing"]
        if failing:
            _warn("sources", f"{len(failing)} source(s) are failing: " + ", ".join(failing[:8]))
        stale_sources = [
            item["source"] for item in source_view["items"] if item["state"] == "stale"
        ]
        if stale_sources:
            _warn(
                "sources",
                f"{len(stale_sources)} source(s) are stale: " + ", ".join(stale_sources[:8]),
            )
    if cost is not None:
        api = cost["api"]
        if api["state"] == budget.REFUSE:
            _critical(
                "cost",
                f"automation AI spend INR {api['inr']:.2f} has reached the stop of INR"
                f" {api['automation_stop_inr']:.0f} for {api['month']}",
            )
        elif api["state"] == budget.WARN:
            _warn(
                "cost",
                f"AI spend INR {api['inr']:.2f} for {api['month']} is in the warning band from"
                f" INR {api['warn_inr']:.0f}",
            )
        if cost["hosting"]["over_budget"]:
            _warn("cost", cost["hosting"]["warning"])
    if security is not None:
        counts = security["secret_counts"]
        if counts.get("unresolved"):
            _warn(
                "security",
                f"{counts['unresolved']} active secret reference(s) do not resolve: "
                + ", ".join(security["unresolved_secrets"][:8]),
            )
        if security["secret_backend"] == "cloud" and not security["cloud_ready"]:
            _warn(
                "security",
                "the cloud secret backend is selected but no cloud secret source is configured;"
                " secrets cannot resolve",
            )
        offsite_view = security["offsite"]
        if not offsite_view["configured"]:
            _warn(
                "backup",
                "off-disk backups are not configured (set LEXBRIEF_OFFSITE_ROOT); every backup is"
                " on the same disk as the live database",
            )
        elif offsite_view["copies"] == 0:
            _warn("backup", "off-disk backups are configured but hold no copy yet")
        elif not offsite_view["last_ok"]:
            _warn("backup", "the last off-disk backup did not succeed")
    if errors:
        _warn("health", f"{len(errors)} health area(s) could not be read: " + "; ".join(errors))

    levels = {item["level"] for item in alerts}
    snapshot["status"] = "critical" if "critical" in levels else ("degraded" if alerts else "ok")
    return snapshot


# -- text and command line ---------------------------------------------------


def render_text(snapshot: dict[str, Any]) -> str:
    """A short human view: status line, alerts, then one line per area."""
    lines = [
        f"health {snapshot.get('status', 'unknown')} at {snapshot.get('generated_at', '')}"
        f" ({len(snapshot.get('alerts') or [])} alert(s))"
    ]
    for alert in snapshot.get("alerts") or []:
        lines.append(f"  [{alert.get('level')}] {alert.get('area')}: {alert.get('message')}")
    queue = snapshot.get("queue") or {}
    if queue:
        lines.append(
            f"  queue: {queue.get('open', 0)} open of {queue.get('total', 0)} total,"
            f" {queue.get('due_now', 0)} due, {queue.get('stalled_leases', 0)} stalled lease(s)"
        )
    workers = snapshot.get("workers") or {}
    if workers:
        lines.append(
            f"  workers: {workers.get('alive', 0)} alive of {workers.get('count', 0)} registered"
        )
    provider = snapshot.get("provider") or {}
    if provider:
        lines.append(
            f"  provider: {provider.get('model_provider', '')}"
            f" cloud_configured={provider.get('cloud_configured', False)}"
        )
    sched = snapshot.get("schedules") or {}
    if sched:
        lines.append(
            f"  schedules: {sched.get('enabled', 0)} enabled of {sched.get('total', 0)},"
            f" {sched.get('due_now', 0)} due now"
        )
    sources_view = snapshot.get("sources") or {}
    if sources_view:
        tally = sources_view.get("tally") or {}
        lines.append(
            f"  sources: {sources_view.get('recorded', 0)} recorded,"
            f" failing={tally.get('failing', 0)} stale={tally.get('stale', 0)}"
        )
    connectors = snapshot.get("connectors") or {}
    if connectors:
        lines.append(
            f"  connectors: {len(connectors.get('connected') or [])} connected,"
            f" master_paused={connectors.get('master_paused', False)}"
        )
    cost = snapshot.get("cost") or {}
    if cost:
        api = cost.get("api") or {}
        host = cost.get("hosting") or {}
        lines.append(
            f"  cost: AI INR {api.get('inr', 0):.2f} of INR {api.get('budget_inr', 0):.0f}"
            f" ({api.get('state', '')}); hosting INR {host.get('spent_inr', 0):.2f} of INR"
            f" {host.get('budget_inr', 0):.0f} ({host.get('state', '')})"
        )
    security = snapshot.get("security") or {}
    if security:
        counts = security.get("secret_counts") or {}
        lines.append(
            f"  security: deploy_mode={security.get('deploy_mode', '')}"
            f" secret_backend={security.get('secret_backend', '')}"
            f" secrets={counts.get('active', 0)} active/{counts.get('unresolved', 0)} unresolved"
            f" offsite_copies={(security.get('offsite') or {}).get('copies', 0)}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m lexbrief.observability",
        description="One health snapshot: queue, workers, provider, sources, connectors, cost, security.",
    )
    parser.add_argument("--json", action="store_true", help="print the full JSON snapshot")
    args = parser.parse_args(argv)

    from lexbrief.config import Settings
    from lexbrief.storage.repo import connect

    settings = Settings.from_env()
    connection = connect(settings.database_file)
    try:
        snapshot = health_snapshot(connection, settings)
    finally:
        connection.close()
    if args.json:
        print(json.dumps(snapshot, ensure_ascii=False, default=str))
    else:
        print(render_text(snapshot))
    return 0 if snapshot.get("status") == "ok" else 1


if __name__ == "__main__":  # pragma: no cover - exercised through main()
    raise SystemExit(main(sys.argv[1:]))
