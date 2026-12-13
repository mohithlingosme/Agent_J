"""Tests for :mod:`lexbrief.distribute.carousel`.

The deck has to survive two things at once: it is built by a module that has no image library and no
PDF library, and it is the file an owner uploads to a channel this platform cannot post to. So the
promises these tests hold are about the artifact rather than about an API call:

1. **The PNG is read, not trusted.** Every filter type PNG defines has to decode back to the samples it
   was filtered from, and a file this module cannot decode (palette, 16-bit, interlaced, truncated) is
   refused by name rather than embedded as a corrupt page.
2. **The PDF is checked, not assumed.** ``write_pdf`` reads the cross-reference table back and follows
   every entry to the object it claims to locate, and refuses to write a file that fails. An object
   number that is one out is invisible until a viewer says "damaged file". Where the machine has an
   unrelated PDF reader installed, the deck is run through *that* as well, because a writer checking its
   own arithmetic cannot notice arithmetic that is wrong in a way it agrees with.
3. **A deck is the brief.** Slides come from stored fields; a brief with two key points makes four
   pages, not eight pages of padding, and the closing page carries a link only when an origin exists.
4. **No browser is still a deliverable.** When the render is deferred or Chromium is missing, every
   page becomes a laid-out text page, the manifest says so per slide, and the PDF still opens.
5. **Nothing is invented to fill space, and nothing costs money.** ``cost_inr`` is 0 in every structure.
"""

from __future__ import annotations

import json
import re
import shutil
import struct
import subprocess
import zlib
from pathlib import Path

import pytest

from lexbrief.config import Settings
from lexbrief.creative import render as rendering
from lexbrief.distribute import carousel, pieces
from lexbrief.storage.repo import connect

HEADLINE = "Supreme Court hears the first AI liability case"
LEAD = "The court spent four hours on who is answerable when a model is wrong. It reserved judgment."
KEY_POINTS = [
    "The bench asked whether a developer or a deployer carries the duty of care.",
    "Two states have already filed model-credit rules this case would preempt.",
    "The registry's own report puts disputed filings up 4% year on year.",
]
WHY = "Whichever way it falls, every contract that ships a model gets rewritten."
STAMP = "2026-12-12T09:00:00+00:00"
URL = "https://mohiths-brief.pages.dev/brief/brf_c1.html"


@pytest.fixture()
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("LEXBRIEF_DATA_ROOT", str(tmp_path / "data"))
    return Settings.from_env()


@pytest.fixture()
def conn():
    connection = connect(":memory:")
    yield connection
    connection.close()


def add_brief(conn, brief_id, *, headline=HEADLINE, lead=LEAD, key_points=KEY_POINTS, why=WHY):
    """A stored brief with the fields a deck reads, and no content item — the common case."""
    event = f"evt_{brief_id}"
    conn.execute(
        "INSERT INTO events (event_id, domain, title, article_count, status, event_date,"
        " created_at, updated_at) VALUES (?, 'courts', 'x', 1, 'new', '2026-12-12', ?, ?)",
        (event, STAMP, STAMP),
    )
    conn.execute(
        "INSERT INTO briefs (brief_id, event_id, model, prompt_version, status, headline, lead, body,"
        " why_it_matters, key_points_json, caveats_json, source_count, review_status,"
        " publish_status, published_at, word_count, created_at, updated_at)"
        " VALUES (?, ?, 'deepseek-r1', 'v3', 'ok', ?, ?, 'Body.', ?, ?, '[]', 3, 'approved',"
        " 'published', ?, 588, ?, ?)",
        (
            brief_id,
            event,
            headline,
            lead,
            why,
            json.dumps(list(key_points or [])),
            STAMP,
            STAMP,
            STAMP,
        ),
    )
    conn.commit()
    return brief_id


@pytest.fixture()
def brief(conn):
    return add_brief(conn, "brf_c1")


# ----------------------------------------------------------------------------------------------- PNG


def _chunk(kind: bytes, body: bytes) -> bytes:
    return (
        struct.pack(">I", len(body))
        + kind
        + body
        + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
    )


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def make_png(
    width: int,
    height: int,
    *,
    colour: int = 2,
    filters: list[int] | None = None,
    value=None,
    bit_depth: int = 8,
    interlace: int = 0,
) -> bytes:
    """A real PNG, filtered row by row the way an encoder would, so decoding has something to prove.

    ``value(x, y, channel)`` picks the samples and ``filters`` names the filter type per row, which is
    how each of PNG's five schemes gets exercised against the module's own un-filtering.
    """
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[colour]
    picked = value or (lambda x, y, channel: (x * 9 + y * 5 + channel * 40 + 1) % 251)
    rows = bytearray()
    previous = bytes(width * channels)
    for y in range(height):
        line = bytes(picked(x, y, channel) for x in range(width) for channel in range(channels))
        kind = (filters[y] if filters else 0) % 5
        encoded = bytearray()
        for index, sample in enumerate(line):
            left = line[index - channels] if index >= channels else 0
            up = previous[index]
            upper_left = previous[index - channels] if index >= channels else 0
            if kind == 0:
                predictor = 0
            elif kind == 1:
                predictor = left
            elif kind == 2:
                predictor = up
            elif kind == 3:
                predictor = (left + up) >> 1
            else:
                predictor = _paeth(left, up, upper_left)
            encoded.append((sample - predictor) & 0xFF)
        rows.append(kind)
        rows += encoded
        previous = line
    ihdr = struct.pack(">IIBBBBB", width, height, bit_depth, colour, 0, 0, interlace)
    return (
        carousel.PNG_SIGNATURE
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(bytes(rows), 6))
        + _chunk(b"IEND", b"")
    )


def test_a_plain_rgb_png_reports_the_size_and_colour_the_file_itself_states():
    header = carousel.png_header(make_png(12, 7, colour=2))
    assert (header["width"], header["height"]) == (12, 7)
    assert header["colour"] == 2
    assert carousel.PNG_CHANNELS[header["colour"]] == 3


