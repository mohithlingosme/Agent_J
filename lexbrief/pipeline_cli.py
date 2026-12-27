"""LexBrief processing and brief-generation command line.

    lexbrief-pipeline process-new
    lexbrief-pipeline generate-briefs --limit 2
    lexbrief-pipeline list-briefs

``process-new`` never touches the model. ``generate-briefs`` takes a process lock
and generates one brief at a time; a second process is refused rather than queued.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from lexbrief import __version__
from lexbrief.ai.client import OllamaClient, OllamaError
from lexbrief.ai.generator import generate_pending
from lexbrief.config import Settings
from lexbrief.locks import LockHeld, acquire, release
from lexbrief.processing.pipeline import process_new
from lexbrief.runlog import append_log
from lexbrief.scraper import raw_store
from lexbrief.storage.repo import Repository, connect
from lexbrief.sysinfo import system_memory

EXIT_OK = 0
EXIT_PARTIAL = 1
EXIT_USAGE = 2


def _run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def _started_at() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _lock_path(settings: Settings) -> Path:
    return (settings.logs_root / "ai" / "generate.lock").resolve()


def _write_report(settings: Settings, run_id: str, name: str, report: dict[str, Any]) -> Path:
    path = (settings.reports_root / "pipeline" / f"{run_id}-{name}.json").resolve()
    raw_store.save_json(path, report)
    return path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lexbrief-pipeline",
        description=(
            "Clean new scraped articles into SQLite, cluster them into events and "
            "write signature briefs with the local deepseek-r1 model."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    process = sub.add_parser(
        "process-new",
        help="clean, tag and cluster articles that are not in the database yet",
    )
    process.add_argument(
        "--raw-root",
        type=Path,
        default=None,
        help="override the raw corpus root (default: LEXBRIEF_RAW_ROOT)",
    )
    process.add_argument("--dry-run", action="store_true", help="count only; write nothing")
    process.add_argument("--json", action="store_true", help="print the report as JSON")

    briefs = sub.add_parser(
        "generate-briefs",
        help="generate one brief per pending event, newest first",
    )
    briefs.add_argument("--limit", type=int, default=1, metavar="N", help="events to process")
    briefs.add_argument(
        "--event",
        action="append",
        default=[],
        metavar="ID",
        help="restrict to an event id (repeatable)",
    )
    briefs.add_argument("--dry-run", action="store_true", help="show the queue without calling the model")
    briefs.add_argument("--json", action="store_true", help="print the report as JSON")
    briefs.add_argument("--force-lock", action="store_true", help="replace a stale generate lock")

    listing = sub.add_parser("list-briefs", help="print stored briefs")
    listing.add_argument("--limit", type=int, default=20, metavar="N")
    listing.add_argument(
        "--status",
        choices=("ok", "error", "all"),
        default="ok",
        help="brief status to include (default: ok)",
    )
    listing.add_argument("--json", action="store_true", help="print JSON rows")
    return parser


def _cmd_process_new(args: argparse.Namespace, settings: Settings, repo: Repository) -> int:
    run_id = _run_id()
    started_at = _started_at()
    if not args.dry_run:
        repo.start_run(run_id, "process-new", started_at)
    report = {
        "run_id": run_id,
        "version": __version__,
        "started_at": started_at,
        "model": settings.model,
    }
    try:
        result = process_new(
            repo.conn,
            settings,
            raw_root=args.raw_root,
            dry_run=args.dry_run,
        )
    except Exception as exc:
        finish = _started_at()
        report.update(
            finished_at=finish,
            status="failed",
            error=f"{type(exc).__name__}: {exc}",
        )
        if not args.dry_run:
            repo.finish_run(run_id, status="failed", stats=report, error=report["error"], finished_at=finish)
            append_log(settings, "pipeline", f"process-new failed: {report['error']}")
        print(f"process-new: {report['error']}", file=sys.stderr)
        return EXIT_PARTIAL

    report.update(result)
    report["finished_at"] = _started_at()
    report["status"] = "ok"
    path = None
    if not args.dry_run:
        path = _write_report(settings, run_id, "process", report)
        repo.finish_run(run_id, status="ok", stats=result, finished_at=report["finished_at"])
        totals = result["totals"]
        append_log(
            settings,
            "pipeline",
            f"process-new run={run_id} new={totals['new']} duplicates={totals['duplicates']} "
            f"events_created={totals['events_created']}",
        )

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        totals = result["totals"]
        print(
            f"process-new: seen {totals['seen']}, new {totals['new']}, "
            f"duplicates {totals['duplicates']}, skipped {totals['skipped']}; "
            f"events +{totals['events_created']} "
            f"({totals['articles_clustered']} articles clustered, "
            f"{totals['attached_existing']} attached to existing events)"
        )
        for source, stats in result["sources"].items():
            if stats["seen"]:
                print(
                    f"  {source:<16} seen {stats['seen']:<3} new {stats['new']:<3} "
                    f"dup {stats['duplicates']:<3} skipped {stats['skipped']:<3}"
                )
        if path is not None:
            print(f"report: {path}")
    return EXIT_OK


def _generate_status(report: dict[str, Any]) -> str:
    if report.get("aborted") or report["failed"]:
        return "partial" if report["generated"] else "failed"
    if report["generated"] == 0:
        return "empty"
    return "ok"


def _cmd_generate_briefs(args: argparse.Namespace, settings: Settings, repo: Repository) -> int:
    if args.limit < 1:
        print("--limit must be at least 1", file=sys.stderr)
        return EXIT_USAGE

    lock = _lock_path(settings)
    if not args.dry_run:
        try:
            acquire(lock, force=args.force_lock, label="another brief job")
        except (LockHeld, OSError) as exc:
            print(f"lexbrief-pipeline: {exc}", file=sys.stderr)
            return EXIT_USAGE

    run_id = _run_id()
    started_at = _started_at()
    memory_before = system_memory()
    if not args.dry_run:
        repo.start_run(run_id, "generate-briefs", started_at)
    report: dict[str, Any] = {
        "run_id": run_id,
        "version": __version__,
        "started_at": started_at,
        "memory_before": memory_before,
    }

    try:
        client = None
        if not args.dry_run:
            client = OllamaClient(settings)
            try:
                client.ensure_ready()
            except OllamaError as exc:
                finish = _started_at()
                report.update(
                    finished_at=finish,
                    status="failed",
                    error=str(exc),
                    generated=0,
                    failed=0,
                    skipped_low_ram=0,
                    aborted=str(exc),
                    events=[],
                )
                repo.finish_run(run_id, status="failed", stats=report, error=str(exc), finished_at=finish)
                append_log(settings, "ai", f"generate-briefs unavailable: {exc}")
                print(f"lexbrief-pipeline: {exc}", file=sys.stderr)
                return EXIT_USAGE

        result = generate_pending(
            settings,
            repo,
            limit=args.limit,
            event_ids=args.event or None,
            dry_run=args.dry_run,
            client=client,
        )
    except Exception as exc:
        finish = _started_at()
        report.update(
            finished_at=finish,
            status="failed",
            error=f"{type(exc).__name__}: {exc}",
        )
        if not args.dry_run:
            repo.finish_run(run_id, status="failed", stats=report, error=report["error"], finished_at=finish)
        print(f"lexbrief-pipeline: {report['error']}", file=sys.stderr)
        return EXIT_PARTIAL
    finally:
        if not args.dry_run:
            release(lock)

    report.update(result)
    report["finished_at"] = _started_at()
    report["memory_after"] = system_memory()
    report["status"] = _generate_status(result)
    path = None
    if not args.dry_run:
        path = _write_report(settings, run_id, "briefs", report)
        repo.finish_run(
            run_id,
            status=report["status"],
            stats=result,
            error=result.get("aborted") or "",
            finished_at=report["finished_at"],
        )
        append_log(
            settings,
            "pipeline",
            f"generate-briefs run={run_id} generated={result['generated']} "
            f"failed={result['failed']} skipped_low_ram={result['skipped_low_ram']}",
        )

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        if result.get("dry_run"):
            print(f"dry run: {result['requested']} pending event(s), limit={result['limit']}; no model call")
        for entry in result["events"]:
            if entry["status"] == "planned":
                print(
                    f"  planned {entry['event_id']} [{entry['domain']}] "
                    f"{entry['article_count']} source(s): {entry['title']}"
                )
            elif entry["status"] == "ok":
                print(
                    f"  ok      {entry['event_id']} {entry['word_count']} words: "
                    f"{entry['headline']}"
                )
            else:
                print(f"  {entry['status']:<7} {entry['event_id']}: {entry.get('error', '')}")
        if not result.get("dry_run"):
            print(
                f"generate-briefs: requested {result['requested']}, generated "
                f"{result['generated']}, failed {result['failed']}, "
                f"skipped low RAM {result['skipped_low_ram']}"
            )
            if path is not None:
                print(f"report: {path}")

    if result["failed"] or result.get("aborted") or result["skipped_low_ram"]:
        return EXIT_PARTIAL
    return EXIT_OK


def _cmd_list_briefs(args: argparse.Namespace, settings: Settings, repo: Repository) -> int:
    if args.limit < 1:
        print("--limit must be at least 1", file=sys.stderr)
        return EXIT_USAGE
    status = None if args.status == "all" else args.status
    rows = repo.list_briefs(limit=args.limit, status=status)
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return EXIT_OK
    if not rows:
        print("no briefs")
        return EXIT_OK
    for row in rows:
        print(
            f"[{row['brief_id']}] [{row['domain']}] {row['status']} "
            f"{row['word_count']} words — {row['headline']}"
        )
        print(
            f"  event {row['event_id']} | {row['article_count']} source(s) | "
            f"updated {row['updated_at']} | {row['model']}"
        )
        lead = " ".join((row.get("lead") or "").split())
        if lead:
            print(f"  {lead[:240]}{'…' if len(lead) > 240 else ''}")
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    try:
        connection = connect(settings.database_file)
    except Exception as exc:
        print(f"lexbrief-pipeline: cannot open {settings.database_file}: {exc}", file=sys.stderr)
        return EXIT_USAGE
    repo = Repository(connection)
    try:
        if args.command == "process-new":
            return _cmd_process_new(args, settings, repo)
        if args.command == "generate-briefs":
            return _cmd_generate_briefs(args, settings, repo)
        if args.command == "list-briefs":
            return _cmd_list_briefs(args, settings, repo)
    finally:
        connection.close()
    return EXIT_USAGE


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
