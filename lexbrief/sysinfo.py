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


class _ProcessMemoryCounters(ctypes.Structure):
    """``PROCESS_MEMORY_COUNTERS_EX``, plus one word of slack.

    The API validates the ``cb`` field against the structure size *this build* knows about and
    answers ``ERROR_INSUFFICIENT_BUFFER`` (122) when it is smaller. The documented
    ``PROCESS_MEMORY_COUNTERS`` is 56 bytes and the documented ``_EX`` is 64 on a 64-bit build;
    the Windows 11 build this platform runs on rejects both and accepts 72, which is why the
    declared layout carries one spare field and :func:`process_memory` tries the sizes from
    largest down instead of hard-coding the number from the header.
    """

    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("PageFaultCount", ctypes.c_ulong),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
        ("spare", ctypes.c_size_t),
    ]


#: Candidate ``cb`` values, largest first: 72 measured on the target, 64 and 56 documented.
_MEMORY_COUNTER_SIZES = (72, 64, 56)


def process_memory(pid: int | None = None) -> dict[str, Any]:
    """Working set of ``pid`` (or this process) in MB, or ``None`` fields when unreadable.

    Used by the boot benchmark to say what one cold start of the platform actually costs on an
    8 GB machine, which is the number that decides whether a render may run at all.
    """
    if _KERNEL32 is None:
        return {
            "available": False,
            "detail": "no Win32 process memory API on this platform",
            "working_set_mb": None,
            "peak_working_set_mb": None,
        }
    kernel32 = _KERNEL32
    handle: Any = None
    owns_handle = False
    try:
        if pid is None or pid == os.getpid():
            kernel32.GetCurrentProcess.restype = ctypes.c_void_p
            handle = kernel32.GetCurrentProcess()
        else:
            # PROCESS_QUERY_INFORMATION | PROCESS_VM_READ is what the counter call needs.
            kernel32.OpenProcess.restype = ctypes.c_void_p
            kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_bool, ctypes.c_ulong]
            handle = kernel32.OpenProcess(0x0410, False, int(pid))
            owns_handle = bool(handle)
        if not handle:
            return {
                "available": False,
                "detail": f"OpenProcess failed: {ctypes.get_last_error()}",
                "working_set_mb": None,
                "peak_working_set_mb": None,
            }
        function = getattr(kernel32, "K32GetProcessMemoryInfo", None) or getattr(
            kernel32, "GetProcessMemoryInfo", None
        )
        if function is None:
            return {
                "available": False,
                "detail": "K32GetProcessMemoryInfo is not exported",
                "working_set_mb": None,
                "peak_working_set_mb": None,
            }
        function.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(_ProcessMemoryCounters),
            ctypes.c_ulong,
        ]
        function.restype = ctypes.c_bool
        errors: list[int] = []
        for cb in _MEMORY_COUNTER_SIZES:
            counters = _ProcessMemoryCounters()
            counters.cb = cb
            if function(handle, ctypes.byref(counters), cb):
                return {
                    "available": True,
                    "pid": os.getpid() if pid is None else int(pid),
                    "cb_accepted": cb,
                    "working_set_mb": round(counters.WorkingSetSize / _MB, 1),
                    "peak_working_set_mb": round(counters.PeakWorkingSetSize / _MB, 1),
                    "private_mb": round(counters.PrivateUsage / _MB, 1),
                    "page_faults": int(counters.PageFaultCount),
                    "detail": "",
                }
            errors.append(ctypes.get_last_error())
        return {
            "available": False,
            "detail": f"rejected every structure size (errors {errors})",
            "working_set_mb": None,
            "peak_working_set_mb": None,
        }
    except (OSError, ValueError) as exc:
        return {
            "available": False,
            "detail": f"{type(exc).__name__}: {exc}",
            "working_set_mb": None,
            "peak_working_set_mb": None,
        }
    finally:
        if owns_handle and handle:
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel32.CloseHandle(handle)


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
