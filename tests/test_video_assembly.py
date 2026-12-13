"""The promises :mod:`lexbrief.video.assembly` makes, and holds.

Five things are tested here, because each one is a way a video pipeline can lie:

1. **No process without the tool.** :func:`assembly.run` reads the capability report and refuses when
   ``routes.assemble`` is False — it files the attempt, names the owner's step, and starts nothing.
2. **A film is claimed from its own header.** A zero exit code is not success; the file's
   ``mvhd``/``tkhd`` are read back and compared with the canvas and the cut, and any disagreement
   downgrades the row to ``failed``.
3. **The cut is the storyboard's.** Scene lengths come from the board, plus the ``spillover_seconds`` a
   long quote needs, and are replaced when measured narration exists. A scene without a drawable frame
   is a named hole, not a silent omission.
4. **Nothing arrives from nowhere.** The command lists only frames that are registered *and* on disk;
   the encoder is only ever one this machine's own ``-encoders`` output listed; the copy-paste command
   for a machine without FFmpeg says plainly that its encoder is unconfirmed.
5. **₹0, local, and no network.** Every structure carries ``cost_inr == 0.0``, and the module cannot
   even import a client library — it hands an argv list to the tool seam and nothing else.

A test seam writes a synthetic MP4 whose ``moov`` header the library's own reader parses, so the
verification path runs against a real file rather than a mocked return value. The machine under test is
never asked for FFmpeg: an autouse fixture replaces the probe with "not installed".
"""

from __future__ import annotations

import json
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

from lexbrief import locks
from lexbrief.creative import library
from lexbrief.creative.studio import LOCAL_LICENCE
from lexbrief.storage.repo import connect
from lexbrief.video import assembly, storyboard, tools


NOW = "2026-12-12T09:00:00+00:00"
ITEM_ID = "itm_assembly01"
PROJECT_ID = "vid_assembly"
FORMAT_ID = "explainer-90s"
CANVAS = [1280, 720]

# Saved before the autouse fixture below replaces the probe, so one test can still ask the machine.
REAL_CAPABILITIES = tools.capabilities

HEADLINE = "Supreme Court hearing on environmental penalties"


# -- material --------------------------------------------------------------


def piece(**overrides) -> dict:
    """A stored piece in the shape ``creative.studio.values_for_item`` returns."""
    data = {
        "item_id": ITEM_ID,
        "headline": HEADLINE,
        "lead": "The court examined how much industry owes when it crosses pollution limits.",
        "what_happened": "The bench heard arguments on how a penalty is calculated per violation.",
        "key_points": [
            "Penalties are assessed per violation cycle.",
            "States may recover interest on a delayed payment.",
            "Regulators file a compliance report each month.",
        ],
        "numbers": ["Rs 71.7 Cr", "Rs 120.4 Cr", "Rs 45.2 Cr"],
        "quotes": [{"text": "Pollution cannot be priced at a discount.", "attribution": "Bench"}],
        "why_it_matters": "The formula decides what the next set of cases will be ordered to pay.",
        "source_line": "Supreme Court of India cause list",
    }
    data.update(overrides)
    return data


def board_for(fmt=FORMAT_ID, **build) -> dict:
    build.setdefault("project_id", PROJECT_ID)
    return storyboard.build(piece(), format_id=fmt, **build)


