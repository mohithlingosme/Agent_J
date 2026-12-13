"""Show what this machine can actually do, at what cost, and how we know.

    .venv\\Scripts\\python.exe scripts\\providers.py
    .venv\\Scripts\\python.exe scripts\\providers.py --dry-run
    .venv\\Scripts\\python.exe scripts\\providers.py --no-check --dry-run
    .venv\\Scripts\\python.exe scripts\\providers.py --json
    .venv\\Scripts\\python.exe scripts\\providers.py --remote

The table is the point: one row per declared provider, with the state produced by a
real probe and the observation that produced it. Writing takes a verified database
backup first, the same way maintenance does, and ``--remote`` is the only flag that
sends a request beyond this machine (one unauthenticated GET of each declared
public Space, to ask whether it is running).

``--dry-run`` writes nothing at all — no backup, no sync, no state — which makes it the
form to recommend from the RUNBOOK and from ``startup.cmd``. With ``--no-check`` it reads
the states the last real check left in the database; without it, it re-probes and shows
what those probes would have written.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lexbrief import policy  # noqa: E402
from lexbrief.backup import backup_database  # noqa: E402
from lexbrief.config import Settings  # noqa: E402
from lexbrief.providers import (  # noqa: E402
    CATALOGUE,
    ProbeEnvironment,
    ProviderRegistry,
    check_all,
    preview_rows,
)
from lexbrief.providers.catalogue import UNCHECKED, validate  # noqa: E402
from lexbrief.storage.repo import connect  # noqa: E402

_WIDTH = 26


def _configure_console() -> None:
    """Keep the ₹ in the table printable from a cp1252 console.

    ``providers.cmd`` passes ``-X utf8`` and works, but the usage line in this
    module's docstring does not, and the detail strings carry "₹0". Without this
    the documented command raised ``UnicodeEncodeError`` after already writing.
    """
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
        prog="providers",
        description="LexBrief provider registry: capability states from real probes.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="probe and print, but write nothing to the database",
    )
    parser.add_argument(
        "--no-check",
        action="store_true",
        help="print the stored states instead of re-probing",
    )
    parser.add_argument(
        "--remote",
        action="store_true",
        help="ask each declared public Hugging Face Space whether it is running",
    )
    parser.add_argument(
        "--no-backup",
        action="store_true",
        help="skip the SQLite backup taken before writing",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--provider", default="", metavar="ID", help="limit the output to one provider"
    )
    return parser


def format_table(rows: list[dict], *, problems: list[str]) -> str:
    lines = [
        "LexBrief providers — every state below comes from a probe, a real call, or",
        "the declaration itself for routes that are manual or do not exist for us.",
        f"Budget: {policy.BUDGET_INR:.0f} INR. No row may be substituted for another by price.",
        "",
        f"{'capability':10} {'provider':20} {'state':{_WIDTH}} {'why'}",
        f"{'-'*10} {'-'*20} {'-'*_WIDTH} {'-'*40}",
    ]
    for row in rows:
        why = str(row.get("detail") or row.get("meaning") or "")
        if len(why) > 150:
            why = why[:147] + "..."
        lines.append(
            f"{row['capability']:10} {row['provider_id']:20} {str(row['state']):{_WIDTH}} {why}"
        )
    lines.append("")
    if problems:
        lines.append("catalogue problems:")
        lines.extend(f"  - {problem}" for problem in problems)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    _configure_console()
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    problems = validate()

    connection = connect(settings.database_file)
    try:
        registry = ProviderRegistry(connection)
        if not args.dry_run and not args.no_backup:
            try:
                backup_database(settings, reason="before-provider-check")
            except Exception as exc:
                print(f"backup failed, refusing to write: {exc}", file=sys.stderr)
                return 1

        sync = {"created": 0, "updated": 0, "undeclared": []} if args.dry_run else registry.sync()
        results = []
        if not args.no_check:
            env = ProbeEnvironment.for_settings(settings)
            results = check_all(CATALOGUE, env, allow_network=args.remote)
            if not args.dry_run:
                registry.apply_checks(results)
        # A dry run that ran probes shows what those probes *would* have written. A dry run that
        # skipped them (--no-check) has nothing of its own to show, so it shows what the registry
        # last recorded: printing 'unchecked' for a provider the database holds as available would
        # be exactly the dishonesty this table exists to prevent, and --no-check --dry-run is the
        # only combination that looks at the real states without writing a backup or syncing.
        preview = args.dry_run and not args.no_check
        stored = preview_rows(results) if preview else registry.rows()
        rows = [
            row
            for row in stored
            if not args.provider or row["provider_id"] == args.provider
        ]
        summary = (
            registry.summary()
            if not preview
            else {
                "providers": len(rows),
                "by_state": {},
                "calls": {},
                "cost_inr": 0.0,
                "budget_inr": policy.BUDGET_INR,
            }
        )
        if args.dry_run:
            if not preview:
                summary["by_state"] = {}
            for row in rows:
                summary["by_state"][row["state"]] = (
                    summary["by_state"].get(row["state"], 0) + 1
                )
        elif args.provider:
            # The footer says "N of M providers shown", so the state tally beside it has to be
            # the tally of what is shown. registry.summary() counts all of them.
            summary["by_state"] = {}
            for row in rows:
                summary["by_state"][row["state"]] = (
                    summary["by_state"].get(row["state"], 0) + 1
                )
    finally:
        connection.close()

    if args.json:
        print(
            json.dumps(
                {
                    "sync": sync,
                    "summary": summary,
                    "providers": rows,
                    "checks": [result.as_dict() for result in results],
                    "catalogue_problems": problems,
                    "dry_run": args.dry_run,
                    "remote": args.remote,
                },
                indent=2,
                ensure_ascii=False,
                default=str,
            )
        )
    else:
        print(format_table(rows, problems=problems))
        never = [row["provider_id"] for row in rows if row["state"] == UNCHECKED]
        print(
            f"{len(rows)} of {summary['providers']} providers shown · "
            + " · ".join(
                f"{count} {state}" for state, count in sorted(summary["by_state"].items())
            )
        )
        print(f"provider calls recorded: {sum(summary['calls'].values()) or 0}")
        if never:
            print(f"not checked yet (shown as 'not checked', never as available): {', '.join(never)}")
        if not args.remote:
            print("no request left this machine; add --remote to ask a Space directly")
        if args.dry_run:
            print("dry run: nothing was written")
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
