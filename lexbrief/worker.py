"""Worker entry point: claim one due job with a lease, run the unchanged engine, release.

The same command runs on the owner's laptop and on a cloud runner::

    python -m lexbrief.worker --once --json
    python -m lexbrief.worker --drain --limit 20

What it guarantees (spec §5.7, §20.1, R2):

* **One lease per job.** A job is taken with :meth:`lexbrief.jobs.JobStore.claim`, a
  conditional UPDATE guarded by ``status IN ('queued','deferred')``. Two workers racing
  for the same row cannot both win.
* **Crash safety.** Every claimed job carries ``lease_owner``, ``lease_expires_at`` and
  ``heartbeat_at``. A worker that dies stops renewing; the next worker's
  ``recover_stale_leases`` pass requeues it (or abandons it once ``max_attempts`` is
  reached). The handlers are the existing publishing and schedule runners, whose side
  effects are already idempotent (delivery idempotency key, newsroom active-run guard),
  so a resumed job does not publish or create a run twice.
* **Visible workers.** Each process registers in the ``workers`` table and refreshes
  its row, so the health endpoint can show which worker is alive and when it was last
  seen.
* **Heartbeats reach the engine.** The newsroom schedule runner takes a ``before_stage``
  callback; the worker wires it to ``JobStore.heartbeat`` so a long multi-stage run keeps
  its lease while it is actually working.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from lexbrief.jobs import DEFAULT_LEASE_SECONDS, JobStore
from lexbrief.sysinfo import utc_now
from lexbrief.studio import publishing, schedules

__all__ = [
    "DEFAULT_HANDLER_KINDS",
    "DEFAULT_KINDS",
    "WORKER_STALE_SECONDS",
    "JobTimeout",
    "drain_worker",
    "list_workers",
    "new_worker_id",
    "register_worker",
    "run_worker_once",
    "touch_worker",
    "worker_health",
]

DEFAULT_KINDS: tuple[str, ...] = (
    publishing.PUBLISH_JOB_KIND,
    schedules.SCHEDULE_JOB_KIND,
)

#: A workers-table row whose heartbeat is older than this is reported stale by health.
WORKER_STALE_SECONDS = 300.0

DEFAULT_HANDLER_KINDS = DEFAULT_KINDS


class JobTimeout(RuntimeError):
    """A handler ran past the job's declared ``timeout_seconds``."""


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


def new_worker_id(prefix: str = "wrk") -> str:
    """A readable, unique worker identity: host, pid and a short random suffix."""
    host = socket.gethostname().split(".")[0]
    safe = "".join(ch for ch in host if ch.isalnum() or ch in "-_")[:24] or "host"
    return f"{prefix}_{safe}_{os.getpid()}_{secrets.token_hex(3)}"


# -- worker registry (the ``workers`` table) --------------------------------


def _hydrate_worker(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    item = dict(row)
    raw = item.pop("detail_json", "{}") or "{}"
    try:
        item["detail"] = json.loads(str(raw))
    except ValueError:
        item["detail"] = {}
    return item


def register_worker(
    conn: sqlite3.Connection,
    worker_id: str,
    *,
    status: str = "running",
    hostname: str = "",
    pid: int | None = None,
    detail: dict[str, Any] | None = None,
    now: str | None = None,
) -> dict[str, Any] | None:
    """Insert or refresh one worker row. ``started_at`` is kept from the first register."""
    moment = now or utc_now()
    host = hostname or socket.gethostname()
    proc = os.getpid() if pid is None else int(pid)
    conn.execute(
        """
        INSERT INTO workers (
            worker_id, hostname, pid, started_at, heartbeat_at, status,
            detail_json, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(worker_id) DO UPDATE SET
            hostname = excluded.hostname,
            pid = excluded.pid,
            heartbeat_at = excluded.heartbeat_at,
            status = excluded.status,
            detail_json = excluded.detail_json,
            updated_at = excluded.updated_at
        """,
        (
            str(worker_id),
            host,
            proc,
            moment,
            moment,
            str(status),
            json.dumps(detail or {}, ensure_ascii=False, default=str),
            moment,
        ),
    )
    row = conn.execute(
        "SELECT * FROM workers WHERE worker_id = ?", (str(worker_id),)
    ).fetchone()
    return _hydrate_worker(row) if row is not None else None


def touch_worker(
    conn: sqlite3.Connection,
    worker_id: str,
    *,
    status: str = "idle",
    detail: dict[str, Any] | None = None,
    now: str | None = None,
) -> None:
    """Heartbeat an existing worker row; no-op if the row is unknown."""
    moment = now or utc_now()
    fields: dict[str, Any] = {
        "status": str(status),
        "heartbeat_at": moment,
        "updated_at": moment,
    }
    if detail is not None:
        fields["detail_json"] = json.dumps(detail, ensure_ascii=False, default=str)
    columns = ", ".join(f"{name} = ?" for name in fields)
    conn.execute(
        f"UPDATE workers SET {columns} WHERE worker_id = ?",
        [*fields.values(), str(worker_id)],
    )


def list_workers(conn: sqlite3.Connection, *, limit: int = 20) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM workers ORDER BY heartbeat_at DESC, worker_id LIMIT ?",
        (max(1, int(limit)),),
    ).fetchall()
    return [_hydrate_worker(row) for row in rows]


