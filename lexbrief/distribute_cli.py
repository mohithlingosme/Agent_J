"""Command line for the distribution layer: the controls, the packages, and the ship.

    scripts\\distribute.cmd status
    scripts\\distribute.cmd plan --brief brf_...
    scripts\\distribute.cmd package --brief brf_...
    scripts\\distribute.cmd push website --brief brf_...
    scripts\\distribute.cmd ship --brief brf_...
    scripts\\distribute.cmd mark-posted --platform linkedin --brief brf_... --url "https://..."
    scripts\\distribute.cmd pause --reason "holiday"
    scripts\\distribute.cmd resume --platform instagram --reason "back to normal"
    scripts\\distribute.cmd auto --platform website --on --i-understand --reason "trust the checks"
    scripts\\distribute.cmd log --limit 20
    scripts\\distribute.cmd youtube-authorize

Every message this build prints names a command from this list, which is the reason the verbs below
are not free to change: :mod:`lexbrief.distribute.instagram` tells an owner to run ``push website``,
:mod:`lexbrief.distribute.controls` tells them to run ``resume``, and a hint that leads to a verb that
does not exist is worse than no hint.

What the commands are. ``status``, ``plan`` and ``log`` read and report; ``plan`` is exactly the
preview :func:`lexbrief.distribute.ship.ship` will act on, so an owner can see the whole ladder before
pressing anything. ``package`` writes files and touches no socket. ``push`` and ``ship`` are the only
verbs that reach a platform, and they are the owner's press: the master pause and each channel's
opt-in still apply, but a person typing ``push instagram`` needs no second confirmation, because the
typing is the confirmation. ``pause``/``resume``/``auto`` change the controls, ``mark-posted`` records
the owner's own word about a manual channel, ``youtube-authorize`` runs the one browser consent.

What this script never does: call the language model, install anything, or read a secret to print it.
Credentials are reported as present or absent by :mod:`lexbrief.distribute.credentials`, which is the
only module allowed to say whether a file exists; the values stay where they are, in ``data/``, which
is gitignored. Every outbound byte goes through the policy-guarded transport the adapter opens, so the
host allow-list in :mod:`lexbrief.policy` is enforced rather than assumed.

Exit codes: ``0`` the command did what it was told; ``1`` it ran and the answer was no — a pause held
it, a credential is missing, a package is unfinished; ``2`` it could not be carried out as typed —
unknown platform, an automatic opt-in without ``--i-understand``, a brief that is not in the database.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from typing import Any, Callable, Sequence

from lexbrief import __version__
from lexbrief.config import Settings
from lexbrief.distribute import (
    carousel,
    controls,
    credentials,
    http,
    packages,
    ship,
    store,
    youtube,
)
from lexbrief.distribute.store import DistributionError
from lexbrief.storage.repo import connect

EXIT_OK = 0
EXIT_NO = 1
EXIT_USAGE = 2

#: The kinds that mean "the command as typed cannot be carried out" rather than "the channel said no".
#: An owner who forgot ``--i-understand`` has a usage problem and wants exit 2; an owner whose Instagram
#: token expired has a real refusal and wants exit 1, because a scheduled caller must be able to tell
#: the two apart without reading the sentence.
USAGE_KINDS = frozenset(
    {
        "missing_brief",
        "missing_actor",
        "missing_pack",
        "unknown_platform",
        "unknown_state",
        "unknown_requirement",
        "needs_confirmation",
        "needs_reason",
        "not_approved",
        "no_builder",
        "distribution_failed",
    }
)


# ---------------------------------------------------------------------------- the printing helpers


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


def _emit(args: argparse.Namespace, report: Any, lines: Sequence[str], *, code: int = EXIT_OK) -> int:
    """Print the payload, as markdown by default and as the raw mapping under ``--json``.

    The two forms are the same facts from the same call: the report is never rebuilt for one of the
    outputs, so what a script reads and what a person reads cannot quietly disagree.
    """
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
    else:
        print("\n".join(str(line) for line in lines).rstrip())
    return code


def _as_lines(payload: Any, renderer: Callable[[Any], Sequence[str]]) -> list[str]:
    """Render, but never let a formatter be the reason a report is lost."""
    try:
        return list(renderer(payload))
    except Exception as exc:  # noqa: BLE001 - the facts matter more than the table
        return [f"(the report could not be laid out: {exc})", json.dumps(
            payload, indent=2, ensure_ascii=False, default=str
        )[:2000]]


# ---------------------------------------------------------------------------- the read-only verbs


def _cmd_status(args: argparse.Namespace, settings: Settings, conn) -> int:  # noqa: ANN001
    payload = ship.overview(conn, settings, brief_id=str(args.brief or "").strip())
    return _emit(args, payload, _as_lines(payload, ship.render_markdown))


def _cmd_plan(args: argparse.Namespace, settings: Settings, conn) -> int:  # noqa: ANN001
    payload = ship.channels(
        conn, settings, brief_id=args.brief, automatic=args.automatic, force=args.force
    )
    # A plan that says "nothing would leave this machine" is a real answer, not a failure, so the exit
    # code stays 0; the verb that fails is ``ship``, and it reports its own no.
    return _emit(args, payload, _as_lines(payload, ship.render_markdown))


def _cmd_log(args: argparse.Namespace, settings: Settings, conn) -> int:  # noqa: ANN001
    brief = str(args.brief or "").strip()
    if brief:
        rows = store.for_brief(conn, brief)
        history = store.history(conn, brief)
        payload = {"brief_id": brief, "rows": rows, "history": history, "cost_inr": 0.0}
        lines = [f"ledger for {brief}"]
        lines.extend(store.render_rows(rows))
        for entry in history:
            detail = dict(entry.get("detail") or {})
            why = str(detail.get("why") or detail.get("error") or entry.get("error") or "")
            lines.append(
                f"  {entry.get('platform')}: {entry.get('state')}"
                f" after {int(entry.get('attempts') or 0)} attempt(s)"
                + (f" — {' '.join(why.split())[:160]}" if why else "")
            )
        if not rows:
            lines.append("nothing has been recorded for this brief on any channel")
        lines.append("cost: 0.00 INR")
        return _emit(args, payload, lines)
    rows = store.list_rows(
        conn,
        platform=str(args.platform or ""),
        state=str(args.state or ""),
        out_only=args.out_only,
        limit=args.limit,
    )
    counts = store.counts(conn)
    payload = {
        "rows": rows,
        "counts": counts,
        "monthly_outbound": {name: store.monthly_outbound(conn, name) for name in store.PLATFORMS},
        "filters": {
            "platform": args.platform,
            "state": args.state,
            "out_only": bool(args.out_only),
            "limit": args.limit,
        },
        "cost_inr": 0.0,
    }
    # ``counts`` puts the state tally under ``by_state`` and reserves the bare state names for its own
    # aggregates — ``held`` there is held + deferred + cancelled, so reading it as a state prints a
    # number that no single ledger row has.
    by_state = dict(counts.get("by_state") or {})
    lines = [f"ledger — {len(rows)} row(s) shown, {int(counts.get('total') or 0)} in all"]
    lines.extend(store.render_rows(rows))
    lines.append("")
    lines.append(
        "by state: "
        + ", ".join(f"{name} {by_state[name]}" for name in store.STATES if by_state.get(name))
        + ("" if any(by_state.get(name) for name in store.STATES) else " — the ledger is empty")
    )
    month = payload["monthly_outbound"]
    lines.append(
        "tally: "
        f"{int(counts.get('out') or 0)} row(s) out, "
        f"{int(counts.get('held') or 0)} held (held + deferred + cancelled), "
        f"{int(counts.get('failed') or 0)} failed, "
        f"{int(counts.get('verified') or 0)} checked"
        " (a file measured here or a page read back)"
    )
    lines.append(
        "this month, by this machine: "
        + ", ".join(f"{name} {count}" for name, count in sorted(month.items()) if count)
        + ("" if any(month.values()) else " — nothing has gone out")
    )
    lines.append(f"states an action may write: {', '.join(sorted(store.WRITABLE_STATES))}")
    lines.append("cost: 0.00 INR")
    return _emit(args, payload, lines)


def _cmd_check(args: argparse.Namespace, settings: Settings, conn) -> int:  # noqa: ANN001
    """The credential view on its own, for a machine that has nothing published yet."""
    block = credentials.status_block(settings=settings, conn=conn)
    return _emit(
        args,
        block,
        _as_lines(block, credentials.render_markdown),
        code=EXIT_OK if block.get("configured") else EXIT_NO,
    )


# ---------------------------------------------------------------------------- the local verb


def _cmd_package(args: argparse.Namespace, settings: Settings, conn) -> int:  # noqa: ANN001
    if args.check:
        payload = packages.status(conn, settings, brief_id=args.brief, url=args.url)
        return _emit(args, payload, _as_lines(payload, packages.render_markdown))
    payload = ship.ensure_packages(
        conn,
        settings,
        brief_id=args.brief,
        actor=args.actor,
        platforms=tuple(args.platforms or ()),
        deck=not args.no_deck,
        url=args.url,
        pack=args.pack,
        force=args.force,
    )
    lines = _as_lines(payload, ship.render_markdown)
    if args.no_deck and "linkedin" in (payload.get("outstanding") or []):
        lines.append("the LinkedIn deck was not drawn (--no-deck); `package --brief ...` draws it.")
    return _emit(
        args,
        payload,
        lines,
        code=EXIT_OK if not payload.get("outstanding") else EXIT_NO,
    )


# ---------------------------------------------------------------------------- the verbs that send


def _ship_options(args: argparse.Namespace) -> dict[str, Any]:
    """The one place a ship call reads its flags, so ``push`` and ``ship`` cannot drift apart."""
    return {
        "actor": str(args.actor),
        "automatic": bool(args.automatic),
        "url": str(args.url or ""),
        "pack": str(args.pack or ""),
        "video": str(args.video or ""),
        "force": bool(args.force),
        "deck": not args.no_deck,
    }


def _ship_result(report: dict[str, Any]) -> tuple[list[str], int]:
    """The lines, and whether this run earned exit 0.

    Reaching a platform is not the only success this command can report: a run that finished the
    LinkedIn deck and left every credential alone did what an owner asked, and exit 1 would tell a
    scheduled caller to retry something that is already done. Exit 1 is for the run where nothing is
    out and nothing is ready — where the owner has to go and configure or un-pause something.
    """
    lines = _as_lines(report, ship.render_markdown)
    if report.get("out") or report.get("ready"):
        return lines, EXIT_OK
    return lines, EXIT_NO


def _cmd_send(args: argparse.Namespace, settings: Settings, conn) -> int:  # noqa: ANN001
    """:func:`lexbrief.distribute.ship.ship` for both verbs: ``push`` names channels, ``ship`` runs all.

    They are one function because the ladder is one thing. ``push instagram`` and ``ship --platform
    instagram`` reach the same code with the same rules; the separate verb exists only because every
    hint this build prints says ``push``, and a hint is a promise.
    """
    payload = ship.ship(
        conn,
        settings,
        brief_id=args.brief,
        platforms=tuple(args.platforms or ()),
        **_ship_options(args),
    )
    lines, code = _ship_result(payload)
    return _emit(args, payload, lines, code=code)


def _cmd_mark_posted(args: argparse.Namespace, settings: Settings, conn) -> int:  # noqa: ANN001
    payload = ship.mark_posted(
        conn,
        settings,
        platform=args.platform,
        brief_id=args.brief,
        url=args.url,
        note=args.note,
        actor=args.actor,
        force=args.force,
    )
    row = dict(payload.get("row") or {})
    stated_url = str(payload.get("url") or "").strip()
    lines = [
        f"marked {payload['platform']} as {payload['state']} for {payload['brief_id']}",
        f"  previous row: {payload.get('previous') or 'there was none'}",
        "  url: "
        + (
            stated_url
            if stated_url
            else "— none given, so the row keeps the address blank rather than guessing one"
        ),
        f"  attempts this machine made: {int(row.get('attempts') or 0)}"
        " — a mark is not an attempt, so this number did not move",
        "  verified: no. This is the owner's word, stored as marked_posted; the state published"
        " belongs to a platform that answered a request.",
        f"  note: {payload.get('note') or '— none given'}",
        "cost: 0.00 INR",
    ]
    if not payload.get("package_complete"):
        lines.append(
            "warning: the package for this brief is not complete on disk, so the post you marked"
            " was not made from files this build finished"
        )
    if row.get("state") != "marked_posted":
        lines.append(f"the stored row says {row.get('state')!r}, which is what the ledger holds")
    return _emit(args, payload, lines)


# ---------------------------------------------------------------------------- the control verbs


def _cmd_pause(args: argparse.Namespace, settings: Settings, conn) -> int:  # noqa: ANN001
    payload = controls.pause(
        conn,
        actor=args.actor,
        reason=args.reason,
        platform=args.platform or controls.MASTER,
    )
    return _emit(args, payload, _as_lines(payload, controls.render_markdown))


def _cmd_resume(args: argparse.Namespace, settings: Settings, conn) -> int:  # noqa: ANN001
    payload = controls.resume(
        conn,
        actor=args.actor,
        reason=args.reason,
        platform=args.platform or controls.MASTER,
    )
    return _emit(args, payload, _as_lines(payload, controls.render_markdown))


def _cmd_auto(args: argparse.Namespace, settings: Settings, conn) -> int:  # noqa: ANN001
    enabled = bool(args.on) and not args.off
    payload = controls.set_automatic(
        conn,
        args.platform,
        enabled=enabled,
        actor=args.actor,
        confirm=args.i_understand,
        reason=args.reason,
    )
    entry = dict(dict(payload.get("platforms") or {}).get(args.platform) or {})
    lines = _as_lines(payload, controls.render_markdown)
    lines.append(
        f"{args.platform} unattended: {'yes' if entry.get('automatic') else 'no'}"
        + (
            ""
            if not entry.get("automatic")
            else f" — decided by {entry.get('actor') or '?'},"
                 f" {(entry.get('reason') or 'no reason given')[:120]}"
        )
    )
    if enabled and not ship.automation_allowed(args.platform):
        lines.append(
            f"note: the catalogue declares {args.platform} a manual route, so a schedule will still"
            " defer it. This row records your wish; the catalogue records what the platform allows."
        )
    return _emit(args, payload, lines)


def _cmd_youtube_authorize(args: argparse.Namespace, settings: Settings, conn) -> int:  # noqa: ANN001
    _note(
        args,
        "This opens a consent page in your browser and waits on a loopback port. Nothing is uploaded"
        " and nothing is printed of the tokens themselves.",
    )
    payload = youtube.authorize(
        settings,
        conn=conn,
        timeout=args.timeout,
        open_browser=not args.no_browser,
    )
    lines = [
        f"youtube authorisation: {str(payload.get('state') or payload.get('status') or 'done')}",
        f"  scopes: {', '.join(payload.get('scopes') or []) or '—'}",
        f"  refresh token stored: {'yes' if payload.get('has_refresh_token') else 'no'}"
        " (data/admin/youtube_oauth.json, gitignored)",
        f"  {str(payload.get('detail') or '')[:200]}",
        "cost: 0.00 INR",
    ]
    return _emit(
        args,
        payload,
        lines,
        code=EXIT_OK if payload.get("ok", True) else EXIT_NO,
    )


# ---------------------------------------------------------------------------- the parser


def _brief_flag(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--brief",
        required=True,
        metavar="ID",
        help="the brief id (brf_...); an event id will not do — the ledger is keyed on the brief",
    )


def _platform_args(parser: argparse.ArgumentParser, *, name: str, nargs: str) -> None:
    parser.add_argument(
        name,
        nargs=nargs,
        metavar="PLATFORM",
        choices=list(store.PLATFORMS),
        default=[],
        help=(
            "the channel(s) to act on, from " + ", ".join(store.PLATFORMS)
            + ". A channel is reached only if the master pause, its own hold and its credentials all"
            " allow it, so a paused install prints the reason instead of sending"
        ),
    )


def _send_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--automatic",
        action="store_true",
        help="apply the schedule's rules: only a channel opted in AND declared automatic is reached",
    )
    parser.add_argument("--url", default="", metavar="URL", help="override the public URL")
    parser.add_argument(
        "--pack", default="", metavar="PACK", help="instagram pack id to stage the card from"
    )
    parser.add_argument(
        "--video", default="", metavar="PATH", help="mp4 to upload instead of the pack's own"
    )
    parser.add_argument(
        "--force", action="store_true", help="rebuild, and re-send a channel already recorded as out"
    )
    parser.add_argument(
        "--no-deck",
        action="store_true",
        help="skip drawing the LinkedIn carousel — up to eight renderer launches this build declines"
             " to add silently to a path",
    )
    parser.add_argument("--actor", default="cli", metavar="NAME", help="who the ledger says asked")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lexbrief-distribute",
        description=(
            "Distribution: the master pause, the channel opt-ins, the ready-to-post packages and the"
            " ship. Default is approval-based — nothing leaves this machine unless a person asked."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    status = sub.add_parser("status", help="the morning read: pause, channels, ledger, packages")
    status.add_argument("--brief", default="", metavar="ID", help="add that brief's package state")
    status.add_argument("--json", action="store_true")

    plan = sub.add_parser("plan", help="what ship would do, rung by rung, without doing it")
    _brief_flag(plan)
    plan.add_argument("--automatic", action="store_true", help="read it as tonight's schedule would")
    plan.add_argument("--force", action="store_true", help="pretend --force is passed to ship")
    plan.add_argument("--json", action="store_true")

    package = sub.add_parser("package", help="build every package this build can make (sends none)")
    _brief_flag(package)
    package.add_argument(
        "--platform", dest="platforms", action="append", choices=list(store.PLATFORMS), default=[]
    )
    package.add_argument("--url", default="", metavar="URL", help="the public address a deck carries")
    package.add_argument("--pack", default="", metavar="PACK", help="instagram pack id to stage from")
    package.add_argument("--force", action="store_true", help="rebuild over what is already there")
    package.add_argument("--no-deck", action="store_true", help="measure the deck, do not draw it")
    package.add_argument(
        "--check", action="store_true", help="read-only: report the folders without building"
    )
    package.add_argument("--actor", default="cli", metavar="NAME")
    package.add_argument("--json", action="store_true")

    push = sub.add_parser("push", help="reach the named channel(s) for one brief")
    _platform_args(push, name="platforms", nargs="+")
    _brief_flag(push)
    _send_flags(push)
    push.add_argument("--json", action="store_true")

    do = sub.add_parser("ship", help="the whole ladder for one brief, in ship order")
    _brief_flag(do)
    do.add_argument(
        "--platform",
        dest="platforms",
        action="append",
        choices=list(store.PLATFORMS),
        default=[],
        help="limit the run to this channel; repeatable. With none, all five are attempted",
    )
    _send_flags(do)
    do.add_argument("--json", action="store_true")

    marked = sub.add_parser("mark-posted", help="record that you posted a manual channel yourself")
    marked.add_argument("--platform", required=True, choices=list(store.PLATFORMS))
    _brief_flag(marked)
    marked.add_argument("--url", default="", metavar="URL", help="the permalink, if you have it")
    marked.add_argument("--note", default="", metavar="TEXT", help="stored in the row's detail")
    marked.add_argument("--actor", default="owner", metavar="NAME")
    marked.add_argument(
        "--force",
        action="store_true",
        help="replace a row the platform itself reported as published",
    )
    marked.add_argument("--json", action="store_true")

    for verb, helptext in (("pause", "stop sending — everything, or one channel"),
                           ("resume", "lift a pause; it does not re-open the automatic opt-in")):
        control = sub.add_parser(verb, help=helptext)
        control.add_argument(
            "--platform", default="", choices=[""] + list(store.PLATFORMS),
            help="omit for the master control, which is the whole install",
        )
        control.add_argument(
            "--reason",
            default="",
            metavar="TEXT",
            help="the sentence the panel and the next refusal will quote back to you",
        )
        control.add_argument("--actor", default="owner", metavar="NAME")
        control.add_argument("--json", action="store_true")

    auto = sub.add_parser("auto", help="let, or stop letting, a schedule act on one channel")
    auto.add_argument("--platform", required=True, choices=list(store.PLATFORMS))
    switch = auto.add_mutually_exclusive_group(required=True)
    switch.add_argument("--on", action="store_true", help="needs --i-understand and --reason")
    switch.add_argument("--off", action="store_true", help="needs nothing: it is the safe direction")
    auto.add_argument(
        "--i-understand",
        action="store_true",
        help="confirm that a schedule may publish to this channel with no person in the loop",
    )
    auto.add_argument("--reason", default="", metavar="TEXT", help="required with --on")
    auto.add_argument("--actor", default="owner", metavar="NAME")
    auto.add_argument("--json", action="store_true")

    log = sub.add_parser("log", help="the ledger, newest touched first")
    log.add_argument("--brief", default="", metavar="ID", help="one brief, across every channel")
    log.add_argument("--platform", default="", choices=[""] + list(store.PLATFORMS))
    log.add_argument("--state", default="", choices=[""] + list(store.STATES))
    log.add_argument("--out-only", action="store_true", help="only rows where the piece is out")
    log.add_argument("--limit", type=int, default=30, metavar="N")
    log.add_argument("--json", action="store_true")

    check = sub.add_parser("check", help="what each channel is missing, with no database reads")
    check.add_argument("--json", action="store_true")

    auth = sub.add_parser("youtube-authorize", help="the one-time Google consent for uploads")
    auth.add_argument("--timeout", type=float, default=300.0, metavar="SECONDS")
    auth.add_argument(
        "--no-browser", action="store_true", help="print the URL instead of opening a browser"
    )
    auth.add_argument("--json", action="store_true")
    return parser


HANDLERS: dict[str, Callable[[argparse.Namespace, Settings, Any], int]] = {
    "status": _cmd_status,
    "plan": _cmd_plan,
    "log": _cmd_log,
    "check": _cmd_check,
    "package": _cmd_package,
    "push": _cmd_send,
    "ship": _cmd_send,
    "mark-posted": _cmd_mark_posted,
    "pause": _cmd_pause,
    "resume": _cmd_resume,
    "auto": _cmd_auto,
    "youtube-authorize": _cmd_youtube_authorize,
}


def _usage_code(exc: DistributionError) -> int:
    """``2`` for a command that could not be carried out as typed, ``1`` for a channel that said no."""
    return EXIT_USAGE if str(getattr(exc, "kind", "")) in USAGE_KINDS else EXIT_NO


def main(argv: Sequence[str] | None = None) -> int:
    _configure_console()
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    if args.command == "check":
        # ``check`` is the verb to run on a machine that has published nothing yet, so it must not
        # need a database to say which environment variables are missing.
        return _cmd_check(args, settings, None)
    try:
        connection = connect(settings.database_file)
    except Exception as exc:
        print(f"distribute: cannot open {settings.database_file}: {exc}", file=sys.stderr)
        return EXIT_USAGE
    try:
        return HANDLERS[args.command](args, settings, connection)
    except (
        DistributionError,
        carousel.CarouselError,
        http.TransportError,
        sqlite3.Error,
        OSError,
    ) as exc:
        # The same set :data:`lexbrief.distribute.ship.REFUSALS` treats as news rather than as a bug:
        # a known refusal prints one line and exits by its kind. Anything else is the next clause.
        print(f"distribute: {exc}", file=sys.stderr)
        return _usage_code(exc) if isinstance(exc, DistributionError) else EXIT_NO
    except Exception as exc:  # noqa: BLE001 - a CLI should print one clean line, not a traceback
        # stderr even under ``--json``: a caller that asked for machine output must not have an error
        # object arrive on the same stream as a report, where it parses like one.
        print(f"distribute: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_NO
    finally:
        connection.close()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
