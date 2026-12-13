"""The promises :mod:`lexbrief.video.studio` makes — and the CLI that carries them.

Six things are tested here, because each one is a way a project store can drift away from the truth:

1. **A project is an address, not a scratch pad.** :func:`studio.project_identity` keys one item and one
   shape to one id, so a re-open lands on the same row instead of opening a second copy — and the
   preview, the manifest and the film all live where that id says, never in ``unassigned/``.
2. **The database holds state, the piece holds content.** Scenes, timings, statuses and the output path
   are stored; the words are re-read from the stored article. A board round-trips through the manifest
   without losing the card payload that ``frames`` needs.
3. **A foreign key is honoured, not papered over.** ``video_scenes.asset_id`` is stored only when
   ``media_assets`` has that row, so a frame that was never drawn reads back as "no file" rather than a
   dangling id.
4. **Each stage reports the machine's real answer.** ``apply=False`` starts nothing; no FFmpeg means a
   plan, a reason and an ``unavailable`` row — not a success; a low memory floor defers before a process
   exists; a film whose header disagrees with the plan is filed as failed.
5. **The pipeline is incremental.** A blocked board stops the walk but keeps the stages that succeeded,
   and a re-cut replaces its own project's scenes instead of accumulating them.
6. **₹0, local, and nothing published.** Every structure carries ``cost_inr == 0.0``, the module imports
   no client library and starts no process, and no stage sets a state beyond ``assembled``.

The seams are the honest ones: :func:`frames_stage` takes an injected screenshot in place of a browser,
:func:`assemble_stage` takes an injected runner in place of FFmpeg, and an autouse fixture replaces the
capability probe with "not installed" so no test depends on this laptop. What the synthetic film writes
is a real MP4 header the library's own reader parses — the verification path runs on bytes, not on a
mocked return value.
"""

from __future__ import annotations

import importlib.util
import json
import re
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

from lexbrief.creative import library
from lexbrief.storage.repo import connect
from lexbrief.video import assembly, storyboard, studio, tools


NOW = "2026-12-12T09:00:00+00:00"
ITEM_ID = "itm_studio0001"
BRIEF_ID = "brf_studio0001"
EVENT_ID = "evt_studio0001"
FORMAT_ID = "explainer-90s"
CANVAS = [1280, 720]
HEADLINE = "Supreme Court hearing on environmental penalties"

REPO_ROOT = Path(studio.__file__).resolve().parents[2]

#: The board is cut from real stored fields, so the article has to have enough of them.
LEAD = "The court examined how much industry owes when it crosses pollution limits."
HAPPENED = (
    "A bench of two judges heard argument for four hours on how a penalty is calculated. The question"
    " was what a violation cycle is worth once a plant has passed its limit, and how interest runs"
    " while a state waits for the money it is owed."
)
MATTERS = "The formula decides what the next set of cases will be ordered to pay."
POINTS = [
    "Penalties are assessed per violation cycle.",
    "States may recover interest on a delayed payment.",
    "Regulators file a compliance report each month.",
]


# -- material --------------------------------------------------------------


def png_bytes(width: int = CANVAS[0], height: int = CANVAS[1]) -> bytes:
    """A PNG header the library can measure; the pixel body is nobody's business here."""
    ihdr = struct.pack(">IIBBBBB", int(width), int(height), 8, 2, 0, 0, 0)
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

    The version-0 ``mvhd``/``tkhd`` layout FFmpeg itself writes, so the reader measures this file the way
    it measures a real encode — which is the only way "verified" can be tested at all.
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


def caps(*, available: bool = True, encoders: tuple[str, ...] = ("libx264", "aac")) -> dict:
    """A tool report in the shape :func:`lexbrief.video.tools.capabilities` returns."""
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
            "path": r"C:\tools\ffmpeg\bin\ffmpeg.exe" if available else "",
            "version": "ffmpeg version 7.1" if available else "",
            "encoders": list(encoders),
            "encoder": "libx264" if working else "",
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
        else [{"tool": "ffmpeg", "route": "assemble", "reason": "not on PATH"}],
        "encoder": "libx264" if working else "",
        "can_render": True,
        "installed_by_this_platform": False,
        "cost_inr": 0.0,
    }


ABSENT = caps(available=False)
PRESENT = caps()


# -- fixtures --------------------------------------------------------------


@pytest.fixture()
def settings(tmp_path):
    """Roots of its own and the RAM gate off; a suite must not depend on this laptop's free memory."""
    return SimpleNamespace(
        media_root=tmp_path / "media",
        data_root=tmp_path,
        reports_root=tmp_path / "reports",
        logs_root=tmp_path / "logs",
        min_free_ram_mb=0,
    )


@pytest.fixture()
def conn():
    """The real v5 schema with one stored article to make a video from.

    The insert order is forced by the foreign keys: an event, then the brief that cites it, then the
    content item that points at both.
    """
    connection = connect(":memory:")
    connection.execute(
        "INSERT INTO events (event_id, domain, title, created_at, updated_at)"
        " VALUES (?, 'courts', ?, ?, ?)",
        (EVENT_ID, HEADLINE, NOW, NOW),
    )
    connection.execute(
        "INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, headline, lead, body,"
        " what_happened, why_it_matters, key_points_json, context_json, source_count, word_count,"
        " created_at, updated_at) VALUES (?, ?, 'deepseek-r1', 'v3', 'pending', ?, ?, ?, ?, ?, ?, '{}',"
        " 3, 320, ?, ?)",
        (
            BRIEF_ID,
            EVENT_ID,
            HEADLINE,
            LEAD,
            HAPPENED,
            POINTS[0],
            MATTERS,
            json.dumps(POINTS),
            NOW,
            NOW,
        ),
    )
    connection.execute(
        "INSERT INTO content_items (item_id, kind, domain, title, slug, state, brief_id, event_id,"
        " current_version, locked, created_at, updated_at) VALUES (?, 'brief', 'courts', ?, 'studio-test',"
        " 'editing', ?, ?, 1, 0, ?, ?)",
        (ITEM_ID, HEADLINE, BRIEF_ID, EVENT_ID, NOW, NOW),
    )
    connection.commit()
    yield connection
    connection.close()


@pytest.fixture()
def project(conn, settings):
    return studio.open_project(conn, ITEM_ID, template=FORMAT_ID)


@pytest.fixture(autouse=True)
def keep_the_owners_data_folder_out_of_reach(monkeypatch, tmp_path):
    """A second guard, for the calls that forget to name their roots.

    :func:`studio.manifest_path` resolves a missing ``settings`` against the working directory, and the
    working directory of a test run is the repository. Writing four stray project folders into
    ``data/reports/video`` is worse than a red test, so the whole suite runs from its own sandbox.
    """
    monkeypatch.chdir(tmp_path)


@pytest.fixture(autouse=True)
def machine_without_ffmpeg(monkeypatch):
    """This laptop has no FFmpeg, and a test suite must not inherit whatever the machine has today.

    The patch is on the probe (:func:`lexbrief.video.tools.capabilities`) rather than on
    :func:`studio.assemble_stage`'s ``capabilities=`` argument, so an injected report still flows.
    """
    monkeypatch.setattr(tools, "capabilities", lambda *args, **kwargs: dict(ABSENT))


