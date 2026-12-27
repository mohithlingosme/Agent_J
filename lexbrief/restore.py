"""Restoring the database from a backup, and backing up the file no backup has ever held.

:mod:`lexbrief.backup` has run before every publish, reject and CLI write since Phase 0.5, and it
produces real, working SQLite copies -- fourteen of them, ~35 MB each, in ``data\\backups``. What
nothing in this platform has ever done is read one back. A backup nobody has restored is a file
whose only proven property is that it exists, and the moment it is needed is the worst moment to
learn how to use it. So this module does the one thing that turns a copy into a recovery route: it
restores, slowly, with a check at every step and the previous state kept.

The second gap is smaller and worse. ``data\\admin\\admin.json`` holds the only copy of this
machine's authenticator secret -- it is printed once at ``setup`` and never again -- and the backup
path copies *a database*, not a folder. So the file that would lock the owner out of the panel is
the one file with no second copy anywhere, inside or outside the machine.
:func:`snapshot_credentials` takes that copy, and refuses to take it somewhere it would do more
harm than good.

The third finding is a number rather than a gap in the code, and it is the reason :func:`describe`
prints it: on this install the newest copy was twelve hours behind the live database. Every backup
call is attached to an action that might destroy something -- approve, reject, a CLI write -- and the
journalist pass does none of those, so a day of events, briefs and claim rows sat in one file with no
second copy. :func:`lexbrief.backup.backup_if_stale` closes that by age instead of by event.

Four rules hold the module together, and each one is here because the obvious implementation
breaks something:

* **Nothing is overwritten before it is copied.** A restore backs up the live database first, and
  leaves the file it replaced on disk as ``*.before-restore-*``. A restore that went wrong should
  be recoverable by hand, without a second tool.
* **A copy is restored only after it has been read.** :func:`inspect_copy` opens a file without
  writing to it, runs ``PRAGMA quick_check``, and reports the tables and the row counts inside it.
  The number of briefs in a backup is the thing an owner wants to see *before* agreeing that it is
  the right Tuesday. Checking a backup must not turn it into a database with a journal beside it, so
  the read goes through :func:`_open_for_reading` rather than a plain connect.
* **The database must be closed, and the module proves it rather than hoping.** A live WAL file beside
  the database means the panel or a run may still have it open. Swapping the main file underneath an
  open connection leaves that connection writing into a database that is no longer the one on disk,
  and the orphan ``-wal`` is then applied to the file that replaced it. A written-to ``-wal`` is only
  the trigger -- a process that died leaves one behind with nobody holding it -- so :func:`restore`
  asks ``BEGIN IMMEDIATE`` and refuses only when the answer is *"database is locked"*, naming the
  process to stop.
* **An off-disk copy of a secret is an off-machine copy of a secret.** The obvious target on this
  laptop is a OneDrive folder, which would upload the authenticator seed to a cloud account. That
  is the owner's call to make, not a default, so a synced path is refused unless it is
  acknowledged in the command, and every warning says what leaves the machine if it goes ahead.

Read-only by default throughout: :func:`restore` and :func:`snapshot_credentials` return a plan
until ``apply=True``, like every other write path on this platform. The one file a drill writes is
``data\\backups\\last_drill.txt`` -- the record :func:`last_drill` reads back so ``status`` can say how
long ago the restore path last actually worked, which is the difference between having copies and
having a way back.
"""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from lexbrief import privatefile
from lexbrief.backup import KEEP, backup_database
from lexbrief.config import Settings

__all__ = [
    "DRILL_RECORD",
    "TABLES_TO_COUNT",
    "copy_backups",
    "describe",
    "inspect_copy",
    "last_drill",
    "live_open_state",
    "rehearse",
    "restore",
    "snapshot_credentials",
    "verify_snapshot",
]

#: Row counts a restorer will want to compare against memory of the site. Tables the file does not
#: have are reported as absent rather than as zero, which is a different and much worse answer.
TABLES_TO_COUNT = (
    "events",
    "briefs",
    "runs",
    "content_items",
    "content_versions",
    "evidence_claims",
    "seo_records",
    "media_assets",
    "publications",
    "analytics_observations",
    # Phase 7 and Phase 8 tables: a copy taken after the Studio work must restore the goals,
    # experiments, agent runs, workflow stages and knowledge base too, not just answer quick_check.
    "goals",
    "goal_measurements",
    "experiments",
    "agents",
    "workflow_runs",
    "workflow_stages",
    "agent_runs",
    "knowledge_entries",
)

#: Folder names whose contents a cloud client keeps somewhere else. Not a blocklist of every sync
#: tool -- a list of the ones that exist on machines like this one, matched case-insensitively.
SYNC_MARKERS = ("onedrive", "dropbox", "googledrive", "google drive", "iclouddrive", "icloud drive")

#: The newest copy this platform rotated out is the one a plain ``restore`` picks, so it has to be
#: findable among the hand-named files that share the directory.
ROTATED_NAME = re.compile(r"^lexbrief-\d{8}T\d+Z\.db$")

#: Where the drill leaves its proof. ``data\\backups`` is the folder this module exists for, the
#: record is plain text with no secret in it, and the shape matches ``lexbrief.backup``'s
#: ``last_backup.txt``. It is the only file a drill writes.
DRILL_RECORD = "last_drill.txt"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return -1


def _modified(path: Path) -> str:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(
            timespec="seconds"
        )
    except OSError:
        return ""


