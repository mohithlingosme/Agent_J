"""Assembly: the FFmpeg command, and a film only when the file can prove that it is one.

Everything before this module produced pictures and numbers. This one turns them into a single MP4 — or
says plainly why it cannot. Four rules hold it together:

* **The tool decides whether a process starts.** :func:`lexbrief.video.tools.capabilities` measured this
  machine, and :func:`plan` reads that measurement. :func:`run` will not launch FFmpeg when the route is
  closed; it files the attempt, names the owner's next step, and returns. Nothing is installed here —
  a static build is the owner's decision on a metered laptop, and §28 forbids pretending the tool is
  there because a documentation page says it usually is.
* **A film is claimed from its own header.** After the process exits, the output is measured with
  :func:`lexbrief.creative.library.measure`, which reads the container's ``moov``/``mvhd``/``tkhd``.
  A zero exit code proves that FFmpeg was happy; only the file proves that there is a film. Width,
  height, container and length are compared with what the command asked for, and every disagreement is
  a ``checks`` row rather than a footnote.
* **The cut is the storyboard's, and the picture is the frame's.** Scene lengths come from the board,
  plus any ``spillover_seconds`` a quote needed, and are replaced outright when a measured narration
  file exists. A frame drawn at a different shape than the film is scaled and padded into the canvas
  instead of being stretched or cropped, because the letterbox is honest and a cut-off caption is not.
* **A refusal still leaves something usable.** The cue file needs no encoder, so an assembly that cannot
  encode still writes it and says so. That is the difference between "failed" and the owner having
  everything except the one step their machine cannot do.

Nothing here uploads, posts, or calls a paid endpoint. FFmpeg runs locally with the same single-process
courtesy the renderer already pays an 8 GB host — a lock, a memory floor, and one encode at a time — and
every returned structure carries ``cost_inr = 0.0``.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from lexbrief import locks
from lexbrief.creative import library
from lexbrief.creative.studio import LOCAL_LICENCE
from lexbrief.storage.migrations import deterministic_id
from lexbrief.sysinfo import system_memory, utc_now
from lexbrief.video import frames as frame_engine
from lexbrief.video import storyboard, tools


class AssemblyError(Exception):
    """A board that cannot become a command at all — as distinct from a machine without FFmpeg."""


# --------------------------------------------------------------------------
# the numbers an encode is built from
# --------------------------------------------------------------------------

#: 30 fps is what every template here was laid out for and what a screen recording expects.
DEFAULT_FPS = 30

#: x264's default quality, kept explicit so a report can show it instead of hiding behind the tool.
DEFAULT_CRF = 23
DEFAULT_PRESET = "medium"

#: Quick Sync takes a global quality on the same 1-51 scale and rejects ``-crf`` outright.
DEFAULT_QSCALE = 26

#: The encoder named in a copy-paste command when this machine has confirmed none. It is a suggestion
#: the owner can change, never a claim that the local build has it.
UNCONFIRMED_ENCODER = "libx264"

#: A scene shorter than this is a flicker, and a flicker cannot be read as a card.
MIN_SCENE_SECONDS = 0.4

#: How far the header's length may sit from the planned cut. One frame per scene, at minimum half a
#: second: encoders round to keyframes and a concat trims to the shortest input, so an exact match
#: would fail a film that is fine.
DURATION_TOLERANCE_SECONDS = 0.35

#: Two cores can encode an explainer for a long time. Generous, because the alternative is a killed
#: process whose half-written file looks like a successful one.
ENCODE_TIMEOUT_SECONDS = 900.0

#: An encode is a second heavyweight process on a machine that has already paid for a browser.
DEFAULT_MIN_FREE_MB = 1200

PIX_FMT = "yuv420p"

#: The pad colour is the house background, so a square card in a landscape film gets brand letterboxing
#: rather than black bars. Same value the templates paint with.
PAD_COLOUR = "0x0b1f3a"

DEFAULT_AUDIO_BITRATE = "160k"
DEFAULT_LANGUAGE = "eng"

#: Above this many inputs the single filter graph gets hard to read in a report, and the owner may want
#: the per-scene segments instead. A warning, not a refusal.
LONG_CUT_WARNING = 24

ROLES: tuple[str, ...] = ("clip", "subtitles")


# --------------------------------------------------------------------------
# small readers
# --------------------------------------------------------------------------


def _text(value: object, limit: int = 400) -> str:
    return " ".join(str(value if value is not None else "").split())[:limit]


def _num(value: object) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if number != number or number in (float("inf"), float("-inf")):
        return 0.0
    return max(0.0, number)


def _safe(value: object) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "").strip())[:80] or "unassigned"


def _detail(text: object, limit: int = 500) -> str:
    """The line that says what went wrong, not FFmpeg's whole banner.

    A failed encode prints its version, its build flags and a dozen ``libav`` lines before the sentence
    that matters, so the banner is dropped and a line naming an error is preferred over the last line of
    noise. Whatever is left is collapsed to one readable line.
    """
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    noise = ("ffmpeg version", "configuration:", "libav", "built with", "[in#0]")
    useful = [line for line in lines if not line.lower().startswith(noise)]
    for line in reversed(useful):
        lowered = line.lower()
        if any(word in lowered for word in ("error", "invalid", "no such", "failed", "unable")):
            return _text(line, limit)
    return _text(useful[-1] if useful else "", limit)


def _floor(settings: Any = None, *, default: int = DEFAULT_MIN_FREE_MB) -> int:
    """The free-memory floor to honour, with ``0`` meaning *no floor*.

    Same reading as :func:`lexbrief.creative.render`'s: an explicit zero is an owner turning the gate
    off, and an absent or unusable value is the default. The default is higher than the renderer's
    because an encode holds two decoded pictures, a filter graph and a muxer at once.
    """
    value = getattr(settings, "min_free_ram_mb", None)
    if value is None or not str(value).strip():
        return default
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


def free_mb() -> float | None:
    """Megabytes free right now, or ``None`` when the host will not say."""
    try:
        return system_memory().get("available_mb")
    except Exception:  # noqa: BLE001 - a failed read must not block an encode
        return None


def memory_state(settings: Any = None, *, override: int | None = None) -> dict[str, Any]:
    """The gate as data, so a report can show the number rather than the fact that someone checked."""
    floor = int(override) if override is not None else _floor(settings)
    available = free_mb()
    return {
        "available_mb": available,
        "floor_mb": floor,
        "ok": available is None or floor <= 0 or available >= floor,
        "detail": (
            "no reading"
            if available is None
            else (
                "gate off"
                if floor <= 0
                else f"{round(available)} MB free against a {floor} MB floor"
            )
        ),
    }


def _seconds_list(value: Any) -> dict[int, float]:
    out: dict[int, float] = {}
    if not isinstance(value, Mapping):
        return out
    for key, item in value.items():
        try:
            position = int(str(key))
        except (TypeError, ValueError):
            continue
        seconds = _num(item)
        if position > 0 and seconds > 0:
            out[position] = seconds
    return out


# --------------------------------------------------------------------------
# what this machine may run
# --------------------------------------------------------------------------


def capability_report(
    settings: Any = None,
    *,
    conn: Any = None,
    capabilities: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The tool measurement this plan stands on.

    ``capabilities`` is the seam: a test, or a studio call that already probed, passes the report in and
    nothing is re-measured. Left out, :func:`lexbrief.video.tools.capabilities` asks the machine.
    """
    if isinstance(capabilities, Mapping):
        return dict(capabilities)
    return tools.capabilities(settings, conn=conn)


