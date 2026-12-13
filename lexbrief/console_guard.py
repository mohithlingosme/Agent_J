"""What a pass should leave behind when Windows ends it from outside.

The journalist task on this machine is registered ``LogonType=InteractiveToken`` — ``scripts\\
startup.cmd path`` reads it out of the task definition, and ``install_journalist_task.ps1 -Audit``
reports it as a difference from the ``S4U`` the script asks for — so the pass lives inside the owner's
logon session. Anything that ends that session ends the pass too, and there are two different ways that
happens. A Ctrl+C or Ctrl+Break reaches Python as ``KeyboardInterrupt``: the orchestrator's
``finally`` blocks run, the lock is released, the run row is finished. A console close, a logoff or
a shutdown is not an exception. Windows notifies the process, waits a few seconds, and then
terminates it — and a process killed that way runs no ``finally``, no ``atexit``, and no interpreter
shutdown code at all.

That second case is not hypothetical. Two passes on 2026-12-12 ended mid-stage with a task result of
``0xC000013A`` (``STATUS_CONTROL_C_EXIT``), leaving ``generate.lock`` held by a process that no
longer existed and two ``runs`` rows stuck at ``running``. Nothing on the record said why. The
reclaim machinery in :mod:`lexbrief.maintenance` does clean that up — on the next pass, after
``RUN_GRACE_SECONDS`` — so the residue was recoverable. What was missing was the *cause*: an
owner reading the panel at 07:00 sees a run that stopped and no line anywhere saying the laptop was
closed at 20:13.

This module installs one Win32 console control handler that turns that silence into a record. Its
contract is deliberately small, because a console control handler runs on a thread the operating
system creates at the moment the process is being torn down:

* it does not run migrations, open the app's connection, or touch the gateway. It opens its own
  short-timeout connection and issues one ``UPDATE`` — and if the database is busy, it gives up
  rather than blocking the teardown;
* it never calls the model, the network, or a browser;
* it releases only the lock paths it was handed, and only the ones it can still see;
* for the events Python can already unwind (Ctrl+C, Ctrl+Break) it *declines* to intervene and
  lets the interpreter raise as usual. Overriding those would take away the owner's ability to
  stop a run they started by hand.

On a platform without ``SetConsoleCtrlHandler`` — and on Windows when the OS refuses the handler —
:func:`install` returns an inert guard that reports why. Nothing in the platform depends on the
guard being active, exactly like :mod:`lexbrief.power.keep_awake`.
"""

from __future__ import annotations

import ctypes
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

#: Exit code used when the guard ends a pass itself. ``130`` is the shell convention for
#: "terminated by an interrupt", and it is a value the RUNBOOK can define, which
#: ``0xC000013A`` — the same number for a keystroke, a logoff and a power button — is not.
EXIT_INTERRUPTED = 130

#: ``CTRL_C_EVENT`` .. ``CTRL_SHUTDOWN_EVENT`` from wincon.h.
EVENT_NAMES = {
    0: "ctrl-c",
    1: "ctrl-break",
    2: "console-close",
    5: "logoff",
    6: "shutdown",
}

#: Events Python already turns into an exception, so the orchestrator's own cleanup runs.
#: Handling these here would mean the owner could not stop a manual pass.
UNWIND_EVENTS = frozenset({"ctrl-c", "ctrl-break"})

#: Events that mean the session is going away. The process will be killed after the system's
#: notification timeout whether or not anything is written first, so the only choice is whether
#: the residue is clean when it happens.
TERMINAL_EVENTS = frozenset({"console-close", "logoff", "shutdown"})