def _age_seconds(path: Path) -> int:
    try:
        return max(0, int(datetime.now(timezone.utc).timestamp() - path.stat().st_mtime))
    except OSError:
        return -1


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _uri(path: Path) -> str:
    """A ``file:`` URI that opens this database read-only, so checking cannot write to it.

    ``Path.as_uri`` does the Windows-to-URI quoting (drive letter, spaces, the odd non-ASCII
    folder) that hand-built ``file:`` strings get wrong, and the query goes on afterwards because
    ``as_uri`` will not add one for a path that does not exist yet.
    """
    return path.resolve().as_uri() + "?mode=ro"


def _pending_log(path: Path) -> int:
    """Bytes sitting in this copy's own ``-wal`` that the main file has not absorbed.

    Zero means the ``.db`` is the whole database and nothing else has to be read to see it. That is
    the state ``lexbrief.backup`` produces and the state an owner should find; a non-zero answer says
    something opened the copy through the app without a clean close.
    """
    wal = Path(str(path) + "-wal")
    try:
        return max(0, wal.stat().st_size) if wal.is_file() else 0
    except OSError:
        return 0


def _staged_copy(path: Path) -> tuple[Path, Path]:
    """``(folder, database)`` for a private copy of ``path`` and its sidecars, in the temp dir.

    Used when a copy's committed pages are spread between the main file and its log. Reading that
    state in place needs SQLite's shared-memory file, which means opening a ``-shm`` beside a backup
    -- turning a one-file copy into a three-file database during what was meant to be a look. A
    staged copy is read in the temporary folder and deleted, so the backup directory is exactly as
    found, and the whole database is still there to read.
    """
    import shutil
    import tempfile

    workdir = Path(tempfile.mkdtemp(prefix="lexbrief-peek-"))
    staged = workdir / path.name
    shutil.copy2(path, staged)
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(path) + suffix)
        if sidecar.is_file():
            try:
                shutil.copy2(sidecar, Path(str(staged) + suffix))
            except OSError:
                pass  # a log that will not copy is reported by quick_check failing on the main file
    return workdir, staged


def _open_for_reading(path: Path, *, timeout: float = 15.0) -> tuple[sqlite3.Connection, str, Any]:
    """Open ``path`` for a read that cannot leave a file behind, and say how it was read.

    Returns ``(connection, how, cleanup)``; ``cleanup`` is a zero-argument call that must run when
    the connection is closed.

    Two routes, and the choice is the whole point. ``mode=ro&immutable=1`` tells SQLite the file
    will not change under it, so it reads the main file and never asks for a journal or a shared-memory
    index -- measured here, where a plain ``mode=ro`` on a WAL-mode database does create both beside
    the copy. That is only honest when nothing is outstanding in a log, so a copy that *has* a
    non-empty ``-wal`` goes the staging route instead, and a build that refuses ``immutable`` on a
    WAL database falls back to staging rather than reporting an unreadable backup.
    """
    import shutil

    if not _pending_log(path):
        try:
            return (
                sqlite3.connect(_uri(path) + "&immutable=1", uri=True, timeout=timeout),
                "read-only and immutable",
                lambda: None,
            )
        except sqlite3.Error:
            pass
    workdir, staged = _staged_copy(path)
    try:
        connection = sqlite3.connect(str(staged), timeout=timeout)
    except sqlite3.Error:
        shutil.rmtree(workdir, ignore_errors=True)
        raise
    return (
        connection,
        "staged copy of the main file and its log",
        lambda: shutil.rmtree(workdir, ignore_errors=True),
    )


# -- the copies that already exist ------------------------------------------------


def _sidecars(path: Path) -> list[dict[str, Any]]:
    """The ``-wal`` / ``-shm`` files belonging to a database copy, if any are on disk.

    A copy is supposed to be one file. It stops being one as soon as anything opens it through
    :class:`lexbrief.storage.repo.Repository`, which sets ``journal_mode = WAL`` -- and that has
    happened on this install: the newest rotating copy acquired a ``-wal`` from a verification script.
    Reported rather than assumed away, because a ``sha256`` of the main file does not describe the
    database, and because an orphan log left behind by a pruned copy is invisible to any listing.
    """
    found: list[dict[str, Any]] = []
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(path) + suffix)
        if sidecar.is_file():
            found.append({"name": sidecar.name, "size": _size(sidecar)})
    return found


def copy_backups(settings: Settings) -> list[dict[str, Any]]:
    """Every database copy on disk, newest first, labelled by how it came to be there.

    The distinction matters because ``KEEP`` rotation only ever deletes the ``lexbrief-<stamp>.db``
    shape. A file named ``manual-…`` or ``phase5-verify.db`` is not in the rotation and will not be
    pruned, so it is either a deliberate keep or a leftover -- and an owner deciding what to restore
    should know which copy is safe to lose.
    """
    directory = Path(settings.backups_root)
    rows: list[dict[str, Any]] = []
    if not directory.is_dir():
        return rows
    for path in directory.glob("*.db"):
        try:
            stamp = datetime.strptime(path.stem.removeprefix("lexbrief-"), "%Y%m%dT%H%M%S%fZ")
        except ValueError:
            stamp = None
        rows.append(
            {
                "name": path.name,
                "path": str(path),
                "size": _size(path),
                "modified_at": _modified(path),
                "age_seconds": _age_seconds(path),
                "taken_at": stamp.isoformat() if stamp else "",
                "kind": "rotating" if ROTATED_NAME.match(path.name) else "hand-named",
                "subject_to_rotation": bool(ROTATED_NAME.match(path.name)),
                "sidecars": _sidecars(path),
            }
        )
    rows.sort(key=lambda row: row["modified_at"], reverse=True)
    marked = False
    for row in rows:
        # Past ``KEEP`` the rotating copies are gone, so a hand-named file can be the newest thing
        # a restore is allowed to pick. Say which is which instead of letting a count imply it.
        if row["subject_to_rotation"] and not marked:
            row["newest_rotating"] = True
            marked = True
        else:
            row["newest_rotating"] = False
    return rows