def encoder_choice(
    report: Mapping[str, Any],
    *,
    encoder: str = "",
    crf: int = DEFAULT_CRF,
    preset: str = DEFAULT_PRESET,
) -> dict[str, Any]:
    """Which ``-c:v`` this command uses, and how that answer was arrived at.

    A requested encoder is honoured only when this build's own ``-encoders`` output listed it. Asking for
    ``hevc_qsv`` on a machine that does not have it gets the measured choice plus a note saying the
    request was refused — which is the difference between a plan and a wish.
    """
    ffmpeg = dict((report or {}).get("ffmpeg") or {})
    listed = [str(name) for name in (ffmpeg.get("encoders") or [])]
    hardware = str(ffmpeg.get("hardware_encoder") or "")
    software = str(ffmpeg.get("software_encoder") or "")
    wanted = _text(encoder, 40).lower()
    note = ""
    basis = "measured on this machine"
    if wanted and wanted in listed:
        chosen, basis = wanted, "requested and listed on this machine"
    elif wanted:
        chosen = hardware or software
        basis = "measured on this machine"
        note = (
            f"{wanted} was asked for but this FFmpeg build did not list it; using"
            f" {chosen or 'nothing'}"
        )
    else:
        chosen = str(ffmpeg.get("encoder") or hardware or software)
    if not chosen and listed:
        chosen = listed[0]
    hardware_route = chosen in tools.HARDWARE_ENCODERS
    return {
        "encoder": chosen,
        "requested": wanted,
        "basis": basis,
        "hardware": hardware_route,
        "quality_flag": "-q:v" if hardware_route else "-crf",
        "quality": str(DEFAULT_QSCALE if hardware_route else int(crf)),
        "preset": "" if hardware_route else _text(preset, 20),
        "listed": listed,
        "available": bool(ffmpeg.get("available")),
        "path": str(ffmpeg.get("path") or ""),
        "version": _text(ffmpeg.get("version"), 160),
        "note": note,
    }


def _command_choice(choice: Mapping[str, Any], *, crf: int, preset: str) -> dict[str, Any]:
    """The encoder the *written command* names, which may be one this machine has not confirmed.

    A plan that cannot run still has to show a command, and a command with a blank ``-c:v`` is not a
    command. So the copy-paste version carries :data:`UNCONFIRMED_ENCODER` with ``basis: "unconfirmed"``
    in the report, and :func:`run` still refuses to start it, because it reads ``encoder_choice`` and not
    this.
    """
    out = dict(choice)
    if out.get("encoder"):
        return out
    out["encoder"] = UNCONFIRMED_ENCODER
    out["basis"] = "unconfirmed: this machine listed no usable encoder"
    out["hardware"] = False
    out["quality_flag"] = "-crf"
    out["quality"] = str(int(crf))
    out["preset"] = _text(preset, 20) or DEFAULT_PRESET
    return out


# --------------------------------------------------------------------------
# addresses
# --------------------------------------------------------------------------


def clip_identity(*, item_id: str, project_id: str = "", format_id: str = "") -> str:
    """One stable row per (piece, project, shape), so a re-encode updates rather than accumulates."""
    return deterministic_id("clip", item_id, project_id, format_id)


def cue_identity(*, item_id: str, project_id: str = "", format_id: str = "") -> str:
    """The cue file's own id: same natural key, different namespace, because ``asset_id`` is a primary key."""
    return deterministic_id("sub", item_id, project_id, format_id)


def clip_path(
    *, item_id: str, project_id: str = "", format_id: str = "", settings: Any = None
) -> Path:
    """The addressed location for the finished film, in the same tree as its frames."""
    return library.path_for_asset(
        item_id=item_id,
        asset_id=clip_identity(
            item_id=item_id, project_id=project_id, format_id=format_id
        ),
        kind="mp4",
        settings=settings,
    )


def cue_path(
    *,
    item_id: str,
    project_id: str = "",
    format_id: str = "",
    style: str = "srt",
    settings: Any = None,
) -> Path:
    return library.path_for_asset(
        item_id=item_id,
        asset_id=cue_identity(item_id=item_id, project_id=project_id, format_id=format_id),
        kind="srt" if str(style or "srt").lower() != "vtt" else "vtt",
        settings=settings,
    )


def lock_path(settings: Any = None) -> Path:
    """``logs/video/assemble.lock`` — one encode at a time, beside the render lock but not the same one.

    A separate file on purpose: the browser lock is taken and released per frame, and an encode that
    held it would defer card drawing for the length of a render even though the two never touch the same
    resource.
    """
    root = Path(str(getattr(settings, "logs_root", "") or "").strip() or "data/logs")
    return root / "video" / "assemble.lock"


# --------------------------------------------------------------------------
# the edit decision list
# --------------------------------------------------------------------------


