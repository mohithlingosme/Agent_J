"""LexBrief command line entry point.

Only inspection commands exist at this stage. Ingest, process, brief and run
subcommands arrive with their own phases; none of them is stubbed here.
"""

from __future__ import annotations

import argparse
import json
import sys

from lexbrief import __version__
from lexbrief.config import Settings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lexbrief",
        description="Local AI journalist for law, business, finance, technology and AI.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--show-config",
        action="store_true",
        help="Print the resolved settings as JSON and exit.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.show_config:
        json.dump(Settings.from_env().as_dict(), sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