def worker_health(
    conn: sqlite3.Connection,
    *,
    now: str | None = None,
    stale_after_seconds: float = WORKER_STALE_SECONDS,
) -> dict[str, Any]:
    """Alive/stale view of every registered worker for the health endpoint."""
    moment = _parse(now or utc_now()) or datetime.now(timezone.utc)
    workers = list_workers(conn, limit=50)
    alive = 0
    stale: list[str] = []
    for worker in workers:
        seen = _parse(worker.get("heartbeat_at") or worker.get("updated_at"))
        age = (moment - seen).total_seconds() if seen is not None else None
        is_open = str(worker.get("status") or "") in ("running", "idle")
        worker["age_seconds"] = None if age is None else max(0, int(age))
        worker["alive"] = bool(
            is_open and age is not None and age <= float(stale_after_seconds)
        )
        if is_open and not worker["alive"]:
            stale.append(str(worker.get("worker_id") or ""))
        if worker["alive"]:
            alive += 1
    return {
        "workers": workers,
        "count": len(workers),
        "alive": alive,
        "stale": stale,
        "checked_at": _iso(moment),
    }


# -- default handlers --------------------------------------------------------


def _publish_handler(
    conn: sqlite3.Connection,
    job: dict[str, Any],
    *,
    settings: Any,
    adapter: Any,
    worker_id: str,
    heartbeat: Callable[..., bool],
    now: str,
) -> dict[str, Any]:
    heartbeat(stage="publish.dispatch")
    result = publishing.run_dispatch_job(
        conn,
        job,
        settings=settings,
        adapter=adapter,
        actor="system",
        now=now,
    )
    return {
        "outcome": str(result.get("outcome") or ""),
        "why": str(result.get("why") or ""),
        "publication_id": str((job.get("payload") or {}).get("publication_id") or ""),
    }


def _schedule_handler(
    conn: sqlite3.Connection,
    job: dict[str, Any],
    *,
    settings: Any,
    adapter: Any,
    worker_id: str,
    heartbeat: Callable[..., bool],
    now: str,
) -> dict[str, Any]:
    def before_stage(_conn: sqlite3.Connection, _context: dict[str, Any], stage: str) -> None:
        if not heartbeat(stage=str(stage)):
            raise RuntimeError("lease lost while the schedule was running")

    result = schedules.run_schedule_job(
        conn,
        job,
        settings=settings,
        adapter=adapter,
        now=now,
        before_stage=before_stage,
    )
    return {
        "outcome": str(result.get("outcome") or ""),
        "schedule_id": str(result.get("schedule_id") or ""),
        "next_run_at": str(result.get("next_run_at") or ""),
    }


DEFAULT_HANDLERS: dict[str, Callable[..., dict[str, Any]]] = {
    publishing.PUBLISH_JOB_KIND: _publish_handler,
    schedules.SCHEDULE_JOB_KIND: _schedule_handler,
}


# -- running one job ---------------------------------------------------------