@pytest.mark.parametrize("kind", [0, 1, 2, 3, 4])
def test_every_png_filter_decodes_back_to_the_samples_it_was_filtered_from(kind):
    width, height = 9, 5
    picked = lambda x, y, channel: (x * 13 + y * 29 + channel * 71 + 3) % 256
    expected = bytes(
        picked(x, y, channel)
        for y in range(height)
        for x in range(width)
        for channel in range(3)
    )
    image = carousel.png_pixels(
        make_png(width, height, colour=2, filters=[kind] * height, value=picked)
    )
    assert image["rgb"] == expected
    assert image["filters"] == {str(kind): height}


def test_transparency_is_split_into_a_colour_plane_and_a_mask():
    width, height = 6, 4
    payload = make_png(
        width,
        height,
        colour=6,
        filters=[4] * height,
        value=lambda x, y, channel: (30 + channel * 60 + x * 7 + y * 11) % 256,
    )
    image = carousel.png_pixels(payload)
    assert image["colour"] == 6
    assert len(image["rgb"]) == width * height * 3
    assert len(image["alpha"]) == width * height
    assert image["rgb"][:3] == bytes([30, 90, 150])
    assert image["alpha"][0] == 210


def test_greyscale_becomes_three_channels_because_pdf_wants_three():
    image = carousel.png_pixels(make_png(5, 3, colour=0, value=lambda x, y, c: 40 + x * 10))
    assert image["alpha"] == b""
    assert image["rgb"][:3] == bytes([40, 40, 40])
    assert len(image["rgb"]) == 5 * 3 * 3


def test_greyscale_with_alpha_keeps_both_planes():
    image = carousel.png_pixels(
        make_png(5, 3, colour=4, filters=[2] * 3, value=lambda x, y, c: 20 + x * 5 + c)
    )
    assert len(image["rgb"]) == 5 * 3 * 3
    assert len(image["alpha"]) == 5 * 3
    assert image["rgb"][3:6] == bytes([25, 25, 25])
    assert image["alpha"][1] == 26


def test_an_opaque_png_is_handed_to_the_reader_without_being_decoded_here():
    payload = make_png(20, 11, colour=2, filters=[4] * 11)
    recipe = carousel.png_image(payload)
    assert recipe["route"] == "predictor"
    assert recipe["colors"] == 3 and recipe["colorspace"] == "/DeviceRGB"
    assert recipe["predictor"] == 15
    assert recipe["smask"] == b""
    # The stream is PNG's own IDAT bytes. A PDF /Predictor 15 stream and a PNG scanline stream are the
    # same encoding, which is the only reason this module can embed a card without an image library.
    assert recipe["stream"] == carousel._png_idat(payload)


def test_a_grey_opaque_png_goes_the_same_way_with_the_grey_colour_space():
    recipe = carousel.png_image(make_png(8, 6, colour=0))
    assert recipe["route"] == "predictor"
    assert recipe["colors"] == 1 and recipe["colorspace"] == "/DeviceGray"


def test_a_transparent_png_cannot_take_the_fast_route():
    recipe = carousel.png_image(make_png(16, 9, colour=6, filters=[1] * 9))
    assert recipe["route"] == "decoded"
    assert recipe["colors"] == 3
    assert recipe["predictor"] == 0
    assert recipe["smask"], "an RGBA card must arrive with its soft mask, not with the alpha dropped"


@pytest.mark.parametrize(
    ("payload", "why"),
    [
        (b"GIF89a" + b"\x00" * 40, "signature"),
        (make_png(4, 4, bit_depth=16), "16-bit"),
        (make_png(4, 4, interlace=1), "interlaced"),
        (make_png(4, 4, colour=3), "palette"),
    ],
)
def test_a_png_this_module_cannot_decode_is_refused_by_name(payload, why):
    with pytest.raises(carousel.CarouselError) as caught:
        carousel.png_header(payload)
    assert caught.value.kind == "bad_image"
    assert why in str(caught.value).lower()


def test_a_file_with_no_ihdr_is_refused():
    naked = carousel.PNG_SIGNATURE + _chunk(b"IEND", b"")
    with pytest.raises(carousel.CarouselError, match="IHDR"):
        carousel.png_header(naked)


def test_a_png_cut_off_before_its_iend_is_refused_rather_than_half_read():
    payload = make_png(4, 4)
    with pytest.raises(carousel.CarouselError, match="IEND"):
        carousel.png_header(payload[: len(payload) - 12])


def test_a_chunk_whose_length_lies_about_its_body_is_refused():
    payload = make_png(4, 4)
    tampered = payload[: len(carousel.PNG_SIGNATURE)] + b"\x00\x00\x00\x40" + payload[12:]
    with pytest.raises(carousel.CarouselError, match="cut short"):
        carousel.png_header(tampered)


def test_a_misaligned_chunk_is_named_by_position_because_its_four_bytes_are_pixel_data():
    """A refusal the owner reads has to be readable.

    Once a length field overstates its chunk, the walker lands mid-stream and the next four bytes are
    whatever the pixel data happened to contain. Those bytes are not a chunk name, and putting them in
    the message would carry control characters into ``slides.json``, the manifest and the admin panel.
    The byte offset is the honest name for it.
    """
    payload = make_png(4, 4)
    tampered = payload[: len(carousel.PNG_SIGNATURE)] + b"\x00\x00\x00\x40" + payload[12:]
    with pytest.raises(carousel.CarouselError) as caught:
        carousel.png_header(tampered)
    message = str(caught.value)
    assert "is cut short" in message
    assert "chunk at byte" in message, message
    assert message.isprintable(), repr(message)


def test_a_real_card_at_the_size_the_renderer_produces_embeds_through_the_fast_route():
    """The production case: 1080×1080, filtered, several zlib blocks.

    Small fixtures hide a file that only behaves itself at scale, and this is the route every approved
    deck takes when Chromium is available — the one that must cost nothing to decode here.
    """
    report = carousel.png_image(make_png(1080, 1080, colour=2, filters=[4] * 1080))
    assert report["route"] == "predictor"
    assert (report["width"], report["height"]) == (1080, 1080)
    assert report["smask"] == b""
    assert report["stream"] and len(report["stream"]) < 1080 * 1080 * 3


def test_a_png_with_no_pixel_data_at_all_is_refused():
    empty = carousel.PNG_SIGNATURE + _chunk(
        b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0)
    ) + _chunk(b"IEND", b"")
    with pytest.raises(carousel.CarouselError, match="no pixel data"):
        carousel.png_image(empty)


