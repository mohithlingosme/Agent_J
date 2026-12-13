"""One model-backed job at a time for the admin panel, with durable history.

The panel is single-user, so a small in-memory runner is still what actually
executes work: pressing Generate twice returns "busy" rather than queueing a
second DeepSeek call. What changed is that every state transition is mirrored to
the ``jobs`` table, because an in-memory dict disappears when the panel restarts
and a long image generation then leaves no trace of whether it finished.

With a :class:`~lexbrief.jobs.JobStore` attached, ``get()`` can also return a job
from a previous process, and startup abandons rows whose worker is gone.
"""

from __future__ import annotations

import secrets
import threading
import time
import traceback
from dataclasses import dataclass, field
from typing import Any, Callable

from lexbrief.jobs import JobStore


class JobBusy(RuntimeError):
    """Another model-backed job is still running."""


@dataclass
class Job:
    id: str
    kind: str
    title: str
    status: str = "queued"
    message: str = "queued"
    created: float = field(default_factory=time.time)
    started: float | None = None
    finished: float | None = None
    result: Any = None
    error: str = ""
    restored: bool = False

    def progress(self, message: str) -> None:
        self.message = str(message)[:300]

    @property
    def running(self) -> bool:
        return self.status in ("queued", "running")

    @property
    def seconds(self) -> float:
        end = self.finished or time.time()
        return round(end - (self.started or self.created), 1)


def _from_row(row: dict[str, Any]) -> Job:
    """Rebuild a displayable job out of a persisted row from any process."""
    return Job(
        id=str(row.get("job_id") or ""),
        kind=str(row.get("kind") or ""),
        title=str(row.get("title") or row.get("kind") or ""),
        status=str(row.get("status") or "queued"),
        message=str(row.get("message") or ""),
        created=_epoch(row.get("created_at")),
        started=_epoch(row.get("started_at")),
        finished=_epoch(row.get("finished_at")),
        result=row.get("result") or {},
        error=str(row.get("error") or ""),
        restored=True,
    )


def _epoch(value: Any) -> float | None:
    from datetime import datetime

    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


class JobManager:
    """Submit, track and report jobs; optionally mirrored to SQLite."""

    def __init__(self, store: JobStore | None = None) -> None:
        self._jobs: dict[str, Job] = {}
        self._active: Job | None = None
        self._lock = threading.Lock()
        self.store = store
        if store is not None:
            # A row still marked running belongs to a process that is gone: the
            # panel only just started. Clearing them keeps the queue usable.
            try:
                store.abandon_interrupted()
            except Exception:
                pass

    def submit(self, kind: str, title: str, fn: Callable[[Job], Any]) -> Job:
        with self._lock:
            if self._active is not None and self._active.running:
                raise JobBusy(
                    f"'{self._active.title}' is still running; one model job at a time"
                )
            job = Job(id=secrets.token_urlsafe(9), kind=kind, title=title)
            self._jobs[job.id] = job
            self._active = job
            self._prune()
        self._mirror("create", kind, title, job_id=job.id)
        thread = threading.Thread(
            target=self._run, args=(job, fn), name=f"lexbrief-job-{job.id}", daemon=True
        )
        thread.start()
        return job

    def _mirror(self, method: str, *args: Any, **kwargs: Any) -> None:
        if self.store is None:
            return
        try:
            getattr(self.store, method)(*args, **kwargs)
        except Exception:
            # The panel must keep working even if the history write fails.
            pass

    def _run(self, job: Job, fn: Callable[[Job], Any]) -> None:
        job.status = "running"
        job.started = time.time()
        job.message = "working"
        self._mirror("start", job.id, worker="panel")
        try:
            job.progress = self._progressing(job)  # type: ignore[assignment]
            job.result = fn(job)
            job.status = "ok"
            job.message = "finished"
            self._mirror("finish", job.id, "ok", result=_safe_result(job.result))
        except Exception as exc:  # surface the failure in the panel
            job.status = "error"
            job.error = str(exc)
            job.message = str(exc)
            job.result = {"traceback": traceback.format_exc(limit=8)}
            self._mirror(
                "finish",
                job.id,
                "error",
                result=job.result,
                error=str(exc),
            )
        finally:
            job.finished = time.time()
            with self._lock:
                if self._active is job:
                    self._active = None

    def _progressing(self, job: Job) -> Callable[[str], None]:
        """Wrap ``job.progress`` so progress lines reach the database too."""
        original = job.progress

        def progress(message: str) -> None:
            original(message)
            self._mirror("progress", job.id, message)

        return progress

    def get(self, job_id: str) -> Job | None:
        job = self._jobs.get(job_id)
        if job is not None:
            return job
        if self.store is None:
            return None
        row = self.store.get(job_id)
        if row is None:
            return None
        restored = _from_row(row)
        self._jobs[restored.id] = restored
        return restored

    def active(self) -> Job | None:
        with self._lock:
            if self._active is not None and self._active.running:
                return self._active
        if self.store is None:
            return None
        row = self.store.active()
        return _from_row(row) if row else None

    def history(self, *, limit: int = 20, kind: str | None = None) -> list[Job]:
        """Newest first, from memory and the durable store together."""
        if self.store is None:
            return sorted(self._jobs.values(), key=lambda j: j.created, reverse=True)[:limit]
        return [_from_row(row) for row in self.store.list(limit=limit, kind=kind)]

    def _prune(self) -> None:
        if len(self._jobs) <= 30:
            return
        finished = sorted(
            (job for job in self._jobs.values() if not job.running),
            key=lambda job: job.created,
        )
        for job in finished[: len(self._jobs) - 30]:
            self._jobs.pop(job.id, None)
        if self.store is not None:
            self.store.prune()


def _safe_result(value: Any) -> Any:
    """Keep only JSON-shaped results in the durable row."""
    if isinstance(value, (dict, list, str, int, float, bool)) or value is None:
        return value
    return {"summary": str(value)[:500]}
