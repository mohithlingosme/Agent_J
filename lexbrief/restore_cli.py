"""The command line for the recovery path: look, drill, restore, and cover the secret.

    scripts\\restore.cmd status
    scripts\\restore.cmd list
    scripts\\restore.cmd show lexbrief-20261211T231959694289Z.db
    scripts\\restore.cmd drill
    scripts\\restore.cmd ensure --apply
    scripts\\restore.cmd snapshot --to E:\\lexbrief-keys --apply
    scripts\\restore.cmd verify --to E:\\lexbrief-keys
    scripts\\restore.cmd restore --from lexbrief-20261211T231959694289Z.db --apply

Five verbs read (``status``, ``list``, ``show``, ``drill``, ``verify`` -- :func:`lexbrief.restore` opens
every copy in a way that cannot leave a file behind), and three write -- ``ensure``, ``snapshot``,
``restore`` -- each of which prints its whole plan first and needs ``--apply`` to carry it out. Exit
codes are the platform's: ``0`` the thing happened, including a dry run that correctly did nothing,
``1`` this machine got in the way, ``2`` the command was wrong.

The order the verbs are listed in above is the order to use them in on the day something goes wrong.
``status`` says whether there is anything to restore and how far behind it is; ``drill`` proves it
without touching the live file; ``restore --apply`` is the last resort and refuses while the panel or
a run still has the database open. ``show`` before ``restore`` because a backup that restores the
wrong Tuesday is a real way to lose a week.

Nothing here reaches a model, a socket or a credential value: ``snapshot`` copies files without
printing what is inside them, and ``status`` reports only that ``admin.json`` exists.
"""

from __future__ import annotations

import argparse
import json
import sys
import textwrap
import time
from pathlib import Path
from typing import Any, Sequence

from lexbrief import __version__, restore
from lexbrief.backup import STALE_AFTER_HOURS, backup_if_stale
from lexbrief.config import Settings

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2


# -- small printing helpers -------------------------------------------------------


def _say(verb: str, label: str, value: str = "") -> None:
    # The column is 22 wide, and a label that overruns it used to glue itself onto its own value
    # ("write and check the staging copyC:\LexBrief\…"), which is the one thing an aligned screen is
    # supposed to prevent. Overlong labels get a space rather than a collision.
    width = max(22, len(label) + 1)
    print(f"{verb:9}{label:{width}}{value}".rstrip())


def _note(verb: str, text: str) -> None:
    """A sentence too long for one line, wrapped under the value column instead of cut off."""
    for chunk in textwrap.wrap(str(text or ""), width=74):
        print(f"{verb:9}{'':22}{chunk}".rstrip())


def _human(seconds: int) -> str:
    """An age a person compares against a day, not a number ending in three digits."""
    if seconds < 0:
        return "unknown"
    if seconds < 90:
        return f"{seconds} s"
    if seconds < 5400:
        return f"{round(seconds / 60)} min"
    if seconds < 172800:
        return f"{seconds // 3600} h {seconds % 3600 // 60:02d} m"
    return f"{seconds // 86400} d"


def _bytes(value: int) -> str:
    if value < 0:
        return "?"
    if value < 1024:
        return f"{value} B"
    if value < 1024 * 1024:
        return f"{value / 1024:,.0f} KiB"
    return f"{value / (1024 * 1024):,.1f} MiB"


def _emit(payload: dict[str, Any], as_json: bool) -> int | None:
    """Print ``--json`` output and end the verb, or return ``None`` to keep going in text."""
    if not as_json:
        return None
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    # The document carries its own refusals, and stdout stays exactly one object. Saying them again on
    # stderr costs nothing and means a person who asked for JSON in a console still sees the sentence
    # that tells them what to do next, which is the reason the refusals are written out at all.
    _complain(payload)
    return EXIT_OK if payload.get("ok") else EXIT_FAILED


def _complain(payload: dict[str, Any]) -> None:
    for line in payload.get("refusals") or []:
        print(f"lexbrief-restore: {line}", file=sys.stderr)
    for line in payload.get("warnings") or []:
        print(f"lexbrief-restore: note -- {line}", file=sys.stderr)


def _refusal(payload: dict[str, Any]) -> int:
    """Send refusals to stderr, so ``--json`` stdout stays a single parseable object."""
    _complain(payload)
    return EXIT_FAILED


def _rows_of(report: dict[str, Any]) -> str:
    rows = report.get("rows") or {}
    if not rows:
        return "none"
    return ", ".join(f"{name}={count}" for name, count in rows.items())


