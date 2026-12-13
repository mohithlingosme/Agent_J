"""Command line for the analytics and learning layer.

    lexbrief-analytics status
    lexbrief-analytics health
    lexbrief-analytics list --platform search --metric clicks
    lexbrief-analytics show itm_xxxxxxxxxxxx
    lexbrief-analytics snapshot
    lexbrief-analytics import search-console-export.csv
    lexbrief-analytics search-console
    lexbrief-analytics report weekly
    lexbrief-analytics propose
    lexbrief-analytics diffs
    lexbrief-analytics approve prp_xxxxxxxxxxxx --actor Mohit
    lexbrief-analytics reverse prp_xxxxxxxxxxxx --actor Mohit
    lexbrief-analytics log

Four rules hold across the whole surface, and each is a refusal this command line makes rather than a
habit the caller is asked to remember.

**Nothing writes until you say ``--apply``.** Every verb below first shows the answer — the health
table, the mapped file, the report, the diffs — and says ``dry run: nothing was written``. That is the
state an owner should be in most mornings, and it means a mistyped command cannot corrupt a ledger.
``--apply`` is offered by *every* verb, including the five that cannot write, so the refusal is ours
and says which verb does change the thing you were looking at.

**Every ``--apply`` is preceded by a verified database backup.** :func:`_verified_backup` copies the
database, reopens the copy read-only, runs ``PRAGMA quick_check`` and checks that the copy holds every
table the live database has. A backup that fails any of that stops the verb with exit 1 — the write
never starts on an unproven promise, because the only answer to "it wrote over my data" is a file that
demonstrably still holds it.

**Only a person decides a diff.** ``approve``, ``reject`` and ``reverse`` take the name through
:func:`lexbrief.analytics.learning.require_human`, which refuses ``cli``, ``agent``, ``system`` and the
rest of :data:`lexbrief.content.profiles.AUTOMATION_ACTORS` — along with a blank, because ``--actor ""``
from a task whose variable came unset is silence, not the owner's name borrowed from the environment. So
a scheduled task running this command line cannot quietly accept a profile change: the name recorded is
the name that typed it, and a machine name is refused with exit 2. Proposing, by contrast, is
automation's job and needs no name.

**No model, no lock, ₹0.** This module does not import :mod:`lexbrief.locks`, the orchestrator or the
gateway, so it never waits behind — or in front of — an inference run, and it writes no
``provider_calls`` row. The only network route is ``search-console``, which sends nothing until
``--apply`` because a request spends a quota and can refresh a token, which is a write.

Exit codes, the same three every LexBrief command line uses: **0** the action happened (including a
dry run that correctly wrote nothing); **1** it could not happen on this machine — a refusal from the
ledger, a route not connected, a backup that would not verify; **2** the command itself was wrong — a
bad flag, a metric nobody defined, ``--apply`` on a verb that only reads. argparse raises
``SystemExit`` for its own share of the third case; :func:`main` turns that back into the number so a
caller of the function gets the same answer the process does.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any, Sequence

from lexbrief import __version__
from lexbrief.actionlog import append_action, read_actions
from lexbrief.analytics import learning, reports, searchconsole, sources, store
from lexbrief.backup import backup_database, last_backup
from lexbrief.config import Settings
from lexbrief.content import feedback, profiles
from lexbrief.storage.repo import connect, utc_now

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2

#: An :class:`~lexbrief.analytics.store.AnalyticsError` whose ``kind`` is here was caused by the words
#: on the command line, not by this machine. Retyping the flag is the fix, so it exits 2; everything
#: else — a route not connected, a diff already decided, a backup that would not open — is a fact about
#: the world and exits 1.
USAGE_KINDS = frozenset(
    {
        "bad_actor",
        "bad_day",
        "bad_dimension",
        "bad_flags",
        "bad_group",
        "bad_json",
        "bad_kind",
        "bad_section",
        "bad_source",
        "bad_status",
        "bad_term_filter",
        "bad_value",
        "bad_verdict",
        "bad_window",
        "derived_field",
        "empty_text",
        "metric_not_for_platform",
        "no_actor",
        "not_a_number",
        "not_the_owner",
        "out_of_span",
        "unknown_field",
        "unknown_id",
        "unknown_item",
        "unknown_metric",
        "unknown_platform",
        "unknown_source",
    }
)

#: The verbs that cannot write, and so refuse ``--apply`` with a sentence naming the ones that can.
READ_ONLY_COMMANDS = ("status", "list", "show", "diffs", "log")

#: The verbs that can write. Printed in the refusal above so the help is never out of date.
WRITE_COMMANDS = ("health", "snapshot", "import", "search-console", "report", "propose",
                  "approve", "reject", "reverse")

#: The environment variable that names the owner for a decision, ahead of the Windows login name.
OWNER_ENV = "LEXBRIEF_OWNER"

#: ``name, table, whole-corpus sql, that-day sql`` for every number ``snapshot`` is allowed to store.
#: Declared as data rather than as code so a metric cannot be invented that no table answers, and so
#: ``snapshot --json`` can print the question beside the answer. A missing table skips *both* of its
#: numbers and names itself in ``skipped`` — counting it as zero would read as "nothing happened"
#: rather than "this build cannot see that table".
SNAPSHOT_METRICS: tuple[tuple[str, str, str, str], ...] = (
    ("articles", "articles", "SELECT COUNT(*) FROM articles",
     "SELECT COUNT(*) FROM articles WHERE date(ingested_at) = ?"),
    ("events", "events", "SELECT COUNT(*) FROM events",
     "SELECT COUNT(*) FROM events WHERE date(created_at) = ?"),
    ("events_pending", "events", "SELECT COUNT(*) FROM events WHERE status = 'pending'",
     "SELECT COUNT(*) FROM events WHERE status = 'pending' AND date(created_at) = ?"),
    ("briefs", "briefs", "SELECT COUNT(*) FROM briefs",
     "SELECT COUNT(*) FROM briefs WHERE date(created_at) = ?"),
    ("briefs_published", "briefs", "SELECT COUNT(*) FROM briefs WHERE publish_status = 'published'",
     "SELECT COUNT(*) FROM briefs WHERE publish_status = 'published' AND date(published_at) = ?"),
    ("content_items", "content_items", "SELECT COUNT(*) FROM content_items",
     "SELECT COUNT(*) FROM content_items WHERE date(created_at) = ?"),
    ("content_items_published", "content_items",
     "SELECT COUNT(*) FROM content_items WHERE state = 'published'",
     "SELECT COUNT(*) FROM content_items WHERE state = 'published' AND date(updated_at) = ?"),
    ("content_versions", "content_versions", "SELECT COUNT(*) FROM content_versions",
     "SELECT COUNT(*) FROM content_versions WHERE date(created_at) = ?"),
    ("content_versions_owner", "content_versions",
     "SELECT COUNT(*) FROM content_versions WHERE author = 'owner'",
     "SELECT COUNT(*) FROM content_versions WHERE author = 'owner' AND date(created_at) = ?"),
    ("state_changes", "content_states", "SELECT COUNT(*) FROM content_states",
     "SELECT COUNT(*) FROM content_states WHERE date(created_at) = ?"),
    ("feedback_rows", "editorial_feedback", "SELECT COUNT(*) FROM editorial_feedback",
     "SELECT COUNT(*) FROM editorial_feedback WHERE date(created_at) = ?"),
    ("feedback_unread", "editorial_feedback", "SELECT COUNT(*) FROM editorial_feedback WHERE applied = 0",
     "SELECT COUNT(*) FROM editorial_feedback WHERE applied = 0 AND date(created_at) = ?"),
    ("profiles_approved", "editorial_profiles",
     "SELECT COUNT(*) FROM editorial_profiles WHERE status = 'approved'",
     "SELECT COUNT(*) FROM editorial_profiles WHERE status = 'approved' AND date(approved_at) = ?"),
    ("proposals", "profile_proposals", "SELECT COUNT(*) FROM profile_proposals",
     "SELECT COUNT(*) FROM profile_proposals WHERE date(created_at) = ?"),
    ("proposals_open", "profile_proposals",
     "SELECT COUNT(*) FROM profile_proposals WHERE status = 'proposed'",
     "SELECT COUNT(*) FROM profile_proposals WHERE status = 'proposed' AND date(created_at) = ?"),
    ("proposals_approved", "profile_proposals",
     "SELECT COUNT(*) FROM profile_proposals WHERE status = 'approved'",
     "SELECT COUNT(*) FROM profile_proposals WHERE status = 'approved' AND date(decided_at) = ?"),
    ("proposals_rejected", "profile_proposals",
     "SELECT COUNT(*) FROM profile_proposals WHERE status = 'rejected'",
     "SELECT COUNT(*) FROM profile_proposals WHERE status = 'rejected' AND date(decided_at) = ?"),
    ("proposals_reversed", "profile_proposals",
     "SELECT COUNT(*) FROM profile_proposals WHERE status = 'reversed'",
     "SELECT COUNT(*) FROM profile_proposals WHERE status = 'reversed' AND date(decided_at) = ?"),
    ("observations", "analytics_observations", "SELECT COUNT(*) FROM analytics_observations",
     "SELECT COUNT(*) FROM analytics_observations WHERE day = ?"),
    ("observations_api", "analytics_observations",
     "SELECT COUNT(*) FROM analytics_observations WHERE source = 'api'",
     "SELECT COUNT(*) FROM analytics_observations WHERE source = 'api' AND day = ?"),
    ("observations_manual", "analytics_observations",
     "SELECT COUNT(*) FROM analytics_observations WHERE source = 'manual'",
     "SELECT COUNT(*) FROM analytics_observations WHERE source = 'manual' AND day = ?"),
    ("observations_imported", "analytics_observations",
     "SELECT COUNT(*) FROM analytics_observations WHERE source = 'imported'",
     "SELECT COUNT(*) FROM analytics_observations WHERE source = 'imported' AND day = ?"),
    ("reports_filed", "analytics_reports", "SELECT COUNT(*) FROM analytics_reports",
     "SELECT COUNT(*) FROM analytics_reports WHERE date(created_at) = ?"),
    ("rollups", "analytics_snapshots", "SELECT COUNT(*) FROM analytics_snapshots",
     "SELECT COUNT(*) FROM analytics_snapshots WHERE day = ?"),
    ("health_checks", "source_health", "SELECT COUNT(*) FROM source_health",
     "SELECT COUNT(*) FROM source_health WHERE date(checked_at) = ?"),
    ("health_failing", "source_health", "SELECT COUNT(*) FROM source_health WHERE status = 'failing'",
     "SELECT COUNT(*) FROM source_health WHERE status = 'failing' AND date(checked_at) = ?"),
    ("publications", "publications", "SELECT COUNT(*) FROM publications",
     "SELECT COUNT(*) FROM publications WHERE date(created_at) = ?"),
    ("publications_verified", "publications", "SELECT COUNT(*) FROM publications WHERE verified = 1",
     "SELECT COUNT(*) FROM publications WHERE verified = 1 AND date(created_at) = ?"),
    ("publications_failed", "publications", "SELECT COUNT(*) FROM publications WHERE state = 'failed'",
     "SELECT COUNT(*) FROM publications WHERE state = 'failed' AND date(created_at) = ?"),
    ("publications_automatic", "publications",
     "SELECT COUNT(*) FROM publications WHERE automatic = 1",
     "SELECT COUNT(*) FROM publications WHERE automatic = 1 AND date(created_at) = ?"),
    ("model_calls", "provider_calls", "SELECT COUNT(*) FROM provider_calls",
     "SELECT COUNT(*) FROM provider_calls WHERE date(requested_at) = ?"),
    ("model_cost_inr", "provider_calls", "SELECT COALESCE(SUM(cost_inr), 0) FROM provider_calls",
     "SELECT COALESCE(SUM(cost_inr), 0) FROM provider_calls WHERE date(requested_at) = ?"),
)

#: Named so a test can prove the CLI stores no metric it did not declare a query for.
SNAPSHOT_KEYS: tuple[str, ...] = tuple(
    key for name, _, _, _ in SNAPSHOT_METRICS for key in (name, f"{name}_on_day")
)


class CliError(RuntimeError):
    """A refusal this command line makes itself, carrying the exit code it wants."""

    def __init__(self, message: str, *, exit_code: int = EXIT_FAILED, kind: str = "") -> None:
        super().__init__(message)
        self.exit_code = exit_code
        self.kind = kind or ("usage" if exit_code == EXIT_USAGE else "failed")


# --------------------------------------------------------------------------------------------- setup


def _configure_console() -> None:
    """Keep ₹, → and en-dashes printable from a cp1252 console."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (LookupError, ValueError, OSError):
            pass


