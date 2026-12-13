"""Drive the video layer from the command line.

    .venv\\Scripts\\python.exe scripts\\video.py tools
    .venv\\Scripts\\python.exe scripts\\video.py formats
    .venv\\Scripts\\python.exe scripts\\video.py open --brief brf_xxxxxxxxxxxx --format explainer-90s --apply
    .venv\\Scripts\\python.exe scripts\\video.py list
    .venv\\Scripts\\python.exe scripts\\video.py show --project vid_xxxxxxxxxxxxxxxx
    .venv\\Scripts\\python.exe scripts\\video.py scenes --project vid_xxxxxxxxxxxxxxxx
    .venv\\Scripts\\python.exe scripts\\video.py storyboard --project vid_xxx --apply
    .venv\\Scripts\\python.exe scripts\\video.py script --project vid_xxx
    .venv\\Scripts\\python.exe scripts\\video.py frames --project vid_xxx --positions 3,4 --apply
    .venv\\Scripts\\python.exe scripts\\video.py preview --project vid_xxx --apply
    .venv\\Scripts\\python.exe scripts\\video.py subtitles --project vid_xxx --apply
    .venv\\Scripts\\python.exe scripts\\video.py assemble --project vid_xxx
    .venv\\Scripts\\python.exe scripts\\video.py assemble --project vid_xxx --apply
    .venv\\Scripts\\python.exe scripts\\video.py run --project vid_xxx --stages storyboard,frames,preview --apply

What the commands are: ``tools``, ``formats``, ``list``, ``show``, ``scenes``, ``script`` and ``plan``
read and report. Everything that changes the machine — ``open``, ``storyboard``, ``frames``,
``preview``, ``subtitles``, ``assemble``, ``run`` — is a dry run until ``--apply`` is said out loud,
and each of those takes a verified database backup first, the way ``creative.py`` and ``seo.py`` do.

What this script never does: call the language model, install a tool, upload a file or publish
anything. The words come from what is already stored in ``briefs`` and ``content_versions``, so a
video job cannot take the single inference slot. Frames are drawn by the local renderer, the encode is
a local FFmpeg process the tool report says is allowed, and the MP4 stays in ``data/media`` for the
owner to decide about. Whether FFmpeg exists here is measured, never assumed: on a machine without it
``assemble`` prints the complete command and the one step that would make it runnable, and files an
``unavailable`` row instead of a success.

Exit codes: ``0`` the command did what it was told; ``1`` it ran and the answer was no (no encoder, a
blocked board, a refusal); ``2`` it could not be carried out as typed (unknown project, unknown
format, missing identifier).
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
from lexbrief.creative import library  # noqa: E402
from lexbrief.creative import studio as creative_studio  # noqa: E402
from lexbrief.storage.repo import connect  # noqa: E402
from lexbrief.video import assembly, frames as frame_engine, storyboard, studio, tools  # noqa: E402


EXIT_OK = 0
EXIT_NO = 1
EXIT_USAGE = 2

#: Every command that touches the disk or the database, and therefore needs a snapshot first.
WRITING = ("open", "storyboard", "frames", "preview", "subtitles", "assemble", "run")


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
    """Snapshot the database before anything writes, or hand back the refusal code."""
    try:
        path = backup_database(settings, reason=reason)
    except Exception as exc:  # noqa: BLE001 - refusing to write is the correct outcome
        print(f"backup failed, refusing to {verb}: {exc}", file=sys.stderr)
        return EXIT_NO
    _note(args, f"backup: {path.name}")
    return None


def _resolve_item(conn, args: argparse.Namespace) -> str:  # noqa: ANN001 - sqlite3.Connection
    item = str(getattr(args, "item", "") or "")
    if item:
        return item
    brief = str(getattr(args, "brief", "") or "")
    if not brief:
        return ""
    row = conn.execute(
        "SELECT item_id FROM content_items WHERE brief_id = ?", (brief,)
    ).fetchone() or conn.execute(
        "SELECT i.item_id FROM content_items i JOIN briefs b ON b.event_id = i.event_id"
        " WHERE b.brief_id = ?",
        (brief,),
    ).fetchone()
    return str(row[0]) if row else ""


def _project_id(conn, args: argparse.Namespace) -> str:
    """The project, from ``--project`` or from the item plus the shape asked for.

    Deriving it is not a guess: ``video_projects`` is keyed on ``(item_id, template)``, so the id a
    caller would have to look up is a pure function of the two things they already named.
    """
    explicit = str(getattr(args, "project", "") or "").strip()
    if explicit:
        return explicit
    item = _resolve_item(conn, args)
    if not item:
        return ""
    return studio.project_identity(
        item_id=item, template=str(getattr(args, "format", "") or "") or storyboard.DEFAULT_FORMAT
    )


def _emit(args: argparse.Namespace, report, markdown: str, *, code: int = EXIT_OK) -> int:
    if getattr(args, "json", False):
        print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
    else:
        print(markdown.rstrip())
    return code


def _negative(report) -> bool:
    """Whether a report's own answer was no — the difference between exit 0 and exit 1."""
    status = str(report.get("status") or report.get("render_state") or "").lower()
    if status in ("failed", "unavailable", "deferred", "blocked"):
        return True
    if report.get("blocked"):
        return True
    return False


