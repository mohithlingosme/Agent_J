"""Offline tests for host and memory facts."""

from __future__ import annotations

import os
from datetime import datetime

from lexbrief.sysinfo import platform_info, system_memory, utc_now


def test_system_memory_shape_and_windows_values():
    memory = system_memory()

    assert set(memory) == {"platform", "total_mb", "available_mb", "used_percent"}
    if os.name == "nt":
        assert memory["platform"] == "windows"
        assert memory["total_mb"] > 0
        assert memory["available_mb"] >= 0
        assert 0 <= memory["used_percent"] <= 100
    else:
        assert memory["total_mb"] is None


def test_platform_info_has_identity_fields():
    info = platform_info()

    assert info["hostname"]
    assert info["system"]
    assert info["cpu_count"] is None or info["cpu_count"] >= 1


def test_utc_now_is_iso_and_timezone_aware():
    parsed = datetime.fromisoformat(utc_now())

    assert parsed.tzinfo is not None


def test_process_memory_reads_this_process_or_says_why_not():
    import os

    from lexbrief.sysinfo import process_memory

    memory = process_memory()
    assert set(memory) >= {"available", "detail", "working_set_mb", "peak_working_set_mb"}

    if os.name != "nt":
        assert memory["available"] is False
        assert memory["working_set_mb"] is None
        return

    assert memory["available"] is True, memory["detail"]
    # The API validates the declared structure size and this build only accepts one of them;
    # recording which one it took is the point of the field.
    assert memory["cb_accepted"] in (56, 64, 72)
    assert memory["working_set_mb"] > 0
    assert memory["peak_working_set_mb"] >= memory["working_set_mb"]
    assert memory["private_mb"] > 0
    assert memory["page_faults"] >= 0


def test_an_unreadable_pid_is_reported_not_raised():
    import os

    from lexbrief.sysinfo import process_memory

    if os.name != "nt":
        assert process_memory(999999)["available"] is False
        return
    # A pid nobody can open is the ordinary case for a process that has already exited.
    result = process_memory(0xFFFFFFFF)
    assert result["available"] is False
    assert result["working_set_mb"] is None
    assert "OpenProcess failed" in result["detail"]