def png_bytes(width: int = CANVAS[0], height: int = CANVAS[1]) -> bytes:
    """A PNG header the library can measure; the body is nobody's business here."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + (13).to_bytes(4, "big")
        + b"IHDR"
        + ihdr
        + (0).to_bytes(4, "big")
        + b"IEND"
    )


def _box(tag: bytes, body: bytes) -> bytes:
    return (len(body) + 8).to_bytes(4, "big") + tag + body


def mp4_bytes(width: int, height: int, seconds: float, timescale: int = 1000) -> bytes:
    """A container whose header states the size and length it will be checked against.

    The version-0 ``mvhd``/``tkhd`` layout FFmpeg itself writes, so
    :func:`lexbrief.creative.render.image_facts` reads this file the way it reads a real encode — which
    is the only way the verification step can be tested at all.
    """
    mvhd = _box(
        b"mvhd",
        b"\x00\x00\x00\x00"
        + (0).to_bytes(4, "big")
        + (0).to_bytes(4, "big")
        + int(timescale).to_bytes(4, "big")
        + int(round(seconds * timescale)).to_bytes(4, "big")
        + b"\x00" * 40,
    )
    tkhd = _box(
        b"tkhd",
        b"\x00\x00\x00\x00"
        + (0).to_bytes(4, "big")
        + (0).to_bytes(4, "big")
        + (1).to_bytes(4, "big")
        + (0).to_bytes(4, "big")
        + (0).to_bytes(4, "big")
        + (0).to_bytes(8, "big")
        + (0).to_bytes(2, "big") * 4
        + b"\x00" * 36
        + (int(width) << 16).to_bytes(4, "big")
        + (int(height) << 16).to_bytes(4, "big"),
    )
    ftyp = _box(b"ftyp", b"isom" + b"\x00\x00\x02\x00" + b"isomiso2")
    return ftyp + _box(b"moov", mvhd + tkhd) + b"\x00" * 4096


def caps(
    *,
    available: bool = True,
    encoders: tuple[str, ...] = ("h264_qsv", "hevc_qsv", "libx264", "libx265", "aac"),
    path: str = r"C:\tools\ffmpeg\bin\ffmpeg.exe",
) -> dict:
    """A tool report in the shape :func:`lexbrief.video.tools.capabilities` returns."""
    hardware = next((name for name in ("h264_qsv", "hevc_qsv") if name in encoders), "")
    software = "libx264" if "libx264" in encoders else ""
    chosen = hardware or software
    working = bool(available and encoders)
    return {
        "routes": {
            "storyboard": True,
            "draw": True,
            "captions": True,
            "narrate": False,
            "assemble": working,
            "transcribe": False,
        },
        "ffmpeg": {
            "available": working,
            "path": path if available else "",
            "version": "ffmpeg version 7.1-full_build" if available else "",
            "encoders": list(encoders),
            "hardware_encoder": hardware,
            "software_encoder": software,
            "encoder": chosen,
            "reason": "ffmpeg answered" if available else "ffmpeg is not on PATH on this machine",
            "setup_hint": ""
            if available
            else "Approve and install a static FFmpeg build, then put its directory on PATH.",
        },
        "piper": {"available": False},
        "whisper": {"available": False},
        "graphics": {"available": True},
        "missing": []
        if available
        else [
            {
                "tool": "ffmpeg",
                "route": "assemble",
                "reason": "ffmpeg is not on PATH on this machine",
                "setup_hint": (
                    "Approve and install a static FFmpeg build, then put its directory on PATH."
                ),
            }
        ],
        "encoder": chosen,
        "hardware_encode": bool(hardware),
        "can_render": True,
        "installed_by_this_platform": False,
        "cost_inr": 0.0,
        "checked_at": NOW,
    }


ABSENT = caps(available=False)


# -- fixtures --------------------------------------------------------------


@pytest.fixture()
def conn():
    connection = connect(":memory:")
    connection.execute(
        "INSERT INTO content_items (item_id, kind, domain, title, slug, state, current_version,"
        " locked, created_at, updated_at) VALUES (?, 'brief', 'courts', ?, 'assembly-check',"
        " 'editing', 1, 0, ?, ?)",
        (ITEM_ID, HEADLINE, NOW, NOW),
    )
    connection.commit()
    yield connection
    connection.close()


@pytest.fixture()
def settings(tmp_path):
    """Roots of its own, and the RAM gate off: a suite must not depend on this laptop's free memory.

    ``min_free_ram_mb = 0`` is the documented way to turn the floor off; the tests that want the gate on
    pass ``min_free_mb`` to :func:`assembly.run` explicitly.
    """
    return SimpleNamespace(
        media_root=tmp_path / "media",
        data_root=tmp_path,
        reports_root=tmp_path / "reports",
        logs_root=tmp_path / "logs",
        min_free_ram_mb=0,
    )


@pytest.fixture()
def board():
    return board_for()


def frames_report(board, settings, *, skip=(), status="ready", size=CANVAS, write=True) -> dict:
    """A frames report, with PNGs written straight to the media root — no browser involved."""
    rows = []
    for scene in board["scenes"]:
        state = "failed" if scene["position"] in skip else status
        target = library.path_for_asset(
            item_id=ITEM_ID, asset_id=scene["asset_id"], kind="png", settings=settings
        )
        if write and state == "ready":
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(png_bytes(*size))
        rows.append(
            {
                "position": scene["position"],
                "asset_id": scene["asset_id"],
                "status": state,
                "path": str(target) if state == "ready" else "",
                "canvas": list(size),
                "template": "wide",
                "kind": scene["kind"],
                "duration_seconds": scene["duration_seconds"],
                "spillover_seconds": scene.get("spillover_seconds", 0.0),
            }
        )
    return {
        "kind": "frames",
        "applied": True,
        "item_id": ITEM_ID,
        "project_id": PROJECT_ID,
        "format_id": FORMAT_ID,
        "canvas": list(CANVAS),
        "frames": rows,
        "complete": not skip,
        "cost_inr": 0.0,
    }


@pytest.fixture()
def frames(board, settings):
    return frames_report(board, settings)


@pytest.fixture(autouse=True)
def machine_without_ffmpeg(monkeypatch):
    """No test may probe this laptop: the standing answer is that FFmpeg is not here.

    A suite whose outcome depends on whether the developer installed a binary is not a suite. The patch
    goes on the probe itself — :func:`lexbrief.video.tools.capabilities` — rather than on
    :func:`assembly.capability_report`, because that function is where a caller-supplied ``capabilities=``
    report is honoured; replacing it would make the seam untestable and every test that wants an encoder
    would silently get a refusal.
    """
    monkeypatch.setattr(tools, "capabilities", lambda *a, **kw: dict(ABSENT))


# -- seams -----------------------------------------------------------------


def plan_of(board, frames, settings=None, **kw):
    kw.setdefault("capabilities", caps())
    return assembly.plan(board, frames, settings=settings, **kw)


def timed_segments(argv) -> list[float]:
    """Every ``-t`` value in an argv, in order — the length each input is held for."""
    return [float(value) for flag, value in zip(argv, argv[1:]) if flag == "-t"]


def working_encoder(width: int = CANVAS[0], height: int = CANVAS[1], *, writes: bool = True):
    """A seam that behaves like FFmpeg: it writes the file at the address it was handed.

    The length it encodes is the sum of the ``-t`` values in its own argv, so the cut the module planned
    is the film the header reports — the test asserts the pipeline, not this stand-in's arithmetic.
    """
    calls: list[list[str]] = []

    def runner(argv, timeout):
        calls.append(list(argv))
        if writes:
            seconds = sum(timed_segments(argv))
            Path(argv[-1]).write_bytes(mp4_bytes(width, height, seconds))
        return (0, "", "")

    runner.calls = calls  # type: ignore[attr-defined]
    return runner


def encode(conn, board, frames, settings, **kw):
    kw.setdefault("capabilities", caps())
    kw.setdefault("min_free_mb", 0)
    kw.setdefault("run", working_encoder())
    return assembly.run(conn, board, frames, settings=settings, **kw)


# -- the edit decision list ------------------------------------------------


def test_every_scene_on_the_board_becomes_a_row(board, frames):
    rows = assembly.scene_rows(board, frames)
    assert len(rows) == len(board["scenes"])
    assert [row["position"] for row in rows] == [s["position"] for s in board["scenes"]]


def test_a_scene_is_only_cuttable_when_its_frame_is_ready(board, frames):
    assert all(row["usable"] for row in assembly.scene_rows(board, frames))


def test_an_undrawn_scene_is_a_row_that_says_so(board, frames):
    broken = {
        **frames,
        "frames": [
            dict(row, status="empty", path="") if row["position"] == 2 else row
            for row in frames["frames"]
        ],
    }
    row = next(item for item in assembly.scene_rows(board, broken) if item["position"] == 2)
    assert row["usable"] is False
    assert "no drawn frame" in row["excluded_reason"]
    assert row["frame_status"] == "empty"


def test_a_frame_registered_ready_but_absent_from_disk_is_not_cut(board, frames):
    """The row is the library's memory; the file is the fact. Assembly trusts the file."""
    victim = next(row for row in frames["frames"] if row["position"] == 3)
    Path(victim["path"]).unlink()
    row = next(item for item in assembly.scene_rows(board, frames) if item["position"] == 3)
    assert row["usable"] is False and row["on_disk"] is False
    assert "not on disk" in row["excluded_reason"]


def test_a_frames_plan_is_not_a_set_of_drawn_frames(board, frames):
    planned = {**frames, "frames": [dict(row, status="planned") for row in frames["frames"]]}
    assert not any(row["usable"] for row in assembly.scene_rows(board, planned))


def test_no_report_at_all_leaves_nothing_to_cut(board):
    assert not any(row["usable"] for row in assembly.scene_rows(board, None))


def test_spillover_is_held_on_screen_so_narration_is_not_cut_off():
    board = {
        "item_id": ITEM_ID,
        "scenes": [{"position": 1, "duration_seconds": 4.0, "spillover_seconds": 1.5}],
    }
    frames = {"frames": [{"position": 1, "status": "ready", "path": "a.png", "canvas": CANVAS}]}
    row = assembly.scene_rows(board, frames)[0]
    assert row["seconds"] == pytest.approx(5.5)
    assert row["held_spillover_seconds"] == pytest.approx(1.5)
    assert row["spillover_seconds"] == pytest.approx(1.5)


def test_holding_spillover_off_shaves_the_film_but_still_reports_it():
    board = {
        "item_id": ITEM_ID,
        "scenes": [{"position": 1, "duration_seconds": 4.0, "spillover_seconds": 1.5}],
    }
    frames = {"frames": [{"position": 1, "status": "ready", "path": "a.png", "canvas": CANVAS}]}
    row = assembly.scene_rows(board, frames, hold_spillover=False)[0]
    assert row["seconds"] == pytest.approx(4.0)
    assert row["spillover_seconds"] == pytest.approx(1.5)
    assert row["held_spillover_seconds"] == 0.0


