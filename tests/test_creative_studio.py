"""The studio reads a stored piece and draws cards for it — nothing more, nothing invented.

The three promises worth a file of their own:

* every word on a card comes from a row that already exists (``briefs``, ``content_versions``,
  ``event_sources``), so making pictures never costs an inference call;
* a plan writes no files and starts no browser, and a render that fails is filed as a failed row
  rather than as a gap or a placeholder;
* claiming a slot never overwrites the card the owner already chose.

The engine is stubbed so these hold on a machine with or without Chromium, and the browser seam is
injected so the file writing is a real write to a real path.
"""

from __future__ import annotations

import json
import sqlite3
import struct
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from lexbrief.creative import library, render as rendering, studio, templates
from lexbrief.storage.repo import connect

NOW = "2026-12-12T09:00:00+00:00"
HEADLINE = "Bombay High Court upholds the arbitral award"
LEAD = (
    "A division bench refused to set aside the award, reading Section 37 of the Arbitration and"
    " Conciliation Act narrowly."
)
CONTEXT = {
    "numbers": ["Brent fell below $94 a barrel", "The stay applied for 3 weeks ago"],
    "quotes": [{"speaker": "Senior advocate R. Menon", "text": "The creditor cannot be made to wait."}],
}


def png_bytes(width: int, height: int) -> bytes:
    """A PNG of exactly the pixels asked for, so the renderer's size check passes."""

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


def browser_seam(payload_for=None, error=None):
    """A stand-in for Chromium that answers with a PNG of the size it was handed."""

    calls: list[tuple[int, int]] = []

    def shot(html, width, height, scale, timeout_ms):  # noqa: ANN001 - the seam's shape
        calls.append((int(width), int(height)))
        if error is not None:
            raise error
        build = payload_for or (lambda w, h: png_bytes(w, h))
        return build(int(width), int(height))

    shot.calls = calls  # type: ignore[attr-defined]
    return shot


@pytest.fixture()
def conn():
    connection = connect(":memory:")
    yield connection
    connection.close()


@pytest.fixture()
def settings(tmp_path):
    return SimpleNamespace(
        media_root=tmp_path / "media",
        data_root=tmp_path,
        logs_root=tmp_path / "logs",
        min_free_ram_mb=900,
    )


@pytest.fixture(autouse=True)
def steady_engine(monkeypatch):
    """The plan's engine facts, fixed, so the assertions are about the studio not this laptop."""
    monkeypatch.setattr(
        rendering,
        "probe",
        lambda *, settings=None: {
            "engine": "chromium-headless",
            "renderer": "local",
            "available": True,
            "playwright": True,
            "browser_dir": "chromium-1248",
            "browser_exe": "/fake/chrome.exe",
            "detail": "stubbed renderer for tests",
            "reason": "",
            "free_mb": 4000.0,
            "min_free_mb": 900,
            "cost_inr": 0.0,
            "checked_at": NOW,
        },
    )
    # The probe above reports 4,000 MB free, but render_svg reads the host itself through
    # _free_mb(). Pin that reading to the same healthy figure so a laptop under memory
    # pressure cannot defer these renders mid-suite; the deferral test overrides it.
    monkeypatch.setattr(rendering, "_free_mb", lambda: 4000.0)