def test_pixel_data_shorter_than_the_rows_need_is_refused():
    short = (
        carousel.PNG_SIGNATURE
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(b"\x00" * 20))
        + _chunk(b"IEND", b"")
    )
    with pytest.raises(carousel.CarouselError, match="fewer than"):
        carousel.png_pixels(short)


def test_an_unknown_filter_byte_is_refused_not_guessed():
    row = b"\x09" + bytes(range(1, 7))  # filter type 9, which PNG never defined, plus a 2×3 row
    bad = (
        carousel.PNG_SIGNATURE
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(row + row))
        + _chunk(b"IEND", b"")
    )
    with pytest.raises(carousel.CarouselError, match="filter type 9"):
        carousel.png_pixels(bad)


# -------------------------------------------------------------------------------------------- text


def test_the_width_table_covers_every_printable_ascii_code_once():
    assert len(carousel._HELVETICA) == 126 - 32 + 1


def test_hello_measures_the_width_adobe_publishes_for_helvetica():
    # H 722 + e 556 + l 222 + l 222 + o 556 = 2278/1000 × 60 pt.
    assert round(carousel._width("Hello", 60), 2) == 136.68


def test_bold_measures_wider_than_regular_rather_than_the_same():
    assert carousel._width("Supreme Court", 40, bold=True) > carousel._width("Supreme Court", 40)


def test_a_narrow_letter_is_measured_narrow_and_a_wide_one_wide():
    assert round(carousel._width("i", 100), 2) == 22.2
    assert round(carousel._width("W", 100), 2) == 94.4


def test_curly_quotes_dashes_and_the_rupee_sign_are_written_out_and_reported():
    text, notes = carousel.latinise("“Section 37” — the ₹1,200 crore order…")
    assert text == '"Section 37" -- the Rs.1,200 crore order...'
    assert any("“" in note for note in notes)
    assert any("₹" in note for note in notes)


def test_a_character_the_font_has_no_glyph_for_becomes_a_question_mark_and_says_which():
    text, notes = carousel.latinise("bench \u0939 held")
    assert "?" in text
    assert any("no glyph" in note and "U+0939" in note for note in notes)


def test_whitespace_is_collapsed_because_a_pdf_string_is_drawn_on_one_line():
    text, notes = carousel.latinise("one\n\ttwo   three")
    assert text == "one two three"
    assert notes == []


def test_wrapping_never_returns_a_line_wider_than_the_box():
    sentence = " ".join(f"word{index}" for index in range(60))
    lines = carousel.wrap(sentence, 300.0, 24.0)
    assert len(lines) > 1
    assert all(carousel._width(line, 24.0) <= 300.0 for line in lines)


def test_a_word_wider_than_the_box_stays_on_its_own_line_instead_of_being_dropped():
    assert carousel.wrap("antidisestablishmentarianism short", 40.0, 24.0) == [
        "antidisestablishmentarianism",
        "short",
    ]


# -------------------------------------------------------------------------------------------- deck


def test_the_deck_is_the_stored_pieces_own_words(conn, brief):
    slides = carousel.deck(conn, brief, url=URL)
    assert [slide.kind for slide in slides] == ["cover", "point", "point", "point", "close"]
    assert slides[0].title == HEADLINE
    assert LEAD.split(". ")[0] + "." in " ".join(slides[0].lines)
    for slide, point in zip(slides[1:4], KEY_POINTS):
        assert slide.title == point
    assert slides[-1].lines == [URL]


def test_a_brief_with_no_content_item_has_no_stored_domain_and_says_brief(conn, brief):
    # The domain lives on the content item, and this brief has none. Inventing one from the event's own
    # column would be a second opinion about the piece, so the kicker falls back to the item kind.
    slides = carousel.deck(conn, brief)
    assert slides[0].kicker == "brief"


def test_the_slide_limit_counts_the_middle_pages_not_the_bookends(conn, brief):
    slides = carousel.deck(conn, brief, limit=carousel.BOOKEND_PAGES + 1)
    assert [slide.kind for slide in slides] == ["cover", "point", "close"]
    assert slides[1].title == KEY_POINTS[0]


def test_indices_are_continuous_after_the_limit_is_applied(conn, brief):
    slides = carousel.deck(conn, brief, limit=4)
    assert [slide.index for slide in slides] == list(range(1, len(slides) + 1))


def test_a_short_brief_makes_a_short_deck_rather_than_padding(conn):
    add_brief(conn, "brf_c4", key_points=["Only one point."], why="")
    slides = carousel.deck(conn, "brf_c4")
    assert len(slides) == 3
    assert slides[1].title == "Only one point."


def test_a_brief_with_no_key_points_carries_its_own_why_it_matters_line_and_says_so(conn):
    add_brief(conn, "brf_c2", key_points=[], why=WHY)
    slides = carousel.deck(conn, "brf_c2")
    assert [slide.kind for slide in slides] == ["cover", "point", "close"]
    assert slides[1].title == WHY
    assert any("no key points" in note for note in slides[1].notes)


def test_the_closing_page_carries_no_link_when_no_origin_is_configured(conn, brief):
    slides = carousel.deck(conn, brief)
    assert slides[-1].lines == []
    assert any("LEXBRIEF_PUBLIC_BASE_URL" in note for note in slides[-1].notes)


def test_every_page_is_branded_and_numbered(conn, brief):
    slides = carousel.deck(conn, brief, url=URL)
    assert all(slide.footer for slide in slides)
    assert all(slide.alt for slide in slides)
    assert "1 of 3" in slides[1].kicker and "3 of 3" in slides[3].kicker


def test_a_brief_with_nothing_stored_to_say_is_refused(conn):
    add_brief(conn, "brf_c3", headline="", lead="")
    with pytest.raises(carousel.CarouselError) as caught:
        carousel.deck(conn, "brf_c3")
    assert caught.value.kind == "nothing_to_say"


def test_a_brief_that_is_not_in_the_database_is_refused(conn):
    with pytest.raises(carousel.CarouselError) as caught:
        carousel.deck(conn, "brf_missing")
    assert caught.value.kind == "missing_brief"


