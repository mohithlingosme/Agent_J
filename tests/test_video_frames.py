"""Scene frames, tested as the four promises :mod:`lexbrief.video.frames` makes.

The promises, in order:

* **one picture per scene, from text the board already holds** — a scene fills a card with its own
  stored line, the rest of its own narration, and only the figures or quotation the storyboard carried
  through; a chart whose numbers will not share an axis becomes a text card and says so;
* **a frame is claimed only when its file says so** — a drawn row is measured from its own bytes, a
  dry run touches no disk, and a failed attempt is a row with a status rather than a gap;
* **a machine that cannot draw is not asked N times** — the first frame that does not come out ready
  stops the batch and the rest are named ``not_attempted``;
* **the preview is a checkpoint, not a promise** — every control on the page is wired, the sources are
  relative so it opens from a file URL, and the page states that there is no audio and it cost nothing.

The browser is the injected seam from :mod:`lexbrief.creative.render`, so these hold identically on a
machine with or without Chromium, while the files, the rows and the measurements are all real.
"""

from __future__ import annotations

import json
import re
import sqlite3
import struct
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from lexbrief.creative import library
from lexbrief.creative import render as rendering
from lexbrief.creative import templates
from lexbrief.creative.studio import LOCAL_LICENCE
from lexbrief.storage.repo import connect
from lexbrief.video import frames, storyboard


NOW = "2026-12-12T09:00:00+00:00"
ITEM_ID = "itm_frames0001"
PROJECT_ID = "vid_frames"

HEADLINE = "Court clears a ₹71.7 Cr award after a two-year delay"
LEAD = (
    "A division bench refused to set aside the award, reading Section 37 of the Arbitration and "
    "Conciliation Act narrowly and dismissing the challenge inside four hearings."
)
WHY = (
    "The ruling matters because stalled awards have become the norm in infrastructure disputes. "
    "Creditors have waited years while projects stayed on the balance sheet unresolved. A fast "
    "disposal sets a timeline that future benches will be measured against."
)
RUPEES = ["Rs 71.7 Cr", "Rs 120.4 Cr", "Rs 45.2 Cr"]
MIXED = ["Rs 71.7 Cr", "369 AQI", "1,240 hearings"]
HEDGED = ["more than 100 enterprises", "about 40 districts"]


# -- material ----------------------------------------------------------------


def piece(**overrides):
    """A stored piece in the shape :func:`lexbrief.creative.studio.values_for_item` leaves behind."""
    data = {
        "item_id": ITEM_ID,
        "brief_id": "brf_frames0001",
        "headline": HEADLINE,
        "lead": LEAD,
        "what_happened": "",
        "why_it_matters": WHY,
        "body": "Body prose the storyboard may fall back on. A second sentence sits here.",
        "key_points": [
            "The bench heard the challenge in four hearings.",
            "Interest runs from the date of the award, not the ruling.",
            "The contractor had filed twice before in a different forum.",
        ],
        "caveats": ["The order is directional, not a ruling on the merits."],
        "numbers": list(RUPEES),
        "quotes": [
            {"text": "The creditor cannot be made to wait.", "speaker": "The bench"}
        ],
        "source_line": "livelegal +2 more",
    }
    data.update(overrides)
    return data


def board_for(fmt: str = "explainer-90s", *, over: dict | None = None, **build) -> dict:
    """A real storyboard for a real piece, with a project id so previews have an address."""
    build.setdefault("project_id", PROJECT_ID)
    board = storyboard.build(piece(**(over or {})), format_id=fmt, **build)
    return board


def scene(**overrides):
    """One scene as the board delivers it, minimal by design."""
    data = {
        "position": 1,
        "kind": "point",
        "text": "Interest runs from the award date.",
        "narration": "Interest runs from the award date, not the ruling.",
        "source_field": "key_points_json",
        "part": 1,
        "parts": 1,
        "start_seconds": 6.0,
        "duration_seconds": 5.2,
        "timing_basis": "estimated speaking rate",
        "asset_id": "ast_scene0001",
        "card": {},
    }
    data.update(overrides)
    return data


def png_bytes(width: int, height: int) -> bytes:
    """A PNG of exactly the pixels asked for, so the renderer's own size check can pass."""

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + b"\x10\x20\x30" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 1))
        + chunk(b"IEND", b"")
    )


def browser(*, fail_at: int = 0, payload=None):
    """A stand-in for Chromium that answers with a PNG of the size it was handed.

    ``fail_at`` is the scene number whose answer comes back as bytes that are not a PNG, which is how
    a test shows a browser dying partway through a batch.
    """
    calls: list[tuple[int, int, float]] = []

    def shot(html, width, height, scale, timeout_ms):  # noqa: ANN001 - the seam's shape
        calls.append((int(width), int(height), float(scale or 1.0)))
        if fail_at and len(calls) == fail_at:
            return b"not a png"
        ratio = float(scale or 1.0)
        build = payload or (lambda w, h: png_bytes(w, h))
        return build(int(round(width * ratio)), int(round(height * ratio)))

    shot.calls = calls  # type: ignore[attr-defined]
    return shot


# -- fixtures ----------------------------------------------------------------