def seed(
    conn: sqlite3.Connection,
    *,
    item_id: str = "itm_c",
    brief_id: str = "brf_c",
    event_id: str = "evt_c",
    headline: str = HEADLINE,
    lead: str = LEAD,
    why: str = "Section 37 challenges rarely succeed, so the award stands.",
    context: dict | None = None,
    key_points: list | None = None,
    with_brief: bool = True,
    with_item: bool = True,
    with_version: bool = False,
    sources: int = 1,
) -> str:
    """One cluster in the shape the pipeline leaves behind."""
    conn.execute(
        "INSERT INTO events (event_id, domain, title, event_date, article_count, status,"
        " created_at, updated_at) VALUES (?, 'courts', ?, '2026-12-11', ?, 'briefed', ?, ?)",
        (event_id, headline, sources, NOW, NOW),
    )
    for index in range(sources):
        article_id = f"art_{event_id}_{index}"
        url = f"https://src.example/{article_id}.html"
        source = ["livelaw", "pti", "barandbench"][index % 3]
        conn.execute(
            "INSERT INTO articles (article_id, source, domain, url, title, cleaned_text,"
            " content_hash, content_chars, ingested_at, summary, fetched_at, published_at)"
            " VALUES (?, ?, 'courts', ?, ?, ?, ?, 40, ?, '', ?, ?)",
            (article_id, source, url, headline, "body text", f"hash_{article_id}", NOW, NOW, NOW),
        )
        conn.execute(
            "INSERT INTO event_sources (event_id, article_id, url, source, title, similarity,"
            " added_at) VALUES (?, ?, ?, ?, ?, 0.9, ?)",
            (event_id, article_id, url, source, headline, NOW),
        )
    if with_brief:
        conn.execute(
            """
            INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, headline, lead,
                what_happened, body, why_it_matters, key_points_json, caveats_json, context_json,
                source_count, created_at, updated_at)
            VALUES (?, ?, 'deepseek-r1:latest', 'brief-v3', 'ok', ?, ?, ?, ?, ?, ?, '[]', ?, ?, ?, ?)
            """,
            (
                brief_id,
                event_id,
                headline,
                lead,
                "The bench refused to set aside the award.",
                "Full text of the brief.",
                why,
                json.dumps(key_points or []),
                json.dumps(context if context is not None else CONTEXT),
                sources,
                NOW,
                NOW,
            ),
        )
    if with_item:
        conn.execute(
            "INSERT INTO content_items (item_id, kind, domain, title, slug, state, event_id,"
            " brief_id, current_version, locked, created_at, updated_at)"
            " VALUES (?, 'brief', 'courts', ?, 'award-stands', 'editing', ?, ?, 1, 0, ?, ?)",
            (item_id, headline, event_id, brief_id if with_brief else None, NOW, NOW),
        )
    if with_version:
        conn.execute(
            "INSERT INTO content_versions (item_id, version, state, headline, lead, what_happened,"
            " why_it_matters, body, created_at) VALUES (?, 2, 'editing', ?, ?, ?, ?, ?, ?)",
            (
                item_id,
                headline,
                lead,
                "The bench refused to set aside the award.",
                why,
                "A draft with no brief row behind it.",
                NOW,
            ),
        )
    conn.commit()
    return item_id


# -- reading the piece --------------------------------------------------------


def test_a_card_reads_only_from_rows_that_already_exist(conn):
    seed(conn)
    piece = studio.values_for_item(conn, item_id="itm_c")
    assert piece["headline"] == HEADLINE
    assert piece["lead"] == LEAD
    assert piece["why_it_matters"].startswith("Section 37")
    assert piece["numbers"] == CONTEXT["numbers"]
    assert piece["quotes"] == CONTEXT["quotes"]
    assert piece["source_count"] == 1
    assert piece["drawable"] is True
    assert piece["kind"] == "brief" and piece["state"] == "editing"


def test_the_source_line_names_the_outlet_from_event_sources_not_from_a_guess(conn):
    seed(conn, sources=1)
    assert studio.values_for_item(conn, item_id="itm_c")["source_line"] == "livelaw"
    conn.execute(
        "INSERT INTO events (event_id, domain, title, event_date, article_count, status,"
        " created_at, updated_at) VALUES ('evt_many', 'courts', 'T', '2026-12-11', 3, 'briefed', ?, ?)",
        (NOW, NOW),
    )
    # event_sources.article_id is a foreign key, so the cluster has to be seeded the way the
    # pipeline leaves it: an article row first, then the link. A source line read from a dangling
    # link would be a fact about a story nobody ingested.
    for index, name in enumerate(("live law", "pti", "barandbench")):
        article_id = f"art_m_{index}"
        url = f"https://m.example/{article_id}.html"
        conn.execute(
            "INSERT INTO articles (article_id, source, domain, url, title, cleaned_text,"
            " content_hash, content_chars, ingested_at, summary, fetched_at, published_at)"
            " VALUES (?, ?, 'courts', ?, 'T', 'body', ?, 40, ?, '', ?, ?)",
            (article_id, name, url, f"hash_m_{index}", NOW, NOW, NOW),
        )
        conn.execute(
            "INSERT INTO event_sources (event_id, article_id, url, source, title, similarity,"
            " added_at) VALUES ('evt_many', ?, ?, ?, 't', 0.9, ?)",
            (article_id, url, name, NOW),
        )
    conn.commit()
    assert studio.source_line(conn, "evt_many") == "live law +2 more"
    assert studio.source_line(conn, "") == ""


