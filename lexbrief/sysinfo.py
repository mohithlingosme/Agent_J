"""Host facts shared by the benchmark harness and the power audit."""

from __future__ import annotations

import ctypes
import os
import platform
from datetime import datetime, timezone
from typing import Any


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


_KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True) if os.name == "nt" else None
_MB = 1024 * 1024


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def system_memory() -> dict[str, Any]:
    """Physical memory in MB, measured the same way Task Manager reports it.

    Returns ``None`` values on a platform without ``GlobalMemoryStatusEx`` so the
    caller can still produce a report instead of failing.
    """
    if _KERNEL32 is None:
        return {
            "platform": os.name,
            "total_mb": None,
            "available_mb": None,
            "used_percent": None,
        }

    status = _MemoryStatusEx()
    status.dwLength = ctypes.sizeof(_MemoryStatusEx)
    if not _KERNEL32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise OSError(ctypes.get_last_error(), "GlobalMemoryStatusEx failed")
    return {
        "platform": "windows",
        "total_mb": round(status.ullTotalPhys / _MB, 1),
        "available_mb": round(status.ullAvailPhys / _MB, 1),
        "used_percent": int(status.dwMemoryLoad),
    }


def platform_info() -> dict[str, Any]:
    return {
        "hostname": platform.node(),
        "system": platform.system(),
        "release": platform.release(),
        "version": platform.version(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "cpu_count": os.cpu_count(),
    }