def test_a_scene_is_never_shorter_than_a_readable_card():
    board = {"item_id": ITEM_ID, "scenes": [{"position": 1, "duration_seconds": 0.05}]}
    frames = {"frames": [{"position": 1, "status": "ready", "path": "a.png", "canvas": CANVAS}]}
    row = assembly.scene_rows(board, frames)[0]
    assert row["seconds"] == pytest.approx(assembly.MIN_SCENE_SECONDS)


def test_measured_narration_replaces_the_estimate(board, frames):
    per_scene = {row["position"]: 9.0 for row in frames["frames"]}
    rows = assembly.scene_rows(board, frames, audio_seconds=per_scene)
    assert all(row["seconds"] == pytest.approx(9.0) for row in rows)
    assert all(row["timing_basis"] == "measured narration file" for row in rows)
    assert all(row["held_spillover_seconds"] == 0.0 for row in rows), "the audio covers the overrun"


def test_a_measured_total_scales_every_scene_by_the_same_factor(board, frames):
    before = assembly.scene_rows(board, frames)
    after = assembly.scene_rows(board, frames, audio_seconds=60.0)
    factor = 60.0 / sum(row["estimated_seconds"] for row in before)
    for first, second in zip(before, after):
        assert second["seconds"] == pytest.approx(
            max(assembly.MIN_SCENE_SECONDS, first["estimated_seconds"] * factor), abs=0.01
        )
    assert after[0]["timing_source"] == "measured narration total"


def test_a_mapping_of_junk_is_ignored_rather_than_guessed(board, frames):
    rows = assembly.scene_rows(board, frames, audio_seconds={"nine": 3, 0: 99, 999: 5})
    assert all(row["timing_source"] == "storyboard estimate" for row in rows)


def test_negative_and_unreadable_durations_do_not_enter_the_cut(board, frames):
    rows = assembly.scene_rows(board, frames, audio_seconds={1: -4.0, 2: "nonsense"})
    first = next(row for row in rows if row["position"] == 1)
    assert first["timing_source"] == "storyboard estimate"
    assert first["seconds"] == pytest.approx(first["estimated_seconds"] + first["spillover_seconds"])


def test_the_cut_clock_skips_holes_and_stays_contiguous(board, settings):
    frames = frames_report(board, settings, skip=(2, 4))
    rows = assembly.scene_rows(board, frames)
    holes = [row for row in rows if not row["usable"]]
    assert len(holes) == 2 and all(row["start_seconds"] is None for row in holes)
    cut = [row for row in rows if row["usable"]]
    assert cut[0]["start_seconds"] == pytest.approx(0.0)
    for previous, row in zip(cut, cut[1:]):
        assert row["start_seconds"] == pytest.approx(
            previous["start_seconds"] + previous["seconds"], abs=0.01
        )


def test_rows_carry_the_picture_the_scene_was_drawn_at(board, frames):
    rows = assembly.scene_rows(board, frames)
    assert all(row["canvas"] == CANVAS for row in rows)
    assert all(row["path"].endswith(".png") for row in rows)
    assert all(row["asset_id"] for row in rows)


def test_a_scene_with_no_picture_keeps_its_estimate_even_when_unusable(board, settings):
    frames = frames_report(board, settings, skip=(len(board["scenes"]),))
    rows = assembly.scene_rows(board, frames)
    assert rows[-1]["estimated_seconds"] == pytest.approx(board["scenes"][-1]["duration_seconds"])
    assert rows[-1]["usable"] is False


# -- the one canvas --------------------------------------------------------


def test_the_film_takes_the_canvas_the_frames_were_planned_at(board, frames):
    assert assembly.film_canvas(board, frames, assembly.scene_rows(board, frames)) == CANVAS


def test_a_board_with_no_report_falls_back_to_its_format(board):
    assert assembly.film_canvas(board, None, []) == CANVAS


def test_scenes_of_different_shapes_never_drag_the_film_to_their_size():
    frames = {"canvas": [1080, 1920], "frames": []}
    assert assembly.film_canvas({"item_id": ITEM_ID}, frames, []) == [1080, 1920]
    rows = [{"usable": True, "canvas": [1080, 1080]}, {"usable": True, "canvas": [1280, 720]}]
    assert assembly.film_canvas({"format_id": FORMAT_ID}, None, rows) != [1080, 1080]


def test_an_unsettled_canvas_falls_back_instead_of_producing_a_zero_sized_film():
    assert assembly.film_canvas({"format_id": FORMAT_ID}, {"canvas": [0, 0]}, []) == [
        frame.width for frame in [storyboard.format_for(FORMAT_ID)]
    ][:1] + [storyboard.format_for(FORMAT_ID).height]


# -- which encoder, decided by the machine ---------------------------------


def test_a_confirmed_hardware_encoder_is_preferred():
    choice = assembly.encoder_choice(caps(), crf=20)
    assert choice["encoder"] == "h264_qsv"
    assert choice["hardware"] is True
    assert choice["quality_flag"] == "-q:v"
    assert choice["quality"] == str(assembly.DEFAULT_QSCALE)
    assert choice["preset"] == "", "Quick Sync is not handed an x264 preset"


def test_a_software_build_gets_crf_and_a_preset():
    choice = assembly.encoder_choice(caps(encoders=("libx264", "aac")))
    assert choice["encoder"] == "libx264" and choice["hardware"] is False
    assert choice["quality_flag"] == "-crf"
    assert choice["preset"] == assembly.DEFAULT_PRESET


def test_a_requested_encoder_is_honoured_only_when_this_build_listed_it():
    listing = caps(encoders=("libx264", "aac"))
    honoured = assembly.encoder_choice(listing, encoder="libx264")
    assert honoured["encoder"] == "libx264" and "listed" in honoured["basis"]
    refused = assembly.encoder_choice(listing, encoder="hevc_qsv")
    assert refused["encoder"] == "libx264"
    assert "hevc_qsv was asked for but this FFmpeg build did not list it" in refused["note"]


def test_no_encoder_is_invented_for_a_build_that_lists_nothing():
    assert assembly.encoder_choice(caps(encoders=())).get("encoder", "") == ""
    assert assembly.encoder_choice({}).get("encoder") == ""


def test_the_copy_paste_command_names_a_suggestion_rather_than_a_lie():
    choice = assembly._command_choice(
        assembly.encoder_choice(caps(encoders=())), crf=27, preset="slow"
    )
    assert choice["encoder"] == assembly.UNCONFIRMED_ENCODER
    assert "unconfirmed" in choice["basis"]
    assert (choice["quality_flag"], choice["quality"], choice["preset"]) == ("-crf", "27", "slow")


def test_the_report_says_where_the_encoder_came_from():
    choice = assembly.encoder_choice(caps())
    assert "this machine" in choice["basis"]
    assert choice["listed"] == ["h264_qsv", "hevc_qsv", "libx264", "libx265", "aac"]
    assert choice["path"] == caps()["ffmpeg"]["path"]