def _block(title: str, lines: Iterable[str]) -> None:
    """One headed section of terminal output, indented under its title."""
    print(f"\n{title}")
    for line in lines:
        text = str(line)
        print(text if not text.strip() or text.startswith(" ") else f"  {text}")


def _note(args: argparse.Namespace, message: str) -> None:
    """A diagnostic that must never land inside ``--json`` on stdout.

    A ``backup: …`` line on stdout used to make a JSON payload unparseable, which turns the
    machine-readable mode into a human-only one.
    """
    print(message, file=sys.stderr if getattr(args, "json", False) else sys.stdout)


def _payload(args: argparse.Namespace, data: Any, lines: Sequence[str] = ()) -> None:
    """Print either the JSON document or the human lines, whichever was asked for."""
    if getattr(args, "json", False):
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
        return
    for line in lines:
        print(line)


def _span(pair: Any) -> str:
    """``[4, 16]`` as ``4-16``, and ``[30, 30]`` as ``30``.

    The same convention :mod:`lexbrief.analytics.learning` prints its diffs with, so a terminal and a
    diff never describe one band two ways.
    """
    values = [int(float(value)) for value in (pair or []) if str(value).strip() != ""]
    if not values:
        return "—"
    if len(values) == 1 or values[0] == values[-1]:
        return str(values[0])
    return f"{values[0]}-{values[-1]}"


def _owner_name(args: argparse.Namespace) -> str:
    """Whose name a decision is filed under.

    ``--actor`` first, then ``LEXBRIEF_OWNER``, then the Windows login. The name is not trusted to be a
    person here — :func:`lexbrief.analytics.learning.require_human` decides that — but a default exists
    because the person typing at a console on this single-machine install *is* the owner, and a ledger
    row signed ``cli`` would be the one thing the plan forbids it to be.

    A flag that was typed is answered verbatim, even when it was typed empty. ``--actor ""`` from a
    scheduled task whose shell variable came unset must not quietly borrow the owner's name out of the
    environment and file an approval under it: an empty name is refused by ``require_actor`` like any
    other program's, which is the whole point of asking for one.
    """
    given = getattr(args, "actor", None)
    if given is not None:
        return str(given).strip()
    for name in (OWNER_ENV, "USERNAME", "USER"):
        value = str(os.environ.get(name) or "").strip()
        if value:
            return value
    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001 - no login session is a reason to refuse a decision, not to make one
        return "owner"


def _apply(args: argparse.Namespace) -> bool:
    """Whether this verb was told to write, refusing the flag where there is nothing to write."""
    if not getattr(args, "apply", False):
        return False
    if args.command in READ_ONLY_COMMANDS:
        raise CliError(
            f"{args.command} only reads — it has nothing to write, so --apply is refused. The verbs"
            f" that write are {' and '.join(WRITE_COMMANDS)}.",
            exit_code=EXIT_USAGE,
        )
    return True


def _minimum_n(args: argparse.Namespace) -> int:
    """The §19 sample size this command was told to use, refusing one that switches the rule off.

    Both the report and the proposal run floor a small value rather than recommending on nothing, so a
    silent clamp would let ``--minimum-n 0`` read back as "the owner asked for no threshold and the build
    honoured it" — and let ``-3`` look like it had been accepted too. A number the owner typed is a
    request, not a hint, so an impossible one is answered with exit 2 and nothing computed.
    """
    value = int(getattr(args, "minimum_n", 0) or 0)
    if value < 1:
        raise CliError(
            f"--minimum-n {value} is not a threshold, it is the §19 rule switched off — a recommendation"
            f" needs at least one measured piece behind it. Pass a whole number of 1 or more, or leave it"
            f" at the default of {reports.DEFAULT_MINIMUM_N}.",
            exit_code=EXIT_USAGE,
            kind="bad_flags",
        )
    return value


# ------------------------------------------------------------------------------------ the write guard