@pytest.fixture()
def conn():
    connection = connect(":memory:")
    connection.execute(
        "INSERT INTO content_items (item_id, kind, domain, title, slug, state, current_version,"
        " locked, created_at, updated_at) VALUES (?, 'brief', 'courts', ?, 'award-stands',"
        " 'editing', 1, 0, ?, ?)",
        (ITEM_ID, HEADLINE, NOW, NOW),
    )
    connection.commit()
    yield connection
    connection.close()


@pytest.fixture()
def settings(tmp_path):
    """A media root of its own, and the RAM gate off: these tests are about the mapping, not this laptop.

    ``min_free_ram_mb = 0`` is the documented way to turn the floor off, so a machine that happens to
    be low on memory still runs the suite — and a test that wants the gate on sets :func:`low_memory`.
    """
    return SimpleNamespace(
        media_root=tmp_path / "media",
        data_root=tmp_path,
        reports_root=tmp_path / "reports",
        logs_root=tmp_path / "logs",
        min_free_ram_mb=0,
    )


@pytest.fixture()
def low_memory(monkeypatch, settings):
    """The host as an 8 GB machine with nothing free: the gate closes before a browser starts."""
    settings.min_free_ram_mb = 4096
    monkeypatch.setattr(rendering, "_free_mb", lambda: 300.0)
    return settings


@pytest.fixture(autouse=True)
def steady_renderer(monkeypatch):
    """The renderer facts, fixed, so the assertions are about frames and not about this machine."""
    monkeypatch.setattr(
        rendering,
        "probe",
        lambda *, settings=None: {
            "engine": "chromium-headless",
            "renderer": "local",
            "available": True,
            "playwright": True,
            "browser_dir": "chromium_headless_shell-1248",
            "browser_exe": "/fake/chrome-headless-shell.exe",
            "detail": "stubbed renderer for tests",
            "reason": "",
            "free_mb": 6000.0,
            "min_free_mb": 0,
            "cost_inr": 0.0,
            "checked_at": NOW,
        },
    )
    # A real host without the browser must not make these tests depend on it either.
    monkeypatch.setattr(rendering, "chromium_path", lambda: "/fake/chrome-headless-shell.exe")


def rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM media_assets ORDER BY role, path").fetchall()


# -- the figures a chart may honestly draw ------------------------------------


def test_figures_that_share_a_unit_become_bars():
    chart = frames.chart_rows(RUPEES)
    assert [label for label, _ in chart] == RUPEES
    assert [value for _, value in chart] == [71.7, 120.4, 45.2]


def test_figures_in_different_units_are_refused_rather_than_compared():
    assert frames.chart_rows(MIXED) == []


def test_an_estimate_is_refused_because_a_bar_states_an_exact_amount():
    assert frames.chart_rows(HEDGED) == []
    assert frames.chart_rows(["Rs 71.7 Cr", "nearly Rs 45 Cr"]) == []


def test_a_figure_that_relates_two_numbers_is_not_one_bar():
    assert frames.chart_rows(["Rs 71.7 Cr against Rs 45 Cr", "Rs 120 Cr"]) == []


def test_one_figure_is_not_a_chart():
    assert frames.chart_rows(["Rs 71.7 Cr"]) == []


def test_declared_pairs_and_mappings_go_straight_through():
    assert frames.chart_rows([("2021", 12.5), ("2024", 31.0)]) == [("2021", 12.5), ("2024", 31.0)]
    assert frames.chart_rows(
        [{"label": "Filed", "value": 40}, {"label": "Decided", "value": 12}]
    ) == [("Filed", 40.0), ("Decided", 12.0)]


def test_a_mapping_whose_value_is_prose_is_not_invented_as_a_number():
    assert frames.chart_rows([{"label": "Filed", "value": "about forty"}]) == []


def test_the_hedge_list_covers_the_words_the_briefs_actually_use():
    for hedge in ("more than", "about", "nearly", "at least", "up to"):
        assert hedge in frames.HEDGED_QUANTITY
    assert frames.chart_rows(["Rs 71.7 Cr", "Rs 120.4 Cr"]) != []


# -- from a scene to a card ---------------------------------------------------


def test_the_rest_of_the_spoken_words_are_on_the_picture():
    shown = "The bench heard the challenge in four hearings."
    body = frames.body_for_scene(scene(text=shown, narration=shown + " Interest runs from the award."))
    assert body == "Interest runs from the award."


def test_a_card_that_only_shows_its_own_line_has_no_body():
    assert frames.body_for_scene(scene(text="One line.", narration="One line.")) == ""


def test_a_dangling_clause_is_not_worth_a_second_line_of_text():
    spoken = "Interest runs from the award date."
    body = frames.body_for_scene(scene(text=spoken, narration=spoken + " And then."))
    assert body == ""


def test_a_field_running_over_two_cards_says_so_on_the_picture():
    assert frames.kicker_for_scene(scene(part=2, parts=3)) == "part 2 of 3"
    assert frames.kicker_for_scene(scene(part=1, parts=1)) == ""