@pytest.fixture(autouse=True)
def browser_replaced_by_a_measurable_png(monkeypatch):
    """No test in this suite may launch a browser: it is slow, and the CI box may not have one.

    Only the browser call itself is replaced — with PNG bytes of the size the renderer asked for, which
    is what :func:`lexbrief.creative.render.render_svg` measures before it accepts a screenshot. The SVG
    composition, the media registration and every database write stay real.
    """
    from lexbrief.creative import render

    def shot(html, width, height, scale, timeout):
        ratio = int(scale) or 1
        return png_bytes(int(width) * ratio, int(height) * ratio)

    monkeypatch.setattr(render, "_chromium_shot", shot)


def board_for(conn, project, settings=None, **kwargs):
    """Cut the board and file it, with the roots passed through.

    A stage left to ``settings=None`` falls back to the relative ``data/reports``, which for a test run
    is the repository's own data folder — so this helper takes the sandbox roots wherever it can.
    """
    return studio.storyboard_stage(
        conn, project["project_id"], settings=settings, **kwargs
    )


def drawn(conn, project, settings, **kwargs):
    """The frames stage with the browser replaced by a function that returns a measurable PNG."""
    kwargs.setdefault("scale", 1.0)
    return studio.frames_stage(
        conn,
        project["project_id"],
        settings=settings,
        screenshot=lambda html, width, height, scale, timeout: png_bytes(
            int(width) * (int(scale) or 1), int(height) * (int(scale) or 1)
        ),
        **kwargs,
    )


def ffmpeg_shaped_runner(width: int | None = None, height: int | None = None):
    """A seam that behaves like FFmpeg: it writes the file at the address it was handed.

    By default the size it writes is read out of its own ``pad=`` filter and the length out of its
    ``-t`` values, so the film always agrees with the cut the module planned — including for a
    1080×1080 shape. Passing ``width``/``height`` overrides that on purpose: it is how a test makes the
    encoder produce the wrong canvas and shows the verifier noticing.
    """
    calls: list[list[str]] = []

    def runner(argv, timeout):
        calls.append(list(argv))
        joined = " ".join(str(item) for item in argv)
        match = re.search(r"pad=(\d+):(\d+)", joined)
        if width and height:
            canvas = (int(width), int(height))
        elif match:
            canvas = (int(match.group(1)), int(match.group(2)))
        else:
            canvas = (CANVAS[0], CANVAS[1])
        seconds = sum(
            float(value)
            for flag, value in zip(argv, argv[1:])
            if flag == "-t" and re.fullmatch(r"\d+(\.\d+)?", str(value))
        )
        Path(str(argv[-1])).write_bytes(mp4_bytes(*canvas, seconds or 1.0))
        return (0, "", "")

    runner.calls = calls  # type: ignore[attr-defined]
    return runner


# -- 1. a project is an address --------------------------------------------


def test_one_item_and_one_shape_is_exactly_one_project():
    first = studio.project_identity(item_id=ITEM_ID, template=FORMAT_ID)
    again = studio.project_identity(item_id=ITEM_ID, template=FORMAT_ID)
    assert first == again
    assert first.startswith("vid_")


def test_a_second_shape_for_one_item_is_a_second_project():
    wide = studio.project_identity(item_id=ITEM_ID, template="explainer-90s")
    vertical = studio.project_identity(item_id=ITEM_ID, template="shorts-45s")
    assert wide != vertical


def test_scene_rows_are_addressed_by_position_within_the_project():
    one = studio.scene_identity(project_id="vid_a", position=3)
    assert one == studio.scene_identity(project_id="vid_a", position=3)
    assert one != studio.scene_identity(project_id="vid_b", position=3)
    assert one != studio.scene_identity(project_id="vid_a", position=4)


def test_the_manifest_lives_in_the_projects_own_folder(conn, project, settings):
    path = studio.manifest_path(project["project_id"], settings=settings)
    assert path.parent.name == project["project_id"]
    assert path.name == "manifest.json"
    assert "unassigned" not in str(path)


def test_opening_files_the_minimum_row(conn, project, settings):
    stored = studio.require_project(conn, project["project_id"])
    assert stored["item_id"] == ITEM_ID
    assert stored["template"] == FORMAT_ID
    assert stored["aspect"] == "16:9"
    assert stored["status"] == "planned"
    assert stored["render_state"] == "not_attempted"
    assert stored["output_path"] in ("", None)


def test_a_dry_run_opening_writes_no_row(conn, settings):
    preview = studio.open_project(conn, ITEM_ID, template=FORMAT_ID, apply=False)
    assert preview["applied"] is False or preview.get("detail")
    assert studio.get_project(conn, preview["project_id"]) == {}
    assert conn.execute("SELECT COUNT(*) FROM video_projects").fetchone()[0] == 0


def test_re_opening_the_same_shape_does_not_duplicate(conn, project):
    again = studio.open_project(conn, ITEM_ID, template=FORMAT_ID)
    assert again["project_id"] == project["project_id"]
    assert again["action"] == "existing"
    assert conn.execute("SELECT COUNT(*) FROM video_projects").fetchone()[0] == 1


def test_a_re_open_that_changes_the_target_says_what_changed(conn, project):
    moved = studio.open_project(conn, ITEM_ID, template=FORMAT_ID, target_seconds=42.0)
    assert moved["action"] == "updated"
    assert "target_seconds" in moved["changed"]
    assert studio.require_project(conn, project["project_id"])["target_seconds"] == 42.0


def test_an_unknown_shape_is_refused_not_defaulted(conn):
    with pytest.raises(studio.VideoStudioError) as refused:
        studio.open_project(conn, ITEM_ID, template="square-cube")
    assert "square-cube" in str(refused.value)
    assert conn.execute("SELECT COUNT(*) FROM video_projects").fetchone()[0] == 0


def test_an_unknown_item_is_refused_with_a_reason(conn):
    with pytest.raises(studio.VideoStudioError) as refused:
        studio.open_project(conn, "itm_nobody")
    assert "itm_nobody" in str(refused.value)


def test_no_item_means_no_project(conn):
    with pytest.raises(studio.VideoStudioError):
        studio.open_project(conn, "")


def test_the_title_is_the_articles_own_when_none_is_given(conn, project):
    assert studio.require_project(conn, project["project_id"])["title"] == HEADLINE


def test_naming_a_project_wins_over_the_article_title(conn, settings):
    opened = studio.open_project(conn, ITEM_ID, template=FORMAT_ID, title="Cut for the feed")
    assert studio.require_project(conn, opened["project_id"])["title"] == "Cut for the feed"


def test_get_project_is_quiet_about_a_missing_row(conn):
    assert studio.get_project(conn, "vid_nope") == {}


def test_require_project_names_the_command_to_run(conn):
    with pytest.raises(studio.VideoStudioError) as refused:
        studio.require_project(conn, "vid_nope")
    assert "video.py open" in str(refused.value)


# -- 2. reading the store back ---------------------------------------------


def test_listing_reports_every_project_of_the_item(conn, project, settings):
    other = studio.open_project(conn, ITEM_ID, template="shorts-45s")
    rows = studio.list_projects(conn, item_id=ITEM_ID)
    assert {row["project_id"] for row in rows} == {project["project_id"], other["project_id"]}
    assert studio.list_projects(conn, item_id="itm_nobody") == []


def test_listing_filters_by_state_and_honours_the_limit(conn, project):
    studio.open_project(conn, ITEM_ID, template="shorts-45s")
    assert studio.list_projects(conn, status="planned") != []
    assert studio.list_projects(conn, status="assembled") == []
    assert len(studio.list_projects(conn, limit=1)) == 1


