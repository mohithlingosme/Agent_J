"""Owner controls for lean mode and a read-only laptop memory report.

    scripts\\resources.cmd status
    scripts\\resources.cmd lean on --reason "golden evaluation running"
    scripts\\resources.cmd lean off
    scripts\\resources.cmd apps
    scripts\\resources.cmd close msedge            (dry run: says what it would do)
    scripts\\resources.cmd close msedge --yes      (closes every msedge window)
    scripts\\resources.cmd startup                  (read-only Run keys)

Lean mode pauses the hourly migration selector. It never stops the 2-hourly
journalist pass, never unloads a model on its own, and never touches a process
outside the named browsers. `close` refuses anything that is not a browser.

Exit codes: 0 for a normal outcome (including a dry run), 1 for a refusal.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from lexbrief import resources  # noqa: E402
from lexbrief.config import Settings  # noqa: E402


def _print_lean(state: dict) -> None:
    if state["enabled"]:
        since = state["since"] or "an earlier session"
        why = state["reason"] or "no reason recorded"
        print(f"lean mode: ON since {since} — {why} ({state['source']})")
    else:
        print(f"lean mode: off ({state['source']})")


def cmd_status(args: argparse.Namespace, settings: Settings) -> int:
    _print_lean(resources.lean_state(settings))
    print(f"free memory: {resources.free_memory_mb()} MB")
    models = resources.resident_models()
    if models:
        print("resident model(s):")
        for line in models:
            print(f"  {line}")
    else:
        print("resident model(s): none (ollama ps is empty or unavailable)")
    rows = resources.app_report()[: args.top]
    if rows:
        print(f"largest images (tasklist working set, top {len(rows)}):")
        for row in rows:
            mark = " *" if row["closable"] else ""
            print(f"  {row['image']:<28} {row['processes']:>3} proc {row['memory_mb']:>8.1f} MB{mark}")
        print("  * = a browser that `close` may target")
    return 0


def cmd_lean(args: argparse.Namespace, settings: Settings) -> int:
    if args.action == "on":
        state = resources.set_lean(settings, True, args.reason)
        _print_lean(state)
        print("the hourly selector will pause at its next tick; manual `work claim` still works")
        return 0
    if args.action == "off":
        state = resources.set_lean(settings, False)
        _print_lean(state)
        print("the hourly selector resumes at its next tick")
        return 0
    _print_lean(resources.lean_state(settings))
    return 0


def cmd_apps(args: argparse.Namespace, settings: Settings) -> int:
    rows = resources.app_report()
    for row in rows[: args.top]:
        mark = " (closable)" if row["closable"] else ""
        print(f"{row['image']:<28} {row['processes']:>3} proc {row['memory_mb']:>8.1f} MB{mark}")
    closable = [r for r in rows if r["closable"]]
    if closable:
        total = sum(r["memory_mb"] for r in closable)
        print(f"browsers: {len(closable)} image(s), {total:.0f} MB combined")
    else:
        print("browsers: none running")
    return 0


def cmd_close(args: argparse.Namespace, settings: Settings) -> int:
    result = resources.close_app(args.name, yes=args.yes, force=args.force)
    print(result["message"])
    return 0 if result["ok"] else 1


def cmd_startup(args: argparse.Namespace, settings: Settings) -> int:
    items = resources.startup_items()
    if not items:
        print("no Run-key entries readable")
        return 0
    for item in items:
        print(f"[{item['scope']}] {item['name']}: {item['command']}")
    print("read-only: nothing was disabled")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Lean mode and laptop memory controls")
    sub = parser.add_subparsers(dest="command", required=True)

    status = sub.add_parser("status", help="lean state, free RAM, resident model and top images")
    status.add_argument("--top", type=int, default=8)
    status.set_defaults(func=cmd_status)

    lean = sub.add_parser("lean", help="turn the hourly selector pause on or off")
    lean.add_argument("action", choices=["on", "off", "status"])
    lean.add_argument("--reason", default="")
    lean.set_defaults(func=cmd_lean)

    apps = sub.add_parser("apps", help="read-only list of running images by memory")
    apps.add_argument("--top", type=int, default=15)
    apps.set_defaults(func=cmd_apps)

    close = sub.add_parser("close", help="close a named browser (browsers only)")
    close.add_argument("name")
    close.add_argument("--yes", action="store_true", help="do it; without this it only reports")
    close.add_argument("--force", action="store_true", help="taskkill /F /T — may lose unsaved work")
    close.set_defaults(func=cmd_close)

    startup = sub.add_parser("startup", help="read-only list of Windows Run-key entries")
    startup.set_defaults(func=cmd_startup)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    return args.func(args, settings)


if __name__ == "__main__":
    raise SystemExit(main())