def test_a_brief_id_finds_its_item_and_a_version_only_item_still_has_text(conn):
    seed(conn)
    assert studio.values_for_item(conn, brief_id="brf_c")["item_id"] == "itm_c"
    # No brief row at all: the newest version carries the words.
    conn.execute(
        "INSERT INTO content_items (item_id, kind, domain, title, slug, state, current_version,"
        " locked, created_at, updated_at) VALUES ('itm_v', 'explainer', 'courts', '', 'v', 'drafting',"
        " 2, 0, ?, ?)",
        (NOW, NOW),
    )
    conn.execute(
        "INSERT INTO content_versions (item_id, version, state, headline, lead, body, created_at)"
        " VALUES ('itm_v', 1, 'drafting', 'First pass', '', 'old', ?)",
        (NOW,),
    )
    conn.execute(
        "INSERT INTO content_versions (item_id, version, state, headline, lead, body, created_at)"
        " VALUES ('itm_v', 2, 'drafting', 'Second pass', 'The newer lead.', 'new', ?)",
        (NOW,),
    )
    conn.commit()
    piece = studio.values_for_item(conn, item_id="itm_v")
    assert piece["headline"] == "Second pass", "the current version, not the first draft"
    assert piece["kind"] == "explainer" and piece["drawable"] is True


def test_there_is_no_such_piece_says_so_and_names_the_identifier(conn):
    with pytest.raises(studio.StudioError, match="no content item for itm_nope"):
        studio.values_for_item(conn, item_id="itm_nope")
    with pytest.raises(studio.StudioError, match="name an item or a brief"):
        studio.values_for_item(conn)


def test_half_a_json_document_degrades_the_cards_it_does_not_break_them(conn):
    seed(conn, context=None)
    conn.execute(
        "UPDATE briefs SET context_json = '{\"numbers\": [\"₹4,000 crore\"' WHERE brief_id = 'brf_c'"
    )
    conn.commit()
    piece = studio.values_for_item(conn, item_id="itm_c")
    assert piece["numbers"] == [] and piece["quotes"] == []
    assert piece["drawable"] is True and piece["headline"] == HEADLINE


def test_figures_fall_back_to_key_points_and_only_the_ones_with_a_digit(conn):
    seed(conn, context={}, key_points=[
        "Brent fell below $94 a barrel",
        "The bench reserved order",
        "18% of the tariff was stayed",
    ])
    piece = studio.values_for_item(conn, item_id="itm_c")
    assert piece["numbers"] == ["Brent fell below $94 a barrel", "18% of the tariff was stayed"]


def test_a_piece_with_nothing_to_say_is_reported_rather_than_drawn(conn, settings, tmp_path):
    """§28's no-decorative-output rule, applied to a card with only a kicker on it."""
    seed(conn, headline="", lead="", why="", context={})
    piece = studio.values_for_item(conn, item_id="itm_c")
    assert piece["drawable"] is False
    plan = studio.plan_cards(conn, item_id="itm_c", settings=settings)
    assert [card["status"] for card in plan["cards"]] == ["skipped", "skipped", "skipped"]
    assert all("nothing to draw" in card["detail"] for card in plan["cards"])
    seam = browser_seam()
    out = studio.make_cards(conn, item_id="itm_c", settings=settings, apply=True, screenshot=seam)
    assert out["ready"] == 0 and out["skipped"] == 3 and out["failed"] == 0
    assert seam.calls == [], "a piece with no words is not a reason to start a browser"
    assert conn.execute("SELECT COUNT(*) FROM media_assets").fetchone()[0] == 0
    assert not list(tmp_path.rglob("*.png"))


