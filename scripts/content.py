"""Look at, move, and backfill content items from the command line.

    .venv\\Scripts\\python.exe scripts\\content.py states
    .venv\\Scripts\\python.exe scripts\\content.py list --state drafting
    .venv\\Scripts\\python.exe scripts\\content.py show itm_xxxxxxxxxxxx
    .venv\\Scripts\\python.exe scripts\\content.py backfill --dry-run
    .venv\\Scripts\\python.exe scripts\\content.py sync --dry-run
    .venv\\Scripts\\python.exe scripts\\content.py move itm_xxxxxxxxxxxx editing --reason "..."

Nothing here calls a model and nothing reaches the network: the lifecycle is arithmetic on
stored rows. ``backfill`` and ``sync`` write only to the three content tables and refuse to run
without a verified database backup first, the same way ``providers.py`` does. ``move`` is the
only command that changes an item's state, so it cannot be issued without a reason when the
lifecycle demands one — which is the point of the command existing at all.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lexbrief.backup import backup_database  # noqa: E402
from lexbrief.config import Settings  # noqa: E402
from lexbrief.content import backfill_from_briefs, lifecycle, summarise  # noqa: E402
from lexbrief.content.backfill import brief_link_gaps  # noqa: E402
from lexbrief.content.items import ContentError, ContentStore, KINDS  # noqa: E402
from lexbrief.content.sync import (  # noqa: E402
    preview_sync,
    sync_brief,
    sync_missing_briefs,
    unlinked_brief_ids,
)
from lexbrief.storage.repo import connect  # noqa: E402


def _configure_console() -> None:
    """Keep ₹ and en-dashes printable from a cp1252 console."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (LookupError, ValueError, OSError):
            pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="content",
        description="LexBrief content items: lifecycle states, versions, backfill.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    states = sub.add_parser("states", help="print the lifecycle and its allowed moves")
    states.add_argument("--json", action="store_true")

    listing = sub.add_parser("list", help="list items, newest touched first")
    listing.add_argument("--state", default="", help="only this state")
    listing.add_argument("--domain", default="", help="only this domain")
    listing.add_argument("--kind", default="", choices=list(KINDS) + [""])
    listing.add_argument("--include-archived", action="store_true")
    listing.add_argument("--limit", type=int, default=40)
    listing.add_argument("--json", action="store_true")

    show = sub.add_parser("show", help="one item: state, current version, full history")
    show.add_argument("item_id")
    show.add_argument("--json", action="store_true")

    move = sub.add_parser("move", help="transition an item along the lifecycle")
    move.add_argument("item_id")
    move.add_argument("to_state")
    move.add_argument("--reason", default="", help="required for approval and exits")
    move.add_argument("--actor", default="owner")
    move.add_argument(
        "--force",
        action="store_true",
        help="override a lock only; never overrides the lifecycle",
    )

    lock = sub.add_parser("lock", help="lock or unlock an item")
    lock.add_argument("item_id")
    lock.add_argument("--unlock", action="store_true")
    lock.add_argument("--reason", default="")

    backfill = sub.add_parser(
        "backfill", help="give every existing brief its content item and version"
    )
    backfill.add_argument(
        "--dry-run", action="store_true", help="report what would be created, write nothing"
    )
    backfill.add_argument("--limit", type=int, default=0, help="cap the pass for a first try")
    backfill.add_argument("--json", action="store_true")

    gaps = sub.add_parser(
        "gaps", help="report briefs whose item disagrees with the brief row"
    )
    gaps.add_argument("--json", action="store_true")

    sync = sub.add_parser(
        "sync",
        help="catch up content items for briefs the pipeline wrote while the tables were down",
    )
    sync.add_argument(
        "--brief",
        default="",
        help="re-sync one brief even if it already has an item (appends a version if the "
        "text changed)",
    )
    sync.add_argument(
        "--dry-run", action="store_true", help="report what would be synced, write nothing"
    )
    sync.add_argument(
        "--reason", default="", help="why this sync is happening; recorded in item history"
    )
    sync.add_argument("--json", action="store_true")
    return parser