def scene_rows(
    board: Mapping[str, Any],
    frames_report: Mapping[str, Any] | None = None,
    *,
    audio_seconds: Any = None,
    hold_spillover: bool = True,
) -> list[dict[str, Any]]:
    """One row per scene: what it shows, for how long, and whether it can be cut at all.

    A row is *usable* when the scene has a drawn frame on disk. Everything else stays in the list with
    ``excluded_reason`` filled in, because a film that quietly dropped three scenes is a worse report
    than a film that says which three and why.

    ``audio_seconds`` is how a measured narration file changes the timings. A mapping of scene position
    to seconds replaces each estimate outright — that is what a Piper render gives, scene by scene. A
    single number is a *total* length, and the honest use of a total is to scale every scene by the same
    factor rather than to invent where the extra seconds fall.
    """
    board = dict(board or {})
    report = dict(frames_report or {})
    frames: dict[int, dict[str, Any]] = {}
    for frame in report.get("frames") or []:
        position = int(_num(frame.get("position")))
        if position:
            frames[position] = dict(frame)

    per_scene = _seconds_list(audio_seconds)
    total_measured = 0.0
    if not per_scene:
        total_measured = _num(audio_seconds) if not isinstance(audio_seconds, Mapping) else 0.0

    rows: list[dict[str, Any]] = []
    for scene in board.get("scenes") or []:
        position = int(_num(scene.get("position")))
        frame = frames.get(position, {})
        estimated = _num(scene.get("duration_seconds"))
        overrun = _num(scene.get("spillover_seconds"))
        spillover = overrun if hold_spillover else 0.0
        path = str(frame.get("path") or "")
        status = str(frame.get("status") or "")
        on_disk = bool(path) and Path(path).is_file()
        row: dict[str, Any] = {
            "position": position,
            "part": int(_num(scene.get("part") or 1)),
            "parts": int(_num(scene.get("parts") or 1)),
            "kind": _text(scene.get("kind"), 40),
            "asset_id": _text(scene.get("asset_id") or frame.get("asset_id"), 80),
            "frame_status": status,
            "path": path,
            "canvas": list(frame.get("canvas") or frame_engine.canvas_for_scene(scene, board)),
            "template": _text(frame.get("template") or scene.get("template"), 60),
            "estimated_seconds": round(estimated, 3),
            "spillover_seconds": round(overrun, 3),
            "seconds": round(max(MIN_SCENE_SECONDS, estimated + spillover), 3),
            "timing_basis": _text(scene.get("timing_basis"), 80) or "estimated speaking rate",
            "timing_source": "storyboard estimate",
            "held_spillover_seconds": round(spillover, 3),
            "has_narration": bool(_text(scene.get("narration"), 40)),
            "on_disk": on_disk,
            "usable": bool(path) and status == library.STATUS_READY and on_disk,
            "excluded_reason": "",
        }
        if not row["usable"]:
            row["excluded_reason"] = (
                f"scene {position} has no drawn frame ({status or 'not drawn'}),"
                " so it is cut from the film"
                if status != library.STATUS_READY
                else f"scene {position}'s frame is registered ready but its file is not on disk,"
                " so it is cut from the film"
            )
        rows.append(row)

    estimated_total = sum(
        row["estimated_seconds"] for row in rows if row["has_narration"] or row["usable"]
    )
    for row in rows:
        measured = per_scene.get(row["position"], 0.0)
        if measured:
            row["seconds"] = round(max(MIN_SCENE_SECONDS, measured), 3)
            row["timing_basis"] = "measured narration file"
            row["timing_source"] = f"narration audio ({measured:g}s)"
            row["held_spillover_seconds"] = 0.0
        elif total_measured and estimated_total > 0:
            factor = total_measured / estimated_total
            row["seconds"] = round(
                max(MIN_SCENE_SECONDS, row["estimated_seconds"] * factor), 3
            )
            row["timing_basis"] = f"scaled to {total_measured:g}s of measured narration"
            row["timing_source"] = "measured narration total"
            row["held_spillover_seconds"] = 0.0

    cursor = 0.0
    for row in rows:
        if not row["usable"]:
            row["start_seconds"] = None
            continue
        row["start_seconds"] = round(cursor, 3)
        cursor += float(row["seconds"])
    return rows


def film_canvas(
    board: Mapping[str, Any],
    frames_report: Mapping[str, Any] | None = None,
    rows: Sequence[Mapping[str, Any]] = (),
) -> list[int]:
    """The one size the film is encoded at.

    Frames may have been drawn at different sizes — a square chart inside a landscape explainer is the
    normal case — and that is what the scale-and-pad chain is for. The canvas itself always comes from
    the board, so a scene never drags the whole film to its own shape.
    """
    board = dict(board or {})
    report = dict(frames_report or {})
    for source in (report.get("canvas"), board.get("canvas")):
        if isinstance(source, Sequence) and not isinstance(source, (str, bytes)) and len(source) == 2:
            width, height = int(_num(source[0])), int(_num(source[1]))
            if width > 0 and height > 0:
                return [width, height]
    drawn = {tuple(row.get("canvas") or ()) for row in rows if row.get("usable")}
    drawn.discard(())
    if len(drawn) == 1:
        return list(next(iter(drawn)))
    spec = storyboard.format_for(
        str(board.get("format_id") or storyboard.DEFAULT_FORMAT)
    )
    return [int(spec.width), int(spec.height)]


# --------------------------------------------------------------------------
# the command
# --------------------------------------------------------------------------


def video_filter(
    rows: Sequence[Mapping[str, Any]],
    *,
    canvas: Sequence[int],
    fps: int = DEFAULT_FPS,
) -> str:
    """Every input scaled and padded to the film's canvas, then concatenated.

    ``force_original_aspect_ratio=decrease`` keeps the picture inside the frame and ``pad`` fills what is
    left with the house background, so a square card in a 1280x720 explainer gets side bars rather than
    a stretched headline. ``setsar=1`` and ``fps`` are not decoration: ``concat`` refuses inputs whose
    sample aspect ratio or frame rate disagree, and a PNG's SAR is whatever the browser felt like.
    """
    width, height = int(canvas[0]), int(canvas[1])
    chains: list[str] = []
    labels: list[str] = []
    for index, row in enumerate(rows):
        chains.append(
            f"[{index}:v]scale={width}:{height}:force_original_aspect_ratio=decrease:flags=area,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:{PAD_COLOUR},"
            f"fps={int(fps)},format={PIX_FMT},setsar=1[v{index}]"
        )
        labels.append(f"[v{index}]")
    chains.append(f"{''.join(labels)}concat=n={len(rows)}:v=1:a=0[outv]")
    return ";".join(chains)


_SAFE_ARGUMENT = re.compile(r"[A-Za-z0-9_./:+-]+")


def command_line(argv: Sequence[str]) -> str:
    """One copy-pasteable line, quoting whatever cmd.exe would otherwise take apart.

    Filter graphs carry parentheses and commas and Windows paths carry spaces, so an unquoted join would
    be a command that does not run. Anything outside the safe character set is quoted.
    """
    parts = []
    for argument in argv:
        text = str(argument)
        parts.append(text if _SAFE_ARGUMENT.fullmatch(text) else f'"{text}"')
    return " ".join(parts)


def build_command(
    rows: Sequence[Mapping[str, Any]],
    *,
    ffmpeg_path: str,
    canvas: Sequence[int],
    target: Path | str,
    fps: int = DEFAULT_FPS,
    choice: Mapping[str, Any] | None = None,
    audio: str = "",
    subtitles: str = "",
    audio_bitrate: str = DEFAULT_AUDIO_BITRATE,
    measured_audio: bool = False,
    language: str = DEFAULT_LANGUAGE,
) -> list[str]:
    """The argv for one cut. Nothing is started and nothing is written here.

    Each scene is a still image looped for its own length, which is how FFmpeg is made to honour the
    storyboard's timings instead of the default 25 fps the image demuxer assumes. Inputs come first, then
    audio, then cues, so the stream indexes stay whatever ``len(rows)`` says they are.
    """
    rows = [row for row in rows if row.get("usable")]
    if not rows:
        raise AssemblyError("there is no scene with a drawn frame, so there is nothing to cut")
    if not str(target or "").strip():
        # An empty output address is how a command ends up writing into the working directory.
        raise AssemblyError("the film has no media address to be written to")
    binary = str(ffmpeg_path or "").strip() or "ffmpeg"
    chosen = dict(choice or {}) or {
        "encoder": UNCONFIRMED_ENCODER,
        "quality_flag": "-crf",
        "quality": str(DEFAULT_CRF),
        "preset": DEFAULT_PRESET,
    }
    argv: list[str] = [binary, "-hide_banner", "-nostdin", "-y", "-loglevel", "error"]
    for row in rows:
        argv += [
            "-loop",
            "1",
            "-framerate",
            str(int(fps)),
            "-t",
            f"{float(row.get('seconds') or 0.0):.3f}",
            "-i",
            str(row.get("path") or ""),
        ]
    first_extra = len(rows)
    if audio:
        argv += ["-i", str(audio)]
    if subtitles:
        argv += ["-i", str(subtitles)]

    argv += ["-filter_complex", video_filter(rows, canvas=canvas, fps=fps), "-map", "[outv]"]
    argv += ["-c:v", str(chosen.get("encoder") or UNCONFIRMED_ENCODER)]
    if chosen.get("preset"):
        argv += ["-preset", str(chosen["preset"])]
    argv += [str(chosen.get("quality_flag") or "-crf"), str(chosen.get("quality") or DEFAULT_CRF)]
    argv += ["-pix_fmt", PIX_FMT]
    if audio:
        argv += ["-map", f"{first_extra}:a", "-c:a", "aac", "-b:a", _text(audio_bitrate, 12) or "160k"]
    if subtitles:
        index = first_extra + (1 if audio else 0)
        argv += [
            "-map",
            f"{index}:s",
            "-c:s",
            "mov_text",
            "-metadata:s:s:0",
            f"language={_text(language, 8) or DEFAULT_LANGUAGE}",
        ]
    if audio and measured_audio:
        # Trimming the tail is only honest when the picture was timed from the audio itself; with
        # estimated timings the narration is expected to outrun the frames and -shortest would eat them.
        argv += ["-shortest"]
    argv += ["-movflags", "+faststart", str(target)]
    return argv