def run_worker_once(
    conn: sqlite3.Connection,
    *,
    settings: Any = None,
    adapter: Any = None,
    worker_id: str = "",
    kinds: Iterable[str] | None = None,
    handlers: dict[str, Callable[..., dict[str, Any]]] | None = None,
    lease_seconds: float | None = None,
    now: str | None = None,
    register: bool = True,
    recover: bool = True,
    clock: Callable[[], datetime] | None = None,
) -> dict[str, Any]:
    """Claim at most one due job, run its handler under a lease, and release it.

    Returns a report (never raises for a handler failure -- the failure becomes an
    ``error`` on the job row and in the report). ``claimed`` is ``None`` when there was
    nothing due, which is how a scheduler loop knows to stop draining.
    """
    moment = now or utc_now()
    store = JobStore(conn)
    handlers = dict(DEFAULT_HANDLERS if handlers is None else handlers)
    wanted = [str(kind) for kind in (DEFAULT_KINDS if kinds is None else kinds)]
    wanted = [kind for kind in wanted if kind in handlers]
    worker = str(worker_id or new_worker_id())
    recoveries: list[dict[str, Any]] = []
    if recover:
        recoveries = store.recover_stale_leases(now=moment)
    if register:
        register_worker(conn, worker, status="running", now=moment)
    if not wanted:
        return {
            "worker_id": worker,
            "claimed": None,
            "kind": "",
            "outcome": "idle",
            "recovered": recoveries,
            "note": "no handler is registered for the requested kinds",
        }
    job = store.claim(
        worker=worker,
        kinds=wanted,
        lease_seconds=lease_seconds,
        now=moment,
    )
    if job is None:
        if register:
            touch_worker(conn, worker, status="idle", now=moment)
        return {
            "worker_id": worker,
            "claimed": None,
            "kind": "",
            "outcome": "idle",
            "recovered": recoveries,
        }

    job_id = str(job.get("job_id") or "")
    kind = str(job.get("kind") or "")
    base_now = _parse(moment) or datetime.now(timezone.utc)
    clock = clock or (lambda: datetime.now(timezone.utc))
    timeout = float(job.get("timeout_seconds") or 0.0)
    deadline = None
    if timeout > 0:
        try:
            deadline = base_now.timestamp() + timeout
        except (OverflowError, OSError, ValueError):
            deadline = None
    lease_lost = {"value": False}

    def heartbeat(*, stage: str = "") -> bool:
        del stage
        if deadline is not None and clock().timestamp() > deadline:
            raise JobTimeout(f"job exceeded timeout_seconds={timeout:g}")
        ok = store.heartbeat(
            job_id,
            worker=worker,
            lease_seconds=lease_seconds,
            now=now or utc_now(),
        )
        if not ok:
            lease_lost["value"] = True
        return ok

    outcome = "ok"
    summary: dict[str, Any] = {}
    error_text = ""
    try:
        summary = handlers[kind](
            conn,
            job,
            settings=settings,
            adapter=adapter,
            worker_id=worker,
            heartbeat=heartbeat,
            now=moment,
        ) or {}
        if deadline is not None and clock().timestamp() > deadline:
            raise JobTimeout(f"job exceeded timeout_seconds={timeout:g}")
    except JobTimeout as exc:
        outcome = "error"
        error_text = str(exc)
        current = store.get(job_id) or {}
        if current.get("status") == "running" and current.get("lease_owner") == worker:
            store.finish(job_id, "error", error=error_text, message=error_text, now=now or utc_now())
    except Exception as exc:  # one bad job must not take the worker down
        outcome = "error"
        error_text = f"{type(exc).__name__}: {exc}"
        current = store.get(job_id) or {}
        if current.get("status") == "running" and current.get("lease_owner") == worker:
            store.finish(job_id, "error", error=error_text, message=error_text, now=now or utc_now())
    finally:
        if register:
            touch_worker(
                conn,
                worker,
                status="idle",
                detail={
                    "last_job_id": job_id,
                    "last_kind": kind,
                    "last_outcome": outcome,
                    "last_error": error_text[:300],
                    "lease_lost": lease_lost["value"],
                },
                now=now or utc_now(),
            )
    current = store.get(job_id) or {}
    if outcome != "error":
        if current.get("status") == "running":
            # A handler that returned without finishing its row: close it if we still own it.
            if current.get("lease_owner") == worker and not lease_lost["value"]:
                store.finish(job_id, "ok", result=summary, message="finished", now=now or utc_now())
            else:
                outcome = "lease_lost"
        else:
            outcome = str(current.get("status") or outcome)
    return {
        "worker_id": worker,
        "claimed": job_id,
        "kind": kind,
        "outcome": outcome,
        "handler_outcome": str(summary.get("outcome") or ""),
        "status": str((store.get(job_id) or {}).get("status") or ""),
        "result": summary,
        "error": error_text,
        "recovered": recoveries,
        "attempts": int(current.get("attempts") or 0),
    }