# -- the command -----------------------------------------------------------


def test_one_looped_still_per_scene_at_the_storyboard_length(board, frames, settings):
    plan = plan_of(board, frames, settings)
    argv = plan["argv"]
    assert argv.count("-loop") == plan["cut_count"]
    assert argv.count("-i") == plan["cut_count"] + 1, "the cue file is the one extra input"
    durations = timed_segments(argv)
    assert sum(durations) == pytest.approx(plan["total_seconds"], abs=0.01)
    assert len(durations) == plan["cut_count"]


def test_the_graph_scales_pads_and_retimes_every_input(board, frames, settings):
    plan = plan_of(board, frames, settings)
    argv = plan["argv"]
    graph = argv[argv.index("-filter_complex") + 1]
    chains = graph.split(";")
    assert len(chains) == plan["cut_count"] + 1, "one chain per input, then the concat"
    for chain in chains[:-1]:
        assert "force_original_aspect_ratio=decrease" in chain
        assert f"pad={CANVAS[0]}:{CANVAS[1]}:(ow-iw)/2:(oh-ih)/2:{assembly.PAD_COLOUR}" in chain
        assert "setsar=1" in chain and "format=yuv420p" in chain
    assert chains[-1].endswith(f"concat=n={plan['cut_count']}:v=1:a=0[outv]")


def test_the_pad_colour_is_the_house_background_not_black():
    assert assembly.PAD_COLOUR == "0x0b1f3a"


def test_output_flags_are_the_ones_a_streamable_file_needs(board, frames, settings):
    plan = plan_of(board, frames, settings)
    argv = plan["argv"]
    assert argv[-1] == plan["target"]
    for flag in ("-movflags", "+faststart", "-pix_fmt", "yuv420p", "-map", "[outv]", "-y", "-c:v"):
        assert flag in argv


def test_the_process_is_asked_to_be_quiet_and_not_to_read_stdin(board, frames, settings):
    head = plan_of(board, frames, settings)["argv"][:6]
    assert head[:1] == [caps()["ffmpeg"]["path"]]
    assert "-hide_banner" in head and "-nostdin" in head and "-loglevel" in head


def test_the_cue_track_is_mapped_after_the_frames_with_a_language(board, frames, settings):
    argv = plan_of(board, frames, settings)["argv"]
    index = len([row for row in assembly.scene_rows(board, frames) if row["usable"]])
    assert f"{index}:s" in argv and "mov_text" in argv and "language=eng" in argv


def test_audio_joins_as_one_input_and_one_aac_stream(board, frames, settings):
    voiced = {**frames, "audio_path": str(Path(settings.media_root) / "narration.wav")}
    per_scene = {row["position"]: 5.0 for row in frames["frames"]}
    argv = plan_of(board, voiced, settings, audio_seconds=per_scene)["argv"]
    assert argv.count("-i") == argv.count("-loop") + 2
    assert "-c:a" in argv and "aac" in argv and "-b:a" in argv
    assert "-shortest" in argv, "the picture was timed from this audio, so trimming the tail is honest"


def test_estimated_timings_never_earn_a_shortest_flag(board, frames, settings):
    voiced = {**frames, "audio_path": str(Path(settings.media_root) / "narration.wav")}
    argv = plan_of(board, voiced, settings)["argv"]
    assert "-shortest" not in argv, "the estimates may run long; cutting the picture would be a guess"


def test_a_warning_says_when_audio_has_no_measured_length(board, frames, settings):
    voiced = {**frames, "audio_path": str(Path(settings.media_root) / "narration.wav")}
    plan = plan_of(board, voiced, settings)
    assert any("length was never measured" in warning for warning in plan["warnings"])


def test_no_audio_is_reported_as_a_silent_cut_rather_than_hidden(board, frames, settings):
    plan = plan_of(board, frames, settings)
    assert plan["audio"]["path"] == "" and plan["audio"]["seconds"] == 0.0
    assert plan["audio"]["timings_measured"] is False


def test_an_unusable_cut_raises_instead_of_emitting_an_empty_command():
    with pytest.raises(assembly.AssemblyError):
        assembly.build_command(
            [{"usable": False, "seconds": 3.0, "path": "x.png"}],
            ffmpeg_path="ffmpeg",
            canvas=CANVAS,
            target="film.mp4",
        )


def test_video_filter_numbers_inputs_from_zero_and_labels_the_output():
    graph = assembly.video_filter([{"usable": True}] * 3, canvas=[1080, 1920], fps=25)
    assert graph.startswith("[0:v]scale=1080:1920")
    assert "[2:v]" in graph
    assert "concat=n=3:v=1:a=0[outv]" in graph
    assert "fps=25" in graph


def test_the_copy_paste_line_quotes_what_a_shell_would_otherwise_take_apart():
    line = assembly.command_line(
        ["ffmpeg", "-filter_complex", "[0:v]scale=1:2,(x)", r"C:\a b\f.mp4"]
    )
    assert '"[0:v]scale=1:2,(x)"' in line
    assert '"C:\\a b\\f.mp4"' in line
    assert line.startswith("ffmpeg -filter_complex")


def test_a_simple_flag_survives_unquoted():
    assert (
        assembly.command_line(["-movflags", "+faststart", "-q:v", "26"])
        == "-movflags +faststart -q:v 26"
    )


def test_the_command_is_written_out_even_when_this_cannot_run_it(board, frames, settings):
    plan = assembly.plan(board, frames, settings=settings, capabilities=ABSENT)
    assert plan["argv"] and plan["command"]
    assert plan["argv"][0] == "ffmpeg", "no resolved path exists, so the plain name is used"


# -- the plan, and why it may not run -------------------------------------


def test_a_missing_ffmpeg_refuses_and_still_hands_over_the_command(board, frames, settings):
    plan = assembly.plan(board, frames, settings=settings, capabilities=ABSENT)
    assert plan["runnable"] is False and plan["status"] == "unavailable"
    assert plan["can_ffmpeg"] is False
    assert len(plan["argv"]) > 30


def test_the_refusal_names_the_owner_step_in_the_owners_words(board, frames, settings):
    plan = assembly.plan(board, frames, settings=settings, capabilities=ABSENT)
    assert "static FFmpeg build" in plan["owner_step"]
    assert "no encode was started" in plan["owner_step"]
    assert "run it by hand" in plan["owner_step"] or "run" in plan["owner_step"]
    assert "not on PATH" in plan["reason"]


def test_a_board_with_nothing_drawn_refuses_and_points_at_the_frames_step(board, settings):
    empty = frames_report(board, settings, status="empty")
    plan = assembly.plan(board, empty, settings=settings, capabilities=caps())
    assert plan["runnable"] is False
    assert "frames.draw" in plan["owner_step"]
    assert plan["cut_count"] == 0


def test_a_blocked_board_is_refused_before_anything_else(settings):
    blocked = {
        "item_id": ITEM_ID,
        "project_id": PROJECT_ID,
        "blocked": "the piece produced no scenes at all",
        "scenes": [],
        "warnings": [],
    }
    plan = assembly.plan(blocked, None, settings=settings, capabilities=caps())
    assert plan["status"] == "unavailable" and not plan["runnable"]
    assert "no scenes" in plan["reason"]