def test_the_chart_scene_takes_the_chart_card_and_attributes_the_figures():
    board = board_for()
    chart = [item for item in board["scenes"] if item["kind"] == "chart"]
    assert chart, "a landscape explainer with three stored figures asks for a chart scene"
    name, slots, note = frames.drawing_for_scene(chart[0], board, piece=piece())
    assert name == "chart" and note == ""
    assert slots["numbers"] == [("Rs 71.7 Cr", 71.7), ("Rs 120.4 Cr", 120.4), ("Rs 45.2 Cr", 45.2)]
    assert slots["footnote"] == piece()["source_line"]
    assert slots["headline"] == chart[0]["text"] == "By the numbers"


def test_a_chart_whose_figures_will_not_share_an_axis_becomes_a_text_card_that_says_why():
    board = board_for(over={"numbers": MIXED})
    chart = [item for item in board["scenes"] if item["kind"] == "chart"][0]
    name, slots, note = frames.drawing_for_scene(chart, board, piece=piece(numbers=MIXED))
    assert name == "wide"  # the format's own card, not a chart
    assert "71.7" in slots["body"] and "AQI" in slots["body"]  # the figures are still shown, as words
    assert "do not share a unit" in note


def test_an_empty_quote_is_drawn_as_words_rather_than_empty_quotation_marks():
    board = board_for()
    hollow = scene(kind="quote", text="", narration="", card={"quote": "", "attribution": ""},
                   source_field="context_json.quotes")
    name, slots, note = frames.drawing_for_scene(hollow, board, piece=piece())
    assert name == "wide"
    assert "no words in it" in note
    assert not any("quote" in key for key in slots)


def test_the_quote_card_carries_the_words_as_spoken_and_who_said_them():
    board = board_for()
    quote = [item for item in board["scenes"] if item["kind"] == "quote"][0]
    name, slots, note = frames.drawing_for_scene(quote, board, piece=piece())
    assert name == "quote" and note == ""
    assert slots["quote"] == "The creditor cannot be made to wait."
    assert slots["attribution"] == "The bench"


def test_an_ordinary_scene_keeps_the_card_its_format_declared():
    board = board_for("shorts-45s")
    name, _, _ = frames.drawing_for_scene(scene(kind="point"), board)
    assert name == "story"


def test_the_frame_is_the_formats_size_even_when_the_card_is_not():
    """A square chart inside a landscape film is placed on the film's canvas, not its own."""
    board = board_for()
    chart = [item for item in board["scenes"] if item["kind"] == "chart"][0]
    assert frames.canvas_for_scene(chart, board) == [1280, 720]
    assert frames.template_for_scene(chart, board) == "chart"
    frame = frames.frame_document(chart, board=board, piece=piece())
    assert frame["canvas"] == [1280, 720] and frame["template"] == "chart"
    assert frame["placement"]["mode"] == "fit"


def test_a_scene_that_declares_a_size_of_its_own_is_told_to_be_the_format():
    assert frames.canvas_for_scene(scene(size=[1080, 1920]), board_for()) == [1080, 1920]
    assert frames.canvas_for_scene(scene(size=[]), {"format_id": "cards-60s"}) == [1080, 1080]


def test_every_slot_of_every_scene_comes_from_text_the_board_holds():
    """The rule that a frame never gains a word: each slot must appear in a stored scene field."""
    board = board_for()
    stored = json.dumps(piece(), ensure_ascii=False) + json.dumps(
        {key: item.get(key) for key in ("text", "narration", "card") for item in board["scenes"]},
        ensure_ascii=False,
    )
    for item in board["scenes"]:
        name, slots, _ = frames.drawing_for_scene(item, board, piece=piece())
        for key, value in slots.items():
            if key == "footer":
                continue
            for word in re.findall(r"[A-Za-z]{6,}", str(value)):
                assert word.lower() in stored.lower(), (
                    f"scene {item['position']} slot '{key}' introduces '{word}'"
                )


# -- placing a card on a frame -------------------------------------------------


def test_a_card_the_size_of_the_frame_is_used_exactly_as_it_was_drawn():
    card = templates.card({"headline": "Award stands"}, template_name="square")
    placed = frames.place(card, canvas=[1080, 1080])
    assert placed["mode"] == "exact"
    assert placed["svg"] == card.svg
    assert placed["letterbox"] == 0.0 and placed["scale"] == 1.0
    assert placed["box"] == [0, 0, 1080, 1080]


def test_a_square_card_in_a_landscape_frame_is_scaled_not_stretched():
    card = templates.card({"headline": "By the numbers", "numbers": [("2021", 4), ("2024", 9)]},
                          template_name="chart")
    placed = frames.place(card, canvas=[1280, 720])
    assert placed["mode"] == "fit"
    assert placed["card"] == [1080, 1080]
    assert placed["scale"] == pytest.approx(720 / 1080, abs=1e-3)
    assert placed["box"] == [280, 0, 720, 720]
    assert placed["letterbox"] == pytest.approx(0.4375, abs=1e-3)


