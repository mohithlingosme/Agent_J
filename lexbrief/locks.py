"""Cross-process locks stored as tiny JSON files.

A lock is created with ``O_CREAT | O_EXCL`` so two processes cannot both win the
race. The file records the owner's PID and start time, which makes a stale lock
diagnosable instead of mysterious. Locks are advisory: every LexBrief entry point
must acquire the same path before doing the guarded work.

Three paths exist, one per serialised activity:

* ``data/logs/journalist/journalist.lock`` — the whole scheduled run
* ``data/logs/scraper/controller.lock`` — any crawl
* ``data/logs/ai/generate.lock`` — any model job
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class LockHeld(RuntimeError):
    """Another process owns the lock file."""

    def __init__(
        self,
        path: Path,
        holder: dict[str, Any],
        *,
        label: str = "another run",
    ) -> None:
        self.path = path
        self.holder = holder
        super().__init__(
            f"{label} holds {path} "
            f"(pid {holder.get('pid', '?')}, "
            f"started {holder.get('started_at', 'unknown time')}); "
            "wait for it to finish, or delete the lock file if the process is gone"
        )


def read_holder(path: Path) -> dict[str, Any]:
    """Owner details, or an empty dict for an unreadable lock."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _windows_process_alive(pid: int) -> bool | None:
    import ctypes
    from ctypes import wintypes

    process_query_limited_information = 0x1000
    still_active = 259
    error_invalid_parameter = 87
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.GetExitCodeProcess.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
    if not handle:
        # 87 means no such PID; anything else (access denied) is unknown.
        return False if ctypes.get_last_error() == error_invalid_parameter else None
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return None
        return code.value == still_active
    finally:
        kernel32.CloseHandle(handle)


def process_alive(pid: int) -> bool | None:
    """Whether ``pid`` is running: True, False, or None when it cannot be checked."""
    if pid <= 0:
        return False
    if os.name == "nt":
        return _windows_process_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None
    return True


def is_stale(path: Path) -> bool:
    """True only when the lock records a PID that is verifiably gone."""
    pid = read_holder(path).get("pid")
    if not isinstance(pid, int):
        return False
    return process_alive(pid) is False


def acquire(
    path: Path,
    *,
    force: bool = False,
    reclaim_stale: bool = False,
    label: str = "another run",
) -> Path:
    """Create ``path`` or raise :class:`LockHeld`.

    ``force`` removes an existing file without checking it. ``reclaim_stale`` is
    the safer unattended option: it removes the file only when the recorded PID is
    verifiably gone, so a crashed run cannot block the schedule forever.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if not force and not (reclaim_stale and is_stale(path)):
            raise LockHeld(path, read_holder(path), label=label)
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise LockHeld(path, read_holder(path), label=label) from None
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(
            {
                "pid": os.getpid(),
                "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            },
            handle,
        )
    return path


def release(path: Path) -> None:
    """Remove the lock file; a missing file is already released."""
    try:
        path.unlink()
    except FileNotFoundError:
        pass