# --------------------------------------------------------------------------
# the read-only commands
# --------------------------------------------------------------------------


def _cmd_tools(conn, args, settings) -> int:
    report = tools.capabilities(settings, conn=conn, include_check=bool(args.check))
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
        return EXIT_OK
    print(tools.render_markdown(report))
    return EXIT_OK if report["routes"]["assemble"] or args.show_all else EXIT_NO


def _cmd_formats(conn, args, settings) -> int:
    rows = storyboard.formats()
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return EXIT_OK
    print("# Video shapes this platform builds\n")
    print("| format | aspect | frames | target | scenes | source of the frames |")
    print("| --- | --- | --- | --- | --- | --- |")
    for row in rows:
        print(
            f"| `{row['id']}` | {row['aspect']} | {row['resolution']} | {row['target_seconds']:g}s"
            f" | up to {row['max_scenes']} | template `{row['template']}`"
            f"{' + chart' if row['chart_scene'] else ''} |"
        )
    print("")
    for row in rows:
        print(f"**{row['id']}** — {row['description']}\n")
    print("₹0.00 — every shape is cut, drawn and assembled on this machine; none of them calls a paid endpoint.")
    return EXIT_OK


def _cmd_list(conn, args, settings) -> int:
    report = studio.status(
        conn,
        item_id=_resolve_item(conn, args),
        settings=settings,
    )
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
        return EXIT_OK
    print(studio.render_markdown(report))
    return EXIT_OK if report["count"] else EXIT_NO


def _cmd_show(conn, args, settings) -> int:
    identifier = _project_id(conn, args)
    project = studio.get_project(conn, identifier)
    if not project:
        print(f"no video project {identifier!r}. Open one: video.py open --item <id> --apply", file=sys.stderr)
        return EXIT_NO
    report = studio.status(conn, identifier, settings=settings)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
        return EXIT_OK
    print(studio.render_markdown(report))
    # The plan comes from the stage rather than from ``assembly.plan`` directly, because the stage is
    # what rebuilds the frame list from the stored rows. A screen that assembled its own inputs would
    # show a command different from the one ``assemble --apply`` runs.
    plan = studio.assemble_stage(
        conn,
        identifier,
        settings=settings,
        capabilities=tools.capabilities(settings, conn=conn),
        encoder=args.encoder,
        fps=int(args.fps),
        crf=int(args.crf),
        preset=args.preset,
        subtitle_style=args.subtitles,
        apply=False,
    )["result"]
    print("\n## The command this project would run\n")
    print(f"```\n{plan['command']}\n```\n" if plan.get("command") else "no command: the cut is empty\n")
    print(f"- runnable here: {'yes' if plan['runnable'] else 'no'} — {plan['reason'] or 'measured and able'}")
    if plan.get("holes"):
        print(f"- scenes cut for want of a frame: {plan['holes']}")
    return EXIT_OK if not _negative(project) else EXIT_NO


