"""Lock identity: a recycled PID must not be able to hold a lock forever."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from lexbrief.locks import (
    LockHeld,
    acquire,
    is_stale,
    own_identity,
    process_alive,
    read_holder,
    release,
    _process_creation_time,
)

DEAD_PID = 2_000_000_000


@pytest.fixture()
def lock_path(tmp_path: Path) -> Path:
    return tmp_path / "logs" / "journalist" / "journalist.lock"


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_acquire_records_process_identity(lock_path: Path) -> None:
    acquire(lock_path)
    try:
        holder = read_holder(lock_path)
        assert holder["pid"] == os.getpid()
        assert isinstance(holder["process_start"], int)
        assert holder["exe"]
        assert holder["started_at"].endswith("+00:00")
    finally:
        release(lock_path)


def test_live_own_lock_is_held_and_not_stale(lock_path: Path) -> None:
    acquire(lock_path)
    try:
        assert is_stale(lock_path) is False
        with pytest.raises(LockHeld):
            acquire(lock_path)
        # A held lock is never reclaimed, even when the caller asks for it politely.
        with pytest.raises(LockHeld):
            acquire(lock_path, reclaim_stale=True)
    finally:
        release(lock_path)
    assert is_stale(lock_path) is False  # a missing file is not a stale one


def test_recycled_pid_lock_is_stale_and_reclaimable(lock_path: Path) -> None:
    """The PID still exists, but it now belongs to a different process."""
    own_start = _process_creation_time(os.getpid())
    if own_start is None:
        pytest.skip("process creation time is not readable on this platform")
    _write(
        lock_path,
        {
            "pid": os.getpid(),  # alive
            "started_at": "2026-11-01T00:00:00+00:00",
            "process_start": own_start - 10_000_000,  # a different process
            "exe": "python.exe",
        },
    )
    assert process_alive(os.getpid()) is True
    assert is_stale(lock_path) is True

    acquire(lock_path, reclaim_stale=True, label="another journalist run")
    try:
        assert read_holder(lock_path)["process_start"] == own_start
    finally:
        release(lock_path)


def test_dead_pid_lock_is_stale(lock_path: Path) -> None:
    _write(
        lock_path,
        {
            "pid": DEAD_PID,
            "started_at": "2026-11-01T00:00:00+00:00",
            "process_start": 1,
            "exe": "python.exe",
        },
    )
    assert process_alive(DEAD_PID) is False
    assert is_stale(lock_path) is True
    acquire(lock_path, reclaim_stale=True)
    release(lock_path)


def test_legacy_lock_without_identity_falls_back_to_liveness(lock_path: Path) -> None:
    """Locks written by an older build recorded only a PID and a timestamp."""
    _write(lock_path, {"pid": os.getpid(), "started_at": "2026-11-01T00:00:00+00:00"})
    assert is_stale(lock_path) is False
    with pytest.raises(LockHeld):
        acquire(lock_path, reclaim_stale=True)

    _write(lock_path, {"pid": DEAD_PID, "started_at": "2026-11-01T00:00:00+00:00"})
    assert is_stale(lock_path) is True
    acquire(lock_path, reclaim_stale=True)
    release(lock_path)


@pytest.mark.skipif(os.name != "nt", reason="executable name is read from Windows")
def test_legacy_lock_held_by_a_recycled_process_name_is_stale(lock_path: Path) -> None:
    """Same live PID, but it now runs a different program than the lock claims."""
    _write(
        lock_path,
        {
            "pid": os.getpid(),
            "started_at": "2026-11-01T00:00:00+00:00",
            "exe": "definitely-not-this-process.exe",
        },
    )
    assert process_alive(os.getpid()) is True
    assert is_stale(lock_path) is True
    acquire(lock_path, reclaim_stale=True)
    try:
        assert read_holder(lock_path)["process_start"] is not None
    finally:
        release(lock_path)


def test_legacy_lock_with_matching_interpreter_name_is_held(lock_path: Path) -> None:
    if _process_creation_time(os.getpid()) is None:
        pytest.skip("process identity is not readable on this platform")
    _write(
        lock_path,
        {
            "pid": os.getpid(),
            "started_at": "2026-11-01T00:00:00+00:00",
            "exe": Path(sys.executable).name,
        },
    )
    assert is_stale(lock_path) is False
    with pytest.raises(LockHeld):
        acquire(lock_path, reclaim_stale=True)


def test_stale_lock_is_not_reclaimed_without_reclaim_stale(lock_path: Path) -> None:
    _write(lock_path, {"pid": DEAD_PID, "started_at": "2026-11-01T00:00:00+00:00"})
    with pytest.raises(LockHeld):
        acquire(lock_path)
    with pytest.raises(LockHeld):
        acquire(lock_path, label="another run")
    acquire(lock_path, force=True)
    release(lock_path)


def test_unreadable_lock_is_never_called_stale(lock_path: Path) -> None:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text("not json", encoding="utf-8")
    assert read_holder(lock_path) == {}
    assert is_stale(lock_path) is False
    with pytest.raises(LockHeld):
        acquire(lock_path, reclaim_stale=True)


def test_release_is_idempotent_and_reacquirable(lock_path: Path) -> None:
    acquire(lock_path)
    release(lock_path)
    release(lock_path)
    identity = own_identity()
    assert identity["pid"] == os.getpid()
    acquire(lock_path)
    release(lock_path)