def test_the_nested_card_keeps_its_own_viewbox_so_its_measured_line_breaks_survive():
    card = templates.card({"headline": "By the numbers", "numbers": [("2021", 4), ("2024", 9)]},
                          template_name="chart")
    placed = frames.place(card, canvas=[1280, 720])
    outer = placed["svg"]
    assert outer.startswith('<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720"')
    assert 'viewBox="0 0 1280 720"' in outer  # the frame
    assert 'viewBox="0 0 1080 1080"' in outer  # the card, untouched
    assert 'x="280" y="0"' in outer
    assert ' width="720"' in outer and ' height="720"' in outer


def test_the_background_of_the_frame_is_the_palettes_own_so_a_letterbox_is_not_white():
    card = templates.card({"headline": "By the numbers", "numbers": [("2021", 4), ("2024", 9)]},
                          template_name="chart")
    placed = frames.place(card, canvas=[1280, 720], palette_name="slate")
    assert f'fill="{templates.PALETTES["slate"].background}"' in placed["svg"]


def test_a_card_that_declares_no_size_of_its_own_is_refused():
    impossible = SimpleNamespace(width=0, height=0, svg="<svg/>", template="mystery")
    with pytest.raises(frames.FramesError, match="impossible size"):
        frames.place(impossible, canvas=[1280, 720])


# -- the plan ------------------------------------------------------------------


def test_a_plan_names_every_frame_without_touching_the_disk_or_the_browser(settings):
    report = frames.plan(board_for(), piece=piece(), settings=settings)
    assert report["kind"] == "frames-plan" and report["applied"] is False
    assert report["frames"] and report["planned"] == len(report["frames"])
    assert report["canvas"] == [1280, 720]
    assert all(frame["svg"].startswith("<svg") for frame in report["frames"])
    assert all(frame["path"].endswith(".png") for frame in report["frames"])
    assert not settings.media_root.exists()
    assert report["ready"] == 0 and report["complete"] is False
    assert report["cost_inr"] == 0.0 and report["renderer"]["cost_inr"] == 0.0


def test_the_plan_is_the_same_plan_twice_because_a_redraw_reuses_the_row(settings):
    board = board_for()
    first = frames.plan(board, piece=piece(), settings=settings)
    second = frames.plan(board, piece=piece(), settings=settings)
    assert [f["asset_id"] for f in first["frames"]] == [f["asset_id"] for f in second["frames"]]
    assert [f["svg"] for f in first["frames"]] == [f["svg"] for f in second["frames"]]
    assert [f["asset_id"] for f in first["frames"]] == [s["asset_id"] for s in board["scenes"]]


def test_the_scale_multiplies_the_pixels_and_leaves_the_canvas_alone(settings):
    report = frames.plan(board_for(), piece=piece(), settings=settings, scale=2.0)
    assert report["scale"] == 2.0
    assert report["canvas"] == [1280, 720]
    assert report["frames"][0]["pixels"] == [2560, 1440]


def test_a_blocked_board_is_reported_with_its_reason_instead_of_drawn(settings):
    hollow = storyboard.build({"headline": "", "lead": ""}, format_id="explainer-90s")
    assert hollow.get("blocked"), "a piece with nothing stored should block its own board"
    report = frames.plan(hollow, piece={}, settings=settings)
    assert report["blocked"] is True and report["frames"] == []
    assert any("blocked" in note for note in report["warnings"])
    assert report["can_draw"] is True  # the machine can draw; there is simply nothing to draw
    assert not settings.media_root.exists()


def test_a_scene_with_nothing_stored_is_reported_as_a_hole_not_a_card(settings):
    board = board_for()
    board["scenes"].append(scene(position=99, kind="point", text="", narration="",
                                 asset_id="ast_hollow", source_field="key_points_json"))
    report = frames.plan(board, piece=piece(), settings=settings)
    hole = [f for f in report["frames"] if f["position"] == 99][0]
    assert hole["status"] == "empty" and hole["svg"] == ""
    assert "key_points_json" in hole["error"]
    assert report["empty"] == 1
    assert any("nothing stored to show" in note for note in report["warnings"])


def test_a_degraded_chart_reaches_the_warnings_an_owner_reads(settings):
    report = frames.plan(board_for(over={"numbers": MIXED}), piece=piece(numbers=MIXED),
                         settings=settings)
    assert any("do not share a unit" in note for note in report["warnings"])


def test_a_frame_reports_what_the_card_used_had_room_for_and_measured(settings):
    """Nothing about the card is hidden from the report: the point of a plan is to read the edit."""
    board = board_for()
    report = frames.plan(board, piece=piece(), settings=settings)
    for frame in report["frames"]:
        assert set(frame["used"]) <= {"kicker", "headline", "body", "footer", "numbers", "footnote",
                                      "quote", "attribution"}
        assert frame["fit"], f"scene {frame['position']} reports no measurement of its own text"
        assert frame["caption"] == " ".join(str(board["scenes"][frame["position"] - 1]["narration"])
                                            .split())  # verbatim, never summarised
        assert frame["alt"] and frame["cost_inr"] == 0.0


# -- drawing -------------------------------------------------------------------