def test_a_stored_manifest_comes_back_as_data(conn, project, settings):
    board_for(conn, project)
    stored = studio.require_project(conn, project["project_id"])
    assert isinstance(stored["manifest"], dict)
    assert stored["manifest"].get("scenes")


# -- 3. update_project writes only what it is told -------------------------


def test_only_the_named_fields_move(conn, project):
    changed = studio.update_project(conn, project["project_id"], status="blocked", error="no tool")
    stored = studio.require_project(conn, project["project_id"])
    assert stored["status"] == "blocked"
    assert stored["error"] == "no tool"
    assert stored["title"] == HEADLINE
    assert stored["template"] == FORMAT_ID
    assert changed["cost_inr"] == 0.0


def test_error_none_means_dont_touch_and_empty_means_clear(conn, project):
    studio.update_project(conn, project["project_id"], error="a failure was recorded")
    assert studio.require_project(conn, project["project_id"])["error"] == "a failure was recorded"
    studio.update_project(conn, project["project_id"], engine="ffmpeg/libx264")
    assert studio.require_project(conn, project["project_id"])["error"] == "a failure was recorded"
    studio.update_project(conn, project["project_id"], error="")
    stored = studio.require_project(conn, project["project_id"])
    assert stored["error"] == ""
    assert stored["engine"] == "ffmpeg/libx264"


def test_a_dry_run_updates_nothing(conn, project):
    studio.update_project(conn, project["project_id"], status="assembled", apply=False)
    assert studio.require_project(conn, project["project_id"])["status"] == "planned"


def test_an_unknown_project_cannot_be_updated(conn):
    with pytest.raises(studio.VideoStudioError):
        studio.update_project(conn, "vid_nope", status="blocked")


def test_a_status_the_lifecycle_does_not_have_is_refused_not_stored(conn, project):
    outcome = studio.update_project(conn, project["project_id"], status="published")
    assert outcome["refused"], "the store must say it did not accept the value"
    assert "published" in outcome["detail"]
    assert studio.require_project(conn, project["project_id"])["status"] == "planned"


# -- 4. scenes: the board, filed -------------------------------------------


def test_the_board_is_filed_in_cut_order(conn, project):
    step = board_for(conn, project)
    rows = studio.read_scenes(conn, project["project_id"])
    assert len(rows) == step["scenes"] > 0
    assert [row["position"] for row in rows] == sorted(row["position"] for row in rows)
    assert all(row["scene_id"] for row in rows)
    assert all(row["project_id"] == project["project_id"] for row in rows)


def test_a_scene_row_keeps_its_text_and_its_timings(conn, project):
    step = board_for(conn, project)
    rows = studio.read_scenes(conn, project["project_id"])
    board_scenes = {int(s["position"]): s for s in step["board"]["scenes"]}
    for row in rows:
        scene = board_scenes[row["position"]]
        assert row["text"] == scene["text"]
        assert row["kind"] == scene["kind"]
        assert row["duration_seconds"] == pytest.approx(float(scene["duration_seconds"]))
        assert row["start_seconds"] == pytest.approx(float(scene["start_seconds"]))


def test_an_undrawn_frame_has_no_asset_id(conn, project):
    board_for(conn, project)
    for row in studio.read_scenes(conn, project["project_id"]):
        assert row["asset_id"] is None
        assert row["status"] == "planned"
        assert row["path"] == ""


def test_a_drawn_frame_keeps_its_asset(conn, project, settings):
    board_for(conn, project)
    drawn(conn, project, settings)
    ready = [row for row in studio.read_scenes(conn, project["project_id"]) if row["status"] == "ready"]
    assert ready, "the frames stage should have left at least one ready scene"
    for row in ready:
        assert row["asset_id"], "a ready scene must point at a media row"
        assert row["on_disk"] is True


def test_a_frame_id_with_no_media_row_is_stored_as_none_and_said_out_loud(conn, project):
    step = board_for(conn, project)
    board = step["board"]
    outcome = studio.record_scenes(
        conn,
        board,
        project_id=project["project_id"],
        statuses={1: {"status": "ready", "asset_id": "ast_not_really"}},
    )
    assert outcome["notes"], "the foreign key was honoured by dropping the id, and it must say so"
    row = [item for item in studio.read_scenes(conn, project["project_id"]) if item["position"] == 1][0]
    assert row["asset_id"] is None


def test_a_real_asset_id_survives_the_write(conn, project, settings):
    board_for(conn, project)
    step = drawn(conn, project, settings)
    first = next(
        frame for frame in step["report"]["frames"] if frame["status"] == library.STATUS_READY
    )
    outcome = studio.record_scenes(
        conn,
        studio.stored_board(conn, project["project_id"]),
        project_id=project["project_id"],
        statuses={int(first["position"]): {"status": "ready", "asset_id": first["asset_id"]}},
    )
    stored = [
        row for row in studio.read_scenes(conn, project["project_id"])
        if row["position"] == int(first["position"])
    ][0]
    assert stored["asset_id"] == first["asset_id"]
    assert outcome["ready"] >= 1


def test_re_cutting_replaces_its_own_scenes_only(conn, project):
    first = board_for(conn, project)
    again = board_for(conn, project)
    assert again["scenes"] == first["scenes"]
    rows = studio.read_scenes(conn, project["project_id"])
    assert len(rows) == first["scenes"]
    other = studio.open_project(conn, ITEM_ID, template="shorts-45s")
    board_for(conn, other)
    assert len(studio.read_scenes(conn, project["project_id"])) == first["scenes"]


def test_a_shorter_board_removes_the_positions_that_are_no_longer_there(conn, project):
    full = board_for(conn, project)
    assert full["scenes"] > 3
    step = board_for(conn, project, max_scenes=3)
    rows = studio.read_scenes(conn, project["project_id"])
    positions = [row["position"] for row in rows]
    assert positions == list(range(1, step["scenes"] + 1)), (
        "a re-cut leaves no scene behind from the longer board"
    )
    assert step["recorded"]["removed_positions"] == list(
        range(step["scenes"] + 1, full["scenes"] + 1)
    )


def test_a_dry_run_records_no_scenes(conn, project):
    board = storyboard.build(
        {"item_id": ITEM_ID, "headline": HEADLINE, "lead": LEAD, "what_happened": HAPPENED,
         "why_it_matters": MATTERS, "key_points": POINTS},
        format_id=FORMAT_ID,
        project_id=project["project_id"],
    )
    outcome = studio.record_scenes(conn, board, project_id=project["project_id"], apply=False)
    assert outcome["count"] == len(board["scenes"])
    assert studio.read_scenes(conn, project["project_id"]) == []


def test_scenes_need_a_project_to_belong_to(conn):
    with pytest.raises(studio.VideoStudioError):
        studio.record_scenes(conn, {"scenes": []}, project_id="")
    with pytest.raises(studio.VideoStudioError) as refused:
        studio.record_scenes(conn, {"scenes": []}, project_id="vid_ghost")
    assert "video.py open" in str(refused.value)


def test_read_scenes_is_empty_for_a_project_that_has_none(conn, project):
    assert studio.read_scenes(conn, project["project_id"]) == []
    assert studio.read_scenes(conn, "vid_nope") == []


# -- 5. the board, read back -----------------------------------------------


