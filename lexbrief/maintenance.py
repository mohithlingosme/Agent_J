"""Housekeeping for an install that runs unattended.

Three independent triages, each read-only unless ``apply`` is set:

locks
    a lock file whose owner is gone, or whose PID has been recycled by an
    unrelated process — that wedge blocks every later scheduled run

runs
    a ``runs`` row still marked ``running`` after the process was killed. The
    orchestrator finishes a row on the success path only, so an interrupted
    run left a permanent "in progress" behind.

disk
    ``data/raw_backups``, which holds one full copy of each source's articles
    file per run and grows without bound.

Nothing here deletes editorial content. Articles, events and briefs are out of
scope; the only files removed are expired raw copies and the only rows changed
are run rows that no live process can still update.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from lexbrief.config import Settings
from lexbrief.locks import (
    LockHeld,
    acquire,
    is_stale,
    own_identity,
    process_alive,
    read_holder,
    release,
)
from lexbrief.storage.repo import Repository, utc_now

# A measured journalist run takes about 25 minutes including model load.
# Anything still "running" long past that belongs to a dead process.
RUN_GRACE_SECONDS = 3 * 3600

# Raw copies are a debugging aid, not an archive. Six per source covers a day of
# scheduled runs; the byte cap stops one chatty source from filling the disk.
RAW_BACKUP_KEEP_DEFAULT = 6
RAW_BACKUP_MAX_BYTES_DEFAULT = 60 * 1024 * 1024

_MAINTENANCE_LOCK = "maintenance.lock"


def lock_files(settings: Settings) -> dict[str, Path]:
    """The three serialised activities, by label."""
    return {
        "journalist": (settings.logs_root / "journalist" / "journalist.lock").resolve(),
        "scraper": (settings.logs_root / "scraper" / "controller.lock").resolve(),
        "ai": (settings.logs_root / "ai" / "generate.lock").resolve(),
    }


def inspect_locks(settings: Settings) -> list[dict[str, Any]]:
    """Describe each lock file and whether it can safely be reclaimed."""
    findings: list[dict[str, Any]] = []
    for name, path in lock_files(settings).items():
        entry: dict[str, Any] = {
            "name": name,
            "path": str(path),
            "present": path.exists(),
            "holder": {},
            "owner_alive": None,
            "stale": False,
            "action": "none",
        }
        if entry["present"]:
            holder = read_holder(path)
            pid = holder.get("pid")
            entry["holder"] = holder
            entry["owner_alive"] = process_alive(pid) if isinstance(pid, int) else None
            entry["stale"] = is_stale(path)
            entry["action"] = "reclaim" if entry["stale"] else "held"
        findings.append(entry)
    return findings


def reclaim_stale_locks(settings: Settings, *, apply: bool = True) -> dict[str, Any]:
    """Delete lock files whose recorded process is verifiably gone."""
    result: dict[str, Any] = {"checked": 0, "reclaimed": 0, "held": 0, "actions": []}
    for entry in inspect_locks(settings):
        result["checked"] += 1
        if entry["action"] == "none":
            continue
        if entry["action"] == "held":
            result["held"] += 1
            result["actions"].append(
                {
                    "lock": entry["name"],
                    "action": "left in place",
                    "reason": f"owner pid {entry['holder'].get('pid')} is still running",
                }
            )
            continue
        if apply:
            try:
                entry_path = Path(entry["path"])
                entry_path.unlink()
            except FileNotFoundError:
                pass
            except OSError as exc:
                result["actions"].append(
                    {"lock": entry["name"], "action": "failed", "reason": str(exc)}
                )
                continue
        result["reclaimed"] += 1
        result["actions"].append(
            {
                "lock": entry["name"],
                "action": "removed" if apply else "would remove",
                "reason": "recorded process is gone or the PID has been recycled",
                "previous_holder": entry["holder"],
            }
        )
    result["apply"] = apply
    return result


def _parse_timestamp(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        else:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def stale_runs(
    repo: Repository,
    *,
    now: str | None = None,
    grace_seconds: int = RUN_GRACE_SECONDS,
) -> list[dict[str, Any]]:
    """Run rows still ``running`` past the grace window.

    A row inside the window is left alone: the process may genuinely be loading
    a 5 GB model.
    """
    moment = _parse_timestamp(now) or datetime.now(timezone.utc)
    cutoff = moment - timedelta(seconds=max(0, int(grace_seconds)))
    rows = repo.conn.execute(
        """
        SELECT run_id, command, started_at, status, error
        FROM runs
        WHERE status = 'running'
        ORDER BY started_at ASC, run_id ASC
        """
    ).fetchall()
    stale: list[dict[str, Any]] = []
    for row in rows:
        started = _parse_timestamp(row["started_at"])
        if started is None or started <= cutoff:
            stale.append(dict(row))
    return stale


def reconcile_runs(
    repo: Repository,
    *,
    now: str | None = None,
    grace_seconds: int = RUN_GRACE_SECONDS,
    apply: bool = True,
) -> dict[str, Any]:
    """Mark abandoned rows ``abandoned`` so the dashboard stops lying.

    The original error text is preserved; the note is appended rather than
    overwritten because the row is the only record that the run ever existed.
    """
    moment = now or utc_now()
    stale = stale_runs(repo, now=moment, grace_seconds=grace_seconds)
    result: dict[str, Any] = {
        "checked": len(stale),
        "abandoned": 0,
        "run_ids": [],
        "apply": apply,
    }
    if not apply:
        result["run_ids"] = [str(row["run_id"]) for row in stale]
        return result
    for row in stale:
        note = (
            f"marked abandoned by maintenance at {moment}: no live process can "
            "finish this run"
        )
        existing = str(row.get("error") or "").strip()
        error = f"{existing}; {note}" if existing else note
        stats = {
            "abandoned_by": "maintenance",
            "grace_seconds": int(grace_seconds),
            "started_at": row.get("started_at") or "",
            "stage_status_at_start": "running",
        }
        repo.conn.execute(
            """
            UPDATE runs
               SET status = 'abandoned',
                   stats_json = ?,
                   error = ?,
                   finished_at = ?
             WHERE run_id = ? AND status = 'running'
            """,
            (json.dumps(stats, ensure_ascii=False), error, moment, row["run_id"]),
        )
        result["abandoned"] += 1
        result["run_ids"].append(str(row["run_id"]))
    return result


#: Exception names that mean "the pipeline never asked the model". ``_store_failure``
#: writes ``f"{type(exc).__name__}: {exc}"``, so the first token of the error column is the
#: type, and this is the list that separates "could not try" from "answered badly". A new
#: deferral type belongs here too; a genuine model failure never does.
DEFERRAL_ERROR_TYPES = ("GatewayDeferred",)


def deferral_type(error: Any) -> str:
    """The exception name a stored brief error was written under, or ""."""
    head = str(error or "").split(":", 1)[0].strip()
    return head if head in DEFERRAL_ERROR_TYPES else ""


def events_a_deferral_retired(repo: Repository) -> list[dict[str, Any]]:
    """Failed events whose last brief row only records that the machine was busy.

    One brief and one ``failed`` event were written on 2026-12-12 while Ollama sat idle and
    answered ``/api/tags`` normally, because ``GatewayDeferred`` subclasses ``OllamaError``
    and the generator routed it to the failure path. ``pending_events`` selects
    ``status='pending'``, so those stories would never be offered again — the closest thing
    to silent data loss this platform has, and the reason the repair has to be automatic.

    The *latest* brief row decides, so an event that was later retired by a real model
    failure stays retired.
    """
    rows = repo.conn.execute(
        """
        SELECT b.brief_id, b.event_id, b.error, b.updated_at, e.status AS event_status
          FROM briefs b
          JOIN events e ON e.event_id = b.event_id
         WHERE e.status = 'failed'
         ORDER BY b.event_id, b.updated_at DESC, b.rowid DESC
        """
    ).fetchall()
    seen: set[str] = set()
    candidates: list[dict[str, Any]] = []
    for row in rows:
        event_id = str(row["event_id"])
        if event_id in seen:
            continue
        seen.add(event_id)
        if deferral_type(row["error"]):
            candidates.append(dict(row))
    return candidates


def reconcile_burned_events(
    repo: Repository,
    *,
    now: str | None = None,
    apply: bool = True,
) -> dict[str, Any]:
    """Put stories a deferral retired back to ``pending`` and drop the placeholder brief.

    Idempotent by construction: it only looks at events that are currently ``failed`` with a
    deferral as their last word, and the repair removes both conditions. The placeholder is
    deleted rather than re-labelled because a row that says "this event has a brief, in
    error" is what keeps the event out of the queue, and the reason is preserved in
    ``notes`` and in the maintenance report — the same record ``agent_runs`` already holds.

    ``apply=False`` reports the repair without touching the database.
    """
    moment = now or utc_now()
    candidates = events_a_deferral_retired(repo)
    result: dict[str, Any] = {
        "checked": len(candidates),
        "requeued": 0,
        "briefs_removed": 0,
        "event_ids": [str(row["event_id"]) for row in candidates],
        "notes": [],
        "apply": apply,
    }
    if not apply or not candidates:
        result["notes"] = [
            f"{row['event_id']}: brief {row['brief_id']} records a deferral, not a failure "
            "— would return the event to pending"
            for row in candidates
        ]
        return result
    for row in candidates:
        event_id = str(row["event_id"])
        note = (
            f"{event_id}: returned to pending at {moment} — its only brief "
            f"({row['brief_id']}) said {deferral_type(row['error'])}, which means the model "
            "was never asked"
        )
        repo.mark_event(event_id, "pending", now=moment)
        outcome = repo.delete_brief(
            str(row["brief_id"]),
            reason=f"removed by maintenance at {moment}: a deferral is not a brief",
        )
        if outcome is not None:
            result["briefs_removed"] += 1
        result["requeued"] += 1
        result["notes"].append(note)
    return result


def raw_backup_directories(settings: Settings) -> list[Path]:
    root = (Path(settings.data_root) / "raw_backups").resolve()
    if not root.is_dir():
        return []
    return sorted(path for path in root.iterdir() if path.is_dir())


def prune_raw_backups(
    settings: Settings,
    *,
    keep: int = RAW_BACKUP_KEEP_DEFAULT,
    max_bytes: int = RAW_BACKUP_MAX_BYTES_DEFAULT,
    apply: bool = True,
) -> dict[str, Any]:
    """Keep the newest ``keep`` copies per source, within ``max_bytes``."""
    result: dict[str, Any] = {
        "sources": [],
        "removed_files": 0,
        "freed_bytes": 0,
        "total_bytes": 0,
        "keep": int(keep),
        "max_bytes": int(max_bytes),
        "apply": apply,
    }
    for directory in raw_backup_directories(settings):
        files = sorted(
            (f for f in directory.glob("articles-*.json") if f.is_file()),
            key=lambda f: (f.stat().st_mtime, f.name),
            reverse=True,
        )
        entry: dict[str, Any] = {
            "source": directory.name,
            "files": len(files),
            "bytes": sum(f.stat().st_size for f in files),
            "removed": 0,
        }
        budget = max(0, int(max_bytes))
        kept_bytes = 0
        for index, file in enumerate(files):
            size = file.stat().st_size
            over_count = index >= int(keep)
            over_bytes = kept_bytes + size > budget
            if not over_count and not over_bytes:
                kept_bytes += size
                continue
            if apply:
                try:
                    file.unlink()
                except OSError:
                    kept_bytes += size
                    continue
            entry["removed"] += 1
            result["removed_files"] += 1
            result["freed_bytes"] += size
        entry["kept_bytes"] = kept_bytes
        result["total_bytes"] += entry["bytes"]
        result["sources"].append(entry)
    return result


def prune_directory(
    directory: Path,
    *,
    keep: int = RAW_BACKUP_KEEP_DEFAULT,
    max_bytes: int = RAW_BACKUP_MAX_BYTES_DEFAULT,
) -> int:
    """Apply the retention policy to one folder; returns bytes removed.

    Used by the scraper right after it drops a new copy, so the growth stops at
    the source instead of waiting for a maintenance pass.
    """
    if not directory.is_dir():
        return 0
    files = sorted(
        (f for f in directory.glob("articles-*.json") if f.is_file()),
        key=lambda f: (f.stat().st_mtime, f.name),
        reverse=True,
    )
    freed = 0
    kept = 0
    for index, file in enumerate(files):
        size = file.stat().st_size
        if index < int(keep) and kept + size <= max(0, int(max_bytes)):
            kept += size
            continue
        try:
            file.unlink()
        except OSError:
            kept += size
            continue
        freed += size
    return freed


def backup_articles(
    settings: Settings,
    source: str,
    *,
    keep: int = RAW_BACKUP_KEEP_DEFAULT,
    max_bytes: int = RAW_BACKUP_MAX_BYTES_DEFAULT,
) -> int:
    """Retention for one source's raw backup folder."""
    directory = (Path(settings.data_root) / "raw_backups" / source).resolve()
    return prune_directory(directory, keep=keep, max_bytes=max_bytes)