def test_a_board_that_names_no_item_has_nowhere_to_put_a_film(board, frames, settings):
    orphan = {**board, "item_id": ""}
    plan = assembly.plan(orphan, frames, settings=settings, capabilities=caps())
    assert plan["status"] == "failed" and not plan["runnable"]
    assert "no media address" in plan["reason"]
    assert plan["target"] == ""


def test_a_build_that_is_here_but_lists_no_encoder_still_cannot_promise_output(board, frames, settings):
    listing = caps(encoders=())
    listing["routes"]["assemble"] = True
    listing["ffmpeg"]["available"] = True
    listing["ffmpeg"]["reason"] = "ffmpeg answered"
    plan = assembly.plan(board, frames, settings=settings, capabilities=listing)
    assert plan["runnable"] is False and plan["status"] == "unavailable"
    assert "listed none of the encoders" in plan["reason"]
    assert plan["argv"], "the command is still written, with its encoder flagged unconfirmed"
    assert plan["encoder"]["encoder"] == ""


def test_the_plan_counts_the_film_it_would_make(board, frames, settings):
    plan = plan_of(board, frames, settings)
    cut = [row for row in plan["rows"] if row["usable"]]
    assert plan["scene_count"] == len(board["scenes"])
    assert plan["cut_count"] == len(cut)
    assert plan["total_seconds"] == pytest.approx(sum(r["seconds"] for r in cut), abs=0.01)
    assert plan["expected_frames"] == sum(int(round(r["seconds"] * plan["fps"])) for r in cut)
    assert plan["canvas"] == CANVAS and plan["fps"] == assembly.DEFAULT_FPS


def test_the_board_total_and_the_cut_agree_while_every_frame_exists(board, frames, settings):
    plan = plan_of(board, frames, settings)
    assert plan["total_seconds"] == pytest.approx(board["total_seconds"], abs=0.5)


def test_a_hole_is_counted_and_the_shortening_is_announced(board, settings):
    broken = frames_report(board, settings, skip=(3,))
    plan = plan_of(board, broken, settings)
    assert [hole["position"] for hole in plan["holes"]] == [3]
    assert plan["total_seconds"] < plan["estimated_seconds"]
    assert any("no drawn frame and are cut" in warning for warning in plan["warnings"])


def test_mixed_frame_sizes_are_reported_as_letterboxed_not_stretched(board, settings):
    square = frames_report(board, settings, size=[1080, 1080])
    wide = frames_report(board, settings)
    mixed = {
        **wide,
        "frames": [
            dict(row, canvas=[1080, 1080], path=str(Path(row["path"]).with_name(f"sq{row['position']}.png")))
            if row["position"] % 2
            else row
            for row in wide["frames"]
        ],
    }
    for row in mixed["frames"]:
        if row["canvas"] == [1080, 1080]:
            Path(row["path"]).write_bytes(png_bytes(1080, 1080))
    assert square["frames"][0]["canvas"] == [1080, 1080]
    plan = plan_of(board, mixed, settings)
    assert plan["canvas"] == CANVAS, "the film keeps the format's shape"
    assert any("scaled and padded" in warning for warning in plan["warnings"])


def test_a_plan_carries_no_cost_and_no_claim_of_installing_anything(board, frames, settings):
    plan = plan_of(board, frames, settings)
    assert plan["cost_inr"] == 0.0
    assert plan["ffmpeg"]["path"] == caps()["ffmpeg"]["path"]
    assert plan["ffmpeg"]["version"] == "ffmpeg version 7.1-full_build"


def test_planning_touches_nothing_on_disk(board, frames, settings, tmp_path):
    before = sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*"))
    plan = plan_of(board, frames, settings)
    after = sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*"))
    assert before == after
    assert plan["subtitles"]["written"] is False


def test_two_plans_of_the_same_board_agree(board, frames, settings):
    first, second = plan_of(board, frames, settings), plan_of(board, frames, settings)
    assert first["argv"] == second["argv"]
    assert first["target"] == second["target"]
    assert first["total_seconds"] == second["total_seconds"]


def test_the_target_is_the_addressed_media_location(board, frames, settings):
    plan = plan_of(board, frames, settings)
    assert Path(plan["target"]).parent == Path(str(settings.media_root)) / ITEM_ID
    assert Path(plan["target"]).suffix == ".mp4"
    assert plan["subtitles"]["path"].endswith(".srt")
    assert Path(plan["subtitles"]["path"]).parent == Path(plan["target"]).parent


def test_addresses_are_stable_and_unique_per_role():
    clip = assembly.clip_identity(item_id=ITEM_ID, project_id=PROJECT_ID, format_id=FORMAT_ID)
    cue = assembly.cue_identity(item_id=ITEM_ID, project_id=PROJECT_ID, format_id=FORMAT_ID)
    assert clip != cue, "asset_id is a primary key: two roles cannot share one id"
    assert clip.startswith("clip_") and cue.startswith("sub_")
    assert assembly.clip_identity(item_id=ITEM_ID, project_id=PROJECT_ID, format_id=FORMAT_ID) == clip


def test_a_different_project_or_shape_is_a_different_film():
    assert assembly.clip_identity(item_id=ITEM_ID, project_id="a") != assembly.clip_identity(
        item_id=ITEM_ID, project_id="b"
    )
    assert assembly.clip_identity(
        item_id=ITEM_ID, project_id=PROJECT_ID, format_id="shorts-45s"
    ) != assembly.clip_identity(item_id=ITEM_ID, project_id=PROJECT_ID, format_id=FORMAT_ID)


def test_held_spillover_is_said_out_loud(tmp_path):
    frame = tmp_path / "x.png"
    frame.write_bytes(png_bytes())
    board = {
        "item_id": ITEM_ID,
        "project_id": PROJECT_ID,
        "format_id": FORMAT_ID,
        "scenes": [{"position": 1, "duration_seconds": 4.0, "spillover_seconds": 2.0}],
        "warnings": [],
    }
    frames = {
        "canvas": CANVAS,
        "frames": [{"position": 1, "status": "ready", "path": str(frame), "canvas": CANVAS}],
    }
    plan = assembly.plan(board, frames, capabilities=caps())
    assert plan["total_seconds"] == pytest.approx(6.0)
    assert any("held on screen" in warning for warning in plan["warnings"])


def test_the_lock_lives_with_the_logs_not_the_media(settings):
    path = assembly.lock_path(settings)
    assert path.parent.name == "video" and path.name == "assemble.lock"
    assert "media" not in str(path)


def test_a_plan_for_an_empty_board_keeps_the_same_keys(settings):
    plan = assembly.plan({"item_id": ITEM_ID, "scenes": []}, None, settings=settings,
                         capabilities=caps())
    for key in ("argv", "rows", "holes", "encoder", "ffmpeg", "subtitles", "audio", "warnings",
                "memory", "canvas", "cost_inr"):
        assert key in plan
    assert plan["runnable"] is False