def test_the_stored_board_keeps_the_project_address(conn, project):
    board_for(conn, project)
    board = studio.stored_board(conn, project["project_id"])
    assert board["project_id"] == project["project_id"]
    assert board["item_id"] == ITEM_ID
    assert board["format_id"] == FORMAT_ID


def test_the_board_survives_the_round_trip_with_its_card_payloads(conn, project):
    cut = board_for(conn, project)
    board = studio.stored_board(conn, project["project_id"])
    original = {int(s["position"]): s for s in cut["board"]["scenes"]}
    for scene in board["scenes"]:
        source = original[int(scene["position"])]
        assert scene["text"] == source["text"]
        assert int(scene["position"]) == int(source["position"])
        assert scene.get("card") == source.get("card"), (
            "frames draws from the card payload, so the manifest must keep it"
        )


def test_the_scene_rows_override_a_stale_manifest_status(conn, project, settings):
    board_for(conn, project)
    before = studio.stored_board(conn, project["project_id"])
    assert all(scene["status"] != "ready" for scene in before["scenes"])
    drawn(conn, project, settings)
    after = studio.stored_board(conn, project["project_id"])
    assert any(scene["status"] == "ready" for scene in after["scenes"]), (
        "read_scenes is the live state and must win over what the manifest last recorded"
    )


def test_an_empty_project_rebuilds_from_the_stored_article(conn, project):
    board = studio.stored_board(conn, project["project_id"])
    assert board["scenes"], "a project with no manifest still has its article to cut from"
    assert board["project_id"] == project["project_id"]


def test_rebuild_false_refuses_instead_of_inventing_a_board(conn, project):
    """``rebuild=False`` means "only what this project actually stored", so an uncut project has
    nothing to show and says so rather than quietly re-cutting the article behind the caller's back."""
    with pytest.raises(studio.VideoStudioError) as refused:
        studio.stored_board(conn, project["project_id"], rebuild=False)
    assert "storyboard" in str(refused.value)
    board_for(conn, project)
    assert studio.stored_board(conn, project["project_id"], rebuild=False)["scenes"]


# -- 6. the manifest file --------------------------------------------------


def test_the_manifest_is_both_a_row_and_a_file(conn, project, settings):
    board_for(conn, project, settings)
    path = studio.manifest_path(project["project_id"], settings=settings)
    assert path.is_file()
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["project_id"] == project["project_id"]
    assert payload.get("scenes")
    assert studio.require_project(conn, project["project_id"])["manifest"]


def test_a_dry_run_writes_no_manifest_file(conn, project, settings):
    board = studio.stored_board(conn, project["project_id"])
    outcome = studio.write_manifest(conn, project["project_id"], board, settings=settings, apply=False)
    assert not studio.manifest_path(project["project_id"], settings=settings).exists()
    assert outcome["cost_inr"] == 0.0


def test_an_oversized_manifest_is_reported_rather_than_stored_broken(conn, project, settings):
    board = board_for(conn, project, settings)["board"]
    fat = {**board, "scenes": [{**s, "card": {"body": "x" * 90_000}} for s in board["scenes"]]}
    outcome = studio.write_manifest(
        conn, project["project_id"], {**fat, "scene_count": len(fat["scenes"])}, settings=settings
    )
    payload = json.dumps(outcome["manifest"], ensure_ascii=False)
    assert len(payload) > studio.MANIFEST_LIMIT_BYTES, "the point of the test is a manifest that will not fit"
    stored = studio.require_project(conn, project["project_id"])["manifest"]
    assert stored.get("truncated") is True, (
        "the row says it holds no board rather than claiming a cut it does not have"
    )
    assert "not stored" in stored.get("note", "")
    assert outcome["manifest_written"] is True, "the owner's file keeps the whole board; only the row is capped"


# -- 7. the stages ---------------------------------------------------------


def test_the_storyboard_stage_cuts_and_files_in_one_call(conn, project, settings):
    step = board_for(conn, project)
    assert step["stage"] == "storyboard"
    assert step["scenes"] > 0 and step["seconds"] > 0
    assert step["blocked"] == ""
    assert studio.require_project(conn, project["project_id"])["status"] == "storyboarded"
    assert studio.require_project(conn, project["project_id"])["render_state"] == "planned"


def test_a_dry_run_storyboard_writes_no_rows(conn, project, settings):
    step = board_for(conn, project, apply=False)
    assert step["scenes"] > 0, "the board is still cut, it is just not stored"
    assert studio.read_scenes(conn, project["project_id"]) == []


def test_a_scene_count_cap_is_honoured_not_argued_with(conn, project):
    step = board_for(conn, project, max_scenes=3)
    assert step["scenes"] <= 3
    assert len(studio.read_scenes(conn, project["project_id"])) == step["scenes"]


def test_a_blocked_board_says_so_and_writes_nothing(conn, project):
    step = studio.storyboard_stage(conn, project["project_id"], piece={})
    assert step["scenes"] == 0
    assert "nothing to storyboard" in step["blocked"]
    assert studio.read_scenes(conn, project["project_id"]) == []
    stored = studio.require_project(conn, project["project_id"])
    assert stored["status"] == "blocked"
    assert stored["error"] == step["blocked"]
    follow_up = studio.frames_stage(conn, project["project_id"], piece={})
    assert follow_up["skipped"] is True, "the frames stage refuses to draw on a board with no scenes"
    assert follow_up["reason"]


def test_a_blocked_board_is_readable_on_the_project_screen(conn, project):
    step = studio.storyboard_stage(conn, project["project_id"], piece={})
    stored = studio.require_project(conn, project["project_id"])
    page = studio.render_markdown(
        {"kind": "video-project", "applied": True, **stored, "project": stored}
    )
    assert "blocked" in page.lower()
    assert step["blocked"][:40] in page, "the screen repeats the stored reason, not a generic one"


def test_a_dry_run_frames_stage_draws_nothing(conn, project, settings):
    board_for(conn, project)
    step = drawn(conn, project, settings, apply=False)
    assert step["applied"] is False
    assert studio.read_scenes(conn, project["project_id"])[0]["status"] == "planned"
    assert not list(Path(settings.media_root).rglob("*.png"))


def test_the_drawn_frames_update_the_project_row(conn, project, settings):
    board_for(conn, project)
    step = drawn(conn, project, settings)
    assert step["complete"] is True
    assert step["ready"] == step["count"] > 0
    stored = studio.require_project(conn, project["project_id"])
    assert stored["status"] == "framed"
    assert "chromium" in stored["engine"] or "injected" in stored["engine"] or stored["engine"]


def test_a_failed_render_leaves_the_honest_row(conn, project, settings):
    board_for(conn, project)
    step = studio.frames_stage(
        conn,
        project["project_id"],
        settings=settings,
        screenshot=lambda html, width, height, scale, timeout: b"not a png",
        scale=1.0,
    )
    assert step["complete"] is False
    stored = studio.require_project(conn, project["project_id"])
    assert stored["status"] == "blocked"
    assert stored["error"]
    assert all(row["status"] != library.STATUS_READY for row in studio.read_scenes(conn, project["project_id"]))


