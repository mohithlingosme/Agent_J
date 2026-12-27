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

#: Seconds a claimed job's lease lasts without a heartbeat. A worker that dies stops
#: renewing; another worker (or ``recover_stale_leases``) can then take the job over
#: instead of the row staying ``running`` forever (FR-002, spec §5.7).
DEFAULT_LEASE_SECONDS = 600.0


def new_job_id(prefix: str = "job") -> str:
    return f"{prefix}_{secrets.token_urlsafe(9)}"


def _after(minutes: float, *, now: str | None = None) -> str:
    return _plus(max(0.0, float(minutes)), now=now)


def _plus(seconds: float, *, now: str | None = None) -> str:
    """ISO timestamp ``seconds`` after ``now`` (UTC, second precision)."""
    moment = _parse(now or utc_now()) or datetime.now(timezone.utc)
    return (moment + timedelta(seconds=max(0.0, float(seconds)))).isoformat(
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
        idempotency_key: str = "",
        max_attempts: int = 0,
        timeout_seconds: float = 0.0,
    ) -> dict[str, Any]:
        """Insert a queued job, or return the existing one for the same idempotency key.

        FR-003: an explicit ``idempotency_key`` makes submission deduplicable -- delivering the
        same request twice returns the first row instead of adding a second piece of work. A
        bare re-create by ``job_id`` (no explicit key) keeps the old requeue behaviour used by
        the panel and publishing. Every row gets a non-empty key (``job_id`` by default) so
        the partial unique index covers new work without rejecting legacy rows.
        """
        moment = now or utc_now()
        explicit_key = str(idempotency_key or "").strip()
        if explicit_key:
            existing = self.conn.execute(
                "SELECT * FROM jobs WHERE idempotency_key = ?", (explicit_key,)
            ).fetchone()
            if existing is not None:
                return self._hydrate(dict(existing))
        identifier = job_id or new_job_id()
        key = explicit_key or identifier
        self.conn.execute(
            """
            INSERT INTO jobs (
                job_id, kind, title, status, message, payload_json, priority,
                run_after, created_at, updated_at, idempotency_key, max_attempts,
                timeout_seconds
            ) VALUES (?, ?, ?, 'queued', 'queued', ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                title = excluded.title,
                status = 'queued',
                message = 'requeued',
                payload_json = excluded.payload_json,
                run_after = CASE WHEN excluded.run_after = '' THEN jobs.run_after
                                 ELSE excluded.run_after END,
                idempotency_key = CASE
                    WHEN excluded.idempotency_key <> ''
                         AND jobs.idempotency_key IN ('', jobs.job_id)
                        THEN excluded.idempotency_key
                    ELSE jobs.idempotency_key
                END,
                max_attempts = CASE WHEN excluded.max_attempts > 0
                    THEN excluded.max_attempts ELSE jobs.max_attempts END,
                timeout_seconds = CASE WHEN excluded.timeout_seconds > 0
                    THEN excluded.timeout_seconds ELSE jobs.timeout_seconds END,
                lease_owner = '',
                lease_expires_at = '',
                heartbeat_at = '',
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
                key,
                max(0, int(max_attempts)),
                max(0.0, float(timeout_seconds)),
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

    def start(
        self,
        job_id: str,
        *,
        worker: str = "",
        now: str | None = None,
        lease_seconds: float | None = None,
    ) -> None:
        """Mark a job running on this worker and take (or renew) its lease.

        Calling ``start`` for a row that is already running is not a second attempt: the
        publishing and schedule runners call it after a worker has already claimed the row.
        In that case the existing lease owner is kept so a second worker cannot steal a live
        job through this method -- claiming is what :meth:`claim` is for.
        """
        moment = now or utc_now()
        current = self.conn.execute(
            "SELECT message, status, lease_owner FROM jobs WHERE job_id = ?",
            (str(job_id),),
        ).fetchone()
        message = str(current[0]) if current is not None else ""
        status = str(current[1]) if current is not None else ""
        existing_owner = str(current[2] or "") if current is not None else ""
        lease = DEFAULT_LEASE_SECONDS if lease_seconds is None else max(1.0, float(lease_seconds))
        fields: dict[str, Any] = {
            "status": "running",
            "started_at": moment,
            "claimed_by": str(worker or ""),
            "lease_expires_at": _plus(lease, now=moment),
            "heartbeat_at": moment,
        }
        if status == "running" and existing_owner:
            # Already leased by another claim: do not bump attempts or move the lease.
            fields.pop("lease_expires_at")
            fields.pop("heartbeat_at")
            fields.pop("claimed_by")
            fields.pop("started_at")
        else:
            fields["attempts"] = self._attempts(job_id) + 1
            fields["lease_owner"] = str(worker or "")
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
        if status != "running":
            fields["lease_owner"] = ""
            fields["lease_expires_at"] = ""
            fields["heartbeat_at"] = ""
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
                "lease_owner": "",
                "lease_expires_at": "",
                "heartbeat_at": "",
            },
        )

    def cancel(self, job_id: str, *, reason: str = "cancelled by the owner") -> None:
        self._set(
            str(job_id),
            {
                "status": "cancelled",
                "message": str(reason)[:300],
                "finished_at": utc_now(),
                "lease_owner": "",
                "lease_expires_at": "",
                "heartbeat_at": "",
            },
        )

    # -- leases and idempotent claiming (spec §5.7, FR-002/FR-003) ----------

    def claim(
        self,
        *,
        worker: str,
        kinds: Iterable[str] | None = None,
        kind: str | None = None,
        job_id: str | None = None,
        lease_seconds: float | None = None,
        now: str | None = None,
        limit: int = 10,
    ) -> dict[str, Any] | None:
        """Atomically take one due job for ``worker``; return it or ``None``.

        The candidate is read first, then updated with a conditional ``WHERE status IN
        ('queued','deferred')``. Two workers racing for the same row both pass the read, but
        only one ``UPDATE`` matches; the loser sees ``rowcount == 0`` and moves on. That is
        what keeps repeated scheduler ticks or duplicate deliveries from running one job twice.
        """
        moment = now or utc_now()
        wanted: list[str] = []
        if kind:
            wanted.append(str(kind))
        if kinds:
            wanted.extend(str(item) for item in kinds if item)
        clauses = ["status IN ('queued', 'deferred')", "run_after <= ?"]
        params: list[Any] = [moment]
        if job_id:
            clauses.append("job_id = ?")
            params.append(str(job_id))
        if wanted:
            clauses.append(f"kind IN ({', '.join('?' for _ in wanted)})")
            params.extend(wanted)
        lease = DEFAULT_LEASE_SECONDS if lease_seconds is None else max(1.0, float(lease_seconds))
        expires = _plus(lease, now=moment)
        for _ in range(max(1, int(limit)) * 5):
            row = self.conn.execute(
                "SELECT job_id, message FROM jobs WHERE "
                + " AND ".join(clauses)
                + " ORDER BY priority ASC, created_at ASC, job_id ASC LIMIT 1",
                params,
            ).fetchone()
            if row is None:
                return None
            candidate = str(row[0])
            message = str(row[1] or "")
            cursor = self.conn.execute(
                """
                UPDATE jobs
                   SET status = 'running',
                       message = ?,
                       claimed_by = ?,
                       lease_owner = ?,
                       lease_expires_at = ?,
                       heartbeat_at = ?,
                       started_at = ?,
                       attempts = attempts + 1,
                       finished_at = '',
                       error = '',
                       updated_at = ?
                 WHERE job_id = ?
                   AND status IN ('queued', 'deferred')
                   AND run_after <= ?
                """,
                (
                    message if message not in ("", "queued") else "working",
                    str(worker),
                    str(worker),
                    expires,
                    moment,
                    moment,
                    moment,
                    candidate,
                    moment,
                ),
            )
            if cursor.rowcount == 1:
                return self.get(candidate)
        return None

    def heartbeat(
        self,
        job_id: str,
        *,
        worker: str = "",
        lease_seconds: float | None = None,
        now: str | None = None,
    ) -> bool:
        """Renew a running job's lease; refuse if another worker owns it.

        Returns ``False`` when the row is no longer running under this worker -- the caller
        treats that as "lease lost" and must stop rather than finish work it no longer owns.
        """
        moment = now or utc_now()
        lease = DEFAULT_LEASE_SECONDS if lease_seconds is None else max(1.0, float(lease_seconds))
        clauses = ["job_id = ?", "status = 'running'"]
        params: list[Any] = [
            moment,
            _plus(lease, now=moment),
            moment,
            str(job_id),
        ]
        if worker:
            clauses.append("lease_owner = ?")
            params.append(str(worker))
        cursor = self.conn.execute(
            "UPDATE jobs SET heartbeat_at = ?, lease_expires_at = ?, updated_at = ? WHERE "
            + " AND ".join(clauses),
            params,
        )
        return cursor.rowcount == 1

    def recover_stale_leases(
        self, *, now: str | None = None, lease_seconds: float | None = None
    ) -> list[dict[str, Any]]:
        """Requeue (or retire) running jobs whose lease expired without a heartbeat.

        A job that exhausted its ``max_attempts`` (when one was set) becomes ``abandoned``
        instead of looping forever. Jobs whose attempt budget is unlimited (``max_attempts``
        0, the default) are requeued; the handlers themselves are idempotent, so the retry
        reuses completed outputs rather than repeating side effects.
        """
        moment = now or utc_now()
        recovered: list[dict[str, Any]] = []
        rows = self.conn.execute(
            "SELECT job_id, attempts, max_attempts, lease_owner FROM jobs"
            " WHERE status = 'running' AND lease_expires_at <> '' AND lease_expires_at <= ?"
            " ORDER BY lease_expires_at, job_id",
            (moment,),
        ).fetchall()
        for row in rows:
            identifier = str(row[0])
            attempts = int(row[1] or 0)
            max_attempts = int(row[2] or 0)
            owner = str(row[3] or "")
            if max_attempts > 0 and attempts >= max_attempts:
                self.conn.execute(
                    "UPDATE jobs SET status = 'abandoned', error = ?, message = ?,"
                    " finished_at = ?, claimed_by = '', lease_owner = '',"
                    " lease_expires_at = '', heartbeat_at = '', updated_at = ?"
                    " WHERE job_id = ?",
                    (
                        f"lease expired after {attempts} attempt(s); max_attempts={max_attempts}",
                        "abandoned after lease expiry",
                        moment,
                        moment,
                        identifier,
                    ),
                )
                recovered.append(
                    {
                        "job_id": identifier,
                        "action": "abandoned",
                        "attempts": attempts,
                        "previous_owner": owner,
                    }
                )
                continue
            self.conn.execute(
                "UPDATE jobs SET status = 'queued', message = ?, error = '',"
                " claimed_by = '', lease_owner = '', lease_expires_at = '',"
                " heartbeat_at = '', started_at = '', finished_at = '', updated_at = ?"
                " WHERE job_id = ?",
                (
                    "requeued after lease expiry",
                    moment,
                    identifier,
                ),
            )
            recovered.append(
                {
                    "job_id": identifier,
                    "action": "requeued",
                    "attempts": attempts,
                    "previous_owner": owner,
                }
            )
        return recovered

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
