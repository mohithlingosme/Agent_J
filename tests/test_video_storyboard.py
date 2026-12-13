"""The storyboard's four promises, tested as promises.

Every scene carries the field its words came from; timings are arithmetic that adds up; nothing is cut
without being named; and the subtitles, chapters and assembly plan all read the one set of numbers. A
fifth group checks the honesty surfaces — the blocked board, the zero cost, the deterministic scene ids.

The pieces here are synthetic but shaped like what :func:`lexbrief.creative.studio.values_for_item`
actually returns, so the keys the live database produces are what the module is asked to cut.
"""

from __future__ import annotations

import json
import pathlib
import re

import pytest

from lexbrief.video import storyboard


# -- the material -------------------------------------------------------------

LONG_LEAD = (
    "The Supreme Court has directed the Calcutta High Court to urgently resolve the disqualification "
    "petitions filed by ten rebel Trinamool Congress MLAs. This intervention comes after the High Court "
    "issued a split verdict in the matter last month, leaving the Speaker's decision in legal limbo."
)

LONG_WHY = (
    "The court's directive matters because it addresses a procedural delay that has become a pattern in "
    "defection cases. Briefs have stayed undecided for years while MLAs continued to sit in the "
    "assembly. A prompt ruling sets a timeline that future Speakers will have to work to, and it "
    "clarifies whether a court can compel the Speaker to act at all."
)


def piece(**overrides):
    """A drawable piece with every field populated, in the shapes the extractor leaves behind."""
    data = {
        "item_id": "itm_test000001",
        "brief_id": "brf_test000001",
        "headline": "Supreme Court Urges Calcutta High Court to Expedite Disqualification Cases",
        "lead": LONG_LEAD,
        "what_happened": "",
        "why_it_matters": LONG_WHY,
        "body": "Some body prose that the storyboard is allowed to fall back on. Second sentence here.",
        "key_points": [
            "Supreme Court directs the High Court to resolve petitions within four weeks.",
            "The Speaker has delayed a decision for five months.",
            "The High Court's split verdict created legal uncertainty.",
            "The case stems from MLA Sobhandeb Chattopadhyay's challenge.",
            "Earlier Supreme Court orders from 2021 already frame this.",
        ],
        "caveats": ["The court's order is directional, not a ruling on the merits."],
        "numbers": ["10 rebel MLAs", "4 weeks to decide"],
        "quotes": [
            {"text": "The petitioner has to take recourse to the High Court.", "speaker": "Supreme Court"}
        ],
        "source_line": "barandbench +2 more",
        "source_count": 3,
    }
    data.update(overrides)
    return data


def kinds(board):
    return [scene["kind"] for scene in board["scenes"]]


# -- formats ------------------------------------------------------------------


def test_the_three_shapes_are_the_three_the_channels_take():
    by_id = {spec.id: spec for spec in storyboard.FORMATS}
    assert set(by_id) == {"explainer-90s", "cards-60s", "shorts-45s"}
    assert (by_id["explainer-90s"].width, by_id["explainer-90s"].height) == (1280, 720)
    assert by_id["explainer-90s"].orientation == "landscape"
    assert by_id["cards-60s"].orientation == "square"
    assert by_id["shorts-45s"].orientation == "vertical"
    assert by_id["shorts-45s"].aspect == "9:16"
    assert {spec.template for spec in by_id.values()} <= {"wide", "square", "story"}


def test_the_square_format_matches_the_column_default_it_has_to_fill():
    """``video_projects.template`` defaults to 'cards-60s'; an unplanned row must name a real format."""
    assert storyboard.DEFAULT_FORMAT in {spec.id for spec in storyboard.FORMATS}
    assert storyboard.format_for("").id == storyboard.DEFAULT_FORMAT
    assert storyboard.format_for("CARDS-60S ").id == "cards-60s"


def test_an_unknown_format_is_refused_rather_than_rendered_as_something_else():
    with pytest.raises(storyboard.StoryboardError):
        storyboard.format_for("imax-3h")


def test_formats_lists_every_shape_as_plain_data_a_cli_can_print():
    listed = storyboard.formats()
    assert [item["id"] for item in listed] == [spec.id for spec in storyboard.FORMATS]
    for spec, item in zip(storyboard.FORMATS, listed):
        assert item["pixels"] == [spec.width, spec.height]
        assert item["resolution"] == f"{spec.width}x{spec.height}"
        assert item["orientation"] == spec.orientation
    assert json.dumps(listed)