def test_a_subset_render_leaves_the_other_rows_alone(conn, project, settings):
    board_for(conn, project)
    rows = studio.read_scenes(conn, project["project_id"])
    step = drawn(conn, project, settings, positions=[rows[0]["position"]])
    after = {row["position"]: row for row in studio.read_scenes(conn, project["project_id"])}
    assert after[rows[0]["position"]]["status"] == library.STATUS_READY
    untouched = [row for row in rows if row["position"] != rows[0]["position"]]
    assert all(after[row["position"]]["status"] == row["status"] for row in untouched)


def test_the_preview_lands_in_the_projects_own_folder(conn, project, settings):
    board_for(conn, project)
    drawn(conn, project, settings)
    step = studio.preview_stage(conn, project["project_id"], settings=settings)
    path = Path(step["preview"]["path"])
    assert path.is_file()
    assert path.parent.name == project["project_id"]
    assert "unassigned" not in str(path)
    html = path.read_text(encoding="utf-8")
    assert ".png" in html, "the page must point at the frames it is showing"


def test_a_dry_run_previews_without_writing(conn, project, settings):
    board_for(conn, project)
    step = studio.preview_stage(conn, project["project_id"], settings=settings, apply=False)
    assert step["preview"]["written"] is False
    assert not Path(step["preview"]["path"]).is_file()


def test_the_preview_counts_the_pictures_it_found(conn, project, settings):
    board_for(conn, project)
    step = studio.preview_stage(conn, project["project_id"], settings=settings)
    assert step["scenes"] == step["shown"] + step["missing"]
    assert step["shown"] == 0, "no frame was drawn, so an honest preview says nothing is showing"


def test_a_preview_of_drawn_frames_says_they_are_there(conn, project, settings):
    board_for(conn, project)
    drawn(conn, project, settings)
    step = studio.preview_stage(conn, project["project_id"], settings=settings)
    assert step["shown"] == step["scenes"]
    assert step["missing"] == 0


# -- 8. assembly, and the machine that has no encoder ---------------------


def test_a_dry_run_returns_the_command_and_starts_nothing(conn, project, settings):
    board_for(conn, project, settings)
    drawn(conn, project, settings)
    before = studio.require_project(conn, project["project_id"])
    step = studio.assemble_stage(conn, project["project_id"], settings=settings, apply=False)
    assert step["applied"] is False
    result = step["result"]
    assert result["argv"], "the frames exist now, so there is a command to show"
    assert result["runnable"] is False, "the autouse fixture says this machine has no FFmpeg"
    assert result["status"] == "unavailable"
    after = studio.require_project(conn, project["project_id"])
    assert (after["status"], after["render_state"]) == (
        before["status"],
        before["render_state"],
    ), "a plan writes no project state"
    assert after["output_path"] in ("", None)


def test_a_cut_whose_frames_were_never_drawn_plans_no_command(conn, project, settings):
    """Assembly draws nothing of its own, so an undrawn board has no film in it yet.

    The honest answer is an empty argv with a reason that names the stage to run, rather than a
    command that would fail on the missing inputs.
    """
    board_for(conn, project, settings)
    result = studio.assemble_stage(
        conn, project["project_id"], settings=settings, apply=False
    )["result"]
    assert result["argv"] == []
    assert len(result["holes"]) == result["scene_count"]
    assert all("no drawn frame" in hole["reason"] for hole in result["holes"])
    assert "drawn frame" in result["reason"]
    assert "frames" in result["owner_step"]


def test_no_encoder_means_no_film_a_reason_and_a_named_step(conn, project, settings):
    board_for(conn, project)
    drawn(conn, project, settings)
    calls: list = []
    step = studio.assemble_stage(
        conn,
        project["project_id"],
        settings=settings,
        capabilities=ABSENT,
        run=lambda argv, timeout: calls.append(argv) or (0, "", ""),
        min_free_mb=0,
    )
    assert calls == [], "the tool report said no; nothing may be started anyway"
    assert step["status"] == "unavailable"
    assert step["verified"] is False
    stored = studio.require_project(conn, project["project_id"])
    assert stored["render_state"] == "unavailable"
    assert "ffmpeg" in stored["error"].lower()
    assert stored["output_path"] in ("", None)
    assert not list(Path(settings.media_root).rglob("*.mp4"))


def test_a_verified_encode_becomes_the_projects_output(conn, project, settings):
    board_for(conn, project)
    drawn(conn, project, settings)
    step = studio.assemble_stage(
        conn,
        project["project_id"],
        settings=settings,
        capabilities=PRESENT,
        run=ffmpeg_shaped_runner(),
        min_free_mb=0,
    )
    assert step["verified"] is True
    assert step["asset_id"]
    stored = studio.require_project(conn, project["project_id"])
    assert stored["status"] == "assembled"
    assert stored["render_state"] == "ready"
    assert stored["engine"].startswith("ffmpeg/")
    assert Path(stored["output_path"]).is_file()
    clip = library.get_asset(conn, step["asset_id"])
    assert clip["status"] == library.STATUS_READY
    assert clip["duration_seconds"] > 0


def test_a_wrong_size_film_is_recorded_as_failed(conn, project, settings):
    board_for(conn, project)
    drawn(conn, project, settings)
    step = studio.assemble_stage(
        conn,
        project["project_id"],
        settings=settings,
        capabilities=PRESENT,
        run=ffmpeg_shaped_runner(width=320, height=240),
        min_free_mb=0,
    )
    assert step["verified"] is False
    stored = studio.require_project(conn, project["project_id"])
    assert stored["status"] == "blocked"
    assert stored["render_state"] == "failed"
    assert stored["output_path"] in ("", None), (
        "a film that disagrees with its plan is not the project's output"
    )


def test_a_low_memory_floor_defers_before_a_process_exists(conn, project, settings):
    board_for(conn, project)
    drawn(conn, project, settings)
    calls: list = []
    step = studio.assemble_stage(
        conn,
        project["project_id"],
        settings=settings,
        capabilities=PRESENT,
        run=lambda argv, timeout: calls.append(argv) or (0, "", ""),
        min_free_mb=999_999_999,
    )
    assert calls == []
    assert step["status"] == library.STATUS_DEFERRED
    assert studio.require_project(conn, project["project_id"])["status"] == "deferred"
    assert studio.require_project(conn, project["project_id"])["render_state"] == "deferred"


def test_the_frames_report_is_rebuilt_from_storage_when_nothing_was_just_drawn(conn, project, settings):
    board_for(conn, project)
    drawn(conn, project, settings)
    step = studio.assemble_stage(
        conn, project["project_id"], settings=settings, capabilities=PRESENT, apply=False
    )
    assert step["result"]["cut_count"] > 0, (
        "the stored scene rows are enough to plan an encode days after the render"
    )
    assert step["result"]["holes"] in ([], 0), "every scene has its file, so nothing is cut for want of one"


# -- 9. the plan and the walk --------------------------------------------


def test_the_plan_names_every_stage_with_its_answer(conn, project, settings):
    report = studio.plan_run(conn, project["project_id"], settings=settings)
    assert report["kind"] == "video-plan"
    assert [step["stage"] for step in report["stages"]] == list(studio.STAGES)
    assemble = next(step for step in report["stages"] if step["stage"] == "assemble")
    assert assemble["can"] is False, "the autouse fixture says this machine has no FFmpeg"
    assert assemble["owner_step"], "a stage that cannot run has to say whose step it is"
    assert report["cost_inr"] == 0.0


def test_an_unknown_stage_is_refused_by_name(conn, project):
    with pytest.raises(studio.VideoStudioError) as refused:
        studio.plan_run(conn, project["project_id"], stages=["magic"])
    assert "magic" in str(refused.value)


