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