def test_each_frame_lands_on_disk_as_a_row_measured_from_its_own_bytes(conn, settings):
    shot = browser()
    report = frames.draw(conn, board_for(), piece=piece(), settings=settings, screenshot=shot,
                         now=NOW)
    assert report["kind"] == "frames" and report["applied"] is True
    assert report["complete"] is True
    assert report["ready"] == len(report["frames"]) > 0
    assert len(shot.calls) == report["ready"]
    assert {(w, h) for w, h, _ in shot.calls} == {(1280, 720)}

    drawn = [row for row in rows(conn) if row["role"] == "scene"]
    assert len(drawn) == report["ready"]
    by_id = {row["asset_id"]: row for row in drawn}
    assert len(by_id) == len(drawn), "one row per scene, whatever the sort order"
    for frame in report["frames"]:
        assert frame["status"] == "ready"
        row = by_id[frame["asset_id"]]
        assert row["asset_id"] == frame["asset_id"] == frame["scene_id"]
        assert Path(row["path"]).is_file()
        assert (row["width"], row["height"]) == (1280, 720) == tuple(frame["canvas"])
        assert row["kind"] == "png" and row["bytes"] > 0
        assert row["status"] == "ready" and row["selected"] == 0
        assert report["bytes"] == sum(int(r["bytes"]) for r in drawn)


def test_a_frame_is_registered_to_the_local_engine_with_the_houses_licence(conn, settings):
    frames.draw(conn, board_for(), piece=piece(), settings=settings, screenshot=browser(), now=NOW)
    drawn = [row for row in rows(conn) if row["role"] == "scene"]
    assert drawn
    for row in drawn:
        assert row["provider"] == "local-graphics"
        assert row["licence"] == LOCAL_LICENCE
        assert row["rights_reviewed"] == 0  # original work, but the owner has not reviewed it yet
        assert row["item_id"] == ITEM_ID
        assert row["model"] in {tpl.id for tpl in templates.TEMPLATES}


def test_the_detail_holds_everything_assembly_will_need(conn, settings):
    board = board_for()
    report = frames.draw(conn, board, piece=piece(), settings=settings, screenshot=browser(), now=NOW)
    by_id = {row["asset_id"]: row for row in rows(conn) if row["role"] == "scene"}
    for frame in report["frames"]:
        row = by_id[frame["asset_id"]]
        detail = json.loads(row["detail_json"])
        for key in ("position", "scene_kind", "source_field", "start_seconds", "timing_basis",
                    "placement", "template", "palette", "alt", "engine", "seconds", "scale",
                    "project_id", "format_id", "used", "omitted", "fit"):
            assert key in detail, f"assembly needs detail['{key}'] and the row does not carry it"
        assert detail["project_id"] == PROJECT_ID and detail["format_id"] == "explainer-90s"
        assert detail["placement"]["mode"] in ("exact", "fit")
        assert detail["placement"]["box"] and detail["engine"] == "injected"
        # The scene's own length is the one number assembly cannot do without, and the library keeps
        # it in its column rather than only in the JSON, where a query could not reach it.
        assert float(row["duration_seconds"]) > 0
        assert float(row["duration_seconds"]) == pytest.approx(frame["duration_seconds"])


def test_the_batch_stops_at_the_first_frame_that_does_not_come_out(conn, settings):
    board = board_for()
    report = frames.draw(conn, board, piece=piece(), settings=settings, screenshot=browser(fail_at=2),
                         now=NOW)
    assert report["complete"] is False
    assert report["ready"] == 1
    assert report["stopped_at"]["position"] == report["frames"][1]["position"]
    assert report["stopped_at"]["status"] == "failed"
    assert report["not_attempted"] == len(report["frames"]) - 2
    tail = [f for f in report["frames"][2:]]
    assert all(f["status"] == "not_attempted" for f in tail)
    assert all("the batch stopped at scene" in f["error"] for f in tail)
    # The failure is filed rather than hidden, and the scenes after it are not filed at all.
    filed = [row for row in rows(conn) if row["role"] == "scene"]
    assert len(filed) == 2
    assert sorted(row["status"] for row in filed) == ["failed", "ready"]
    assert not any(Path(f["path"]).exists() for f in tail)


def test_a_machine_that_cannot_afford_a_browser_defers_the_batch_once(conn, low_memory):
    report = frames.draw(conn, board_for(), piece=piece(), settings=low_memory,
                         screenshot=browser(), now=NOW)
    assert report["ready"] == 0 and report["complete"] is False
    assert report["deferred"] == 1 and report["not_attempted"] == len(report["frames"]) - 1
    assert "floor" in report["stopped_at"]["detail"] or "MB" in report["stopped_at"]["detail"]
    assert [row["status"] for row in rows(conn)] == ["deferred"]
    assert not any(Path(f["path"]).exists() for f in report["frames"] if f["status"] != "deferred")


def test_a_dry_run_writes_no_file_and_no_row(conn, settings):
    report = frames.draw(conn, board_for(), piece=piece(), settings=settings,
                         screenshot=browser(), apply=False, now=NOW)
    assert report["applied"] is False
    assert report["planned"] == len(report["frames"])
    assert report["ready"] == 0
    assert all(frame["path"].endswith(".png") for frame in report["frames"])
    assert rows(conn) == []
    assert not settings.media_root.exists()
    assert not (settings.reports_root / "video").exists()