def describe(settings: Settings) -> dict[str, Any]:
    """The state of the backup path in the words an owner acts on.

    Includes the one number nobody thinks to ask for: how far behind the live database the copy a
    plain :func:`restore` would actually pick has fallen. Writes to the running site are not backed up
    as they happen; only an action that calls :func:`lexbrief.backup.backup_database` is. So on a day
    with no publish, a healthy-looking ``data\\backups`` folder can be a whole day behind the file it
    protects, and ``gap_seconds`` is what a restore would lose. ``gap_vs_newest_file`` is the same
    number for the newest thing in the folder, which may be a hand-named file no restore would choose.
    """
    rows = copy_backups(settings)
    newest = rows[0] if rows else None
    live = Path(settings.database_file)
    live_age = _age_seconds(live) if live.is_file() else -1
    rotating = [row for row in rows if row["subject_to_rotation"]]
    # The same rule :func:`restore` uses: the newest copy the rotation kept, and only if there is no
    # such thing, whatever else is in the folder.
    chosen = rotating[0] if rotating else newest
    known = {Path(row["path"]).name for row in rows}
    orphans: list[str] = []
    directory = Path(settings.backups_root)
    if directory.is_dir():
        # A ``-wal`` whose main file the rotation already deleted. ``copy_backups`` cannot list it --
        # there is no ``.db`` to start from -- and the fix is in ``lexbrief.backup._prune``.
        for stray in sorted(directory.glob("*.db-wal")) + sorted(directory.glob("*.db-shm")):
            if stray.name[:-4] not in known:
                orphans.append(stray.name)
    return {
        "directory": str(Path(settings.backups_root)),
        "copies": len(rows),
        "rotating": len(rotating),
        "keep": KEEP,
        "bytes": sum(row["size"] for row in rows if row["size"] > 0),
        "with_sidecars": sum(1 for row in rows if row["sidecars"]),
        "with_pending_wal": sum(
            1
            for row in rows
            if any(
                item["name"].endswith("-wal") and item["size"] > 0
                for item in row["sidecars"]
            )
        ),
        "orphan_sidecars": orphans,
        "newest": newest,
        "newest_rotating": rotating[0] if rotating else None,
        "live_database": str(live),
        "live_modified_seconds_ago": live_age,
        "live_bytes": _size(live) if live.is_file() else -1,
        "gap_seconds": (
            # How far behind the live file the copy *a plain restore would pick* is. That is the
            # number an owner is actually risking, so a hand-named leftover newer than the rotation
            # does not flatter it. Subtracting the other way round reports 0 for a copy a day old.
            max(0, chosen["age_seconds"] - live_age)
            if chosen and live_age >= 0 and chosen["age_seconds"] >= 0
            else -1
        ),
        "gap_vs_newest_file": (
            max(0, newest["age_seconds"] - live_age)
            if newest and live_age >= 0 and newest["age_seconds"] >= 0
            else -1
        ),
        "restore_picks": rotating[0]["name"] if rotating else (newest["name"] if newest else ""),
        "credential_file": str(Path(settings.admin_root) / "admin.json"),
        "credential_exists": (Path(settings.admin_root) / "admin.json").is_file(),
        # Reading only: this reports the log, it does not test the lock. :func:`restore` does that at
        # the moment it is about to replace the file, which is the only moment the answer costs nothing.
        "live_open": live_open_state(settings),
    }


