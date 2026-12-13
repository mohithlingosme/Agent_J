"""Command line entry point for golden-set brief evaluation.

    lexbrief-eval run --limit 1
    lexbrief-eval run --case law_br_shetty
    lexbrief-eval run --limit 0 --json
    lexbrief-eval run --dry-run

One case at a time, using the same Ollama client and ``generate.lock`` as the
production pipeline, so the 8 GB / one-model-call constraint is preserved.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from lexbrief import __version__
from lexbrief.config import Settings
from lexbrief.evaluation import (
    DEFAULT_GOLDEN_SET,
    EvaluationError,
    load_golden_set,
    run_evaluation,
    save_reports,
)
from lexbrief.locks import LockHeld, acquire, release
from lexbrief.runlog import append_log

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lexbrief-eval",
        description=(
            "Score generated briefs against the frozen golden set with "
            "deterministic length, fact, grounding and tone checks."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")
    run = sub.add_parser("run", help="generate and score briefs for selected cases")
    run.add_argument(
        "--set",
        type=Path,
        default=None,
        metavar="PATH",
        help=f"golden set path (default: {DEFAULT_GOLDEN_SET})",
    )
    run.add_argument(
        "--case",
        action="append",
        default=[],
        metavar="ID",
        help="case id to run (repeatable); overrides the positional order",
    )
    run.add_argument(
        "--limit",
        type=int,
        default=1,
        metavar="N",
        help="number of cases to run, in file order; 0 means all (default: 1)",
    )
    run.add_argument("--dry-run", action="store_true", help="list cases; no model call")
    run.add_argument("--json", action="store_true", help="print the full report as JSON")
    run.add_argument(
        "--output",
        type=Path,
        default=None,
        metavar="PATH",
        help="write the JSON report here instead of data/reports/evaluation/",
    )
    run.add_argument(
        "--no-markdown", action="store_true", help="skip the Markdown report"
    )
    run.add_argument(
        "--force-lock", action="store_true", help="replace a stale generate lock"
    )
    run.add_argument(
        "--verbose",
        action="store_true",
        help="print every warning and failure flag",
    )
    return parser


def _lock_path(settings: Settings) -> Path:
    return (settings.logs_root / "ai" / "generate.lock").resolve()


def _print_case(case: dict, *, verbose: bool) -> None:
    if case.get("status") != "ok":
        print(
            f"  {case.get('status', 'failed'):<16} {case.get('case_id', '?'):<34} "
            f"{case.get('error', '')}"
        )
        return
    scoring = case["scoring"]
    facts = scoring["facts"]
    fails = sum(1 for flag in scoring["flags"] if flag["severity"] == "fail")
    warns = sum(1 for flag in scoring["flags"] if flag["severity"] == "warn")
    print(
        f"  {scoring['verdict']:<7} {case['case_id']:<34} "
        f"score {scoring['score']:>3}/100  {scoring['sections']['body']:>3} words  "
        f"facts {len(facts['matched'])}/{facts['expected']}  {fails} fail / {warns} warn"
    )
    if verbose:
        for flag in scoring["flags"]:
            print(f"      {flag['severity']:<5} {flag['code']}: {flag['message']}")


def _cmd_run(args: argparse.Namespace, settings: Settings) -> int:
    if args.limit < 0:
        print("--limit must be 0 (all) or a positive number", file=sys.stderr)
        return EXIT_USAGE
    try:
        golden = load_golden_set(args.set or DEFAULT_GOLDEN_SET)
    except EvaluationError as exc:
        print(f"lexbrief-eval: {exc}", file=sys.stderr)
        return EXIT_USAGE

    if args.dry_run:
        try:
            report = run_evaluation(
                settings,
                golden,
                case_ids=args.case or None,
                limit=args.limit,
                dry_run=True,
            )
        except EvaluationError as exc:
            print(f"lexbrief-eval: {exc}", file=sys.stderr)
            return EXIT_USAGE
        if args.json:
            print(json.dumps(report, indent=2, ensure_ascii=False))
            return EXIT_OK
        print(
            f"dry run: {report['cases_requested']} case(s) from {golden.path}; "
            "no model call"
        )
        for case in report["cases"]:
            print(
                f"  planned {case['case_id']:<34} "
                f"{len(case['articles'])} article(s), "
                f"{case['expected_facts']} expected facts, {case['domain']}"
            )
        return EXIT_OK

    lock = _lock_path(settings)
    try:
        acquire(lock, force=args.force_lock, label="another brief job")
    except (LockHeld, OSError) as exc:
        print(f"lexbrief-eval: {exc}", file=sys.stderr)
        return EXIT_USAGE

    try:
        report = run_evaluation(
            settings,
            golden,
            case_ids=args.case or None,
            limit=args.limit,
        )
    except EvaluationError as exc:
        print(f"lexbrief-eval: {exc}", file=sys.stderr)
        return EXIT_USAGE
    finally:
        release(lock)

    try:
        written = save_reports(
            report,
            settings,
            output=args.output,
            markdown=not args.no_markdown,
        )
    except OSError as exc:
        print(f"lexbrief-eval: cannot write report: {exc}", file=sys.stderr)
        return EXIT_FAILED

    append_log(
        settings,
        "evaluation",
        f"run={report['run_id']} status={report['status']} "
        f"pass={report['cases_passed']} review={report['cases_review']} "
        f"fail={report['cases_failed']} score={report['score']}",
    )

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(
            f"evaluation: {report['cases_requested']} case(s), "
            f"model {report['model']}, prompts "
            f"{report['prompt_versions']['extraction']}+"
            f"{report['prompt_versions']['brief']}"
        )
        for case in report["cases"]:
            _print_case(case, verbose=args.verbose)
        if report.get("aborted"):
            print(f"  aborted: {report['aborted']}")
        mean = f", mean score {report['score']}" if report["score"] is not None else ""
        print(
            f"evaluation: {report['cases_passed']} pass, "
            f"{report['cases_review']} review, {report['cases_failed']} fail{mean}"
        )
    print(f"report: {written['json']}")
    if "markdown" in written:
        print(f"markdown: {written['markdown']}")

    if report.get("aborted") or report["cases_failed"]:
        return EXIT_FAILED
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(argv) if argv is not None else sys.argv[1:]
    if not arguments:
        arguments = ["run"]
    elif arguments[0].startswith("-") and arguments[0] not in {
        "-h",
        "--help",
        "--version",
    }:
        arguments = ["run", *arguments]
    args = build_parser().parse_args(arguments)
    settings = Settings.from_env()
    if args.command == "run":
        return _cmd_run(args, settings)
    build_parser().print_help()
    return EXIT_USAGE


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
