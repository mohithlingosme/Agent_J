"""Small SQLite backups taken before every publish or reject action.

Uses the sqlite3 online backup API, so a concurrent writer or WAL file cannot
produce a half-copied database. Old copies are pruned to ``KEEP`` files.

``backup_if_stale`` is the exception to "before every action": a site that is used but not
published from can go a day without any of those calls, and then every copy in the folder is
older than the writes it is supposed to protect. :func:`lexbrief.restore` measured that gap on
the live install and found twelve hours of it.
"""

from __future__ import annotations

import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from lexbrief.config import Settings

KEEP = 14

#: How far behind the live database a copy is allowed to sit before a run takes a fresh one. A
#: little under a day, so the scheduled pass restores the safety net once a day without spending
#: the ``KEEP`` rotation budget on near-identical copies -- at hourly runs, an unconditioned backup
#: would push a week of history out of the folder in an afternoon.
STALE_AFTER_HOURS = 20.0

#: Room demanded on top of the database size before a copy is attempted. A volume that fills
#: mid-write is worse than a volume with no backup: the live database and its WAL are on it too.
MIN_FREE_MARGIN_BYTES = 32 * 1024 * 1024


def backup_database(settings: Settings, *, reason: str = "manual") -> Path:
    """Copy the live database to ``data/backups`` and prune old copies."""
    source = Path(settings.database_file)
    target_dir = Path(settings.backups_root)
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = target_dir / f"lexbrief-{stamp}.db"
    src = sqlite3.connect(str(source), timeout=30.0)
    try:
        dst = sqlite3.connect(str(target))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    _prune(target_dir)
    (target_dir / "last_backup.txt").write_text(
        f"{target.name}\n{reason}\n", encoding="utf-8"
    )
    return target


def _prune(directory: Path) -> None:
    """Delete the copies past ``KEEP``, and the write-ahead logs that belong to them.

    The sidecars are part of this because something *did* leave some: on the live install the newest
    copy had a ``-wal`` and a ``-shm`` beside it, from a verification script that opened a backup
    through :class:`lexbrief.storage.repo.Repository`, which turns WAL on. A pruned copy that leaves
    its log behind is a file no listing shows and no restore reads, so it is deleted with its
    database. An empty ``-wal`` is exactly what it looks like and equally orphaned.
    """
    copies = sorted(directory.glob("lexbrief-*.db"))
    for old in copies[:-KEEP]:
        for suffix in ("", "-wal", "-shm"):
            try:
                Path(str(old) + suffix).unlink(missing_ok=True)
            except OSError:
                pass


def last_backup(settings: Settings) -> dict[str, Any] | None:
    """Return name, path, size and time of the newest backup."""
    directory = Path(settings.backups_root)
    copies = sorted(directory.glob("lexbrief-*.db"))
    if not copies:
        return None
    newest = copies[-1]
    try:
        stat = newest.stat()
    except OSError:
        return None
    return {
        "name": newest.name,
        "path": str(newest),
        "size": stat.st_size,
        "modified_at": datetime.fromtimestamp(
            stat.st_mtime, timezone.utc
        ).isoformat(timespec="seconds"),
    }


def copy_is_readable(path: Path | str) -> tuple[bool, str]:
    """Ask a copy whether it is a database, without writing to it or beside it.

    :func:`lexbrief.restore.inspect_copy` is the full report this module's callers eventually want;
    this is the yes/no needed to decide whether a copy just taken is worth keeping. It opens
    ``mode=ro`` on purpose: a plain connect would put a journal file next to the copy and report a
    problem that the check itself caused.
    """
    target = Path(path)
    try:
        connection = sqlite3.connect(
            target.resolve().as_uri() + "?mode=ro", uri=True, timeout=15.0
        )
    except sqlite3.Error as exc:
        return False, f"cannot open it: {exc}"
    try:
        rows = connection.execute("PRAGMA quick_check").fetchall()
    except sqlite3.Error as exc:
        return False, f"quick_check refused: {exc}"
    finally:
        try:
            connection.close()
        except sqlite3.Error:
            pass
    answer = ", ".join(str(row[0]) for row in rows)
    return len(rows) == 1 and answer.strip().lower() == "ok", answer


