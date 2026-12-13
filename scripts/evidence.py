"""Look at and repair the evidence ledger from the command line.

    .venv\\Scripts\\python.exe scripts\\evidence.py summary
    .venv\\Scripts\\python.exe scripts\\evidence.py backfill --dry-run
    .venv\\Scripts\\python.exe scripts\\evidence.py report --brief brf_xxxxxxxxxxxx
    .venv\\Scripts\\python.exe scripts\\evidence.py report --brief brf_xxxxxxxxxxxx --markdown docs\\verify.md
    .venv\\Scripts\\python.exe scripts\\evidence.py claims --item itm_xxxxxxxxxxxx
    .venv\\Scripts\\python.exe scripts\\evidence.py verify --all
    .venv\\Scripts\\python.exe scripts\\evidence.py status clm_xxxxxxxxxxxx --set verified --reason "..."

Nothing here calls a model, reaches the network, or publishes anything, and every command runs
in well under a second on the live database: verification is string comparison against stored
articles, which is why it can afford to run on every brief.

The writing commands (``backfill``, ``verify``, ``status``) touch only ``citations``,
``evidence_claims``, ``evidence_links`` and ``verification_reports`` — never a brief, never a
content item. They take a verified database backup first and refuse to run without one, the
same way ``content.py`` does; ``--dry-run`` decides before the backup so a check that writes
nothing leaves no copy behind.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lexbrief.backup import backup_database  # noqa: E402
from lexbrief.config import Settings  # noqa: E402
from lexbrief.evidence import identifiers, report as evidence_report  # noqa: E402
from lexbrief.evidence.ledger import (  # noqa: E402
    CLAIM_STATUSES,
    EvidenceLedger,
    backfill_claims_from_briefs,
    strength,
)
from lexbrief.storage.repo import connect  # noqa: E402


def _limit(args: argparse.Namespace) -> int:
    """``--limit 0`` means "all of them", which is what a reviewer means by it."""
    try:
        value = int(getattr(args, "limit", 40))
    except (TypeError, ValueError):
        return 40
    return value if value > 0 else 10 ** 9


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="evidence",
        description="LexBrief evidence ledger: claims, citations, verification reports.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    summary = sub.add_parser("summary", help="ledger totals and the newest reports")
    summary.add_argument("--limit", type=int, default=8)
    summary.add_argument("--json", action="store_true")

    claims = sub.add_parser("claims", help="list the claims recorded for one piece")
    claims.add_argument("--item", default="", help="content item id")
    claims.add_argument("--brief", default="", help="brief id (resolved to its item)")
    claims.add_argument("--status", default="", choices=list(CLAIM_STATUSES) + [""])
    claims.add_argument(
        "--limit", type=int, default=40,
        help="rows to print (0 for all); with no --item/--brief the whole ledger is listed",
    )
    claims.add_argument("--json", action="store_true")

    show = sub.add_parser("show", help="one claim, its citations and its identifier findings")
    show.add_argument("claim_id")
    show.add_argument("--json", action="store_true")

    backfill = sub.add_parser(
        "backfill", help="lift briefs.context_json into ledger claims and ground them"
    )
    backfill.add_argument("--dry-run", action="store_true")
    backfill.add_argument("--limit", type=int, default=0)
    backfill.add_argument(
        "--no-verify", action="store_true", help="create claims without linking citations"
    )
    backfill.add_argument("--json", action="store_true")

    verify = sub.add_parser("verify", help="re-derive claim statuses from stored sources")
    group = verify.add_mutually_exclusive_group(required=True)
    group.add_argument("--item", default="")
    group.add_argument("--brief", default="")
    group.add_argument("--all", action="store_true")
    verify.add_argument("--json", action="store_true")

    status = sub.add_parser("status", help="record an owner decision on one claim")
    status.add_argument("claim_id")
    status.add_argument("--set", required=True, dest="new_status", choices=list(CLAIM_STATUSES))
    status.add_argument("--reason", required=True)
    status.add_argument("--actor", default="owner")
    status.add_argument("--json", action="store_true")

    report = sub.add_parser(
        "report", help="the verification report an approval has to answer to"
    )
    source = report.add_mutually_exclusive_group(required=True)
    source.add_argument("--brief", default="")
    source.add_argument("--item", default="")
    report.add_argument("--no-store", action="store_true", help="read without recording")
    report.add_argument("--markdown", default="", help="also write the report as Markdown")
    report.add_argument("--json", action="store_true")

    ident = sub.add_parser(
        "identifiers", help="check one piece's identifiers without touching the ledger"
    )
    ident_source = ident.add_mutually_exclusive_group(required=True)
    ident_source.add_argument("--brief", default="")
    ident_source.add_argument("--item", default="")
    ident_source.add_argument("--file", default="", help="check a Markdown/text file instead")
    ident.add_argument("--json", action="store_true")

    return parser


# -- read-only commands ----------------------------------------------------


def _resolve_item(ledger: EvidenceLedger, args: argparse.Namespace) -> str:
    item = getattr(args, "item", "") or ""
    if item:
        return str(item)
    brief = getattr(args, "brief", "") or ""
    if not brief:
        return ""
    row = ledger.conn.execute(
        "SELECT item_id FROM content_items WHERE brief_id = ?", (brief,)
    ).fetchone()
    if row is None:
        raise SystemExit(f"no content item for brief {brief} — run scripts\\content.py sync first")
    return str(row[0])


def _cmd_summary(ledger: EvidenceLedger, args: argparse.Namespace) -> int:
    conn = ledger.conn
    totals = {
        "claims": conn.execute("SELECT COUNT(*) FROM evidence_claims").fetchone()[0],
        "citations": conn.execute("SELECT COUNT(*) FROM citations").fetchone()[0],
        "links": conn.execute("SELECT COUNT(*) FROM evidence_links").fetchone()[0],
        "reports": conn.execute("SELECT COUNT(*) FROM verification_reports").fetchone()[0],
        "by_status": ledger.counts(),
    }
    rows = [
        dict(row)
        for row in conn.execute(
            "SELECT report_id, brief_id, item_id, verdict, ready_for_approval, summary,"
            " created_at FROM verification_reports ORDER BY created_at DESC LIMIT ?",
            (max(1, args.limit),),
        ).fetchall()
    ]
    if args.json:
        print(json.dumps({"totals": totals, "reports": rows}, indent=2, ensure_ascii=False))
        return 0
    print(
        f"{totals['claims']} claim(s) · {totals['citations']} citation(s) ·"
        f" {totals['links']} link(s) · {totals['reports']} stored report(s)"
    )
    for status in CLAIM_STATUSES:
        if totals["by_status"].get(status):
            print(f"  {status:24} {totals['by_status'][status]}")
    if rows:
        print("\nnewest reports")
        for row in rows:
            flag = "ok " if row["ready_for_approval"] else "HOLD"
            print(f"  [{flag}] {row['created_at']} {row['brief_id'] or row['item_id']}"
                  f" {row['verdict']} — {row['summary']}")
    else:
        print("\nno verification report has been generated yet")
    return 0


def _cmd_claims(ledger: EvidenceLedger, args: argparse.Namespace) -> int:
    item_id = _resolve_item(ledger, args)
    claims = ledger.claims_for(item_id, status=args.status)
    if args.json:
        print(json.dumps({"item_id": item_id, "claims": claims}, indent=2, ensure_ascii=False))
        return 0
    scope = item_id or "the whole ledger"
    if not claims:
        print(
            f"no claims recorded for {scope}"
            + (f" with status {args.status}" if args.status else "")
        )
        return 0
    claims = sorted(
        claims, key=lambda row: (strength(str(row["status"])), str(row["created_at"]))
    )
    print(f"{len(claims)} claim(s) for {scope}, weakest first")
    for row in claims[: _limit(args)]:
        print(f"  [{str(row['status']):22}] {str(row['kind']):9} {str(row['text'])[:88]}")
    if len(claims) > _limit(args):
        print(f"  … {len(claims) - _limit(args)} more (pass --limit 0 for all)")
    return 0


def _cmd_show(ledger: EvidenceLedger, args: argparse.Namespace) -> int:
    claim = ledger.claim(args.claim_id)
    if claim is None:
        print(f"no claim {args.claim_id}", file=sys.stderr)
        return 1
    links = ledger.links_for(args.claim_id)
    sources = ledger.sources_for_item(str(claim["item_id"] or ""))
    check = identifiers.check_fields(
        {"claim": str(claim["text"])},
        corpus=identifiers.build_corpus(
            sources, ledger.citations_for_articles(
                [str(row["article_id"]) for row in sources]
            )
        ),
    )
    payload = {"claim": claim, "links": links, "identifiers": check}
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
        return 0
    print(f"{claim['claim_id']}  [{claim['status']}]  kind={claim['kind']}")
    print(f"  {claim['text']}")
    print(f"  why: {claim['rationale'] or '(no rationale recorded)'}")
    if links:
        print(f"  {len(links)} citation(s):")
        for row in links:
            print(
                f"    {row['support']:11} {row['method'] or '—':18}"
                f" {str(row['url'])[:64]}"
            )
    else:
        held = (
            " — the status here is the owner's recorded decision, not a citation"
            if ledger.is_manual(str(claim["claim_id"]))
            else ""
        )
        print(f"  no citation is linked, so the ledger does not support this claim{held}")
    print(f"  identifiers: {check['verdict']} ({check['identifiers']} found)")
    for finding in check["findings"][:10]:
        if finding["status"] == identifiers.STATUS_GROUNDED:
            continue
        print(f"    {finding['status']:10} {finding['kind']:18} {finding['text'][:60]}")
    return 0


def _cmd_identifiers(ledger: EvidenceLedger, args: argparse.Namespace) -> int:
    if args.file:
        path = Path(args.file)
        if not path.is_file():
            print(f"no such file: {path}", file=sys.stderr)
            return 1
        check = identifiers.check_fields(
            {"file": path.read_text(encoding="utf-8", errors="replace")}
        )
        check["note"] = (
            "a bare file has no stored sources to compare against, so every identifier is"
            " reported as unchecked rather than cleared"
        )
    else:
        item_id = _resolve_item(ledger, args)
        if not item_id:
            print("pass --brief, --item or --file")
            return 1
        report = evidence_report.build_report(ledger.conn, item_id=item_id)
        check = {"verdict": report["verdict"], **report["identifiers"],
                 "findings": report["findings"], "corpus": report["corpus"]}
        check["blockers"] = report["blockers"]
        check["warnings"] = report["warnings"]
    if args.json:
        print(json.dumps(check, indent=2, ensure_ascii=False, default=str))
        return 0
    print(f"verdict: {check['verdict']}")
    print(f"corpus: {check.get('corpus', {}).get('units', 0)} source unit(s)")
    counts = check.get("status_counts") or {}
    print(
        f"identifiers: {check.get('total', check.get('identifiers', 0))} found ·"
        f" {counts.get('grounded', 0)} grounded · {counts.get('weak', 0)} weak"
        f" · {counts.get('unmatched', 0)} unmatched"
        f" · {counts.get('unchecked', 0)} unchecked"
    )
    for row in (check.get("findings") or [])[:20]:
        if row["status"] == identifiers.STATUS_GROUNDED:
            continue
        print(f"  [{row['status']:9}] {row['kind']:19} in {row['origin']}"
              f" — {row['text'][:70]}")
        if row.get("note"):
            print(f"              {row['note']}")
    if check.get("note"):
        print(check["note"])
    return 0


def _cmd_report(ledger: EvidenceLedger, args: argparse.Namespace) -> int:
    item_id = _resolve_item(ledger, args)
    report = evidence_report.build_report(
        ledger.conn,
        item_id=item_id if args.item and not args.brief else "",
        brief_id=args.brief,
        ledger=ledger,
    )
    if not args.no_store:
        report["stored"] = evidence_report.store_report(ledger.conn, report)
    if args.markdown:
        path = Path(args.markdown)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(evidence_report.render_markdown(report), encoding="utf-8")
        _note(args, f"markdown: {path}")
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
        return 0
    print(f"report {report['report_id']} for {report['brief_id'] or report['item_id']}")
    print(f"  verdict: {report['verdict']}")
    print(
        f"  ready for approval: {'yes' if report['ready_for_approval'] else 'no'} —"
        f" {report['reason']}"
    )
    if report.get("override_for"):
        # The same two-category distinction the panel shows: an invented identifier and an
        # unsourced claim ask the owner for different work.
        print(f"  override needed for: {report['override_for']}")
    print(f"  {len(report['blockers'])} blocker(s), {len(report['warnings'])} warning(s)")
    for row in report["blockers"]:
        print(f"    BLOCK {row['kind']} in {row['origin']}: {row['text'][:70]}")
    for row in report["warnings"][:10]:
        print(f"    warn  {row.get('message', '')[:110]}")
    ledger_summary = report.get("ledger") or {}
    print(
        f"  ledger: {ledger_summary.get('claims', 0)} claim(s),"
        f" {ledger_summary.get('material', 0)} material,"
        f" {ledger_summary.get('verified', 0)} verified,"
        f" {ledger_summary.get('requires_human_review', 0)} on hold"
    )
    if not args.no_store:
        ledger.conn.commit()
    return 0


# -- writing commands ------------------------------------------------------


def _cmd_backfill(ledger: EvidenceLedger, args: argparse.Namespace) -> int:
    if not args.dry_run:
        settings = Settings.from_env()
        try:
            path = backup_database(settings, reason="before-evidence-backfill")
            _note(args, f"backup: {path.name}")
        except Exception as exc:  # noqa: BLE001 - refusing to write is the correct outcome
            print(f"backup failed, refusing to write: {exc}", file=sys.stderr)
            return 1
    report = backfill_claims_from_briefs(
        ledger.conn,
        dry_run=args.dry_run,
        limit=args.limit,
        verify=not args.no_verify,
    )
    if not args.dry_run:
        ledger.conn.commit()
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
        return 0
    verb = "would create" if args.dry_run else "created"
    print(
        f"{report['briefs_seen']} brief(s) read · {report['claims_created']} claim(s)"
        f" {verb} · {report['citations_created']} citation(s) · {report['links_created']} link(s)"
    )
    if report["predicted_status"]:
        print("  statuses: " + ", ".join(
            f"{key}={value}" for key, value in sorted(report["predicted_status"].items())
        ))
    for note in report["notes"][:12]:
        print(f"  note: {note}")
    if args.dry_run:
        print("dry run: nothing was written")
    return 0


def _cmd_verify(ledger: EvidenceLedger, args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    try:
        path = backup_database(settings, reason="before-evidence-verify")
        _note(args, f"backup: {path.name}")
    except Exception as exc:  # noqa: BLE001 - refusing to write is the correct outcome
        print(f"backup failed, refusing to write: {exc}", file=sys.stderr)
        return 1
    item_ids: list[str] = []
    if args.all:
        item_ids = [
            str(row[0])
            for row in ledger.conn.execute(
                "SELECT DISTINCT item_id FROM evidence_claims WHERE item_id IS NOT NULL"
            ).fetchall()
        ]
    else:
        resolved = _resolve_item(ledger, args)
        if resolved:
            item_ids = [resolved]
    results = [ledger.recompute(item_id=item_id) for item_id in item_ids]
    ledger.conn.commit()
    payload = {"items": len(item_ids), "results": results}
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
        return 0
    held = sum(len(row["held_for_owner"]) for row in results)
    moved = sum(sum(row["moved"].values()) for row in results)
    print(f"{len(item_ids)} item(s) recomputed · {moved} claim(s) moved ·"
          f" {held} held for the owner")
    for row in results:
        for key, count in sorted(row["moved"].items()):
            print(f"  {key}: {count}")
        for claim_id in row["held_for_owner"][:5]:
            print(f"  held (owner decision recorded): {claim_id}")
    return 0


def _cmd_status(ledger: EvidenceLedger, args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    try:
        path = backup_database(settings, reason="before-evidence-status")
        _note(args, f"backup: {path.name}")
    except Exception as exc:  # noqa: BLE001 - refusing to write is the correct outcome
        print(f"backup failed, refusing to write: {exc}", file=sys.stderr)
        return 1
    outcome = ledger.set_status(
        args.claim_id, args.new_status, reason=args.reason, actor=args.actor
    )
    ledger.conn.commit()
    if args.json:
        print(json.dumps(outcome, indent=2, ensure_ascii=False))
        return 0
    claim = ledger.claim(args.claim_id) or {}
    print(f"{args.claim_id} → {outcome['status']}")
    print(f"  {str(claim.get('text'))[:100]}")
    print(f"  recorded: {claim.get('rationale')}")
    return 0


def main(argv: list[str] | None = None) -> int:
    _configure_console()
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    connection = connect(settings.database_file)
    ledger = EvidenceLedger(connection)
    handlers = {
        "summary": _cmd_summary,
        "claims": _cmd_claims,
        "show": _cmd_show,
        "identifiers": _cmd_identifiers,
        "report": _cmd_report,
        "backfill": _cmd_backfill,
        "verify": _cmd_verify,
        "status": _cmd_status,
    }
    try:
        return handlers[args.command](ledger, args)
    except Exception as exc:  # noqa: BLE001 - a CLI should print one clean line, not a traceback
        if getattr(args, "json", False):
            print(json.dumps({"error": str(exc)}, indent=2))
        print(f"evidence: {exc}", file=sys.stderr)
        return 1
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
