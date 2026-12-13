"""Look at and build the SEO records from the command line.

    .venv\\Scripts\\python.exe scripts\\seo.py summary
    .venv\\Scripts\\python.exe scripts\\seo.py build
    .venv\\Scripts\\python.exe scripts\\seo.py build --write
    .venv\\Scripts\\python.exe scripts\\seo.py show --brief brf_xxxxxxxxxxxx --export
    .venv\\Scripts\\python.exe scripts\\seo.py show --item itm_xxxxxxxxxxxx --markdown docs\\seo.md
    .venv\\Scripts\\python.exe scripts\\seo.py audit
    .venv\\Scripts\\python.exe scripts\\seo.py jsonld --brief brf_xxxxxxxxxxxx
    .venv\\Scripts\\python.exe scripts\\seo.py sitemap
    .venv\\Scripts\\python.exe scripts\\seo.py overlaps
    .venv\\Scripts\\python.exe scripts\\seo.py links --item itm_xxxxxxxxxxxx
    .venv\\Scripts\\python.exe scripts\\seo.py demand

Nothing here calls a model, reaches the network, or publishes anything. Every command is string
analysis over rows and files already on disk, so it runs in well under a second across the whole
corpus and can be re-run as often as a draft changes.

Three commands write: ``build --write``, ``show --write`` and ``ready``. Each takes a verified
database backup first and refuses to write without one, the same way ``evidence.py`` and
``content.py`` do. A run without ``--write`` is a preview and decides before the backup, so a dry
run leaves no copy behind. ``sitemap --write`` regenerates ``sitemap.xml`` inside the export
directory from the database, which is reproducible on the next run and so needs no snapshot of its
own.

Exit codes: ``0`` the command did what it was told; ``1`` it ran and the answer was no (a blocking
audit finding, a lifecycle refusal, a failed backup); ``2`` the command could not be carried out as
typed, which covers argparse's own errors and an identifier that matches no row.

**No command prints a keyword volume, a difficulty score or a ranking position**, because the
machine has no source for one. ``demand`` exists to say that in as many words, and
``summary`` repeats it under its own heading.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lexbrief.backup import backup_database  # noqa: E402
from lexbrief.config import Settings  # noqa: E402
from lexbrief.seo import audit as seo_audit  # noqa: E402
from lexbrief.seo import studio, structured  # noqa: E402
from lexbrief.storage.repo import connect  # noqa: E402

EXIT_OK = 0
EXIT_USAGE = 2


def _configure_console() -> None:
    """Keep ₹, en-dashes and the → arrows printable from a cp1252 console."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (LookupError, ValueError, OSError):
            pass


def _note(args: argparse.Namespace, message: str) -> None:
    """A progress line that must not corrupt ``--json`` on stdout."""
    print(message, file=sys.stderr if getattr(args, "json", False) else sys.stdout)


def _backup_or_refuse(args: argparse.Namespace, settings: Settings, *, reason: str, verb: str) -> int | None:
    """Take the snapshot a write path is built on, or return the exit code for the refusal.

    Shared so that no command can store rows without a way back, and so all three say the same
    thing when the backup fails. A dry run decides before calling this, so a preview never leaves
    a copy behind.
    """
    try:
        path = backup_database(settings, reason=reason)
    except Exception as exc:  # noqa: BLE001 - refusing to write is the correct outcome
        print(f"backup failed, refusing to {verb}: {exc}", file=sys.stderr)
        return 1
    _note(args, f"backup: {path.name}")
    return None