def test_scene_rows_without_a_manifest_are_still_a_board_the_plan_can_read(conn, project, settings):
    """A project whose manifest is missing is not a project with nothing cut.

    ``frames`` and ``assemble`` each call :func:`studio.stored_board` with its rebuild left on, so they
    re-cut from the stored article and carry on. A plan that looked only at ``manifest_json`` could not
    see that: it printed "the project has no scenes until the storyboard stage runs" over a table of
    scenes and told the owner to run a stage whose work was already filed. #69d found it from the other
    side -- the panel's run button asks this function whether to queue, so a blind plan refused presses
    the pipeline would have honoured. The fresh project in
    :func:`test_the_plan_names_every_stage_with_its_answer` is the other half: no rows, no board, and the
    plan still says so.
    """
    board = studio.storyboard_stage(
        conn, project["project_id"], settings=settings, apply=False
    )["board"]
    studio.record_scenes(conn, board, project_id=project["project_id"])
    rows = studio.read_scenes(conn, project["project_id"])
    assert rows and not studio.require_project(conn, project["project_id"])["manifest"], (
        "the premise: scene rows and no manifest, which is what an interrupted cut leaves behind"
    )

    plan = studio.plan_run(conn, project["project_id"], settings=settings)
    frames = next(step for step in plan["stages"] if step["stage"] == "frames")
    assert str(len(rows)) in frames["would"], frames["would"]
    assert "has no scenes" not in frames["would"], "the plan cannot see the rows it was given"
    assemble = next(step for step in plan["stages"] if step["stage"] == "assemble")
    assert assemble["would"] != "assemble the cut", "a board the stages can rebuild is a command too"
    assert "storyboard" not in assemble["owner_step"], assemble["owner_step"]
    # The screen the owner reads agrees with the plan, because both go through ``stored_board``.
    row = studio.status(
        conn, project["project_id"], settings=settings, capabilities=ABSENT
    )["projects"][0]
    assert row["scene_count"] == len(rows)
    assert row["next_stage"] == "frames" and "video.py frames" in row["next"]


def test_a_stage_list_outside_the_pipeline_order_still_runs_in_order(conn, project, settings):
    report = studio.run(
        conn, project["project_id"], settings=settings,
        stages=["assemble", "storyboard"], apply=False,
    )
    assert [step["stage"] for step in report["stages"]] == ["storyboard", "assemble"]


def test_the_run_walks_the_stages_and_keeps_what_succeeded(conn, project, settings):
    report = studio.run(
        conn,
        project["project_id"],
        settings=settings,
        stages=["storyboard", "frames", "preview"],
        apply=True,
        capabilities=ABSENT,
    )
    assert [step["stage"] for step in report["stages"]] == ["storyboard", "frames", "preview"]
    assert report["stopped_at"] == ""
    assert studio.read_scenes(conn, project["project_id"])
    assert Path(report["preview_path"]).is_file()
    assert studio.require_project(conn, project["project_id"])["status"] in studio.PROJECT_STATUSES


def test_a_run_without_a_runner_only_plans_the_encode(conn, project, settings):
    report = studio.run(conn, project["project_id"], settings=settings, apply=True)
    assemble = next(step for step in report["stages"] if step["stage"] == "assemble")
    assert assemble["applied"] is False
    assert Path(settings.media_root).exists() is False or not list(
        Path(settings.media_root).rglob("*.mp4")
    )


def test_a_run_with_a_runner_and_a_tool_files_a_film(conn, project, settings):
    report = studio.run(
        conn,
        project["project_id"],
        settings=settings,
        apply=True,
        capabilities=PRESENT,
        runner=ffmpeg_shaped_runner(),
        min_free_mb=0,
    )
    assert report["render_state"] == library.STATUS_READY
    assert Path(report["film"]).is_file()


def test_the_run_never_invents_a_state_beyond_its_own_lifecycle(conn, project, settings):
    studio.run(conn, project["project_id"], settings=settings, apply=True, capabilities=ABSENT)
    stored = studio.require_project(conn, project["project_id"])
    assert stored["status"] in studio.PROJECT_STATUSES
    assert stored["render_state"] in studio.RENDER_STATES


def test_a_dry_run_walks_the_stages_without_touching_the_disk(conn, project, settings):
    report = studio.run(conn, project["project_id"], settings=settings, apply=False)
    assert studio.read_scenes(conn, project["project_id"]) == []
    assert not studio.manifest_path(project["project_id"], settings=settings).exists()
    assert report["applied"] is False


# -- 10. the status screen and the next step -----------------------------


def test_the_status_of_a_planned_project_asks_for_a_storyboard(conn, project, settings):
    report = studio.status(conn, project["project_id"], settings=settings, capabilities=ABSENT)
    row = report["projects"][0]
    assert row["scene_count"] == 0
    assert row["next"].startswith("video.py storyboard --project")
    assert project["project_id"] in row["next"]
    assert row["next_stage"] == "storyboard"


def test_a_storyboarded_project_asks_for_frames(conn, project, settings):
    board_for(conn, project)
    row = studio.status(conn, project["project_id"], settings=settings, capabilities=ABSENT)["projects"][0]
    assert "video.py frames" in row["next"]
    assert row["next_stage"] == "frames"


def test_a_fully_drawn_project_asks_for_the_encode(conn, project, settings):
    board_for(conn, project)
    drawn(conn, project, settings)
    row = studio.status(conn, project["project_id"], settings=settings, capabilities=ABSENT)["projects"][0]
    assert "video.py assemble" in row["next"]
    assert row["next_stage"] == "assemble"


def test_the_stage_the_next_column_names_is_the_branch_that_wrote_the_sentence(conn, project, settings):
    """``next_stage`` is the branch :func:`studio._next_action` took, not a second reading of its text.

    A screen that offers a button for the next step has to know which stage it is, and the honest place
    to learn that is where the decision is already made. Parsing the command in the template would have
    put a second opinion about what comes next beside the one written here. So the pair is walked in
    order and checked against the state of the row each step was taken from, and the two read-only
    answers -- review a filed film, nothing pending -- name no stage at all.
    """
    seen: list[tuple[str, str]] = []
    row = studio.status(conn, project["project_id"], settings=settings, capabilities=ABSENT)["projects"][0]
    seen.append((row["next_stage"], row["next"]))
    board_for(conn, project, settings)
    row = studio.status(conn, project["project_id"], settings=settings, capabilities=ABSENT)["projects"][0]
    seen.append((row["next_stage"], row["next"]))
    drawn(conn, project, settings)
    row = studio.status(conn, project["project_id"], settings=settings, capabilities=ABSENT)["projects"][0]
    seen.append((row["next_stage"], row["next"]))
    assert [(stage, command.split()[1]) for stage, command in seen] == [
        ("storyboard", "storyboard"),
        ("frames", "frames"),
        ("assemble", "assemble"),
    ], seen
    assert all(project["project_id"] in command for _, command in seen)

    # A filed film has no stage left to run, only a review to read -- and then nothing at all.
    studio.assemble_stage(
        conn,
        project["project_id"],
        settings=settings,
        capabilities=PRESENT,
        run=ffmpeg_shaped_runner(),
        min_free_mb=0,
    )
    review = studio.require_project(conn, project["project_id"])
    assert review["status"] == "assembled", review["status"]
    studio.update_project(conn, project["project_id"], status="storyboarded")
    rewound = studio.status(
        conn, project["project_id"], settings=settings, capabilities=ABSENT
    )["projects"][0]
    assert rewound["next_stage"] == "", "a read is not a stage, so no screen may build a button from it"
    assert rewound["next"].startswith("video.py show")
    assert rewound["clip"]["status"] == library.STATUS_READY and rewound["frames_ready"] > 0, (
        "everything is filed except the project's own stamp, which is exactly the state the review "
        "sentence exists for"
    )
    studio.update_project(conn, project["project_id"], status="assembled")
    finished = studio.status(
        conn, project["project_id"], settings=settings, capabilities=ABSENT
    )["projects"][0]
    assert finished["next_stage"] == ""
    assert "nothing pending" in finished["next"], finished["next"]