# -- verbs ------------------------------------------------------------------------


def _cmd_status(args: argparse.Namespace, settings: Settings) -> int:
    info = restore.describe(settings)
    drill = restore.last_drill(settings)
    staleness = backup_if_stale(settings, max_age_hours=args.max_age_hours)
    healthy = bool(info["newest_rotating"]) and not staleness["stale"]
    payload = {
        "action": "status",
        "ok": healthy,
        "backups": info,
        "last_drill": drill,
        "staleness": staleness,
    }
    if (code := _emit(payload, args.json)) is not None:
        return code
    _say("status", "backup folder", f"{info['directory']}  ({info['bytes']:,} bytes)")
    _say("status", "copies", f"{info['copies']} total, {info['rotating']} in the rotation, keep {info['keep']}")
    if info["with_sidecars"]:
        pending = info["with_pending_wal"]
        _say(
            "status",
            "copies with a log",
            f"{info['with_sidecars']}"
            + (f" ({pending} with pages still in the log)" if pending else " (all empty, all closed)"),
        )
        _note(
            "status",
            "not damage -- a restore reads the log too -- but the folder is then not a set of "
            "self-contained files, which is what a copy is for. The logs appear when something opens "
            "a backup through the app; scripts\\restore.cmd list shows which.",
        )
    if info["orphan_sidecars"]:
        _say("status", "orphan logs", ", ".join(info["orphan_sidecars"]))
        _note(
            "status",
            "write-ahead logs whose database the rotation already deleted. Harmless leftovers; "
            "lexbrief.backup prunes them with their copy from now on.",
        )
    newest = info.get("newest") or {}
    if newest:
        _say(
            "status",
            "newest file",
            f"{newest['name']}  {newest['kind']}  {_human(int(newest['age_seconds']))} old",
        )
    rotating = info.get("newest_rotating") or {}
    if rotating:
        _say(
            "status",
            "newest rotating copy",
            f"{rotating['name']}  {_human(int(rotating['age_seconds']))} old",
        )
    else:
        _say("status", "newest rotating copy", "none -- nothing for a plain restore to pick")
    _say(
        "status",
        "live database",
        f"{info['live_database']}  {_bytes(int(info['live_bytes']))}  "
        f"modified {_human(int(info['live_modified_seconds_ago']))} ago",
    )
    gap = int(info["gap_seconds"])
    if gap >= 0:
        losing = "no gap" if not gap else "writes that exist in one file only"
        _say(
            "status",
            "gap a restore loses",
            f"{gap:,} s ({_human(gap)}) from {info['restore_picks']} -- {losing}",
        )
    open_state = info.get("live_open") or {}
    if open_state.get("note"):
        _say(
            "status",
            "live database log",
            f"{open_state['wal_bytes']:,} bytes in {Path(open_state['database']).name}-wal",
        )
        _note("status", open_state["note"])
    if drill:
        _say(
            "status",
            "last drill",
            f"{drill.get('drilled_at', drill.get('modified_at', ''))}  "
            f"{'ok' if drill.get('ok') else 'FAILED'}  {_human(int(drill.get('age_seconds', -1)))} ago",
        )
        if not drill.get("ok"):
            _say("status", "", "the restore path has not worked recently -- scripts\\restore.cmd drill")
    else:
        _say("status", "last drill", "never on this install -- scripts\\restore.cmd drill (reads only)")
    _say("status", "admin.json", "present" if info["credential_exists"] else "absent")
    if info["credential_exists"]:
        _note(
            "status",
            "in no backup. This file is the panel's only authenticator secret, and it leaves with the "
            "disk. Off it with scripts\\restore.cmd snapshot --to <folder> --apply.",
        )
    _say("status", "staleness", staleness["note"])
    allowance = staleness["max_age_hours"]
    if not info["newest_rotating"]:
        _say("status", "verdict", "nothing to restore from -- the folder holds no lexbrief-*.db")
    elif staleness["stale"]:
        _say(
            "status",
            "verdict",
            f"stale: the newest copy is {_human(int(staleness['age_seconds']))} old, past the "
            f"{allowance:g} h allowance. A restore goes back that far -- "
            "scripts\\restore.cmd ensure --apply",
        )
    else:
        _say(
            "status",
            "verdict",
            f"a restore goes back {_human(max(gap, 0))}, inside the {allowance:g} h allowance. The "
            "scheduled pass takes a copy when it is exceeded.",
        )
    return EXIT_OK if healthy else EXIT_FAILED