# -- planning ----------------------------------------------------------------

def test_a_plan_lists_the_three_channel_sizes_and_writes_nothing(conn, settings, tmp_path):
    seed(conn)
    plan = studio.plan_cards(conn, item_id="itm_c", settings=settings)
    assert [card["template"] for card in plan["cards"]] == ["wide", "square", "story"]
    assert [card["role"] for card in plan["cards"]] == ["featured", "square", "story"]
    assert plan["cards"][0]["pixels"] == "1280x720"
    assert plan["cards"][1]["size"] == [1080, 1080]
    assert plan["cards"][2]["aspect"] == "1080x1920"
    assert all(card["status"] == "ready" for card in plan["cards"])
    assert all(card["exists"] is False for card in plan["cards"])
    assert plan["cost_inr"] == 0.0 and all(c["cost_inr"] == 0.0 for c in plan["cards"])
    assert plan["engine"]["engine"] == "chromium-headless"
    assert not list(tmp_path.rglob("*.png")), "a plan draws nothing to disk"
    for card in plan["cards"]:
        assert card["asset_id"].startswith("ast_")
        assert card["path"].endswith(f"{card['asset_id']}.png")
        assert card["svg_bytes"] > 500
        assert "headline" in card["used"]


def test_a_plan_is_repeatable_because_the_asset_id_is_derived_not_random(conn, settings):
    seed(conn)
    first = {c["asset_id"]: c["path"] for c in studio.plan_cards(conn, item_id="itm_c", settings=settings)["cards"]}
    again = {c["asset_id"]: c["path"] for c in studio.plan_cards(conn, item_id="itm_c", settings=settings)["cards"]}
    assert first == again, "the same piece and template must land on the same address"


def test_an_unknown_template_is_refused_with_its_reason_rather_than_silently_dropped(conn, settings):
    seed(conn)
    plan = studio.plan_cards(
        conn, item_id="itm_c", template_names=["square", "banner-900"], settings=settings
    )
    statuses = {card["template"]: card["status"] for card in plan["cards"]}
    assert statuses == {"square": "ready", "banner-900": "refused"}
    refused = [c for c in plan["cards"] if c["status"] == "refused"][0]
    assert "banner-900" in refused["detail"] and "wide" in refused["detail"], "the fix is named"


def test_a_card_that_has_nothing_to_show_is_skipped_with_a_reason(conn, settings):
    seed(conn, context={})
    plan = studio.plan_cards(conn, item_id="itm_c", template_names=["chart"], settings=settings)
    assert plan["cards"][0]["status"] == "skipped"
    assert plan["cards"][0]["detail"]
    assert plan["cards"][0]["registered"] is False


def test_the_chart_card_uses_only_the_figures_the_piece_states(conn, settings):
    seed(conn, context={"numbers": [
        "Brent fell below $94 a barrel", "Exports rose 4.2 per cent", "The bench reserved order"
    ]})
    card = studio._draw(studio.values_for_item(conn, item_id="itm_c"), "chart", role="chart")
    assert card.fit["bars"] == 2, "a line with no figure gets no bar"
    assert card.fit["baseline"] == "zero"
    assert "$94" in card.svg or "94" in card.svg
    assert card.width == templates.template("chart").width


def test_the_quote_card_carries_the_words_and_the_speaker_that_were_stored(conn, settings):
    seed(conn)
    card = studio._draw(studio.values_for_item(conn, item_id="itm_c"), "quote", role="carousel")
    visible = " ".join(card.svg.split())
    assert "creditor" in visible and "wait" in visible, "the stored quote, word for word"
    assert "Menon" in visible, "the speaker the extractor recorded, not an invented attribution"
    assert card.template == "quote" and card.fit["quote"]["lines"] >= 1


def test_the_plan_reports_the_selection_state(conn, settings):
    seed(conn)
    made = studio.make_cards(
        conn, item_id="itm_c", template_names=["square"], settings=settings, apply=True,
        screenshot=browser_seam(),
    )
    plan = studio.plan_cards(conn, item_id="itm_c", template_names=["square"], settings=settings)
    assert plan["cards"][0]["status"] == "already_rendered"
    assert plan["cards"][0]["exists"] is True
    assert plan["cards"][0]["registered"] is True
    assert plan["cards"][0]["selected"] is True
    assert made["ready"] == 1


