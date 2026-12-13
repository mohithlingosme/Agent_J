"""Command line for the review-and-publish workflow.

    lexbrief-publish list-pending
    lexbrief-publish approve brf_...
    lexbrief-publish reject brf_... --reason "wrong cluster"
    lexbrief-publish log --limit 20

``approve`` is the only command that makes a brief public: it exports the brief,
rebuilds the index and feed, then runs the configured deploy command. ``reject``
deletes the brief row, its exported files and its social packs for good.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Sequence

from lexbrief import __version__
from lexbrief.actionlog import read_actions
from lexbrief.backup import backup_database, last_backup
from lexbrief.config import Settings
from lexbrief.deploy import MODES
from lexbrief.publishing import PublishError, approve_brief, reject_brief
from lexbrief.storage.repo import Repository, connect

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_FAILED = 1


def _brief_line(row: dict[str, Any]) -> str:
    sources = int(row.get("source_count") or row.get("article_count") or 0)
    stamp = str(row.get("created_at") or row.get("event_date") or "")[:10]
    headline = str(row.get("headline") or "(untitled)").replace("\n", " ")
    if len(headline) > 88:
        headline = headline[:85] + "..."
    return (
        f"{row['brief_id']}  {stamp}  src={sources:<2}  "
        f"{row.get('domain') or '-':<10}  {headline}"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lexbrief-publish",
        description="Review pending briefs, approve (publish + deploy) or reject them.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    pending = sub.add_parser("list-pending", help="briefs waiting for approval")
    pending.add_argument("--limit", type=int, default=50, metavar="N")
    pending.add_argument("--json", action="store_true")

    published = sub.add_parser("list-published", help="briefs already published")
    published.add_argument("--limit", type=int, default=50, metavar="N")
    published.add_argument("--json", action="store_true")

    approve = sub.add_parser("approve", help="publish one brief, export and deploy")
    approve.add_argument("identifier", help="brief id (brf_...) or event id (evt_...)")
    approve.add_argument(
        "--no-deploy",
        action="store_true",
        help="write the export but skip the deploy command",
    )
    approve.add_argument(
        "--deploy-mode",
        choices=MODES,
        default=None,
        help="override LEXBRIEF_DEPLOY_MODE for this action",
    )
    approve.add_argument(
        "--override-reason",
        default="",
        metavar="TEXT",
        help=(
            "required when the verification report does not clear the brief; stored in the"
            " action log beside the report it answers to"
        ),
    )
    approve.add_argument("--json", action="store_true")

    reject = sub.add_parser("reject", help="permanently delete one brief and its files")
    reject.add_argument("identifier", help="brief id (brf_...) or event id (evt_...)")
    reject.add_argument("--reason", default="", help="note stored in the action log")
    reject.add_argument("--json", action="store_true")

    backup = sub.add_parser("backup", help="copy the database into data/backups")
    backup.add_argument("--json", action="store_true")

    log = sub.add_parser("log", help="show the action log, newest first")
    log.add_argument("--limit", type=int, default=30, metavar="N")
    log.add_argument("--json", action="store_true")
    return parser


def _cmd_list(args: argparse.Namespace, rows: list[dict[str, Any]]) -> int:
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return EXIT_OK
    if not rows:
        print("no briefs")
        return EXIT_OK
    for row in rows:
        print(_brief_line(row))
    return EXIT_OK


def _cmd_approve(args: argparse.Namespace, settings: Settings, repo: Repository) -> int:
    try:
        result = approve_brief(
            settings,
            repo,
            args.identifier,
            actor="cli",
            deploy=not args.no_deploy,
            deploy_mode=args.deploy_mode,
            override_reason=args.override_reason,
        )
    except PublishError as exc:
        print(f"lexbrief-publish: {exc}", file=sys.stderr)
        return EXIT_FAILED
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    elif result["status"] == "published":
        deploy = result.get("deploy") or {}
        detail = deploy.get("mode") or "none"
        if deploy.get("output"):
            detail += f" ({deploy['output'].splitlines()[-1][:120]})"
        verification = result.get("verification") or {}
        if verification.get("overridden"):
            print(
                f"verification: {verification.get('reason', '')} "
                f"— overridden: {verification.get('override_reason', '')}"
            )
        elif verification.get("status") == "failed":
            print(f"verification: FAILED — {verification.get('error', '')}")
        print(
            f"published {result['brief_id']} at {result['published_at']} "
            f"deploy={detail}"
        )
    else:
        deploy = result.get("deploy") or {}
        print(
            f"publish failed for {result['brief_id']}: "
            f"{deploy.get('error') or 'deploy failed'}; it is pending again",
            file=sys.stderr,
        )
        return EXIT_FAILED
    return EXIT_OK


def _cmd_reject(args: argparse.Namespace, settings: Settings, repo: Repository) -> int:
    try:
        result = reject_brief(
            settings,
            repo,
            args.identifier,
            actor="cli",
            reason=args.reason,
        )
    except PublishError as exc:
        print(f"lexbrief-publish: {exc}", file=sys.stderr)
        return EXIT_FAILED
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(
            f"rejected {result['brief_id']}: "
            f"{len(result['removed_files'])} file(s) removed, brief deleted"
        )
    return EXIT_OK


def _cmd_log(args: argparse.Namespace, settings: Settings) -> int:
    records = read_actions(settings, limit=args.limit)
    if args.json:
        print(json.dumps(records, indent=2, ensure_ascii=False))
        return EXIT_OK
    if not records:
        print("action log is empty")
        return EXIT_OK
    for record in records:
        actor = record.get("actor") or "-"
        status = record.get("status") or "-"
        target = record.get("brief_id") or record.get("event_id") or ""
        print(
            f"{record.get('ts', '?')}  {actor:<8} {record.get('action', '?'):<8} "
            f"{status:<14} {target}  {record.get('detail') or ''}".rstrip()
        )
    return EXIT_OK


def _configure_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (LookupError, ValueError, OSError):
            pass


def main(argv: Sequence[str] | None = None) -> int:
    _configure_console()
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    if args.command == "log":
        return _cmd_log(args, settings)
    if args.command == "backup":
        try:
            path = backup_database(settings, reason="cli")
        except Exception as exc:
            print(f"lexbrief-publish: backup failed: {exc}", file=sys.stderr)
            return EXIT_FAILED
        if args.json:
            print(json.dumps({"path": str(path), **({"last": last_backup(settings)} or {})}, indent=2))
        else:
            print(f"backup {path}")
        return EXIT_OK
    try:
        connection = connect(settings.database_file)
    except Exception as exc:
        print(f"lexbrief-publish: cannot open {settings.database_file}: {exc}", file=sys.stderr)
        return EXIT_USAGE
    repo = Repository(connection)
    try:
        if args.command == "list-pending":
            return _cmd_list(args, repo.list_pending(limit=args.limit))
        if args.command == "list-published":
            return _cmd_list(args, repo.list_published(limit=args.limit))
        if args.command == "approve":
            return _cmd_approve(args, settings, repo)
        if args.command == "reject":
            return _cmd_reject(args, settings, repo)
    finally:
        connection.close()
    return EXIT_USAGE


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