# --------------------------------------------------------------------------
# the plan
# --------------------------------------------------------------------------


def _blank(
    *, item_id: str, project_id: str, format_id: str, settings: Any, reason: str, status: str
) -> dict[str, Any]:
    """The same keys, whatever the answer is, so no caller has to guess which shape it got."""
    return {
        "kind": "assembly-plan",
        "applied": False,
        "item_id": item_id,
        "project_id": project_id,
        "format_id": format_id,
        "title": "",
        "status": status,
        "runnable": False,
        "reason": reason,
        "owner_step": reason,
        "canvas": list(frame_engine.FALLBACK_CANVAS),
        "fps": DEFAULT_FPS,
        "rows": [],
        "scene_count": 0,
        "cut_count": 0,
        "holes": [],
        "total_seconds": 0.0,
        "estimated_seconds": 0.0,
        "expected_frames": 0,
        "encoder": {},
        "ffmpeg": {},
        "can_ffmpeg": False,
        "timing_basis": "storyboard estimate",
        "argv": [],
        "command": "",
        "target": "",
        "audio": {},
        "subtitles": {},
        "memory": {},
        "warnings": [],
        "missing": [],
        "previous": {},
        "cost_inr": 0.0,
        "media_root": str(library.media_root(settings)),
        "made_at": utc_now(),
    }


def plan(
    board: Mapping[str, Any],
    frames_report: Mapping[str, Any] | None = None,
    *,
    settings: Any = None,
    capabilities: Mapping[str, Any] | None = None,
    conn: Any = None,
    audio_seconds: Any = None,
    subtitle_style: str = "srt",
    encoder: str = "",
    fps: int = DEFAULT_FPS,
    crf: int = DEFAULT_CRF,
    preset: str = DEFAULT_PRESET,
    hold_spillover: bool = True,
) -> dict[str, Any]:
    """The command this board would be encoded with, and whether this machine may run it.

    A plan writes nothing and starts nothing. It does carry a full ``argv`` even when FFmpeg is absent —
    the owner is allowed to read the command and run it themselves — but ``runnable`` stays False and
    ``owner_step`` says what has to happen first.
    """
    board = dict(board or {})
    report = dict(frames_report or {})
    tools_report = capability_report(settings, conn=conn, capabilities=capabilities)
    routes = dict(tools_report.get("routes") or {})
    ffmpeg = dict(tools_report.get("ffmpeg") or {})
    item_id = _text(board.get("item_id"), 80)
    project_id = _text(board.get("project_id"), 80)
    format_id = _text(board.get("format_id"), 40)

    rows = scene_rows(
        board, report, audio_seconds=audio_seconds, hold_spillover=hold_spillover
    )
    cut = [row for row in rows if row["usable"]]
    holes = [row for row in rows if not row["usable"]]
    canvas = film_canvas(board, report, rows)
    choice = encoder_choice(tools_report, encoder=encoder, crf=crf, preset=preset)
    rate = int(fps) or DEFAULT_FPS

    warnings: list[str] = [str(item) for item in (board.get("warnings") or [])]
    if choice.get("note"):
        warnings.append(choice["note"])

    if not rows:
        base = _blank(
            item_id=item_id,
            project_id=project_id,
            format_id=format_id,
            settings=settings,
            status="unavailable",
            reason=(
                "the board has no scenes, so there is nothing to assemble"
                if not board.get("blocked")
                else _text(board.get("blocked"), 240)
            ),
        )
        base["warnings"] = warnings
        return base

    planned = round(sum(float(row["seconds"]) for row in cut), 3)
    # The board's promise, holes included: ``total_seconds`` is what the cut will run, this is what the
    # storyboard asked for, and the distance between them is the price of the missing frames.
    estimated = round(sum(float(row["estimated_seconds"]) for row in rows), 3)
    # ``Path("")`` is ``Path(".")``, which is truthy — so an unaddressed film is spelled ``None`` here and
    # becomes "" only at the boundary. Anything else reports a directory as a filename.
    target = (
        clip_path(
            item_id=item_id, project_id=project_id, format_id=format_id, settings=settings
        )
        if item_id
        else None
    )
    style = str(subtitle_style or "").strip().lower()
    cues = storyboard.cues(board) if style in ("srt", "vtt") else []
    cue_file = (
        cue_path(
            item_id=item_id,
            project_id=project_id,
            format_id=format_id,
            style=style,
            settings=settings,
        )
        if (item_id and cues)
        else None
    )
    measured_total = _num(audio_seconds) if not isinstance(audio_seconds, Mapping) else 0.0
    measured_by_scene = _seconds_list(audio_seconds)
    audio_path = str(report.get("audio_path") or board.get("audio_path") or "")

    out = _blank(
        item_id=item_id,
        project_id=project_id,
        format_id=format_id,
        settings=settings,
        status="ready",
        reason="",
    )
    out.update(
        {
            "kind": "assembly-plan",
            "title": _text(board.get("title"), 200),
            "canvas": [int(canvas[0]), int(canvas[1])],
            "fps": rate,
            "rows": rows,
            "scene_count": len(rows),
            "cut_count": len(cut),
            "holes": [
                {"position": row["position"], "reason": row["excluded_reason"]} for row in holes
            ],
            "total_seconds": planned,
            "estimated_seconds": estimated,
            "expected_frames": sum(int(round(float(row["seconds"]) * rate)) for row in cut),
            "encoder": choice,
            "ffmpeg": {
                "available": bool(ffmpeg.get("available")),
                "path": str(ffmpeg.get("path") or ""),
                "version": _text(ffmpeg.get("version"), 160),
                "reason": _text(ffmpeg.get("reason"), 240),
                "setup_hint": _text(ffmpeg.get("setup_hint"), 400),
                "encoders": list(ffmpeg.get("encoders") or []),
            },
            "can_ffmpeg": bool(routes.get("assemble")) and bool(ffmpeg.get("available")),
            "target": str(target) if target else "",
            "audio": {
                "path": audio_path,
                "seconds": round(
                    sum(measured_by_scene.values()) if measured_by_scene else measured_total, 3
                ),
                "basis": (
                    "measured per scene"
                    if measured_by_scene
                    else ("measured total, scenes scaled to it" if measured_total else "")
                ),
                "timings_measured": bool(measured_by_scene or measured_total),
            },
            "subtitles": {
                "style": style if cue_file else "",
                "path": str(cue_file) if cue_file else "",
                "cue_count": len(cues),
                "written": False,
            },
            "memory": memory_state(settings),
            "timing_basis": next(
                (
                    row["timing_basis"]
                    for row in rows
                    if row["usable"] and row["timing_source"] != "storyboard estimate"
                ),
                "storyboard estimate",
            ),
            "missing": list(tools_report.get("missing") or []),
            "warnings": warnings,
            "cost_inr": 0.0,
        }
    )

    canvases = sorted({tuple(row["canvas"]) for row in cut})
    if len(canvases) > 1:
        out["warnings"].append(
            f"{len(canvases)} frame sizes in one cut {canvases}: each is scaled and padded to"
            f" {canvas[0]}x{canvas[1]} with the house background, not stretched"
        )
    if holes:
        out["warnings"].append(
            f"{len(holes)} scene(s) have no drawn frame and are cut: the film runs"
            f" {planned:g}s where the board planned {estimated:g}s"
        )
    held = round(sum(float(row["held_spillover_seconds"]) for row in cut), 3)
    if held:
        out["warnings"].append(
            f"{held:g}s is held on screen beyond the cards' own timings so that narration which runs"
            " long is not cut off mid-sentence"
        )
    if len(cut) > LONG_CUT_WARNING:
        out["warnings"].append(
            f"{len(cut)} inputs in one filter graph; on two cores this encode will take a while"
        )
    if audio_path and not (measured_by_scene or measured_total):
        out["warnings"].append(
            "an audio file is named but its length was never measured, so the picture is timed from"
            " estimates and the two may not line up"
        )

    # ---- why this command may not be run here, in the order the owner can act on
    if board.get("blocked"):
        out.update(
            {
                "status": "unavailable",
                "reason": _text(board.get("blocked"), 240),
                "owner_step": (
                    "Storyboard the piece first: a board that reports itself blocked has no scenes to"
                    " cut."
                ),
            }
        )
        return out
    if not cut:
        out.update(
            {
                "status": "unavailable",
                "reason": (
                    f"none of the board's {len(rows)} scene(s) has a drawn frame,"
                    " so there is nothing to encode"
                ),
                "owner_step": (
                    "Run lexbrief.video.frames.draw on this board (or the video CLI's ``frames`` step)"
                    " and re-plan: assembly encodes frames that exist, and draws none of its own."
                ),
            }
        )
        return out
    if not item_id:
        out.update(
            {
                "status": "failed",
                "reason": "the board names no content item, so its film has no media address",
                "owner_step": (
                    "Build the storyboard from a stored item, so the film has an address in the media"
                    " library and a row that can be reviewed."
                ),
            }
        )
        return out

    argv = build_command(
        cut,
        ffmpeg_path=out["ffmpeg"]["path"] or "ffmpeg",
        canvas=out["canvas"],
        target=target,
        fps=rate,
        choice=_command_choice(choice, crf=crf, preset=preset),
        audio=audio_path,
        subtitles=str(cue_file) if cue_file else "",
        measured_audio=bool(measured_by_scene or measured_total),
    )
    out["argv"] = argv
    out["command"] = command_line(argv)

    if not out["can_ffmpeg"]:
        hint = _text(ffmpeg.get("setup_hint"), 400) or (
            "Install a static FFmpeg build and put it on PATH."
        )
        out.update(
            {
                "status": "unavailable",
                "reason": _text(ffmpeg.get("reason"), 240)
                or "this machine cannot assemble a film",
                "owner_step": (
                    f"FFmpeg is not available here, so no encode was started. {hint} The command above"
                    " is complete and can be run by hand; this platform never downloads a binary."
                ),
            }
        )
        return out
    if not choice["encoder"]:
        out.update(
            {
                "status": "unavailable",
                "reason": (
                    "FFmpeg answered but listed none of the encoders this platform uses, so no output"
                    " can be promised"
                ),
                "owner_step": (
                    "Install a full FFmpeg build — a stripped one without libx264 cannot carry a film."
                    " The command names "
                    f"{UNCONFIRMED_ENCODER} for reference; change -c:v to something your build lists."
                ),
            }
        )
        return out

    if not out["memory"]["ok"]:
        out["warnings"].append(
            f"memory right now: {out['memory']['detail']} — an encode would be deferred until it is"
            " freer"
        )
    out["runnable"] = True
    return out