def inspect_copy(path: Path | str) -> dict[str, Any]:
    """Read a database copy without writing to it, and report what is inside.

    ``ok`` means the file opened, ``PRAGMA quick_check`` answered ``ok``, and nothing raised on the
    way. It does *not* mean the content is the content you wanted -- hence ``tables``, ``rows`` and
    ``missing_tables``, printed before anything is moved.

    The read leaves the folder alone. A plain connect -- even ``mode=ro`` -- puts a ``-wal`` and a
    ``-shm`` beside a file that was only supposed to be looked at, which is how a backup stops being
    one file and how a read-only medium turns a check into an error that reads like corruption.
    ``read_as`` in the report says which of the two routes :func:`_open_for_reading` took, because
    "I checked it without changing it" is a claim worth being able to audit.
    """
    target = Path(path)
    report: dict[str, Any] = {
        "path": str(target),
        "exists": target.is_file(),
        "size": _size(target),
        "modified_at": _modified(target),
        "sha256": "",
        "ok": False,
        "integrity": "",
        "user_version": None,
        "schema_version": "",
        "tables": 0,
        "rows": {},
        "missing_tables": list(TABLES_TO_COUNT),
        "sidecars": _sidecars(target),
        "read_as": "",
        "note": "",
        "error": "",
    }
    if not target.is_file():
        report["error"] = "no such file"
        return report
    if report["sidecars"]:
        # Only a non-empty ``-wal`` can hold committed pages the main file has not absorbed. An empty
        # log with a leftover ``-shm`` says the same thing less badly: something opened this copy
        # through the app and closed it cleanly.
        pending = [item for item in report["sidecars"] if item["name"].endswith("-wal") and item["size"] > 0]
        if pending:
            report["note"] = (
                f"{pending[0]['name']} holds {pending[0]['size']:,} bytes, so this copy's sha256 and "
                "size describe the main file only. A restore rebuilds it through the online backup "
                "API, which reads the log, so nothing committed is left behind."
            )
        else:
            labels = [
                "write-ahead log" if item["name"].endswith("-wal") else "shared-memory index"
                for item in report["sidecars"]
            ]
            report["note"] = (
                "this copy has an empty "
                + " and ".join(labels)
                + " beside it: something opened it through the app and closed cleanly, so nothing is "
                "outstanding -- but the folder is no longer one file per copy."
            )
    try:
        report["sha256"] = _sha256(target)
    except OSError as exc:
        report["error"] = f"cannot read it: {exc.strerror or exc}"
        return report
    connection: sqlite3.Connection | None = None
    discard: Any = None
    try:
        connection, report["read_as"], discard = _open_for_reading(target)
        check = connection.execute("PRAGMA quick_check").fetchall()
        report["integrity"] = ", ".join(str(row[0]) for row in check)[:400]
        report["ok"] = len(check) == 1 and str(check[0][0]).strip().lower() == "ok"
        report["user_version"] = connection.execute("PRAGMA user_version").fetchone()[0]
        names = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        report["tables"] = len(names)
        for table in TABLES_TO_COUNT:
            if table not in names:
                continue
            try:
                report["rows"][table] = connection.execute(
                    f'SELECT COUNT(*) FROM "{table}"'  # noqa: S608 - names come from the tuple above
                ).fetchone()[0]
            except sqlite3.Error as exc:  # a table the copy refuses to count is still a table
                report["rows"][table] = f"unreadable ({exc})"
        report["missing_tables"] = [table for table in TABLES_TO_COUNT if table not in names]
        # ``PRAGMA user_version`` is 0 on every database this platform writes: the schema level lives
        # in ``meta('schema_version')`` instead (``lexbrief/storage/schema.py``). Both are reported
        # because a reader who knows SQLite will look at the first, and the number that means
        # something here is the second -- which is still a coarse one. Phase 6 and Phase 7 added
        # ``publications`` and ``analytics_observations`` without raising it, so a copy from before
        # them answers ``5`` too. That is why the drill compares table names and not the marker.
        if "meta" in names:
            try:
                row = connection.execute(
                    "SELECT value FROM meta WHERE key = 'schema_version'"
                ).fetchone()
                report["schema_version"] = str(row[0]) if row else ""
            except sqlite3.Error:
                report["schema_version"] = ""
    except sqlite3.Error as exc:
        report["ok"] = False
        report["error"] = f"not an openable SQLite database: {exc}"
    finally:
        if connection is not None:
            try:
                connection.close()
            except sqlite3.Error:
                pass
        if discard is not None:
            discard()
    return report


# -- restore ----------------------------------------------------------------------


def live_open_state(settings: Settings) -> dict[str, Any]:
    """What the sidecar files beside the live database say about it right now.

    Reading only, always. A non-empty ``-wal`` proves the database was open recently; it does not
    prove anybody still holds it, because a process that dies or is killed leaves the log behind.
    Turning that into a yes needs a lock probe, and a probe opens the database write-capable, which
    can make SQLite fold the log into the main file on the last close -- a modification, and exactly
    what a status check must not do. So the description is printed here and the question is asked by
    :func:`_live_is_busy`, at the point where the file is about to be replaced anyway.
    """
    live = Path(settings.database_file)
    state: dict[str, Any] = {"database": str(live), "wal_bytes": 0, "shm_bytes": 0, "note": ""}
    for key, suffix in (("wal_bytes", "-wal"), ("shm_bytes", "-shm")):
        sidecar = Path(str(live) + suffix)
        if sidecar.is_file():
            state[key] = max(0, _size(sidecar))
    if state["wal_bytes"]:
        state["note"] = (
            f"{live.name}-wal holds {state['wal_bytes']:,} bytes: something has had this database "
            "open in the last few minutes. A restore proves nobody holds it before it swaps, and "
            "refuses if the panel or a run does."
        )
    return state


def _live_is_busy(settings: Settings, *, probe: bool = True) -> str:
    """Why the live database cannot be swapped right now, or ``""`` when it can.

    The failure being avoided is quiet and total: the restore lands, an open connection keeps
    writing to the file it already had, and the next process reads a database with a foreign
    write-ahead log applied to it. So a written-to ``-wal`` is the trigger and a lock probe is the
    verdict: ``BEGIN IMMEDIATE`` on a database somebody else is writing to fails with *"database is
    locked"* within a tenth of a second, and succeeds on one whose log is a leftover from a run that
    ended. Only the first is refused.

    ``probe=False`` stops at the trigger, for a dry run: opening the live database write-capable can
    make SQLite fold its log in on the last close, and a plan that only reads should not do that.
    """
    state = live_open_state(settings)
    if not state["wal_bytes"] and not state["shm_bytes"]:
        return ""
    if not probe:
        return ""
    live = Path(settings.database_file)
    locked = False
    detail = ""
    try:
        probe_connection = sqlite3.connect(str(live), timeout=0.1, isolation_level=None)
    except sqlite3.Error as exc:
        return f"{live.name} cannot even be opened to check it: {exc}"
    try:
        try:
            probe_connection.execute("BEGIN IMMEDIATE")
            probe_connection.execute("ROLLBACK")
        except sqlite3.Error as exc:
            locked = True
            detail = str(exc)
    finally:
        try:
            probe_connection.close()
        except sqlite3.Error:
            pass
    if locked:
        return (
            f"{live.name}-wal holds {state['wal_bytes']:,} bytes and the database answers "
            f'"database is locked" ({detail}): the panel or a run has it open now. Stop it '
            "(Ctrl+C in the panel window, or wait for the journalist pass to finish) and restore "
            "again."
        )
    return ""