def test_the_board_warnings_survive_into_the_plan(board, frames, settings):
    noisy = {**board, "warnings": ["the quote ran past its card"]}
    plan = plan_of(noisy, frames, settings)
    assert "the quote ran past its card" in plan["warnings"]


def test_no_cue_style_means_no_cue_input(board, frames, settings):
    plan = plan_of(board, frames, settings, subtitle_style="")
    assert plan["subtitles"]["path"] == ""
    assert plan["argv"].count("-i") == plan["cut_count"]
    assert "mov_text" not in plan["argv"]


# -- reading the file back -------------------------------------------------


def test_a_file_that_says_what_was_asked_passes(tmp_path):
    target = tmp_path / "film.mp4"
    target.write_bytes(mp4_bytes(1280, 720, 30.0))
    verdict = assembly.verify_output(target, canvas=[1280, 720], seconds=30.0)
    assert verdict["ok"] is True, verdict["detail"]
    assert verdict["measured"]["width"] == 1280
    assert verdict["measured"]["duration_seconds"] == pytest.approx(30.0)
    assert all(check["ok"] for check in verdict["checks"])


def test_no_file_fails_the_first_check_and_says_so(tmp_path):
    verdict = assembly.verify_output(tmp_path / "nothing.mp4", canvas=[1280, 720], seconds=30.0)
    assert verdict["ok"] is False
    assert not verdict["checks"][0]["ok"]
    assert verdict["checks"][0]["detail"] == "0 B"


def test_a_png_named_mp4_is_not_a_film(tmp_path):
    target = tmp_path / "film.mp4"
    target.write_bytes(png_bytes())
    verdict = assembly.verify_output(target, canvas=CANVAS, seconds=5.0)
    assert verdict["ok"] is False
    container = next(check for check in verdict["checks"] if check["name"] == "container")
    assert container["ok"] is False and "png" in container["detail"]


def test_the_wrong_picture_size_is_quoted_in_numbers(tmp_path):
    target = tmp_path / "film.mp4"
    target.write_bytes(mp4_bytes(640, 360, 30.0))
    verdict = assembly.verify_output(target, canvas=[1280, 720], seconds=30.0)
    assert verdict["ok"] is False
    assert "640x360" in verdict["detail"] and "1280x720" in verdict["detail"]


def test_a_length_out_of_tolerance_is_a_failure_even_when_the_file_exists(tmp_path):
    target = tmp_path / "film.mp4"
    target.write_bytes(mp4_bytes(1280, 720, 12.0))
    verdict = assembly.verify_output(target, canvas=[1280, 720], seconds=30.0)
    assert verdict["ok"] is False
    assert "length" in verdict["detail"]


def test_a_header_that_will_not_say_its_length_is_not_measured(tmp_path):
    target = tmp_path / "film.mp4"
    target.write_bytes(_box(b"ftyp", b"isom" + b"\x00\x00\x02\x00") + b"\x00" * 64)
    verdict = assembly.verify_output(target, canvas=[1280, 720], seconds=30.0)
    assert verdict["ok"] is False
    assert verdict["measured"]["duration_seconds"] == 0.0


def test_tolerance_grows_one_frame_per_scene_rather_than_by_hope():
    assert assembly.duration_tolerance([{"seconds": 1}] * 4, fps=30) == pytest.approx(0.35)
    assert assembly.duration_tolerance([{"seconds": 1}] * 60, fps=30) == pytest.approx(2.0)
    assert assembly.duration_tolerance([], fps=30) == pytest.approx(0.35)


# -- writing and running ---------------------------------------------------


def test_a_dry_run_starts_nothing_and_writes_nothing(conn, board, frames, settings, tmp_path):
    before = sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*"))
    runner = working_encoder()
    result = encode(conn, board, frames, settings, apply=False, run=runner)
    assert result["applied"] is False and result["kind"] == "assembly"
    assert runner.calls == []
    assert sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*")) == before
    assert result["subtitles"]["written"] is False


def test_a_closed_route_files_the_attempt_without_a_file(conn, board, frames, settings):
    result = encode(conn, board, frames, settings, capabilities=ABSENT)
    assert result["status"] == "unavailable" and result["verified"] is False
    assert result["attempts"] == ["route-gate"]
    assert not Path(result["target"]).exists()
    row = library.get_asset_row(conn, result["asset"]["asset_id"])
    assert row["role"] == "clip" and row["status"] == "unavailable"
    assert "static FFmpeg build" in row["error"]


def test_a_refusal_still_leaves_the_cue_file_behind(conn, board, frames, settings):
    result = encode(conn, board, frames, settings, capabilities=ABSENT)
    path = Path(result["subtitles"]["path"])
    assert result["subtitles"]["written"] is True and path.is_file()
    assert path.read_text(encoding="utf-8").startswith("1\n")
    assert result["subtitles"]["cue_count"] == len(storyboard.cues(board))


def test_the_cue_row_is_registered_as_a_reviewable_asset(conn, board, frames, settings):
    result = encode(conn, board, frames, settings, capabilities=ABSENT)
    asset = result["subtitles"]["asset"]
    assert asset["kind"] == "srt" and asset["status"] == "ready"
    row = library.get_asset_row(conn, asset["asset_id"])
    assert row["role"] == "subtitles" and row["provider"] == "local-storyboard"
    assert row["rights_reviewed"] == 0, "a cue file inherits the review, it does not grant one"


def test_a_webvtt_cut_is_written_as_webvtt(conn, board, frames, settings):
    result = encode(conn, board, frames, settings, capabilities=ABSENT, subtitle_style="vtt")
    assert Path(result["subtitles"]["path"]).read_text(encoding="utf-8").startswith("WEBVTT")
    assert result["subtitles"]["asset"]["kind"] == "vtt"


def test_an_unknown_cue_style_is_refused_by_name(conn, board, settings):
    outcome = assembly.write_cues(
        conn, board, style="ass", path=Path(settings.media_root) / "x.ass", item_id=ITEM_ID
    )
    assert outcome["written"] is False and "only srt and vtt" in outcome["error"]
    assert not (Path(settings.media_root) / "x.ass").exists()


def test_a_board_with_no_cues_writes_no_file(conn, board, settings):
    outcome = assembly.write_cues(
        conn, {**board, "scenes": []}, path=Path(settings.media_root) / "empty.srt", item_id=ITEM_ID
    )
    assert outcome["written"] is False and "no cues" in outcome["error"]
    assert not (Path(settings.media_root) / "empty.srt").exists()


def test_a_cue_file_with_no_address_reports_it_rather_than_guessing(conn, board):
    outcome = assembly.write_cues(conn, board, path="", item_id=ITEM_ID)
    assert outcome["written"] is False and "no media address" in outcome["error"]


def test_writing_cues_honours_a_dry_run(conn, board, settings):
    target = Path(settings.media_root) / "planned.srt"
    outcome = assembly.write_cues(conn, board, path=target, item_id=ITEM_ID, apply=False)
    assert outcome["written"] is False and not target.exists()
    assert outcome["bytes"] > 0, "the plan still says how big it would be"