def _cmd_scenes(conn, args, settings) -> int:
    identifier = _project_id(conn, args)
    rows = studio.read_scenes(conn, identifier)
    if not rows:
        print(f"project {identifier!r} has no scenes yet — run: video.py storyboard --project {identifier} --apply",
              file=sys.stderr)
        return EXIT_NO
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False, default=str))
        return EXIT_OK
    print(f"# Scenes of {identifier}\n")
    print("| # | kind | on screen | seconds | status | file | words |")
    print("| --- | --- | --- | --- | --- | --- | --- |")
    for row in rows:
        print(
            f"| {row['position']} | {row['kind']} | {storyboard.clock(row['start_seconds'])}"
            f" | {row['duration_seconds']:g} | {row['status']}"
            f" | {'on disk' if row['on_disk'] else ('listed' if row['path'] else '—')}"
            f" | {len(str(row['text']).split())} |"
        )
    print(
        f"\n{sum(1 for row in rows if row['on_disk'])} of {len(rows)} frames are files this machine"
        f" can see · {round(sum(float(row['duration_seconds'] or 0.0) for row in rows), 2):g}s of cut."
    )
    return EXIT_OK


def _cmd_script(conn, args, settings) -> int:
    identifier = _project_id(conn, args)
    board = studio.stored_board(conn, identifier)
    if args.json:
        print(
            json.dumps(
                {
                    "project_id": identifier,
                    "script": storyboard.script_markdown(board),
                    "chapters": storyboard.chapters(board),
                    "cost_inr": 0.0,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return EXIT_OK
    print(storyboard.script_markdown(board))
    chapters = storyboard.chapters(board)
    print("\n## Chapters\n")
    if not chapters.get("items"):
        print("No chapter markers: the board has no scenes with titles.")
    for item in chapters.get("items") or []:
        print(f"- {item['start']} — {item['title']}")
    print(f"\n₹0.00 — the words are the article's own, cut to fit; nothing was generated.")
    return EXIT_OK if board.get("scenes") else EXIT_NO


# --------------------------------------------------------------------------
# the writing commands
# --------------------------------------------------------------------------


def _cmd_open(conn, args, settings) -> int:
    item = _resolve_item(conn, args)
    if not item:
        print("video.py open needs --item or --brief. Nothing was written.", file=sys.stderr)
        return EXIT_USAGE
    fmt = str(args.format or "").strip() or storyboard.DEFAULT_FORMAT
    preview = studio.open_project(
        conn,
        item,
        template=fmt,
        title=args.title,
        target_seconds=float(args.seconds or 0),
        apply=False,
    )
    if not args.apply:
        return _emit(
            args,
            {**preview, "would_write": True},
            studio.render_markdown(preview) + "\n> Dry run: add --apply to write the row.",
        )
    refused = _backup_or_refuse(args, settings, reason="before-video-open", verb="open a project")
    if refused is not None:
        return refused
    report = studio.open_project(
        conn, item, template=fmt, title=args.title, target_seconds=float(args.seconds or 0)
    )
    return _emit(args, report, studio.render_markdown(report))


def _cmd_storyboard(conn, args, settings) -> int:
    identifier = _project_id(conn, args)
    project = studio.get_project(conn, identifier)
    if not project:
        print(f"no video project {identifier!r} — run: video.py open --item <id> --apply", file=sys.stderr)
        return EXIT_NO
    if not args.apply:
        board = storyboard.build(
            creative_studio.values_for_item(conn, item_id=project["item_id"]),
            format_id=project["template"],
            target_seconds=float(project["target_seconds"] or 0),
            project_id=identifier,
        )
        return _emit(
            args,
            {"project_id": identifier, "board": board, "applied": False, "cost_inr": 0.0},
            storyboard.render_markdown(board)
            + "\n> Dry run: no scene row was written. Add --apply to store the cut.",
        )
    refused = _backup_or_refuse(args, settings, reason="before-video-storyboard", verb="cut a storyboard")
    if refused is not None:
        return refused
    report = studio.storyboard_stage(
        conn, identifier, settings=settings, max_scenes=int(args.max_scenes or 0)
    )
    return _emit(
        args,
        report,
        storyboard.render_markdown(report["board"]) + "\n" + report["detail"],
        code=EXIT_NO if report.get("blocked") else EXIT_OK,
    )


def _cmd_frames(conn, args, settings) -> int:
    identifier = _project_id(conn, args)
    positions = [int(x) for x in str(args.positions or "").replace(" ", ",").split(",") if x.strip()]
    if args.apply:
        refused = _backup_or_refuse(
            args, settings, reason="before-video-frames", verb="draw frames"
        )
        if refused is not None:
            return refused
    step = studio.frames_stage(
        conn,
        identifier,
        settings=settings,
        positions=positions or None,
        palette_name=args.palette,
        scale=float(args.scale or 1.0),
        apply=bool(args.apply),
    )
    report = step["report"]
    if args.json:
        print(json.dumps(step, indent=2, ensure_ascii=False, default=str))
        return EXIT_OK if (report.get("complete") or not args.apply) else EXIT_NO
    if step.get("skipped"):
        print(f"# Frames of {identifier}\n\n- skipped: {step.get('reason')}")
        return EXIT_NO
    print(frame_engine.render_markdown(report))
    if not args.apply:
        print("\n> Dry run: no browser was started and no file was written. Add --apply to draw.")
        return EXIT_OK
    return EXIT_OK if report.get("complete") else EXIT_NO


def _cmd_preview(conn, args, settings) -> int:
    identifier = _project_id(conn, args)
    if args.apply:
        refused = _backup_or_refuse(
            args, settings, reason="before-video-preview", verb="write a preview"
        )
        if refused is not None:
            return refused
    step = studio.preview_stage(conn, identifier, settings=settings, apply=bool(args.apply))
    outcome = step["preview"]
    if args.json:
        print(json.dumps(step, indent=2, ensure_ascii=False, default=str))
        return EXIT_OK if (outcome.get("written") or not args.apply) else EXIT_NO
    print(f"# Preview of {identifier}\n")
    print(f"- file: `{outcome.get('path')}`")
    print(f"- written: {'yes' if outcome.get('written') else 'no'} — {step.get('detail')}")
    print(f"- scenes: {outcome.get('scenes')} · with a picture: {outcome.get('shown')}"
          f" · missing: {outcome.get('missing')}")
    print(f"- canvas: {outcome.get('canvas')}")
    print("\nOpen it in a browser to watch the cut; it plays the frames on the storyboard's own timings.")
    if not args.apply:
        print("\n> Dry run: the page was composed and measured, but not written. Add --apply.")
    return EXIT_OK if (outcome.get("written") or not args.apply) else EXIT_NO


def _cue_basis(board) -> str:
    """What these cue times are, said on every subtitles screen.

    The offsets come from an assumed speaking rate and not from a recorded voice. A person who drops the
    .srt onto a finished track will trust those numbers, so the screen says what they are before they do
    — §28's "measured, not asserted" covers a cue file as much as a quota.
    """
    def number(value) -> float:
        try:
            return float(value or 0.0)
        except (TypeError, ValueError):
            return 0.0

    scenes = list(board.get("scenes") or [])
    total = round(sum(number(scene.get("duration_seconds")) for scene in scenes), 1)
    pace = number(board.get("pace_wpm")) or storyboard.DEFAULT_PACE_WPM
    return (
        f"- timings: estimated at {pace:g} words per minute plus"
        f" {storyboard.SCENE_PAD_SECONDS:g}s per scene, {total:g}s in all — an assumption, not a measured"
        " track. Re-cut the cues against the narration once it is recorded."
    )


def _cmd_subtitles(conn, args, settings) -> int:
    """Write the cue file — the part of a film that needs no encoder at all."""
    identifier = _project_id(conn, args)
    project = studio.require_project(conn, identifier)
    board = studio.stored_board(conn, identifier)
    style = (args.style or "srt").strip().lower()
    target = assembly.cue_path(
        item_id=project["item_id"],
        project_id=identifier,
        format_id=project["template"],
        style=style,
        settings=settings,
    )
    if not args.apply:
        text = storyboard.subtitles(board, style=style)
        cue_count = len(storyboard.cues(board))
        # The cut is made before the f-string: a backslash cannot sit inside a replacement field on
        # this Python, and a truncated file has to stay one readable block either way.
        shown = text if len(text) <= 1200 else text[:1200] + "\n... truncated"
        return _emit(
            args,
            {
                "kind": "subtitles",
                "project_id": identifier,
                "path": str(target),
                "style": style,
                "cue_count": cue_count,
                "bytes": len(text.encode("utf-8")),
                "written": False,
                "cost_inr": 0.0,
            },
            f"# Subtitles for {identifier}\n\n"
            f"- style: {style}\n- cues: {cue_count}\n- would write: `{target}`\n"
            f"{_cue_basis(board)}\n"
            f"```\n{shown}\n```\n"
            "\n> Dry run: add --apply to write the file into the media library.",
        )
    refused = _backup_or_refuse(args, settings, reason="before-video-subtitles", verb="write a cue file")
    if refused is not None:
        return refused
    outcome = assembly.write_cues(
        conn,
        board,
        settings=settings,
        style=style,
        path=str(target),
        item_id=project["item_id"],
        asset_id=assembly.cue_identity(
            item_id=project["item_id"], project_id=identifier, format_id=project["template"]
        ),
    )
    page = (
        f"# Subtitles for {identifier}\n\n"
        f"- written: {'yes' if outcome.get('written') else 'no'} — `{outcome.get('path')}`\n"
        f"- cues: {outcome.get('cue_count')} · {outcome.get('bytes')} bytes\n"
        f"{_cue_basis(board)}\n"
    )
    if outcome.get("error"):
        page += f"- problem: {outcome['error']}\n"
    if outcome.get("asset"):
        page += f"- library row: `{outcome['asset']['asset_id']}` role `subtitles`\n"
    return _emit(args, outcome, page, code=EXIT_OK if outcome.get("written") else EXIT_NO)


def _encoder_runner(settings) -> callable:  # noqa: ANN202 - the seam's shape is the tools' own
    """The only way this script can start a process: the tool module's own command runner."""

    def run(argv, timeout):
        return tools.run_command(argv, timeout=timeout)

    return run


def _cmd_assemble(conn, args, settings) -> int:
    identifier = _project_id(conn, args)
    capabilities = tools.capabilities(settings, conn=conn)
    if args.apply:
        refused = _backup_or_refuse(
            args, settings, reason="before-video-assemble", verb="encode a film"
        )
        if refused is not None:
            return refused
    # One call, two modes: ``apply=False`` is the plan and nothing else, ``apply=True`` is the same plan
    # handed to the runner. Both read the stored rows, so the printed command and the run command cannot
    # drift apart the way two code paths do.
    step = studio.assemble_stage(
        conn,
        identifier,
        settings=settings,
        capabilities=capabilities,
        encoder=args.encoder,
        fps=int(args.fps),
        crf=int(args.crf),
        preset=args.preset,
        subtitle_style=args.subtitles,
        apply=bool(args.apply),
        run=_encoder_runner(settings) if args.apply else None,
        min_free_mb=int(args.min_free_mb) if args.min_free_mb else None,
    )
    result = step["result"]
    page = assembly.render_markdown(result)
    if step.get("detail"):
        page += f"\n{step['detail']}\n"
    if not args.apply:
        page += (
            "\n> Dry run: no process was started. --apply runs this command wherever the tool report"
            " says the machine can.\n"
        )
    ok = bool(result.get("verified")) if args.apply else (bool(result.get("runnable")) or args.encode)
    return _emit(args, result, page, code=EXIT_OK if ok else EXIT_NO)


def _cmd_plan(conn, args, settings) -> int:
    identifier = _project_id(conn, args)
    report = studio.plan_run(
        conn,
        identifier,
        settings=settings,
        stages=_stages(args.stages),
        encoder=args.encoder,
        fps=int(args.fps),
        subtitle_style=args.subtitles,
    )
    return _emit(args, report, studio.render_markdown(report))


def _cmd_run(conn, args, settings) -> int:
    identifier = _project_id(conn, args)
    stages = _stages(args.stages)
    if not args.apply:
        report = studio.run(
            conn, identifier, settings=settings, stages=stages, apply=False,
            encoder=args.encoder, fps=int(args.fps), crf=int(args.crf), preset=args.preset,
            subtitle_style=args.subtitles,
        )
        return _emit(
            args, report, studio.render_markdown(report) + "\n> Dry run: nothing was drawn or encoded."
        )
    refused = _backup_or_refuse(args, settings, reason="before-video-run", verb="run the video pipeline")
    if refused is not None:
        return refused
    report = studio.run(
        conn,
        identifier,
        settings=settings,
        stages=stages,
        apply=True,
        encoder=args.encoder,
        fps=int(args.fps),
        crf=int(args.crf),
        preset=args.preset,
        subtitle_style=args.subtitles,
        positions=[int(x) for x in str(args.positions or "").split(",") if x.strip()] or None,
        capabilities=tools.capabilities(settings, conn=conn),
        runner=_encoder_runner(settings) if "assemble" in stages else None,
        min_free_mb=int(args.min_free_mb) if args.min_free_mb else None,
    )
    # Two ways a walk can end without the owner having what they asked for: a stage stopped the pipeline,
    # or it reached the encode and the machine said no. The second leaves ``stopped_at`` empty, so a run
    # that finished everything except the film would otherwise exit 0 on a host with no FFmpeg — which is
    # exactly the false success §28 forbids.
    return _emit(
        args, report, studio.render_markdown(report),
        code=EXIT_NO if (report.get("stopped_at") or _negative(report)) else EXIT_OK,
    )


def _stages(raw: str) -> tuple[str, ...]:
    asked = [item.strip().lower() for item in str(raw or "").split(",") if item.strip()]
    return tuple(asked) or studio.STAGES


# --------------------------------------------------------------------------
# the parser
# --------------------------------------------------------------------------


def _project_args(
    parser: argparse.ArgumentParser, *, stages: bool = False, encode: bool = False
) -> None:
    parser.add_argument("--project", default="", help="video project id (vid_…)")
    parser.add_argument("--item", default="", help="content item id, when --project is not known")
    parser.add_argument("--brief", default="", help="brief id, resolved to its content item")
    parser.add_argument("--format", default="", help="video shape, used to derive the project id")
    if stages:
        parser.add_argument(
            "--stages",
            default="",
            help=f"comma list of {', '.join(studio.STAGES)} (default: all of them)",
        )
    if encode:
        parser.add_argument("--encoder", default="", help="ask for this -c:v, honoured only if listed")
        parser.add_argument("--fps", type=int, default=assembly.DEFAULT_FPS)
        parser.add_argument("--crf", type=int, default=assembly.DEFAULT_CRF)
        parser.add_argument("--preset", default=assembly.DEFAULT_PRESET)
        parser.add_argument("--subtitles", default="srt", help="srt, vtt, or none to leave cues out")
        parser.add_argument(
            "--min-free-mb",
            dest="min_free_mb",
            type=int,
            default=0,
            help="raise the memory floor for this run (0 = the module's own)",
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="video",
        description="LexBrief video layer: projects, storyboards, frames, previews, assembly.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    tools_cmd = sub.add_parser("tools", help="what this machine can actually do, measured now")
    tools_cmd.add_argument("--check", action="store_true", help="also run the encoder self-test if a build exists")
    tools_cmd.add_argument("--show-all", action="store_true", help="exit 0 even with no assembler")
    tools_cmd.add_argument("--json", action="store_true")

    formats = sub.add_parser("formats", help="the shapes this platform builds, and their budgets")
    formats.add_argument("--json", action="store_true")

    listing = sub.add_parser("list", help="every video project, its state and its next step")
    listing.add_argument("--item", default="")
    listing.add_argument("--brief", default="")
    listing.add_argument("--json", action="store_true")

    show = sub.add_parser("show", help="one project: rows, scenes, film, and the command it would run")
    _project_args(show, encode=True)
    show.add_argument("--json", action="store_true")

    scenes = sub.add_parser("scenes", help="the stored scene rows, with what is on disk")
    _project_args(scenes)
    scenes.add_argument("--json", action="store_true")

    script = sub.add_parser("script", help="the narration script and the chapter markers")
    _project_args(script)
    script.add_argument("--json", action="store_true")

    open_cmd = sub.add_parser("open", help="create or re-read a project row (dry-run unless --apply)")
    open_cmd.add_argument("--item", default="")
    open_cmd.add_argument("--brief", default="")
    open_cmd.add_argument("--format", default=storyboard.DEFAULT_FORMAT)
    open_cmd.add_argument("--title", default="")
    open_cmd.add_argument("--seconds", type=float, default=0.0, help="target length, 0 = the format's own")
    open_cmd.add_argument("--apply", action="store_true")
    open_cmd.add_argument("--json", action="store_true")

    board = sub.add_parser("storyboard", help="cut the stored article into scenes (dry-run unless --apply)")
    _project_args(board)
    board.add_argument("--max-scenes", dest="max_scenes", type=int, default=0)
    board.add_argument("--apply", action="store_true")
    board.add_argument("--json", action="store_true")

    frames = sub.add_parser("frames", help="draw the scene frames (dry-run unless --apply)")
    _project_args(frames)
    frames.add_argument("--positions", default="", help="only these scene numbers, e.g. 3,4")
    frames.add_argument("--palette", default=frame_engine.DEFAULT_PALETTE)
    frames.add_argument("--scale", type=float, default=frame_engine.DEFAULT_SCALE)
    frames.add_argument("--apply", action="store_true")
    frames.add_argument("--json", action="store_true")

    preview = sub.add_parser("preview", help="write preview.html (dry-run unless --apply)")
    _project_args(preview)
    preview.add_argument("--apply", action="store_true")
    preview.add_argument("--json", action="store_true")

    cues = sub.add_parser("subtitles", help="write the .srt/.vtt cue file — needs no encoder")
    _project_args(cues)
    cues.add_argument("--style", default="srt", help="srt or vtt")
    cues.add_argument("--apply", action="store_true")
    cues.add_argument("--json", action="store_true")

    assemble = sub.add_parser("assemble", help="the FFmpeg command, and the encode where the tool exists")
    _project_args(assemble, encode=True)
    assemble.add_argument(
        "--encode", action="store_true", help="plan only, but exit 0 when the machine could run it"
    )
    assemble.add_argument("--apply", action="store_true")
    assemble.add_argument("--json", action="store_true")

    plan = sub.add_parser("plan", help="what each stage would do, with the machine's real answers")
    _project_args(plan, stages=True, encode=True)
    plan.add_argument("--json", action="store_true")

    run = sub.add_parser("run", help="the whole pipeline (dry-run unless --apply)")
    _project_args(run, stages=True, encode=True)
    run.add_argument("--positions", default="", help="limit the frames stage to these scenes")
    run.add_argument("--apply", action="store_true")
    run.add_argument("--json", action="store_true")

    return parser


HANDLERS = {
    "tools": _cmd_tools,
    "formats": _cmd_formats,
    "list": _cmd_list,
    "show": _cmd_show,
    "scenes": _cmd_scenes,
    "script": _cmd_script,
    "open": _cmd_open,
    "storyboard": _cmd_storyboard,
    "frames": _cmd_frames,
    "preview": _cmd_preview,
    "subtitles": _cmd_subtitles,
    "assemble": _cmd_assemble,
    "plan": _cmd_plan,
    "run": _cmd_run,
}


def main(argv: list[str] | None = None) -> int:
    _configure_console()
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    connection = connect(settings.database_file)
    try:
        return HANDLERS[args.command](connection, args, settings)
    except (
        studio.VideoStudioError,
        storyboard.StoryboardError,
        assembly.AssemblyError,
        library.LibraryError,
        creative_studio.StudioError,
        frame_engine.FramesError,
        tools.ToolError,
    ) as exc:
        print(f"video: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except policy.PolicyViolation as exc:
        print(f"video: refused by the zero-cost policy — {exc}", file=sys.stderr)
        return EXIT_NO
    except Exception as exc:  # noqa: BLE001 - a CLI should print one clean line, not a traceback
        if getattr(args, "json", False):
            print(json.dumps({"error": str(exc)}, indent=2))
        print(f"video: {exc}", file=sys.stderr)
        return EXIT_NO
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