# --------------------------------------------------------------------------
# reading the file back
# --------------------------------------------------------------------------


def duration_tolerance(rows: Sequence[Mapping[str, Any]], *, fps: int = DEFAULT_FPS) -> float:
    """How far the header's length may sit from the planned cut, and why that is not zero.

    Every scene's ``-t`` is honoured to a whole frame at ``fps``, so a cut of N scenes can lose up to N
    frames in rounding before the muxer adds its own tail. Half a second covers a short film; long ones
    get one frame per scene, which is arithmetic rather than a mood.
    """
    per_scene = 1.0 / float(fps or DEFAULT_FPS)
    return round(max(DURATION_TOLERANCE_SECONDS, per_scene * max(1, len(list(rows)))), 3)


def verify_output(
    path: Path | str,
    *,
    canvas: Sequence[int],
    seconds: float,
    tolerance: float = DURATION_TOLERANCE_SECONDS,
) -> dict[str, Any]:
    """Ask the film what it is, and compare the answer with what the command asked for.

    The header is the only witness here: exit codes say FFmpeg was happy, not that a playable file
    landed. Four checks, each with the numbers it looked at, so a report can say ``1080x1080 read from
    the header, asked for 1280x720`` instead of ``size mismatch``.
    """
    facts = library.measure(path)
    width, height = int(canvas[0]), int(canvas[1])
    measured = float(facts.get("duration_seconds") or 0.0)
    checks = [
        {
            "name": "file",
            "ok": bool(facts.get("exists")) and int(facts.get("bytes") or 0) > 0,
            "detail": f"{int(facts.get('bytes') or 0)} B",
        },
        {
            "name": "container",
            "ok": str(facts.get("kind") or "") in ("mp4", "mov"),
            "detail": f"kind {facts.get('kind') or 'unreadable'}",
        },
        {
            "name": "picture size",
            "ok": (int(facts.get("width") or 0), int(facts.get("height") or 0)) == (width, height),
            "detail": f"{facts.get('width')}x{facts.get('height')} from the header,"
            f" asked for {width}x{height}",
        },
        {
            "name": "length",
            "ok": measured > 0 and abs(measured - float(seconds)) <= float(tolerance),
            "detail": f"{measured:g}s from the header, asked for {float(seconds):.3f}s"
            f" (±{float(tolerance):.3f}s)",
        },
    ]
    failed = [check for check in checks if not check["ok"]]
    return {
        "ok": not failed,
        "checks": checks,
        "measured": {
            "exists": bool(facts.get("exists")),
            "bytes": int(facts.get("bytes") or 0),
            "kind": str(facts.get("kind") or ""),
            "width": int(facts.get("width") or 0),
            "height": int(facts.get("height") or 0),
            "duration_seconds": measured,
            "sha256": str(facts.get("sha256") or ""),
            "detail": _text(facts.get("detail"), 200),
        },
        "tolerance_seconds": float(tolerance),
        "detail": (
            "the container says what the command asked for"
            if not failed
            else "; ".join(f"{check['name']}: {check['detail']}" for check in failed)
        ),
    }