def _cmd_states(store: ContentStore, args) -> int:
    if args.json:
        print(
            json.dumps(
                {
                    "mainline": list(lifecycle.MAINLINE),
                    "exceptions": list(lifecycle.EXCEPTIONS),
                    "terminal": sorted(lifecycle.TERMINAL),
                    "protected": sorted(lifecycle.PROTECTED),
                    "requires_reason": sorted(lifecycle.REQUIRES_REASON),
                    "transitions": {
                        state: list(edges) for state, edges in lifecycle.TRANSITIONS.items()
                    },
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0
    print("mainline path")
    for state in lifecycle.MAINLINE:
        step = lifecycle.next_step(state)
        print(f"  {lifecycle.label(state):18} → {lifecycle.label(step) if step else '(end)'}")
    print("\nexception states")
    for state in lifecycle.EXCEPTIONS:
        print(f"  {lifecycle.label(state):18} {lifecycle.meaning(state)}")
    print("\nallowed moves from each state")
    for state in lifecycle.STATES:
        edges = lifecycle.allowed_next(state)
        text = ", ".join(edges) if edges else "nothing (terminal)"
        print(f"  {state:20} {text}")
    print(
        "\nprotected (needs force + reason to gain a version): "
        + ", ".join(sorted(lifecycle.PROTECTED))
    )
    print("needs a written reason to enter: " + ", ".join(sorted(lifecycle.REQUIRES_REASON)))
    return 0


def _cmd_list(store: ContentStore, args) -> int:
    try:
        rows = store.list_items(
            state=args.state,
            domain=args.domain,
            kind=args.kind,
            include_archived=args.include_archived,
            limit=args.limit,
        )
    except ContentError as exc:
        print(f"content: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({"items": rows, "counts": store.counts()}, indent=2, ensure_ascii=False))
        return 0
    if not rows:
        print("no content items yet — run: scripts\\content.py backfill --dry-run")
    else:
        print(f"{'item_id':17} {'state':19} {'v':>2} {'words':>5}  title")
        for row in rows:
            version = store.current_version(str(row["item_id"])) or {}
            print(
                f"{row['item_id']:17} {row['state']:19} "
                f"{int(row['current_version'] or 0):>2} {int(version.get('word_count') or 0):>5}  "
                f"{str(row['title'])[:64]}"
            )
    print("\nby state: " + " · ".join(f"{count} {state}" for state, count in store.counts().items() if count))
    return 0


def _cmd_show(store: ContentStore, args) -> int:
    try:
        summary = summarise(store, args.item_id)
    except ContentError as exc:
        print(f"content: {exc}", file=sys.stderr)
        return 1
    if args.json:
        summary["versions"] = store.versions(args.item_id)
        print(json.dumps(summary, indent=2, ensure_ascii=False, default=str))
        return 0
    print(f"{summary['item_id']}  {summary['state_label']}  ({summary['state']})")
    print(f"  title    {summary['title']}")
    print(f"  kind     {summary['kind']} · domain {summary['domain'] or '—'}")
    print(f"  links    event={summary['event_id'] or '—'} brief={summary['brief_id'] or '—'}")
    print(
        f"  version  {summary['current_version']} of {summary['version_count']}"
        f" · {summary['word_count']} words · author {summary['author']}"
        f" · model {summary['model'] or '—'} · prompt {summary['prompt_version'] or '—'}"
    )
    print(f"  flags    locked={summary['locked']} protected={summary['protected']} terminal={summary['terminal']}")
    if summary["has_content"]:
        print(f"  headline {summary['headline']}")
    else:
        print("  content  no version stored yet")
    steps = summary["steps_to_approval"]
    print(
        f"  next     {', '.join(summary['allowed_next']) or 'nothing (terminal)'}"
        + (f" · {steps} step(s) from the owner's gate" if steps is not None else "")
    )
    print("  history")
    for entry in summary["history"]:
        arrow = f"{entry['from_state'] or '(new)'} → {entry['to_state']}"
        reason = f" — {entry['reason']}" if entry["reason"] else ""
        print(f"    {entry['created_at']}  {arrow:40} [{entry['actor']}]{reason}")
    return 0


def _cmd_move(store: ContentStore, args) -> int:
    try:
        result = store.transition(
            args.item_id,
            args.to_state,
            reason=args.reason,
            actor=args.actor,
            force=args.force,
        )
    except (ContentError, lifecycle.IllegalTransition) as exc:
        print(f"content: {exc}", file=sys.stderr)
        return 1
    if not result["changed"]:
        print(f"{args.item_id} was already {args.to_state}; nothing written")
        return 0
    print(f"{args.item_id}: {result['from']} → {result['state']}")
    return 0


def _cmd_lock(store: ContentStore, args) -> int:
    try:
        item = store.set_lock(args.item_id, not args.unlock, reason=args.reason)
    except ContentError as exc:
        print(f"content: {exc}", file=sys.stderr)
        return 1
    print(f"{args.item_id} locked={bool(int(item['locked'] or 0))}")
    return 0


def _note(args, message: str) -> None:
    """A progress line, sent where it cannot corrupt ``--json`` output.

    ``backup: …`` printed on stdout used to make ``backfill --json`` unparseable, which turns a
    machine-readable mode into a human-only one. Diagnostics belong on stderr regardless.
    """
    print(message, file=sys.stderr if getattr(args, "json", False) else sys.stdout)


def _cmd_backfill(store: ContentStore, args) -> int:
    settings = Settings.from_env()
    if not args.dry_run:
        try:
            path = backup_database(settings, reason="before-content-backfill")
            _note(args, f"backup: {path.name}")
        except Exception as exc:  # noqa: BLE001 - refusing to write is the correct outcome
            print(f"backup failed, refusing to write: {exc}", file=sys.stderr)
            return 1
    report = backfill_from_briefs(store.conn, dry_run=args.dry_run, limit=args.limit)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
        return 0
    print(
        f"{report['briefs_seen']} brief(s) seen · "
        f"{'would create' if report['dry_run'] else 'created'} {report['items_created']} item(s)"
        f" and {report['versions_created']} version(s) · already present {report['already_present']}"
        f" · unclassifiable {report['unlinked']}"
    )
    for state, count in sorted(report["by_state"].items()):
        print(f"  {count:>3} {state}")
    for note in report["notes"]:
        print(f"  note: {note}")
    if report["dry_run"]:
        print("dry run: nothing was written")
    elif report.get("state_totals"):
        print("totals now: " + " · ".join(
            f"{count} {state}" for state, count in report["state_totals"].items() if count
        ))
    return 0


def _cmd_gaps(store: ContentStore, args) -> int:
    rows = brief_link_gaps(store.conn)
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False, default=str))
        return 0
    if not rows:
        print("no gaps: every brief has an item and the states agree")
        return 0
    print(f"{len(rows)} inconsistency(s) reported. Nothing here is repaired automatically:")
    for row in rows:
        print(f"  {row['brief_id']}  {row['kind']}: {row['detail']}")
    return 0


def _cmd_sync(store: ContentStore, args) -> int:
    brief_ids = [args.brief] if args.brief else unlinked_brief_ids(store.conn)
    if args.dry_run:
        plans = [preview_sync(store.conn, brief_id, reason=args.reason) for brief_id in brief_ids]
        if args.json:
            print(json.dumps({"dry_run": True, "plans": plans}, indent=2, ensure_ascii=False))
            return 0
        if not plans:
            print("nothing to sync: every brief already has a content item")
            return 0
        for plan in plans:
            head = f"{plan['brief_id']}  "
            head += plan["item_id"] or "no item"
            print(head)
            for action in plan["actions"]:
                print(f"    would {action}")
            for blocker in plan["blocked"]:
                print(f"    blocked: {blocker}")
        print("dry run: nothing was written")
        return 0

    settings = Settings.from_env()
    if not brief_ids:
        # Decided before the backup: a run with nothing to repair should not leave a database
        # copy behind every time someone checks.
        print("nothing to sync: every brief already has a content item")
        return 0
    try:
        path = backup_database(settings, reason="before-content-sync")
        _note(args, f"backup: {path.name}")
    except Exception as exc:  # noqa: BLE001 - refusing to write is the correct outcome
        print(f"backup failed, refusing to write: {exc}", file=sys.stderr)
        return 1
    if args.brief:
        reports = [sync_brief(store.conn, args.brief, actor="owner", reason=args.reason)]
    else:
        reports = sync_missing_briefs(store.conn)
    if args.json:
        print(json.dumps({"reports": reports}, indent=2, ensure_ascii=False, default=str))
        return 0
    created = sum(1 for report in reports if report.get("created"))
    versions = sum(1 for report in reports if report.get("new_version"))
    moved = sum(1 for report in reports if report.get("moved"))
    notes = [report for report in reports if report.get("note")]
    print(
        f"{len(reports)} brief(s) synced · {created} item(s) created · "
        f"{versions} version(s) written · {moved} state(s) moved"
    )
    for report in notes:
        print(f"  {report['brief_id']}: {report['note']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    _configure_console()
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    connection = connect(settings.database_file)
    store = ContentStore(connection)
    handlers = {
        "states": _cmd_states,
        "list": _cmd_list,
        "show": _cmd_show,
        "move": _cmd_move,
        "lock": _cmd_lock,
        "backfill": _cmd_backfill,
        "gaps": _cmd_gaps,
        "sync": _cmd_sync,
    }
    try:
        return handlers[args.command](store, args)
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
