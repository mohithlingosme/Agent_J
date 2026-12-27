"""Off-disk backup copy and restore drill (R2, FR-074, spec §5.7/§20.3/§26).

The local backup rotation in :mod:`lexbrief.backup` lives on the same disk as the live
database. This module copies a consistent database snapshot, an archive of the raw store
and a checksummed manifest to an off-disk destination, and proves that a clean restore
from that copy works.

Object storage adapter
----------------------
Storage sits behind :class:`LocalDirectoryBackend` — a directory named by
``LEXBRIEF_OFFSITE_ROOT`` that implements the same ``put_file`` / ``get_file`` /
``read_bytes`` / ``list_keys`` / ``delete`` calls a cloud bucket client would. **No cloud
bucket is connected and no paid plan is activated in this round**: the backend label is
``local_directory`` and every report says so, so nothing here claims durable cloud
storage it does not have. Plugging in a real object-storage client is replacing the
backend object, not rewriting the backup/verify/restore logic.

Layout under the backend root::

    lexbrief/backups/latest.json                 -> {"stamp", "manifest_key", ...}
    lexbrief/backups/<stamp>/manifest.json       -> checksums, sizes, row counts
    lexbrief/backups/<stamp>/lexbrief.db         -> SQLite online backup snapshot
    lexbrief/backups/<stamp>/raw.tar.gz          -> raw store archive

Restore always verifies sha256 against the manifest, runs ``PRAGMA quick_check`` via
:func:`lexbrief.restore.inspect_copy`, opens the copy through the real schema
initialiser and reads two repository counts — into a fresh temporary root, never over
the live database. ``restore_offsite`` refuses a non-empty target and refuses the live
database path outright.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from lexbrief import backup
from lexbrief.config import Settings
from lexbrief.restore import inspect_copy

__all__ = [
    "DEFAULT_KEEP",
    "LATEST_KEY",
    "LocalDirectoryBackend",
    "OffsiteError",
    "backup_offsite",
    "list_offsite",
    "make_backend",
    "offsite_status",
    "record_path",
    "restore_offsite",
    "run_offsite_backup_if_due",
]

DEFAULT_KEEP = 7
PREFIX = "lexbrief/backups"
LATEST_KEY = f"{PREFIX}/latest.json"
RECORD_NAME = "last_offsite.json"
MANIFEST_NAME = "manifest.json"


class OffsiteError(RuntimeError):
    """The off-disk backend refused the operation, with a short machine-readable code."""

    def __init__(self, message: str, *, code: str = "error") -> None:
        super().__init__(message)
        self.code = code


def _parse(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _stamp(now: Any = "") -> str:
    moment = _parse(now) or datetime.now(timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(1 << 20)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


# -- backend ---------------------------------------------------------------


class LocalDirectoryBackend:
    """A directory standing in for object storage (the offline R2 backend)."""

    name = "local_directory"
    object_storage = False

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()

    def _path(self, key: str) -> Path:
        clean = str(key or "").replace("\\", "/").strip("/")
        parts = clean.split("/") if clean else []
        if not clean or ".." in parts or any(part in ("", ".") for part in parts):
            raise OffsiteError(f"invalid storage key {key!r}", code="bad_key")
        target = (self.root / clean).resolve()
        if self.root != target and self.root not in target.parents:
            raise OffsiteError(f"storage key {key!r} escapes the backend root", code="bad_key")
        return target

    def put_file(self, local_path: str | Path, key: str) -> dict[str, Any]:
        """Copy one file into the backend and return its size and sha256."""
        source = Path(local_path)
        target = self._path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".part")
        digest = hashlib.sha256()
        size = 0
        try:
            with open(source, "rb") as reader, open(partial, "wb") as writer:
                while True:
                    chunk = reader.read(1 << 20)
                    if not chunk:
                        break
                    writer.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
            os.replace(partial, target)
        finally:
            try:
                partial.unlink(missing_ok=True)
            except OSError:
                pass
        return {
            "key": key,
            "size": size,
            "sha256": digest.hexdigest(),
            "backend": self.name,
        }

    def put_bytes(self, data: bytes, key: str) -> dict[str, Any]:
        target = self._path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".part")
        try:
            partial.write_bytes(data)
            os.replace(partial, target)
        finally:
            try:
                partial.unlink(missing_ok=True)
            except OSError:
                pass
        return {
            "key": key,
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "backend": self.name,
        }

    def get_file(self, key: str, dest_path: str | Path) -> dict[str, Any]:
        source = self._path(key)
        if not source.is_file():
            raise OffsiteError(f"object {key!r} is not in the backend", code="not_found")
        dest = Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
        return {"key": key, "dest": str(dest), "size": dest.stat().st_size}

    def read_bytes(self, key: str, *, max_bytes: int = 4 * 1024 * 1024) -> bytes:
        source = self._path(key)
        if not source.is_file():
            raise OffsiteError(f"object {key!r} is not in the backend", code="not_found")
        if source.stat().st_size > max_bytes:
            raise OffsiteError(f"object {key!r} is too large to read inline", code="too_large")
        return source.read_bytes()

    def exists(self, key: str) -> bool:
        try:
            return self._path(key).is_file()
        except OffsiteError:
            return False

    def list_keys(self, prefix: str = "") -> list[str]:
        clean = str(prefix or "").replace("\\", "/").strip("/")
        base = self._path(clean) if clean else self.root
        if not base.is_dir():
            return []
        keys: list[str] = []
        for path in sorted(base.rglob("*")):
            if path.is_file() and not path.name.endswith(".part"):
                keys.append(path.relative_to(self.root).as_posix())
        return keys

    def delete(self, key: str) -> bool:
        target = self._path(key)
        try:
            target.unlink()
            return True
        except FileNotFoundError:
            return False

    def prune_empty_dirs(self, keys: list[str]) -> None:
        """Remove the directories a delete left empty, so a pruned copy leaves no empty folder.

        Object storage has no directories; a local stand-in does, and an empty
        ``lexbrief/backups/<stamp>/`` directory would make a pruned copy look present in a listing.
        """
        for key in keys:
            try:
                parent = self._path(key).parent
            except OffsiteError:
                continue
            while parent != self.root and self.root in parent.parents:
                try:
                    parent.rmdir()
                except OSError:
                    break
                parent = parent.parent


def make_backend(settings: Any, backend: Any = None) -> Any:
    """Return the configured backend or raise :class:`OffsiteError` (not configured)."""
    if backend is not None:
        return backend
    root = str(getattr(settings, "offsite_root", "") or "").strip()
    if not root:
        raise OffsiteError(
            "LEXBRIEF_OFFSITE_ROOT is not set; off-disk backups are not configured",
            code="not_configured",
        )
    return LocalDirectoryBackend(root)


# -- helpers ---------------------------------------------------------------


def record_path(settings: Any) -> Path:
    return Path(settings.backups_root) / RECORD_NAME


def _write_record(settings: Any, record: dict[str, Any]) -> str:
    path = record_path(settings)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    except OSError:
        return ""
    return str(path)


def _read_record(settings: Any) -> dict[str, Any] | None:
    path = record_path(settings)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _read_manifest(backend: Any, key: str) -> dict[str, Any]:
    try:
        data = json.loads(backend.read_bytes(key).decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise OffsiteError(f"manifest {key!r} is unreadable", code="bad_manifest") from exc
    if not isinstance(data, dict):
        raise OffsiteError(f"manifest {key!r} is not an object", code="bad_manifest")
    return data


def _archive_raw(raw_root: Path, target: Path) -> dict[str, Any]:
    """Tar-gzip the raw store into ``target``; returns file and byte counts."""
    files: list[Path] = []
    if raw_root.is_dir():
        files = sorted(path for path in raw_root.rglob("*") if path.is_file())
    with tarfile.open(target, "w:gz") as archive:
        for path in files:
            archive.add(path, arcname=path.relative_to(raw_root).as_posix())
    total = sum(path.stat().st_size for path in files)
    return {"files": len(files), "bytes": total}


def _extract_raw(archive_path: Path, dest: Path) -> dict[str, Any]:
    extracted = 0
    bytes_written = 0
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive_path, "r:gz") as archive:
        for member in archive.getmembers():
            name = PurePosixPath(member.name)
            if member.issym() or member.islnk():
                raise OffsiteError(f"raw archive member {member.name!r} is a link", code="bad_archive")
            if name.is_absolute() or ".." in name.parts:
                raise OffsiteError(f"raw archive member {member.name!r} escapes the target", code="bad_archive")
            if member.isdir():
                (dest / Path(*name.parts)).mkdir(parents=True, exist_ok=True)
                continue
            if not member.isfile():
                continue
            out = dest / Path(*name.parts)
            out.parent.mkdir(parents=True, exist_ok=True)
            source = archive.extractfile(member)
            if source is None:
                continue
            with source, open(out, "wb") as writer:
                shutil.copyfileobj(source, writer)
            extracted += 1
            bytes_written += out.stat().st_size
    return {"files": extracted, "bytes": bytes_written}


# -- backup ----------------------------------------------------------------


def _prune(backend: Any, keep: int) -> list[str]:
    keep = max(1, int(keep))
    manifest_keys = sorted(
        key for key in backend.list_keys(PREFIX) if key.endswith("/" + MANIFEST_NAME)
    )
    # Keys sort oldest -> newest because the folder name is a UTC timestamp.
    old = manifest_keys[:-keep]
    removed: list[str] = []
    for manifest_key in old:
        try:
            manifest = _read_manifest(backend, manifest_key)
        except OffsiteError:
            manifest = {}
        keys = [manifest_key]
        for section in ("db", "raw"):
            key = str((manifest.get(section) or {}).get("key") or "")
            if key:
                keys.append(key)
        for key in keys:
            if backend.delete(key):
                removed.append(key)
        prune_dirs = getattr(backend, "prune_empty_dirs", None)
        if callable(prune_dirs):
            try:
                prune_dirs(keys)
            except OSError:
                pass
    return removed


def backup_offsite(
    settings: Any,
    *,
    backend: Any = None,
    now: Any = "",
    reason: str = "scheduled",
    keep: int = DEFAULT_KEEP,
) -> dict[str, Any]:
    """Snapshot the database + raw store and copy them to the off-disk backend."""
    moment = _parse(now) or datetime.now(timezone.utc)
    report: dict[str, Any] = {
        "action": "offsite backup",
        "ok": False,
        "at": moment.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "reason": str(reason or "scheduled"),
        "backend": "",
        "object_storage": False,
        "stamp": "",
        "manifest_key": "",
        "manifest": {},
        "pruned": [],
        "refusals": [],
        "record": "",
    }
    try:
        store = make_backend(settings, backend)
    except OffsiteError as exc:
        report["refusals"].append(str(exc))
        report["backend"] = "none"
        _write_record(settings, {**{k: report[k] for k in ("at", "ok", "reason", "backend", "refusals", "stamp")}})
        return report
    report["backend"] = getattr(store, "name", "custom")
    report["object_storage"] = bool(getattr(store, "object_storage", False))

    live = Path(settings.database_file)
    if not live.is_file():
        report["refusals"].append(f"live database {live} does not exist; nothing was copied")
        _write_record(settings, {**{k: report[k] for k in ("at", "ok", "reason", "backend", "object_storage", "stamp", "refusals")}})
        return report
    try:
        snapshot = backup.backup_database(settings, reason=f"offsite: {report['reason']}")
    except (OSError, sqlite3.Error) as exc:
        report["refusals"].append(f"the database snapshot failed: {exc}")
        _write_record(settings, {**{k: report[k] for k in ("at", "ok", "reason", "backend", "object_storage", "stamp", "refusals")}})
        return report
    readable, answer = backup.copy_is_readable(snapshot)
    if not readable:
        report["refusals"].append(f"the snapshot did not pass quick_check ({answer})")
        _write_record(settings, {**{k: report[k] for k in ("at", "ok", "reason", "backend", "object_storage", "stamp", "refusals")}})
        return report

    stamp = _stamp(moment)
    base = f"{PREFIX}/{stamp}"
    manifest_key = f"{base}/{MANIFEST_NAME}"
    report["stamp"] = stamp
    report["manifest_key"] = manifest_key
    try:
        db_put = store.put_file(snapshot, f"{base}/lexbrief.db")
        with tempfile.TemporaryDirectory(prefix="lexbrief-offsite-") as scratch:
            archive_path = Path(scratch) / "raw.tar.gz"
            raw_counts = _archive_raw(Path(settings.raw_root), archive_path)
            raw_put = store.put_file(archive_path, f"{base}/raw.tar.gz")
        inspected = inspect_copy(snapshot)
        manifest = {
            "version": 1,
            "stamp": stamp,
            "created_at": moment.astimezone(timezone.utc).isoformat(timespec="seconds"),
            "reason": report["reason"],
            "backend": report["backend"],
            "object_storage": report["object_storage"],
            "db": {
                "key": db_put["key"],
                "size": db_put["size"],
                "sha256": db_put["sha256"],
                "snapshot_name": snapshot.name,
            },
            "raw": {
                "key": raw_put["key"],
                "size": raw_put["size"],
                "sha256": raw_put["sha256"],
                "files": raw_counts["files"],
                "bytes": raw_counts["bytes"],
            },
            "schema_version": inspected.get("schema_version", ""),
            "tables": inspected.get("tables", 0),
            "row_counts": inspected.get("rows", {}),
        }
        manifest_put = store.put_bytes(
            json.dumps(manifest, ensure_ascii=False, sort_keys=True).encode("utf-8"),
            manifest_key,
        )
        latest = {
            "stamp": stamp,
            "manifest_key": manifest_key,
            "created_at": manifest["created_at"],
            "db_sha256": db_put["sha256"],
            "raw_sha256": raw_put["sha256"],
        }
        store.put_bytes(
            json.dumps(latest, ensure_ascii=False, sort_keys=True).encode("utf-8"),
            LATEST_KEY,
        )
        pruned = _prune(store, keep)
    except (OSError, OffsiteError) as exc:
        report["refusals"].append(f"the off-disk copy failed: {exc}")
        _write_record(settings, {**{k: report[k] for k in ("at", "ok", "reason", "backend", "object_storage", "stamp", "refusals")}})
        return report

    report["manifest"] = manifest
    report["manifest_sha256"] = manifest_put["sha256"]
    report["pruned"] = pruned
    report["ok"] = True
    report["record"] = _write_record(
        settings,
        {
            "at": report["at"],
            "ok": True,
            "reason": report["reason"],
            "backend": report["backend"],
            "object_storage": report["object_storage"],
            "stamp": stamp,
            "manifest_key": manifest_key,
            "db": {"key": db_put["key"], "size": db_put["size"], "sha256": db_put["sha256"]},
            "raw": {
                "key": raw_put["key"],
                "size": raw_put["size"],
                "sha256": raw_put["sha256"],
                "files": raw_counts["files"],
                "bytes": raw_counts["bytes"],
            },
            "pruned": len(pruned),
        },
    )
    return report


def run_offsite_backup_if_due(
    settings: Any,
    *,
    backend: Any = None,
    now: Any = "",
    max_age_hours: float = 24.0,
    reason: str = "scheduled",
    keep: int = DEFAULT_KEEP,
) -> dict[str, Any]:
    """Run the off-disk copy only when the last successful one is older than allowed."""
    moment = _parse(now) or datetime.now(timezone.utc)
    record = _read_record(settings) or {}
    last_at = _parse(record.get("at"))
    if record.get("ok") and last_at is not None:
        age_hours = (moment - last_at).total_seconds() / 3600.0
        if 0 <= age_hours < float(max_age_hours):
            return {
                "ran": False,
                "due": False,
                "last_at": record.get("at", ""),
                "age_hours": round(age_hours, 3),
                "ok": True,
                "report": None,
            }
    report = backup_offsite(settings, backend=backend, now=now, reason=reason, keep=keep)
    return {
        "ran": True,
        "due": True,
        "last_at": record.get("at", ""),
        "age_hours": None,
        "ok": bool(report.get("ok")),
        "report": report,
    }


def list_offsite(settings: Any, *, backend: Any = None) -> dict[str, Any]:
    """Manifests present in the backend, newest first (never downloads a copy)."""
    try:
        store = make_backend(settings, backend)
    except OffsiteError as exc:
        return {"ok": False, "backend": "none", "refusals": [str(exc)], "copies": []}
    copies: list[dict[str, Any]] = []
    refusals: list[str] = []
    keys = sorted(
        key for key in store.list_keys(PREFIX) if key.endswith("/" + MANIFEST_NAME)
    )
    for key in keys:
        try:
            manifest = _read_manifest(store, key)
        except OffsiteError as exc:
            refusals.append(str(exc))
            continue
        db = manifest.get("db") or {}
        raw = manifest.get("raw") or {}
        copies.append(
            {
                "stamp": manifest.get("stamp", ""),
                "created_at": manifest.get("created_at", ""),
                "manifest_key": key,
                "reason": manifest.get("reason", ""),
                "backend": manifest.get("backend", ""),
                "schema_version": manifest.get("schema_version", ""),
                "db": {"key": db.get("key", ""), "size": db.get("size", 0), "sha256": db.get("sha256", "")},
                "raw": {
                    "key": raw.get("key", ""),
                    "size": raw.get("size", 0),
                    "sha256": raw.get("sha256", ""),
                    "files": raw.get("files", 0),
                    "bytes": raw.get("bytes", 0),
                },
            }
        )
    copies.reverse()
    return {
        "ok": True,
        "backend": getattr(store, "name", "custom"),
        "object_storage": bool(getattr(store, "object_storage", False)),
        "root": str(getattr(store, "root", "")),
        "count": len(copies),
        "copies": copies,
        "refusals": refusals,
    }


# -- restore drill -----------------------------------------------------------


def restore_offsite(
    settings: Any,
    *,
    stamp: str = "latest",
    backend: Any = None,
    target_root: str | Path = "",
    keep_workspace: bool = False,
    now: Any = "",
) -> dict[str, Any]:
    """Download one off-disk copy into a clean root, verify checksums and let the app read it.

    Never touches the live database: the default target is a fresh temporary directory, a
    non-empty target is refused, and a target whose database path is the live file is refused.
    """
    report: dict[str, Any] = {
        "action": "offsite restore drill",
        "started_at": ( _parse(now) or datetime.now(timezone.utc) ).astimezone(timezone.utc).isoformat(timespec="seconds"),
        "ok": False,
        "backend": "",
        "object_storage": False,
        "stamp": "",
        "manifest_key": "",
        "manifest": {},
        "target_root": "",
        "db": {},
        "raw": {},
        "app_reads": {},
        "checks": [],
        "refusals": [],
        "note": "",
    }
    try:
        store = make_backend(settings, backend)
    except OffsiteError as exc:
        report["refusals"].append(str(exc))
        report["backend"] = "none"
        return report
    report["backend"] = getattr(store, "name", "custom")
    report["object_storage"] = bool(getattr(store, "object_storage", False))

    wanted = str(stamp or "latest").strip()
    manifest_key = ""
    try:
        if wanted in ("", "latest"):
            latest = json.loads(store.read_bytes(LATEST_KEY).decode("utf-8"))
            manifest_key = str(latest.get("manifest_key") or "")
            if not manifest_key:
                raise OffsiteError("latest.json has no manifest_key", code="bad_manifest")
        else:
            manifest_key = f"{PREFIX}/{wanted}/{MANIFEST_NAME}"
        manifest = _read_manifest(store, manifest_key)
    except (OffsiteError, ValueError, UnicodeDecodeError) as exc:
        report["refusals"].append(f"no usable off-disk copy: {exc}")
        return report
    report["manifest_key"] = manifest_key
    report["stamp"] = str(manifest.get("stamp") or "")
    report["manifest"] = manifest
    db_meta = manifest.get("db") or {}
    raw_meta = manifest.get("raw") or {}
    if not db_meta.get("key") or not raw_meta.get("key"):
        report["refusals"].append("the manifest does not name both a database and a raw archive")
        return report

    live = Path(settings.database_file).resolve()
    clean_temp = not str(target_root or "").strip()
    if clean_temp:
        root = Path(tempfile.mkdtemp(prefix="lexbrief-offsite-restore-"))
    else:
        root = Path(str(target_root)).expanduser().resolve()
        if root.exists():
            if not root.is_dir():
                report["refusals"].append(f"target root {root} is not a directory")
                return report
            if any(root.iterdir()):
                report["refusals"].append(f"target root {root} is not empty; choose a clean root")
                return report
        else:
            root.mkdir(parents=True, exist_ok=True)
    report["target_root"] = str(root)
    db_dest = root / "lexbrief.db"
    raw_dest = root / "raw.tar.gz"
    if db_dest.resolve() == live:
        report["refusals"].append("refusing to restore over the live database")
        return report

    def _cleanup(*, force: bool = False) -> None:
        if clean_temp and (force or not keep_workspace):
            shutil.rmtree(root, ignore_errors=True)
            report["target_root"] = ""

    try:
        store.get_file(str(db_meta["key"]), db_dest)
        got_sha = _sha256(db_dest)
        report["checks"].append(
            {
                "check": "database sha256 matches manifest",
                "ok": got_sha == str(db_meta.get("sha256") or ""),
                "expected": str(db_meta.get("sha256") or ""),
                "actual": got_sha,
            }
        )
        if got_sha != str(db_meta.get("sha256") or ""):
            report["refusals"].append("the downloaded database does not match its manifest sha256")
            return report
        store.get_file(str(raw_meta["key"]), raw_dest)
        raw_sha = _sha256(raw_dest)
        report["checks"].append(
            {
                "check": "raw archive sha256 matches manifest",
                "ok": raw_sha == str(raw_meta.get("sha256") or ""),
                "expected": str(raw_meta.get("sha256") or ""),
                "actual": raw_sha,
            }
        )
        if raw_sha != str(raw_meta.get("sha256") or ""):
            report["refusals"].append("the downloaded raw archive does not match its manifest sha256")
            return report

        inspected = inspect_copy(db_dest)
        report["db"] = {
            "path": str(db_dest),
            "size": inspected.get("size", 0),
            "sha256": inspected.get("sha256", ""),
            "ok": inspected.get("ok", False),
            "integrity": inspected.get("integrity", ""),
            "tables": inspected.get("tables", 0),
            "schema_version": inspected.get("schema_version", ""),
            "rows": inspected.get("rows", {}),
            "missing_tables": inspected.get("missing_tables", []),
        }
        report["checks"].append(
            {"check": "quick_check on restored database", "ok": bool(inspected.get("ok"))}
        )
        if not inspected.get("ok"):
            report["refusals"].append(
                "the restored database failed quick_check"
                + (f": {inspected.get('error')}" if inspected.get("error") else "")
            )
            return report

        from lexbrief.storage.repo import Repository, connect  # local import, like restore.rehearse

        connection = connect(db_dest)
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

        raw_dir = root / "raw"
        extracted = _extract_raw(raw_dest, raw_dir)
        report["raw"] = {
            "path": str(raw_dir),
            "archive_size": raw_dest.stat().st_size,
            "archive_sha256": raw_sha,
            "files": extracted["files"],
            "bytes": extracted["bytes"],
            "expected_files": int(raw_meta.get("files") or 0),
            "expected_bytes": int(raw_meta.get("bytes") or 0),
        }
        files_match = extracted["files"] == int(raw_meta.get("files") or 0)
        bytes_match = extracted["bytes"] == int(raw_meta.get("bytes") or 0)
        report["checks"].append(
            {"check": "raw archive file count matches manifest", "ok": files_match}
        )
        report["checks"].append(
            {"check": "raw archive byte count matches manifest", "ok": bytes_match}
        )
        if not files_match or not bytes_match:
            report["refusals"].append("the extracted raw store does not match the manifest counts")
            return report
        report["ok"] = True
        report["note"] = (
            "restored into a clean temporary root; the live database was never opened"
            if clean_temp
            else "restored into the chosen empty root; the live database was never opened"
        )
        return report
    except (OSError, sqlite3.Error, OffsiteError, tarfile.TarError) as exc:
        report["refusals"].append(f"the restore drill failed: {exc}")
        return report
    finally:
        if not report["ok"]:
            # A failed drill never leaves a half-restored temporary root behind, even when the
            # caller asked to keep the workspace for inspection: the root is not a usable copy.
            _cleanup(force=True)
        elif clean_temp and not keep_workspace:
            _cleanup()


def offsite_status(settings: Any, *, backend: Any = None) -> dict[str, Any]:
    """Health view: configured backend, last off-disk backup record and copy count."""
    configured = bool(str(getattr(settings, "offsite_root", "") or "").strip())
    record = _read_record(settings) or {}
    status: dict[str, Any] = {
        "configured": configured,
        "backend": "local_directory" if configured else "none",
        "object_storage": False,
        "root": str(getattr(settings, "offsite_root", "") or ""),
        "last_ok": bool(record.get("ok")),
        "last_at": str(record.get("at") or ""),
        "last_stamp": str(record.get("stamp") or ""),
        "last_refusals": record.get("refusals") or [],
        "copies": 0,
        "note": (
            "local directory stand-in for object storage; no cloud bucket is connected "
            "and no paid plan is activated"
        ),
    }
    if configured:
        listing = list_offsite(settings, backend=backend)
        status["copies"] = int(listing.get("count") or 0)
        status["refusals"] = listing.get("refusals") or []
    return status


# -- command line ------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m lexbrief.offsite",
        description="Off-disk backup copy and restore drill (R2).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    backup_cmd = sub.add_parser("backup", help="copy the database and raw store off-disk")
    backup_cmd.add_argument("--if-due", action="store_true", help="only when the last copy is older than --max-age-hours")
    backup_cmd.add_argument("--max-age-hours", type=float, default=24.0)
    backup_cmd.add_argument("--reason", default="scheduled")
    backup_cmd.add_argument("--keep", type=int, default=DEFAULT_KEEP)
    backup_cmd.add_argument("--json", action="store_true")

    sub.add_parser("list", help="list off-disk copies").add_argument("--json", action="store_true")

    restore_cmd = sub.add_parser("restore", help="restore a copy into a clean root and verify it")
    restore_cmd.add_argument("--stamp", default="latest")
    restore_cmd.add_argument("--target", default="", help="empty directory to restore into (default: fresh temp root)")
    restore_cmd.add_argument("--keep", action="store_true", help="keep the temporary root after the drill")
    restore_cmd.add_argument("--json", action="store_true")

    sub.add_parser("status", help="show the off-disk backup status").add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    settings = Settings.from_env()

    if args.command == "backup":
        if args.if_due:
            result: dict[str, Any] = run_offsite_backup_if_due(
                settings,
                max_age_hours=args.max_age_hours,
                reason=args.reason,
                keep=args.keep,
            )
            ok = bool(result.get("ok"))
        else:
            result = backup_offsite(settings, reason=args.reason, keep=args.keep)
            ok = bool(result.get("ok"))
    elif args.command == "list":
        result = list_offsite(settings)
        ok = bool(result.get("ok"))
    elif args.command == "restore":
        result = restore_offsite(
            settings, stamp=args.stamp, target_root=args.target, keep_workspace=args.keep
        )
        ok = bool(result.get("ok"))
    else:
        result = offsite_status(settings)
        ok = True

    if args.json:
        print(json.dumps(result, ensure_ascii=False, default=str))
    else:
        print(f"offsite {args.command}: {'ok' if ok else 'failed'}")
        if isinstance(result, dict):
            for refusal in result.get("refusals") or []:
                print(f"  refused: {refusal}")
            if args.command == "backup" and result.get("ok"):
                manifest = result.get("manifest") or {}
                print(
                    f"  stamp={result.get('stamp', '')} backend={result.get('backend', '')} "
                    f"db={((manifest.get('db') or {}).get('size', 0))} bytes "
                    f"raw={((manifest.get('raw') or {}).get('files', 0))} files"
                )
            if args.command == "list":
                for copy in result.get("copies") or []:
                    print(f"  {copy.get('stamp')} {copy.get('created_at')} {copy.get('schema_version')}")
            if args.command == "restore" and result.get("ok"):
                print(
                    f"  restored stamp={result.get('stamp', '')} into {result.get('target_root', '')} "
                    f"rows={len((result.get('db') or {}).get('rows') or {})}"
                )
    return 0 if ok else 1


if __name__ == "__main__":  # pragma: no cover - exercised through main()
    raise SystemExit(main(sys.argv[1:]))