def restore(
    settings: Settings,
    *,
    source: str | Path = "",
    apply: bool = False,
    reason: str = "manual",
) -> dict[str, Any]:
    """Plan, and with ``apply`` carry out, a restore of ``source`` over the live database.

    With no ``source`` the newest rotating copy is used, because that is the one the rotation kept
    on purpose. A hand-named file has to be asked for by name: picking the newest thing in the
    directory would happily restore a verification leftover over a production database.

    The order is the safety. Back the live file up and check that backup; check the source; write
    the restored copy to a sibling path and check *that*; only then move files, keeping the
    database it replaced. Every refusal returns a reason instead of raising, so the CLI can print
    the step to take and exit non-zero without a traceback.
    """
    live = Path(settings.database_file)
    rows = copy_backups(settings)
    chosen: Path | None = None
    if str(source or "").strip():
        candidate = Path(str(source))
        if not candidate.is_absolute():
            candidate = Path(settings.backups_root) / candidate
        chosen = candidate
    elif rows:
        rotating = [row for row in rows if row["subject_to_rotation"]]
        if rotating:
            chosen = Path(rotating[0]["path"])

    plan: dict[str, Any] = {
        "action": "restore",
        "requested_at": _now(),
        "apply": bool(apply),
        "live_database": str(live),
        "source": str(chosen) if chosen else "",
        "reason": str(reason or "manual"),
        "refusals": [],
        "steps": [],
        "notes": [],
        "kept_previous": "",
        "performed": False,
        "ok": False,
    }
    if chosen is None:
        plan["refusals"].append(
            "no copy to restore: "
            + (
                f"{Path(settings.backups_root)} holds no lexbrief-*.db. Take one with "
                "`scripts\\publish.cmd backup`, or name a file with --from."
            )
            if not rows
            else f"{Path(settings.backups_root)} holds only hand-named files; name one with --from."
        )
        return plan
    if not chosen.is_file():
        plan["refusals"].append(f"{chosen} does not exist")
        return plan

    busy = _live_is_busy(settings, probe=bool(apply))
    if busy:
        plan["refusals"].append(busy)
    open_state = live_open_state(settings)
    if open_state["note"]:
        plan["notes"].append(open_state["note"])
    if _size(chosen) <= 0:
        plan["refusals"].append(f"{chosen.name} is an empty file, not a database")

    source_report = inspect_copy(chosen)
    plan["steps"].append(
        {"step": "inspect source", "path": str(chosen), "report": source_report}
    )
    if not source_report["ok"]:
        plan["refusals"].append(
            f"the copy did not pass quick_check"
            + (f": {source_report['error']}" if source_report["error"] else "")
        )
    if plan["refusals"]:
        # Before the safety copy, not after it. A restore that is going to refuse should not spend one
        # of the ``KEEP`` rotation slots, because the refused attempt would then push out the oldest
        # real backup and the folder would look younger than the recovery it can offer.
        return plan
    if live.is_file():
        plan["steps"].append(
            {
                "step": "safety copy of live",
                "path": "",
                "verified": None,
            }
        )
        if not apply:
            plan["steps"][-1]["path"] = (
                "a real restore calls backup_database first, then checks the copy it made"
            )
        else:
            try:
                safety = backup_database(settings, reason=f"before restore of {chosen.name}")
                plan["steps"][-1]["path"] = str(safety)
                plan["steps"][-1]["verified"] = inspect_copy(safety)["ok"]
            except (OSError, sqlite3.Error) as exc:
                plan["refusals"].append(
                    f"the live database could not be copied first: {exc}. Nothing was restored."
                )
    else:
        plan["steps"].append(
            {
                "step": "no live database",
                "path": str(live),
                "detail": "restoring into an empty slot",
            }
        )

    if plan["refusals"]:
        return plan
    if not apply:
        plan["steps"].append(
            {
                "step": "would write",
                "path": f"{live} <- {chosen.name}",
                "detail": f"the database it replaces is kept as {live.name}.before-restore-<stamp>",
                "rows": source_report["rows"],
            }
        )
        # ``ok`` answers "is anything in the way", ``performed`` answers "did files move". A dry run
        # with a clear plan is a success; a caller that wants to know whether the database changed has
        # to ask the second question, which is the one a traceback would otherwise have to answer.
        plan["ok"] = True
        return plan

    staging = Path(f"{live}.restoring-{_stamp()}")
    try:
        reader, how, release = _open_for_reading(chosen, timeout=30.0)
        plan["source_read"] = how
        try:
            target_connection = sqlite3.connect(str(staging))
            try:
                reader.backup(target_connection)
            finally:
                target_connection.close()
        finally:
            reader.close()
            release()
        staging_report = inspect_copy(staging)
        plan["steps"].append(
            {"step": "write and check the staging copy", "path": str(staging), "report": staging_report}
        )
        if not staging_report["ok"]:
            staging.unlink(missing_ok=True)
            plan["refusals"].append(
                "the restored copy did not pass quick_check after being written; the live "
                "database was not touched"
            )
            return plan
    except (OSError, sqlite3.Error) as exc:
        staging.unlink(missing_ok=True)
        plan["refusals"].append(f"could not build the restored database: {exc}")
        return plan

    kept = ""
    try:
        if live.is_file():
            kept = f"{live}.before-restore-{_stamp()}"
            os.replace(live, kept)
            for suffix in ("-wal", "-shm"):
                stale = Path(str(live) + suffix)
                if stale.exists():
                    # Left behind with the old main file. Renamed rather than deleted so a restore
                    # is never the operation that destroys the last trace of what was there.
                    os.replace(stale, f"{kept}{suffix}")
        os.replace(staging, live)
    except OSError as exc:
        staging.unlink(missing_ok=True)
        plan["refusals"].append(
            f"the files could not be moved into place: {exc.strerror or exc}. "
            + (f"The live database is still at {kept}." if kept else "Nothing was replaced.")
        )
        return plan

    plan["kept_previous"] = kept
    plan["performed"] = True
    plan["ok"] = True
    plan["restored_from"] = source_report
    plan["live_after"] = {"path": str(live), "size": _size(live), "sha256": _sha256(live)}
    return plan