def test_a_verified_encode_is_registered_from_its_own_header(conn, board, frames, settings):
    result = encode(conn, board, frames, settings, run=working_encoder())
    assert result["status"] == "ready" and result["verified"] is True
    assert result["width"] == 1280 and result["height"] == 720
    assert result["film_seconds"] == pytest.approx(result["total_seconds"], abs=0.05)
    row = library.get_asset_row(conn, result["asset"]["asset_id"])
    assert row["role"] == "clip" and row["kind"] == "mp4" and row["status"] == "ready"
    assert row["provider"] == "local-ffmpeg" and row["licence"] == LOCAL_LICENCE
    assert row["model"] == "h264_qsv" and row["rights_reviewed"] == 0
    assert float(row["duration_seconds"]) == pytest.approx(result["total_seconds"], abs=0.05)
    assert row["bytes"] > 0 and row["sha256"]


def test_the_clip_row_records_the_recipe_that_produced_it(conn, board, frames, settings):
    result = encode(conn, board, frames, settings, run=working_encoder())
    detail = json.loads(library.get_asset_row(conn, result["asset"]["asset_id"])["detail_json"])
    assert detail["fps"] == assembly.DEFAULT_FPS
    assert detail["canvas"] == CANVAS
    assert detail["pixel_format"] == "yuv420p"
    assert detail["encoder"] == "h264_qsv" and "this machine" in detail["encoder_basis"]
    assert detail["scene_count"] == result["cut_count"]
    assert detail["subtitles"].endswith(".srt")
    assert all({"name", "ok", "detail"} <= set(check) for check in detail["checks"])


def test_the_encoder_the_command_named_is_the_encoder_the_row_records(conn, board, frames, settings):
    runner = working_encoder()
    encode(conn, board, frames, settings, run=runner)
    argv = runner.calls[0]
    row = library.get_asset_row(conn, argv[-1] and assembly.clip_identity(
        item_id=ITEM_ID, project_id=PROJECT_ID, format_id=FORMAT_ID))
    assert row["model"] == argv[argv.index("-c:v") + 1]


def test_a_zero_exit_code_with_no_file_is_still_a_failure(conn, board, frames, settings):
    result = encode(conn, board, frames, settings, run=working_encoder(writes=False))
    assert result["status"] == "failed" and result["verified"] is False
    assert result["verify"]["measured"]["exists"] is False
    assert "ffmpeg said it was done" in result["detail"]


def test_a_truncated_file_is_not_allowed_to_look_like_a_film(conn, board, frames, settings):
    def runner(argv, timeout):
        Path(argv[-1]).write_bytes(b"not even a header")
        return (0, "", "")

    result = encode(conn, board, frames, settings, run=runner)
    assert result["status"] == "failed"
    container = next(c for c in result["verify"]["checks"] if c["name"] == "container")
    assert container["ok"] is False


def test_ffmpegs_own_failure_line_is_quoted_rather_than_paraphrased(conn, board, frames, settings):
    noise = (
        "ffmpeg version 7.1 Copyright (c) 2000-2024\n"
        "configuration: --enable-gpl\n"
        "libavcodec    61.3.100\n"
        "[AVFilterGraph @ 0x1] Error initializing filter pad\n"
    )

    def runner(argv, timeout):
        return (1, "", noise)

    result = encode(conn, board, frames, settings, run=runner)
    assert result["status"] == "failed"
    assert "Error initializing filter pad" in result["detail"]
    assert "Copyright" not in result["detail"] and "libavcodec" not in result["detail"]
    assert result["exit_code"] == 1


def test_a_partial_file_is_admitted_and_marked_unusable(conn, board, frames, settings):
    result = encode(conn, board, frames, settings, run=working_encoder(640, 360))
    assert Path(result["target"]).is_file()
    assert result["status"] == "failed"
    assert any("partial file" in warning for warning in result["warnings"])
    row = library.get_asset_row(conn, result["asset"]["asset_id"])
    assert row["status"] == "failed"
    with pytest.raises(library.LibraryError):
        library.select_asset(conn, row["asset_id"], reason="wrong size")


def test_a_deferred_encode_never_starts_the_process(conn, board, frames, settings, monkeypatch):
    monkeypatch.setattr(assembly, "free_mb", lambda: 400.0)
    runner = working_encoder()
    result = encode(conn, board, frames, settings, run=runner, min_free_mb=1500)
    assert result["status"] == "deferred"
    assert result["attempts"] == ["ram-gate"]
    assert runner.calls == []
    assert "below the floor" in result["detail"]


def test_a_floor_of_zero_means_the_owner_turned_the_gate_off(conn, board, frames, settings, monkeypatch):
    monkeypatch.setattr(assembly, "free_mb", lambda: 40.0)
    result = encode(conn, board, frames, settings, min_free_mb=0, run=working_encoder())
    assert result["status"] == "ready", "an explicit 0 is not 'unset'"


def test_the_default_floor_leaves_room_for_an_encode_aswell_as_a_browser():
    assert assembly.DEFAULT_MIN_FREE_MB >= 900
    assert assembly._floor(SimpleNamespace(min_free_ram_mb=None)) == assembly.DEFAULT_MIN_FREE_MB
    assert assembly._floor(SimpleNamespace(min_free_ram_mb="nonsense")) == assembly.DEFAULT_MIN_FREE_MB


def test_a_held_lock_defers_rather_than_running_two_encodes(conn, board, frames, settings):
    holder = assembly.lock_path(settings)
    holder.parent.mkdir(parents=True, exist_ok=True)
    holder.write_text(json.dumps(locks.own_identity()), encoding="utf-8")
    runner = working_encoder()
    result = encode(conn, board, frames, settings, run=runner)
    assert result["status"] == "deferred" and runner.calls == []
    assert holder.is_file(), "the lock belongs to the other run: releasing it would be a lie"
    assert "already running" in result["detail"]


def test_the_lock_is_released_after_a_real_encode(conn, board, frames, settings):
    encode(conn, board, frames, settings, run=working_encoder())
    assert not assembly.lock_path(settings).exists()


def test_a_lock_is_not_taken_when_the_route_is_closed(conn, board, frames, settings):
    encode(conn, board, frames, settings, capabilities=ABSENT)
    assert not assembly.lock_path(settings).exists()


def test_a_refusal_cannot_downgrade_a_film_that_is_already_there(conn, board, frames, settings):
    good = encode(conn, board, frames, settings, run=working_encoder())
    assert good["status"] == "ready"
    refused = encode(conn, board, frames, settings, capabilities=ABSENT)
    assert refused["asset"] is None
    assert refused["untouched"]["status"] == "ready"
    row = library.get_asset_row(conn, good["asset"]["asset_id"])
    assert row["status"] == "ready" and Path(row["path"]).is_file()