def maintenance_lock_path(settings: Settings) -> Path:
    return (settings.logs_root / "maintenance" / _MAINTENANCE_LOCK).resolve()


def summarize(
    settings: Settings,
    repo: Repository | None = None,
    *,
    grace_seconds: int = RUN_GRACE_SECONDS,
) -> dict[str, Any]:
    """Everything maintenance could do right now, without changing anything."""
    report: dict[str, Any] = {
        "checked_at": utc_now(),
        "locks": inspect_locks(settings),
        "lock_actions": [
            entry["name"] for entry in inspect_locks(settings) if entry["action"] == "reclaim"
        ],
        "runs": None,
        "events": None,
        "raw_backups": None,
        "errors": [],
    }
    if repo is not None:
        try:
            report["runs"] = {
                "abandoned_candidates": len(
                    stale_runs(repo, grace_seconds=grace_seconds)
                ),
                "status_counts": {
                    str(row["status"]): int(row["n"])
                    for row in repo.conn.execute(
                        "SELECT status, COUNT(*) AS n FROM runs GROUP BY status"
                    ).fetchall()
                },
            }
        except Exception as exc:  # a locked or corrupt db must not hide the rest
            report["errors"].append(f"runs: {type(exc).__name__}: {exc}")
        try:
            retired = events_a_deferral_retired(repo)
            report["events"] = {
                "requeue_candidates": len(retired),
                "event_ids": [str(row["event_id"]) for row in retired][:20],
            }
        except Exception as exc:
            report["errors"].append(f"events: {type(exc).__name__}: {exc}")
    try:
        report["raw_backups"] = prune_raw_backups(settings, apply=False)
    except OSError as exc:
        report["errors"].append(f"raw_backups: {exc}")
    return report