# -- the drill: prove a copy restores without touching anything ------------------


def rehearse(
    settings: Settings,
    *,
    source: str | Path = "",
    keep_workspace: bool = False,
) -> dict[str, Any]:
    """Restore a copy into a throwaway file and use it, leaving the live database alone.

    This is the difference between "there are fourteen .db files" and "this site can be brought
    back". It runs the same steps :func:`restore` runs -- read the copy, rebuild it with the online
    backup API, check it -- but the target is a temporary file, so nothing on the live path can be
    harmed while proving the route works.

    The proof is not just ``quick_check``. The rebuilt file is opened through
    :func:`lexbrief.storage.repo.connect`, which runs the real schema initialisation, and two of the
    panel's own counts are read out of it. A backup that opens, migrates and answers is a backup. A
    backup whose row counts differ from what the owner remembers is a *different Tuesday*, which is
    the other half of what this reports.

    The live database is only ever opened read-only, to print the delta beside the copy's numbers.
    """
    import shutil
    import tempfile

    from lexbrief.storage.repo import Repository, connect  # local: repo pulls in the pipeline

    rows = copy_backups(settings)
    live = Path(settings.database_file)
    chosen: Path | None = None
    if str(source or "").strip():
        candidate = Path(str(source))
        if not candidate.is_absolute():
            candidate = Path(settings.backups_root) / candidate
        chosen = candidate
    elif rows:
        rotating = [row for row in rows if row["subject_to_rotation"]]
        chosen = Path(rotating[0]["path"]) if rotating else Path(rows[0]["path"])

    report: dict[str, Any] = {
        "action": "drill",
        "started_at": _now(),
        "source": str(chosen) if chosen else "",
        "refusals": [],
        "copy": None,
        "rebuilt": None,
        "live": None,
        "deltas": {},
        "app_reads": {},
        "source_read": "",
        "workspace": "",
        "ok": False,
    }
    if chosen is None or not chosen.is_file():
        report["refusals"].append(
            f"nothing to drill: {Path(settings.backups_root)} holds no restorable copy"
        )
        return report
    report["copy"] = inspect_copy(chosen)
    if not report["copy"]["ok"]:
        # The reason, not just the verdict: "not readable" and "file is not a database" send an owner
        # to two completely different next steps.
        report["refusals"].append(
            "the chosen copy is not a readable database"
            + (f": {report['copy']['error']}" if report["copy"]["error"] else "")
            + "; pick another with --from"
        )
        return report

    workdir = Path(tempfile.mkdtemp(prefix="lexbrief-drill-"))
    report["workspace"] = str(workdir)
    rebuilt = workdir / "restored.db"
    try:
        try:
            reader, how, release = _open_for_reading(chosen, timeout=30.0)
            report["source_read"] = how
            try:
                writer = sqlite3.connect(str(rebuilt))
                try:
                    reader.backup(writer)
                finally:
                    writer.close()
            finally:
                reader.close()
                release()
        except (OSError, sqlite3.Error) as exc:
            report["refusals"].append(f"the copy could not be rebuilt: {exc}")
            return report
        report["rebuilt"] = inspect_copy(rebuilt)
        if not report["rebuilt"]["ok"]:
            report["refusals"].append("the rebuilt file failed quick_check: the copy is not restorable")
            return report

        # The app itself reads it. ``connect`` creates the parent and runs the schema, so a backup
        # taken before a later phase's tables existed still comes up -- that is the migration path
        # a real restore would take, exercised here instead of discovered there.
        connection = connect(rebuilt)
        try:
            repo = Repository(connection)
            for name, read in (
                ("pending events", repo.pending_event_count),
                ("pending publications", repo.pending_publication_count),
            ):
                try:
                    report["app_reads"][name] = read()
                except Exception as exc:  # noqa: BLE001 - a drill reports, it never propagates
                    report["app_reads"][name] = f"unreadable ({type(exc).__name__}: {exc})"
        finally:
            connection.close()

        if live.is_file():
            report["live"] = inspect_copy(live)
            for table, count in report["rebuilt"]["rows"].items():
                other = report["live"]["rows"].get(table)
                if isinstance(count, int) and isinstance(other, int):
                    report["deltas"][table] = count - other
        report["ok"] = True
    finally:
        if keep_workspace:
            report["kept"] = str(rebuilt)
        else:
            shutil.rmtree(workdir, ignore_errors=True)
            report["workspace"] = ""
        report["record"] = _write_drill_record(settings, report)
    return report


