"""Reclaim orphan locks, abandon dead run rows and cap raw backup growth.

    .venv\\Scripts\\python.exe scripts\\maintenance.py --dry-run
    .venv\\Scripts\\python.exe scripts\\maintenance.py
    .venv\\Scripts\\python.exe scripts\\maintenance.py --json

Applying takes a verified SQLite backup first, because the run-row update writes
to the live database. Nothing here touches articles. Events and briefs are read,
and one write is possible: an event whose last brief exists only because a *deferral*
(written before #102, when "could not try" was stored as "the model answered badly")
retired it goes back to ``pending`` and its placeholder brief is removed. A dry run
names those events instead of moving them.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lexbrief.backup import backup_database  # noqa: E402
from lexbrief.config import Settings  # noqa: E402
from lexbrief.maintenance import format_report, run_maintenance, summarize  # noqa: E402
from lexbrief.storage.repo import Repository, connect  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="maintenance",
        description="LexBrief housekeeping: orphan locks, dead run rows, raw backup growth.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="report what would change without touching anything",
    )
    parser.add_argument(
        "--no-backup",
        action="store_true",
        help="skip the SQLite backup taken before applying changes",
    )
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    parser.add_argument(
        "--keep",
        type=int,
        default=None,
        metavar="N",
        help="raw backup copies to keep per source (default: from config)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    apply = not args.dry_run

    connection = None
    repo: Repository | None = None
    try:
        connection = connect(settings.database_file)
        repo = Repository(connection)
    except Exception as exc:
        print(f"database unavailable: {exc}", file=sys.stderr)

    backup_path = None
    if apply and repo is not None and not args.no_backup:
        try:
            backup_path = backup_database(settings, reason="before-maintenance")
        except Exception as exc:
            print(f"backup failed, refusing to write: {exc}", file=sys.stderr)
            if connection is not None:
                connection.close()
            return 1

    try:
        report = run_maintenance(
            settings,
            repo,
            grace_seconds=settings.run_grace_minutes * 60,
            keep=(
                settings.raw_backup_keep
                if args.keep is None
                else max(0, int(args.keep))
            ),
            max_bytes=settings.raw_backup_max_mb * 1024 * 1024,
            apply=apply,
        )
        if args.dry_run:
            report["summary"] = summarize(
                settings, repo, grace_seconds=settings.run_grace_minutes * 60
            )
        if backup_path is not None:
            report["backup_file"] = str(backup_path)
    finally:
        if connection is not None:
            connection.close()

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
    else:
        print(format_report(report))
        if report.get("backup_file"):
            print(f"backup: {report['backup_file']}")
        if not apply:
            print("dry run: nothing was changed")
    return 0 if report.get("status") in {"ok", "skipped"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
