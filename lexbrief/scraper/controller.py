"""Run selected scrapers with locking, backups, merging and a run report.

The controller is the only place that owns cross-source policy. Each source still
decides how to discover and extract; this module decides what runs, how politely,
what happens to the previous corpus, and how a run is summarised.

Exit codes:

* ``0`` — every selected source finished with no discovery or article failures
* ``1`` — at least one source was partial or failed
* ``2`` — the selection, the lock or the arguments were rejected before crawling
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

from lexbrief import __version__
from lexbrief import maintenance
from lexbrief.config import DOMAINS, Settings
from lexbrief.locks import LockHeld, acquire, release
from lexbrief.scraper import raw_store
from lexbrief.scraper.base import DiscoveredItem, SourceSpec
from lexbrief.scraper.extract import extract_article
from lexbrief.scraper.html import HtmlScraper
from lexbrief.scraper.http import FetchError, PoliteSession
from lexbrief.scraper.registry import SOURCES, resolve_selection, source_names
from lexbrief.scraper.rss import RssScraper

DEFAULT_RETRIES = 3


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lexbrief-scrape",
        description=(
            "Run LexBrief scrapers. Select one source, a whole domain, or all of "
            "them; articles merge into data/raw/<source>/articles.json."
        ),
    )
    parser.add_argument(
        "--source",
        action="append",
        default=[],
        metavar="NAME",
        help="source name, repeatable or comma-separated (see --list-sources)",
    )
    parser.add_argument(
        "--domain",
        action="append",
        default=[],
        metavar="DOMAIN",
        help=f"domain to run, e.g. {', '.join(DOMAINS)}",
    )
    parser.add_argument("--all", action="store_true", help="run every registered source")
    parser.add_argument(
        "--list-sources", action="store_true", help="print the registry and exit"
    )
    parser.add_argument(
        "--limit", type=int, default=None, metavar="N", help="articles per source"
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=None,
        metavar="N",
        help="listing pages per source (each source caps the effective value)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=None,
        metavar="SECONDS",
        help="minimum gap between requests (default from settings)",
    )
    parser.add_argument(
        "--timeout", type=float, default=None, metavar="SECONDS", help="HTTP read timeout"
    )
    parser.add_argument(
        "--retries", type=int, default=None, metavar="N", help="attempts per URL"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the plan without touching the network or writing files",
    )
    parser.add_argument("--force-lock", action="store_true", help="replace a stale lock")
    parser.add_argument(
        "--no-backup", action="store_true", help="do not copy the previous articles file"
    )
    parser.add_argument("--json", action="store_true", help="print the plan or report as JSON")
    return parser


def _run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _effective_pages(spec: SourceSpec, requested: int | None) -> int:
    if requested is None:
        return max(1, spec.max_pages_cap)
    return max(1, min(int(requested), max(1, spec.max_pages_cap)))


def _plan(specs: Sequence[SourceSpec], settings: Settings, args: argparse.Namespace) -> list[dict[str, Any]]:
    limit = args.limit if args.limit and args.limit > 0 else settings.max_items_per_source
    plan: list[dict[str, Any]] = []
    for spec in specs:
        articles_path, failed_path = raw_store.source_files(settings.raw_root, spec.name)
        plan.append(
            {
                "name": spec.name,
                "domain": spec.domain,
                "display_name": spec.display_name,
                "kind": spec.kind,
                "limit": limit,
                "max_pages": _effective_pages(spec, args.max_pages),
                "feeds": list(spec.feeds),
                "listings": list(spec.listings),
                "articles_file": str(articles_path),
                "failed_file": str(failed_path),
            }
        )
    return plan


def _print_plan(plan: Iterable[dict[str, Any]]) -> None:
    for entry in plan:
        print(
            f"{entry['name']:<16} {entry['domain']:<11} {entry['kind']:<5} "
            f"limit={entry['limit']:<4} pages={entry['max_pages']:<2} "
            f"-> {entry['articles_file']}"
        )


def _lock_path(settings: Settings) -> Path:
    return (settings.logs_root / "scraper" / "controller.lock").resolve()


def _backup_articles(
    articles_path: Path,
    settings: Settings,
    source: str,
    run_id: str,
) -> Path:
    backup_dir = (settings.data_root / "raw_backups" / source).resolve()
    backup_dir.mkdir(parents=True, exist_ok=True)
    destination = backup_dir / f"articles-{run_id}.json"
    shutil.copy2(articles_path, destination)
    return destination


def _dedupe(items: Iterable[DiscoveredItem]) -> list[DiscoveredItem]:
    seen: set[str] = set()
    unique: list[DiscoveredItem] = []
    for item in items:
        if item.url in seen:
            continue
        seen.add(item.url)
        unique.append(item)
    return unique


def _discovery_failures(errors: Iterable[dict[str, str]]) -> list[dict[str, Any]]:
    return [
        raw_store.normalize_failure(
            str(error.get("url", "")),
            stage=str(error.get("stage", "discover")),
            category=error.get("category"),
            reason=str(error.get("reason", "discovery failed")),
        )
        for error in errors
    ]


def _engine(spec: SourceSpec, session: PoliteSession, limit: int, pages: int):
    if spec.kind == "rss":
        return RssScraper(spec, session, limit=limit, max_pages=pages)
    return HtmlScraper(spec, session, limit=limit, max_pages=pages)


def run_source(
    spec: SourceSpec,
    settings: Settings,
    *,
    run_id: str,
    limit: int,
    max_pages: int,
    delay: float,
    timeout: float,
    retries: int,
    no_backup: bool = False,
    session: PoliteSession | None = None,
) -> dict[str, Any]:
    """Crawl one source and return its report entry.

    A session may be injected by tests; otherwise one is created and closed here.
    """
    started = time.monotonic()
    articles_path, failed_path = raw_store.source_files(settings.raw_root, spec.name)
    own_session = session is None
    if session is None:
        session = PoliteSession(
            user_agent=spec.user_agent or settings.http_user_agent,
            timeout=timeout,
            delay=delay,
            retries=retries,
        )

    failures: list[dict[str, Any]] = []
    discovered: list[DiscoveredItem] = []
    engine_kind = spec.kind

    try:
        engine = _engine(spec, session, limit, max_pages)
        try:
            discovered = engine.discover()
        except FetchError as exc:
            failures.append(
                raw_store.normalize_failure(exc.url, stage="discover", reason=exc.reason)
            )
        else:
            failures.extend(_discovery_failures(engine.errors))

        if not discovered and spec.kind == "rss" and spec.listings:
            engine_kind = "html_fallback"
            fallback = HtmlScraper(spec, session, limit=limit, max_pages=max_pages)
            try:
                discovered = fallback.discover()
            except FetchError as exc:
                failures.append(
                    raw_store.normalize_failure(
                        exc.url, stage="discover", reason=f"feed and listing failed: {exc.reason}"
                    )
                )
            else:
                failures.extend(_discovery_failures(fallback.errors))

        unique = _dedupe(discovered)
        candidates = unique[:limit]

        records: list[dict[str, Any]] = []
        for item in candidates:
            try:
                html = session.get_text(item.url)
            except FetchError as exc:
                failures.append(
                    raw_store.normalize_failure(
                        item.url,
                        stage="article",
                        category=item.category,
                        reason=exc.reason,
                    )
                )
                continue
            try:
                record = extract_article(spec, html, item.url, fallback=item)
            except Exception as exc:  # a broken page must not abort the source
                failures.append(
                    raw_store.normalize_failure(
                        item.url,
                        stage="extract",
                        category=item.category,
                        reason=f"{type(exc).__name__}: {exc}",
                    )
                )
                continue
            if record is None:
                failures.append(
                    raw_store.normalize_failure(
                        item.url,
                        stage="extract",
                        category=item.category,
                        reason="no title extracted",
                    )
                )
                continue
            records.append(record)

        existing = raw_store.load_articles(articles_path)
        merged = raw_store.merge_and_sort(raw_store.index_by_url(existing), records)

        backup: Path | None = None
        if existing and records and not no_backup:
            backup = _backup_articles(articles_path, settings, spec.name, run_id)
            # One full copy per source per run used to grow without bound: 312 MB
            # against a 30 MB database. Retention is applied as copies arrive.
            maintenance.prune_directory(
                backup.parent,
                keep=settings.raw_backup_keep,
                max_bytes=settings.raw_backup_max_mb * 1024 * 1024,
            )

        if records or not articles_path.exists():
            raw_store.save_articles(articles_path, merged)
        raw_store.save_failures(failed_path, failures)
    finally:
        if own_session:
            session.close()

    if not records:
        status = "failed" if failures else "empty"
    elif failures:
        status = "partial"
    else:
        status = "ok"

    return {
        "name": spec.name,
        "domain": spec.domain,
        "status": status,
        "engine": engine_kind,
        "discovered": len(unique),
        "attempted": len(candidates),
        "stored": len(records),
        "merged_total": len(merged),
        "failures": failures,
        "articles_file": str(articles_path),
        "failed_file": str(failed_path),
        "backup_file": str(backup) if backup else "",
        "duration_seconds": round(time.monotonic() - started, 2),
    }


def _print_source(entry: dict[str, Any], index: int, total: int) -> None:
    print(
        f"[{index}/{total}] {entry['name']} ({entry['domain']}) {entry['status']} — "
        f"discovered {entry['discovered']}, stored {entry['stored']}, "
        f"failed {len(entry['failures'])}, total {entry['merged_total']} "
        f"({entry['duration_seconds']}s)"
    )
    print(f"    articles: {entry['articles_file']}")
    print(f"    failed:   {entry['failed_file']}")
    if entry["backup_file"]:
        print(f"    backup:   {entry['backup_file']}")


def run_selection(
    specs: Sequence[SourceSpec],
    settings: Settings,
    *,
    run_id: str,
    limit: int | None = None,
    max_pages: int | None = None,
    delay: float | None = None,
    timeout: float | None = None,
    retries: int = DEFAULT_RETRIES,
    no_backup: bool = False,
    force_lock: bool = False,
    reclaim_stale: bool = False,
    progress: bool = True,
) -> dict[str, Any]:
    """Crawl every selected source under the controller lock and return the report.

    Raises :class:`LockHeld` when another crawl owns the lock. A failing source is
    recorded and the selection continues; only the lock and report path can abort.
    """
    limit = limit if limit and limit > 0 else settings.max_items_per_source
    delay = settings.polite_delay_seconds if delay is None else max(0.0, delay)
    timeout = settings.http_timeout_seconds if timeout is None else max(1.0, timeout)
    retries = max(1, retries)

    lock = _lock_path(settings)
    acquire(lock, force=force_lock, reclaim_stale=reclaim_stale, label="another scrape")

    started_at = datetime.now(timezone.utc).isoformat()
    started = time.monotonic()
    results: list[dict[str, Any]] = []
    try:
        for index, spec in enumerate(specs, start=1):
            pages = _effective_pages(spec, max_pages)
            try:
                entry = run_source(
                    spec,
                    settings,
                    run_id=run_id,
                    limit=limit,
                    max_pages=pages,
                    delay=delay,
                    timeout=timeout,
                    retries=retries,
                    no_backup=no_backup,
                )
            except Exception as exc:  # one source must not abort the selection
                entry = {
                    "name": spec.name,
                    "domain": spec.domain,
                    "status": "failed",
                    "engine": spec.kind,
                    "discovered": 0,
                    "attempted": 0,
                    "stored": 0,
                    "merged_total": 0,
                    "failures": [
                        raw_store.normalize_failure(
                            spec.base_url,
                            stage="run",
                            reason=f"{type(exc).__name__}: {exc}",
                        )
                    ],
                    "articles_file": str(
                        raw_store.source_files(settings.raw_root, spec.name)[0]
                    ),
                    "failed_file": str(
                        raw_store.source_files(settings.raw_root, spec.name)[1]
                    ),
                    "backup_file": "",
                    "duration_seconds": 0.0,
                }
            results.append(entry)
            if progress:
                _print_source(entry, index, len(specs))
    finally:
        release(lock)

    report = {
        "run_id": run_id,
        "version": __version__,
        "started_at": started_at,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "duration_seconds": round(time.monotonic() - started, 2),
        "settings": {
            "limit": limit,
            "delay": delay,
            "timeout": timeout,
            "retries": retries,
            "max_pages": max_pages,
            "data_root": str(settings.data_root),
        },
        "sources": results,
    }

    report_path = (settings.reports_root / "scraper" / f"{run_id}.json").resolve()
    report_error = ""
    try:
        raw_store.save_json(report_path, report)
    except OSError as exc:
        report_error = f"could not write report {report_path}: {exc}"
    report["report_file"] = str(report_path)
    report["report_error"] = report_error
    return report


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.list_sources:
        for name in source_names():
            spec = SOURCES[name]
            print(f"{name:<16} {spec.domain:<11} {spec.kind:<5} {spec.display_name}")
        return 0

    try:
        specs = resolve_selection(args.source, args.domain, select_all=args.all)
    except ValueError as exc:
        print(f"lexbrief-scrape: {exc}", file=sys.stderr)
        return 2

    settings = Settings.from_env()
    limit = args.limit if args.limit and args.limit > 0 else settings.max_items_per_source
    delay = settings.polite_delay_seconds if args.delay is None else max(0.0, args.delay)
    timeout = (
        settings.http_timeout_seconds if args.timeout is None else max(1.0, args.timeout)
    )
    retries = DEFAULT_RETRIES if args.retries is None else max(1, args.retries)

    plan = _plan(specs, settings, args)

    if args.dry_run:
        if args.json:
            print(
                json.dumps(
                    {
                        "dry_run": True,
                        "version": __version__,
                        "limit": limit,
                        "delay": delay,
                        "timeout": timeout,
                        "retries": retries,
                        "sources": plan,
                    },
                    indent=2,
                )
            )
        else:
            print(
                f"dry run: {len(plan)} source(s), limit={limit}, delay={delay}s, "
                f"timeout={timeout}s, retries={retries}; nothing will be fetched or written"
            )
            _print_plan(plan)
        return 0

    run_id = _run_id()
    try:
        report = run_selection(
            specs,
            settings,
            run_id=run_id,
            limit=limit,
            max_pages=args.max_pages,
            delay=delay,
            timeout=timeout,
            retries=retries,
            no_backup=args.no_backup,
            force_lock=args.force_lock,
            progress=not args.json,
        )
    except LockHeld as exc:
        print(f"lexbrief-scrape: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(
            f"lexbrief-scrape: cannot create lock {_lock_path(settings)}: {exc}",
            file=sys.stderr,
        )
        return 2

    results = report["sources"]
    report_path = report["report_file"]
    if report["report_error"]:
        print(f"lexbrief-scrape: {report['report_error']}", file=sys.stderr)

    healthy = sum(1 for entry in results if entry["status"] in {"ok", "empty"})
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"run {run_id}: {healthy}/{len(results)} source(s) without failures; report {report_path}")

    return 0 if healthy == len(results) else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