def test_only_the_named_scenes_are_redone(conn, settings):
    board = board_for()
    positions = [board["scenes"][0]["position"], board["scenes"][2]["position"]]
    shot = browser()
    report = frames.draw(conn, board, piece=piece(), settings=settings, positions=positions,
                         screenshot=shot, now=NOW)
    assert report["ready"] == len(positions) == len(shot.calls)
    assert report["not_requested"] == len(report["frames"]) - len(positions)
    assert all(f["status"] == "not_requested" for f in report["frames"]
               if f["position"] not in positions)
    assert len([row for row in rows(conn) if row["role"] == "scene"]) == len(positions)


def test_each_landed_frame_is_filed_as_it_lands(conn, settings):
    """A batch that stops halfway leaves the rows for the pictures that really exist, and only those.

    This is the opposite of one transaction around the whole draw: a PNG on disk with no row would be
    the media library missing a file it is meant to own, and a row with no PNG behind it would be the
    kind of claim §28 refuses.
    """
    report = frames.draw(conn, board_for(), piece=piece(), settings=settings,
                         screenshot=browser(fail_at=3), now=NOW)
    assert report["ready"] == 2
    filed = [row for row in rows(conn) if row["role"] == "scene"]
    assert {row["asset_id"] for row in filed} == {f["asset_id"] for f in report["frames"]
                                                 if f["status"] in ("ready", "failed")}
    assert {row["status"] for row in filed} == {"ready", "failed"}
    assert report["not_attempted"] == len(report["frames"]) - 3
    assert all(row["path"] and Path(row["path"]).is_file()
               for row in filed if row["status"] == "ready")
    assert all(row["path"] and not Path(row["path"]).exists()
               for row in filed if row["status"] == "failed")


def test_a_redraw_files_against_the_same_row_rather_than_adding_a_second_one(conn, settings):
    board = board_for()
    frames.draw(conn, board, piece=piece(), settings=settings, screenshot=browser(), now=NOW)
    first = {row["asset_id"] for row in rows(conn) if row["role"] == "scene"}
    second = frames.draw(conn, board, piece=piece(), settings=settings, screenshot=browser(), now=NOW)
    again = {row["asset_id"] for row in rows(conn) if row["role"] == "scene"}
    assert again == first == {f["asset_id"] for f in second["frames"]}
    assert len([row for row in rows(conn) if row["role"] == "scene"]) == second["ready"]


def test_a_scene_with_nothing_to_show_stays_a_hole_after_a_real_draw(conn, settings):
    board = board_for()
    board["scenes"].append(scene(position=99, kind="point", text="", narration="",
                                 asset_id="ast_hollow"))
    report = frames.draw(conn, board, piece=piece(), settings=settings, screenshot=browser(), now=NOW)
    hole = [f for f in report["frames"] if f["position"] == 99][0]
    assert hole["status"] == "empty" and hole.get("asset") is None
    assert report["ready"] == len(report["frames"]) - 1
    # The film is complete as a set of pictures; the hole is listed, and it is not counted as drawn.
    assert report["complete"] is True
    assert len([row for row in rows(conn) if row["role"] == "scene"]) == report["ready"]


def test_a_board_with_no_item_id_cannot_be_given_an_address(conn, settings):
    board = board_for()
    board["item_id"] = ""
    report = frames.draw(conn, board, piece=piece(), settings=settings, screenshot=browser(), now=NOW)
    assert report["ready"] == 0
    assert report["stopped_at"]["status"] == "failed"
    assert "no media address" in report["frames"][0]["error"]
    assert rows(conn) == []


# -- the preview ---------------------------------------------------------------


@pytest.fixture()
def drawn(conn, settings):
    """A board drawn for real, with one scene deliberately left without a picture."""
    board = board_for()
    board["scenes"].append(scene(position=99, kind="point", text="", narration="",
                                 asset_id="ast_hollow"))
    report = frames.draw(conn, board, piece=piece(), settings=settings, screenshot=browser(), now=NOW)
    return board, report


def test_every_control_the_page_promises_is_there_and_wired(drawn, settings):
    board, report = drawn
    html_text = frames.preview_document(report, board=board, base_dir=".")
    for element in ("id=\"frame\"", "id=\"badge\"", "id=\"caption\"", "id=\"time\"", "id=\"bar\"",
                    "id=\"play\"", "id=\"restart\"", "id=\"prev\"", "id=\"next\"", "id=\"scenes\"",
                    "id=\"storyboard-data\""):
        assert element in html_text, f"the preview promises {element} and does not ship it"
    # Each control has a listener, and each scene row is clickable.
    for handler in ("getElementById('play')", "getElementById('restart')", "getElementById('prev')",
                    "getElementById('next')"):
        assert handler in html_text
    assert "addEventListener" in html_text and "keydown" in html_text
    listing = re.search(r'<ol id="scenes">(.*?)</ol>', html_text, re.S).group(1)
    assert listing.count("<li>") == len(report["frames"])