def backup_if_stale(
    settings: Settings,
    *,
    max_age_hours: float = STALE_AFTER_HOURS,
    reason: str = "stale",
    apply: bool = False,
) -> dict[str, Any]:
    """Copy the database only when the newest copy is older than ``max_age_hours``.

    Every existing call site takes a backup *before doing something* -- approve, reject, a CLI
    write. So the folder is only as fresh as the last action, and the scheduled journalist pass,
    which writes briefs and claims but publishes nothing, left twelve hours between copies on the
    live install. A copy of every run would be the simple fix and the wrong one: with
    ``KEEP``-limited rotation, an hourly pass turns fourteen days of history into fourteen hours of
    it. This keeps one copy a day and leaves the rest of the budget alone.

    Three things make this safe to call from a path that must not fail:

    * it returns a report rather than raising, so a caller can log the reason and carry on;
    * it declines when the volume has no room for the copy, because a disk that fills mid-write
      takes the live database down with it;
    * it checks the copy it just made and deletes it if the copy does not open, so a broken
      rotation cannot present itself as a healthy folder of fourteen files.
    """
    source = Path(settings.database_file)
    report: dict[str, Any] = {
        "action": "backup if stale",
        "reason": str(reason or "stale"),
        "apply": bool(apply),
        "live_database": str(source),
        "max_age_hours": float(max_age_hours),
        "threshold_seconds": int(float(max_age_hours) * 3600),
        "newest": "",
        "age_seconds": -1,
        "stale": False,
        "would_copy": False,
        "taken": "",
        "verified": "",
        "needed_bytes": 0,
        "free_bytes": -1,
        "ok": False,
        "note": "",
    }
    if not source.is_file():
        report["note"] = f"{source} is not there, so there is nothing to copy."
        return report
    last = last_backup(settings)
    if last is None:
        report["stale"] = True
        report["note"] = f"{Path(settings.backups_root)} holds no lexbrief-*.db copy at all."
    else:
        report["newest"] = last["name"]
        try:
            stamp = Path(last["path"]).stat().st_mtime
        except OSError:
            stamp = datetime.now(timezone.utc).timestamp()
        report["age_seconds"] = max(
            0, int(datetime.now(timezone.utc).timestamp() - stamp)
        )
        report["stale"] = report["age_seconds"] > report["threshold_seconds"]
    if not report["stale"]:
        report["ok"] = True
        report["note"] = (
            f"the newest copy is {report['age_seconds'] // 3600} h "
            f"{report['age_seconds'] % 3600 // 60} m old, inside the "
            f"{report['max_age_hours']:g} h allowance."
        )
        return report
    try:
        report["needed_bytes"] = source.stat().st_size + MIN_FREE_MARGIN_BYTES
    except OSError:
        report["needed_bytes"] = MIN_FREE_MARGIN_BYTES
    directory = Path(settings.backups_root)
    probe = directory if directory.is_dir() else directory.parent
    if not probe.is_dir():
        probe = Path.cwd()
    try:
        report["free_bytes"] = shutil.disk_usage(probe).free
    except OSError:
        report["free_bytes"] = -1
    if 0 <= report["free_bytes"] < report["needed_bytes"]:
        report["note"] = (
            f"{probe} has {report['free_bytes']:,} free bytes and a copy needs "
            f"{report['needed_bytes']:,}. Clear space before backing up; nothing was written."
        )
        return report
    if not apply:
        report["ok"] = True
        report["would_copy"] = True
        report["note"] = "dry run: no copy taken. Add --apply to take it."
        return report
    try:
        target = backup_database(settings, reason=report["reason"])
    except (OSError, sqlite3.Error) as exc:
        report["note"] = f"the copy failed: {exc}. The live database was not touched."
        return report
    readable, answer = copy_is_readable(target)
    if not readable:
        # Kept, a copy that does not open makes the folder look protected while every recent
        # rotation is the same. Removed, and the next pass tries again.
        try:
            target.unlink()
        except OSError:
            pass
        report["note"] = (
            f"the copy did not pass quick_check ({answer}), so it was removed rather than rotated "
            "in. The live database was not touched."
        )
        return report
    report["taken"] = str(target)
    report["verified"] = answer
    report["ok"] = True
    report["note"] = f"copied {source.name} to {target.name}."
    return report