def test_re_encoding_updates_the_same_row_rather_than_adding_one(conn, board, frames, settings):
    first = encode(conn, board, frames, settings, run=working_encoder())
    second = encode(conn, board, frames, settings, run=working_encoder())
    assert first["asset"]["asset_id"] == second["asset"]["asset_id"]
    assert second["asset"]["action"] == "updated"
    assert second["status"] == "ready"
    rows = conn.execute(
        "SELECT COUNT(*) FROM media_assets WHERE role = 'clip' AND item_id = ?", (ITEM_ID,)
    ).fetchone()[0]
    assert rows == 1


def test_assembly_files_nothing_when_it_cannot_name_the_item(board, frames, settings):
    orphan = {**board, "item_id": ""}
    result = assembly.run(None, orphan, frames, settings=settings, capabilities=caps(),
                          min_free_mb=0, run=working_encoder())
    assert result["status"] == "failed" and result["asset"] is None
    assert result["attempts"] == ["route-gate"]


def test_a_run_carries_every_key_a_plan_carries(board, frames, settings):
    plan = plan_of(board, frames, settings)
    result = assembly.run(None, board, frames, settings=settings, apply=False, capabilities=caps())
    assert set(plan) <= set(result)
    assert result["argv"] == plan["argv"]
    assert result["verified"] is False and result["asset"] is None


def test_the_cut_is_the_storyboards_even_when_a_scene_was_dropped(board, settings):
    broken = frames_report(board, settings, skip=(1,))
    plan = plan_of(board, broken, settings)
    argv = plan["argv"]
    assert argv[argv.index("-i") + 1] == broken["frames"][1]["path"]
    assert [hole["position"] for hole in plan["holes"]] == [1]


def test_measured_narration_changes_the_command(board, frames, settings):
    per_scene = {row["position"]: 6.0 for row in frames["frames"]}
    plan = plan_of(board, frames, settings, audio_seconds=per_scene)
    assert plan["timing_basis"] == "measured narration file"
    durations = timed_segments(plan["argv"])
    assert set(durations) == {6.0}


def test_a_bare_measured_total_scales_without_inventing_where_the_time_goes(board, frames, settings):
    plan = plan_of(board, frames, settings, audio_seconds=45.0)
    assert plan["timing_basis"].startswith("scaled to 45")
    assert plan["total_seconds"] == pytest.approx(45.0, abs=0.5)


def test_an_encode_of_a_real_cut_would_be_timed_for_the_whole_film(conn, board, frames, settings):
    """The durations handed to FFmpeg and the length the header is checked against are the same number."""
    runner = working_encoder()
    encode(conn, board, frames, settings, run=runner)
    argv = runner.calls[0]
    seconds = sum(timed_segments(argv))
    assert seconds == pytest.approx(assembly.plan(
        board, frames, settings=settings, capabilities=caps())["total_seconds"], abs=0.01)


# -- the report ------------------------------------------------------------


def test_the_markdown_leads_with_the_answer(board, frames, settings):
    page = assembly.render_markdown(
        assembly.plan(board, frames, settings=settings, capabilities=ABSENT)
    )
    assert "## The tool" in page and "## The cut" in page and "## The command" in page
    assert "What the owner has to do" in page
    assert "₹0.00" in page


def test_a_hole_appears_in_the_table_of_scenes(board, settings):
    broken = frames_report(board, settings, skip=(3,))
    page = assembly.render_markdown(plan_of(board, broken, settings))
    assert "**not cut**" in page and "| 3 |" in page


def test_a_verified_run_reports_what_the_file_said(conn, board, frames, settings):
    result = encode(conn, board, frames, settings, run=working_encoder())
    page = assembly.render_markdown(result)
    assert "Read back from the file" in page
    assert "1280x720 from the header" in page
    assert "Filed as" in page and "role `clip`" in page


def test_a_silent_cut_says_so_rather_than_listing_nothing(board, frames, settings):
    page = assembly.render_markdown(plan_of(board, frames, settings))
    assert "silent cut" in page


def test_the_missing_tool_is_listed_once(board, frames, settings):
    plan = assembly.plan(board, frames, settings=settings, capabilities=ABSENT)
    page = assembly.render_markdown(plan)
    assert "Still missing" in page and "ffmpeg" in page


def test_a_refusal_does_not_pretend_a_film_exists(board, frames, settings, conn):
    result = encode(conn, board, frames, settings, capabilities=ABSENT)
    page = assembly.render_markdown(result)
    assert "status: **unavailable**" in page
    assert "Read back from the file" not in page


# -- the module's own hands -------------------------------------------------


SOURCE = Path(assembly.__file__).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "needle",
    [
        "subprocess", "socket", "urllib", "requests", "http.client", "os.system", "os.popen",
        "playwright", "openai", "huggingface", "hf_hub", "API_KEY", "api_key", "curl", "wget",
        "boto3", "token",
    ],
)
def test_the_module_never_reaches_off_this_machine(needle):
    assert needle not in SOURCE, f"assembly.py mentions {needle!r}"


def test_the_only_way_out_is_an_argv_list_handed_to_the_tool_seam():
    assert "tools.run_command" in SOURCE
    assert SOURCE.count("tools.run_command(") == 1, "one call site, so one place a process can start"
    assert "subprocess" not in SOURCE, "the module cannot spawn anything of its own"


def test_the_module_never_installs_anything():
    assert "shutil" not in SOURCE and "which(" not in SOURCE


def test_every_returned_structure_costs_nothing(conn, board, frames, settings):
    assert plan_of(board, frames, settings)["cost_inr"] == 0.0
    assert encode(conn, board, frames, settings)["cost_inr"] == 0.0
    assert encode(conn, board, frames, settings, capabilities=ABSENT)["cost_inr"] == 0.0


def test_the_package_re_exports_the_assembly_surface():
    from lexbrief import video

    for name in (
        "assemble", "plan_assembly", "scene_rows", "build_command", "verify_output",
        "encoder_choice", "render_assembly_report", "AssemblyError", "write_cues",
    ):
        assert name in video.__all__ and hasattr(video, name)
    assert video.assemble is assembly.run


def test_a_real_probe_on_this_machine_is_answered_honestly(board, frames, settings):
    """Whatever this laptop has, the plan must match the measurement rather than a hope.

    The only test that is allowed to ask the machine, so it reads the untouched probe saved at import
    time. It asserts the shape of the answer, not its content: a laptop with FFmpeg and a laptop without
    both pass, and neither is allowed to report a runnable encode on a measurement it did not take.
    """
    report = REAL_CAPABILITIES(settings)
    plan = assembly.plan(board, frames, settings=settings, capabilities=report)
    assert plan["can_ffmpeg"] == bool(report["routes"]["assemble"])
    assert plan["ffmpeg"]["available"] == bool(report["ffmpeg"]["available"])
    if not report["routes"]["assemble"]:
        assert plan["runnable"] is False
        assert plan["status"] == "unavailable"
        assert "ffmpeg" in plan["reason"].lower()
        assert plan["argv"], "the command is still written out for the owner to run by hand"
        assert plan["ffmpeg"]["setup_hint"], "a refusal has to name the step that fixes it"
    else:  # pragma: no cover - only taken on a machine that has the tool
        assert plan["runnable"] is True
        assert plan["encoder"]["encoder"] in report["ffmpeg"]["encoders"]
