"""Tests for the residue a pass leaves when Windows ends it from outside.

The behaviour worth protecting is a decision, not a syscall: which console events Python is allowed
to unwind, and which ones mean "release the lock, finish the run row with a cause, then go". The
ctypes layer is only tested for the two things it promises — that it reports honestly when the OS
refuses the handler, and that the callback object stays reachable while the guard lives.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

from lexbrief import console_guard
from lexbrief.console_guard import (
    EXIT_INTERRUPTED,
    ConsoleGuard,
    current,
    describe,
    ensure,
    install,
    register,
)
from lexbrief.storage.repo import Repository, connect


@pytest.fixture(autouse=True)
def no_guard_left_installed():
    """``install`` writes a module global; a test must not leak it into the next one."""
    previous = console_guard._ACTIVE
    console_guard._ACTIVE = None
    yield
    active = console_guard._ACTIVE
    console_guard._ACTIVE = previous
    if active is not None and active is not previous:
        active.uninstall()


class Recorder:
    """Stand-in for ``os._exit`` and for the log file."""

    def __init__(self) -> None:
        self.exits: list[int] = []
        self.lines: list[str] = []

    def exit(self, code: int) -> None:
        self.exits.append(code)

    def log(self, message: str) -> None:
        self.lines.append(message)


def make_db(path: Path, *, run_id: str = "run-1", command: str = "run-journalist") -> Repository:
    repo = Repository(connect(path))
    repo.start_run(run_id, command, "2026-12-12T14:34:56+00:00")
    return repo


def run_row(path: Path, run_id: str) -> sqlite3.Row:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    finally:
        conn.close()
    assert row is not None
    return row


# ---------------------------------------------------------------------------
# the decision table


def test_the_event_names_are_the_win32_ones():
    assert console_guard.EVENT_NAMES == {
        0: "ctrl-c",
        1: "ctrl-break",
        2: "console-close",
        5: "logoff",
        6: "shutdown",
    }
    # Python turns exactly these two into KeyboardInterrupt, so the guard must not touch them.
    assert console_guard.UNWIND_EVENTS == frozenset({"ctrl-c", "ctrl-break"})
    assert console_guard.TERMINAL_EVENTS == frozenset({"console-close", "logoff", "shutdown"})
    assert not (console_guard.UNWIND_EVENTS & console_guard.TERMINAL_EVENTS)


def test_exit_code_is_the_interrupt_convention():
    assert EXIT_INTERRUPTED == 130


@pytest.mark.parametrize("event", [0, 1])
def test_unwind_events_leave_the_run_to_python(tmp_path, event):
    lock = tmp_path / "journalist.lock"
    lock.write_text("{}", encoding="utf-8")
    recorder = Recorder()
    guard = ConsoleGuard(
        locks=[lock], database=tmp_path / "lexbrief.db", run_id="run-1", exiter=recorder.exit
    )

    record = guard.handle(event)

    assert record["action"] == "unwind"
    assert record["locks_released"] == []
    assert lock.exists(), "releasing here would race the orchestrator's own finally"
    assert recorder.exits == [], "a keystroke must not be turned into a hard exit"
    assert guard.released == []
    assert "interrupt received" in record["message"]


@pytest.mark.parametrize("event", [2, 5, 6])
def test_terminal_events_clean_up_and_request_exit(tmp_path, event):
    lock = tmp_path / "journalist.lock"
    lock.write_text("{}", encoding="utf-8")
    recorder = Recorder()
    guard = ConsoleGuard(
        locks=[lock], database=tmp_path / "lexbrief.db", run_id="run-1", exiter=recorder.exit
    )

    record = guard.handle(event)

    assert record["action"] == "cleaned"
    assert record["locks_released"] == ["journalist.lock"]
    assert not lock.exists()
    assert recorder.exits == [EXIT_INTERRUPTED]


def test_an_event_this_handler_was_not_written_for_is_passed_on(tmp_path):
    recorder = Recorder()
    guard = ConsoleGuard(
        locks=[tmp_path / "x.lock"],
        database=tmp_path / "lexbrief.db",
        run_id="run-1",
        exiter=recorder.exit,
    )
    (tmp_path / "x.lock").write_text("{}", encoding="utf-8")

    record = guard.handle(99)

    assert record["event"] == "event-99"
    assert record["action"] == "unknown"
    assert record["locks_released"] == []
    assert recorder.exits == []


def test_every_event_is_recorded_in_order(tmp_path):
    recorder = Recorder()
    guard = ConsoleGuard(exiter=recorder.exit)

    guard.handle(0)
    guard.handle(2)

    assert guard.seen == ["ctrl-c", "console-close"]
    assert [event["action"] for event in guard.events] == ["unwind", "cleaned"]
    for event in guard.events:
        assert event["pid"] == os.getpid()
        # An offset, not a "Z": see test_the_stamp_the_guard_writes_is_the_one_every_other_run_row_uses.
        assert event["at"].endswith("+00:00")


# ---------------------------------------------------------------------------
# locks


def test_a_lock_that_is_not_there_is_not_claimed_as_released(tmp_path):
    guard = ConsoleGuard(locks=[tmp_path / "gone.lock"], exiter=lambda code: None)

    assert guard._release_locks() == []


def test_a_lock_that_cannot_be_removed_is_reported_not_raised(tmp_path):
    # A directory cannot be unlinked, which is the cheapest portable way to make ``unlink`` fail.
    stubborn = tmp_path / "generate.lock"
    stubborn.mkdir()
    guard = ConsoleGuard(locks=[stubborn], exiter=lambda code: None)

    released = guard._release_locks()

    assert len(released) == 1
    assert released[0].startswith("generate.lock (could not remove:")
    assert stubborn.exists()


def test_a_log_that_raises_cannot_stop_the_cleanup(tmp_path):
    lock = tmp_path / "journalist.lock"
    lock.write_text("{}", encoding="utf-8")

    def angry(message: str) -> None:
        raise RuntimeError("disk full")

    exits: list[int] = []
    guard = ConsoleGuard(
        locks=[lock], database=tmp_path / "lexbrief.db", run_id="run-1", log=angry, exiter=exits.append
    )

    record = guard.handle(2)

    assert record["log_error"] == "RuntimeError: disk full"
    assert record["locks_released"] == ["journalist.lock"]
    assert exits == [EXIT_INTERRUPTED]


# ---------------------------------------------------------------------------
# the run row


def test_a_killed_pass_leaves_an_abandoned_row_that_names_the_cause(tmp_path):
    database = tmp_path / "lexbrief.db"
    make_db(database)
    lock = tmp_path / "journalist.lock"
    lock.write_text("{}", encoding="utf-8")
    recorder = Recorder()
    guard = ConsoleGuard(
        locks=[lock],
        database=database,
        run_id="run-1",
        log=recorder.log,
        label="journalist pass",
        exiter=recorder.exit,
    )

    record = guard.handle(5)

    row = run_row(database, "run-1")
    assert row["status"] == "abandoned"
    assert row["finished_at"] == record["at"]
    assert "terminated by logoff" in row["error"]
    assert "recorded by the console guard" in row["error"]
    stats = json.loads(row["stats_json"])
    assert stats["abandoned_by"] == "console-guard"
    assert stats["event"] == "logoff"
    assert stats["started_at"] == "2026-12-12T14:34:56+00:00"
    assert stats["locks_released"] == ["journalist.lock"]
    assert record["action"] == "cleaned" and record["locks_released"] == ["journalist.lock"]
    assert "run row: finished as abandoned" in recorder.lines[0]


def test_the_stamp_the_guard_writes_is_the_one_every_other_run_row_uses(tmp_path):
    """Same shape as :func:`lexbrief.storage.repo.utc_now`, or the column stops being one column.

    The first production record proved the hazard: the guard wrote ``…T16:25:36Z`` into
    ``runs.finished_at`` while :mod:`lexbrief.maintenance` wrote ``…T13:52:53+00:00`` into the same
    field. Both parse as UTC, but they sort apart from each other and a reader that assumes the
    offset form fails on the ``Z`` one.
    """
    from datetime import datetime

    from lexbrief.storage.repo import utc_now

    database = tmp_path / "lexbrief.db"
    make_db(database)
    guard = ConsoleGuard(
        database=database, run_id="run-1", exiter=lambda code: None, log=lambda m: None
    )

    record = guard.handle(2)

    row = run_row(database, "run-1")
    assert row["finished_at"].endswith("+00:00"), row["finished_at"]
    assert len(row["finished_at"]) == len(utc_now())
    assert datetime.fromisoformat(row["finished_at"]).tzinfo is not None
    assert record["at"] == row["finished_at"]
    assert row["error"] == (
        f"terminated by console-close at {record['at']}, recorded by the console guard"
    )


def test_an_existing_error_is_kept_and_the_cause_appended(tmp_path):
    database = tmp_path / "lexbrief.db"
    repo = make_db(database)
    repo.conn.execute("UPDATE runs SET error = 'OllamaError: refused' WHERE run_id = ?", ("run-1",))
    guard = ConsoleGuard(
        database=database, run_id="run-1", exiter=lambda code: None, log=lambda m: None
    )

    guard.handle(6)

    assert run_row(database, "run-1")["error"].startswith("OllamaError: refused; ")
    assert "terminated by shutdown" in run_row(database, "run-1")["error"]


def test_a_row_the_run_already_finished_is_left_alone(tmp_path):
    database = tmp_path / "lexbrief.db"
    repo = make_db(database)
    repo.finish_run("run-1", status="ok", stats={"briefs": 2}, finished_at="2026-12-12T14:40:00Z")
    guard = ConsoleGuard(database=database, run_id="run-1", exiter=lambda code: None)

    guard.handle(2)

    row = run_row(database, "run-1")
    assert row["status"] == "ok"
    assert guard.run_row["updated"] is False
    assert guard.run_row["detail"] == "row was already finished by the run itself"


def test_a_second_terminal_event_is_idempotent(tmp_path):
    database = tmp_path / "lexbrief.db"
    make_db(database)
    guard = ConsoleGuard(database=database, run_id="run-1", exiter=lambda code: None)

    guard.handle(2)
    second = guard.handle(6)

    assert second["action"] == "cleaned"
    assert guard.run_row["updated"] is False
    assert guard.run_row["detail"] == "row was already finished by the run itself"
    assert run_row(database, "run-1")["status"] == "abandoned"


@pytest.mark.parametrize(
    "kwargs, detail",
    [
        ({"run_id": ""}, "no run id given"),
        ({"database": None}, "database not reachable"),
        ({"database": "missing.db"}, "database not reachable"),
    ],
)
def test_a_row_it_cannot_write_is_explained_not_blamed(tmp_path, kwargs, detail):
    database = tmp_path / "lexbrief.db"
    make_db(database)
    defaults = {"database": database, "run_id": "run-1"}
    defaults.update(kwargs)
    guard = ConsoleGuard(exiter=lambda code: None, **defaults)

    guard.handle(2)

    assert guard.run_row == {"updated": False, "detail": detail}
    # Without a run id there is nothing to finish; with an unreachable file the row is still
    # running and maintenance will reconcile it later. Either way the log line is the record.
    assert run_row(database, "run-1")["status"] == "running"


def test_a_database_without_the_runs_table_refuses_the_write(tmp_path):
    database = tmp_path / "other.db"
    conn = sqlite3.connect(str(database))
    conn.execute("CREATE TABLE widgets (id INTEGER)")
    conn.commit()
    conn.close()
    guard = ConsoleGuard(database=database, run_id="run-1", exiter=lambda code: None)

    guard.handle(2)

    assert guard.run_row["updated"] is False
    assert guard.run_row["detail"].startswith("write refused:")


def test_a_locked_database_does_not_block_the_teardown(tmp_path):
    database = tmp_path / "lexbrief.db"
    make_db(database)
    holder = sqlite3.connect(str(database))
    holder.execute("BEGIN EXCLUSIVE")
    holder.execute("INSERT INTO runs (run_id, command, started_at, status) VALUES ('x','y','z','running')")
    guard = ConsoleGuard(database=database, run_id="run-1", exiter=lambda code: None)

    started = time.monotonic()
    guard.handle(2)
    elapsed = time.monotonic() - started

    assert guard.run_row["updated"] is False
    assert guard.run_row["detail"].startswith(("write refused:", "could not open:"))
    assert elapsed < 10, "the guard gave up rather than waiting out a lock during a teardown"
    holder.rollback()
    holder.close()


# ---------------------------------------------------------------------------
# install / register / the module global


def test_register_without_a_guard_is_a_no_not_an_error():
    assert current() is None
    assert register(run_id="run-1") is False
    assert register(locks=[Path("a.lock")]) is False


def test_the_entry_point_installs_then_the_orchestrator_fills_it_in(tmp_path):
    guard, _status = install(None, locks=[], run_id="")
    assert current() is guard

    assert register(locks=[tmp_path / "journalist.lock"], run_id="run-9") is True
    assert register(locks=[tmp_path / "journalist.lock"]) is True

    assert guard.run_id == "run-9"
    assert guard.locks == [tmp_path / "journalist.lock"], "the same path is never listed twice"


def test_a_pass_started_without_the_wrapper_still_gets_a_guard(tmp_path):
    assert current() is None

    guard, status = ensure(None, locks=[tmp_path / "journalist.lock"], run_id="run-1")

    assert current() is guard
    assert status.get("reused") is None
    assert guard.locks == [tmp_path / "journalist.lock"]
    assert guard.run_id == "run-1"


def test_ensure_never_stacks_a_second_handler_on_the_same_process(tmp_path, monkeypatch):
    wrapper, _status = install(None, locks=[], run_id="")
    calls: list[str] = []
    real_install = console_guard.install

    def spy(*args, **kwargs):
        calls.append("install")
        return real_install(*args, **kwargs)

    monkeypatch.setattr(console_guard, "install", spy)

    same, status = ensure(None, locks=[tmp_path / "generate.lock"], run_id="run-7")

    assert same is wrapper, "the pass has one guard, whoever put it there"
    assert calls == [], "reusing must not reach the ctypes layer a second time"
    assert status["reused"] is True
    assert status["detail"] == "reused the handler this process already installed"
    assert wrapper.run_id == "run-7"

    # A second stage cannot take away the run id the pass already recorded.
    ensure(None, locks=[tmp_path / "generate.lock"], run_id="run-99")
    assert wrapper.run_id == "run-7"
    assert wrapper.locks == [tmp_path / "generate.lock"], "the same lock is listed once"


def test_install_takes_the_paths_it_is_handed(tmp_path):
    database = tmp_path / "lexbrief.db"
    make_db(database)
    (tmp_path / "logs").mkdir()
    settings = type("S", (), {"database_file": database, "logs_root": tmp_path / "logs"})()
    guard, status = install(
        settings, locks=[tmp_path / "a.lock"], run_id="run-1", label="test pass", stage="journalist"
    )

    assert guard.database == database
    assert guard.run_id == "run-1"
    assert guard.label == "test pass"
    assert set(status) >= {"installed", "detail", "platform"}
    assert status["platform"] == os.name
    written = (tmp_path / "logs" / "journalist.log").read_text(encoding="utf-8")
    assert "test pass console guard" in written, "one pass must leave one line saying it was guarded"
    assert written.count("test pass console guard") == 1
    assert written.count("\n") == 1


def test_install_reports_the_platform_honestly(tmp_path):
    guard, status = install(None, locks=[], run_id="")
    if os.name != "nt":
        assert status["installed"] is False
        assert status["detail"] == "no Win32 console on this platform; the guard is inert"
        assert describe(status).startswith("console guard inert (")
        return
    assert status["installed"] is True
    assert status["detail"] == "handler accepted"
    assert describe(status) == "console guard installed"
    assert status["console_window"] in {"none"} or status["console_window"].startswith("0x")


def test_the_callback_object_is_kept_alive_with_the_guard(tmp_path):
    guard, status = install(None, locks=[], run_id="")
    if status["platform"] != "nt":
        pytest.skip("the ctypes layer only exists on Windows")
    assert guard.callback is not None, "a callback the OS holds and Python collects is a wild pointer"

    exits: list[int] = []
    guard._exiter = exits.append

    assert guard.callback(0) is True, "a keystroke must fall through to Python's own handler"
    assert exits == []
    assert guard.callback(5) is False, "a terminal event is handled here, not passed on"
    assert exits == [EXIT_INTERRUPTED]
    assert guard.seen == ["ctrl-c", "logoff"]


def test_an_install_failure_leaves_a_usable_but_inert_guard(monkeypatch, tmp_path):
    monkeypatch.setattr(console_guard, "_ACTIVE", None)

    class RefusingDLL:
        def __init__(self, *args, **kwargs) -> None:
            raise OSError(193, "%1 is not a valid Win32 application")

    monkeypatch.setattr(console_guard.os, "name", "nt", raising=False)
    monkeypatch.setattr(console_guard.ctypes, "WinDLL", RefusingDLL)

    guard, status = install(None, locks=[tmp_path / "a.lock"], run_id="run-1")

    assert status["installed"] is False
    assert "OSError" in status["detail"]
    assert describe(status).startswith("console guard inert (OSError")
    assert current() is guard
    assert guard.locks == [tmp_path / "a.lock"], "the cleanup list is still useful without a handler"


def test_uninstall_detaches_and_only_its_own_guard(monkeypatch):
    guard, status = install(None, locks=[], run_id="")
    if not status["installed"]:
        pytest.skip("the OS refused the handler here; nothing to detach")

    guard.uninstall()

    assert guard.callback is None
    assert current() is None
    other = ConsoleGuard()
    other.uninstall()
    assert current() is None


def test_self_test_leaves_nothing_installed(capsys):
    assert console_guard.self_test() == 0

    printed = capsys.readouterr().out
    assert "events handed back to Python: ctrl-break, ctrl-c" in printed
    assert "console guard" in printed
    assert current() is None


# ---------------------------------------------------------------------------
# the wiring the scheduled pass actually uses


def test_the_pass_paths_that_hold_a_lock_hand_it_to_the_guard():
    """A tripwire, not a behaviour test: the wiring cannot be seen from outside a real teardown.

    Whether the guard is told about the lock is invisible until the session actually ends, which is
    not something a test suite can arrange. What can be checked is that the calls are still in the
    two places that take a lock, so removing one fails here rather than at 20:13 on a Tuesday.
    """
    root = Path(console_guard.__file__).resolve().parents[1]
    orchestrator = (root / "lexbrief" / "orchestrator.py").read_text(encoding="utf-8")
    wrapper = (root / "scripts" / "run_journalist.py").read_text(encoding="utf-8")
    briefs_stage = orchestrator.split("def _briefs_stage")[1].split("\ndef ")[0]
    journalist_body = orchestrator.split("def run_journalist")[1].split("\ndef ")[0]

    assert "from lexbrief.console_guard import" in wrapper, (
        "the scheduled entry point must install the handler"
    )
    assert "install(" in wrapper and "describe(status)" in wrapper
    assert "console_guard.ensure(" in journalist_body, "any other door still needs a guard"
    assert "console_guard.register(run_id=" in journalist_body, "the row to finish has to be named"
    assert "console_guard.register(locks=[lock])" in briefs_stage, "generate.lock is the costly one"


def test_the_wrapper_prints_the_guard_before_the_pass(tmp_path):
    root = Path(console_guard.__file__).resolve().parents[1]
    env = {
        "PYTHONIOENCODING": "utf-8",
        "LEXBRIEF_DATA_ROOT": str(tmp_path / "data"),
        "LEXBRIEF_DEPLOY_MODE": "none",
    }
    env["PATH"] = os.environ["PATH"]
    if os.name == "nt":
        env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", "C:\\Windows")
    proc = subprocess.run(
        [sys.executable, str(root / "scripts" / "run_journalist.py"), "--dry-run"],
        cwd=str(root),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )

    assert "console guard" in proc.stdout, proc.stdout + proc.stderr
    assert "backup    skipped" in proc.stdout, "--dry-run must not take a copy"
    assert proc.returncode in (0, 1), proc.stdout + proc.stderr