def _utc_stamp() -> str:
    """The same shape as :func:`lexbrief.storage.repo.utc_now`, without importing it.

    The guard runs during a teardown, so it imports nothing from the package. It still has to
    write the format every other ``runs`` timestamp uses: an early version emitted ``…Z``, and the
    first production record it wrote (run ``20261212T155253770448Z``, console-close at 16:25:36) sat
    beside ``+00:00`` rows in the same column, which sorts differently and parses differently.
    """
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ConsoleGuard:
    """Records the console events this process is given and cleans up after the fatal ones.

    Split from the ctypes layer so the decision — which events to release locks for, which to
    leave to the interpreter, what to write — is testable on any machine, including the one that
    has no console at all.
    """

    def __init__(
        self,
        *,
        locks: Iterable[Path] = (),
        database: Path | str | None = None,
        run_id: str = "",
        log: Callable[[str], None] | None = None,
        label: str = "journalist pass",
        exiter: Callable[[int], Any] | None = None,
    ) -> None:
        self.locks = [Path(path) for path in locks]
        self.database = Path(database) if database else None
        self.run_id = run_id
        self.log = log or (lambda message: None)
        self.label = label
        self._exiter = exiter or self._default_exit
        self.events: list[dict[str, Any]] = []
        self.released: list[str] = []
        self.run_row: dict[str, Any] = {"updated": False, "detail": "no run id given"}
        self.callback: Any = None

    @property
    def seen(self) -> list[str]:
        return [str(event["event"]) for event in self.events]

    def uninstall(self) -> None:
        """Detach the handler again. Only ``install`` can have attached one.

        A readiness check asks the same question a pass asks — can the OS take this handler — and
        must not leave the answer attached to the checking process.
        """
        global _ACTIVE
        if _ACTIVE is self:
            _ACTIVE = None
        if self.callback is None:
            return
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.SetConsoleCtrlHandler(self.callback, False)
        except Exception:  # noqa: BLE001 - detaching is best effort by nature
            pass
        self.callback = None

    def _default_exit(self, code: int) -> Any:
        # Indirection so a test can watch the decision without the process disappearing.
        os._exit(code)
        return None

    def handle(self, event_code: int) -> dict[str, Any]:
        """Deal with one console control event and report what was done.

        Returns a record with ``action`` set to ``unwind`` (leave it to Python), ``cleaned``
        (locks released, row finished, exit requested) or ``unknown`` (an event this handler was
        not written for, which is passed on untouched).
        """
        name = EVENT_NAMES.get(int(event_code), f"event-{event_code}")
        record: dict[str, Any] = {
            "event": name,
            "at": _utc_stamp(),
            "pid": os.getpid(),
            "action": "unknown",
            "locks_released": [],
        }
        self.events.append(record)

        if name in UNWIND_EVENTS:
            # Python raises KeyboardInterrupt in the main thread; the orchestrator's finally
            # blocks release the locks and finish the row properly. Write one line so the
            # keystroke is on the record, then get out of the way.
            record["action"] = "unwind"
            self._note(record, "interrupt received; letting the run unwind on its own")
            return record

        if name not in TERMINAL_EVENTS:
            self._note(record, "unrecognised console event, passed on untouched")
            return record

        record["action"] = "cleaned"
        record["locks_released"] = self._release_locks()
        self.run_row = self._finish_run_row(name, record["at"])
        self._note(
            record,
            f"terminated by {name} at {record['at']}; "
            f"locks released: {', '.join(record['locks_released']) or 'none held'}; "
            f"run row: {self.run_row['detail']}",
        )
        self._exiter(EXIT_INTERRUPTED)
        return record

    def _note(self, record: dict[str, Any], message: str) -> None:
        record["message"] = message
        try:
            self.log(f"{self.label} {message}")
        except Exception as exc:  # noqa: BLE001 - a log line must not stop a cleanup
            record["log_error"] = f"{type(exc).__name__}: {exc}"

    def _release_locks(self) -> list[str]:
        released: list[str] = []
        for path in self.locks:
            try:
                if not path.exists():
                    continue
                path.unlink()
                released.append(path.name)
            except OSError as exc:
                released.append(f"{path.name} (could not remove: {exc.strerror or exc})")
        self.released = released
        return released

    def _finish_run_row(self, event_name: str, moment: str) -> dict[str, Any]:
        """Mark our own run row ``abandoned`` now, with the cause, rather than waiting for grace.

        Deliberately a raw ``sqlite3`` connection with a short timeout instead of
        :func:`lexbrief.storage.repo.connect`: this runs during a process teardown, and a schema
        migration or a WAL restart is not something to attempt in the last seconds of a life. If
        the database is busy or missing, the log line still stands and
        :func:`lexbrief.maintenance.reconcile_runs` finishes the job later.
        """
        if not self.run_id:
            return {"updated": False, "detail": "no run id given"}
        if self.database is None or not Path(self.database).exists():
            return {"updated": False, "detail": "database not reachable"}
        note = f"terminated by {event_name} at {moment}, recorded by the console guard"
        try:
            conn = sqlite3.connect(str(self.database), timeout=1.0)
        except sqlite3.Error as exc:
            return {"updated": False, "detail": f"could not open: {exc}"}
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT error, started_at FROM runs WHERE run_id = ?", (self.run_id,)
            ).fetchone()
            if existing is None:
                conn.rollback()
                return {"updated": False, "detail": "no such run row"}
            if existing[0]:
                note = f"{existing[0]}; {note}"
            stats = json.dumps(
                {
                    "abandoned_by": "console-guard",
                    "event": event_name,
                    "started_at": existing[1] or "",
                    "locks_released": self.released,
                },
                ensure_ascii=False,
            )
            cur = conn.execute(
                """
                UPDATE runs
                   SET status = 'abandoned', stats_json = ?, error = ?, finished_at = ?
                 WHERE run_id = ? AND status = 'running'
                """,
                (stats, note, moment, self.run_id),
            )
            conn.commit()
            return {
                "updated": bool(cur.rowcount),
                "detail": "finished as abandoned"
                if cur.rowcount
                else "row was already finished by the run itself",
            }
        except sqlite3.Error as exc:
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
            return {"updated": False, "detail": f"write refused: {exc}"}
        finally:
            try:
                conn.close()
            except sqlite3.Error:
                pass