def _cmd_list(args: argparse.Namespace, settings: Settings) -> int:
    rows = restore.copy_backups(settings)
    if args.json:
        print(json.dumps({"action": "list", "copies": rows, "count": len(rows)}, indent=2, sort_keys=True))
        return EXIT_OK if rows else EXIT_FAILED
    _say("list", "folder", str(Path(settings.backups_root)))
    if not rows:
        _say("list", "", "empty -- no copy of the database exists yet")
        return EXIT_FAILED
    shown = rows if args.limit <= 0 else rows[: args.limit]
    for row in shown:
        flag = "  <- a plain restore picks this" if row["newest_rotating"] else ""
        if row["sidecars"]:
            flag += "  +" + "+".join(
                item["name"].rsplit(".db", 1)[-1] for item in row["sidecars"]
            )
        # The rotated names are 34 characters, so this one table gets a wider first column than the
        # label columns elsewhere in the file: truncating a file name to make a table line up is the
        # wrong trade, because the name is what --from and --show take.
        print(
            f"list     {row['name']:<36}{_bytes(int(row['size'])):>10}  "
            f"{_human(int(row['age_seconds'])):>9} old  {row['kind']}{flag}"
        )
    if len(shown) < len(rows):
        _say("list", "", f"{len(rows) - len(shown)} older file(s) hidden by --limit")
    return EXIT_OK


def _chosen_source(settings: Settings, name: str) -> str:
    """Resolve ``--from`` / a bare name against the backup folder, or the newest rotating copy."""
    if str(name or "").strip():
        candidate = Path(str(name))
        if not candidate.is_absolute():
            candidate = Path(settings.backups_root) / str(name)
        return str(candidate)
    rows = [row for row in restore.copy_backups(settings) if row["subject_to_rotation"]]
    return rows[0]["path"] if rows else ""


def _cmd_show(args: argparse.Namespace, settings: Settings) -> int:
    path = _chosen_source(settings, args.name)
    if not path:
        print("lexbrief-restore: no copy to show -- the backup folder holds no lexbrief-*.db",
              file=sys.stderr)
        return EXIT_FAILED
    if not Path(path).is_file():
        print(f"lexbrief-restore: {path} is not a file; scripts\\restore.cmd list shows what is",
              file=sys.stderr)
        return EXIT_FAILED
    report = restore.inspect_copy(path)
    report["action"] = "show"  # so a --json reader can tell which verb produced the object
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return EXIT_OK if report["ok"] else EXIT_FAILED
    _say("show", "file", report["path"])
    _say("show", "size", f"{report['size']:,} bytes  modified {report['modified_at']}")
    _say("show", "sha256", report["sha256"])
    _say("show", "quick_check", f"{report['integrity'] or report['error'] or '-'}")
    _say("show", "read via", report.get("read_as") or "-")
    _say("show", "tables", f"{report['tables']}  (user_version {report['user_version']}, "
                           f"schema_version {report['schema_version'] or '?'})")
    _say("show", "rows", _rows_of(report))
    if report["missing_tables"]:
        _say("show", "absent tables", ", ".join(report["missing_tables"]))
        _note(
            "show",
            "the app creates these on first open, so an older copy still comes up -- but anything "
            "published or measured since they existed would be gone after a restore.",
        )
    _note("show", report.get("note", ""))
    return EXIT_OK if report["ok"] else EXIT_FAILED


def _cmd_drill(args: argparse.Namespace, settings: Settings) -> int:
    report = restore.rehearse(settings, source=args.source, keep_workspace=args.keep_workspace)
    if (code := _emit(report, args.json)) is not None:
        return code
    _say("drill", "restored from", report["source"] or "-")
    copy = report.get("copy") or {}
    if copy:
        _say("drill", "source copy", f"quick_check {copy.get('integrity') or copy.get('error')}, "
                                    f"{copy.get('tables', 0)} tables, sha {str(copy.get('sha256'))[:16]}…")
        _note("drill", copy.get("note", ""))
        _say("drill", "read via", f"{report.get('source_read') or '-'}; the copy's own read was "
                                  f"{copy.get('read_as') or '-'}")
    rebuilt = report.get("rebuilt") or {}
    if rebuilt:
        _say("drill", "rebuilt file", f"{_bytes(int(rebuilt.get('size', -1)))}, "
                                     f"quick_check {rebuilt.get('integrity') or rebuilt.get('error')}")
        _say("drill", "rows in it", _rows_of(rebuilt))
        if rebuilt.get("missing_tables"):
            _say("drill", "missing tables", ", ".join(rebuilt["missing_tables"]))
    for name, value in (report.get("app_reads") or {}).items():
        _say("drill", "app reads", f"{name} = {value}")
    deltas = report.get("deltas") or {}
    if deltas:
        _say("drill", "vs the live file", ", ".join(f"{k}={v:+d}" if isinstance(v, int) else f"{k}={v}"
                                                   for k, v in deltas.items()))
        _say("drill", "", "negative means the copy has fewer rows: restoring it loses that many records")
    _say("drill", "workspace", report.get("kept") or report.get("workspace") or "removed")
    _say("drill", "record", report.get("record") or "not written")
    if report["ok"]:
        _say("drill", "result", "this copy restores, opens through the app and answers. Live database untouched.")
        return EXIT_OK
    return _refusal(report)