# --------------------------------------------------------------------------
# the cue file, which needs no encoder
# --------------------------------------------------------------------------


def write_cues(
    conn: Any,
    board: Mapping[str, Any],
    *,
    settings: Any = None,
    style: str = "srt",
    path: Path | str = "",
    item_id: str = "",
    asset_id: str = "",
    apply: bool = True,
    now: str = "",
) -> dict[str, Any]:
    """Write the storyboard's own cue file beside the film, and register it.

    Subtitles come from the timings the board already carries, so they are correct whether or not this
    machine can encode. That is why an assembly that refuses still leaves one behind.
    """
    chosen = str(style or "srt").strip().lower()
    if chosen not in ("srt", "vtt"):
        return {
            "style": chosen,
            "path": "",
            "written": False,
            "cue_count": 0,
            "bytes": 0,
            "error": f"unknown cue style {chosen!r}: only srt and vtt are written",
            "asset": None,
        }
    text = storyboard.subtitles(dict(board or {}), style=chosen)
    cues = storyboard.cues(dict(board or {}))
    raw = str(path or "").strip()
    # Same reason as in ``plan``: ``Path("")`` is the current directory, and a truthy one. Without this
    # a missing address does not fail — it writes a cue file into whatever folder the run started in.
    target = Path(raw) if raw else None
    out: dict[str, Any] = {
        "style": chosen,
        "path": raw,
        "written": False,
        "cue_count": len(cues),
        "bytes": len(text.encode("utf-8")),
        "error": "",
        "asset": None,
    }
    if not cues or target is None:
        out["error"] = (
            "there are no cues to write" if not cues else "the cue file has no media address"
        )
        return out
    if not apply:
        return out
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
    except OSError as exc:
        out["error"] = f"could not write {target.name}: {exc}"
        out["path"] = str(target)
        return out
    out["written"] = True
    out["bytes"] = target.stat().st_size
    if conn is not None and item_id:
        asset = library.register_asset(
            conn,
            target,
            item_id=item_id,
            role="subtitles",
            asset_id=asset_id or library.asset_id_for(
                item_id=item_id, role="subtitles", path=str(target)
            ),
            provider="local-storyboard",
            provider_state=library.STATUS_READY,
            model=f"storyboard:{chosen}",
            licence=LOCAL_LICENCE,
            status=library.STATUS_READY,
            rights_reviewed=False,
            detail={
                "style": chosen,
                "cue_count": len(cues),
                "basis": "storyboard timings, not a transcription",
                "project_id": _text((board or {}).get("project_id"), 80),
                "format_id": _text((board or {}).get("format_id"), 40),
            },
            settings=settings,
            now=str(now or "").strip() or utc_now(),
        )
        out["asset"] = {
            "asset_id": asset["asset_id"],
            "kind": asset["kind"],
            "bytes": asset["bytes"],
            "path": asset["path"],
            "status": asset["status"],
        }
    return out


# --------------------------------------------------------------------------
# the encode
# --------------------------------------------------------------------------


def _runner(settings: Any = None) -> Callable[[list[str], float], tuple[int, str, str]]:
    """The default seam: run the command, and hand back FFmpeg's own answer.

    A replacement takes ``(argv, timeout)`` and returns ``(code, stdout, stderr)`` — the same triple as
    :func:`lexbrief.video.tools.run_command`, which is what the real path calls with a longer timeout
    than a version probe gets.
    """
    return lambda argv, timeout: tools.run_command(argv, timeout=timeout)


def _file_clip(
    conn: Any,
    out: dict[str, Any],
    *,
    status: str,
    error: str,
    settings: Any,
    stamp: str,
    touched: bool,
    checks: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any] | None:
    """Register the film's row — the good one and the failed attempt alike.

    A refusal that never started a process must not downgrade a film that is already sitting at that
    address: that row records a decision somebody reviewed. So ``touched`` is the difference between
    updating the row and leaving the earlier one alone, and the report says which happened.
    """
    if conn is None or not out["item_id"] or not out["target"]:
        return None
    existing = library.get_asset_row(conn, clip_identity(item_id=out["item_id"],
                                                         project_id=out["project_id"],
                                                         format_id=out["format_id"]))
    if existing is not None and status != library.STATUS_READY and not touched:
        out["untouched"] = {
            "asset_id": str(existing["asset_id"]),
            "status": str(existing["status"]),
            "path": str(existing["path"]),
            "note": "an earlier film at this address was left in place: nothing was written",
        }
        return None
    choice = dict(out.get("encoder") or {})
    asset = library.register_asset(
        conn,
        Path(out["target"]),
        item_id=out["item_id"],
        role="clip",
        asset_id=str(existing["asset_id"]) if existing is not None else clip_identity(
            item_id=out["item_id"],
            project_id=out["project_id"],
            format_id=out["format_id"],
        ),
        provider="local-ffmpeg",
        provider_state=status,
        model=str(choice.get("encoder") or ""),
        licence=LOCAL_LICENCE,
        status=status,
        error=_text(error, 900),
        rights_reviewed=False,
        allow_missing=True,
        detail={
            "fps": int(out.get("fps") or DEFAULT_FPS),
            "canvas": list(out.get("canvas") or []),
            "encoder": str(choice.get("encoder") or ""),
            "encoder_basis": _text(choice.get("basis"), 120),
            "quality": f"{choice.get('quality_flag', '-crf')} {choice.get('quality', '')}".strip(),
            "preset": str(choice.get("preset") or ""),
            "pixel_format": PIX_FMT,
            "scene_count": int(out.get("cut_count") or 0),
            "planned_seconds": float(out.get("total_seconds") or 0.0),
            "expected_frames": int(out.get("expected_frames") or 0),
            "timing_basis": _text(out.get("timing_basis"), 120),
            "audio": _text((out.get("audio") or {}).get("path"), 240),
            "subtitles": _text((out.get("subtitles") or {}).get("path"), 240),
            "checks": [
                {"name": str(c.get("name")), "ok": bool(c.get("ok")), "detail": _text(c.get("detail"), 160)}
                for c in checks
            ],
            "seconds": float(out.get("seconds") or 0.0),
            "project_id": out["project_id"],
            "format_id": out["format_id"],
            "title": _text(out.get("title"), 200),
            "duration_seconds": float(out.get("total_seconds") or 0.0),
        },
        settings=settings,
        now=stamp,
    )
    return {
        "asset_id": asset["asset_id"],
        "path": asset["path"],
        "kind": asset["kind"],
        "bytes": asset["bytes"],
        "width": asset["width"],
        "height": asset["height"],
        "duration_seconds": asset["duration_seconds"],
        "sha256": asset["sha256"],
        "status": asset["status"],
        "selected": bool(asset["selected"]),
        "action": asset.get("action", ""),
    }