def _drill_lines(report: dict[str, Any]) -> list[str]:
    """The drill as text: what was restored, what answered, and what the app read out of it.

    Written by a drill and parsed by :func:`last_drill`, so the values are kept flat. No secret can
    appear here -- the file names a database copy and its row counts, nothing else.
    """
    copy = report.get("copy") or {}
    rebuilt = report.get("rebuilt") or {}
    rows = rebuilt.get("rows") or {}
    deltas = report.get("deltas") or {}
    return [
        f"drilled_at: {report.get('started_at', '')}",
        f"ok: {'yes' if report.get('ok') else 'no'}",
        f"source: {report.get('source', '')}",
        f"source_sha256: {copy.get('sha256', '')}",
        f"quick_check: {rebuilt.get('integrity', '')}",
        f"tables: {rebuilt.get('tables', 0)}",
        f"schema_version: {rebuilt.get('schema_version', '')}",
        f"missing_tables: {', '.join(rebuilt.get('missing_tables') or []) or 'none'}",
        f"rows: {', '.join(f'{name}={count}' for name, count in rows.items()) or 'none'}",
        f"deltas_vs_live: {', '.join(f'{name}={value}' for name, value in deltas.items()) or 'none'}",
        f"app_reads: {', '.join(f'{k}={v}' for k, v in (report.get('app_reads') or {}).items()) or 'none'}",
        f"refusals: { '; '.join(report.get('refusals') or []) or 'none'}",
    ]


def _write_drill_record(settings: Settings, report: dict[str, Any]) -> str:
    """Leave the drill's proof behind, and say where it went (``""`` when nothing could)."""
    directory = Path(settings.backups_root)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / DRILL_RECORD
        target.write_text("\n".join(_drill_lines(report)) + "\n", encoding="utf-8")
    except OSError:
        return ""
    return str(target)


def last_drill(settings: Settings) -> dict[str, Any] | None:
    """The most recent drill on record, or ``None`` when this install has never run one.

    ``status`` asks for this because the honest answer to "do you have backups?" is not a file count.
    A folder of fourteen copies whose restore path has never been exercised is a folder of fourteen
    files, and the difference only shows up on the day one is needed.
    """
    path = Path(settings.backups_root) / DRILL_RECORD
    if not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {"path": str(path), "error": "unreadable"}
    fields: dict[str, Any] = {}
    for line in text.splitlines():
        key, _, value = line.partition(":")
        if _:
            fields[key.strip()] = value.strip()
    stat = path.stat()
    fields["path"] = str(path)
    fields["modified_at"] = datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(
        timespec="seconds"
    )
    fields["age_seconds"] = max(
        0, int(datetime.now(timezone.utc).timestamp() - stat.st_mtime)
    )
    fields["ok"] = fields.get("ok") == "yes"
    return fields


# -- the credentials, which the database backup never contained -------------------


def _admin_files(settings: Settings) -> list[Path]:
    root = Path(settings.admin_root)
    if not root.is_dir():
        return []
    return sorted(item for item in root.glob("*.json") if item.is_file())