def test_the_scene_data_the_controls_read_is_the_boards_own(drawn):
    board, report = drawn
    html_text = frames.preview_document(report, board=board, base_dir=".")
    payload = json.loads(re.search(
        r'<script type="application/json" id="storyboard-data">(.*?)</script>', html_text, re.S
    ).group(1).replace("<\\/", "</"))
    assert [s["position"] for s in payload["scenes"]] == [f["position"] for f in report["frames"]]
    assert all(s["duration_seconds"] > 0 for s in payload["scenes"])
    assert payload["scenes"][-1]["status"] == "empty"
    # The page's own timeline holds every scene, holes included; the report's length is the film's,
    # which is what assembly will encode once a scene with nothing to show is cut.
    assert payload["total_seconds"] == pytest.approx(
        sum(s["duration_seconds"] for s in payload["scenes"])
    )
    assert report["total_seconds"] == pytest.approx(
        sum(f["duration_seconds"] for f in report["frames"] if f["status"] != "empty")
    )


def test_the_image_sources_are_relative_so_the_page_opens_from_a_file_url(drawn, settings):
    board, report = drawn
    target = frames.default_preview_path(PROJECT_ID, settings=settings)
    out = frames.preview(report, board=board, settings=settings)
    assert out["written"] is True and Path(out["path"]) == target
    assert target.is_file() and target.stat().st_size == out["bytes"]
    html_text = target.read_text(encoding="utf-8")
    sources = re.findall(r'"path": "([^"]+)"', html_text)
    drawn_sources = [src for src in sources if src]
    assert len(drawn_sources) == out["shown"] == report["ready"]
    for src in drawn_sources:
        assert not src.startswith("/") and ":\\" not in src and not src.startswith("\\")
        assert (target.parent / src).resolve().is_file(), f"{src} does not resolve from the page"


def test_the_page_says_there_is_no_audio_and_that_it_cost_nothing(drawn, settings):
    board, report = drawn
    html_text = frames.preview_document(report, board=board, base_dir=".")
    assert "There is no audio in this page" in html_text
    assert str(board["pace_wpm"]) in html_text
    assert "Cost ₹0.00" in html_text and "₹0.00" in html_text
    assert "estimated speaking rate" in html_text


def test_a_scene_without_a_picture_is_named_instead_of_blacked_out(drawn, settings):
    board, report = drawn
    html_text = frames.preview_document(report, board=board, base_dir=".")
    assert "have no picture yet" in html_text
    assert "nothing stored to show" in html_text
    payload = json.loads(re.search(
        r'id="storyboard-data">(.*?)</script>', html_text, re.S
    ).group(1).replace("<\\/", "</"))
    hollow = payload["scenes"][-1]
    assert hollow["path"] == "" and hollow["error"]


def test_a_drawn_scene_is_not_also_labelled_a_failure(drawn):
    """The payload is what the player reads, and it is read by a person deciding whether to encode.

    A frame that exists has nothing to apologise for: stamping the default complaint on every ready
    scene made a complete board look like ten failures to anyone who opened the data instead of the
    picture, and the row list would repeat it.
    """
    board, report = drawn
    html_text = frames.preview_document(report, board=board, base_dir=".")
    payload = json.loads(re.search(
        r'id="storyboard-data">(.*?)</script>', html_text, re.S
    ).group(1).replace("<\\/", "</"))
    ready = [s for s in payload["scenes"] if s["path"]]
    assert len(ready) == report["ready"] >= 1
    assert [s["error"] for s in ready] == ["" for _ in ready]
    assert "this scene was not drawn" not in json.dumps(ready)
    # Only the hole complains, and it complains about itself.
    assert [s["error"] for s in payload["scenes"] if not s["path"]] == [
        "nothing stored in 'key_points_json' to show"
    ]


def test_stepping_to_a_scene_moves_the_players_clock_with_it(drawn):
    """Play resumes where the owner is looking, not where the page's wall clock happens to have reached.

    The player measures film time as ``performance.now() - anchor``, so a hand move that does not move the
    anchor makes the readout jump forward by however long the owner spent reading the scene they stepped
    to. One function owns the clock, and every way of moving calls it.
    """
    board, report = drawn
    html_text = frames.preview_document(report, board=board, base_dir=".")
    body = html_text.rsplit("<script>", 1)[1]
    step = re.search(r"function stepTo\(i\)[^}]*\}", body).group(0)
    assert "seek(i)" in step and "show(i)" in step, "a hand move must re-anchor before it paints"
    assert body.count("anchor = performance.now()") == 1, "only seek() may move the clock"
    assert "addEventListener('click', () => stepTo(n))" in body, "a scene row goes through the same door"
    assert "seek(0);\nshow(0);" in body, "the page opens on scene 1 with the clock on scene 1"
    assert "function seek(i)" in body and "start_seconds" in re.search(
        r"function seek\(i\)[^}]*\}", body).group(0)


def test_the_plan_warnings_are_carried_into_the_page_the_owner_reads(drawn, settings):
    board, report = drawn
    report["warnings"].append("scene 3 was cut at the 60s target of 'cards-60s'")
    html_text = frames.preview_document(report, board=board, base_dir=".")
    assert "scene 3 was cut at the 60s target" in html_text