# -- making -------------------------------------------------------------------

def test_making_cards_writes_files_and_registers_each_one(conn, settings):
    seed(conn)
    seam = browser_seam()
    out = studio.make_cards(conn, item_id="itm_c", settings=settings, apply=True, screenshot=seam)
    assert out["applied"] is True and out["ready"] == 3 and out["failed"] == 0
    assert sorted(seam.calls) == sorted([(1280, 720), (1080, 1080), (1080, 1920)])
    rows = library.list_assets(conn, item_id="itm_c")
    assert len(rows) == 3
    for card, row in zip(out["cards"], rows):
        path = Path(row["path"])
        assert path.is_file() and row["bytes"] == path.stat().st_size
        assert (row["width"], row["height"]) == (card["width"], card["height"])
        assert row["provider"] == "local-graphics" and row["status"] == "ready"
        assert row["detail"]["template"] == card["template"]
        assert row["detail"]["engine"] == "injected"
        assert "LexBrief original" in row["licence"] and row["rights_reviewed"] is False
        assert row["selected"] is True, "the first ready card claims an empty slot"
    assert out["cost_inr"] == 0.0


def test_a_failed_render_is_filed_as_a_failure_and_not_as_a_picture(conn, settings):
    """§28: the failure is on the record, and no card is chosen that does not exist."""
    seed(conn)
    out = studio.make_cards(
        conn,
        item_id="itm_c",
        template_names=["square"],
        settings=settings,
        apply=True,
        screenshot=browser_seam(error=RuntimeError("GPU process crashed")),
    )
    card = out["cards"][0]
    assert out["failed"] == 1 and card["status"] == "failed"
    assert card["selected"] is False and out["ready"] == 0
    row = library.get_asset(conn, card["asset_id"])
    assert row["status"] == "failed" and "GPU process crashed" in row["error"]
    assert row["bytes"] == 0 and not Path(row["path"]).exists()


def test_a_renderer_that_returns_a_jpeg_is_not_kept_under_a_png_name(conn, settings):
    seed(conn)
    out = studio.make_cards(
        conn,
        item_id="itm_c",
        template_names=["square"],
        settings=settings,
        apply=True,
        screenshot=browser_seam(payload_for=lambda w, h: b"\xff\xd8\xff\xe0jpeg-not-a-png"),
    )
    assert out["cards"][0]["status"] == "failed"
    assert not Path(out["cards"][0]["path"]).exists()
    assert library.get_asset(conn, out["cards"][0]["asset_id"])["bytes"] == 0


def test_making_cards_twice_updates_the_same_rows_and_keeps_the_choice(conn, settings):
    seed(conn)
    studio.make_cards(conn, item_id="itm_c", settings=settings, apply=True, screenshot=browser_seam())
    before = {row["asset_id"]: row for row in library.list_assets(conn, item_id="itm_c")}
    picked = sorted(before)[0]
    library.select_asset(conn, picked, now=NOW, reason="owner prefers this one")
    again = studio.make_cards(
        conn, item_id="itm_c", settings=settings, apply=True, screenshot=browser_seam()
    )
    after = {row["asset_id"]: row for row in library.list_assets(conn, item_id="itm_c")}
    assert set(after) == set(before), "a re-render corrects rows, it does not double them"
    assert conn.execute("SELECT COUNT(*) FROM media_assets").fetchone()[0] == 3
    assert again["ready"] == 3
    # Each card is its own role, so re-rendering leaves exactly one selection per role — including the
    # one the owner just made, which is not the whole slot set collapsing to a single asset.
    roles = {row["role"] for row in after.values() if row["selected"]}
    assert len(roles) == 3
    assert after[picked]["selected"] is True, "the owner's pick survives a re-render"
    assert after[picked]["detail"]["selection_reason"] == "owner prefers this one"
    assert after[picked]["detail"]["selected_at"] == NOW


