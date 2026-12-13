"""Cross-process locks stored as tiny JSON files.

A lock is created with ``O_CREAT | O_EXCL`` so two processes cannot both win the
race. The file records the owner's PID, its UTC start time, the exact process
creation timestamp and the executable path, which makes a stale lock diagnosable
instead of mysterious. Locks are advisory: every LexBrief entry point must acquire
the same path before doing the guarded work.

Why the creation timestamp matters: a PID alone is not an identity. Windows recycles
PIDs, so a lock left behind by a crashed run can later name a completely unrelated
live process and look held forever. Comparing the recorded creation time against the
live process settles it.

Three paths exist, one per serialised activity:

* ``data/logs/journalist/journalist.lock`` — the whole scheduled run
* ``data/logs/scraper/controller.lock`` — any crawl
* ``data/logs/ai/generate.lock`` — any model job
"""

from __future__ import annotations

import json
import os
import sys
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
        details = (
            f"pid {holder.get('pid', '?')}, "
            f"started {holder.get('started_at', 'unknown time')}"
        )
        exe = holder.get("exe")
        if exe:
            details += f", {exe}"
        super().__init__(
            f"{label} holds {path} ({details}); "
            "wait for it to finish, or delete the lock file if that process is gone"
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


def _process_creation_time(pid: int) -> int | None:
    """Process creation time in 100 ns ticks since 1601, or None if unreadable.

    This value is fixed for the life of a process and cannot be reused with the PID,
    which makes it the identity check that PID alone cannot provide.
    """
    if pid <= 0:
        return None
    if os.name != "nt":
        try:
            fields = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split()
        except (OSError, ValueError):
            return None
        try:
            return int(fields[19])  # starttime, in clock ticks since boot
        except IndexError:
            return None
    import ctypes
    from ctypes import wintypes

    process_query_limited_information = 0x1000
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    filetime = ctypes.POINTER(wintypes.FILETIME)
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE, filetime, filetime, filetime, filetime]
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
    if not handle:
        return None
    try:
        creation = wintypes.FILETIME()
        exit_time = wintypes.FILETIME()
        kernel_time = wintypes.FILETIME()
        user_time = wintypes.FILETIME()
        if not kernel32.GetProcessTimes(
            handle,
            ctypes.byref(creation),
            ctypes.byref(exit_time),
            ctypes.byref(kernel_time),
            ctypes.byref(user_time),
        ):
            return None
        return (int(creation.dwHighDateTime) << 32) | int(creation.dwLowDateTime)
    finally:
        kernel32.CloseHandle(handle)


def own_identity() -> dict[str, Any]:
    """What a lock written by this process should record."""
    return {
        "pid": os.getpid(),
        "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "process_start": _process_creation_time(os.getpid()),
        "exe": Path(sys.executable).name if sys.executable else "",
    }


def _process_image_name(pid: int) -> str | None:
    """Executable base name of ``pid``, or None when it cannot be read."""
    if pid <= 0 or os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    process_query_limited_information = 0x1000
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
    if not handle:
        return None
    try:
        buffer = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buffer))
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return None
        return Path(buffer.value).name.lower()
    finally:
        kernel32.CloseHandle(handle)


def is_stale(path: Path) -> bool:
    """True when the lock's recorded owner is verifiably not the process it names.

    Either the PID is gone, or the live process with that PID was created at a
    different time than the lock records — which means Windows handed the recycled PID
    to somebody else and nobody is holding this lock. Anything that cannot be verified
    is treated as still held, so a lock is never reclaimed on a guess.

    Locks written before the creation timestamp existed are checked the same way
    against the live process's executable name: a LexBrief lock names a Python
    interpreter, so a PID now owned by some other program cannot be its holder.
    """
    holder = read_holder(path)
    pid = holder.get("pid")
    if not isinstance(pid, int):
        return False
    alive = process_alive(pid)
    if alive is False:
        return True
    if alive is None:
        return False
    recorded = holder.get("process_start")
    if isinstance(recorded, int):
        actual = _process_creation_time(pid)
        return actual is not None and actual != recorded

    live_image = _process_image_name(pid)
    if live_image is None:
        return False
    expected = str(holder.get("exe") or "python.exe").lower()
    return live_image != expected


def acquire(
    path: Path,
    *,
    force: bool = False,
    reclaim_stale: bool = False,
    label: str = "another run",
) -> Path:
    """Create ``path`` or raise :class:`LockHeld`.

    ``force`` removes an existing file without checking it. ``reclaim_stale`` is
    the safer unattended option: it removes the file only when the recorded owner is
    verifiably dead or the PID has been recycled, so a crashed run cannot block the
    schedule forever.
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
        json.dump(own_identity(), handle)
    return path


def release(path: Path) -> None:
    """Remove the lock file; a missing file is already released."""
    try:
        path.unlink()
    except FileNotFoundError:
        pass