def _limit(args: argparse.Namespace, default: int = 0) -> int:
    """``--limit 0`` means "all of them", which is what a reviewer means by it."""
    try:
        value = int(getattr(args, "limit", default))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else 10 ** 9


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="seo",
        description="LexBrief SEO studio: on-page records, technical audit, sitemap, JSON-LD.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    summary = sub.add_parser("summary", help="stored records, findings and what is not measured")
    summary.add_argument("--json", action="store_true")
    summary.add_argument("--markdown", metavar="PATH", help="write the summary to a file")

    show = sub.add_parser("show", help="one record, with its findings")
    _target(show)
    show.add_argument(
        "--export",
        action="store_true",
        help="read the exported file, so headings and links describe the page a crawler gets",
    )
    show.add_argument("--write", action="store_true", help="store the record as well")
    show.add_argument("--markdown", metavar="PATH", help="write the rendered record to a file")
    show.add_argument("--json", action="store_true")

    build = sub.add_parser(
        "build", help="compute records for content items (dry-run unless --write)"
    )
    build.add_argument("--write", action="store_true")
    build.add_argument("--only-missing", action="store_true", help="skip items that have one")
    build.add_argument("--limit", type=int, default=0)
    build.add_argument("--json", action="store_true")

    ready = sub.add_parser("ready", help="walk a content item to seo_ready through the lifecycle")
    ready.add_argument("--item", required=True)
    ready.add_argument("--reason", default="")
    ready.add_argument("--json", action="store_true")

    audit = sub.add_parser("audit", help="technical checks over the exported files")
    audit.add_argument("--exports", metavar="DIR", help="defaults to the configured export root")
    audit.add_argument("--indexes", action="store_true", help="also read the index pages")
    audit.add_argument("--json", action="store_true")
    audit.add_argument("--limit", type=int, default=40)

    sitemap = sub.add_parser("sitemap", help="render sitemap.xml for the published briefs")
    sitemap.add_argument("--write", action="store_true", help="write it into the export directory")
    sitemap.add_argument("--json", action="store_true")

    jsonld = sub.add_parser("jsonld", help="the NewsArticle block for one brief")
    _target(jsonld)
    jsonld.add_argument("--out", metavar="PATH", help="write the JSON, not the <script> wrapper")

    overlaps = sub.add_parser("overlaps", help="cannibalisation candidates by shared terms")
    overlaps.add_argument("--min", type=int, default=3, dest="min_shared")
    overlaps.add_argument("--limit", type=int, default=25)
    overlaps.add_argument("--json", action="store_true")

    links = sub.add_parser("links", help="internal-link suggestions for one piece")
    links.add_argument("--item", required=True)
    links.add_argument("--limit", type=int, default=5)
    links.add_argument("--json", action="store_true")

    demand = sub.add_parser(
        "demand", help="what is NOT measured here, and what would be needed to measure it"
    )
    demand.add_argument("--json", action="store_true")

    return parser