def drain_worker(
    conn: sqlite3.Connection,
    *,
    settings: Any = None,
    adapter: Any = None,
    worker_id: str = "",
    kinds: Iterable[str] | None = None,
    handlers: dict[str, Callable[..., dict[str, Any]]] | None = None,
    lease_seconds: float | None = None,
    now: str | None = None,
    max_jobs: int = 0,
    clock: Callable[[], datetime] | None = None,
) -> dict[str, Any]:
    """Run due jobs until none remain (or ``max_jobs`` is reached)."""
    worker = str(worker_id or new_worker_id())
    processed: list[dict[str, Any]] = []
    recoveries: list[dict[str, Any]] = []
    limit = max(0, int(max_jobs or 0))
    while True:
        report = run_worker_once(
            conn,
            settings=settings,
            adapter=adapter,
            worker_id=worker,
            kinds=kinds,
            handlers=handlers,
            lease_seconds=lease_seconds,
            now=now,
            clock=clock,
        )
        recoveries.extend(report.get("recovered") or [])
        if report.get("claimed") is None:
            break
        processed.append(report)
        if limit and len(processed) >= limit:
            break
    touch_worker(conn, worker, status="stopped", now=now or utc_now()) if processed else None
    return {
        "worker_id": worker,
        "processed": len(processed),
        "results": processed,
        "recovered": recoveries,
    }


# -- command line ------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m lexbrief.worker",
        description=(
            "Claim due LexBrief jobs with a lease and run the existing engine. "
            "The same command works locally and in CI."
        ),
    )
    parser.add_argument(
        "--drain",
        action="store_true",
        help="keep claiming due jobs until none remain (default: run at most one)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="with --drain, stop after this many jobs (0 = no limit)",
    )
    parser.add_argument(
        "--kinds",
        default="",
        help="comma-separated job kinds (default: publish.dispatch,newsroom.schedule)",
    )
    parser.add_argument("--lease-seconds", type=float, default=DEFAULT_LEASE_SECONDS)
    parser.add_argument("--worker-id", default="")
    parser.add_argument("--json", action="store_true", help="print one JSON report")
    args = parser.parse_args(argv)

    from lexbrief.config import Settings
    from lexbrief.storage.repo import connect

    settings = Settings.from_env()
    kinds = tuple(kind.strip() for kind in args.kinds.split(",") if kind.strip()) or DEFAULT_KINDS
    if not Path(settings.database_file).parent.exists():
        Path(settings.database_file).parent.mkdir(parents=True, exist_ok=True)
    connection = connect(settings.database_file)
    try:
        if args.drain:
            report = drain_worker(
                connection,
                settings=settings,
                worker_id=args.worker_id,
                kinds=kinds,
                lease_seconds=args.lease_seconds,
                max_jobs=args.limit,
            )
        else:
            report = run_worker_once(
                connection,
                settings=settings,
                worker_id=args.worker_id,
                kinds=kinds,
                lease_seconds=args.lease_seconds,
            )
    finally:
        connection.close()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, default=str))
    elif args.drain:
        print(
            f"worker {report['worker_id']}: processed {report['processed']} job(s), "
            f"recovered {len(report.get('recovered') or [])} stale lease(s)"
        )
    else:
        claimed = report.get("claimed")
        if claimed is None:
            print(f"worker {report['worker_id']}: nothing due (idle)")
        else:
            print(
                f"worker {report['worker_id']}: {claimed} ({report.get('kind')}) -> "
                f"{report.get('outcome')} [{report.get('status')}]"
            )
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised through main()
    raise SystemExit(main(sys.argv[1:]))