# -- no sentence nobody wrote -------------------------------------------------


def test_every_scene_names_the_stored_field_its_words_came_from():
    board = storyboard.build(piece(), format_id="explainer-90s")
    assert board["scenes"]
    fields = {scene["source_field"] for scene in board["scenes"]}
    assert fields <= {
        "headline",
        "lead",
        "what_happened",
        "body",
        "key_points_json",
        "context_json.numbers",
        "context_json.quotes",
        "why_it_matters",
        "event_sources",
    }
    assert kinds(board)[0] == "hook" and kinds(board)[-1] == "outro"


def test_a_scene_never_says_a_word_the_piece_did_not_store():
    """Three pieces of joinery are this module's own — the chart's lead-in, the shape of a quote
    attribution and the end card — and each is excluded by name, so a scene cannot smuggle in a claim."""
    board = storyboard.build(piece(), format_id="explainer-90s")

    def flatten(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for inner in value.values():
                yield from flatten(inner)
        elif isinstance(value, (list, tuple)):
            for inner in value:
                yield from flatten(inner)

    stored = " ".join(flatten(piece()))
    words = {re.sub(r"[^a-z0-9']", "", word.lower()) for word in stored.split()}
    for scene in board["scenes"]:
        if scene["kind"] in ("chart", "outro"):
            continue
        spoken = scene["narration"]
        if scene["kind"] == "quote":
            framing = f"{scene['card']['attribution']} said: "
            assert spoken.startswith(framing), spoken
            spoken = spoken[len(framing):]
        for word in spoken.split():
            clean = re.sub(r"[^a-z0-9']", "", word.lower())
            assert not clean or clean in words, f"{scene['kind']} invented {word!r}"


def test_the_quote_scene_keeps_the_speakers_words_and_the_attribution_separately():
    board = storyboard.build(piece(), format_id="explainer-90s")
    quote = [scene for scene in board["scenes"] if scene["kind"] == "quote"]
    assert quote, "a stored quote should become a quote scene"
    assert "petitioner has to take recourse" in quote[0]["narration"]
    assert quote[0]["card"]["attribution"] == "Supreme Court"
    assert quote[0]["card"]["quote"] == "The petitioner has to take recourse to the High Court."
    assert quote[0]["source_field"] == "context_json.quotes"


def test_the_end_card_is_spoken_as_words_but_shown_as_the_stored_line():
    board = storyboard.build(piece(), format_id="cards-60s")
    outro = board["scenes"][-1]
    assert outro["source_field"] == "event_sources"
    assert outro["text"] == "barandbench +2 more"
    assert "and 2 other outlets" in outro["narration"]
    assert "+2 more" not in outro["narration"]


def test_a_source_line_that_is_not_there_leaves_the_end_card_out_rather_than_inventing_one():
    board = storyboard.build(piece(source_line=""), format_id="cards-60s")
    assert "event_sources" not in {scene["source_field"] for scene in board["scenes"]}
    assert kinds(board)[-1] == "closing"


def test_the_board_falls_back_through_the_fields_it_has_instead_of_narrating_from_nothing():
    """No what_happened and no lead: the opening comes from the body, and says which field it used."""
    board = storyboard.build(
        piece(what_happened="", lead="", headline="A headline only"), format_id="explainer-90s"
    )
    context = [scene for scene in board["scenes"] if scene["kind"] == "context"]
    assert context and context[0]["source_field"] == "body"
    assert context[0]["narration"] == "Some body prose that the storyboard is allowed to fall back on."


def test_a_point_stored_as_an_object_is_read_from_whichever_key_the_extractor_used():
    board = storyboard.build(
        piece(key_points=[{"point": "The order was heard on Tuesday."}]), format_id="explainer-90s"
    )
    assert "The order was heard on Tuesday." in " ".join(
        scene["narration"] for scene in board["scenes"] if scene["kind"] == "point"
    )


# -- timings are arithmetic ---------------------------------------------------


def test_durations_come_from_the_declared_rate_and_the_clock_only_moves_forward():
    board = storyboard.build(piece(), format_id="explainer-90s")
    rate = board["pacing"]["words_per_minute"]
    cursor = 0.0
    for scene in board["scenes"]:
        assert scene["start_seconds"] == pytest.approx(cursor, abs=0.01)
        ceiling = storyboard.kind_maximum(scene["kind"])
        assert scene["duration_seconds"] <= ceiling + 0.01, scene["kind"]
        assert scene["duration_seconds"] >= storyboard.MIN_SCENE_SECONDS - 0.01
        spoken = (scene["words"] / rate) * 60.0 + storyboard.SCENE_PAD_SECONDS
        expected = min(ceiling, max(storyboard.MIN_SCENE_SECONDS, spoken))
        assert scene["duration_seconds"] == pytest.approx(expected, abs=0.01)
        cursor += scene["duration_seconds"]
    assert board["total_seconds"] == pytest.approx(cursor, abs=0.05)
    assert board["cost_inr"] == 0.0


def test_pacing_declares_itself_an_assumption_because_no_audio_exists_yet():
    board = storyboard.build(piece(), format_id="explainer-90s")
    assert board["pacing"]["basis"] == "assumed speaking rate"
    assert "measured" in board["pacing"]["note"]
    assert board["pacing"]["kind_limits"]["quote"] > board["pacing"]["kind_limits"]["point"]
    assert board["pacing"]["words_per_scene"]["point"] >= 6


def test_a_faster_assumed_rate_shortens_the_cut_and_a_slower_one_lengthens_it():
    slow = storyboard.build(piece(), format_id="explainer-90s", pace_wpm=110)
    quick = storyboard.build(piece(), format_id="explainer-90s", pace_wpm=190)
    assert quick["total_seconds"] < slow["total_seconds"]


def test_a_long_field_splits_at_sentences_rather_than_running_past_its_card():
    """The defect this exists to prevent: 75 words clamped into a 14-second card, then four seconds of
    audio playing over the next scene's picture."""
    board = storyboard.build(piece(), format_id="explainer-90s", max_scenes=14)
    for scene in board["scenes"]:
        if scene["kind"] == "quote":
            continue
        assert scene["spillover_seconds"] == 0.0, f"{scene['kind']} would run past its cut"
    assert board["split_fields"], "the lead and the close are long enough to have to split"
    parts = [scene for scene in board["scenes"] if scene["kind"] == "closing"]
    assert len(parts) > 1
    assert [scene["part"] for scene in parts] == list(range(1, len(parts) + 1))
    assert {scene["parts"] for scene in parts} == {len(parts)}
    # Splitting changed no words: read in order, the parts are the stored field from the start.
    joined = " ".join(scene["narration"] for scene in parts)
    assert LONG_WHY.startswith(joined[:80])


def test_every_chunk_of_a_split_stays_inside_the_kind_it_was_casted_for():
    board = storyboard.build(piece(), format_id="explainer-90s", max_scenes=14)
    budget = storyboard.spoken_budget("closing", pace_wpm=board["pace_wpm"])
    for scene in board["scenes"]:
        if scene["kind"] in ("closing", "context"):
            assert scene["words"] <= budget, scene["narration"]


def test_splitting_only_uses_room_the_story_would_otherwise_have_left_empty():
    """Sentence lengths must not decide the shape of the video: with no spare scene, the quote keeps its
    card and the long fields simply stay on one card each."""
    exact = storyboard.build(piece(), format_id="explainer-90s")
    assert all(int(scene["parts"] or 1) == 1 for scene in exact["scenes"])
    assert "quote" in kinds(exact), "the reservation is what keeps the quote in the cut"
    roomy = storyboard.build(piece(), format_id="explainer-90s", max_scenes=14)
    assert any(int(scene["parts"] or 1) > 1 for scene in roomy["scenes"])


def test_a_quote_is_never_cut_in_half_it_reports_the_seconds_it_will_overrun_instead():
    words = " ".join(f"clause{index}" for index in range(55))
    board = storyboard.build(
        piece(quotes=[{"text": words + ".", "speaker": "A bench"}]), format_id="explainer-90s"
    )
    quote = [scene for scene in board["scenes"] if scene["kind"] == "quote"]
    assert len(quote) == 1
    assert quote[0]["narration"].count("clause") == 55
    assert quote[0]["spillover_seconds"] > 0
    assert quote[0]["timing_basis"] == "estimated, runs long"
    assert any("to speak" in text for text in board["warnings"])


def test_max_scenes_and_target_seconds_can_be_overridden_for_a_particular_cut():
    tight = storyboard.build(piece(), format_id="explainer-90s", max_scenes=4, target_seconds=20)
    assert len(tight["scenes"]) <= 4
    assert tight["omitted"], "the material that had to stay out is listed, not vanished"
    assert all(item["source_field"] and item["reason"] for item in tight["omitted"])


# -- content is not cut silently ---------------------------------------------


def test_every_dropped_line_is_recorded_with_the_limit_that_dropped_it():
    board = storyboard.build(piece(), format_id="explainer-90s")
    budget = storyboard.format_for("explainer-90s").point_budget
    point_omissions = [item for item in board["omitted"] if item["source_field"] == "key_points_json"]
    assert len(point_omissions) == len(piece()["key_points"]) - budget
    assert all(f"holds {budget} point scene" in item["reason"] for item in point_omissions)
    assert all(item["text"] for item in board["omitted"])


def test_nothing_the_piece_stored_disappears_without_either_becoming_a_scene_or_being_named():
    board = storyboard.build(piece(), format_id="explainer-90s")
    spoken = " ".join(scene["narration"] for scene in board["scenes"])
    left_out = " ".join(item["text"] for item in board["omitted"])
    for point in piece()["key_points"]:
        head = point.split(" ")[0]
        assert head in spoken or head in left_out, point


def test_the_chart_scene_is_only_built_when_there_are_two_real_figures_to_show():
    board = storyboard.build(piece(), format_id="explainer-90s")
    charts = [scene for scene in board["scenes"] if scene["kind"] == "chart"]
    assert charts and charts[0]["card"]["numbers"] == ["10 rebel MLAs", "4 weeks to decide"]
    assert charts[0]["source_field"] == "context_json.numbers"

    one_figure = storyboard.build(piece(numbers=["10 rebel MLAs"]), format_id="explainer-90s")
    assert not [scene for scene in one_figure["scenes"] if scene["kind"] == "chart"]
    assert any("chart" in text for text in one_figure["warnings"])


def test_figures_without_a_digit_in_them_are_not_chart_material():
    board = storyboard.build(
        piece(numbers=["10 rebel MLAs", "a great many petitions"]), format_id="explainer-90s"
    )
    charts = [scene for scene in board["scenes"] if scene["kind"] == "chart"]
    assert not charts
    assert any("1 figure with a digit" in text for text in board["warnings"])


def test_a_format_that_carries_no_chart_says_the_numbers_it_left_out():
    board = storyboard.build(piece(), format_id="shorts-45s")
    assert not [scene for scene in board["scenes"] if scene["kind"] == "chart"]
    assert any("no chart scene" in item["reason"] for item in board["omitted"])


def test_a_missing_closing_beat_is_reported_instead_of_being_filled_with_invented_prose():
    board = storyboard.build(piece(why_it_matters=""), format_id="explainer-90s")
    assert "closing" not in kinds(board)
    assert any("no why_it_matters" in text for text in board["warnings"])


def test_running_over_target_is_announced_with_the_number_and_no_silent_trim():
    board = storyboard.build(piece(), format_id="explainer-90s", target_seconds=30)
    assert board["total_seconds"] > 30
    assert board["over_target_seconds"] == pytest.approx(board["total_seconds"] - 30, abs=0.05)
    assert any("against a 30.0s target" in text for text in board["warnings"])


def test_running_under_target_with_material_waiting_is_also_announced():
    board = storyboard.build(piece(), format_id="explainer-90s", target_seconds=300)
    assert board["under_target_seconds"] > 0
    assert any("under its" in text for text in board["warnings"])


# -- one timing source -------------------------------------------------------


def test_the_subtitle_cues_tile_the_board_without_gaps_or_overlaps():
    board = storyboard.build(piece(), format_id="explainer-90s")
    cues = storyboard.cues(board)
    assert cues and len(cues) == board["cue_count"]
    assert cues[0]["start_seconds"] == 0.0
    assert cues[-1]["end_seconds"] == pytest.approx(board["total_seconds"], abs=0.05)
    for index in range(1, len(cues)):
        assert cues[index]["start_seconds"] == pytest.approx(cues[index - 1]["end_seconds"], abs=0.002)
    for cue in cues:
        assert cue["end_seconds"] > cue["start_seconds"]
        assert cue["text"].strip()
        assert len(cue["text"]) <= storyboard.CUE_CHARS * storyboard.CUE_LINES


def test_a_subtitle_cue_never_walks_into_the_next_scene():
    board = storyboard.build(piece(), format_id="cards-60s")
    by_position = {scene["position"]: scene for scene in board["scenes"]}
    for cue in storyboard.cues(board):
        scene = by_position[cue["position"]]
        assert cue["start_seconds"] >= scene["start_seconds"] - 0.001
        assert cue["end_seconds"] <= scene["start_seconds"] + scene["duration_seconds"] + 0.001


def test_the_subrip_file_is_numbered_and_the_webvtt_file_declares_its_basis():
    board = storyboard.build(piece(), format_id="explainer-90s")
    srt = storyboard.subtitles(board, style="srt")
    numbers = [int(line) for line in srt.splitlines() if line.isdigit()]
    assert numbers == list(range(1, len(numbers) + 1))
    assert re.search(r"\d\d:\d\d:\d\d,\d\d\d --> \d\d:\d\d:\d\d,\d\d\d", srt)
    vtt = storyboard.subtitles(board, style="vtt")
    assert vtt.startswith("WEBVTT\n")
    assert "estimated speaking rate" in vtt
    assert re.search(r"\d\d:\d\d:\d\d\.\d\d\d --> \d\d:\d\d:\d\d\.\d\d\d", vtt)
    assert "00:00:00,000" not in vtt


def test_chapters_are_usable_only_when_both_uploader_rules_hold():
    def board_at(rows):
        return {
            "scenes": [
                {
                    "position": index + 1,
                    "kind": kind,
                    "text": f"{kind} title",
                    "start_seconds": start,
                    "duration_seconds": duration,
                    "part": 1,
                    "parts": 1,
                }
                for index, (kind, start, duration) in enumerate(rows)
            ]
        }

    good = board_at([("hook", 0.0, 12.0), ("context", 12.0, 14.0), ("closing", 26.0, 10.0)])
    listed = storyboard.chapters(good)
    assert listed["usable"] is True, listed["notes"]
    assert [item["start"] for item in listed["items"]] == ["00:00", "00:12", "00:26"]

    rushed = board_at([("hook", 0.0, 4.0), ("context", 4.0, 14.0)])
    assert storyboard.chapters(rushed)["usable"] is False
    assert any("10 seconds" in note for note in storyboard.chapters(rushed)["notes"])

    late = board_at([("hook", 1.5, 14.0)])
    assert any("not start at 00:00" in note for note in storyboard.chapters(late)["notes"])

    assert storyboard.chapters({"scenes": []})["notes"] == ["no scenes, so no chapters"]


def test_only_a_split_fields_first_card_opens_a_chapter():
    board = storyboard.build(piece(), format_id="explainer-90s", max_scenes=14)
    listed = board["chapters"]
    openers = [scene for scene in board["scenes"] if int(scene["part"] or 1) == 1]
    assert listed["count"] == len(openers)
    assert {item["start_seconds"] for item in listed["items"]} == {
        scene["start_seconds"] for scene in openers
    }


def test_a_chapter_list_a_real_platform_would_ignore_says_so():
    """Short scenes are the normal case for a 60-second card video, so the honest answer is 'this list
    cannot be pasted as it stands', not a file quietly shipped that does nothing."""
    board = storyboard.build(piece(), format_id="cards-60s")
    listed = board["chapters"]
    assert listed["usable"] is False
    assert listed["shortest_seconds"] < 10


# -- the clock ---------------------------------------------------------------


def test_timecodes_are_the_shapes_the_uploaders_expect():
    assert storyboard.clock(0) == "00:00"
    assert storyboard.clock(65) == "01:05"
    assert storyboard.clock(3661) == "01:01:01"
    assert storyboard.clock(1.5, style="long") == "00:00:01,500"
    assert storyboard.clock(1.5, style="srt") == "00:00:01,500"
    assert storyboard.clock(1.5, style="vtt") == "00:00:01.500"
    assert storyboard.clock(3725.25, style="vtt") == "01:02:05.250"


def test_a_negative_offset_reads_as_zero_because_no_uploader_accepts_a_minus_in_a_timecode():
    assert storyboard.clock(-12) == "00:00"
    assert storyboard.clock("garbage") == "00:00"
    assert storyboard.clock(None) == "00:00"


# -- ids, purity, and the blocked case ---------------------------------------


def test_the_same_cut_produces_the_same_scene_ids():
    first = storyboard.build(piece(), format_id="explainer-90s", project_id="prj_a")
    again = storyboard.build(piece(), format_id="explainer-90s", project_id="prj_a")
    assert [scene["asset_id"] for scene in first["scenes"]] == [
        scene["asset_id"] for scene in again["scenes"]
    ]
    assert len({scene["asset_id"] for scene in first["scenes"]}) == len(first["scenes"])


def test_a_different_project_or_a_different_position_is_a_different_frame():
    one = storyboard.build(piece(), format_id="explainer-90s", project_id="prj_a")
    other = storyboard.build(piece(), format_id="explainer-90s", project_id="prj_b")
    assert one["scenes"][0]["asset_id"] != other["scenes"][0]["asset_id"]
    assert one["scenes"][0]["asset_id"] != one["scenes"][1]["asset_id"]
    assert all(str(scene["asset_id"]).startswith("ast_") for scene in one["scenes"])


def test_a_piece_with_nothing_in_it_is_blocked_says_why_and_still_has_every_key():
    board = storyboard.build({"item_id": "itm_empty"}, format_id="cards-60s")
    assert board["blocked"].startswith("nothing to storyboard for itm_empty")
    assert board["scenes"] == [] and board["total_seconds"] == 0.0
    for key in ("chapters", "cue_count", "omitted", "warnings", "pacing", "format", "split_fields"):
        assert key in board, key
    assert board["cue_count"] == 0
    assert board["chapters"]["usable"] is False
    assert storyboard.subtitles(board) == ""
    assert "Blocked" in storyboard.render_markdown(board)


def test_a_board_survives_json_because_a_cli_has_to_print_it():
    board = storyboard.build(piece(), format_id="explainer-90s")
    assert json.loads(json.dumps(board))["scenes"][0]["kind"] == "hook"


def test_the_reports_print_the_truth_the_board_holds():
    board = storyboard.build(piece(), format_id="explainer-90s", max_scenes=14)
    script = storyboard.script_markdown(board)
    assert "Estimated at" in script and "words per minute" in script
    assert "From the stored field" in script
    assert "`key_points_json`" in script
    assert "Left out of this cut" in script
    if board["split_fields"]:
        assert "(part 2 of" in script
    plan = storyboard.render_markdown(board)
    assert "₹0.00" in plan
    assert "Subtitle cues:" in plan
    assert "Chapters:" in plan
    assert "| hook" in plan
    if board["split_fields"]:
        assert "fields that ran over one card" in plan


def test_the_module_touches_no_files_no_network_and_no_model():
    """A guard on the import list: a storyboard that starts importing subprocess is a different module."""
    source = (
        pathlib.Path(__file__).resolve().parents[1] / "lexbrief" / "video" / "storyboard.py"
    ).read_text(encoding="utf-8")
    for token in ("import subprocess", "import socket", "import urllib", "import http",
                  "sqlite3", "requests.", "open(", "def main("):
        assert token not in source, f"storyboard.py should not contain {token!r}"


def test_the_helpers_are_pure_functions_of_their_input():
    assert storyboard.sentences("First one. Second one? Third!") == [
        "First one.",
        "Second one?",
        "Third!",
    ]
    assert storyboard.first_sentence("A. B.", limit=1) == "A…"
    assert storyboard.duration_for("") == storyboard.MIN_SCENE_SECONDS
    sixteen = " ".join(f"word{index}" for index in range(16))
    assert storyboard.duration_for(sixteen, pace_wpm=120) == pytest.approx(8.4)
    assert storyboard.spoken_chunks("One. Two. Three.", 1) == ["One.", "Two.", "Three."]
    assert storyboard.spoken_chunks("One. Two. Three.", 20) == ["One. Two. Three."]
    assert storyboard.spoken_chunks("a b c d e f g", 3) == ["a b c", "d e f", "g"]
    assert storyboard.spoken_chunks("x, y, z, w.", 2) == ["x, y,", "z, w."]
    assert storyboard._cue_groups(["one", "two", "three"], 7) == [["one", "two"], ["three"]]


def test_a_field_too_long_to_be_read_is_named_rather_than_quietly_cut():
    board = storyboard.build(
        piece(why_it_matters="word " * 700), format_id="explainer-90s"
    )
    assert board["truncated"] is True
    assert any("why_it_matters is" in text for text in board["warnings"])


def test_a_long_quote_is_not_quietly_shortened_into_a_misquote():
    board = storyboard.build(
        piece(quotes=[{"text": "w " * 700, "speaker": "A bench"}]), format_id="explainer-90s"
    )
    assert any("stored quote is" in text for text in board["warnings"])