def run(
    conn: Any,
    board: Mapping[str, Any],
    frames_report: Mapping[str, Any] | None = None,
    *,
    settings: Any = None,
    capabilities: Mapping[str, Any] | None = None,
    run: Callable[..., tuple[int, str, str]] | None = None,  # noqa: A002 - the caller's seam
    encoder: str = "",
    fps: int = DEFAULT_FPS,
    crf: int = DEFAULT_CRF,
    preset: str = DEFAULT_PRESET,
    audio_seconds: Any = None,
    subtitle_style: str = "srt",
    hold_spillover: bool = True,
    apply: bool = True,
    use_lock: bool = True,
    timeout: float = ENCODE_TIMEOUT_SECONDS,
    min_free_mb: int | None = None,
    now: str = "",
) -> dict[str, Any]:
    """Encode the cut, then read the file back and register what it turns out to be.

    ``apply=False`` returns the plan and touches nothing — no cue file, no directory, no process. When
    it does run, the order is the honest one: the cue file first (it needs no tool), then the memory
    gate, then the lock, then the process, then the header read. A film is reported ready only if its
    own ``moov`` box agrees with the canvas and the cut.
    """
    report = plan(
        board,
        frames_report,
        settings=settings,
        capabilities=capabilities,
        audio_seconds=audio_seconds,
        subtitle_style=subtitle_style,
        encoder=encoder,
        fps=fps,
        crf=crf,
        preset=preset,
        hold_spillover=hold_spillover,
    )
    result = dict(report)
    result["kind"] = "assembly"
    result["applied"] = bool(apply)
    result["attempts"] = []
    result["verified"] = False
    result["asset"] = None
    result["seconds"] = 0.0
    result["untouched"] = {}
    stamp = str(now or "").strip() or utc_now()
    result["made_at"] = stamp
    result["memory"] = memory_state(settings, override=min_free_mb)

    if not apply:
        result["detail"] = "dry run: no cue file was written and no process was started"
        return result

    started = time.time()
    try:
        # The cue file is the part of a film that does not need an encoder, so it is written even when
        # the route below is closed. An owner left with a storyboard and subtitles is not stuck.
        if result.get("target") and (result.get("subtitles") or {}).get("path"):
            result["subtitles"] = write_cues(
                conn,
                board,
                settings=settings,
                style=str(result["subtitles"].get("style") or subtitle_style or "srt"),
                path=result["subtitles"]["path"],
                item_id=result["item_id"],
                asset_id=cue_identity(
                    item_id=result["item_id"],
                    project_id=result["project_id"],
                    format_id=result["format_id"],
                ),
                now=stamp,
            )

        if not result["runnable"]:
            result["attempts"].append("route-gate")
            status = (
                library.STATUS_UNAVAILABLE
                if result["status"] in ("unavailable", "deferred")
                else library.STATUS_FAILED
            )
            result["detail"] = result["reason"]
            result["asset"] = _file_clip(
                conn,
                result,
                status=status,
                error=f"{result['reason']} — {result['owner_step']}",
                settings=settings,
                stamp=stamp,
                touched=False,
            )
            result["seconds"] = round(time.time() - started, 3)
            return result

        if not result["memory"]["ok"]:
            result.update(
                {
                    "status": "deferred",
                    "runnable": False,
                    "detail": (
                        f"{result['memory']['detail']}, below the floor for an encode."
                        " Nothing was started; re-run when memory is freer."
                    ),
                }
            )
            result["attempts"].append("ram-gate")
            result["asset"] = _file_clip(
                conn,
                result,
                status=library.STATUS_DEFERRED,
                error=result["detail"],
                settings=settings,
                stamp=stamp,
                touched=False,
            )
            result["seconds"] = round(time.time() - started, 3)
            return result

        holder = lock_path(settings) if use_lock else None
        acquired = False
        if holder is not None:
            try:
                locks.acquire(holder, reclaim_stale=True, label="another assembly")
                acquired = True
                result["attempts"].append("lock")
            except locks.LockHeld as exc:
                result.update(
                    {
                        "status": "deferred",
                        "runnable": False,
                        "detail": f"an assembly is already running: {exc}",
                    }
                )
                result["asset"] = _file_clip(
                    conn,
                    result,
                    status=library.STATUS_DEFERRED,
                    error=result["detail"],
                    settings=settings,
                    stamp=stamp,
                    touched=False,
                )
                result["seconds"] = round(time.time() - started, 3)
                return result

        try:
            choice = encoder_choice(
                capability_report(settings, capabilities=capabilities),
                encoder=encoder,
                crf=crf,
                preset=preset,
            )
            argv = build_command(
                [row for row in result["rows"] if row["usable"]],
                ffmpeg_path=choice.get("path") or result["ffmpeg"].get("path") or "ffmpeg",
                canvas=result["canvas"],
                target=Path(result["target"]),
                fps=result["fps"],
                choice=_command_choice(choice, crf=crf, preset=preset),
                audio=(result.get("audio") or {}).get("path", ""),
                subtitles=str((result.get("subtitles") or {}).get("path") or ""),
                measured_audio=bool((result.get("audio") or {}).get("timings_measured")),
            )
            result["argv"] = argv
            result["command"] = command_line(argv)
            runner = run or _runner(settings)
            try:
                code, out, err = runner(argv, float(timeout))
            except Exception as exc:  # noqa: BLE001 - the tool's own failure text is the finding
                code, out, err = 127, "", f"{type(exc).__name__}: {exc}"
            result["attempts"].append("ffmpeg")
            result["exit_code"] = int(code)
            result["ffmpeg_output"] = _detail(err or out)
            touched = True
            tolerance = duration_tolerance(
                [row for row in result["rows"] if row["usable"]], fps=result["fps"]
            )
            verdict = verify_output(
                Path(result["target"]),
                canvas=result["canvas"],
                seconds=float(result["total_seconds"]),
                tolerance=tolerance,
            )
            result["verify"] = verdict
            result["verified"] = bool(verdict["ok"])
            if int(code) != 0:
                result.update(
                    {
                        "status": library.STATUS_FAILED,
                        "runnable": False,
                        "detail": (
                            f"ffmpeg exited {code}: {result['ffmpeg_output'] or 'it printed nothing'}"
                        ),
                    }
                )
            elif not verdict["ok"]:
                result.update(
                    {
                        "status": library.STATUS_FAILED,
                        "runnable": False,
                        "detail": (
                            "ffmpeg said it was done and the file disagrees: "
                            + verdict["detail"]
                        ),
                    }
                )
            else:
                result["status"] = library.STATUS_READY
                result["detail"] = verdict["detail"]
            result["bytes"] = int(verdict["measured"]["bytes"])
            result["width"] = int(verdict["measured"]["width"])
            result["height"] = int(verdict["measured"]["height"])
            result["film_seconds"] = float(verdict["measured"]["duration_seconds"])
            result["asset"] = _file_clip(
                conn,
                result,
                status=str(result["status"]),
                error="" if result["verified"] else result["detail"],
                checks=verdict["checks"],
                settings=settings,
                stamp=stamp,
                touched=touched,
            )
            result["seconds"] = round(time.time() - started, 3)
            if Path(result["target"]).is_file() and result["status"] != library.STATUS_READY:
                result["warnings"].append(
                    f"a partial file is still at {result['target']} — it is registered as"
                    f" {result['status']}, so nothing may select it, and deleting it is the owner's call"
                )
            return result
        finally:
            if acquired and holder is not None:
                locks.release(holder)
    except Exception as exc:  # noqa: BLE001 - an assembly must report, not take the caller down
        result.update(
            {
                "status": library.STATUS_FAILED,
                "runnable": False,
                "detail": f"the assembly could not be carried out: {type(exc).__name__}: {exc}",
                "seconds": round(time.time() - started, 3),
            }
        )
        return result