def test_alt_lines_number_every_slide_and_add_no_words_of_their_own(conn, brief):
    slides = carousel.deck(conn, brief, url=URL)
    lines = carousel.alt_lines(slides)
    assert len(lines) == len(slides)
    assert lines[0].startswith("1. Cover slide:")
    assert lines[-1].startswith(f"{len(slides)}. Closing slide:")
    assert URL in lines[-1]


# ------------------------------------------------------------------------------------------- the PDF


def two_slides():
    return [
        carousel.Slide(
            index=1, kind="cover", title="A headline", kicker="courts", footer="MOHITH'S BRIEF"
        ),
        carousel.Slide(index=2, kind="point", title="A point", kicker="courts - 1 of 1"),
    ]


def deck_bytes(slides=None):
    pages = [carousel._text_page(slide, 810, 810)[0] for slide in (slides or two_slides())]
    return carousel.assemble_pdf(pages, title="A headline")


def test_a_text_deck_writes_one_page_per_slide_and_reads_itself_back(tmp_path):
    report = carousel.write_pdf(two_slides(), tmp_path / "deck.pdf", title="A headline")
    assert report["pages"] == 2
    assert report["text_pages"] == 2 and report["images"] == 0
    assert report["validated"] is True
    assert report["version"] == "1.4"
    payload = (tmp_path / "deck.pdf").read_bytes()
    check = carousel.inspect_pdf(payload)
    assert check["ok"] is True and check["pages"] == 2
    assert payload.startswith(b"%PDF-1.4")
    assert payload.rstrip().endswith(b"%%EOF")


def test_the_catalog_the_pages_node_and_the_kids_all_agree(tmp_path):
    carousel.write_pdf(two_slides(), tmp_path / "deck.pdf", title="Deck title")
    payload = (tmp_path / "deck.pdf").read_bytes()
    assert b"/Type /Catalog /Pages 2 0 R" in payload
    assert b"/Type /Pages /Kids [" in payload
    assert b"/Count 2" in payload
    assert payload.count(b"/Type /Page /Parent 2 0 R") == 2
    assert payload.count(b"/Contents ") == 2
    assert b"/BaseFont /Helvetica " in payload
    assert b"/BaseFont /Helvetica-Bold " in payload
    assert b"/Title (Deck title)" in payload
    assert b"/Producer (LexBrief" in payload
    assert b"/Root 1 0 R /Info 5 0 R" in payload


def test_a_picture_page_still_carries_its_words_as_an_invisible_text_layer(tmp_path):
    """Five 1080² cards are five photographs unless the text is put back.

    ``3 Tr`` is PDF's invisible text mode — the mechanism an OCR layer uses — so the deck a document post
    indexes, and a screen reader speaks, is the deck the brief contains. Nothing new is written: the
    layer is the slide's own stored strings.
    """
    png = tmp_path / "card.png"
    png.write_bytes(make_png(200, 200, colour=2))
    slide = carousel.Slide(
        index=1,
        kind="point",
        title=HEADLINE,
        kicker="courts",
        lines=[LEAD],
        footer="MOHITH'S BRIEF",
        image=str(png),
    )
    report = carousel.write_pdf([slide], tmp_path / "deck.pdf")
    assert (report["images"], report["text_pages"]) == (1, 0)
    payload = (tmp_path / "deck.pdf").read_bytes()
    assert payload.count(b"3 Tr") >= 3, "one invisible block per text block"
    assert b"(Supreme Court" in payload and b"(The court spent" in payload
    assert b"MOHITH'S BRIEF)" in payload
    assert carousel.inspect_pdf(payload)["ok"] is True


def test_the_invisible_layer_is_written_at_a_size_that_stays_on_the_page():
    slide = carousel.Slide(index=1, kind="point", title=HEADLINE, lines=[LEAD, WHY, WHY, WHY])
    body = carousel._invisible_layer(slide, 777.6, 777.6).decode("latin-1")
    sizes = {int(m) for m in re.findall(r"/F1 (\d+) Tf", body)}
    assert len(sizes) == 1, "one size for the whole layer"
    size = sizes.pop()
    lines = body.count("Tj")
    assert size * 1.24 * lines <= 777.6 - 2 * round(777.6 * 0.09, 2) + 1e-6
    assert body.count("BT") == body.count("ET") == body.count("3 Tr")


def test_a_slide_with_no_words_gives_a_picture_page_no_text_layer_at_all():
    assert carousel._invisible_layer(carousel.Slide(index=1, kind="point"), 777.6, 777.6) == b""


def test_a_page_too_small_for_even_nine_point_text_breaks_a_long_word_rather_than_losing_it():
    """Nothing is thrown away to make a layout fit.

    A 300 px card is a 216 pt page, and this URL needs 187 pt at the smallest size the font ladder
    allows. Breaking it costs an owner a retype when they copy the link; dropping the tail would cost
    the reader a page that lies about where the brief lives.
    """
    slide = carousel.Slide(index=1, kind="close", lines=[URL])
    layer = carousel._invisible_layer(slide, 216, 216).decode("latin-1")
    assert "/F1 9 Tf" in layer
    drawn = "".join("".join(found) for found in re.findall(r"\((.*?)\) Tj", layer))
    assert drawn == URL


def test_a_slide_with_a_rendered_card_becomes_a_page_of_that_picture(tmp_path):
    png = tmp_path / "card.png"
    png.write_bytes(make_png(1080, 1080, colour=2))
    slide = carousel.Slide(index=1, kind="cover", title="A headline", image=str(png))
    report = carousel.write_pdf([slide], tmp_path / "deck.pdf")
    assert report["pages"] == 1 and report["images"] == 1
    assert report["image_routes"] == {"predictor": 1}
    payload = (tmp_path / "deck.pdf").read_bytes()
    assert b"/Subtype /Image /Width 1080 /Height 1080 /ColorSpace /DeviceRGB" in payload
    assert b"/Predictor 15 /Colors 3 /BitsPerComponent 8 /Columns 1080" in payload
    # The page is the picture's own size converted to points: 1080 px × 0.72 = 777.6 pt.
    assert b"/MediaBox [0 0 777.6 777.6]" in payload