def test_a_refused_encode_shows_up_as_the_error_and_the_step(conn, project, settings):
    board_for(conn, project)
    drawn(conn, project, settings)
    studio.assemble_stage(
        conn, project["project_id"], settings=settings, capabilities=ABSENT,
        run=lambda argv, timeout: (0, "", ""), min_free_mb=0,
    )
    row = studio.status(conn, project["project_id"], settings=settings, capabilities=ABSENT)["projects"][0]
    assert row["render_state"] == "unavailable"
    assert row["clip"]["status"] != library.STATUS_READY
    assert row["clip"]["on_disk"] is False
    assert row["error"]


def test_the_status_lists_projects_when_no_id_is_given(conn, project, settings):
    studio.open_project(conn, ITEM_ID, template="shorts-45s")
    report = studio.status(conn, settings=settings, capabilities=ABSENT)
    assert report["count"] == 2
    assert len(report["projects"]) == 2
    assert report["routes"]["assemble"] is False


def test_the_status_carries_the_paths_the_owner_would_ask_for(conn, project, settings):
    board_for(conn, project)
    drawn(conn, project, settings)
    row = studio.status(conn, project["project_id"], settings=settings, capabilities=ABSENT)["projects"][0]
    assert row["preview_path"].endswith("preview.html")
    assert project["project_id"] in row["preview_path"]
    assert row["subtitles"]["status"] == "none"
    assert row["frames_ready"] == row["scene_count"]


# -- 11. the readable answer --------------------------------------------


def test_each_kind_gets_its_own_screen(conn, project, settings):
    board_for(conn, project, settings)
    screens = {
        "project": studio.render_markdown(studio.open_project(conn, ITEM_ID, template="shorts-45s")),
        "status": studio.render_markdown(
            studio.status(conn, project["project_id"], settings=settings, capabilities=ABSENT)
        ),
        "plan": studio.render_markdown(studio.plan_run(conn, project["project_id"], settings=settings)),
        "run": studio.render_markdown(
            studio.run(conn, project["project_id"], settings=settings, apply=False)
        ),
    }
    assert all(text.strip() for text in screens.values())
    assert all("video" in text.lower() or "project" in text.lower() for text in screens.values())
    assert len(set(screens)) == len(screens), "four kinds must not print the same page"
    # The status screen is a standalone overview of everything, so it takes the H1; the others are one
    # answer inside a longer report and take an H2.
    assert screens["status"].startswith("# Video projects")
    assert screens["plan"].startswith("## ")
    assert screens["run"].startswith("## ")


def test_a_walk_that_reached_a_refused_encoder_does_not_say_it_finished(conn, project, settings):
    """The line a person reads after ``video.py run --apply`` on a machine with no encoder.

    An empty ``stopped_at`` means no stage refused to run — it does not mean there is a film. Reading it
    as "nowhere, it finished" would report success to the one owner who got nothing, and §28 says a
    missing tool is named, not smoothed over.
    """
    board_for(conn, project, settings)
    drawn(conn, project, settings)
    page = studio.render_markdown(
        studio.run(
            conn, project["project_id"], settings=settings, apply=False, capabilities=ABSENT
        )
    )
    assert "stopped at: assemble" in page
    assert "no film" in page
    assert "nowhere, it finished" not in page


def test_a_walk_that_cut_a_film_says_the_film_is_there(conn):
    page = studio.render_markdown(
        {
            "kind": "video-run",
            "project_id": "vid_x",
            "applied": True,
            "stages": [{"stage": "assemble", "detail": "cut", "result": {"verified": True}}],
            "assembly": {"verified": True, "status": "ready"},
            "film": "media/itm_x/vid_x.mp4",
            "render_state": "ready",
        }
    )
    assert "the cut is on disk" in page
    assert "no film" not in page


def test_a_walk_stopped_early_names_the_stage_that_stopped_it(conn):
    for report, wanted in (
        ({"kind": "video-run", "project_id": "vid_x", "stopped_at": "frames"}, "stopped at: frames"),
        (
            {"kind": "video-run", "project_id": "vid_x", "stages": [{"stage": "storyboard"}]},
            "every stage it was asked to run, ran",
        ),
    ):
        assert wanted in studio.render_markdown(report)


def test_the_scenes_report_reads_as_a_running_order(conn, project, settings):
    """``record_scenes`` is the only stage that answers with scene rows, and its screen has to show the
    order and which positions have a picture — the two things the owner checks before an encode."""
    cut = board_for(conn, project, settings)
    drawn(conn, project, settings)
    rows = studio.read_scenes(conn, project["project_id"])
    page = studio.render_markdown(
        studio.record_scenes(conn, cut["board"], project_id=project["project_id"])
    )
    assert page.startswith("## ")
    assert f"{len(rows)} scene(s)" in page
    assert "₹0.00" in page
    for row in rows:
        assert f"| {row['position']} |" in page
    assert "No scene is stored" not in page


def test_an_empty_scenes_report_says_so(conn, project):
    page = studio.render_markdown(
        studio.record_scenes(conn, {"scenes": []}, project_id=project["project_id"])
    )
    assert "No scene is stored" in page


def test_each_kind_gets_a_cost_line_and_no_credential(conn, project, settings):
    """₹0 is a claim, so every screen states it, and none of them may print a token or a path that
    belongs to someone else."""
    board_for(conn, project, settings)
    for report in (
        studio.open_project(conn, ITEM_ID, template="shorts-45s"),
        studio.status(conn, project["project_id"], settings=settings, capabilities=ABSENT),
        studio.plan_run(conn, project["project_id"], settings=settings),
        studio.run(conn, project["project_id"], settings=settings, apply=False),
    ):
        page = studio.render_markdown(report)
        assert "₹0.00" in page, report["kind"]
        assert "token" not in page.lower(), report["kind"]


def test_the_screens_cost_zero(conn, project, settings):
    board_for(conn, project)
    for report in (
        studio.status(conn, project["project_id"], settings=settings, capabilities=ABSENT),
        studio.plan_run(conn, project["project_id"], settings=settings),
        studio.run(conn, project["project_id"], settings=settings, apply=False),
    ):
        assert "₹0.00" in studio.render_markdown(report), report["kind"]


def test_an_unavailable_encode_is_reported_as_one(conn, project, settings):
    board_for(conn, project)
    drawn(conn, project, settings)
    step = studio.assemble_stage(
        conn, project["project_id"], settings=settings, capabilities=ABSENT,
        run=lambda argv, timeout: (0, "", ""), min_free_mb=0,
    )
    page = assembly.render_markdown(step["result"])
    assert "unavailable" in page.lower()
    assert step["result"]["status"] == "unavailable"