#: The guard this process installed, if any. See :func:`register` for why the orchestrator needs
#: to be able to add to it after the entry point has already installed it.
_ACTIVE: "ConsoleGuard | None" = None


def current() -> "ConsoleGuard | None":
    return _ACTIVE


def register(
    *,
    locks: Iterable[Path] = (),
    run_id: str = "",
) -> bool:
    """Tell the installed guard about a lock this process now holds, and which run row is ours.

    The entry point installs the guard before it knows either: the run id is minted inside
    :func:`lexbrief.orchestrator.run_journalist` and the lock is created there too. So the guard is
    installed first and filled in here, which keeps the wiring on one side and the knowledge on the
    other. It returns ``False`` when no guard is installed — every caller treats that as "nothing to
    record", never as an error, so a process that starts without a console loses the cleanup and
    nothing else.
    """
    global _ACTIVE
    if _ACTIVE is None:
        return False
    if run_id:
        _ACTIVE.run_id = run_id
    for path in locks:
        path = Path(path)
        if path not in _ACTIVE.locks:
            _ACTIVE.locks.append(path)
    return True


def install(
    settings: Any,
    *,
    locks: Iterable[Path] = (),
    run_id: str = "",
    label: str = "journalist pass",
    stage: str = "journalist",
    exiter: Callable[[int], Any] | None = None,
) -> tuple[ConsoleGuard, dict[str, Any]]:
    """Return the guard and a dict saying whether the OS actually took the handler.

    ``settings`` is only used for the log destination and the database path, so a caller that has
    not built a :class:`~lexbrief.config.Settings` yet can pass ``None`` and lose only the log.
    """
    global _ACTIVE
    from lexbrief.runlog import append_log

    log: Callable[[str], None] = (
        (lambda message: append_log(settings, stage, message))
        if settings is not None
        else (lambda message: None)
    )
    guard = ConsoleGuard(
        locks=locks,
        database=getattr(settings, "database_file", None),
        run_id=run_id,
        log=log,
        label=label,
        exiter=exiter,
    )
    _ACTIVE = guard
    status: dict[str, Any] = {"installed": False, "detail": "", "platform": os.name}

    if os.name != "nt":
        status["detail"] = "no Win32 console on this platform; the guard is inert"
        log(f"{label} {describe(status)}")
        return guard, status

    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handler_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_uint)

        def _handler(control_type: int) -> bool:
            # Returning False means "I did not handle this", so the CRT/Python default handlers
            # still run. For the unwind events that is exactly what we want; for the terminal ones
            # the guard has already asked the process to exit.
            record = guard.handle(int(control_type))
            return record["action"] == "unwind"

        handler = handler_type(_handler)
        # The callback MUST outlive this function: it is a raw pointer handed to the OS, and if
        # Python collects it the next console event calls through freed memory. Keeping it on the
        # guard ties its lifetime to the pass that installed it.
        guard.callback = handler
        status["detail"] = (
            "handler accepted"
            if kernel32.SetConsoleCtrlHandler(handler, True)
            else f"SetConsoleCtrlHandler failed: {ctypes.get_last_error()}"
        )
        status["installed"] = bool(status["detail"] == "handler accepted")
        try:
            window = kernel32.GetConsoleWindow()
            status["console_window"] = f"0x{window:X}" if window else "none"
        except Exception:  # noqa: BLE001 - a detail, not a dependency
            status["console_window"] = "unknown"
    except Exception as exc:  # noqa: BLE001 - a pass must not fail because a guard did not install
        status["detail"] = f"{type(exc).__name__}: {exc}"

    log(
        f"{label} {describe(status)}"
        + (f" (console window {status.get('console_window', 'unknown')})" if status["installed"] else "")
    )
    return guard, status


