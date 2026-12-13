#!/usr/bin/env python3
"""Run one full LexBrief journalist pass from a checkout, without installing.

The pass itself is :func:`lexbrief.orchestrator.main`. This wrapper adds two things before it and
nothing after it: a daily copy of the database, so the safety net is kept by the calendar rather
than only by actions that might destroy something, and a console control handler, so that when the
owner's session ends this pass it says so and lets go of its lock instead of vanishing.

:func:`lexbrief.backup.backup_if_stale` exists because the scheduled pass writes briefs, events and
claim rows and calls no backup -- every backup call in the platform is attached to an approve, a
reject or a CLI write. The live install measured twelve hours between copies as a result. The call is
wrapped in a bare except on purpose: a copy that will not fit on the volume is a bad reason to skip
the day's journalism, and the run must never fail because of the thing meant to protect it. Skipped
under ``--dry-run``, which promises to write nothing.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def cover_the_gap(argv: list[str] | None = None) -> str:
    """Take a copy when the newest one is older than the allowance. Returns a line to print."""
    args = list(sys.argv[1:] if argv is None else argv)
    if any(arg.startswith("--dry-run") for arg in args):
        return "backup    skipped  --dry-run writes nothing, and neither does this"
    try:
        from lexbrief.backup import backup_if_stale
        from lexbrief.config import Settings

        report = backup_if_stale(
            Settings.from_env(), reason="scheduled journalist pass", apply=True
        )
        head = "taken  " if report["taken"] else "skipped"
        return f"backup    {head}  {report['note']}"
    except Exception as exc:  # noqa: BLE001 - the pass must not depend on a copy
        return f"backup    skipped  {type(exc).__name__}: {exc}"


def main(argv: list[str] | None = None) -> int:
    print(cover_the_gap(argv))

    from lexbrief.config import Settings
    from lexbrief.console_guard import describe, install
    from lexbrief.orchestrator import _journalist_lock_path
    from lexbrief.orchestrator import main as run

    # The scheduled task runs inside the owner's logon session, so the session can end this pass
    # from the outside. Install the handler before the orchestrator takes its lock; the lock path
    # is predictable, the run id is not, and the orchestrator adds that one itself.
    try:
        settings = Settings.from_env()
        guard, status = install(
            settings, locks=[_journalist_lock_path(settings)]
        )
        print(describe(status))
    except Exception as exc:  # noqa: BLE001 - a pass must not fail because a guard did not install
        print(f"console guard inert  {type(exc).__name__}: {exc}")

    return run(argv) if argv is not None else run()


if __name__ == "__main__":
    raise SystemExit(main())