def run_maintenance(
    settings: Settings,
    repo: Repository | None = None,
    *,
    grace_seconds: int = RUN_GRACE_SECONDS,
    keep: int = RAW_BACKUP_KEEP_DEFAULT,
    max_bytes: int = RAW_BACKUP_MAX_BYTES_DEFAULT,
    apply: bool = True,
) -> dict[str, Any]:
    """Apply all four triages. Serialised by its own lock.

    ``apply=False`` is a dry run: it takes the lock so the numbers describe a
    stable moment, then releases it and changes nothing.
    """
    lock = maintenance_lock_path(settings)
    try:
        acquire(lock, reclaim_stale=True, label="another maintenance pass")
    except LockHeld as exc:
        return {"status": "skipped", "reason": str(exc), "apply": apply}
    try:
        report: dict[str, Any] = {
            "status": "ok",
            "started_at": utc_now(),
            "apply": apply,
            "identity": own_identity(),
            "locks": reclaim_stale_locks(settings, apply=apply),
            "events": None,
            "errors": [],
        }
        if repo is not None:
            try:
                report["runs"] = reconcile_runs(
                    repo, grace_seconds=grace_seconds, apply=apply
                )
            except Exception as exc:
                report["errors"].append(f"runs: {type(exc).__name__}: {exc}")
            # Before the raw-file prune, so a locked database still gets the story back.
            try:
                report["events"] = reconcile_burned_events(repo, apply=apply)
            except Exception as exc:
                report["errors"].append(f"events: {type(exc).__name__}: {exc}")
        try:
            report["raw_backups"] = prune_raw_backups(
                settings, keep=keep, max_bytes=max_bytes, apply=apply
            )
        except OSError as exc:
            report["errors"].append(f"raw_backups: {exc}")
        if report["errors"]:
            report["status"] = "partial"
        report["finished_at"] = utc_now()
        return report
    finally:
        release(lock)