def test_a_new_card_never_steals_a_slot_the_owner_filled(conn, settings):
    seed(conn)
    studio.make_cards(
        conn, item_id="itm_c", template_names=["square"], settings=settings, apply=True,
        screenshot=browser_seam(),
    )
    first = library.selected_for(conn, "itm_c", "square")["asset_id"]
    other = studio.make_cards(
        conn,
        item_id="itm_c",
        template_names=["square"],
        settings=settings,
        apply=True,
        select=False,
        screenshot=browser_seam(payload_for=lambda w, h: png_bytes(w, h) + b"extra"),
    )
    assert other["cards"][0]["newly_selected"] is False
    assert library.selected_for(conn, "itm_c", "square")["asset_id"] == first


def test_deferring_a_render_leaves_a_row_saying_deferred(conn, settings, monkeypatch):
    """Low RAM is a state, not a failure and not a silence."""
    seed(conn)
    monkeypatch.setattr(rendering, "_free_mb", lambda: 120.0)
    out = studio.make_cards(
        conn, item_id="itm_c", template_names=["story"], settings=settings, apply=True,
        screenshot=browser_seam(),
    )
    assert out["deferred"] == 1 and out["cards"][0]["status"] == "deferred"
    row = library.get_asset(conn, out["cards"][0]["asset_id"])
    assert row["status"] == "deferred" and "floor" in row["error"]
    assert not Path(row["path"]).exists()


def test_the_made_at_stamp_and_the_report_are_the_owners_words(conn, settings):
    seed(conn)
    out = studio.make_cards(
        conn, item_id="itm_c", template_names=["wide"], settings=settings, apply=True,
        screenshot=browser_seam(), now="2026-12-12T10:00:00+00:00",
    )
    assert out["made_at"] == "2026-12-12T10:00:00+00:00"
    text = studio.render_report(out)
    assert "wide" in text and "Cost: ₹0" in text and "No model call" in text
    assert str(out["cards"][0]["path"]) in text
    gallery = studio.render_gallery(out)
    assert gallery.startswith("# Creative assets") and "| wide | featured | 1280×720 |" in gallery
    assert "Cost ₹0" in gallery


def test_a_gallery_records_what_the_template_left_out(conn, settings):
    seed(conn, headline="A" * 160)
    out = studio.make_cards(
        conn, item_id="itm_c", template_names=["story"], settings=settings, apply=True,
        screenshot=browser_seam(),
    )
    card = out["cards"][0]
    assert card["fit"]["headline"]["lines"] >= 1
    table = studio.render_gallery(out)
    assert "omitted" in table and "story" in table


# -- into a social pack --------------------------------------------------------


def test_pack_images_copy_the_cards_so_the_folder_is_self_contained(conn, settings, tmp_path):
    seed(conn, context={"numbers": ["The award was 4.2 crore"], "quotes": [{"text": "we waited", "speaker": "Menon"}]})
    out_dir = tmp_path / "pack"
    out = studio.pack_images(
        conn, item_id="itm_c", out_dir=out_dir, count=5, settings=settings,
        screenshot=browser_seam(),
    )
    assert [image["name"] for image in out["images"]] == [
        "01.png", "02.png", "03.png", "04.png", "05.png"
    ]
    assert [image["template"] for image in out["images"]] == list(studio.PACK_TEMPLATES)
    assert out["ready"] == 5 and out["cost_inr"] == 0.0 and out["notes"] == []
    for image in out["images"]:
        copy = Path(image["path"])
        assert copy.is_file() and copy.parent == out_dir
        # The library row stays the record; the pack holds a copy of it, not a second file.
        row = library.get_asset(conn, image["asset_id"])
        assert Path(row["path"]) == Path(image["original"])
        assert copy != Path(image["original"])
        assert row["bytes"] == copy.stat().st_size == image["bytes"]
        assert image["expected"] == [image["width"], image["height"]]
        assert image["source"] == "local-graphics" and image["licence"] == studio.LOCAL_LICENCE
        assert image["index"] == int(copy.stem)