def ensure(
    settings: Any,
    *,
    locks: Iterable[Path] = (),
    run_id: str = "",
    label: str = "journalist pass",
    stage: str = "journalist",
    exiter: Callable[[int], Any] | None = None,
) -> tuple[ConsoleGuard, dict[str, Any]]:
    """Return the guard for this process, installing one when the entry point did not.

    :mod:`scripts.run_journalist` installs the handler before the pass so it covers the whole run,
    but a pass started with ``python -m lexbrief`` or from the panel's job worker has no such
    wrapper. Deciding what a session event costs should not depend on which door the pass came in
    through, so the orchestrator calls this at the point where it knows its own lock and run id.
    """
    active = _ACTIVE
    if active is None:
        return install(
            settings,
            locks=locks,
            run_id=run_id,
            label=label,
            stage=stage,
            exiter=exiter,
        )
    if run_id and not active.run_id:
        active.run_id = run_id
    for path in locks:
        path = Path(path)
        if path not in active.locks:
            active.locks.append(path)
    return active, {
        "installed": active.callback is not None,
        "detail": "reused the handler this process already installed",
        "platform": os.name,
        "reused": True,
    }


def describe(status: dict[str, Any]) -> str:
    return "console guard " + (
        "installed" if status.get("installed") else f"inert ({status.get('detail', 'unknown')})"
    )


def self_test() -> int:
    """Print what the guard would do here, then detach so the probe leaves nothing behind."""
    print(f"platform: {sys.platform} (os.name={os.name})")
    print("events handed back to Python: " + ", ".join(sorted(UNWIND_EVENTS)))
    print("events cleaned up and exited from: " + ", ".join(sorted(TERMINAL_EVENTS)))
    guard, status = install(None, locks=[], run_id="")
    print(describe(status))
    if status.get("platform") == "nt":
        print(f"console window: {status.get('console_window')}")
        if status.get("console_window") == "none":
            print(
                "A process with no console is given no console events, so the guard cannot be the "
                "whole answer for a task launched headless by the scheduler; it is the answer for "
                "a pass that shares a window with something. scripts\\startup.cmd path walks it."
            )
    guard.uninstall()
    return 0


if __name__ == "__main__":
    raise SystemExit(self_test())