def test_a_tall_story_card_makes_a_tall_page_rather_than_a_squashed_one(tmp_path):
    png = tmp_path / "card.png"
    png.write_bytes(make_png(1080, 1920, colour=2))
    carousel.write_pdf(
        [carousel.Slide(index=1, kind="point", title="x", image=str(png))], tmp_path / "deck.pdf"
    )
    assert b"/MediaBox [0 0 777.6 1382.4]" in (tmp_path / "deck.pdf").read_bytes()


def test_a_card_with_transparency_gains_a_soft_mask_object(tmp_path):
    png = tmp_path / "card.png"
    png.write_bytes(make_png(40, 30, colour=6, filters=[1] * 30))
    report = carousel.write_pdf(
        [carousel.Slide(index=1, kind="point", title="x", image=str(png))], tmp_path / "deck.pdf"
    )
    assert report["image_routes"] == {"decoded": 1}
    payload = (tmp_path / "deck.pdf").read_bytes()
    assert b"/ColorSpace /DeviceGray" in payload
    assert b"/SMask " in payload
    assert b"/Predictor 15" not in payload


def test_a_card_that_is_not_a_png_becomes_a_text_page_and_says_so(tmp_path):
    broken = tmp_path / "card.png"
    broken.write_bytes(carousel.PNG_SIGNATURE + b"junk")
    slide = carousel.Slide(index=1, kind="cover", title="A headline", image=str(broken))
    report = carousel.write_pdf([slide], tmp_path / "deck.pdf")
    assert (report["pages"], report["images"], report["text_pages"]) == (1, 0, 1)
    assert slide.render_status == "unreadable"
    assert any("drawn as text" in note for note in slide.notes)
    assert carousel.inspect_pdf((tmp_path / "deck.pdf").read_bytes())["ok"] is True


def test_a_slide_pointing_at_a_file_that_is_not_there_is_laid_out_as_text(tmp_path):
    slide = carousel.Slide(index=1, kind="point", title="x", image=str(tmp_path / "nope.png"))
    assert slide.has_image is False
    report = carousel.write_pdf([slide], tmp_path / "deck.pdf")
    assert report["text_pages"] == 1


def test_an_empty_deck_is_refused_before_anything_is_written(tmp_path):
    with pytest.raises(carousel.CarouselError) as caught:
        carousel.write_pdf([], tmp_path / "deck.pdf")
    assert caught.value.kind == "empty_deck"
    assert not (tmp_path / "deck.pdf").exists()


def test_a_deck_assembled_with_a_failing_check_is_not_written(tmp_path, monkeypatch):
    """The reader is consulted before the file appears, so a broken deck can never be handed over.

    The fault is injected into the assembly rather than into the file on disk, because the promise under
    test is that ``write_pdf`` will not write what it can see is wrong.
    """
    real = carousel.inspect_pdf

    def lying(payload: bytes) -> dict:
        report = dict(real(payload))
        if report["ok"]:
            report.update(ok=False, detail="injected fault")
        return report

    monkeypatch.setattr(carousel, "inspect_pdf", lying)
    with pytest.raises(carousel.CarouselError) as caught:
        carousel.write_pdf(two_slides(), tmp_path / "deck.pdf")
    assert caught.value.kind == "bad_pdf"
    assert "injected fault" in str(caught.value)
    assert not (tmp_path / "deck.pdf").exists()


@pytest.mark.parametrize(
    "damage",
    ["header", "pointer", "offset", "root", "catalog_body", "kid_type", "count", "kid_references"],
)
def test_inspection_catches_the_ways_a_pdf_can_be_broken(damage):
    """Each case breaks exactly one thing, and without changing the file's length.

    An edit that shifts bytes would leave ``startxref`` pointing at the wrong place, and the inspection
    would then refuse the file for a reason the case is not about. Same-width substitutions are also how
    these faults appear in practice: the writer gets the structure right to within a character or two.
    """
    payload = deck_bytes()["bytes"]
    if damage == "header":
        payload = b"%JOSD" + payload[5:]
    elif damage == "pointer":
        payload = payload.replace(b"startxref", b"startxrefX")
    elif damage == "offset":
        free = payload.find(b"0000000000 65535 f \n")
        payload = payload[: free + 20] + b"9999" + payload[free + 24 :]
    elif damage == "root":
        payload = payload.replace(b"/Root 1 0 R", b"/Root 7 0 R")
    elif damage == "catalog_body":
        # An object number the table resolves is not the same as an object of the type the file then
        # uses it as, which is precisely what poppler calls "Catalog object is wrong type".
        payload = payload.replace(b"<< /Type /Catalog", b"(x)/Type /Catalog")
    elif damage == "kid_type":
        payload = payload.replace(b"/Type /Page /Parent", b"/Type /Pages/Parent")
    elif damage == "count":
        payload = payload.replace(b"/Count 2", b"/Count 3")
    else:
        payload = payload.replace(b"/Kids [7 0 R 9 0 R]", b"/Kids [7 9        ]")
    if damage != "pointer":
        assert len(payload) == len(deck_bytes()["bytes"]), "one fault, not a shifted table"
    report = carousel.inspect_pdf(payload)
    assert report["ok"] is False
    assert report["detail"]


def test_inspection_names_the_pages_node_faults_it_could_otherwise_pass():
    """The faults that leave a file whose every offset is right and which still shows no pages.

    ``/Kids [7 9]`` was a real bug in this writer. So was an object body written without its
    ``<< >>`` wrappers — invisible to a checker that only follows offsets, and fatal in a viewer.
    """
    bare = carousel.inspect_pdf(
        deck_bytes()["bytes"].replace(b"/Kids [7 0 R 9 0 R]", b"/Kids [7 9        ]")
    )
    assert bare["ok"] is False
    assert "counts 2 but its /Kids hold 0" in bare["detail"]
    miscounted = carousel.inspect_pdf(deck_bytes()["bytes"].replace(b"/Count 2", b"/Count 3"))
    assert miscounted["ok"] is False
    assert "counts 3 but its /Kids hold 2" in miscounted["detail"]
    not_a_page = carousel.inspect_pdf(
        deck_bytes()["bytes"].replace(b"/Type /Page /Parent", b"/Type /Pages/Parent")
    )
    assert not_a_page["ok"] is False
    assert "is listed as a page but is not a /Page dictionary" in not_a_page["detail"]
    no_content = carousel.inspect_pdf(
        deck_bytes()["bytes"].replace(b"/Contents 6 0 R", b"/Contents 0 6 R")
    )
    assert no_content["ok"] is False
    assert "no /Contents stream to draw" in no_content["detail"]
    not_a_dict = carousel.inspect_pdf(
        deck_bytes()["bytes"].replace(b"<< /Type /Catalog", b"(x)/Type /Catalog")
    )
    assert not_a_dict["ok"] is False
    assert "is not a /Catalog dictionary" in not_a_dict["detail"]