def format_report(report: dict[str, Any]) -> str:
    """Console text for ``maintenance.cmd``. Values are measured, never estimated."""
    if report.get("status") == "skipped":
        return f"maintenance skipped: {report.get('reason', 'another pass is running')}"
    lines: list[str] = []
    verb = "" if report.get("apply") else " (dry run)"
    locks = report.get("locks") or {}
    lines.append(
        f"locks: {locks.get('checked', 0)} checked, "
        f"{locks.get('reclaimed', 0)} reclaimed, {locks.get('held', 0)} actively held{verb}"
    )
    for action in locks.get("actions", []):
        lines.append(f"  {action['lock']}: {action['action']} — {action['reason']}")
    runs = report.get("runs")
    if runs:
        checked = runs.get("checked", 0)
        if report.get("apply"):
            lines.append(f"runs: {runs.get('abandoned', 0)} of {checked} stuck rows marked abandoned")
        else:
            lines.append(f"runs: {checked} stuck rows would be marked abandoned")
    events = report.get("events")
    if events:
        checked = events.get("checked", events.get("requeue_candidates", 0))
        if report.get("apply"):
            lines.append(
                f"events: {events.get('requeued', 0)} of {checked} deferral-retired rows "
                f"back to pending, {events.get('briefs_removed', 0)} placeholder brief(s) removed"
            )
        elif checked:
            lines.append(
                f"events: {checked} event(s) would return to pending — their only brief "
                "records a deferral, not a failure"
            )
        for note in (events.get("notes") or [])[:10]:
            lines.append(f"  {note}")
    backups = report.get("raw_backups")
    if backups:
        mb = backups.get("freed_bytes", 0) / (1024 * 1024)
        lines.append(
            f"raw_backups: {backups.get('removed_files', 0)} files, "
            f"{mb:.1f} MB freed of {backups.get('total_bytes', 0) / (1024 * 1024):.1f} MB "
            f"(keep {backups.get('keep')} per source){verb}"
        )
    for error in report.get("errors", []):
        lines.append(f"  error: {error}")
    return "\n".join(lines)