def test_the_pack_count_is_a_ceiling_and_not_a_target(conn, settings, tmp_path):
    """Four tiles were always offered; a piece with two drawable cards gets two, not four."""
    seed(conn, context={"numbers": ["Exports rose 4.2 per cent"], "quotes": []})
    out = studio.pack_images(
        conn, item_id="itm_c", out_dir=tmp_path / "p2", count=2, settings=settings,
        screenshot=browser_seam(),
    )
    assert len(out["images"]) == 2
    assert [image["template"] for image in out["images"]] == ["square", "wide"]


def test_a_pack_for_a_piece_with_nothing_to_show_says_so_rather_than_inventing(conn, settings, tmp_path):
    seed(conn, headline="", lead="", why="", context={}, key_points=[])
    out = studio.pack_images(
        conn, item_id="itm_c", out_dir=tmp_path / "p3", settings=settings,
        screenshot=browser_seam(),
    )
    assert out["images"] == [] and out["ready"] == 0
    assert any("nothing to draw" in note for note in out["notes"])
    assert any("no card could be drawn" in note for note in out["notes"])
    assert not list((tmp_path / "p3").iterdir()), "an empty pack holds no files"


def test_a_row_that_claims_a_missing_file_is_reported_not_copied(
    conn, settings, tmp_path, monkeypatch
):
    """The one case where the ledger and the disk disagree: say it, and ship nothing."""

    def lie(*_args, **_kwargs):
        return {
            "cards": [
                {
                    "template": "square", "role": "square", "status": "ready",
                    "path": str(tmp_path / "gone.png"), "width": 1080, "height": 1080,
                    "bytes": 4, "asset_id": "ast_gone", "alt": "", "size": [1080, 1080],
                }
            ],
            "item": {"item_id": "itm_c"}, "engine": {}, "made_at": NOW,
        }

    monkeypatch.setattr(studio, "make_cards", lie)
    out = studio.pack_images(
        conn, item_id="itm_c", out_dir=tmp_path / "p4", settings=settings
    )
    assert out["images"] == []
    assert any("the row says ready, the file is not there" in note for note in out["notes"])


# -- the owner's own picture ----------------------------------------------------


def adopt(conn, settings, *, item_id="itm_c", role="square", name="photo.png", size=(1200, 800)):
    """Drop a file in ``incoming``, adopt it, and return the asset id the owner would be told."""
    incoming = library.incoming_directory(item_id, settings)
    incoming.mkdir(parents=True, exist_ok=True)
    (incoming / name).write_bytes(png_bytes(*size))
    done = library.adopt_incoming(
        conn, settings=settings, item_id=item_id, role=role, apply=True
    )
    assert done["adopted"], "a dropped file the owner can name is the whole point of incoming/"
    return done["adopted"][0]


def test_an_adopted_photo_the_owner_chose_leads_the_pack(conn, settings, tmp_path):
    """§15's manual route has to end somewhere: a chosen file outranks a card the engine draws."""
    seed(conn)
    asset_id = adopt(conn, settings)
    library.select_asset(conn, asset_id, reason="the photograph the owner took")
    out = studio.pack_images(
        conn, item_id="itm_c", out_dir=tmp_path / "pack", count=4, settings=settings,
        screenshot=browser_seam(),
    )
    lead = out["images"][0]
    assert lead["asset_id"] == asset_id and lead["name"] == "01.png"
    assert (lead["width"], lead["height"]) == (1200, 800)
    assert lead["source"] == "manual" and lead["template"] == "" and lead["expected"] == []
    assert Path(lead["path"]).is_file() and Path(lead["path"]).parent == tmp_path / "pack"
    # The square card is still drawn and still on the ledger, but the slot it belongs to is taken, so it
    # is not shipped as a second picture for the same place.
    assert sum(1 for image in out["images"] if image["asset_id"] == asset_id) == 1
    assert [image["template"] for image in out["images"]] == ["", "wide", "story", "quote"]
    assert any("slot 'square' is filled by a chosen library image" in note for note in out["notes"])
    assert len(out["images"]) == 4
    assert all(image["index"] == number for number, image in enumerate(out["images"], start=1))