def snapshot_credentials(
    settings: Settings,
    *,
    target: str | Path,
    apply: bool = False,
    acknowledge_cloud: bool = False,
    allow_same_folder: bool = False,
) -> dict[str, Any]:
    """Copy the credential files somewhere else, and say what that somewhere else means.

    ``admin.json`` is the file this is for. ``login_state.json`` and ``totp_seen.json`` travel with
    it because a restored secret plus a discarded replay record is a replay window, and the two are
    cheap to keep together.

    Three refusals, in the order an owner will meet them:

    * a target inside ``data`` is refused, because it is the same folder the copy is meant to
      survive -- unless ``allow_same_folder`` says the point is only a second copy on this disk;
    * a target whose path runs through a cloud-synced folder is refused unless
      ``acknowledge_cloud`` is set, because that puts an authenticator seed on the account that
      syncs it. That may well be what you want: it is the reason a phone can still produce codes.
      It is not a decision this module makes quietly;
    * a target the process cannot create or write is refused with the OS's own words, and nothing
      already in it is disturbed.

    Files land through :func:`lexbrief.privatefile.write_private`, so a bundle on a shared volume
    is owner-only on the volume that holds it. The manifest carries each file's SHA256 so
    :func:`verify_snapshot` can answer the question a backup always deserves.
    """
    destination = Path(str(target))
    source_dir = Path(settings.admin_root)
    plan: dict[str, Any] = {
        "action": "snapshot credentials",
        "requested_at": _now(),
        "apply": bool(apply),
        "source_directory": str(source_dir),
        "target": str(destination),
        "refusals": [],
        "warnings": [],
        "files": [],
        "steps": [],
        "manifest": "",
        "performed": False,
        "ok": False,
    }
    if not str(target or "").strip():
        plan["refusals"].append(
            "no target given. Point --to at a folder that is not this one: a second drive, a "
            "password manager's file attach, or an encrypted container."
        )
        return plan
    files = _admin_files(settings)
    if not files:
        plan["refusals"].append(f"{source_dir} holds no credential file to copy")
        return plan
    plan["files"] = [{"name": item.name, "size": _size(item), "sha256": _sha256(item)} for item in files]

    data_root = Path(settings.data_root).resolve()
    try:
        resolved = destination.resolve()
    except OSError as exc:
        plan["refusals"].append(f"that target path cannot be resolved: {exc}")
        return plan
    if destination.exists() and not destination.is_dir():
        plan["refusals"].append(f"{destination} exists and is not a directory")
        return plan
    try:
        inside = resolved == data_root or data_root in resolved.parents
    except OSError:
        inside = False
    if inside and not allow_same_folder:
        plan["refusals"].append(
            f"{resolved} is inside the data directory this copy is supposed to survive. "
            "A second copy of admin.json in the same folder is not a backup; use --inside-data "
            "only if you want a spare on this disk and know it goes when the disk goes."
        )
    lowered = str(resolved).lower()
    hit = next((marker for marker in SYNC_MARKERS if marker in lowered), "")
    if hit:
        plan["warnings"].append(
            f"{'/'.join(Path(resolved).parts[:2])} looks like a {hit} folder: whatever lands here "
            "is uploaded to the account that syncs it, including the authenticator secret. If that "
            "is the intent -- a phone that can still produce codes -- add --cloud-acknowledged."
        )
        if not acknowledge_cloud:
            plan["refusals"].append(f"a {hit}-synced target needs --cloud-acknowledged")

    same_volume = ""
    try:
        same_volume = os.path.splitdrive(str(resolved))[0].upper() == os.path.splitdrive(
            str(data_root)
        )[0].upper()
    except (OSError, ValueError):
        pass
    if same_volume:
        plan["warnings"].append(
            "same volume as the live data: this survives a deleted or corrupted file, not a dead "
            "disk or a stolen laptop. Another drive, or a phone's password manager, is the copy "
            "that survives the reason you are asking."
        )

    if plan["refusals"]:
        return plan
    if not apply:
        plan["steps"] = [{"step": "would write", "path": str(resolved / item.name)} for item in files]
        plan["ok"] = True
        return plan

    try:
        resolved.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        plan["refusals"].append(f"the target could not be created: {exc.strerror or exc}")
        return plan

    written: list[dict[str, Any]] = []
    manifest = resolved / "lexbrief-credentials.txt"
    try:
        for item in files:
            text = item.read_text(encoding="utf-8")
            state = privatefile.write_private(resolved / item.name, text)
            written.append(
                {
                    "name": item.name,
                    "bytes": len(text.encode("utf-8")),
                    "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    "access": state,
                }
            )
    except (OSError, UnicodeError) as exc:
        plan["refusals"].append(f"a copy failed partway: {exc}. Written so far: {written}")
        plan["performed"] = bool(written)
        return plan

    body = (
        "LexBrief credential snapshot\n"
        f"taken_at: {_now()}\n"
        f"source: {source_dir}\n"
        "restore: put admin.json back at data\\admin\\admin.json and run scripts\\admin.cmd protect\n"
        "warning: admin.json holds a TOTP seed. Anyone holding this folder can sign in.\n"
        + "".join(f"{row['name']} sha256={row['sha256']} {row['bytes']} bytes\n" for row in written)
    )
    try:
        privatefile.write_private(manifest, body)
    except OSError as exc:
        plan["refusals"].append(f"the copies are written but the manifest is not: {exc}")
        plan["written"] = written
        plan["performed"] = True
        return plan

    plan["written"] = written
    plan["manifest"] = str(manifest)
    plan["performed"] = True
    plan["ok"] = all(privatefile.is_protected(row["access"]) for row in written)
    if not plan["ok"]:
        plan["warnings"].append(
            "a copy is not owner-only on the volume it landed on. Some network and FAT-formatted "
            "targets have no NTFS access lists; that folder is then the protection, and it is not "
            "much."
        )
    return plan


def verify_snapshot(settings: Settings, *, target: str | Path) -> dict[str, Any]:
    """Read a credential bundle back and check it against its own manifest.

    A copy that cannot be reopened is not a backup, and the only way to know is to look: parse the
    manifest, hash each file in the folder again, and report every mismatch by name. Missing and
    unexpected files are both findings -- the first means the bundle cannot restore a login, the
    second means something else lives in the folder and was not hashed by anything.
    """
    destination = Path(str(target))
    report: dict[str, Any] = {
        "action": "verify snapshot",
        "checked_at": _now(),
        "target": str(destination),
        "ok": False,
        "entries": [],
        "findings": [],
    }
    if not destination.is_dir():
        report["findings"].append("the folder is not there")
        return report
    manifest = destination / "lexbrief-credentials.txt"
    if not manifest.is_file():
        report["findings"].append("no lexbrief-credentials.txt: nothing to check the files against")
        return report
    try:
        text = manifest.read_text(encoding="utf-8")
    except OSError as exc:
        report["findings"].append(f"the manifest cannot be read: {exc.strerror or exc}")
        return report
    expected = {
        match.group("name"): match.group("digest")
        for match in re.finditer(
            r"^(?P<name>[^\s]+)\s+sha256=(?P<digest>[0-9a-f]{64})", text, flags=re.MULTILINE
        )
    }
    if not expected:
        report["findings"].append("the manifest lists no hashed file, so it proves nothing")
        return report
    present = {item.name for item in destination.glob("*.json")}
    for name, digest in expected.items():
        path = destination / name
        row: dict[str, Any] = {"name": name, "expected_sha256": digest[:16] + "…"}
        if not path.is_file():
            row["state"] = "missing"
            report["findings"].append(f"{name} is listed but not in the folder")
        else:
            actual = _sha256(path)
            row["state"] = "matches" if actual == digest else "differs"
            row["access"] = privatefile.acl_state(path)
            if actual != digest:
                report["findings"].append(f"{name} no longer hashes to what the manifest says")
        report["entries"].append(row)
    for extra in sorted(present - set(expected)):
        report["findings"].append(f"{extra} is in the folder and in no manifest")
        report["entries"].append({"name": extra, "state": "unexpected"})
    report["ok"] = not report["findings"]
    return report