def _cmd_ensure(args: argparse.Namespace, settings: Settings) -> int:
    report = backup_if_stale(
        settings, max_age_hours=args.max_age_hours, reason=args.reason, apply=args.apply
    )
    if (code := _emit(report, args.json)) is not None:
        return code
    verb = "ensure"
    _say(verb, "mode", "apply: a copy is written" if args.apply else "dry run: nothing is written")
    _say(verb, "newest copy", report["newest"] or "none")
    _say(verb, "its age", _human(int(report["age_seconds"])))
    _say(verb, "allowance", f"{report['max_age_hours']:g} h")
    if report["stale"]:
        # Only worth a line when a copy is actually contemplated: the report leaves ``free_bytes`` at
        # its -1 sentinel on the path that decides no copy is due, and printing that as a number would
        # read like an empty disk.
        _say(verb, "free space", f"{report['free_bytes']:,} bytes, needs {report['needed_bytes']:,}")
    if report["taken"]:
        _say(verb, "copied", report["taken"])
        _say(verb, "quick_check", report["verified"])
    _say(verb, "result", report["note"])
    return EXIT_OK if report["ok"] else EXIT_FAILED


def _cmd_snapshot(args: argparse.Namespace, settings: Settings) -> int:
    report = restore.snapshot_credentials(
        settings,
        target=args.to,
        apply=args.apply,
        acknowledge_cloud=args.cloud_acknowledged,
        allow_same_folder=args.inside_data,
    )
    if (code := _emit(report, args.json)) is not None:
        return code
    verb = "snapshot"
    _say(verb, "mode", "apply: files are written" if args.apply else "dry run: nothing is written")
    _say(verb, "from", report["source_directory"])
    _say(verb, "to", report["target"])
    for row in report["files"]:
        _say(verb, row["name"], f"{_bytes(int(row['size']))}  sha {row['sha256'][:16]}…")
    for row in report.get("written") or []:
        _say(verb, "written " + row["name"], f"{row['access']}")
    if report["manifest"]:
        _say(verb, "manifest", report["manifest"])
    for line in report["warnings"]:
        _note(verb, line)
    if not args.apply and not report["refusals"]:
        _say(verb, "result", "nothing written. Add --apply to take the copies.")
        return EXIT_OK
    if report["ok"]:
        _say(verb, "result", "then check it from somewhere else: scripts\\restore.cmd verify --to "
                             + report["target"])
        return EXIT_OK
    return _refusal(report)


def _cmd_verify(args: argparse.Namespace, settings: Settings) -> int:
    report = restore.verify_snapshot(settings, target=args.to)
    if (code := _emit(report, args.json)) is not None:
        return code
    _say("verify", "folder", report["target"])
    for row in report["entries"]:
        _say("verify", row["name"], row.get("state", "") + ("  " + row.get("access", "") if row.get("access") else ""))
    if report["ok"]:
        _say("verify", "result", "every file in the manifest hashes the same, and each is owner-only")
        return EXIT_OK
    for line in report["findings"]:
        _say("verify", "FAIL", line)
    return EXIT_FAILED