def test_a_chosen_file_says_whether_its_rights_were_reviewed(conn, settings, tmp_path):
    """A pack folder is what gets dragged into the app, so an open rights question belongs in it."""
    seed(conn)
    asset_id = adopt(conn, settings)
    library.select_asset(conn, asset_id)
    before = studio.pack_images(
        conn, item_id="itm_c", out_dir=tmp_path / "before", count=4, settings=settings,
        screenshot=browser_seam(),
    )
    assert before["images"][0]["rights_reviewed"] is False
    assert before["images"][0]["licence"] == ""
    assert any("rights review still outstanding" in note for note in before["notes"])

    library.mark_reviewed(conn, asset_id, licence="Owner's own photograph, no third party")
    after = studio.pack_images(
        conn, item_id="itm_c", out_dir=tmp_path / "after", count=4, settings=settings,
        screenshot=browser_seam(),
    )
    assert after["images"][0]["licence"] == "Owner's own photograph, no third party"
    assert after["images"][0]["rights_reviewed"] is True
    assert not any("outstanding" in note for note in after["notes"])


def test_a_choice_that_cannot_be_carried_is_reported_instead_of_vanishing(
    conn, settings, tmp_path
):
    """Adopt, choose, then delete the file: the pack must not pretend nothing was selected."""
    seed(conn)
    asset_id = adopt(conn, settings, role="featured")
    library.select_asset(conn, asset_id)
    row = library.get_asset(conn, asset_id)
    Path(row["path"]).unlink()
    out = studio.pack_images(
        conn, item_id="itm_c", out_dir=tmp_path / "gone", count=4, settings=settings,
        screenshot=browser_seam(),
    )
    assert asset_id not in {image["asset_id"] for image in out["images"]}
    assert any(f"{asset_id}: chosen in the library, not carried" in note for note in out["notes"])
    assert any("the row says ready, the file is not there" in note for note in out["notes"])


def test_a_selected_card_is_not_copied_twice_because_it_is_already_a_card(conn, settings, tmp_path):
    """``make_cards`` selects its own first ready card; that is not an owner's separate picture."""
    seed(conn)
    out = studio.pack_images(
        conn, item_id="itm_c", out_dir=tmp_path / "cards", count=4, settings=settings,
        screenshot=browser_seam(),
    )
    names = [image["name"] for image in out["images"]]
    assert names == ["01.png", "02.png", "03.png", "04.png"]
    assert len({image["asset_id"] for image in out["images"]}) == 4
    assert out["notes"] == []


def test_a_selected_file_that_is_not_a_picture_is_not_shipped_as_one(
    conn, settings, tmp_path
):
    """A pack lists images. A row whose file is a clip has to be refused by name, not relabelled."""
    seed(conn)
    asset_id = adopt(conn, settings, role="thumbnail")
    conn.execute("UPDATE media_assets SET kind = 'mp4' WHERE asset_id = ?", (asset_id,))
    conn.commit()
    library.select_asset(conn, asset_id)
    out = studio.pack_images(
        conn, item_id="itm_c", out_dir=tmp_path / "clip", count=4, settings=settings,
        screenshot=browser_seam(),
    )
    assert asset_id not in {image["asset_id"] for image in out["images"]}
    assert any("not a picture a pack can carry" in note for note in out["notes"])
    assert len(out["images"]) == 4 and all(image["template"] for image in out["images"])


# -- registering files that already exist --------------------------------------


def test_registering_existing_files_does_not_move_them(conn, settings, tmp_path):
    seed(conn)
    outside = tmp_path / "social" / "perchance.png"
    outside.parent.mkdir(parents=True, exist_ok=True)
    outside.write_bytes(png_bytes(1024, 1024))
    out = studio.register_existing(
        conn,
        paths=[outside, tmp_path / "never.png"],
        item_id="itm_c",
        role="carousel",
        provider="perchance",
        licence="",
        settings=settings,
    )
    assert out["count"] == 1 and outside.is_file(), "registered in place; a pack still points at it"
    assert out["refused"][0]["detail"] == "no such file"
    row = library.get_asset(conn, out["registered"][0]["asset_id"])
    assert row["path"] == str(outside) and row["provider"] == "perchance"
    assert row["licence"] == "" and "unstated" in library.render_markdown(row)