def test_the_pages_node_lists_its_children_as_indirect_references():
    body = re.search(rb"/Type /Pages /Kids \[([^\]]*)\]", deck_bytes()["bytes"]).group(1)
    assert body == b"7 0 R 9 0 R"


def test_inspection_reports_what_a_good_file_is_rather_than_only_that_it_parsed():
    check = carousel.inspect_pdf(deck_bytes()["bytes"])
    assert check["ok"] is True
    assert check["pages"] == 2
    assert check["entries"] == check["objects"]
    assert "2 page(s)" in check["detail"]


def test_a_wrapped_line_is_drawn_below_the_line_it_wraps_from_not_on_top_of_it():
    """A block of wrapped text has to occupy one baseline per line.

    Writing a separate ``BT``/``ET`` per line with the same ``Tm`` y — which is what a loop over the
    lines looks like at a glance — puts every character of the second line on top of the first. The page
    still opens, still has the right objects, and reads as noise, so only the text operators can prove
    the layout.
    """
    slide = carousel.Slide(index=1, kind="cover", title=HEADLINE, kicker="courts", lines=[LEAD])
    body = carousel._text_page(slide, 810, 810)[0].operations.decode("latin-1")
    blocks = [b for b in re.findall(r"BT(.*?)ET", body, re.S) if "Tj" in b]
    assert len(blocks) >= 3, "kicker, headline, body and footer"
    assert any(b.count("Tj") > 1 for b in blocks), "the headline needs to wrap for this to mean anything"
    for block in blocks:
        assert block.count("Tm") == 1, "one text object per block, advancing with T*"
        if "TL" not in block:
            continue  # the page number is drawn on its own, in the footer band, and never wraps
        assert block.count("T*") == block.count("Tj")
        size = float(re.search(r"/F\d ([\d.]+) Tf", block).group(1))
        assert float(re.search(r"([\d.]+) TL", block).group(1)) == pytest.approx(size * 1.24)
    placed = [float(y) for _, y in re.findall(r"1 0 0 1 ([-\d.]+) ([-\d.]+) Tm", body)]
    assert len(set(placed)) == len(placed), "no two blocks may share a baseline"
    # 118.9 is the footer floor for this page size (9% of 810, plus 46): the brand line and the page
    # number sit below it, and the slide's own text has to descend above it.
    content = [value for value in placed if value > 118.9]
    assert len(content) >= 3
    assert all(a > b for a, b in zip(content, content[1:])), "the slide's blocks descend"


def test_every_declared_stream_length_is_the_exact_byte_count_the_reader_needs():
    payload = deck_bytes()["bytes"]
    pairs = 0
    for match in re.finditer(rb"/Length (\d+) >>\nstream\n", payload):
        start = match.end()
        end = payload.find(b"\nendstream", start)
        assert end > start
        assert int(match.group(1)) == end - start
        pairs += 1
    assert pairs == 2, "one content stream per page"


def test_a_page_carries_the_words_of_its_slide_and_escapes_the_ones_and_parentheses():
    slide = carousel.Slide(index=1, kind="point", title="Order (No. 1) \\ reserved")
    page, notes = carousel._text_page(slide, 810, 810)
    body = page.operations.decode("latin-1")
    assert r"(Order \(No. 1\) \\ reserved)" in body
    assert "/F1 48 Tf" in body
    assert body.count("BT") == body.count("ET")
    assert notes == []


def test_a_text_page_that_cannot_fit_its_body_says_so_instead_of_running_under_the_footer():
    slide = carousel.Slide(
        index=1,
        kind="point",
        title="A headline short enough",
        lines=["Some body text that has nowhere left to go."],
    )
    page, notes = carousel._text_page(slide, 400, 200)
    assert any("overflow" in note for note in notes)
    assert b"BT" in page.operations


def test_a_slide_with_no_words_still_produces_a_page_rather_than_nothing():
    page, notes = carousel._text_page(carousel.Slide(index=1, kind="point"), 810, 810)
    assert page.operations
    assert notes == []


def test_a_slide_mapping_is_accepted_where_a_slide_would_be(tmp_path):
    report = carousel.write_pdf([{"index": 1, "kind": "point", "title": "x"}], tmp_path / "d.pdf")
    assert report["pages"] == 1


def test_the_report_times_its_own_assembly_so_a_slow_deck_is_not_mistaken_for_a_hung_one(tmp_path):
    """The transparent route costs microseconds and the alpha route about a second a page.

    That difference is a property of decoding PNG filters in pure Python, and the only honest way to
    carry it into the manifest is to measure it rather than promise a number.
    """
    png = tmp_path / "card.png"
    png.write_bytes(make_png(80, 60, colour=6, filters=[4] * 60))
    slide = carousel.Slide(index=1, kind="point", title="x", image=str(png))
    report = carousel.write_pdf([slide], tmp_path / "deck.pdf")
    assert isinstance(report["seconds"], float) and report["seconds"] >= 0.0
    assert f"assembled in {report['seconds']} s" in "\n".join(carousel.render_markdown({"pdf": report}))


def test_a_manifest_with_no_timing_says_nothing_about_timing(tmp_path):
    lines = carousel.render_markdown({"pdf": {"pages": 1, "bytes": 10}, "slides": []})
    assert not any("assembled in" in line for line in lines)


# ------------------------------------------------------------------------------------------ build