def _verified_backup(conn: sqlite3.Connection, settings: Settings, *, reason: str) -> dict[str, Any]:
    """Copy the database, prove the copy opens, and return its stamp.

    Three checks, in this order: the file exists and is not empty; a read-only connection to it answers
    ``PRAGMA quick_check`` with ``ok``; and it contains every table the live connection can see. The
    table *names* are compared rather than their row counts because an online backup is a snapshot taken
    a moment after the live read began — a panel job that inserted a row in between is not a corrupt
    copy, and a guard that refused on that difference would be a guard nobody keeps running.

    Raises :class:`CliError` (exit 1) on any failure. Callers must not catch it: the whole point is that
    no write goes ahead on an unverified backup.
    """
    try:
        path = backup_database(settings, reason=reason)
    except Exception as exc:  # noqa: BLE001 - refusing the write is the correct outcome
        raise CliError(
            f"backup failed, so nothing was written: {exc}", exit_code=EXIT_FAILED, kind="backup_failed"
        ) from exc
    facts: dict[str, Any] = {"path": str(path), "name": path.name, "reason": reason}
    try:
        facts["size"] = path.stat().st_size
    except OSError as exc:
        raise CliError(f"backup {path.name} cannot be stat'ed: {exc}", kind="backup_missing") from exc
    if facts["size"] <= 0:
        raise CliError(f"backup {path.name} is empty, so nothing was written", kind="backup_empty")
    live = {
        str(row[0])
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
    }
    try:
        probe = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=30.0)
    except sqlite3.Error as exc:
        raise CliError(
            f"backup {path.name} would not open read-only: {exc} — nothing was written",
            kind="backup_unreadable",
        ) from exc
    try:
        check = str(probe.execute("PRAGMA quick_check").fetchone()[0] or "")
        held = {
            str(row[0])
            for row in probe.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
    except sqlite3.Error as exc:
        probe.close()
        raise CliError(
            f"backup {path.name} could not be read: {exc} — nothing was written",
            kind="backup_unreadable",
        ) from exc
    probe.close()
    if check != "ok":
        raise CliError(
            f"backup {path.name} failed quick_check ({check!r}), so nothing was written",
            kind="backup_unverified",
        )
    missing = sorted(live - held)
    if missing:
        raise CliError(
            f"backup {path.name} holds none of {', '.join(missing)} that the live database has, so"
            " nothing was written",
            kind="backup_incomplete",
        )
    facts.update({"quick_check": check, "tables": len(held), "taken_at": utc_now()})
    return facts


def _log(settings: Settings, action: str, *, actor: str, status: str, detail: str, **extra: Any) -> None:
    """File one audit line, tolerating a log directory that will not take it.

    The ledger rows themselves are the durable record; a failure to append a line about them must not
    turn a write that succeeded into a command that reports failure.
    """
    try:
        append_action(settings, action, actor=actor, status=status, detail=detail[:400], **extra)
    except OSError:
        pass


# ----------------------------------------------------------------------------------------- the parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lexbrief-analytics",
        description=(
            "LexBrief analytics: what platforms said, how the sources are doing, what the learning"
            " agent proposes, and what you decided about it."
        ),
        epilog=(
            "Nothing writes without --apply, and every --apply takes a verified database backup first."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="machine-readable output on stdout")
    common.add_argument(
        "--apply",
        action="store_true",
        help="perform the write; without it every verb prints what it would have done",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    status = sub.add_parser("status", parents=[common], help="what is stored, whose numbers, what is open")
    status.add_argument("--profile", default=profiles.DEFAULT_PROFILE, metavar="NAME")

    health = sub.add_parser("health", parents=[common], help="is each crawler source answering?")
    health.add_argument("--source", action="append", default=[], metavar="NAME",
                        help="limit the table to one source (repeatable)")
    health.add_argument("--stale-days", type=int, default=sources.DEFAULT_STALE_DAYS, metavar="N")
    health.add_argument("--history", type=int, default=0, metavar="N",
                        help="also print N stored checks per source")
    health.add_argument("--at", default="", help=argparse.SUPPRESS)

    listing = sub.add_parser("list", parents=[common], help="stored observations and rollups")
    listing.add_argument("--platform", choices=store.PLATFORMS)
    listing.add_argument("--metric", choices=store.metric_names())
    listing.add_argument("--source", choices=store.SOURCES)
    listing.add_argument("--item", default="", metavar="ID")
    listing.add_argument("--brief", default="", metavar="ID")
    listing.add_argument("--term", default="", metavar="QUERY")
    listing.add_argument("--page", default="", metavar="URL")
    listing.add_argument("--from", dest="day_from", default="", metavar="YYYY-MM-DD")
    listing.add_argument("--to", dest="day_to", default="", metavar="YYYY-MM-DD")
    listing.add_argument("--totals-only", action="store_true",
                         help="drop every row that carries a search query")
    listing.add_argument("--limit", type=int, default=25, metavar="N", help="0 for every row")
    listing.add_argument("--rollups", type=int, default=0, metavar="N",
                         help="list N stored snapshots instead of observations")
    listing.add_argument("--scope", default="", metavar="NAME", help="with --rollups")
    listing.add_argument("--metrics", action="store_true",
                         help="print the metric allow-list instead of rows")

    show = sub.add_parser("show", parents=[common], help="everything stored about one piece or row")
    show.add_argument("identifier", help="item id (itm_…), brief id (brf_…), or observation id (obs_…)")
    show.add_argument("--platform", choices=store.PLATFORMS)
    show.add_argument("--source", choices=store.SOURCES)

    snapshot = sub.add_parser("snapshot", parents=[common], help="count this database's own rows")
    snapshot.add_argument("--day", default="", metavar="YYYY-MM-DD")
    snapshot.add_argument("--scope", default="site", metavar="NAME")
    snapshot.add_argument("--now", default="", help=argparse.SUPPRESS)

    importing = sub.add_parser("import", parents=[common],
                               help="read a Search Console export, or type a number yourself")
    importing.add_argument("paths", nargs="*", metavar="FILE",
                           help="CSV or JSON exported from the Search Console table")
    importing.add_argument("--paste", action="store_true",
                           help="read the table from stdin instead of a file")
    importing.add_argument("--manual", action="store_true",
                           help="store hand-typed numbers, always as source=manual")
    importing.add_argument("--day", default="", metavar="YYYY-MM-DD")
    importing.add_argument("--platform", choices=store.PLATFORMS, default="website")
    importing.add_argument("--metric", action="append", default=[], metavar="NAME=VALUE",
                           help="repeatable, e.g. --metric views=1240 --metric ctr=0.061")
    importing.add_argument("--item", default="", metavar="ID")
    importing.add_argument("--brief", default="", metavar="ID")
    importing.add_argument("--term", default="", metavar="QUERY")
    importing.add_argument("--page", default="", metavar="URL")
    importing.add_argument("--note", default="", metavar="TEXT", help="where you read the numbers from")
    importing.add_argument("--collected-at", default="", metavar="STAMP")
    importing.add_argument("--actor", default=None, metavar="NAME",
                           help="who typed them (recorded in the row, not a decision)")

    gsc = sub.add_parser("search-console", parents=[common],
                         help="connect it, or read a window from it")
    mode = gsc.add_mutually_exclusive_group()
    mode.add_argument("--authorize", action="store_true",
                      help="run the one-time browser consent and store the read-only token")
    mode.add_argument("--properties", action="store_true",
                      help="ask Google which property strings this authorisation can see")
    mode.add_argument("--collect", action="store_true",
                      help="read a window and store it as source=api")
    gsc.add_argument("--days", type=int, default=7, metavar="N")
    gsc.add_argument("--from", dest="day_from", default="", metavar="YYYY-MM-DD")
    gsc.add_argument("--to", dest="day_to", default="", metavar="YYYY-MM-DD")
    gsc.add_argument("--page-filter", default="", metavar="URL")
    gsc.add_argument("--row-limit", type=int, default=searchconsole.DEFAULT_ROW_LIMIT, metavar="N")
    gsc.add_argument("--no-totals", action="store_true", help="skip the per-page request")
    gsc.add_argument("--no-queries", action="store_true", help="skip the per-query request")
    gsc.add_argument("--actor", default=None, metavar="NAME", help="who asked for it")

    report = sub.add_parser("report", parents=[common], help="daily or weekly editorial report")
    report.add_argument("kind", choices=reports.KINDS, nargs="?", default="daily")
    report.add_argument("--day", default="", metavar="YYYY-MM-DD")
    report.add_argument("--from", dest="day_from", default="", metavar="YYYY-MM-DD")
    report.add_argument("--to", dest="day_to", default="", metavar="YYYY-MM-DD")
    report.add_argument("--minimum-n", type=int, default=reports.DEFAULT_MINIMUM_N, metavar="N",
                        help="§19: fewer pieces than this prove nothing (default 5)")
    report.add_argument("--section", action="append", default=[], choices=reports.SECTION_ORDER,
                        help="limit the report to named sections (repeatable)")
    report.add_argument("--out", default="", metavar="PATH", help="write the Markdown somewhere else")
    report.add_argument("--today", default="", help=argparse.SUPPRESS)
    report.add_argument("--actor", default=None, metavar="NAME", help="whose report this is filed under")
    report.add_argument("--markdown", action="store_true", help="print Markdown instead of the table")
    report.add_argument("--list", dest="listing", type=int, default=0, metavar="N",
                        help="list N previously filed reports instead of building one")

    propose = sub.add_parser("propose", parents=[common], help="let the learning agent draft profile diffs")
    propose.add_argument("--minimum-n", type=int, default=learning.DEFAULT_MINIMUM_N, metavar="N")
    propose.add_argument("--since", default="", metavar="YYYY-MM-DD")
    propose.add_argument("--until", default="", metavar="YYYY-MM-DD")
    propose.add_argument("--profile", default=profiles.DEFAULT_PROFILE, metavar="NAME")
    propose.add_argument("--batch-id", default="", metavar="ID")
    propose.add_argument("--actor", default=None, metavar="NAME",
                         help=f"who ran it (default {learning.DEFAULT_ACTOR})")

    diffs = sub.add_parser("diffs", parents=[common], help="the diffs waiting for a decision")
    diffs.add_argument("--batch", default="", metavar="ID")
    diffs.add_argument("--status", choices=learning.STATUSES)
    diffs.add_argument("--profile", default=profiles.DEFAULT_PROFILE, metavar="NAME")
    diffs.add_argument("--limit", type=int, default=20, metavar="N", help="0 for every row")

    for verb in ("approve", "reject", "reverse"):
        decide = sub.add_parser(
            verb,
            parents=[common],
            help=(
                "record the owner's answer to one or more diffs"
                if verb == "approve"
                else f"{verb} one or more proposed diffs" if verb == "reject"
                else "put a field back to the number the profile held before"
            ),
        )
        decide.add_argument("proposal_ids", nargs="*", metavar="prp_…", help="proposal id (repeatable)")
        decide.add_argument("--actor", default=None, metavar="NAME",
                            help="the person deciding; a machine name or a blank one is refused")
        decide.add_argument("--reason", default="", metavar="TEXT")
        decide.add_argument("--all", action="store_true",
                            help="every diff still waiting, one decision at a time")
        decide.add_argument("--profile", default=profiles.DEFAULT_PROFILE, metavar="NAME",
                            help="with --all")
        # ``--all`` is parsed for reverse too and refused in _cmd_decide rather than left to argparse's
        # "unrecognized arguments": reversing every approved diff at once is a profile reset, and the
        # owner deserves to be told that in a sentence that also says what to type instead.

    log = sub.add_parser("log", parents=[common], help="the audit trail: diffs, reports, rollups, actions")
    log.add_argument("--limit", type=int, default=20, metavar="N")
    log.add_argument("--section", action="append", default=[],
                     choices=("proposals", "reports", "rollups", "health", "actions"))
    log.add_argument("--profile", default=profiles.DEFAULT_PROFILE, metavar="NAME")
    return parser


# -------------------------------------------------------------------------------------------- verbs


def _cmd_status(conn: sqlite3.Connection, settings: Settings, args: argparse.Namespace) -> int:
    """One screen: what exists, whose numbers those are, and what is waiting for you."""
    _apply(args)
    counts = store.counts(conn)
    coverage = store.coverage(conn)
    gsc = searchconsole.summary(conn, settings=settings)
    health = sources.stored(conn)
    newest = sources.latest(conn)
    # ``latest`` normalises each stored row — the ``source_health.status`` column becomes the ``state``
    # key that :func:`lexbrief.analytics.sources.tally` counts — so tallying here is the same arithmetic
    # the health verb prints, and it also yields the attempt count and the worst failure streak.
    by_state = sources.tally(list(newest.values()))
    streaks = by_state.get("worst_streak") or []
    filed = reports.list_reports(conn, limit=3)
    filed_total = int(conn.execute("SELECT COUNT(*) FROM analytics_reports").fetchone()[0])
    learned = learning.summary(conn, name=args.profile)
    voice = profiles.summary(conn, name=args.profile)
    last = store.list_rollups(conn, limit=1)
    problems = learning.check_contract() + profiles.check_registry()
    data = {
        "database": str(settings.database_file),
        "observations": counts,
        "coverage": coverage,
        "search_console": gsc,
        "source_health": {"stored": health, "by_state": by_state},
        "last_snapshot": last[0] if last else None,
        "reports": {"filed": filed_total, "shown": len(filed), "latest": filed},
        "learning": learned,
        "profile": voice,
        "last_backup": last_backup(settings),
        "contract_problems": problems,
        "cost_inr": 0,
    }
    lines: list[str] = []
    lines.append(f"database {data['database']}")
    lines.append(
        f"observations: {counts['total']} row(s) over {counts['days']} day(s)"
        f" ({counts['first_day'] or '—'} to {counts['last_day'] or '—'})"
    )
    by_source = counts.get("by_source") or {}
    for name in store.SOURCES:
        lines.append(f"  {name:<10} {by_source.get(name, 0):>5}  — {store.SOURCE_MEANING[name]}")
    lines.append(f"  pieces named: {counts['items']}   addresses named: {counts['pages']}")
    lines.append("coverage by platform (rows, of them the platform's own answer):")
    for platform, facts in coverage.items():
        lines.append(
            f"  {platform:<10} {facts['rows']:>5} rows, {facts['reported']:>5} reported,"
            f" newest {facts['last_day'] or '—'} [{facts['state']}]"
        )
    lines.append(
        f"search console: {gsc['connection']}; {gsc['rows']} row(s),"
        f" {gsc['reported']} Google's own answer"
    )
    states = ", ".join(f"{state} {by_state[state]}" for state in sources.STATES)
    lines.append(
        f"source health: {health['rows']} stored check(s) over {health['sources']} source(s);"
        f" newest per source — {states}"
    )
    if health["rows"]:
        lines.append(f"  last check {health['last_check']} (first {health['first_check']})")
    else:
        lines.append("  never checked: run analytics.cmd health --apply to store the first check")
    for row in list(newest.values()):
        if str(row.get("status") or "") in ("failing", "stale"):
            lines.append(f"  {row.get('source')}: {row.get('status')} — {row.get('detail') or ''}"[:180])
    if streaks:
        # A source can be back to ``partial`` today and still carry a three-day run of empty fetches
        # behind it, which no single state column shows. tally already keeps the longest per source.
        named = ", ".join(f"{str(row[0])} {row[1]}" for row in streaks[:4])
        lines.append(f"  longest runs with nothing stored: {named}"[:220])
    if last:
        lines.append(f"last snapshot: {last[0].get('day')} scope {last[0].get('scope')}")
    else:
        lines.append("last snapshot: none — run analytics.cmd snapshot --apply")
    lines.append(
        f"reports filed: {filed_total} total, the newest {len(filed)} listed below"
        if filed
        else "reports filed: none — run analytics.cmd report daily --apply"
    )
    for entry in filed:
        lines.append(
            f"  {entry.get('kind'):<7} {entry.get('window_start')} to {entry.get('window_end')}"
            f"  n≥{entry.get('minimum_n')}  {str(entry.get('summary') or '')[:70]}"
        )
    lines.append(
        f"learning: {learned['pairs']} owner rewrite(s) measured across {learned['pieces']} piece(s);"
        f" {learned['waiting']} diff(s) waiting; profile is {learned['profile_source']}"
    )
    if learned["pairs"] < learned["minimum_n"]:
        lines.append(
            f"  §19: fewer than {learned['minimum_n']} rewrite(s) is not a sample, so nothing has been"
            " proposed from it. This is the normal state until briefs get edited in the panel."
        )
    lines.append(
        f"profile {voice['name']}: {voice['status']}, {voice['live_fields']} live field(s)"
        f" ({voice['source']})"
    )
    if voice["changed"]:
        lines.append(f"  differs from the prompt on {', '.join(voice['changed'])}")
    if problems:
        lines.append("  CONTRACT PROBLEM: " + "; ".join(problems))
    else:
        lines.append("  registry and ledger agree with the prompt and the rubric")
    backup = data["last_backup"]
    lines.append(
        f"backup: {backup['name']} ({backup['size']} bytes) at {backup['modified_at']}"
        if backup
        else "backup: none in data/backups yet — every --apply below takes one first"
    )
    _payload(args, data, lines)
    return EXIT_OK


def _cmd_health(conn: sqlite3.Connection, settings: Settings, args: argparse.Namespace) -> int:
    """Derive each source's health from what this machine already recorded, and store it on ``--apply``."""
    wanted = [str(name).strip().lower() for name in args.source if str(name).strip()]
    known = {str(name).lower() for name in sources.registry()}
    unknown = sorted(set(wanted) - known)
    if unknown:
        raise CliError(
            f"no crawler source named {', '.join(unknown)}; this build tracks"
            f" {', '.join(sorted(known))}",
            exit_code=EXIT_USAGE,
            kind="bad_source",
        )
    apply = _apply(args)
    backup: dict[str, Any] = {}
    if apply:
        backup = _verified_backup(conn, settings, reason="before-analytics-health")
        _note(args, f"backup: {backup['name']}")
        result = sources.observe(conn, settings, stale_days=args.stale_days, at=args.at)
        rows = result["rows"]
    else:
        rows = sources.derive(conn, settings, stale_days=args.stale_days, at=args.at)
        result = {"written": 0, "changed": [], "rows": rows, "summary": sources.tally(rows)}
    if wanted:
        rows = [row for row in rows if str(row["source"]).lower() in wanted]
    data: dict[str, Any] = {
        "rows": rows,
        "summary": sources.tally(rows),
        "applied": apply,
        "backup": backup or None,
        "stale_days": max(1, int(args.stale_days)),
        "history": sources.history(conn, limit=args.history) if args.history else [],
    }
    lines = sources.render_rows(rows)
    header = (
        f"source health ({len(rows)} source(s), stale after {data['stale_days']} day(s))"
        + (" — stored" if apply else " — read only")
    )
    out = [header] + lines
    summary = data["summary"]
    out.append(
        "  " + ", ".join(f"{state} {summary[state]}" for state in sources.STATES)
        + f"; {summary['recorded_attempts']} attempt(s) recorded in the reports read"
    )
    for name, text in summary.get("worst_streak") or []:
        out.append(f"  longest run with nothing stored: {name} {text}")
    if not apply:
        out.append("  dry run: nothing was written — add --apply to file this check in source_health")
    if args.history:
        out.append(f"  {len(data['history'])} stored check(s), newest first")
        out.extend(sources.render_rows(data["history"]))
    _payload(args, data, out)
    if apply:
        changed = ", ".join(result["changed"]) or "none"
        _log(settings, "analytics-health", actor="cli", status="ok",
             detail=f"{result['written']} check(s) stored, changed: {changed}")
    return EXIT_OK


def _cmd_list(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    """The rows themselves, with the same filters the store exposes."""
    _apply(args)
    if args.metrics:
        lines = store.render_metrics()
        _payload(args, {"metrics": store.METRICS, "source_meaning": store.SOURCE_MEANING}, lines)
        return EXIT_OK
    if args.rollups:
        rows = store.list_rollups(conn, scope=args.scope, limit=args.rollups)
        lines = [f"{len(rows)} stored rollup(s) in analytics_snapshots"]
        for row in rows:
            metrics = row.get("metrics") or {}
            items = list(metrics.items())
            shown = ", ".join(f"{key}={value}" for key, value in items[:6])
            if len(items) > 6:
                shown += f" … and {len(items) - 6} more"
            lines.append(
                f"  {str(row.get('day')):<11} {str(row.get('scope')):<14}"
                f" {str(row.get('source')):<9} {shown}"
            )
        if not rows:
            lines.append("  none yet — run analytics.cmd snapshot --apply to file the first one")
        _payload(args, {"rollups": rows}, lines)
        return EXIT_OK
    rows = store.list_rows(
        conn,
        platform=args.platform or "",
        metric=args.metric or "",
        item_id=args.item,
        brief_id=args.brief,
        term=args.term,
        page=args.page,
        source=args.source or "",
        day_from=args.day_from,
        day_to=args.day_to,
        totals_only=args.totals_only,
        limit=args.limit,
    )
    asked = " ".join(
        f"--{key.replace('_', '-')} {value}"
        for key, value in (
            ("platform", args.platform),
            ("metric", args.metric),
            ("source", args.source),
            ("item", args.item),
            ("brief", args.brief),
            ("term", args.term),
            ("page", args.page),
            ("from", args.day_from),
            ("to", args.day_to),
        )
        if value
    )
    header = f"{len(rows)} observation(s)" + (f" matching {asked}" if asked else "")
    if args.totals_only:
        header += ", totals only"
    if not args.limit:
        header += " (every row)"
    lines = [header] + store.render_rows(rows)
    if rows and len({str(row.get("source")) for row in rows}) > 1:
        lines.append(
            "  note: these rows come from more than one source, so any total across them mixes a"
            " platform's answer with a person's recollection."
        )
    _payload(args, {"count": len(rows), "rows": rows}, lines)
    return EXIT_OK


def _content_row(conn: sqlite3.Connection, identifier: str) -> dict[str, Any]:
    """The piece this identifier names, if this database knows one."""
    row = conn.execute(
        "SELECT item_id, kind, domain, title, slug, state, brief_id, event_id, current_version,"
        " created_at, updated_at FROM content_items WHERE item_id = ? OR brief_id = ? LIMIT 1",
        (identifier, identifier),
    ).fetchone()
    return dict(row) if row else {}


def _cmd_show(conn: sqlite3.Connection, settings: Settings, args: argparse.Namespace) -> int:
    """Everything said about one piece — or about one observation, addressed directly."""
    _apply(args)
    identifier = str(args.identifier or "").strip()
    if not identifier:
        raise CliError("show needs an item id, a brief id or an observation id", exit_code=EXIT_USAGE)
    # A proposal id is not a measurement, and ``show`` is the verb for measurements. Pointing at the verb
    # that does read the ledger is shorter than letting the owner conclude the diff was deleted.
    if identifier.startswith(("prp_", "bat_")):
        raise CliError(
            f"{identifier} is a {'diff' if identifier.startswith('prp_') else 'batch'}, not a measurement"
            " — analytics.cmd diffs shows it, and log --section proposals shows its answer",
            exit_code=EXIT_USAGE,
            kind="unknown_id",
        )
    direct = store.get(conn, identifier)
    piece = {} if direct else _content_row(conn, identifier)
    rows: list[dict[str, Any]] = []
    if direct:
        rows = [direct]
    elif piece:
        rows = store.for_item(conn, str(piece["item_id"]), platform=args.platform or "")
        extra = store.list_rows(
            conn, brief_id=str(piece.get("brief_id") or ""), platform=args.platform or "", limit=0
        )
        seen = {row["observation_id"] for row in rows}
        rows.extend(row for row in extra if row["observation_id"] not in seen)
    else:
        # Two questions, not one: an observation names a piece by ``item_id`` or by ``brief_id``, and
        # asking for both at once would AND them and find nothing.
        rows = store.list_rows(conn, item_id=identifier, limit=0)
        seen = {row["observation_id"] for row in rows}
        rows.extend(
            row
            for row in store.list_rows(conn, brief_id=identifier, limit=0)
            if row["observation_id"] not in seen
        )
    if args.source:
        rows = [row for row in rows if str(row.get("source")) == args.source]
    if not direct and not piece and not rows:
        print(
            f"lexbrief-analytics: nothing named {identifier} — not a content item, not a brief id and"
            " no observation carries it",
            file=sys.stderr,
        )
        return EXIT_FAILED
    rows.sort(key=lambda row: (str(row.get("day") or ""), str(row.get("platform") or ""),
                              str(row.get("metric") or "")))
    totals = [row for row in rows if not str(row.get("term") or "")]
    slices = [row for row in rows if str(row.get("term") or "")]
    sources_in = sorted({str(row.get("source") or "") for row in rows})
    data = {
        "identifier": identifier,
        "observation": direct or None,
        "item": piece or None,
        "count": len(rows),
        "totals": len(totals),
        "query_slices": len(slices),
        "sources": sources_in,
        "reported": sum(1 for row in rows if str(row.get("source")) == "api"),
        "rows": rows,
    }
    lines: list[str] = []
    if piece:
        lines.append(
            f"{piece['item_id']}  {piece['kind']}/{piece['state']}  {piece['title'] or '(untitled)'}"
        )
        lines.append(
            f"  brief {piece.get('brief_id') or '—'} · event {piece.get('event_id') or '—'}"
            f" · {piece.get('current_version')} version(s) · updated {piece.get('updated_at')}"
        )
    elif direct:
        lines.append(f"observation {identifier}")
    lines.append(
        f"  {len(rows)} measurement(s): {len(totals)} total(s), {len(slices)} per-query slice(s);"
        f" from {', '.join(sources_in) or 'nothing yet'}"
    )
    if rows:
        lines.extend(store.render_rows(rows))
        if not data["reported"]:
            lines.append(
                "  no row here is a platform's own answer, so this piece has no measured performance —"
                " only numbers a person supplied."
            )
    else:
        lines.append("  nothing stored about this piece yet.")
    _payload(args, data, lines)
    return EXIT_OK


def _snapshot_metrics(conn: sqlite3.Connection, day: str) -> tuple[dict[str, Any], list[str]]:
    """Count this database's own rows, and name every table it could not see."""
    metrics: dict[str, Any] = {}
    skipped: list[str] = []
    for name, table, total_sql, day_sql in SNAPSHOT_METRICS:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ? LIMIT 1", (table,)
        ).fetchone()
        if not exists:
            skipped.append(table)
            continue
        for key, sql in ((name, total_sql), (f"{name}_on_day", day_sql)):
            # A whole-table total such as ``SELECT COUNT(*) FROM articles`` takes no day, and sqlite3
            # refuses a surplus binding rather than ignoring it — so the parameter is supplied only to
            # the statements that actually ask for one.
            row = conn.execute(sql, (day,) if "?" in sql else ()).fetchone()
            value = float(row[0] if row else 0)
            metrics[key] = int(value) if abs(value - round(value)) < 1e-9 else round(value, 4)
    return metrics, sorted(set(skipped))


def _cmd_snapshot(conn: sqlite3.Connection, settings: Settings, args: argparse.Namespace) -> int:
    """The day's own counted totals — ``local-db``, never dressed up as a platform's answer."""
    day = args.day or utc_now()[:10]
    store.require_day(day)
    scope = str(args.scope or "site").strip() or "site"
    metrics, skipped = _snapshot_metrics(conn, day)
    previous = store.list_rollups(conn, scope=scope, limit=1)
    before = (previous[0].get("metrics") or {}) if previous else {}
    moved = [
        key for key in metrics
        if key in before and before.get(key) != metrics[key]
    ]
    apply = _apply(args)
    backup: dict[str, Any] = {}
    written: dict[str, Any] = {}
    if apply:
        backup = _verified_backup(conn, settings, reason="before-analytics-snapshot")
        _note(args, f"backup: {backup['name']}")
        outcome = store.record_rollup(
            conn, day=day, scope=scope, metrics=metrics, source="local-db",
            created_at=args.now or utc_now(),
        )
        written = {"created": bool(outcome.get("created")), "row": outcome.get("row") or {}}
    data = {
        "day": day,
        "scope": scope,
        "source": "local-db",
        "metrics": metrics,
        "skipped_tables": skipped,
        "previous": before or None,
        "moved": sorted(moved),
        "applied": apply,
        "backup": backup or None,
        **written,
        "cost_inr": 0,
    }
    lines = [
        f"snapshot {day} scope {scope} [source: local-db]"
        + (" — stored" if apply else " — read only")
    ]
    for name, table, _, _ in SNAPSHOT_METRICS:
        if name not in metrics:
            continue
        arrow = ""
        if name in before and before[name] != metrics[name]:
            arrow = f"  (was {before[name]})"
        lines.append(
            f"  {name:<26} {metrics[name]:>8}   on {day}: {metrics.get(f'{name}_on_day', 0):>6}{arrow}"
        )
    if skipped:
        lines.append("  not counted (no such table here): " + ", ".join(skipped))
    lines.append(
        "  these are this machine's own counts. None of them is a platform reporting anything, which is"
        " why the row is tagged local-db and never summed with an observation."
    )
    if not apply:
        lines.append("  dry run: nothing was written — add --apply to file it in analytics_snapshots")
    _payload(args, data, lines)
    if apply:
        _log(settings, "analytics-snapshot", actor="cli", status="ok",
             detail=f"{day} scope {scope}: {len(metrics)} metric(s) rolled up")
    return EXIT_OK


def _manual_records(conn: sqlite3.Connection, args: argparse.Namespace) -> dict[str, Any]:
    """Validate hand-typed numbers the way :func:`store.record` will, without writing them.

    The dry run and the write must not differ, or ``--apply`` would discover refusals the preview
    promised there were none. So the preview calls the same four public checks and the same identity
    function, then looks the id up: a row already there is an update, and a refusal is named with the
    metric it belongs to.
    """
    day = store.require_day(args.day or utc_now()[:10])
    platform = store.require_platform(args.platform or "website")
    if not args.metric:
        raise CliError(
            "--manual needs at least one --metric name=value; the names this build stores are "
            + ", ".join(store.metric_names()),
            exit_code=EXIT_USAGE,
            kind="bad_metric",
        )
    pairs: list[tuple[str, str]] = []
    for entry in args.metric:
        text = str(entry)
        if "=" not in text:
            raise CliError(
                f"--metric {entry!r} is not name=value", exit_code=EXIT_USAGE, kind="bad_metric"
            )
        name, _, value = text.partition("=")
        pairs.append((name.strip(), value.strip()))
    detail = {"typed_by": _owner_name(args)}
    if args.note:
        detail["note"] = str(args.note)[:500]
    ready: list[dict[str, Any]] = []
    refused: list[dict[str, Any]] = []
    creating = updating = 0
    for name, raw in pairs:
        try:
            metric = store.require_metric(name)
            value = store.check_value(metric, raw, platform=platform)
        except store.AnalyticsError as exc:
            refused.append({"metric": name, "kind": exc.kind, "detail": str(exc)})
            continue
        record = {
            "day": day,
            "platform": platform,
            "metric": metric,
            "value": value,
            "source": "manual",
            "item_id": args.item,
            "brief_id": args.brief,
            "term": args.term,
            "page": args.page,
            "collected_at": args.collected_at or utc_now(),
            "origin": f"typed at the console ({detail['typed_by']})",
            "detail": detail,
        }
        ready.append(record)
        identity = store.observation_identity(
            day=day, metric=metric, platform=platform, item_id=args.item, brief_id=args.brief,
            term=args.term, page=args.page, source="manual",
        )
        found = conn.execute(
            "SELECT 1 FROM analytics_observations WHERE observation_id = ?", (identity,)
        ).fetchone()
        updating += 1 if found else 0
        creating += 0 if found else 1
    return {
        "day": day,
        "platform": platform,
        "records": ready,
        "created": creating,
        "updated": updating,
        "refused": refused,
    }


def _cmd_import(conn: sqlite3.Connection, settings: Settings, args: argparse.Namespace) -> int:
    """Store numbers a person supplied, and print every row the file refused."""
    apply = _apply(args)
    backup: dict[str, Any] = {}
    outcomes: list[dict[str, Any]] = []
    if args.manual:
        preview = _manual_records(conn, args)
        # Every hand-typed row is a flag the owner typed, so one refused number means the command was
        # wrong even when its neighbours were fine. Storing the half that parsed would leave a day with
        # views and no watch time — a gap that reads like a measurement — so nothing is written and the
        # exit code says the command needs retyping.
        if preview["refused"]:
            why = "; ".join(
                f"{entry.get('metric')}: {entry.get('detail')}" for entry in preview["refused"]
            )
            kind = str(preview["refused"][0]["kind"]) or "bad_metric"
            raise CliError(
                f"refused {len(preview['refused'])} of {len(preview['refused']) + len(preview['records'])}"
                f" hand-typed number(s), so nothing was stored — {kind}: {why}",
                exit_code=EXIT_USAGE,
                kind=kind,
            )
        if apply:
            backup = _verified_backup(conn, settings, reason="before-analytics-import-manual")
            _note(args, f"backup: {backup['name']}")
            written = store.record_many(conn, preview["records"])
            preview["stored"] = written
            preview["created"] = written["created"]
            preview["updated"] = written["updated"]
            preview["refused"] = preview["refused"] + written["refused"]
        else:
            preview["stored"] = {"created": preview["created"], "updated": preview["updated"],
                                 "refused": preview["refused"]}
        preview["source"] = "manual"
        preview["dry_run"] = not apply
        outcomes.append(preview)
        lines = [
            f"{len(preview['records'])} hand-typed number(s) for {preview['day']} on"
            f" {preview['platform']} [source: manual]"
            + (" — stored" if apply else " — read only")
        ]
        lines.append(f"  stored {preview['created']} new, {preview['updated']} updated"
                     + (", nothing written (read-only run)" if not apply else ""))
        for entry in preview["refused"][:8]:
            lines.append(f"  refused {entry.get('metric', entry.get('row'))}: {entry.get('detail')}")
        if len(preview["refused"]) > 8:
            lines.append(f"  … and {len(preview['refused']) - 8} more")
        lines.append(
            "  a typed number is a person's recollection, not the platform's answer: it is tagged"
            " manual, and a report may not rank on it alone."
        )
        _payload(args, {"mode": "manual", "outcomes": outcomes, "backup": backup or None}, lines)
        if apply and preview["created"] + preview["updated"]:
            _log(settings, "analytics-import", actor=_owner_name(args), status="ok",
                 detail=f"manual {preview['day']} {preview['platform']}: {preview['created']} new,"
                        f" {preview['updated']} updated")
        return EXIT_OK

    if args.paste:
        text = sys.stdin.read()
        if not text.strip():
            raise CliError("nothing was piped in; paste the table or name a file", kind="empty_text")
        outcomes.append(
            searchconsole.import_text(
                conn, text, day=args.day, dry_run=not apply, collected_at=args.collected_at
            )
        )
    else:
        if not args.paths:
            raise CliError(
                "import needs a file, --paste or --manual. Example: analytics.cmd import "
                "export.csv --day 2026-12-01 --apply",
                exit_code=EXIT_USAGE,
                kind="bad_flags",
            )
        if apply:
            backup = _verified_backup(conn, settings, reason="before-analytics-import")
            _note(args, f"backup: {backup['name']}")
        for raw in args.paths:
            path = Path(str(raw)).expanduser()
            if not path.is_file():
                raise CliError(f"no such file: {path}", kind="missing_file")
            outcomes.append(
                searchconsole.import_file(
                    conn, path, day=args.day, dry_run=not apply, collected_at=args.collected_at
                )
            )
    lines: list[str] = []
    for outcome in outcomes:
        lines.extend(searchconsole.render_export(outcome))
    if not apply:
        lines.append("  dry run: add --apply to store what it mapped")
    _payload(args, {"mode": "search-console", "outcomes": outcomes, "backup": backup or None}, lines)
    stored = sum(int((o.get("stored") or {}).get("created", 0)) for o in outcomes)
    updated = sum(int((o.get("stored") or {}).get("updated", 0)) for o in outcomes)
    if apply and not (stored or updated):
        # The file is the problem, not the command: a Search Console export whose columns this build
        # does not know is still a well-typed command line, so this is exit 1 and not exit 2.
        print(
            "lexbrief-analytics: --apply stored nothing; the refusals are listed above. Fix the file or"
            " type the figures with import --manual.",
            file=sys.stderr,
        )
        return EXIT_FAILED
    if apply and (stored or updated):
        _log(settings, "analytics-import", actor=_owner_name(args), status="ok",
             detail=f"{len(outcomes)} file(s): {stored} new, {updated} updated")
    return EXIT_OK


def _cmd_search_console(conn: sqlite3.Connection, settings: Settings, args: argparse.Namespace) -> int:
    """Readiness first; an outbound request only with ``--apply``."""
    apply = _apply(args)
    status = searchconsole.readiness(settings=settings)
    data: dict[str, Any] = {"connection": status, "summary": None, "action": "", "backup": None}
    lines = list(searchconsole.render_readiness(status))

    if args.authorize:
        data["action"] = "authorize"
        if not apply:
            lines.append(
                "  dry run: --apply opens the consent page in your browser, listens once on localhost"
                " for Google's redirect, and writes data/search_console_oauth.json. The scope is"
                " read-only: it can read your numbers, it cannot publish or delete anything."
            )
            _payload(args, data, lines)
            return EXIT_OK
        result = searchconsole.authorize(conn=conn, settings=settings)
        data["authorize"] = result
        lines.append(f"  authorisation stored at {result['stored_at']} (scopes: {result['scopes']})")
        lines.append("  no token value is printed, returned or written to any report.")
        _log(settings, "analytics-authorize", actor=_owner_name(args), status="ok",
             detail=f"stored {result['stored_at']}")
        _payload(args, data, lines)
        return EXIT_OK

    if args.properties:
        data["action"] = "properties"
        if not apply:
            lines.append(
                "  dry run: --apply sends one GET to the Search Console sites endpoint. It costs ₹0 and"
                " spends part of a documented quota, so nothing is sent without being asked for."
            )
            _payload(args, data, lines)
            return EXIT_OK
        answer = searchconsole.properties(settings, conn=conn)
        data["properties"] = answer
        sites = list(answer.get("sites") or [])
        lines.append(f"  Google says this authorisation can see {len(sites)} propert(ies):")
        for site in sites:
            mark = "← configured" if site.get("site_url") == answer.get("configured") else ""
            lines.append(
                f"    {site.get('site_url')}  [{site.get('permission_level')}] {mark}".rstrip()
            )
        if not answer.get("configured"):
            env = searchconsole.GSC_SITE_ENV
            lines.append(f"  set {env} to one of the above, spelled exactly as Google spells it.")
        _payload(args, data, lines)
        return EXIT_OK

    if args.collect:
        data["action"] = "collect"
        window = (args.day_from, args.day_to) if args.day_from and args.day_to else (
            searchconsole.default_window(days=args.days)
        )
        asks = []
        if not args.no_totals:
            asks.append("date,page")
        if not args.no_queries:
            asks.append("date,page,query")
        if not apply:
            lines.append(
                f"  dry run: --apply would ask for {window[0]}..{window[1]} in"
                f" {len(asks)} request(s) ({', '.join(asks)}), up to {args.row_limit} rows each, and"
                " store the answers as source=api after a verified backup. Nothing was sent."
            )
            if not status["ready"]:
                lines.append("  it would refuse first: the three rows above are not all present.")
            _payload(args, data, lines)
            return EXIT_OK
        if not status["ready"]:
            raise CliError(
                "Search Console is not_connected on this machine: " + ", ".join(status["missing"])
                + ". Steps: " + " ".join(status["setup_steps"])
                + " — or export the numbers yourself and run import <file>.",
                kind="not_connected",
            )
        backup = _verified_backup(conn, settings, reason="before-analytics-search-console")
        data["backup"] = backup
        _note(args, f"backup: {backup['name']}")
        outcome = searchconsole.collect(
            conn,
            settings,
            day_from=args.day_from,
            day_to=args.day_to,
            days=args.days,
            page_filter=args.page_filter,
            row_limit=args.row_limit,
            totals=not args.no_totals,
            queries=not args.no_queries,
        )
        data["collect"] = outcome
        lines.extend(searchconsole.render_export(outcome))
        _log(settings, "analytics-collect", actor=_owner_name(args), status="ok",
             detail=f"{outcome['window'][0]}..{outcome['window'][1]}:"
                    f" {outcome['n']} metric(s) stored as api")
        _payload(args, data, lines)
        return EXIT_OK

    data["summary"] = searchconsole.summary(conn, settings=settings)
    lines.append("")
    lines.extend(searchconsole.render_summary(data["summary"]))
    lines.append(
        "\nNext: --collect --apply to read a window from the API, or --authorize --apply once, or"
        " export the table in Search Console and run analytics.cmd import <file> --apply."
    )
    _payload(args, data, lines)
    return EXIT_OK


def _cmd_report(conn: sqlite3.Connection, settings: Settings, args: argparse.Namespace) -> int:
    """Build the report, print it, and only file it with ``--apply``."""
    if args.listing:
        if getattr(args, "apply", False):
            raise CliError(
                "report --list only reads the filed reports, so --apply is refused",
                exit_code=EXIT_USAGE,
                kind="bad_flags",
            )
        rows = reports.list_reports(conn, limit=args.listing)
        total = int(conn.execute("SELECT COUNT(*) FROM analytics_reports").fetchone()[0])
        # The count is the database's, not the page's: "2 filed report(s)" printed by ``--list 2`` would
        # otherwise read as "there are only two", which is the kind of number an owner acts on.
        lines = [
            f"{total} filed report(s)" + (f", the newest {len(rows)} listed" if total > len(rows) else "")
        ]
        for row in rows:
            lines.append(
                f"  {str(row.get('created_at'))[:16]}  {str(row.get('kind')):<7}"
                f"  {row.get('window_start')} to {row.get('window_end')}"
                f"  n≥{row.get('minimum_n')}  {row.get('report_id')}"
            )
            if row.get("path"):
                lines.append(f"      {row['path']}")
        _payload(args, {"reports": rows}, lines)
        return EXIT_OK
    apply = _apply(args)
    backup: dict[str, Any] = {}
    if apply:
        # Filing a report is a write like any other here: the row lands in ``analytics_reports`` and the
        # Markdown lands on disk, so the copy is proved first even though the report is only additive.
        backup = _verified_backup(conn, settings, reason="before-analytics-report")
        _note(args, f"backup: {backup['name']}")
    outcome = reports.generate(
        conn,
        settings,
        kind=args.kind,
        day=args.day,
        day_from=args.day_from,
        day_to=args.day_to,
        minimum_n=_minimum_n(args),
        today=args.today,
        sections=args.section,
        actor=_owner_name(args) if apply else "",
        path=args.out,
        dry_run=not apply,
    )
    report = outcome["report"]
    data = {
        "kind": report.get("kind"),
        "window": report.get("window"),
        "sample": report.get("sample"),
        "headline": report.get("headline"),
        "sections": {
            name: {
                "considered": (section or {}).get("considered"),
                "shown": len((section or {}).get("entries") or []),
                "withheld": len((section or {}).get("withheld") or []),
                "basis": (section or {}).get("basis"),
            }
            for name, section in (report.get("sections") or {}).items()
        },
        "recommendations": report.get("recommendations") or [],
        "withheld": report.get("withheld") or [],
        "notes": report.get("notes") or [],
        "next_steps": report.get("next_steps") or [],
        "path": outcome["path"],
        "written": bool(outcome["written"]),
        "record": outcome.get("record"),
        "minimum_n": report.get("minimum_n"),
        "cost_inr": report.get("cost_inr"),
        "backup": backup or None,
    }
    if args.markdown:
        _payload(args, {**data, "markdown": outcome.get("markdown") or reports.markdown(report)},
                 [outcome.get("markdown") or reports.markdown(report)])
        return EXIT_OK
    lines = reports.render(report)
    lines.append("")
    lines.append(
        f"  {'filed at' if outcome['written'] else 'would write to'} {outcome['path']}"
        + (f"  [{outcome['record']['report_id']}]" if outcome.get("record") else "")
    )
    if not apply:
        lines.append("  dry run: nothing was written and no row was filed — add --apply to keep it")
    _payload(args, data, lines)
    if apply:
        label = str((report.get("window") or {}).get("label") or "")
        _log(settings, "analytics-report", actor=_owner_name(args), status="ok",
             detail=f"{report.get('kind')} {label}: {report.get('headline')}"[:400],
             report_id=outcome["record"]["report_id"] if outcome.get("record") else "")
    return EXIT_OK


def _cmd_propose(conn: sqlite3.Connection, settings: Settings, args: argparse.Namespace) -> int:
    """Draft the profile diffs. Writing them to the ledger still needs ``--apply``."""
    apply = _apply(args)
    actor = str(args.actor or "").strip() or learning.DEFAULT_ACTOR
    backup: dict[str, Any] = {}
    if apply:
        backup = _verified_backup(conn, settings, reason="before-analytics-propose")
        _note(args, f"backup: {backup['name']}")
    result = learning.propose(
        conn,
        actor=actor,
        name=args.profile,
        minimum_n=_minimum_n(args),
        since=args.since,
        until=args.until,
        batch_id=args.batch_id,
        apply=apply,
    )
    lines = learning.render(result)
    if not apply:
        lines.append(
            "  dry run: these diffs are not in the ledger yet — add --apply to file them for a decision."
        )
    _payload(args, {**result, "backup": backup or None}, lines)
    if apply and result["written"]:
        _log(settings, "analytics-propose", actor=actor, status="ok",
             detail=f"batch {result['batch']}: {result['written']} diff(s) proposed,"
                    f" {len(result['held'])} held; the profile itself is untouched",
             batch_id=result["batch"])
    return EXIT_OK


def _open_ids(conn: sqlite3.Connection, name: str) -> list[str]:
    rows = learning.diffs(conn, status="proposed", name=name, limit=learning.ALL_ROWS)
    return [str(row["proposal_id"]) for row in rows if row.get("proposal_id")]


def _cmd_diffs(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    """Show the queue an owner has to answer, with the arithmetic and the sentences behind each one."""
    _apply(args)
    rows = learning.diffs(
        conn, batch_id=args.batch, status=args.status or "", name=args.profile, limit=args.limit
    )
    waiting = [row for row in rows if str(row.get("status")) == "proposed"]
    batch = learning.batch(conn, args.batch) if args.batch else (
        learning.batch(conn, learning.latest_batch(conn, name=args.profile))
        if learning.latest_batch(conn, name=args.profile)
        else {}
    )
    data = {
        "count": len(rows),
        "waiting": len(waiting),
        "batch": (batch or {}).get("batch", ""),
        "window": (batch or {}).get("window", {}),
        "minimum_n": (batch or {}).get("minimum_n", learning.DEFAULT_MINIMUM_N),
        "sample": (batch or {}).get("sample", {}),
        "rows": rows,
    }
    if not rows:
        # Name the filter that produced the empty answer. "no stored diffs — run propose" is a false
        # instruction when the ledger is full and only this status is empty: the owner would re-run a
        # proposal pass that has nothing to do with the question they asked.
        empty_ledger = not learning.diffs(conn, name=args.profile, limit=learning.ALL_ROWS)
        filters = [f"{word} {value}" for word, value in (("status", args.status), ("batch", args.batch))
                   if str(value or "")]
        if filters:
            advice = f"nothing matches {' and '.join(filters)}; run diffs unfiltered to see the ledger"
        elif empty_ledger:
            advice = "the ledger is empty; run analytics.cmd propose to ask the learning agent"
        else:
            advice = "every diff in this profile already has an answer next to it"
        _payload(args, data, [f"no diff(s) for profile {args.profile} — {advice}"])
        return EXIT_OK
    since = str(data["window"].get("since") or "") or "earliest"
    until = str(data["window"].get("until") or "") or "latest"
    lines = [
        f"{len(rows)} diff(s), {len(waiting)} waiting for you"
        f" (batch {data['batch'] or '—'}, window {since} to {until},"
        f" §19 minimum n={data['minimum_n']})"
    ]
    for row in rows:
        lines.extend(learning.diff_lines(row))
    for note in (data["sample"] or {}).get("notes") or []:
        lines.append(f"  {note}")
    if waiting:
        lines.append(
            f"  decide per diff: analytics.cmd approve <id> · reject <id> · reverse <id> --apply"
            " (your name is recorded; a machine name is refused)"
        )
    else:
        lines.append("  nothing is waiting: every diff in this batch has an answer next to it.")
    _payload(args, data, lines)
    return EXIT_OK


def _cmd_decide(conn: sqlite3.Connection, settings: Settings, args: argparse.Namespace) -> int:
    """Record the owner's answer to one or more diffs, and nothing else."""
    verdict = str(args.command)
    apply = _apply(args)
    ids = [str(entry).strip() for entry in args.proposal_ids if str(entry).strip()]
    if args.all and verdict == "reverse":
        raise CliError(
            "reverse --all would put every field back at once, which is a profile reset rather"
            " than a decision. Run analytics.cmd diffs, read the current number next to the"
            " remembered one, and reverse the ids you actually mean: analytics.cmd reverse"
            " prp_… --actor <your name> --apply",
            exit_code=EXIT_USAGE,
            kind="bad_flags",
        )
    if args.all and ids:
        raise CliError(
            "--all decides every waiting diff; do not name ids in the same command",
            exit_code=EXIT_USAGE,
            kind="bad_flags",
        )
    # The name is tested before the queue is read. A scheduled task pointed at an empty ledger would
    # otherwise see "nothing is waiting" and call that a clean run, when the fact about the command is
    # that no person signed it — and that stays true whether or not anything is waiting today.
    actor = _owner_name(args)
    try:
        learning.require_human(actor, action=verdict)
    except learning.LearningError as exc:
        raise CliError(
            f"{exc} — pass --actor with your name, since {verdict} is a decision only a person may make",
            exit_code=EXIT_USAGE,
            kind=exc.kind,
        ) from exc
    if args.all:
        ids = _open_ids(conn, args.profile)
        if not ids:
            print(f"nothing is waiting for a decision in profile {args.profile}", file=sys.stderr)
            return EXIT_FAILED
    if not ids:
        raise CliError(
            f"{verdict} needs a proposal id, or --all. Run analytics.cmd diffs to see the queue.",
            exit_code=EXIT_USAGE,
            kind="bad_flags",
        )
    rows = {
        str(row["proposal_id"]): row
        for row in learning.diffs(conn, name=args.profile, limit=learning.ALL_ROWS)
    }
    unknown = [entry for entry in ids if entry not in rows]
    if unknown:
        raise CliError(
            f"no proposal named {', '.join(unknown)} in this profile's ledger — analytics.cmd diffs"
            " lists the ids that are",
            exit_code=EXIT_USAGE,
            kind="unknown_id",
        )
    if not apply:
        lines = [f"dry run: {verdict} would record {len(ids)} decision(s) under the name {actor!r}."]
        for entry in ids:
            lines.extend(learning.diff_lines(rows[entry]))
        lines.append("  nothing was written — add --apply, which takes a verified database backup first.")
        _payload(args, {"verdict": verdict, "actor": actor, "proposal_ids": ids, "applied": False}, lines)
        return EXIT_OK
    backup = _verified_backup(conn, settings, reason=f"before-analytics-{verdict}")
    _note(args, f"backup: {backup['name']}")
    outcome = learning.decide_many(conn, ids, verdict, actor=actor, reason=args.reason)
    data = {**outcome, "applied": True, "backup": backup, "verdict": verdict, "actor": actor}
    lines = [
        f"{outcome['decided']} diff(s) {verdict} by {actor}"
        + (f" — stopped at the first refusal: {outcome['failed'][0]['error']}"
           if outcome["stopped_early"] else "")
    ]
    if args.reason:
        lines.append(f"  reason recorded: {args.reason}")
    for entry in outcome["results"]:
        lines.append(
            f"  {entry['proposal_id']}  {entry['field']}: {_span(entry.get('from'))}"
            f" → {_span(entry.get('to'))}  [{entry['status']}] at {entry['decided_at']}"
        )
        if entry.get("feedback_marked"):
            lines.append(f"      {entry['feedback_marked']} memory row(s) marked as acted on")
    for failure in outcome["failed"]:
        lines.append(f"  refused {failure['proposal_id']} [{failure['kind']}]: {failure['error']}")
    _payload(args, data, lines)
    batch_id = ""
    if outcome["results"]:
        batch_id = str((outcome["results"][0].get("row") or {}).get("batch") or "")
    _log(settings, f"analytics-{verdict}", actor=actor,
         status="partial" if outcome["stopped_early"] else "ok",
         detail=f"{outcome['decided']} of {len(ids)}: {args.reason or '(no reason given)'}"[:400],
         proposal_ids=ids, batch_id=batch_id)
    return EXIT_FAILED if outcome["stopped_early"] else EXIT_OK


def _cmd_log(conn: sqlite3.Connection, settings: Settings, args: argparse.Namespace) -> int:
    """The trail: every diff and its answer, every report filed, every rollup, every check."""
    _apply(args)
    wanted = set(args.section) or {"proposals", "reports", "rollups", "health", "actions"}
    limit = max(1, int(args.limit))
    data: dict[str, Any] = {"limit": limit, "sections": sorted(wanted)}
    lines: list[str] = []
    if "proposals" in wanted:
        # Read through the learner rather than :func:`lexbrief.content.profiles.history`, because
        # ``diffs`` decodes the JSON halves and pairs ``from``/``to`` back into numbers — and the
        # ``actor`` column only carries a name once a person has decided something about the row.
        rows = learning.diffs(conn, name=args.profile, limit=limit)
        data["proposals"] = rows
        lines.append(f"profile ledger — {len(rows)} diff(s) ever made for {args.profile}")
        for row in rows:
            decided = str(row.get("actor") or "") if str(row.get("status")) != "proposed" else ""
            why = str(((row.get("detail") or {}).get("decision") or {}).get("reason") or "")
            lines.append(
                f"  {str(row.get('created_at'))[:16]}  {str(row.get('field')):<24}"
                f" {_span(row.get('from')):>7} → {_span(row.get('to')):<7} {str(row.get('status')):<9}"
                f" {decided:<12} {why[:60]}"
            )
    if "reports" in wanted:
        rows = reports.list_reports(conn, limit=limit)
        data["reports"] = rows
        lines.append(f"filed reports — {len(rows)}")
        for row in rows:
            lines.append(
                f"  {str(row.get('created_at'))[:16]}  {str(row.get('kind')):<7}"
                f" {row.get('window_start')} to {row.get('window_end')}"
                f"  n≥{row.get('minimum_n')}  {str(row.get('summary') or '')[:60]}"
            )
    if "rollups" in wanted:
        rows = store.list_rollups(conn, limit=limit)
        data["rollups"] = rows
        lines.append(f"stored rollups — {len(rows)}")
        for row in rows:
            keys = list((row.get("metrics") or {}).items())[:4]
            lines.append(
                f"  {str(row.get('day')):<11} {str(row.get('scope')):<12} {row.get('source'):<9}"
                + ", ".join(f"{key}={value}" for key, value in keys)
            )
    if "health" in wanted:
        rows = sources.history(conn, limit=limit)
        data["health"] = rows
        lines.append(f"source health checks — {len(rows)} stored")
        for row in rows:
            lines.append(
                f"  {str(row.get('checked_at'))[:16]}  {str(row.get('source')):<14}"
                f" {str(row.get('status')):<11} {str(row.get('detail') or '')[:70]}"
            )
    if "actions" in wanted:
        records = read_actions(settings, limit=max(limit * 4, 40))
        kept = [
            row for row in records
            if str(row.get("action") or "").startswith(("analytics", "profile", "publish-"))
        ][:limit]
        data["actions"] = kept
        lines.append(f"action log — {len(kept)} analytics line(s) of the {len(records)} newest read")
        for row in kept:
            detail = str(row.get("detail") or "")[:70]
            lines.append(
                f"  {str(row.get('ts'))[:16]}  {str(row.get('actor')):<12}"
                f" {str(row.get('action')):<20} {str(row.get('status')):<8} {detail}"
            )
    if not lines:
        lines.append("nothing logged yet: the analytics tables are empty on this machine.")
    _payload(args, data, lines)
    return EXIT_OK


# ------------------------------------------------------------------------------------------- dispatch


def main(argv: Sequence[str] | None = None) -> int:
    """Run one verb and return its exit code; no exception of ours escapes this function.

    ``--help`` and a badly typed flag belong to argparse, which prints its own reason and raises
    ``SystemExit``. The number it raises is already the one this module promises — ``2`` for a command
    line that cannot be carried out as typed, ``0`` for help — so the exception is turned back into that
    number here rather than allowed to end the process. A scheduled caller of ``main`` gets a code to
    branch on, and a test gets to read both streams.
    """
    _configure_console()
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as refused:
        return int(refused.code or EXIT_OK)
    settings = Settings.from_env()
    try:
        connection = connect(settings.database_file)
    except Exception as exc:  # noqa: BLE001 - the database is not usable, which is a hard stop
        print(f"lexbrief-analytics: cannot open {settings.database_file}: {exc}", file=sys.stderr)
        return EXIT_USAGE
    try:
        if args.command == "status":
            return _cmd_status(connection, settings, args)
        if args.command == "health":
            return _cmd_health(connection, settings, args)
        if args.command == "list":
            return _cmd_list(connection, args)
        if args.command == "show":
            return _cmd_show(connection, settings, args)
        if args.command == "snapshot":
            return _cmd_snapshot(connection, settings, args)
        if args.command == "import":
            return _cmd_import(connection, settings, args)
        if args.command == "search-console":
            return _cmd_search_console(connection, settings, args)
        if args.command == "report":
            return _cmd_report(connection, settings, args)
        if args.command == "propose":
            return _cmd_propose(connection, settings, args)
        if args.command == "diffs":
            return _cmd_diffs(connection, args)
        if args.command in ("approve", "reject", "reverse"):
            return _cmd_decide(connection, settings, args)
        if args.command == "log":
            return _cmd_log(connection, settings, args)
        raise CliError(f"unknown verb {args.command!r}", exit_code=EXIT_USAGE, kind="bad_flags")
    except CliError as exc:
        print(f"lexbrief-analytics: {exc}", file=sys.stderr)
        return exc.exit_code
    except (store.AnalyticsError, profiles.ProfileError, feedback.FeedbackError) as exc:
        kind = str(getattr(exc, "kind", "") or "")
        code = EXIT_USAGE if kind in USAGE_KINDS else EXIT_FAILED
        print(f"lexbrief-analytics: {exc}", file=sys.stderr)
        return code
    finally:
        connection.close()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
