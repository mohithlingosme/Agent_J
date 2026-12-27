"""Phase 8 (MB8-04): schedules for newsroom runs through the existing ``jobs`` queue.

Three daily tasks are supported — ``discovery``, ``research`` and ``production`` — and every
one of them is an ordinary recurring **newsroom run**. A schedule is one durable row on the
existing ``jobs`` table (kind ``newsroom.schedule``): ``run_after`` holds the next occurrence
in UTC, the payload holds the definition (task, local time, timezone, input, last
occurrences). The queue is drained by :func:`run_due_schedules`, which uses ``JobStore.due``
exactly like the publishing queue and the media render worker do; no new table and no new
schema version are involved.

What a due schedule does:

* It starts a real newsroom run through :func:`newsroom.start_newsroom_run` with
  ``trigger="schedule:<task>"`` and the schedule's stored input.
* The run executes the twelve stages and **stops at the owner's approval stage**
  (``awaiting_approval``). The scheduler never freezes an approval, never approves, never
  calls a publishing function and never sends anything: nothing is published silently.
* If a run is already active (running or awaiting approval), :func:`newsroom.start_newsroom_run`
  returns that run with ``created=False``; the occurrence is recorded as ``skipped`` and the
  schedule re-arms for its next daily occurrence.
* A malformed schedule definition is failed once (``status='error'``) and not re-armed, so a
  broken row cannot fail forever unnoticed.
* Every creation, enable/disable and occurrence is appended to the audit chain.

Management (create, enable/disable, list, read) is scoped to the owner; the tick itself runs
as the system scheduler on the owner's behalf and records that actor on the audit row.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from lexbrief.jobs import JobStore
from lexbrief.storage.migrations import deterministic_id
from lexbrief.studio import audit, newsroom, publishing

__all__ = [
    "DEFAULT_TZ",
    "EVERY",
    "HISTORY_LIMIT",
    "OWNER",
    "SCHEDULE_JOB_KIND",
    "SCHEDULE_WORKER",
    "TASKS",
    "ScheduleError",
    "create_schedule",
    "get_schedule",
    "list_schedules",
    "missed_occurrences",
    "next_occurrence",
    "run_due_schedules",
    "run_schedule_job",
    "set_enabled",
]

OWNER = "owner"
SCHEDULE_JOB_KIND = "newsroom.schedule"
SCHEDULE_WORKER = "schedule"
TASKS = ("discovery", "research", "production")
EVERY = ("daily",)
HISTORY_LIMIT = 20
DEFAULT_TZ = "Asia/Kolkata"
NO_SILENT_PUBLISH_NOTE = (
    "scheduled runs stop at the owner's approval stage; the scheduler never approves and "
    "never publishes anything"
)


class ScheduleError(ValueError):
    """Anything the schedule layer refuses, with a short machine-readable code."""

    def __init__(self, message: str, *, code: str = "validation") -> None:
        super().__init__(message)
        self.code = code


# -- helpers ----------------------------------------------------------------


def _require_owner(actor: object) -> str:
    who = str(actor or "").strip()
    if who != OWNER:
        raise ScheduleError("schedules are scoped to the owner", code="forbidden_actor")
    return who


def _stamp(now: Any = "") -> str:
    if isinstance(now, datetime):
        moment = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
        return moment.astimezone(timezone.utc).isoformat(timespec="seconds")
    return publishing._now(now)  # noqa: SLF001 - the studio's clock normaliser


def _moment(value: Any) -> datetime:
    text = str(value or "").strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ScheduleError(f"not an ISO date-time: {value!r}", code="validation") from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _clip(value: Any, limit: int) -> str:
    text = str(value or "").strip()
    return text if len(text) <= limit else text[: max(0, limit - 1)].rstrip() + "…"


def _clean_time(value: Any) -> str:
    text = str(value or "").strip()
    parts = text.split(":")
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        raise ScheduleError(
            f"at_local must be a 24-hour time such as 06:00, not {text!r}", code="validation"
        )
    hour, minute = int(parts[0]), int(parts[1])
    if hour > 23 or minute > 59 or len(parts[1]) != 2:
        raise ScheduleError(
            f"at_local must be a 24-hour time such as 06:00, not {text!r}", code="validation"
        )
    return f"{hour:02d}:{minute:02d}"


def _clean_tz(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        raise ScheduleError(
            "a timezone is required: pass an IANA name such as Asia/Kolkata or UTC",
            code="validation",
        )
    try:
        publishing._zone(text)  # noqa: SLF001 - same fixed-zone fallback as publishing
    except publishing.PublishingError as exc:
        raise ScheduleError(str(exc), code="validation") from exc
    return text


def _clean_task(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text not in TASKS:
        raise ScheduleError(
            f"unknown schedule task {text!r}; expected one of: {', '.join(TASKS)}",
            code="validation",
        )
    return text


def next_occurrence(at_local: Any, tz_name: Any, *, after: Any) -> str:
    """The next local ``HH:MM`` strictly after ``after``, returned as a UTC ISO string."""
    hour, minute = (int(part) for part in _clean_time(at_local).split(":"))
    zone = publishing._zone(_clean_tz(tz_name))  # noqa: SLF001
    local_now = _moment(after).astimezone(zone)
    candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= local_now:
        candidate = candidate + timedelta(days=1)
    return candidate.astimezone(timezone.utc).isoformat(timespec="seconds")


def missed_occurrences(
    at_local: Any,
    tz_name: Any,
    *,
    scheduled_for: Any,
    now: Any,
    limit: int = 366,
) -> list[str]:
    """Every scheduled occurrence from ``scheduled_for`` through ``now`` (UTC ISO strings).

    The first entry is the occurrence the due job represents; entries after it are windows
    that elapsed while no scheduler ran (PC off, CI schedule delayed). Returning them lets
    the caller record the gap and run one catch-up instead of silently computing "next"
    from ``now`` and discarding the missed day (spec §5.7, §20.3). Empty when
    ``scheduled_for`` is unusable or still in the future.
    """
    start_text = str(scheduled_for or "").strip()
    if not start_text:
        return []
    try:
        cursor = _moment(start_text)
        end = _moment(now)
    except ScheduleError:
        return []
    found: list[str] = []
    while cursor <= end and len(found) < max(1, int(limit)):
        found.append(cursor.astimezone(timezone.utc).isoformat(timespec="seconds"))
        try:
            cursor = _moment(next_occurrence(at_local, tz_name, after=cursor))
        except ScheduleError:
            break
        if cursor <= _moment(found[-1]):
            break
    return found


def _audit(
    conn: sqlite3.Connection,
    settings: Any,
    action: str,
    *,
    actor: str,
    schedule_id: str,
    detail: dict[str, Any],
) -> None:
    if settings is not None:
        audit.record_and_mirror(
            settings,
            conn,
            action,
            actor=actor,
            entity_type="schedule",
            entity_id=schedule_id,
            detail=detail,
            status="schedule",
        )
    else:
        audit.record(
            conn,
            action,
            actor=actor,
            entity_type="schedule",
            entity_id=schedule_id,
            detail=detail,
        )


def _payload_dump(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)


def _hydrate(job: dict[str, Any]) -> dict[str, Any]:
    payload = job.get("payload") if isinstance(job.get("payload"), dict) else {}
    status = str(job.get("status") or "")
    history = payload.get("history") if isinstance(payload.get("history"), list) else []
    enabled = bool(payload.get("enabled", True)) and status in ("queued", "running", "deferred")
    return {
        "schedule_id": str(job.get("job_id") or ""),
        "name": str(payload.get("name") or job.get("title") or ""),
        "task": str(payload.get("task") or ""),
        "every": str(payload.get("every") or "daily"),
        "at_local": str(payload.get("at_local") or ""),
        "tz": str(payload.get("tz") or ""),
        "input": dict(payload.get("input") or {}) if isinstance(payload.get("input"), dict) else {},
        "enabled": enabled,
        "status": status,
        "next_run_at": str(job.get("run_after") or "") if enabled else "",
        "last_occurrence": dict(history[-1]) if history and isinstance(history[-1], dict) else {},
        "history": [dict(item) for item in history if isinstance(item, dict)],
        "occurrences": len(history),
        "attempts": int(job.get("attempts") or 0),
        "job_id": str(job.get("job_id") or ""),
        "created_at": str(job.get("created_at") or ""),
        "updated_at": str(job.get("updated_at") or ""),
    }


# -- management -------------------------------------------------------------


def create_schedule(
    conn: sqlite3.Connection,
    *,
    task: object,
    at_local: object,
    tz: object = DEFAULT_TZ,
    name: object = "",
    input: dict[str, Any] | None = None,
    every: object = "daily",
    enabled: bool = True,
    actor: str = OWNER,
    settings: Any = None,
    now: Any = "",
) -> dict[str, Any]:
    """Create one daily schedule row. Rejects bad fields; writes audit; returns ``created``."""
    who = _require_owner(actor)
    task_text = _clean_task(task)
    hhmm = _clean_time(at_local)
    tz_text = _clean_tz(tz)
    every_text = str(every or "daily").strip().lower()
    if every_text not in EVERY:
        raise ScheduleError(
            f"unknown cadence {every_text!r}; expected one of: {', '.join(EVERY)}",
            code="validation",
        )
    clean_name = _clip(name, 120) or f"{task_text} at {hhmm} {tz_text}"
    clean_input = dict(input) if isinstance(input, dict) else {}
    stamp = _stamp(now)
    schedule_id = deterministic_id("sch", task_text, hhmm, tz_text, clean_name)
    store = JobStore(conn)
    existing = store.get(schedule_id)
    if existing is not None and str(existing.get("kind") or "") == SCHEDULE_JOB_KIND:
        return {
            "created": False,
            "schedule": _hydrate(existing),
            "message": (
                f"a schedule with this task, time and name already exists ({existing.get('status')});"
                " enable or disable it instead of creating a duplicate"
            ),
        }
    next_at = next_occurrence(hhmm, tz_text, after=stamp)
    payload = {
        "schedule_id": schedule_id,
        "name": clean_name,
        "task": task_text,
        "every": every_text,
        "at_local": hhmm,
        "tz": tz_text,
        "enabled": bool(enabled),
        "input": clean_input,
        "actor": who,
        "history": [],
        "created_at": stamp,
    }
    store.create(
        SCHEDULE_JOB_KIND,
        clean_name,
        job_id=schedule_id,
        payload=payload,
        run_after=next_at,
        now=stamp,
    )
    if not enabled:
        conn.execute(
            "UPDATE jobs SET status = 'cancelled', message = ?, run_after = '', finished_at = ?,"
            " updated_at = ? WHERE job_id = ?",
            ("disabled by the owner", stamp, stamp, schedule_id),
        )
    conn.commit()
    _audit(
        conn,
        settings,
        "schedule.created",
        actor=who,
        schedule_id=schedule_id,
        detail={
            "task": task_text,
            "every": every_text,
            "at_local": hhmm,
            "tz": tz_text,
            "enabled": bool(enabled),
            "next_run_at": next_at if enabled else "",
            "input_keys": sorted(clean_input),
        },
    )
    conn.commit()
    return {
        "created": True,
        "schedule": get_schedule(conn, schedule_id, actor=who),
        "message": f"Schedule created: next run at {next_at}." if enabled else "Schedule created disabled.",
        "note": NO_SILENT_PUBLISH_NOTE,
    }


def get_schedule(
    conn: sqlite3.Connection, schedule_id: str, *, actor: str = OWNER
) -> dict[str, Any] | None:
    who = _require_owner(actor)
    del who
    job = JobStore(conn).get(str(schedule_id or ""))
    if job is None or str(job.get("kind") or "") != SCHEDULE_JOB_KIND:
        return None
    return _hydrate(job)


def list_schedules(
    conn: sqlite3.Connection, *, actor: str = OWNER, limit: int = 100
) -> list[dict[str, Any]]:
    _require_owner(actor)
    jobs = JobStore(conn).list(kind=SCHEDULE_JOB_KIND, limit=max(1, min(int(limit or 100), 500)))
    return [_hydrate(job) for job in jobs]


def set_enabled(
    conn: sqlite3.Connection,
    schedule_id: str,
    *,
    enabled: bool,
    actor: str = OWNER,
    settings: Any = None,
    now: Any = "",
) -> dict[str, Any]:
    """Enable (re-arm at the next occurrence) or disable (cancel the row) one schedule."""
    who = _require_owner(actor)
    store = JobStore(conn)
    job = store.get(str(schedule_id or ""))
    if job is None or str(job.get("kind") or "") != SCHEDULE_JOB_KIND:
        raise ScheduleError(f"no schedule {schedule_id}", code="not_found")
    payload = dict(job.get("payload") or {})
    status = str(job.get("status") or "")
    currently_enabled = bool(payload.get("enabled", True)) and status in (
        "queued",
        "running",
        "deferred",
    )
    if bool(enabled) == currently_enabled:
        return _hydrate(job)
    stamp = _stamp(now)
    next_at = ""
    if enabled:
        hhmm = _clean_time(payload.get("at_local"))
        tz_text = _clean_tz(payload.get("tz"))
        payload["enabled"] = True
        next_at = next_occurrence(hhmm, tz_text, after=stamp)
        conn.execute(
            "UPDATE jobs SET status = 'queued', message = ?, payload_json = ?, run_after = ?,"
            " finished_at = '', started_at = '', error = '', claimed_by = '', updated_at = ?,"
            " lease_owner = '', lease_expires_at = '', heartbeat_at = ''"
            " WHERE job_id = ?",
            (
                f"scheduled for {next_at}",
                _payload_dump(payload),
                next_at,
                stamp,
                schedule_id,
            ),
        )
        action = "schedule.enabled"
    else:
        payload["enabled"] = False
        conn.execute(
            "UPDATE jobs SET status = 'cancelled', message = ?, payload_json = ?, run_after = '',"
            " finished_at = ?, updated_at = ? WHERE job_id = ?",
            (
                "disabled by the owner",
                _payload_dump(payload),
                stamp,
                stamp,
                schedule_id,
            ),
        )
        action = "schedule.disabled"
    conn.commit()
    _audit(
        conn,
        settings,
        action,
        actor=who,
        schedule_id=schedule_id,
        detail={"enabled": bool(enabled), "next_run_at": next_at},
    )
    conn.commit()
    return get_schedule(conn, schedule_id, actor=who) or _hydrate(job)


# -- the scheduler tick -----------------------------------------------------


def _run_one(
    conn: sqlite3.Connection,
    job: dict[str, Any],
    *,
    settings: Any,
    adapter: Any,
    now: str,
    before_stage: Callable[[sqlite3.Connection, dict[str, Any], str], None] | None,
) -> dict[str, Any]:
    store = JobStore(conn)
    job_id = str(job.get("job_id") or "")
    payload = dict(job.get("payload") or {})
    store.start(job_id, worker=SCHEDULE_WORKER, now=now)
    occurrence: dict[str, Any] = {
        "at": now,
        "task": "",
        "run_id": "",
        "created": False,
        "run_status": "",
        "waiting": False,
        "executed": [],
        "outcome": "",
        "message": "",
    }
    try:
        task = _clean_task(payload.get("task"))
        _clean_time(payload.get("at_local"))
        _clean_tz(payload.get("tz"))
    except ScheduleError as exc:
        # A malformed row is failed once and not re-armed: better a visible dead schedule than
        # one that errors every day unnoticed.
        occurrence["outcome"] = "error"
        occurrence["message"] = _clip(str(exc), 300)
        finished = store.finish(job_id, "error", error=str(exc), message=str(exc), now=now)
        _audit(
            conn,
            settings,
            "schedule.error",
            actor="system",
            schedule_id=job_id,
            detail={"reason": occurrence["message"]},
        )
        conn.commit()
        return {
            "schedule_id": job_id,
            "job_id": str(finished.get("job_id") or job_id) if finished else job_id,
            "occurrence": occurrence,
            "next_run_at": "",
            "outcome": "error",
        }

    occurrence["task"] = task
    # Catch-up: the row's run_after is the occurrence that became due. If more windows
    # elapsed while nothing ran (PC off, delayed CI schedule), they are recorded and one
    # catch-up run happens now -- never silently skipped.
    scheduled_for = str(job.get("run_after") or "")
    due_windows: list[str] = []
    try:
        due_windows = missed_occurrences(
            payload.get("at_local"), payload.get("tz"), scheduled_for=scheduled_for, now=now
        )
    except ScheduleError:
        due_windows = []
    missed = due_windows[1:] if due_windows else []
    occurrence["scheduled_for"] = due_windows[0] if due_windows else scheduled_for
    occurrence["missed_count"] = len(missed)
    occurrence["missed"] = missed[:HISTORY_LIMIT]
    occurrence["caught_up"] = bool(missed)
    try:
        result = newsroom.start_newsroom_run(
            conn,
            actor=OWNER,
            trigger=f"schedule:{task}",
            settings=settings,
            input=dict(payload.get("input") or {}),
            adapter=adapter,
            now=now,
            before_stage=before_stage,
        )
        run = result.get("run") or {}
        occurrence["run_id"] = str(run.get("run_id") or "")
        occurrence["created"] = bool(result.get("created"))
        occurrence["run_status"] = str(result.get("status") or run.get("status") or "")
        occurrence["waiting"] = bool(result.get("waiting"))
        occurrence["executed"] = [str(stage) for stage in (result.get("executed") or [])]
        occurrence["message"] = _clip(result.get("message") or "", 300)
        if not occurrence["created"]:
            occurrence["outcome"] = "skipped"
            occurrence["message"] = occurrence["message"] or "a newsroom run is already active"
        elif occurrence["waiting"]:
            occurrence["outcome"] = "awaiting_approval"
        else:
            occurrence["outcome"] = occurrence["run_status"] or "unknown"
    except Exception as exc:  # the schedule survives one bad occurrence and records it
        occurrence["outcome"] = "error"
        occurrence["message"] = _clip(f"{type(exc).__name__}: {exc}", 300)

    history = payload.get("history") if isinstance(payload.get("history"), list) else []
    history = [*history, occurrence][-HISTORY_LIMIT:]
    payload["history"] = history
    next_at = next_occurrence(payload.get("at_local"), payload.get("tz"), after=now)
    action = "schedule.skipped" if occurrence["outcome"] == "skipped" else "schedule.ran"
    result_body = {
        "schedule_id": job_id,
        "occurrence": occurrence,
        "next_run_at": next_at,
        "occurrences": len(history),
    }
    store.finish(
        job_id,
        "ok",
        result=result_body,
        message=f"next run {next_at}",
        now=now,
    )
    # Re-arm the same durable row for its next occurrence; the last result stays on the row.
    # Lease fields are cleared so the re-armed row is an unowned queued job like any other.
    conn.execute(
        "UPDATE jobs SET status = 'queued', message = ?, payload_json = ?, run_after = ?,"
        " finished_at = '', started_at = '', error = '', claimed_by = '', updated_at = ?,"
        " lease_owner = '', lease_expires_at = '', heartbeat_at = ''"
        " WHERE job_id = ?",
        (
            f"scheduled for {next_at}",
            _payload_dump(payload),
            next_at,
            now,
            job_id,
        ),
    )
    conn.commit()
    if missed:
        # A recovery is a state change of its own: record the gap before the normal
        # occurrence audit so a reader can see exactly which windows were caught up.
        _audit(
            conn,
            settings,
            "schedule.catch_up",
            actor="system",
            schedule_id=job_id,
            detail={
                "task": task,
                "scheduled_for": occurrence["scheduled_for"],
                "missed_count": len(missed),
                "missed": missed[:HISTORY_LIMIT],
                "run_id": occurrence["run_id"],
                "created": occurrence["created"],
            },
        )
        conn.commit()
    _audit(
        conn,
        settings,
        action,
        actor="system",
        schedule_id=job_id,
        detail={
            "task": task,
            "scheduled_for": occurrence["scheduled_for"],
            "missed_count": len(missed),
            "caught_up": bool(missed),
            "run_id": occurrence["run_id"],
            "created": occurrence["created"],
            "outcome": occurrence["outcome"],
            "run_status": occurrence["run_status"],
            "waiting": occurrence["waiting"],
            "executed_count": len(occurrence["executed"]),
            "next_run_at": next_at,
        },
    )
    conn.commit()
    return {
        "schedule_id": job_id,
        "job_id": job_id,
        "occurrence": occurrence,
        "next_run_at": next_at,
        "outcome": occurrence["outcome"],
    }


def run_schedule_job(
    conn: sqlite3.Connection,
    job: dict[str, Any],
    *,
    settings: Any = None,
    adapter: Any = None,
    now: Any = "",
    before_stage: Callable[[sqlite3.Connection, dict[str, Any], str], None] | None = None,
) -> dict[str, Any]:
    """Public entry for the worker: run one already-claimed ``newsroom.schedule`` row."""
    return _run_one(
        conn,
        job,
        settings=settings,
        adapter=adapter,
        now=_stamp(now),
        before_stage=before_stage,
    )


def run_due_schedules(
    conn: sqlite3.Connection,
    *,
    settings: Any = None,
    adapter: Any = None,
    now: Any = "",
    limit: int = 10,
    before_stage: Callable[[sqlite3.Connection, dict[str, Any], str], None] | None = None,
) -> dict[str, Any]:
    """Process every due ``newsroom.schedule`` row once. One run at a time, like the queue.

    Due rows are taken with :meth:`JobStore.claim` rather than read-then-run, so two
    scheduler callers (the panel tick and a worker process) cannot both execute the same
    occurrence: only one lease is granted.
    """
    stamp = _stamp(now)
    store = JobStore(conn)
    results: list[dict[str, Any]] = []
    for _ in range(max(1, min(int(limit or 10), 50))):
        job = store.claim(
            worker=SCHEDULE_WORKER,
            kind=SCHEDULE_JOB_KIND,
            now=stamp,
        )
        if job is None:
            break
        results.append(
            _run_one(conn, job, settings=settings, adapter=adapter, now=stamp, before_stage=before_stage)
        )
    return {
        "processed": len(results),
        "results": results,
        "now": stamp,
        "checked_at": stamp,
        "note": NO_SILENT_PUBLISH_NOTE,
    }