def test_a_caption_cannot_close_the_script_tag_or_become_a_tag(settings):
    board = board_for()
    board["scenes"][0]["narration"] = "</script><script>alert(1)</script> said the bench"
    board["scenes"][0]["text"] = "</script><b>bold</b>"
    report = frames.plan(board, piece=piece(), settings=settings)
    html_text = frames.preview_document(report, board=board, base_dir=".")
    assert "</script><script>alert" not in html_text
    assert "<\\/script>" in html_text  # the JSON keeps the tag inert
    outside = html_text.split('<script type="application/json"')[0]
    assert "&lt;/script&gt;&lt;script&gt;alert(1)" in outside  # shown as words, not as markup
    assert "<b>bold</b>" not in html_text


def test_apply_false_composes_the_page_without_writing_it(drawn, settings):
    board, report = drawn
    out = frames.preview(report, board=board, settings=settings, apply=False)
    assert out["written"] is False and out["scenes"] == len(report["frames"])
    assert out["shown"] == report["ready"]
    assert "apply=False" in out["detail"]
    assert not frames.default_preview_path(PROJECT_ID, settings=settings).exists()


def test_an_unwritable_target_is_reported_as_one_and_not_as_a_success(conn, settings):
    report = frames.plan(board_for(), piece=piece(), settings=settings)
    block = settings.data_root / "blocker"
    block.write_text("not a directory", encoding="utf-8")
    out = frames.preview(report, path=block / "preview.html", settings=settings)
    assert out["written"] is False and "could not write" in out["error"]


def test_a_preview_belongs_to_its_project_and_not_to_the_media_root(settings):
    assert frames.default_preview_path(PROJECT_ID, settings=settings) == (
        settings.reports_root / "video" / PROJECT_ID / "preview.html"
    )
    assert "unassigned" in str(frames.default_preview_path("", settings=settings))
    traversal = frames.default_preview_path("../../etc/passwd", settings=settings)
    assert traversal.parent.parent == settings.reports_root / "video"
    assert ".." not in traversal.parts
    # A preview is a working artifact, not a library asset: it must not land under the media root,
    # where the media library would report it as an untracked file.
    assert "media" not in traversal.parts


def test_a_blocked_board_still_gets_a_page_that_explains_itself(settings):
    hollow = storyboard.build({"headline": "", "lead": ""}, format_id="cards-60s")
    report = frames.plan(hollow, piece={}, settings=settings)
    html_text = frames.preview_document(report, board=hollow, base_dir=".")
    assert "storyboard is blocked" in html_text
    assert 'id="play"' in html_text  # the controls exist even with nothing to play
    assert json.loads(re.search(r'id="storyboard-data">(.*?)</script>', html_text, re.S)
                      .group(1).replace("<\\/", "</"))["scenes"] == []


# -- the report as readable text -----------------------------------------------


def test_the_markdown_names_the_renderer_the_holes_and_the_cost(drawn):
    board, report = drawn
    report["renderer"]["available"] = False
    report["renderer"]["reason"] = "no local browser could be found on this machine"
    text = frames.render_markdown(report)
    assert "no local browser could be found" in text, "an unavailable renderer is named, not hidden"
    assert "nothing to show" in text, "a scene with no picture has to read as a hole"
    assert "cost: ₹0.00" in text and "bytes on disk" in text
    for frame in report["frames"]:
        assert f"{frame['position']}." in text
        assert frame["kind"] in text
    assert "drawn" in text.splitlines()[6]


def test_the_markdown_of_a_ready_batch_names_the_real_renderer(drawn):
    board, report = drawn
    text = frames.render_markdown(report)
    assert "chromium-headless" in text and "/fake/chrome-headless-shell.exe" in text
    assert f"item: {ITEM_ID}" in text and f"project: {PROJECT_ID}" in text


def test_a_dry_run_reads_as_a_dry_run(settings):
    text = frames.render_markdown(frames.plan(board_for(), piece=piece(), settings=settings))
    assert "no (dry run)" in text
    assert "planned" in text


def test_a_refused_chart_appears_in_the_markdown_as_a_refusal(settings):
    report = frames.plan(board_for(over={"numbers": MIXED}), piece=piece(numbers=MIXED),
                         settings=settings)
    text = frames.render_markdown(report)
    assert "drawn as `wide` instead" in text
    assert "do not share a unit" in text


# -- the guards ----------------------------------------------------------------


def test_nothing_in_this_module_opens_a_socket_a_shell_or_a_paid_endpoint():
    source = Path(str(frames.__file__)).read_text(encoding="utf-8")
    for needle in ("import subprocess", "import socket", "import urllib", "import requests",
                   "http.client", "os.system", "os.popen", "playwright", "openai", "hf_hub",
                   "huggingface_hub", "API_KEY", "token"):
        assert needle not in source, f"frames.py must not reach for {needle}"
    assert "cost_inr" in source


def test_the_frames_api_is_reachable_through_the_package():
    import lexbrief.video as video

    for name in ("plan_frames", "draw_frames", "write_preview", "render_frames_report",
                 "place_card", "frame_document", "canvas_for_scene", "template_for_scene",
                 "FRAME_STATUSES", "FramesError"):
        assert hasattr(video, name), f"lexbrief.video does not export {name}"
    assert video.draw_frames is frames.draw
    assert video.write_preview is frames.preview
