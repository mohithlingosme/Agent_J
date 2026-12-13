"""Persistent job queue on the ``jobs`` table.

The panel used to keep jobs in a dict, which meant a restart turned a running
image generation into nothing at all — no record, no way to tell whether it
finished. This store is the durable version of the same idea, and it is also the
queue the local model gateway drains, so a job submitted before a crash is still
there afterwards.

Statuses are deliberately few and mean different things:

``queued``    accepted, waiting for the single worker
``running``    claimed by a worker (``claimed_by`` records which)
``ok``         finished successfully
``error``      finished and failed; the reason is in ``error``
``deferred``   not attempted because a resource was unavailable (RAM, quota, a
               missing tool). Retry is allowed, so ``run_after`` says when
``abandoned``  a worker died holding it; nothing is running any more
``cancelled``  the owner asked for it to stop
"""

from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from lexbrief.sysinfo import utc_now

JOB_STATUSES = (
    "queued",
    "running",
    "ok",
    "error",
    "deferred",
    "abandoned",
    "cancelled",
)
OPEN_STATUSES = ("queued", "running", "deferred")

DEFAULT_KEEP = 200


def new_job_id(prefix: str = "job") -> str:
    return f"{prefix}_{secrets.token_urlsafe(9)}"


def _after(minutes: float, *, now: str | None = None) -> str:
    moment = _parse(now or utc_now()) or datetime.now(timezone.utc)
    return (moment + timedelta(seconds=max(0.0, float(minutes)))).isoformat(
        timespec="seconds"
    )