def _cmd_restore(args: argparse.Namespace, settings: Settings) -> int:
    plan = restore.restore(
        settings, source=args.source, apply=args.apply, reason=args.reason
    )
    if (code := _emit(plan, args.json)) is not None:
        return code
    verb = "restore"
    _say(verb, "mode", "apply: the live database is replaced" if args.apply else "dry run: nothing is written")
    _say(verb, "live database", plan["live_database"])
    _say(verb, "from", plan["source"] or "-")
    for line in plan.get("notes") or []:
        _note(verb, line)
    for step in plan["steps"]:
        report = step.get("report") or {}
        detail = step["step"]
        tail = step.get("path") or ""
        if report:
            tail += f"  quick_check {report.get('integrity') or report.get('error')}"
            tail += f"  rows {_rows_of(report)}"
        if step.get("verified") is False:
            tail += "  (unverified!)"
        _say(verb, detail, tail)
        if report.get("missing_tables"):
            _say(verb, "", f"this copy predates {', '.join(report['missing_tables'])}")
        _note(verb, report.get("note", ""))
    for line in plan["refusals"]:
        print(f"restore   REFUSE {line}")
    if not args.apply and not plan["refusals"]:
        _say(verb, "result", "nothing written. Add --apply to replace the live database.")
        return EXIT_OK
    if plan["performed"]:
        _say(verb, "kept previous", plan["kept_previous"])
        _say(verb, "result", "the database on disk is now the copy. Restart the panel and the "
                             "scheduled task will pick it up.")
        return EXIT_OK
    return _refusal(plan)


# -- parser -----------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lexbrief-restore",
        description="Inspect, drill and restore LexBrief database backups, and copy the credential file.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    status = sub.add_parser("status", help="what is backed up, how stale, and when the drill last ran")
    status.add_argument("--max-age-hours", type=float, default=STALE_AFTER_HOURS)
    status.add_argument("--json", action="store_true")

    listing = sub.add_parser("list", help="every copy on disk, newest first")
    listing.add_argument("--limit", type=int, default=0, help="show the newest N (0 = all)")
    listing.add_argument("--json", action="store_true")

    show = sub.add_parser("show", help="read one copy without writing to it")
    show.add_argument("name", nargs="?", default="", help="file name or path (default: newest rotating)")
    show.add_argument("--json", action="store_true")

    drill = sub.add_parser("drill", help="restore a copy into a throwaway file and open it with the app")
    drill.add_argument("--from", dest="source", default="", help="copy to drill against")
    drill.add_argument("--keep-workspace", action="store_true", help="leave the rebuilt file for inspection")
    drill.add_argument("--json", action="store_true")

    ensure = sub.add_parser("ensure", help="take a copy if the newest one is too old")
    ensure.add_argument("--max-age-hours", type=float, default=STALE_AFTER_HOURS)
    ensure.add_argument("--reason", default="restore cli")
    ensure.add_argument("--apply", action="store_true", help="actually write the copy")
    ensure.add_argument("--json", action="store_true")

    snapshot = sub.add_parser("snapshot", help="copy data\\admin\\*.json somewhere else, with a manifest")
    snapshot.add_argument("--to", required=True, help="destination folder")
    snapshot.add_argument("--apply", action="store_true", help="write the copies")
    snapshot.add_argument(
        "--cloud-acknowledged",
        action="store_true",
        help="accept that a synced folder uploads the secret to whoever syncs it",
    )
    snapshot.add_argument(
        "--inside-data", action="store_true", help="allow a target inside the data directory"
    )
    snapshot.add_argument("--json", action="store_true")

    verify = sub.add_parser("verify", help="re-hash a credential bundle against its manifest")
    verify.add_argument("--to", required=True, help="the folder snapshot wrote")
    verify.add_argument("--json", action="store_true")

    do = sub.add_parser("restore", help="replace the live database with a copy")
    do.add_argument("--from", dest="source", default="", help="copy to restore (default: newest rotating)")
    do.add_argument("--reason", default="manual")
    do.add_argument("--apply", action="store_true", help="carry the plan out")
    do.add_argument("--json", action="store_true")
    return parser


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
    started = time.monotonic()
    settings = Settings.from_env()
    handlers = {
        "status": _cmd_status,
        "list": _cmd_list,
        "show": _cmd_show,
        "drill": _cmd_drill,
        "ensure": _cmd_ensure,
        "snapshot": _cmd_snapshot,
        "verify": _cmd_verify,
        "restore": _cmd_restore,
    }
    handler = handlers.get(args.command)
    if handler is None:  # pragma: no cover - argparse requires a known subcommand
        print(f"lexbrief-restore: unknown verb {args.command!r}", file=sys.stderr)
        return EXIT_USAGE
    code = handler(args, settings)
    if args.command == "drill" and not args.json:
        print(f"          ({time.monotonic() - started:.1f}s)")
    return code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