# --------------------------------------------------------------------------
# reports
# --------------------------------------------------------------------------


def _clock(seconds: float) -> str:
    total = max(0.0, float(seconds))
    return f"{int(total // 60):02d}:{total % 60:05.2f}"


def render_markdown(report: Mapping[str, Any]) -> str:
    """The plan, or the result, as a page an owner can act on.

    Written top-down in the order the decisions come: whether it can run at all, what the command is,
    what the cut holds, and — after a run — what the file said about itself.
    """
    data = dict(report or {})
    runnable = bool(data.get("runnable"))
    lines = ["# Assembly", ""]
    lines.append(f"item: `{data.get('item_id') or '—'}` · project: `{data.get('project_id') or '—'}`")
    lines.append(f"format: {data.get('format_id') or '—'} · {data.get('title') or ''}".rstrip(" ·"))
    lines.append(f"applied: {'yes' if data.get('applied') else 'no (plan only)'}")
    lines.append(f"status: **{data.get('status')}**")
    lines.append(f"cost: ₹{float(data.get('cost_inr') or 0.0):.2f}")
    lines.append("")

    if data.get("reason"):
        lines += ["**Why not:** " + str(data["reason"]), ""]
    if data.get("owner_step") and not runnable:
        lines += ["**What the owner has to do:** " + str(data["owner_step"]), ""]
    if data.get("detail") and runnable:
        lines += [str(data["detail"]), ""]

    ffmpeg = dict(data.get("ffmpeg") or {})
    encoder = dict(data.get("encoder") or {})
    lines += [
        "## The tool",
        "",
        f"- FFmpeg: {'**available**' if ffmpeg.get('available') else 'not available'}"
        f" — {ffmpeg.get('version') or ffmpeg.get('reason') or 'not answered'}",
    ]
    if ffmpeg.get("path"):
        lines.append(f"- binary: `{ffmpeg['path']}`")
    if encoder:
        lines.append(
            f"- encoder: `{encoder.get('encoder') or 'none'}` ({encoder.get('basis') or 'not chosen'})"
            f" at {encoder.get('quality_flag', '-crf')} {encoder.get('quality', '')}"
            + (f", preset {encoder['preset']}" if encoder.get("preset") else "")
        )
        if encoder.get("listed"):
            lines.append(f"- encoders listed here: {', '.join(encoder['listed'])}")
    memory = dict(data.get("memory") or {})
    if memory:
        lines.append(f"- memory gate: {memory.get('detail')}")

    canvas = list(data.get("canvas") or [])
    lines += [
        "",
        "## The cut",
        "",
        f"- canvas: {canvas[0]}x{canvas[1]} at {data.get('fps', DEFAULT_FPS)} fps"
        if len(canvas) == 2
        else "- canvas: not settled",
        f"- scenes cut: {data.get('cut_count', 0)} of {data.get('scene_count', 0)}",
        f"- length: {float(data.get('total_seconds') or 0.0):.3f}s"
        f" ({data.get('expected_frames', 0)} frames)"
        + (
            f", planned from {float(data.get('estimated_seconds') or 0.0):.3f}s of board timings"
            if abs(float(data.get("total_seconds") or 0) - float(data.get("estimated_seconds") or 0))
            > 0.01
            else ""
        ),
        f"- timing basis: {data.get('timing_basis') or 'storyboard estimate'}",
        f"- output: `{data.get('target') or 'no media address'}`",
    ]
    audio = dict(data.get("audio") or {})
    if audio.get("path") or audio.get("seconds"):
        lines.append(
            f"- audio: `{audio.get('path') or 'none wired'}`"
            f" ({audio.get('seconds', 0)}s, {audio.get('basis') or 'no measured length'})"
        )
    else:
        lines.append("- audio: none — this is a silent cut until narration is rendered")
    subs = dict(data.get("subtitles") or {})
    if subs:
        lines.append(
            f"- cues: {subs.get('cue_count', 0)} in `{subs.get('path') or '—'}`"
            + (" (written)" if subs.get("written") else "")
            + (f" — {subs['error']}" if subs.get("error") else "")
        )

    rows = [row for row in (data.get("rows") or [])]
    if rows:
        lines += ["", "| # | in at | holds | shows | status |", "|---|-------|-------|-------|--------|"]
        cursor = 0.0
        for row in rows:
            if row.get("usable"):
                start = row.get("start_seconds")
                stamp = _clock(float(start) if start is not None else cursor)
                cursor += float(row.get("seconds") or 0.0)
                state = f"cut · {float(row['seconds']):.3f}s"
            else:
                stamp = "—"
                state = f"**not cut** · {row.get('excluded_reason') or 'no frame'}"
            size = "x".join(str(int(v)) for v in (row.get("canvas") or []))
            lines.append(
                f"| {row.get('position')} | {stamp} | {state} | {row.get('kind') or 'scene'}"
                f" ({row.get('template') or '—'}, {size}) | `{row.get('frame_status') or '—'}` |"
            )

    if data.get("argv"):
        lines += ["", "## The command", "", "```", str(data.get("command") or ""), "```"]

    checks = list(dict(data.get("verify") or {}).get("checks") or [])
    if checks:
        lines += ["", "## Read back from the file", ""]
        for check in checks:
            lines.append(f"- {'ok' if check.get('ok') else '**not ok**'} — {check['name']}: {check['detail']}")
        measured = dict(dict(data.get("verify") or {}).get("measured") or {})
        if measured:
            lines.append(
                f"- measured: {measured.get('bytes')} B, {measured.get('width')}x{measured.get('height')},"
                f" {measured.get('duration_seconds')}s, kind {measured.get('kind')},"
                f" sha256 {str(measured.get('sha256') or '')[:12]}"
            )
    if data.get("asset"):
        asset = dict(data["asset"])
        lines += [
            "",
            f"Filed as `{asset.get('asset_id')}` (role `clip`, status `{asset.get('status')}`)",
        ]
    if data.get("untouched"):
        lines.append(f"\nEarlier film left in place: `{data['untouched'].get('path')}`")

    if data.get("warnings"):
        lines += ["", "## Said out loud:", ""] + [f"- {w}" for w in data["warnings"]]
    missing = [item for item in (data.get("missing") or []) if item.get("route") != "narrate"]
    if missing:
        lines += ["", "## Still missing", ""]
        for item in missing:
            lines.append(f"- {item.get('tool')}: {item.get('reason')} — {item.get('setup_hint')}")
    return "\n".join(lines).rstrip() + "\n"