class FakeRender:
    """A graphics engine that writes real PNGs, so the PDF path is exercised end to end."""

    def __init__(self, *, colour=2, status=None, detail=""):
        self.colour = colour
        self.status = status
        self.detail = detail
        self.calls: list[dict] = []

    def __call__(self, svg, destination, *, width, height, settings=None):
        self.calls.append({"width": width, "height": height, "svg": svg})
        target = Path(destination)
        if self.status is not None and self.status != rendering.STATUS_READY:
            return rendering.RenderResult(self.status, engine="fake", detail=self.detail or self.status)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(make_png(min(width, 64), min(height, 64), colour=self.colour))
        return rendering.RenderResult(
            rendering.STATUS_READY,
            path=str(target),
            bytes=target.stat().st_size,
            width=width,
            height=height,
            engine="fake",
        )


def test_build_writes_the_deck_the_slides_and_a_manifest_that_agrees_with_both(
    conn, settings, brief, tmp_path
):
    out = tmp_path / "linkedin"
    shot = FakeRender()
    summary = carousel.build(conn, settings, brief_id=brief, out_dir=out, url=URL, render_svg=shot)
    assert (out / "carousel.pdf").is_file()
    assert (out / "slides.json").is_file()
    assert len(list((out / "slides").glob("slide-*.png"))) == len(summary["slides"])
    assert summary["pdf"]["pages"] == len(summary["slides"])
    assert len(shot.calls) == len(summary["slides"])
    assert {call["width"] for call in shot.calls} == {1080}
    assert summary["made_by"]["image_slides"] == len(summary["slides"])
    assert summary["made_by"]["text_slides"] == 0
    assert summary["url_used"] == URL
    assert summary["platform"] == "linkedin"
    assert summary["headline"] == HEADLINE
    assert carousel.inspect_pdf((out / "carousel.pdf").read_bytes())["ok"] is True


def test_build_writes_alt_text_for_every_page(conn, settings, brief, tmp_path):
    out = tmp_path / "linkedin"
    summary = carousel.build(
        conn, settings, brief_id=brief, out_dir=out, url=URL, render_svg=FakeRender()
    )
    lines = (out / "alt.txt").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == summary["alt_lines"] == len(summary["slides"])
    assert lines[0].startswith("1. ")


def test_a_deferred_render_still_produces_a_pdf_and_names_the_reason(conn, settings, brief, tmp_path):
    out = tmp_path / "linkedin"
    shot = FakeRender(status=rendering.STATUS_DEFERRED, detail="312 MB free, below the 900 MB floor")
    summary = carousel.build(conn, settings, brief_id=brief, out_dir=out, url=URL, render_svg=shot)
    assert summary["made_by"]["image_slides"] == 0
    assert summary["made_by"]["text_slides"] == len(summary["slides"])
    assert summary["made_by"]["engine"] == "pdf-text"
    assert all("below the" in " ".join(slide["notes"]) for slide in summary["slides"])
    assert summary["pdf"]["pages"] == len(summary["slides"])
    assert not list((out / "slides").glob("slide-*.png"))
    assert carousel.inspect_pdf((out / "carousel.pdf").read_bytes())["ok"] is True


def test_no_browser_at_all_still_produces_an_uploadable_deck(conn, settings, brief, tmp_path):
    out = tmp_path / "linkedin"
    shot = FakeRender(status=rendering.STATUS_UNAVAILABLE, detail="no chromium on this machine")
    summary = carousel.build(conn, settings, brief_id=brief, out_dir=out, render_svg=shot)
    assert summary["pdf"]["validated"] is True
    assert summary["pdf"]["images"] == 0


def test_a_transparent_card_is_embedded_through_the_decode_route(conn, settings, brief, tmp_path):
    out = tmp_path / "linkedin"
    summary = carousel.build(
        conn, settings, brief_id=brief, out_dir=out, render_svg=FakeRender(colour=6)
    )
    assert summary["made_by"]["routes"] == {"decoded": len(summary["slides"])}
    assert (out / "carousel.pdf").stat().st_size > 1000


def test_a_story_template_would_make_tall_pages(conn, settings, brief, tmp_path):
    out = tmp_path / "linkedin"
    summary = carousel.build(
        conn,
        settings,
        brief_id=brief,
        out_dir=out,
        template_name="story",
        render_svg=FakeRender(),
    )
    assert summary["made_by"]["image_slides"] == len(summary["slides"])


def test_the_manifest_costs_nothing_anywhere(conn, settings, brief, tmp_path):
    out = tmp_path / "linkedin"
    summary = carousel.build(
        conn, settings, brief_id=brief, out_dir=out, url=URL, render_svg=FakeRender()
    )
    assert summary["cost_inr"] == 0.0
    stored = json.loads((out / "slides.json").read_text(encoding="utf-8"))
    assert stored["cost_inr"] == 0.0
    assert stored == summary


def test_build_fails_loudly_for_a_brief_with_nothing_to_say(conn, settings, tmp_path):
    add_brief(conn, "brf_c9", headline="", lead="")
    out = tmp_path / "linkedin"
    with pytest.raises(carousel.CarouselError) as caught:
        carousel.build(
            conn, settings, brief_id="brf_c9", out_dir=out, render_svg=FakeRender()
        )
    assert caught.value.kind == "nothing_to_say"
    assert not (out / "carousel.pdf").exists()


# ------------------------------------------------------------------------------------- reporting


def test_render_markdown_states_the_pages_the_font_and_what_was_verified(
    conn, settings, brief, tmp_path
):
    summary = carousel.build(
        conn, settings, brief_id=brief, out_dir=tmp_path / "linkedin", url=URL, render_svg=FakeRender()
    )
    text = "\n".join(carousel.render_markdown(summary))
    assert "5 page(s)" in text
    assert "Helvetica" in text
    assert "base-14, not embedded" in text
    assert "read back: verified" in text
    assert "alt.txt" in text
    assert "cost: 0.00 INR" in text


def test_render_markdown_says_when_the_closing_page_has_no_link(conn, settings, brief, tmp_path):
    summary = carousel.build(
        conn, settings, brief_id=brief, out_dir=tmp_path / "linkedin", render_svg=FakeRender()
    )
    text = "\n".join(carousel.render_markdown(summary))
    assert "the closing page carries no link" in text