def _target(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--item", default="", help="content item id")
    parser.add_argument("--brief", default="", help="brief id (resolved to its content item)")


# -- commands ---------------------------------------------------------------


def _resolve_item(conn, args) -> str:  # noqa: ANN001 - sqlite3.Connection
    item = getattr(args, "item", "") or ""
    if item:
        return item
    brief = getattr(args, "brief", "") or ""
    if brief:
        row = conn.execute(
            "SELECT item_id FROM content_items WHERE brief_id = ?", (brief,)
        ).fetchone() or conn.execute(
            "SELECT i.item_id FROM content_items i JOIN briefs b ON b.event_id = i.event_id"
            " WHERE b.brief_id = ?",
            (brief,),
        ).fetchone()
        return str(row[0]) if row else ""
    return ""


def _cmd_summary(conn, args, settings: Settings) -> int:  # noqa: ANN001
    data = studio.summary(conn, base_url=settings.feed_url)
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    else:
        print(studio.render_summary(data))
    if args.markdown:
        Path(args.markdown).write_text(studio.render_summary(data), encoding="utf-8")
        _note(args, f"written: {args.markdown}")
    return EXIT_OK


def _cmd_show(conn, args, settings: Settings) -> int:  # noqa: ANN001
    item_id = _resolve_item(conn, args)
    if not item_id:
        print("no content item for that identifier; pass --item or a briefed --brief", file=sys.stderr)
        return EXIT_USAGE
    record = studio.build_for_item(
        conn,
        item_id,
        base_url=settings.feed_url,
        exports_dir=settings.exports_root / "briefs" if args.export else None,
    )
    if args.write:
        refused = _backup_or_refuse(
            args, settings, reason="before-seo-show", verb="store the record"
        )
        if refused is not None:
            return refused
        outcome = studio.store(conn, record)
        conn.commit()
        _note(args, f"record: {outcome}")
    text = studio.render_markdown(record)
    if args.markdown:
        Path(args.markdown).write_text(text, encoding="utf-8")
        _note(args, f"written: {args.markdown}")
    if args.json:
        print(json.dumps(record, indent=2, ensure_ascii=False, default=str))
    else:
        print(text)
    return EXIT_OK


def _cmd_build(conn, args, settings: Settings) -> int:  # noqa: ANN001
    if args.write:
        refused = _backup_or_refuse(args, settings, reason="before-seo-build", verb="write")
        if refused is not None:
            return refused
    outcome = studio.build_all(
        conn,
        base_url=settings.feed_url,
        exports_dir=settings.exports_root / "briefs",
        limit=_limit(args),
        dry_run=not args.write,
        only_missing=args.only_missing,
    )
    if args.json:
        print(json.dumps(outcome, indent=2, ensure_ascii=False, default=str))
        return EXIT_OK
    verb = "would build" if outcome["dry_run"] else "built"
    print(f"{verb} {outcome['items']} record(s):")
    for key in ("planned", "created", "updated", "unchanged", "failed"):
        if outcome.get(key):
            print(f"  {key:9} {outcome[key]}")
    print(f"  findings    {outcome['blockers']} blocker(s), {outcome['warnings']} warning(s)")
    for note in outcome["notes"][:5]:
        print(f"  note: {note}")
    duplicates = outcome.get("duplicates") or []
    print(f"  duplicates  {len(duplicates)} slug(s) shared by more than one item")
    for group in duplicates[:5]:
        print(f"    {group['slug']} → {', '.join(group['owners'])}")
    if not args.write:
        print("\ndry run: nothing was written. Add --write to store these records.")
    print(f"\n{studio.HONEST_NOTE}")
    return EXIT_OK


def _cmd_ready(conn, args, settings: Settings) -> int:  # noqa: ANN001
    refused = _backup_or_refuse(
        args, settings, reason="before-seo-ready", verb="move the item"
    )
    if refused is not None:
        return refused
    outcome = studio.mark_ready(conn, args.item, reason=args.reason)
    conn.commit()
    if args.json:
        print(json.dumps(outcome, indent=2, ensure_ascii=False, default=str))
    else:
        if outcome["moved"]:
            print(f"{args.item}: {outcome['from']} → seo_ready")
            for step in outcome["steps"]:
                print(f"  through {step['to']}")
        else:
            print(f"{args.item}: not moved — {outcome['reason']}")
            for blocker in outcome.get("blockers") or []:
                print(f"  blocker: {blocker['code']} — {blocker['message']}")
    if outcome["moved"] or str(outcome.get("reason", "")).startswith("already"):
        return EXIT_OK
    return 1


def _cmd_audit(conn, args, settings: Settings) -> int:  # noqa: ANN001
    root = Path(args.exports) if args.exports else settings.exports_root / "briefs"
    rows = conn.execute(
        "SELECT brief_id, headline, publish_status, published_at FROM briefs"
        " WHERE publish_status = 'published'"
    ).fetchall()
    report = seo_audit.audit_exports(
        root,
        base_url=settings.feed_url,
        briefs=[dict(row) for row in rows],
        include_indexes=args.indexes,
    )
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
    else:
        print(f"exports: {report['exports_root']}")
        print(f"files:   {report['files_checked']}")
        counts = report["summary"]
        print(
            f"findings: {counts['blockers']} blocker(s), {counts['warnings']} warning(s),"
            f" {counts['info']} info"
        )
        print(f"by code:  {json.dumps(counts['by_code'], sort_keys=True)}")
        for finding in report["findings"][: _limit(args, 40)]:
            where = f"{finding.get('path', '')}"
            if finding.get("line"):
                where += f":{finding['line']}"
            print(f"  {finding['severity']:7} {finding['code']:22} {where}")
            print(f"          {finding['message']}")
        if not report["findings"]:
            print("  nothing — every exported file passed every check.")
    blocking = [
        f for f in report["findings"] if f["code"] in seo_audit.BLOCKING_CODES
    ]
    if blocking:
        print(
            f"\n{len(blocking)} finding(s) in the blocking set: "
            + ", ".join(sorted({f["code"] for f in blocking})),
            file=sys.stderr,
        )
        return 1
    return EXIT_OK


def _cmd_sitemap(conn, args, settings: Settings) -> int:  # noqa: ANN001
    root = settings.exports_root / "briefs"
    rows = conn.execute(
        "SELECT brief_id, published_at, updated_at FROM briefs WHERE publish_status = 'published'"
    ).fetchall()
    entries = []
    for row in rows:
        found = studio.export_file_for(root, str(row["brief_id"]))
        if not found:
            continue
        entries.append(
            {
                "loc": structured.absolute(settings.feed_url, f"brief/{found[0].name}"),
                "lastmod": structured.timestamp(row["published_at"] or row["updated_at"]),
            }
        )
    xml = structured.sitemap(entries)
    if args.json:
        print(json.dumps({"entries": len(entries), "sitemap": xml}, indent=2))
    else:
        print(xml, end="")
    if args.write:
        path = root / "sitemap.xml"
        path.write_text(xml, encoding="utf-8")
        print(f"\nwritten: {path}", file=sys.stderr)
    return EXIT_OK


def _cmd_jsonld(conn, args, settings: Settings) -> int:  # noqa: ANN001
    brief_id = args.brief or ""
    if not brief_id and args.item:
        row = conn.execute(
            "SELECT brief_id FROM content_items WHERE item_id = ?", (args.item,)
        ).fetchone()
        brief_id = str(row[0]) if row and row[0] else ""
    brief = conn.execute("SELECT * FROM briefs WHERE brief_id = ?", (brief_id,)).fetchone()
    if brief is None:
        print(f"no brief {brief_id or '(not found)'}", file=sys.stderr)
        return EXIT_USAGE
    row = dict(brief)
    sources = studio.sources_for_brief(conn, str(row.get("event_id") or ""))
    found = studio.export_file_for(settings.exports_root / "briefs", brief_id)
    bundle = structured.export_bundle(
        row,
        sources,
        base_url=settings.feed_url,
        filename=found[0].name if found else "",
    )
    if args.out:
        Path(args.out).write_text(
            json.dumps(bundle["jsonld"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"written: {args.out}")
        return EXIT_OK
    print(bundle["jsonld_block"])
    return EXIT_OK


def _cmd_overlaps(conn, args, settings: Settings) -> int:  # noqa: ANN001
    pairs = studio.overlaps(conn, min_shared=args.min_shared, limit=_limit(args, 25))
    if args.json:
        print(json.dumps({"overlaps": pairs}, indent=2, ensure_ascii=False, default=str))
        return EXIT_OK
    print(f"cannibalisation candidates: {len(pairs)} pair(s) sharing ≥{args.min_shared} term(s)")
    for pair in pairs:
        print(f"\n  {pair['first']['title']!r}")
        print(f"  {pair['second']['title']!r}")
        print(f"    shared {pair['shared']} · jaccard {pair['jaccard']}")
        print(f"    {', '.join(pair['shared_terms'][:10])}")
    if not pairs:
        print("  nothing stored that shares terms with something else.")
    print("\nA candidate list, not a verdict: two pieces about the same case three weeks apart")
    print("are supposed to overlap. Whether that is coverage or duplication is an editorial call.")
    return EXIT_OK


def _cmd_links(conn, args, settings: Settings) -> int:  # noqa: ANN001
    suggestions = studio.link_suggestions(conn, args.item, limit=_limit(args, 5))
    if args.json:
        print(json.dumps({"suggestions": suggestions}, indent=2, ensure_ascii=False, default=str))
        return EXIT_OK
    print(f"internal link suggestions for {args.item}: {len(suggestions)}")
    for row in suggestions:
        print(f"\n  {row['title']!r}  [{row['state']}]")
        print(f"    {row['why']}")
        print(f"    → {row['slug'] or row['item_id']}")
    if not suggestions:
        print("  none: no stored record shares a source article or enough focus terms.")
    return EXIT_OK


def _cmd_demand(conn, args, settings: Settings) -> int:  # noqa: ANN001
    payload = {
        "keyword_data": studio.NOT_CONNECTED,
        "ranking_data": studio.NOT_CONNECTED,
        "impressions": "not_connected",
        "clicks": "not_connected",
        "ctr": "not_connected",
        "positions": "not_connected",
        "note": studio.HONEST_NOTE,
        "what_would_change_this": (
            "Connecting Search Console (an owner-side account and authorisation) and writing the"
            " numbers into analytics_snapshots. Until then every one of those fields stays"
            " 'not_connected' rather than showing a guess."
        ),
        "counts_that_are_real": [
            "focus term occurrences in this page",
            "shared focus terms between two stored pieces",
            "title/description character and byte lengths",
        ],
    }
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return EXIT_OK
    print("Search demand is not connected on this machine.")
    for key in ("keyword_data", "ranking_data", "impressions", "clicks", "ctr", "positions"):
        print(f"  {key:14} {payload[key]}")
    print(f"\n{payload['note']}")
    print(f"\nWhat is counted for real:\n  - " + "\n  - ".join(payload["counts_that_are_real"]))
    print(f"\n{payload['what_would_change_this']}")
    return EXIT_OK


HANDLERS = {
    "summary": _cmd_summary,
    "show": _cmd_show,
    "build": _cmd_build,
    "ready": _cmd_ready,
    "audit": _cmd_audit,
    "sitemap": _cmd_sitemap,
    "jsonld": _cmd_jsonld,
    "overlaps": _cmd_overlaps,
    "links": _cmd_links,
    "demand": _cmd_demand,
}


def main(argv: list[str] | None = None) -> int:
    _configure_console()
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    connection = connect(settings.database_file)
    try:
        return HANDLERS[args.command](connection, args, settings)
    except studio.SeoError as exc:
        print(f"seo: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except Exception as exc:  # noqa: BLE001 - a CLI should print one clean line, not a traceback
        if getattr(args, "json", False):
            print(json.dumps({"error": str(exc)}, indent=2))
        print(f"seo: {exc}", file=sys.stderr)
        return 1
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
