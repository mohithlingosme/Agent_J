"""LexBrief processing and brief-generation command line.

    lexbrief-pipeline process-new
    lexbrief-pipeline generate-briefs --limit 2
    lexbrief-pipeline list-briefs

``process-new`` never touches the model. ``generate-briefs`` takes a process lock
and generates one brief at a time; a second live process is refused rather than
started twice, and any request a refused or interrupted run had already prepared
stays in the ``jobs`` table for the next pass. ``status`` reports what the model
gateway last observed, without probing anything.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import quote

from lexbrief import __version__
from lexbrief.ai.client import OllamaError
from lexbrief.ai.gateway import ModelGateway, model_client
from lexbrief.ai.generator import generate_pending
from lexbrief.config import Settings
from lexbrief.feed import render_feed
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
    listing.add_argument(
        "--review",
        choices=("draft", "reviewed", "approved", "all"),
        default="all",
        help="review status to include (default: all)",
    )
    listing.add_argument("--json", action="store_true", help="print JSON rows")

    review = sub.add_parser("review-brief", help="change a successful brief's review status")
    review.add_argument(
        "identifier",
        help="event id (evt_...) or brief id (brf_...)",
    )
    review.add_argument(
        "--status",
        choices=("draft", "reviewed", "approved"),
        required=True,
        help="new review status",
    )
    review.add_argument("--json", action="store_true", help="print the updated row")

    export = sub.add_parser(
        "export-briefs", help="write approved briefs as one Markdown file each"
    )
    export.add_argument(
        "--review",
        choices=("approved", "reviewed", "all"),
        default="approved",
        help="review status to export (default: approved)",
    )
    export.add_argument(
        "--output",
        type=Path,
        default=None,
        metavar="DIR",
        help="output directory (default: data/exports/briefs)",
    )
    export.add_argument(
        "--limit",
        type=int,
        default=0,
        metavar="N",
        help="maximum briefs to export; 0 means all (default: 0)",
    )
    export.add_argument(
        "--since",
        default=None,
        metavar="YYYY-MM-DD",
        help="only briefs whose event date is on or after this day",
    )
    export.add_argument(
        "--index",
        choices=("daily", "weekly", "none"),
        default="daily",
        help="also write a linked Markdown index (default: daily)",
    )
    export.add_argument(
        "--force", action="store_true", help="overwrite existing Markdown files"
    )
    export.add_argument(
        "--feed-url",
        default=None,
        metavar="URL",
        help="base URL for brief links in feed.xml, sitemap.xml and each page's canonical URL"
        " (default: feed_url from the environment, which is the local viewer)",
    )
    export.add_argument("--json", action="store_true", help="print the export manifest")

    status = sub.add_parser("status", help="one line: last run, brief counts, free RAM")
    status.add_argument("--json", action="store_true", help="print the status object")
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
    if report.get("deferred"):
        # "The model was never asked" is its own outcome: no brief exists, the events are
        # still pending and the next pass retries them. Calling that ``failed`` is how a
        # busy laptop read as a broken generator.
        return "deferred"
    if report.get("aborted") or report["failed"]:
        return "partial" if report["generated"] else "failed"
    if report["generated"] == 0:
        return "empty"
    return "ok"


def _generate_error_line(result: dict[str, Any], status: str) -> str:
    """The one sentence a ``runs`` row needs when the pass did not simply work.

    The CLI used to write ``result["aborted"]`` and nothing else, so a pass whose events
    each failed for their own reasons — with no early abort — stored an empty error, the
    same hole the scheduled path had.
    """
    if status in ("ok", "empty"):
        return str(result.get("aborted") or "")
    parts: list[str] = []
    if result.get("deferred"):
        reason = next(
            (
                str(event.get("error") or "")
                for event in result.get("events") or []
                if event.get("status") == "deferred"
            ),
            "",
        )
        parts.append(
            f"{result['deferred']} event(s) stayed pending — the model was not asked"
            + (f": {reason}" if reason else "")
        )
    elif result.get("aborted"):
        parts.append(str(result["aborted"]))
    failures = [
        event for event in result.get("events") or [] if event.get("status") == "failed"
    ]
    if failures:
        listed = "; ".join(
            f"{event.get('event_id', '?')}: "
            f"{str(event.get('error') or 'no reason given')[:200]}"
            for event in failures[:3]
        )
        more = f" (+{len(failures) - 3} more)" if len(failures) > 3 else ""
        parts.append(f"{len(failures)} event(s) failed — {listed}{more}")
    if parts:
        return " | ".join(parts)
    return (
        f"status={status} with no reason recorded "
        f"(requested {result.get('requested', 0)}, failed {result.get('failed', 0)}, "
        f"low RAM {result.get('skipped_low_ram', 0)})"
    )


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
            client = model_client(settings, agent="journalist", stage="brief")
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
    error_line = _generate_error_line(result, report["status"])
    report["error"] = error_line or report.get("error", "")
    path = None
    if not args.dry_run:
        path = _write_report(settings, run_id, "briefs", report)
        repo.finish_run(
            run_id,
            status=report["status"],
            stats=result,
            error=error_line,
            finished_at=report["finished_at"],
        )
        append_log(
            settings,
            "pipeline",
            f"generate-briefs run={run_id} generated={result['generated']} "
            f"failed={result['failed']} deferred={result.get('deferred', 0)} "
            f"skipped_low_ram={result['skipped_low_ram']}",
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
            tail = f", deferred {result['deferred']}" if result.get("deferred") else ""
            print(
                f"generate-briefs: requested {result['requested']}, generated "
                f"{result['generated']}, failed {result['failed']}, "
                f"skipped low RAM {result['skipped_low_ram']}{tail}"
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
    review_status = None if args.review == "all" else args.review
    rows = repo.list_briefs(
        limit=args.limit, status=status, review_status=review_status
    )
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return EXIT_OK
    if not rows:
        print("no briefs")
        return EXIT_OK
    for row in rows:
        print(
            f"[{row['brief_id']}] [{row['domain']}] {row['status']}/"
            f"{row.get('review_status') or 'draft'} "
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


def _slug(value: str, *, limit: int = 64) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", (value or "").casefold()).strip("-")
    return text[:limit].rstrip("-") or "brief"


def _split_brief(row: dict[str, Any]) -> tuple[str, str, str]:
    lead = str(row.get("lead") or "")
    why = str(row.get("why_it_matters") or "")
    what = str(row.get("what_happened") or "")
    if not what:
        rest = str(row.get("body") or "").strip()
        if lead and rest.startswith(lead):
            rest = rest[len(lead) :].strip()
        if why and rest.endswith(why):
            rest = rest[: -len(why)].rstrip()
        what = rest
    return lead, what, why


def _json_list(value: object) -> list[str]:
    try:
        items = json.loads(str(value or "[]"))
    except json.JSONDecodeError:
        return []
    return [str(item) for item in items if item]


def _yaml_string(value: object) -> str:
    return json.dumps(str(value or ""), ensure_ascii=False)


def _brief_day(row: dict[str, Any]) -> str:
    value = str(row.get("event_date") or row.get("created_at") or "")[:10]
    return value if len(value) == 10 and value[4] == "-" else "undated"


def _brief_filename(row: dict[str, Any]) -> str:
    return (
        f"{_brief_day(row)}-{_slug(str(row.get('headline') or 'brief'))}-"
        f"{row['brief_id']}.md"
    )


def _short_utc(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return "date unknown"
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc)
        return parsed.strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return text


def _human_day(value: str) -> str:
    try:
        return date.fromisoformat(value).strftime("%d %B %Y").lstrip("0")
    except ValueError:
        return value


def _period_key(row: dict[str, Any], mode: str) -> str:
    day = _brief_day(row)
    if mode != "weekly":
        return day
    try:
        iso = date.fromisoformat(day).isocalendar()
    except ValueError:
        return "undated"
    return f"{iso.year}-W{iso.week:02d}"


def _period_title(period: str, mode: str) -> str:
    if mode == "weekly" and "-W" in period:
        year, week = period.split("-W", 1)
        try:
            return f"LexBrief — Week {int(week)}, {year}"
        except ValueError:
            pass
    return f"LexBrief — {_human_day(period)}"


def _md_cell(value: object) -> str:
    return (
        str(value or "")
        .replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("]", "\\]")
    )


def _render_brief_markdown(
    row: dict[str, Any],
    sources: list[dict[str, Any]],
    *,
    exported_at: str | None = None,
    base_url: str = "",
    seo: dict[str, Any] | None | bool = None,
) -> str:
    """One published page: front matter, the brief itself, and its SEO block.

    ``seo`` is a bundle from :func:`lexbrief.seo.structured.export_bundle`, or ``None`` to build it
    here (the normal case, so no export path can forget it), or ``False`` to leave it out. Building
    it is wrapped in a broad ``except`` for the same reason the verification gate is: the export is
    the thing the owner has been relying on for months, and a defect in a module added this week
    must not be able to stop a brief being written. SEO metadata is worth having and is never worth
    losing a page over.
    """
    if seo is None:
        try:
            from lexbrief.seo import structured as seo_structured

            seo = seo_structured.export_bundle(
                row,
                sources,
                base_url=base_url,
                filename=_brief_filename(row),
                now=str(exported_at or ""),
            )
        except Exception:  # noqa: BLE001 - see the docstring
            seo = None
    lead, what, why = _split_brief(row)
    key_points = _json_list(row.get("key_points_json"))
    caveats = _json_list(row.get("caveats_json"))
    headline = " ".join(str(row.get("headline") or "Untitled brief").split())
    generated_at = str(row.get("created_at") or "")
    publishers = {
        str(source.get("source") or "") for source in sources if source.get("source")
    }
    source_count = int(row.get("source_count") or len(sources) or 0)
    multi_source = source_count > 1
    lines = [
        "---",
        f"brief_id: {row['brief_id']}",
        f"event_id: {row['event_id']}",
        f"domain: {row.get('domain') or ''}",
        f"event_date: {_yaml_string(row.get('event_date') or '')}",
        f"headline: {_yaml_string(headline)}",
        f"word_count: {int(row.get('word_count') or 0)}",
        f"source_count: {source_count}",
        f"multi_source: {'true' if multi_source else 'false'}",
        f"model: {_yaml_string(row.get('model'))}",
        f"prompt_version: {_yaml_string(row.get('prompt_version'))}",
        f"review_status: {row.get('review_status') or 'draft'}",
        f"reviewed_at: {_yaml_string(row.get('reviewed_at') or '')}",
        f"publish_status: {row.get('publish_status') or 'pending'}",
        f"published_at: {_yaml_string(row.get('published_at') or '')}",
        f"generated_at: {_yaml_string(generated_at)}",
        f"created_at: {_yaml_string(generated_at)}",
        f"exported_at: {_yaml_string(exported_at or '')}",
    ]
    if sources:
        lines.append("sources:")
        for source in sources:
            lines += [
                f"  - source: {_yaml_string(source.get('source'))}",
                f"    title: {_yaml_string(source.get('title'))}",
                f"    url: {_yaml_string(source.get('url'))}",
                f"    published_at: {_yaml_string(source.get('published_at') or '')}",
            ]
    else:
        lines.append("sources: []")
    if seo:
        lines += list(seo.get("front_matter") or [])
    lines += ["---", "", f"# {headline}", ""]
    if multi_source:
        detail = f"{source_count} articles"
        if publishers:
            detail += f" from {len(publishers)} publisher{'s' if len(publishers) != 1 else ''}"
        lines += [f"**Multiple sources** — {detail}.", ""]
    if lead:
        lines += [lead, ""]
    if what:
        lines += ["## What happened", "", what, ""]
    if why:
        lines += ["## Why it matters", "", why, ""]
    if key_points:
        lines += ["## Key points", ""]
        lines += [f"- {item}" for item in key_points]
        lines.append("")
    lines += ["## Caveats", ""]
    lines += [f"- {item}" for item in caveats] if caveats else ["None recorded."]
    lines.append("")
    lines += ["## Sources", ""]
    if sources:
        for source in sources:
            title = str(source.get("title") or "Source").replace("]", "\\]")
            published = str(source.get("published_at") or "")[:10]
            suffix = " — " + ", ".join(
                part for part in (str(source.get("source") or ""), published) if part
            )
            lines.append(f"- [{title}]({source.get('url')}){suffix}")
    else:
        lines.append("Source metadata unavailable.")
    lines += [
        "",
        "---",
        f"Generated {_short_utc(generated_at)} · LexBrief · "
        f"{row.get('model') or 'unknown model'} · "
        f"{row.get('prompt_version') or 'unknown prompt'}",
    ]
    if seo and seo.get("jsonld_block"):
        # Raw HTML, on purpose: the block has to survive into the page a crawler reads. A
        # generator that escapes it is a configuration problem the SEO audit can only see in the
        # source, which is why docs/RUNBOOK.md asks for one look at a deployed page.
        lines += ["", str(seo["jsonld_block"])]
    return "\n".join(lines).rstrip() + "\n"


def _render_index(
    rows: list[dict[str, Any]],
    period: str,
    mode: str,
    *,
    generated_at: str,
    selection: str,
) -> str:
    ordered = sorted(
        rows,
        key=lambda row: (
            str(row.get("domain") or ""),
            _brief_day(row),
            str(row.get("headline") or "").casefold(),
        ),
    )
    lines = [
        f"# {_period_title(period, mode)}",
        "",
        f"_Generated {_short_utc(generated_at)} · {len(ordered)} {selection} "
        f"brief{'s' if len(ordered) != 1 else ''}._",
        "",
        "| Domain | Brief | Status | Sources | Words |",
        "| --- | --- | --- | ---: | ---: |",
    ]
    for row in ordered:
        headline = _md_cell(row.get("headline") or "Untitled brief")
        lines.append(
            f"| {_md_cell(row.get('domain') or '—')} | "
            f"[{headline}]({_brief_filename(row)}) | "
            f"{row.get('display_status') or row.get('review_status') or 'draft'} | "
            f"{int(row.get('article_count') or 0)} | "
            f"{int(row.get('word_count') or 0)} |"
        )
    lines += [
        "",
        "<!-- Generated by LexBrief export-briefs. Re-run the export to refresh. -->",
    ]
    return "\n".join(lines).rstrip() + "\n"


def _cmd_review_brief(args: argparse.Namespace, settings: Settings, repo: Repository) -> int:
    try:
        row = repo.set_review_status(args.identifier, args.status)
    except ValueError as exc:
        print(f"lexbrief-pipeline: {exc}", file=sys.stderr)
        return EXIT_USAGE
    if row is None:
        print(
            f"lexbrief-pipeline: no brief for {args.identifier}", file=sys.stderr
        )
        return EXIT_USAGE
    append_log(
        settings,
        "pipeline",
        f"review-brief {row['brief_id']} event={row['event_id']} "
        f"status={row['review_status']}",
    )
    if args.json:
        print(json.dumps(row, indent=2, ensure_ascii=False))
    else:
        print(
            f"{row['brief_id']} ({row['event_id']}) is now "
            f"{row['review_status']}"
            + (f" at {row['reviewed_at']}" if row.get("reviewed_at") else "")
        )
    return EXIT_OK


def _sitemap_document(feed_items: list[dict[str, Any]]) -> str:
    """sitemap.xml from the same list the feed was built from.

    Deriving both from one list is the point: a page in the feed and not in the sitemap (or the
    reverse) is a real failure mode of an incremental export, and it cannot happen when the two
    documents share a source. Locations are the feed links, so they are already absolute and
    already percent-encoded the way the site serves them.
    """
    from lexbrief.seo import structured as seo_structured

    entries = [
        {
            "loc": str(item.get("link") or ""),
            "lastmod": seo_structured.timestamp(item.get("pub_date") or ""),
        }
        for item in feed_items
    ]
    return seo_structured.sitemap(entries)


def _cmd_export_briefs(args: argparse.Namespace, settings: Settings, repo: Repository) -> int:
    if args.limit < 0:
        print("--limit must be 0 (all) or a positive number", file=sys.stderr)
        return EXIT_USAGE
    since: str | None = None
    if args.since:
        try:
            since = date.fromisoformat(args.since).isoformat()
        except ValueError:
            print("--since must be a date in YYYY-MM-DD form", file=sys.stderr)
            return EXIT_USAGE
    output = (args.output or (settings.exports_root / "briefs")).resolve()
    # One base for the page, the feed and the sitemap, defaulting to the configured viewer URL
    # instead of a literal in the parser. ``publishing.export_published`` — the approve path — reads
    # ``settings.feed_url``, and two export paths that disagree about the host write two different
    # canonical URLs into what is meant to be one site.
    base_url = (args.feed_url or settings.feed_url).rstrip("/")
    review_status = None if args.review == "all" else args.review
    rows = repo.list_briefs(
        limit=args.limit or 100000,
        status="ok",
        review_status=review_status,
        since=since,
    )
    exported_at = _started_at()
    files: list[str] = []
    skipped: list[str] = []
    indexes: list[str] = []
    latest_index: str | None = None
    feed_items: list[dict[str, Any]] = []
    try:
        output.mkdir(parents=True, exist_ok=True)
        for row in rows:
            sources = repo.brief_sources(str(row["event_id"]))
            path = output / _brief_filename(row)
            if path.exists() and not args.force:
                skipped.append(str(path))
            else:
                path.write_text(
                    _render_brief_markdown(
                        row,
                        sources,
                        exported_at=exported_at,
                        base_url=base_url,
                    ),
                    encoding="utf-8",
                )
                files.append(str(path))
            lead, _, _ = _split_brief(row)
            feed_items.append(
                {
                    "title": row.get("headline") or "Untitled brief",
                    "link": f"{base_url}/brief/{quote(path.name)}",
                    "guid": row["brief_id"],
                    "pub_date": row.get("created_at") or row.get("event_date"),
                    "description": lead or row.get("headline") or "",
                    "domain": row.get("domain") or "",
                    "source_count": int(row.get("source_count") or len(sources)),
                    "sources": sources,
                }
            )

        feed_path = output / "feed.xml"
        feed_path.write_text(
            render_feed(
                feed_items, base_url=base_url, generated_at=exported_at
            ),
            encoding="utf-8",
        )
        sitemap_path = output / "sitemap.xml"
        sitemap_path.write_text(_sitemap_document(feed_items), encoding="utf-8")

        if rows and args.index != "none":
            groups: dict[str, list[dict[str, Any]]] = {}
            for row in rows:
                groups.setdefault(_period_key(row, args.index), []).append(row)
            selection = "exported" if args.review == "all" else args.review
            for period in sorted(groups):
                text = _render_index(
                    groups[period],
                    period,
                    args.index,
                    generated_at=exported_at,
                    selection=selection,
                )
                path = output / f"index-{period}.md"
                path.write_text(text, encoding="utf-8")
                indexes.append(str(path))
                latest_index = str(path)
            if latest_index:
                latest_path = output / "index.md"
                latest_path.write_text(
                    (output / Path(latest_index).name).read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
                indexes.append(str(latest_path))
                latest_index = str(latest_path)
    except OSError as exc:
        print(f"lexbrief-pipeline: cannot export to {output}: {exc}", file=sys.stderr)
        return EXIT_PARTIAL

    manifest = {
        "status": "ok",
        "output": str(output),
        "review": args.review,
        "since": since,
        "index": args.index,
        "exported": len(files),
        "skipped": len(skipped),
        "files": files,
        "skipped_files": skipped,
        "indexes": indexes,
        "latest_index": latest_index,
        "feed": str(feed_path),
        "sitemap": str(sitemap_path),
        "feed_url": base_url,
    }
    append_log(
        settings,
        "pipeline",
        f"export-briefs status={args.review} since={since or '-'} "
        f"exported={len(files)} skipped={len(skipped)} indexes={len(indexes)} "
        f"output={output}",
    )
    if args.json:
        print(json.dumps(manifest, indent=2, ensure_ascii=False))
    else:
        print(
            f"export-briefs: {len(files)} written, {len(skipped)} skipped "
            f"({args.review}) -> {output}"
        )
        for path in files:
            print(f"  {path}")
        for path in indexes:
            print(f"  index {path}")
        print(f"  feed {manifest['feed']}")
        print(f"  sitemap {manifest['sitemap']}")
    return EXIT_OK


def _cmd_status(args: argparse.Namespace, settings: Settings, repo: Repository) -> int:
    checked_at = _started_at()
    today = datetime.now(timezone.utc).date().isoformat()
    latest_path = (settings.reports_root / "journalist" / "latest.json").resolve()
    last: dict[str, Any] | None = None
    try:
        payload = json.loads(latest_path.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            last = {
                "run_id": payload.get("run_id"),
                "status": payload.get("status"),
                "started_at": payload.get("started_at"),
                "finished_at": payload.get("finished_at"),
                "exit_code": payload.get("exit_code"),
            }
    except (OSError, json.JSONDecodeError):
        pass
    if last is None:
        recent = repo.recent_runs(1)
        if recent:
            row = recent[0]
            last = {
                "run_id": row.get("run_id"),
                "status": row.get("status"),
                "started_at": row.get("started_at"),
                "finished_at": row.get("finished_at"),
                "exit_code": None,
            }
    memory = system_memory()
    free_mb = memory.get("available_mb")
    model = _model_facts(settings, repo)
    payload = {
        "last_run": last,
        "briefs_today": repo.briefs_generated_on(today),
        "approved": repo.brief_count(status="ok", review_status="approved"),
        "draft": repo.brief_count(status="ok", review_status="draft"),
        "pending_briefs": repo.pending_publication_count(),
        "published": repo.brief_count(status="ok", publish_status="published"),
        "pending_events": repo.pending_event_count(),
        "free_ram_mb": free_mb,
        "model": model,
        "checked_at": checked_at,
    }
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return EXIT_OK
    if last:
        when = _short_utc(last.get("finished_at") or last.get("started_at"))
        state = str(last.get("status") or "unknown")
    else:
        when = "never"
        state = "no run"
    free_text = f"{float(free_mb):.0f} MB" if free_mb is not None else "unknown"
    print(
        f"last run {when} ({state}) | briefs today {payload['briefs_today']} | "
        f"approved {payload['approved']} | draft {payload['draft']} | "
        f"pending briefs {payload['pending_briefs']} | published {payload['published']} | "
        f"pending events {payload['pending_events']} | free {free_text}"
    )
    print(_model_line(model))
    return EXIT_OK


def _model_facts(settings: Settings, repo: Repository) -> dict[str, Any]:
    """What the model gateway has actually observed, read from existing rows.

    This is a reader, not a prober: it reports the last state the provider check or
    a real call produced and never opens a socket, so ``lexbrief-pipeline status``
    stays safe to run while a brief is being generated.
    """
    try:
        gateway = ModelGateway(settings, connection=repo.conn)
        facts = gateway.status()
        runs = gateway.recent_runs(1)
    except (sqlite3.Error, OSError) as exc:
        return {"state": "unreadable", "detail": str(exc), "queue": {}, "queued_here": 0}
    facts["last"] = runs[0] if runs else None
    facts["depth"] = gateway.queue_depth()
    return facts


def _model_line(facts: dict[str, Any]) -> str:
    last = facts.get("last") or {}
    tail = ""
    if last:
        tail = (
            f" | last call {last.get('stage')} {last.get('status')} "
            f"in {float(last.get('seconds') or 0):.0f}s "
            f"({int(last.get('tokens_out') or 0)} tokens, "
            f"{int(last.get('repairs') or 0)} repairs)"
        )
    cost = float(facts.get("cost_inr") or 0.0)
    cost_text = "0" if cost == 0 else f"{cost:.2f}".rstrip("0").rstrip(".")
    return (
        f"model {facts.get('state', 'unreadable')} | queued "
        f"{facts.get('queued_here', 0)} | depth {facts.get('depth', 0)} | cost ₹{cost_text}{tail}"
    )


def _configure_console() -> None:
    """Keep Unicode brief text printable from a cp1252 console."""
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
        if args.command == "review-brief":
            return _cmd_review_brief(args, settings, repo)
        if args.command == "export-briefs":
            return _cmd_export_briefs(args, settings, repo)
        if args.command == "status":
            return _cmd_status(args, settings, repo)
    finally:
        connection.close()
    return EXIT_USAGE


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