def test_render_markdown_lists_how_each_picture_was_embedded(conn, settings, brief, tmp_path):
    summary = carousel.build(
        conn, settings, brief_id=brief, out_dir=tmp_path / "linkedin", render_svg=FakeRender(colour=6)
    )
    text = "\n".join(carousel.render_markdown(summary))
    assert "embedded images: 5 via decoded" in text


def test_deck_for_a_piece_the_owner_has_not_approved_says_there_is_nothing_to_package():
    piece = pieces.Piece(
        brief_id="brf_x",
        event_id="evt_x",
        item_id="itm_x",
        headline=HEADLINE,
        status="ok",
        review_status="pending",
        publish_status="pending",
        published_at="",
        word_count=588,
        export_name="brf_x.md",
    )
    assert carousel.deck_for(piece) == (
        "the owner has not approved this brief, so there is nothing to package"
    )


def test_deck_for_an_approved_piece_describes_the_deck_it_would_make():
    piece = pieces.Piece(
        brief_id="brf_x",
        event_id="evt_x",
        item_id="itm_x",
        headline=HEADLINE,
        status="ok",
        review_status="approved",
        publish_status="pending",
        published_at="",
        word_count=588,
        export_name="brf_x.md",
    )
    text = carousel.deck_for(piece)
    assert HEADLINE in text
    assert "one page per stored key point" in text


# ------------------------------------------------------------------------ an outside reader


def _reader() -> str | None:
    """A PDF reader this project did not write, or None when the machine has no such thing.

    :func:`inspect_pdf` proves the file is internally consistent, which is a claim about the writer
    checking its own arithmetic. Running the deck through a second implementation is the only way to
    find the class of fault where the arithmetic agrees with itself and not with the specification —
    an object body without its ``<< >>`` wrappers, or a ``/Kids`` array of bare numbers.
    """
    return shutil.which("pdftotext") or shutil.which("pdftotext.exe")


def _extract(path: Path) -> tuple[int, str, str]:
    result = subprocess.run(
        [_reader(), "-layout", str(path), "-"], capture_output=True, shell=False
    )
    return (
        result.returncode,
        result.stdout.decode("utf-8", "replace"),
        result.stderr.decode("utf-8", "replace"),
    )


@pytest.mark.skipif(_reader() is None, reason="no independent PDF reader installed")
def test_an_otherwise_unrelated_reader_opens_a_text_deck_without_complaint(tmp_path, conn, brief):
    slides = carousel.deck(conn, brief, limit=6, url=URL, brand="MOHITH'S BRIEF")
    carousel.write_pdf(slides, tmp_path / "deck.pdf", title=HEADLINE)
    code, out, err = _extract(tmp_path / "deck.pdf")
    assert code == 0, err
    assert "Syntax Error" not in err and "Error" not in err, err
    assert out.count("\f") == len(slides)
    flat = " ".join(out.split())
    assert HEADLINE in flat, "the headline was drawn but cannot be read back"
    assert LEAD.split(".")[0] in flat
    assert KEY_POINTS[0] in flat


@pytest.mark.skipif(_reader() is None, reason="no independent PDF reader installed")
def test_the_same_reader_walks_past_embedded_cards_to_the_text_pages_behind_them(tmp_path, conn, brief):
    """Mixed page types, because a broken image dictionary aborts the read of every page after it.

    The two bookend cards are drawn pictures with no text at all, so the reader has to parse their
    image XObjects and still find the sentences on the pages that follow.
    """
    png = tmp_path / "card.png"
    png.write_bytes(make_png(120, 120, colour=2))
    slides = carousel.deck(conn, brief, limit=carousel.BOOKEND_PAGES + 2, url=URL)
    for slide in slides[:2]:
        slide.image = str(png)
        slide.image_bytes = png.stat().st_size
        slide.image_size = (120, 120)
        slide.render_status = "ready"
    report = carousel.write_pdf(slides, tmp_path / "deck.pdf", title=HEADLINE)
    assert (report["images"], report["text_pages"]) == (2, len(slides) - 2)
    code, out, err = _extract(tmp_path / "deck.pdf")
    assert code == 0, err
    assert "Error" not in err, err
    assert out.count("\f") == len(slides)
    assert KEY_POINTS[1] in " ".join(out.split())


@pytest.mark.skipif(_reader() is None, reason="no independent PDF reader installed")
def test_an_all_picture_deck_is_still_readable_to_software_that_cannot_see(tmp_path, conn, brief):
    """The invisible layer's whole purpose, proved by the reader this module does not control.

    Every page here is a rendered card with no drawn text, so if the ``3 Tr`` layer were missing or
    misapplied this extraction would come back empty — which is exactly what an owner would discover as
    a document post nobody can search.
    """
    png = tmp_path / "card.png"
    png.write_bytes(make_png(1080, 1080, colour=2))
    slides = carousel.deck(conn, brief, url=URL, brand="MOHITH'S BRIEF")
    for slide in slides:
        slide.image = str(png)
        slide.image_bytes = png.stat().st_size
        slide.image_size = (1080, 1080)
        slide.render_status = "ready"
    report = carousel.write_pdf(slides, tmp_path / "deck.pdf", title=HEADLINE)
    assert report["text_pages"] == 0 and report["images"] == len(slides)
    code, out, err = _extract(tmp_path / "deck.pdf")
    assert code == 0, err
    assert "Error" not in err, err
    flat = " ".join(out.split())
    assert HEADLINE in flat
    for point in KEY_POINTS:
        assert point in flat
    assert URL in flat


@pytest.mark.skipif(_reader() is None, reason="no independent PDF reader installed")
def test_a_transparent_card_embedded_through_the_decode_route_still_opens(tmp_path):
    slide = carousel.Slide(index=1, kind="point", title="A headline", kicker="courts")
    png = tmp_path / "card.png"
    png.write_bytes(make_png(60, 40, colour=6, filters=[4] * 40))
    slide.image = str(png)
    slide.image_bytes = png.stat().st_size
    slide.image_size = (60, 40)
    slide.render_status = "ready"
    report = carousel.write_pdf([slide], tmp_path / "deck.pdf")
    assert report["image_routes"] == {"decoded": 1}
    code, _, err = _extract(tmp_path / "deck.pdf")
    assert code == 0, err
    assert "Error" not in err, err