def test_an_unknown_kind_still_prints_something(conn):
    page = studio.render_markdown({"kind": "video-mystery", "project_id": "vid_x"})
    assert "video-mystery" in page


# -- 12. ₹0, local, nothing published -----------------------------------


def test_no_structure_carries_a_cost(conn, project, settings):
    board = board_for(conn, project)["board"]
    reports = [
        studio.open_project(conn, ITEM_ID, template="shorts-45s"),
        studio.record_scenes(conn, board, project_id=project["project_id"]),
        studio.write_manifest(conn, project["project_id"], board, settings=settings),
        studio.storyboard_stage(conn, project["project_id"], settings=settings),
        studio.frames_stage(conn, project["project_id"], settings=settings),
        studio.preview_stage(conn, project["project_id"], settings=settings),
        studio.assemble_stage(conn, project["project_id"], settings=settings, apply=False),
        studio.plan_run(conn, project["project_id"], settings=settings),
        studio.run(conn, project["project_id"], settings=settings, apply=False),
        studio.status(conn, project["project_id"], settings=settings, capabilities=ABSENT),
    ]
    for report in reports:
        assert report["cost_inr"] == 0.0, report.get("kind") or report.get("stage")


def test_the_module_starts_no_process_and_opens_no_socket():
    source = Path(studio.__file__).read_text(encoding="utf-8")
    for banned in ("subprocess", "socket", "urllib", "requests", "http.client", "Popen", "ollama"):
        assert banned not in source, f"studio.py must not reach the machine or the network with {banned}"


def test_the_module_never_deletes_a_file():
    source = Path(studio.__file__).read_text(encoding="utf-8")
    for banned in ("unlink(", "rmtree", "os.remove"):
        assert banned not in source, f"studio.py must leave the owner's files alone ({banned})"


# -- 13. the package surface --------------------------------------------


def test_the_package_re_exports_the_studio_surface():
    from lexbrief import video as package

    assert hasattr(package, "run_video")
    assert hasattr(package, "video_status")
    assert hasattr(package, "render_studio_report")
    assert hasattr(package, "open_project")
    assert package.run_video is studio.run
    assert package.video_status is studio.status


def test_dunder_all_is_sorted_unique_and_resolvable():
    from lexbrief import video as package

    names = package.__all__
    assert names == sorted(names)
    assert len(names) == len(set(names))
    assert [name for name in names if not hasattr(package, name)] == []


def test_the_studio_exports_are_all_public():
    assert [name for name in studio.__all__ if name.startswith("_")] == []
    assert studio.__all__ == sorted(studio.__all__)


# -- 14. the CLI contract -----------------------------------------------


@pytest.fixture(scope="module")
def cli():
    path = REPO_ROOT / "scripts" / "video.py"
    spec = importlib.util.spec_from_file_location("lexbrief_video_cli", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_cli_command_has_a_handler_and_every_handler_a_command(cli):
    parser = cli.build_parser()
    commands = {
        "tools", "formats", "list", "show", "scenes", "script", "open", "storyboard", "frames",
        "preview", "subtitles", "assemble", "plan", "run",
    }
    # ``HANDLERS`` is the dispatch table and the subparsers are the surface: a name on one list and not
    # the other is either a dead handler or a command that answers "unknown handler".
    assert set(cli.HANDLERS) == commands
    for name in sorted(commands):
        assert parser.parse_args([name]).command == name, f"{name} has no subcommand"
        assert callable(cli.HANDLERS[name])


def test_every_writing_command_defaults_to_a_dry_run(cli):
    parser = cli.build_parser()
    for command in cli.WRITING:
        assert getattr(parser.parse_args([command]), "apply", False) is False, command
        assert parser.parse_args([command, "--apply"]).apply is True, command


def test_the_cue_screen_says_where_its_times_come_from(cli):
    """A cue file is trusted to the frame, so the screen that writes it states what its times are.

    The numbers come from an assumed speaking rate rather than a recorded voice, and the pace on the
    page has to be the board's own — a hardcoded sentence would drift the first time an owner cut at a
    different rate.
    """
    board = storyboard.build({"headline": "H", "lead": "L"}, format_id="cards-60s", pace_wpm=150)
    line = cli._cue_basis(board)
    assert "150 words per minute" in line and "assumption" in line
    assert f"{storyboard.SCENE_PAD_SECONDS:g}s per scene" in line
    total = sum(float(scene["duration_seconds"]) for scene in board["scenes"])
    assert f"{round(total, 1):g}s in all" in line
    # An empty board is not an excuse for a blank line or an invented pace.
    empty = cli._cue_basis({})
    assert f"{storyboard.DEFAULT_PACE_WPM:g} words per minute" in empty and "0s in all" in empty


def test_a_walk_with_no_film_does_not_read_as_a_finished_run(cli):
    """The run screen is the last thing an owner reads before deciding the pipeline worked."""
    page = studio.render_markdown(
        {
            "kind": "video-run",
            "project_id": "vid_x",
            "applied": True,
            "stages": [],
            "assembly": {"status": "unavailable", "reason": "ffmpeg is not on PATH"},
            "render_state": "unavailable",
            "film": "",
        }
    )
    assert "stopped at: assemble — no film (unavailable)" in page


def test_the_read_only_commands_take_no_apply_flag(cli):
    parser = cli.build_parser()
    for command in ("tools", "formats", "list", "scenes", "script"):
        with pytest.raises(SystemExit):
            parser.parse_args([command, "--apply"])


def test_the_project_address_can_be_derived_from_the_item_or_the_brief(cli, conn):
    opened = studio.open_project(conn, ITEM_ID, template=FORMAT_ID)
    by_item = cli._project_id(conn, SimpleNamespace(project="", item=ITEM_ID, brief="", format=FORMAT_ID))
    by_brief = cli._project_id(conn, SimpleNamespace(project="", item="", brief=BRIEF_ID, format=FORMAT_ID))
    assert by_item == by_brief == opened["project_id"]
    assert cli._project_id(conn, SimpleNamespace(project="vid_x", item=ITEM_ID, brief="", format="")) == "vid_x"
    assert cli._project_id(conn, SimpleNamespace(project="", item="", brief="", format="")) == ""


def test_a_negative_answer_exits_non_zero(cli):
    assert cli._negative({"status": "unavailable"}) is True
    assert cli._negative({"render_state": "deferred"}) is True
    assert cli._negative({"status": "ready"}) is False
    assert cli._negative({"blocked": "no scenes"}) is True


def test_the_cli_starts_processes_only_through_the_tool_seam(cli):
    source = Path(cli.__file__).read_text(encoding="utf-8")
    assert source.count("tools.run_command(") == 1
    for banned in ("subprocess", "urllib", "requests", "Popen", "ollama"):
        assert banned not in source, f"video.py must not touch the machine or the network with {banned}"


def test_the_cli_names_its_exit_codes(cli):
    assert (cli.EXIT_OK, cli.EXIT_NO, cli.EXIT_USAGE) == (0, 1, 2)


def test_the_cli_ships_with_a_launcher_next_to_it():
    launcher = REPO_ROOT / "scripts" / "video.cmd"
    assert launcher.is_file(), "every other operator entry point has one"
    text = launcher.read_text(encoding="utf-8")
    assert "scripts\\video.py" in text
    assert "python.exe" in text