def _parse(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment


class JobStore:
    """Read/write access to ``jobs``. One instance per long-lived process."""

    def __init__(self, connection: Any, *, keep: int = DEFAULT_KEEP) -> None:
        self.conn = connection
        self.keep = max(10, int(keep))

    # -- writing ----------------------------------------------------------

    def create(
        self,
        kind: str,
        title: str = "",
        *,
        job_id: str | None = None,
        payload: dict[str, Any] | None = None,
        priority: int = 100,
        run_after: str = "",
        now: str | None = None,
    ) -> dict[str, Any]:
        moment = now or utc_now()
        identifier = job_id or new_job_id()
        self.conn.execute(
            """
            INSERT INTO jobs (
                job_id, kind, title, status, message, payload_json, priority,
                run_after, created_at, updated_at
            ) VALUES (?, ?, ?, 'queued', 'queued', ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                title = excluded.title,
                status = 'queued',
                message = 'requeued',
                payload_json = excluded.payload_json,
                run_after = CASE WHEN excluded.run_after = '' THEN jobs.run_after
                                 ELSE excluded.run_after END,
                updated_at = excluded.updated_at
            """,
            (
                identifier,
                str(kind),
                str(title or kind)[:200],
                json.dumps(payload or {}, ensure_ascii=False),
                int(priority),
                str(run_after or ""),
                moment,
                moment,
            ),
        )
        return self.get(identifier) or {}

    def _set(self, job_id: str, fields: dict[str, Any], *, now: str | None = None) -> None:
        if not fields:
            return
        fields = dict(fields)
        fields.setdefault("updated_at", now or utc_now())
        columns = ", ".join(f"{name} = ?" for name in fields)
        self.conn.execute(
            f"UPDATE jobs SET {columns} WHERE job_id = ?",
            [*fields.values(), str(job_id)],
        )

    def progress(self, job_id: str, message: str, *, now: str | None = None) -> None:
        self._set(job_id, {"message": str(message)[:300]}, now=now)

    def start(self, job_id: str, *, worker: str = "", now: str | None = None) -> None:
        moment = now or utc_now()
        current = self.conn.execute(
            "SELECT message FROM jobs WHERE job_id = ?", (str(job_id),)
        ).fetchone()
        message = str(current[0]) if current is not None else ""
        fields: dict[str, Any] = {
            "status": "running",
            "started_at": moment,
            "claimed_by": str(worker or ""),
            "attempts": self._attempts(job_id) + 1,
        }
        if message in ("", "queued"):
            fields["message"] = "working"
        self._set(job_id, fields, now=moment)

    def finish(
        self,
        job_id: str,
        status: str,
        *,
        result: Any = None,
        error: str = "",
        message: str = "",
        run_after: str = "",
        now: str | None = None,
    ) -> dict[str, Any] | None:
        if status not in JOB_STATUSES:
            raise ValueError(f"unknown job status: {status}")
        moment = now or utc_now()
        fields: dict[str, Any] = {
            "status": status,
            "error": str(error or "")[:2000],
            "finished_at": moment if status not in OPEN_STATUSES else "",
            "claimed_by": "" if status not in ("running",) else "worker",
        }
        # The last progress line is more useful than the word "ok", so the message
        # is only replaced when the caller says something new.
        if message or error:
            fields["message"] = str(message or error)[:300]
        if result is not None:
            fields["result_json"] = json.dumps(result, ensure_ascii=False, default=str)[:60000]
        if run_after:
            fields["run_after"] = run_after
        self._set(job_id, fields, now=moment)
        return self.get(job_id)

    def defer(self, job_id: str, *, reason: str, retry_in_minutes: float = 30.0) -> None:
        """Park a job until a resource is free, instead of failing it."""
        self._set(
            str(job_id),
            {
                "status": "deferred",
                "message": str(reason)[:300],
                "run_after": _after(retry_in_minutes * 60),
                "finished_at": "",
                "claimed_by": "",
            },
        )

    def cancel(self, job_id: str, *, reason: str = "cancelled by the owner") -> None:
        self._set(
            str(job_id),
            {"status": "cancelled", "message": str(reason)[:300], "finished_at": utc_now()},
        )

    def _attempts(self, job_id: str) -> int:
        row = self.conn.execute(
            "SELECT attempts FROM jobs WHERE job_id = ?", (str(job_id),)
        ).fetchone()
        return int(row[0]) if row is not None else 0

    # -- reading ----------------------------------------------------------

    def get(self, job_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM jobs WHERE job_id = ?", (str(job_id),)
        ).fetchone()
        return self._hydrate(dict(row)) if row is not None else None

    def _hydrate(self, job: dict[str, Any]) -> dict[str, Any]:
        for key, target in (("payload_json", "payload"), ("result_json", "result")):
            raw = job.get(key) or ""
            parsed: Any = {}
            if raw:
                try:
                    parsed = json.loads(str(raw))
                except ValueError:
                    parsed = {"raw": str(raw)[:2000]}
            job[target] = parsed
        return job

    def list(
        self,
        *,
        limit: int = 50,
        kind: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if kind:
            clauses.append("kind = ?")
            params.append(kind)
        if status:
            clauses.append("status = ?")
            params.append(status)
        query = "SELECT * FROM jobs"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY created_at DESC, job_id LIMIT ?"
        params.append(max(1, int(limit)))
        return [
            self._hydrate(dict(row))
            for row in self.conn.execute(query, params).fetchall()
        ]

    def due(self, *, kind: str | None = None, now: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        """Queued or deferred jobs whose ``run_after`` has passed."""
        moment = now or utc_now()
        clauses = ["status IN ('queued', 'deferred')", "run_after <= ?"]
        params: list[Any] = [moment]
        if kind:
            clauses.append("kind = ?")
            params.append(kind)
        params.append(max(1, int(limit)))
        rows = self.conn.execute(
            "SELECT * FROM jobs WHERE "
            + " AND ".join(clauses)
            + " ORDER BY priority ASC, created_at ASC LIMIT ?",
            params,
        ).fetchall()
        return [self._hydrate(dict(row)) for row in rows]

    def active(self) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM jobs WHERE status = 'running' ORDER BY started_at LIMIT 1"
        ).fetchone()
        return self._hydrate(dict(row)) if row is not None else None

    def counts(self) -> dict[str, int]:
        return {
            str(row["status"]): int(row["n"])
            for row in self.conn.execute(
                "SELECT status, COUNT(*) AS n FROM jobs GROUP BY status"
            ).fetchall()
        }

    # -- recovery ---------------------------------------------------------

    def abandon_interrupted(
        self,
        *,
        grace_seconds: int = 3 * 3600,
        now: str | None = None,
    ) -> list[str]:
        """Jobs stuck in ``running`` past the grace window.

        Same reasoning as the run rows: if the worker is gone, the row is a lie,
        and leaving it 'running' blocks the single-worker queue forever.
        """
        moment = _parse(now or utc_now()) or datetime.now(timezone.utc)
        cutoff = (moment - timedelta(seconds=max(0, int(grace_seconds)))).isoformat(
            timespec="seconds"
        )
        rows = self.conn.execute(
            "SELECT job_id, started_at FROM jobs WHERE status = 'running'"
        ).fetchall()
        abandoned: list[str] = []
        for row in rows:
            started = _parse(row[1])
            if started is not None and started.isoformat(timespec="seconds") > cutoff:
                continue
            self.conn.execute(
                "UPDATE jobs SET status = 'abandoned', error = ?, finished_at = ?,"
                " claimed_by = '', updated_at = ? WHERE job_id = ?",
                (
                    "worker disappeared before the job finished",
                    moment.isoformat(timespec="seconds"),
                    moment.isoformat(timespec="seconds"),
                    row[0],
                ),
            )
            abandoned.append(str(row[0]))
        return abandoned

    def prune(self, *, keep: int | None = None) -> int:
        """Drop the oldest finished jobs beyond ``keep``."""
        limit = max(10, int(keep or self.keep))
        rows = self.conn.execute(
            """
            SELECT job_id FROM jobs
            WHERE status IN ('ok', 'error', 'abandoned', 'cancelled')
            ORDER BY COALESCE(NULLIF(finished_at, ''), updated_at) DESC
            LIMIT -1 OFFSET ?
            """,
            (limit,),
        ).fetchall()
        for row in rows:
            self.conn.execute("DELETE FROM jobs WHERE job_id = ?", (row[0],))
        return len(rows)


def enqueue(
    store: JobStore,
    kind: str,
    title: str,
    *,
    jobs: Iterable[dict[str, Any]] | None = None,
    **fields: Any,
) -> list[dict[str, Any]]:
    """Convenience for batch submission; returns the created rows."""
    created: list[dict[str, Any]] = []
    for entry in jobs or [{}]:
        payload = {**fields, **{k: v for k, v in entry.items() if k != "title"}}
        created.append(
            store.create(
                kind,
                str(entry.get("title") or title),
                payload=payload,
                priority=int(entry.get("priority", fields.get("priority", 100))),
            )
        )
    return created
