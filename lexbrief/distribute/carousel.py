"""One page per slide, as a PDF — the file a LinkedIn document post actually is.

LinkedIn is the channel this platform cannot automate: the Community Management API is reviewed only
for registered legal entities with a verified Page, so ``providers/catalogue.py`` declares the
``linkedin`` row ``cost=none, automation=none``. What *is* worth building is the artifact — a deck an
owner uploads in ten seconds instead of laying out slides by hand. A LinkedIn document post takes a
**PDF**, one page per swipe, so this module writes a PDF.

It writes it with the standard library, which is the only honest option on this machine (§1's ₹0 rule
and the project's "no new dependency for a free install" both point the same way, and ``pip list``
confirms there is no Pillow, reportlab or fpdf here). That splits the work into two things this
module owns and tests:

* **PNG in.** :func:`png_pixels` decodes the PNG that
  :func:`lexbrief.creative.render.render_svg` wrote — inflate the IDAT, undo the per-scanline PNG
  filters — and hands the raw samples to a ``/FlateDecode`` image XObject, with the alpha channel
  becoming the ``/SMask`` PDF expects. Measured on this machine the renderer produces 8-bit RGB,
  non-interlaced 1080², which is what the fast path below is built for; anything else (palette, 16-bit,
  interlaced) is refused by name rather than silently garbled. A picture-only page also gets the slide's
  own words as an invisible text layer (:func:`_invisible_layer`), so the deck LinkedIn uploads is
  searchable and speakable rather than five photographs.
* **Text out.** A deck does not require a browser. :func:`write_pdf` can lay a slide itself using one
  of PDF's fourteen base fonts, positioned with Adobe's published Helvetica widths, so a machine
  where Chromium is absent or the RAM gate defers the render still produces an uploadable file. The
  manifest records which slides came from which path — a deck of eight text pages is not the deck the
  image path makes, and saying so is cheaper than an owner discovering it at the platform.

Nothing fills a slide with invented words. The cover is the stored headline, the middle pages are the
brief's own ``key_points_json`` entries (and its caveats, which are the most link-worthy thing a legal
brief often has), the closing page carries the article's address **only if an origin is configured**.
A brief with two key points makes a four-page deck, not eight pages of padding.

No network, no credential, no cost. The PDF is written to disk and the row says ``package_ready``.
"""

from __future__ import annotations

import re
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from lexbrief.config import Settings
from lexbrief.creative import render as rendering
from lexbrief.creative import templates
from lexbrief.creative.studio import StudioError
from lexbrief.creative.studio import values_for_item
from lexbrief.distribute import pieces
from lexbrief.social.common import clean_text, now_iso, pack_slug, write_json

#: The channel this deck is built for, and the module that files the ledger row.
PLATFORM = "linkedin"

#: Slides a deck gets before it stops being something a person swipes through. LinkedIn allows 300
#: pages; a brief with more than this many key points is telling the owner to cut, not to scroll.
DEFAULT_SLIDE_LIMIT = 8
#: The two pages that are always present, so the limit applies to the middle of the deck.
BOOKEND_PAGES = 2

#: Screen pixels to PDF points. Chromium renders at 96 dpi, PDF's unit is 1/72 inch, so a 1080 px
#: square card is an 810 pt square page. The aspect is what LinkedIn crops on, and it is preserved.
PX_TO_PT = 0.72
PAGE_WIDTH_PX = 1080
PAGE_HEIGHT_PX = 1080

#: The card each slide is drawn from, when the graphics engine is available. It is the square because
#: LinkedIn's document viewer is a square-ish swipe; ``story`` would make every page tall.
DEFAULT_CARD_TEMPLATE = templates.DEFAULT_TEMPLATE

#: The base-14 face this module lays text with. Not embedded: every PDF reader ships these fourteen,
#: which is why they are the base fourteen. The manifest says so, because a deck whose font is
#: substituted looks different from one whose font is carried inside the file.
BASE_FONT = "Helvetica"
BOLD_FONT = "Helvetica-Bold"

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

#: Adobe's published Helvetica advance widths, units per 1000, for ASCII 32-126 — 95 values, index
#: ``ord(char) - 32``. Used to wrap text exactly as the font will draw it. A character outside this
#: range is transliterated (see :data:`TRANSLITERATE`) rather than measured on a guess, and a table that
#: is not 95 long is caught by a test rather than discovered as a page of mispositioned type.
_HELVETICA = (
    # sp !  "  #  $  %  &  '  (  )  *  +  ,  -  .  /
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
    # 0  1  2  3  4  5  6  7  8  9  :  ;  <  =  >  ?
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
    # @  A  B  C  D  E  F  G  H  I  J  K  L  M  N  O
    1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778,
    # P  Q  R  S  T  U  V  W  X  Y  Z  [  \  ]  ^  _
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
    # `  a  b  c  d  e  f  g  h  i  j  k  l  m  n  o
    333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 556, 222, 833, 556, 556,
    # p  q  r  s  t  u  v  w  x  y  z  {  |  }  ~
    556, 556, 333, 389, 278, 556, 500, 722, 500, 500, 500, 390, 260, 390, 584,
)
#: Bold is wider than regular by a different amount for every glyph — in the lowercase the ratio runs
#: from 1.0 (``a``, ``e``) to roughly 1.4 (``s``, ``i``) — and this build has no AFM file to check a
#: second table against, so it measures bold with one deliberately generous factor. That errs the only
#: safe way: a line wrapped sooner than it needed to be is a cosmetic cost, while a line measured too
#: narrow runs past the margin and the page becomes unreadable.
_BOLD_FACTOR = 1.45

#: PDF version this writer emits. 1.4 is what the /SMask on an image XObject needs (it arrived in 1.2
#: and /FlateDecode with a soft mask is fully specified from 1.4 on), and every reader on earth opens it.
PDF_VERSION = b"%PDF-1.4"

#: Unicode a brief can hold that the base-14 Latin set cannot draw. Each is written the way a person
#: would type it in an English headline; the substitutions are reported in the manifest so nothing is
#: quietly rewritten. ``₹`` becomes ``Rs.`` because the rupee sign is not in WinAnsi and a tofu box in
#: a slide an owner uploads is worse than the abbreviation they already use in prose.
TRANSLITERATE = {
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",
    "\u2014": "--",
    "\u2026": "...",
    "\u00a0": " ",
    "\u20b9": "Rs.",
    "\u2022": "*",
    "\u00b7": "-",
    "\u2192": "->",
}
_UNMAPPABLE = re.compile(r"[^\x20-\x7e]")
#: Whitespace that the font has no glyph for is a space, not a missing character: a PDF text string is
#: drawn on one line, so a tab or a newline becomes the gap it is standing for rather than a ``?``.
_SPACING = "\t\n\r\x0b\x0c"


class CarouselError(ValueError):
    """A deck that cannot be written as asked. ``kind`` separates a bad image from a bad brief."""

    kind = "carousel_failed"

    def __init__(self, message: str, *, kind: str = "") -> None:
        super().__init__(message)
        if kind:
            self.kind = kind


# ---------------------------------------------------------------------------- the slide model

@dataclass
class Slide:
    """One page: what it says, how it was made, and what a screen reader should be told."""

    index: int
    kind: str
    title: str = ""
    kicker: str = ""
    lines: list[str] = field(default_factory=list)
    footer: str = ""
    alt: str = ""
    image: str = ""
    image_bytes: int = 0
    image_size: tuple[int, int] = (0, 0)
    render_status: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def has_image(self) -> bool:
        return bool(self.image) and Path(self.image).is_file()

    def as_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "kind": self.kind,
            "title": self.title,
            "kicker": self.kicker,
            "lines": list(self.lines),
            "footer": self.footer,
            "alt": self.alt,
            "image": self.image,
            "image_bytes": self.image_bytes,
            "image_size": list(self.image_size),
            "render_status": self.render_status,
            "notes": list(self.notes),
            "made_by": "image" if self.has_image else "text",
        }


def _sentences(value: object, limit: int = 240) -> list[str]:
    """The stored text, split at sentence ends. No rewording, no summarising."""
    text = clean_text(value, 0)
    if not text:
        return []
    parts = [part.strip(" \t\r\n") for part in re.split(r"(?<=[.!?])\s+", text)]
    return [clean_text(part, limit) for part in parts if part]


def deck(
    conn: Any,
    brief_id: str,
    *,
    limit: int = DEFAULT_SLIDE_LIMIT,
    url: str = "",
    brand: str = templates.WORDMARK,
) -> list[Slide]:
    """The slides this brief supports, in the order a person should read them.

    Everything here is read from the piece — :func:`lexbrief.creative.studio.values_for_item`, the
    same loader the social cards use — so the deck cannot disagree with the article. A field that is
    empty leaves its slide out rather than producing one that says "N/A".
    """
    try:
        values = values_for_item(conn, brief_id=str(brief_id or ""))
    except StudioError as exc:
        raise CarouselError(str(exc), kind="missing_brief") from exc
    headline = clean_text(values.get("headline"), 220)
    if not headline and not clean_text(values.get("lead"), 0):
        raise CarouselError(
            f"brief {brief_id} has no stored headline or lead, so there is nothing to put on a slide",
            kind="nothing_to_say",
        )
    domain = clean_text(values.get("domain"), 40) or "brief"
    source = clean_text(values.get("source_line"), 160)
    slides: list[Slide] = []

    cover = Slide(
        index=1,
        kind="cover",
        title=headline,
        kicker=domain,
        lines=_sentences(values.get("lead"), 200)[:2],
        footer=brand,
    )
    cover.alt = f"Cover slide: {headline}"
    slides.append(cover)

    points = [clean_text(item, 260) for item in (values.get("key_points") or []) if clean_text(item)]
    body = _sentences(values.get("why_it_matters"), 240)[:1]
    room = max(1, int(limit) - BOOKEND_PAGES)
    picked = points[:room]
    if not picked and body:
        picked = body
        slides_note = "the brief states no key points, so this deck carries its why-it-matters line"
    else:
        slides_note = ""
    for position, text in enumerate(picked, start=1):
        slide = Slide(
            index=len(slides) + 1,
            kind="point",
            title=text,
            kicker=f"{domain} · {position} of {len(picked)}",
            footer=brand,
            alt=f"Slide {position} of {len(picked)}: {text}",
        )
        if slides_note and position == 1:
            slide.notes.append(slides_note)
        slides.append(slide)

    closing = Slide(
        index=len(slides) + 1,
        kind="close",
        title=headline if len(headline) <= 120 else clean_text(headline, 120),
        kicker="Read the full brief",
        lines=[clean_text(url, 200)] if url else [],
        footer=source or brand,
    )
    closing.alt = f"Closing slide: read the full brief{', at ' + url if url else ''}"
    if not url:
        closing.notes.append(
            "no public origin is configured, so the closing slide carries no link. Set "
            "LEXBRIEF_PUBLIC_BASE_URL (or run the package with --url) to put the address on it."
        )
    slides.append(closing)
    for position, slide in enumerate(slides, start=1):
        slide.index = position
    return slides


def alt_lines(slides: Sequence[Slide | Mapping[str, Any]]) -> list[str]:
    """Per-slide alternative text, numbered, ready to paste.

    LinkedIn's document post has no per-image alt field — which is a fact about the platform, not an
    omission here — so the alt texts ship beside the PDF for the owner to use on the accompanying
    image post or in the article, and the package says why they are there.
    """
    out: list[str] = []
    for position, entry in enumerate(slides, start=1):
        data = entry.as_dict() if isinstance(entry, Slide) else dict(entry or {})
        text = str(data.get("alt") or "").strip() or f"Slide {position} of {len(slides)}."
        out.append(f"{position}. {text}")
    return out


# ------------------------------------------------------------------------------- PNG decoding

#: PNG colour type → samples per pixel. Type 3 (palette) is deliberately absent: turning indices back
#: into colours needs the PLTE chunk and a tRNS walk, which is a second decoder this build has no way
#: to verify, so such a file is refused by name instead.
PNG_CHANNELS = {0: 1, 2: 3, 4: 2, 6: 4}
#: The PDF colour space that reads back a given sample count.
PNG_COLOUR_SPACE = {1: "/DeviceGray", 3: "/DeviceRGB"}


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def _png_chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    """The file's chunks, in order. A truncated or unterminated PNG is refused, not guessed at."""
    if not data.startswith(PNG_SIGNATURE):
        raise CarouselError("not a PNG: the signature is missing", kind="bad_image")
    out: list[tuple[bytes, bytes]] = []
    position = len(PNG_SIGNATURE)
    while position + 8 <= len(data):
        length = int.from_bytes(data[position : position + 4], "big")
        kind = data[position + 4 : position + 8]
        body = data[position + 8 : position + 8 + length]
        if len(body) != length:
            # The four bytes at a chunk's "name" position are only a name if the file is intact, and a
            # length field that overstates its body puts the walker mid-stream. Control characters
            # would then travel into slides.json, the manifest and the admin panel, so an unreadable
            # name is reported by the byte position the file actually broke at.
            named = kind.decode("ascii") if re.fullmatch(rb"[A-Za-z]{4}", kind) else ""
            subject = f'the "{named}" chunk' if named else f"the chunk at byte {position}"
            raise CarouselError(f"{subject} is cut short", kind="bad_image")
        out.append((kind, body))
        if kind == b"IEND":
            return out
        position += 12 + length
    raise CarouselError("the PNG ends before its IEND chunk", kind="bad_image")


def _png_idat(data: bytes) -> bytes:
    """The compressed pixel stream: PNG splits one zlib stream across IDAT chunks, so they concatenate.

    This is the whole trick behind :func:`png_image`'s fast route — the bytes are handed to the PDF
    reader without ever being inflated here.
    """
    idat = b"".join(body for kind, body in _png_chunks(data) if kind == b"IDAT")
    if not idat:
        raise CarouselError("the PNG carries no pixel data", kind="bad_image")
    return idat


def png_header(payload: bytes) -> dict[str, int]:
    """Size, bit depth, colour type and interlace — read from the file's own IHDR and checked.

    Every refusal names the thing that made it impossible, because the caller cannot see the header
    and "bad image" would send the owner off looking for a broken browser instead of a 16-bit export.
    """
    data = bytes(payload or b"")
    header: dict[str, int] = {}
    for kind, body in _png_chunks(data):
        if kind == b"IHDR":
            if len(body) < 13:
                raise CarouselError("the PNG's IHDR is too short to read", kind="bad_image")
            header = {
                "width": int.from_bytes(body[0:4], "big"),
                "height": int.from_bytes(body[4:8], "big"),
                "bit_depth": body[8],
                "colour": body[9],
                "interlace": body[12],
            }
            break
    if not header:
        raise CarouselError("PNG has no IHDR chunk", kind="bad_image")
    if not header["width"] or not header["height"]:
        raise CarouselError("PNG says it has no size", kind="bad_image")
    if header["bit_depth"] != 8:
        raise CarouselError(
            f"only 8-bit PNGs can be embedded (this one is {header['bit_depth']}-bit)", kind="bad_image"
        )
    if header["interlace"]:
        raise CarouselError(
            "interlaced PNGs cannot be embedded: this module reads scanlines in order",
            kind="bad_image",
        )
    if header["colour"] == 3:
        raise CarouselError(
            "palette-coloured PNGs cannot be embedded: PLTE would have to be decoded first",
            kind="bad_image",
        )
    if header["colour"] not in PNG_CHANNELS:
        raise CarouselError(f"unknown PNG colour type {header['colour']}", kind="bad_image")
    return header


def png_pixels(payload: bytes) -> dict[str, Any]:
    """Decode a PNG into un-filtered samples, so a page can be built without an image library.

    Handles what this build's renderer can produce: 8-bit, non-interlaced, colour type 0, 2, 4 or 6.
    Anything else is refused by name rather than silently garbled — a palette, 16-bit or interlaced
    file needs a decoder this module does not have, and half-decoding one would write a corrupt page.
    """
    data = bytes(payload or b"")
    header = png_header(data)
    width, height, colour = int(header["width"]), int(header["height"]), int(header["colour"])
    channels = PNG_CHANNELS[colour]
    idat = _png_idat(data)
    try:
        raw = zlib.decompress(idat)
    except zlib.error as exc:
        raise CarouselError(f"the PNG's pixel data will not inflate: {exc}", kind="bad_image") from exc
    stride = width * channels
    if len(raw) < (stride + 1) * height:
        raise CarouselError(
            f"the PNG holds {len(raw)} bytes of pixel data, fewer than its {height} rows need",
            kind="bad_image",
        )
    rows = bytearray()
    filters: dict[str, int] = {}
    previous = bytearray(stride)
    for y in range(height):
        offset = y * (stride + 1)
        filter_type = raw[offset]
        filters[str(filter_type)] = filters.get(str(filter_type), 0) + 1
        line = bytearray(raw[offset + 1 : offset + 1 + stride])
        if filter_type == 0:
            pass
        elif filter_type == 1:
            for x in range(channels, stride):
                line[x] = (line[x] + line[x - channels]) & 0xFF
        elif filter_type == 2:
            for x in range(stride):
                line[x] = (line[x] + previous[x]) & 0xFF
        elif filter_type == 3:
            for x in range(stride):
                left = line[x - channels] if x >= channels else 0
                line[x] = (line[x] + ((left + previous[x]) >> 1)) & 0xFF
        elif filter_type == 4:
            for x in range(stride):
                left = line[x - channels] if x >= channels else 0
                upper_left = previous[x - channels] if x >= channels else 0
                line[x] = (line[x] + _paeth(left, previous[x], upper_left)) & 0xFF
        else:
            raise CarouselError(f"unknown PNG filter type {filter_type}", kind="bad_image")
        rows += line
        previous = line
    samples = bytes(rows)
    pixels = width * height
    if colour in (0, 4):
        # Greyscale becomes RGB by repeating the one channel; PDF wants three samples per pixel.
        grey = samples if colour == 0 else samples[0::2]
        alpha = b"" if colour == 0 else samples[1::2]
        rgb = bytearray(pixels * 3)
        for channel in range(3):
            rgb[channel::3] = grey
        return {
            "width": width, "height": height, "colour": colour, "filters": filters,
            "rgb": bytes(rgb), "alpha": alpha,
        }
    if colour == 2:
        return {
            "width": width, "height": height, "colour": colour, "filters": filters,
            "rgb": samples, "alpha": b"",
        }
    rgb = bytearray(pixels * 3)
    for channel in range(3):
        # Extended slicing, so splitting a million RGBA samples into colour plus mask is three C
        # operations rather than four million Python ones.
        rgb[channel::3] = samples[channel::4]
    return {
        "width": width, "height": height, "colour": colour, "filters": filters,
        "rgb": bytes(rgb), "alpha": samples[3::4],
    }


def png_image(payload: bytes) -> dict[str, Any]:
    """The recipe that puts this PNG on a PDF page, and which of two routes produced it.

    * ``route="predictor"`` — an opaque 8-bit image (colour type 0 or 2) goes in as its own zlib
      stream with ``/DecodeParms << /Predictor 15 >>``. PNG scanline filters and the PDF PNG predictor
      are the same algorithm, so the reader undoes them and this module never touches a sample: a
      1080² card costs a memcpy on a machine that has no memory to spare for an image library.
    * ``route="decoded"`` — an image that carries transparency must be split here, because a PDF soft
      mask is a *separate* image object and cannot share the colour stream. The samples are un-filtered
      and re-compressed, and the alpha becomes ``smask``.

    The two routes are not equally kind to an 8 GB laptop, and the difference is worth knowing before an
    owner reads a slow deck as a hung one. Measured on the machine this runs on, with the real renderer:
    :func:`lexbrief.creative.render.render_svg` writes 1080² cards as 8-bit **RGB with no alpha plane**,
    so every production slide takes ``predictor`` and a five-page deck assembles in 0.015 s. A card that
    does carry transparency — art placed from the media library, or a future template with a soft edge —
    costs about 1 s a page to un-filter 4.7 million samples in Python. :func:`write_pdf` therefore reports
    the elapsed figure as ``seconds``, so the manifest carries a measurement rather than a promise.

    ``stream`` is the exact bytes that go between ``stream`` and ``endstream``; ``predictor`` is the
    value the /DecodeParms must name (0 meaning none).
    """
    data = bytes(payload or b"")
    header = png_header(data)
    width, height, colour = int(header["width"]), int(header["height"]), int(header["colour"])
    if colour in (0, 2):
        idat = _png_idat(data)
        colors = PNG_CHANNELS[colour]
        return {
            "width": width, "height": height, "colour": colour, "route": "predictor",
            "colors": colors, "colorspace": PNG_COLOUR_SPACE[colors],
            "predictor": 15, "stream": idat, "smask": b"",
        }
    image = png_pixels(data)
    return {
        "width": width, "height": height, "colour": colour, "route": "decoded",
        "colors": 3, "colorspace": "/DeviceRGB", "predictor": 0,
        "stream": zlib.compress(image["rgb"], 6),
        "smask": zlib.compress(image["alpha"], 6) if image["alpha"] else b"",
    }


# ------------------------------------------------------------------------------- the PDF writer

def _width(text: str, size: float, *, bold: bool = False) -> float:
    total = 0
    for char in text:
        code = ord(char)
        weight = _HELVETICA[code - 32] if 32 <= code <= 126 else 556
        total += weight
    return total / 1000.0 * size * (_BOLD_FACTOR if bold else 1.0)


def latinise(text: str) -> tuple[str, list[str]]:
    """Write the text in what the base-14 font can draw, and report every change made.

    Whitespace is collapsed because a PDF text string is drawn on one line: a tab or a newline left
    inside ``( )`` renders as a gap that the width measurements never accounted for.
    """
    out = str(text or "")
    notes: list[str] = []
    for source, target in TRANSLITERATE.items():
        if source in out:
            out = out.replace(source, target)
            notes.append(f"{source!r} written as {target!r}")
    leftovers = sorted({char for char in out if _UNMAPPABLE.match(char) and char not in _SPACING})
    if leftovers:
        out = "".join(
            char if (_UNMAPPABLE.match(char) is None or char in _SPACING) else "?" for char in out
        )
        named = " ".join(f"U+{ord(char):04X}" for char in leftovers)
        notes.append("drawn as ? — the base-14 font has no glyph for: " + named)
    return " ".join(out.split()), notes


def wrap(text: str, width: float, size: float, *, bold: bool = False) -> list[str]:
    """Break a line to fit ``width`` points, measuring with the font's own advance widths."""
    words = [word for word in str(text or "").split() if word]
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if current and _width(trial, size, bold=bold) > width:
            lines.append(current)
            current = word
        else:
            current = trial
    if current:
        lines.append(current)
    return lines


def _escape(text: str) -> str:
    return (
        str(text or "")
        .replace("\\", r"\\")
        .replace("(", r"\(")
        .replace(")", r"\)")
        .replace("\r", " ")
        .replace("\n", " ")
    )


def _break_long(lines: Sequence[str], width: float, size: float, *, bold: bool = False) -> list[str]:
    """Split any line still wider than the box, one character at a time.

    :func:`wrap` keeps an over-long word whole, because dropping half a sentence would be worse. That
    leaves a URL or a long citation wider than the page, and a PDF draws those characters past the edge
    where a viewer clips them and anything extracting the text loses them. So they are broken at the box
    instead of abandoned off the page.
    """
    out: list[str] = []
    for line in lines:
        if _width(line, size, bold=bold) <= width:
            out.append(line)
            continue
        piece = ""
        for char in line:
            if piece and _width(piece + char, size, bold=bold) > width:
                out.append(piece)
                piece = char
            else:
                piece += char
        if piece:
            out.append(piece)
    return out


def _fit(text: str, width: float, size: float, *, bold: bool = False) -> float:
    """Shrink a size until the string fits, the way the SVG templates' ladder does."""
    chosen = float(size)
    while chosen > 9.0 and _width(text, chosen, bold=bold) > width:
        chosen -= 1.0
    return chosen


@dataclass
class _Page:
    """A rendered page: either one full-bleed image or a laid-out text slide."""

    width: float
    height: float
    image: dict[str, Any] | None = None
    operations: bytes = b""


def _text_page(slide: Slide, width: float, height: float) -> tuple[_Page, list[str]]:
    """Lay one slide with Helvetica. Returns the page and every substitution the font forced."""
    margin = round(min(width, height) * 0.09, 2)
    box = width - margin * 2
    notes: list[str] = []
    ink = (0.05, 0.12, 0.23)
    rule = (0.88, 0.71, 0.29)
    muted = (0.36, 0.40, 0.45)
    floor = margin + 46  # nothing is drawn below this: the footer band belongs to the footer

    def draw(text: str, size: float, *, bold: bool = False) -> tuple[list[str], float]:
        clean, changes = latinise(text)
        notes.extend(changes)
        lines: list[str] = []
        chosen = float(size)
        if not clean:
            return lines, chosen
        # Shrink until the block is short enough to sit on the page. Measuring the wrapped lines rather
        # than counting them is what catches the case a count cannot: a word too long for the box.
        for attempt in range(int(size), 8, -1):
            chosen = float(attempt)
            lines = _break_long(wrap(clean, box, chosen, bold=bold), box, chosen, bold=bold)
            if len(lines) <= 6:
                break
        return lines, chosen

    parts: list[str] = [
        # Background, then the accent rule that ties the text page to the branded card.
        f"q 1 1 1 rg 0 0 {width:g} {height:g} re f Q",
        f"q {rule[0]:g} {rule[1]:g} {rule[2]:g} rg {margin:g} {height - margin - 10:g} 120 10 re f Q",
    ]

    def text(lines: Sequence[str], size: float, top: float, colour: tuple[float, float, float],
             *, bold: bool = False, leading: float = 1.24) -> float:
        if not lines:
            return top
        # One text object per block with the leading set once and T* between the lines. Writing a
        # separate BT/ET per line is how a wrapped paragraph ends up on a single baseline — every
        # character of the second line landing on the first, which reads as garbage in any viewer.
        body = (
            f"BT {colour[0]:g} {colour[1]:g} {colour[2]:g} rg"
            f" /{'F2' if bold else 'F1'} {size:g} Tf {round(size * leading, 2):g} TL"
            f" 1 0 0 1 {margin:g} {round(top - size, 2):g} Tm"
            + "".join(f" ({_escape(line)}) Tj T*" for line in lines)
            + " ET"
        )
        parts.append(body)
        return top - (size * leading * len(lines))

    kicker_lines, kicker_size = draw(slide.kicker, 20, bold=True)
    y = text(kicker_lines, kicker_size, height - margin, muted, bold=True)

    title_lines, title_size = draw(slide.title, 62 if slide.kind == "cover" else 48)
    y = text(title_lines, title_size, y - 26, ink)

    for line in slide.lines[:6]:
        wrapped, size = draw(line, 26)
        if not wrapped:
            continue
        if y - 14 - size * 1.24 * len(wrapped) < floor:
            # Drawing it anyway would run the body under the footer, which is worse than not drawing
            # it — so the deck says what it left out instead of showing an unreadable page.
            notes.append(
                f"page {slide.index}: body text stopped at {len(parts)} blocks because the slide"
                " would overflow; shorten the stored lead or let the image render carry it"
            )
            break
        y = text(wrapped, size, y - 14, muted)

    footer_lines, footer_size = draw(slide.footer, 18)
    text(footer_lines, footer_size, margin + 24, muted)

    page_number, _ = latinise(f"{slide.index}")
    parts.append(
        f"BT {muted[0]:g} {muted[1]:g} {muted[2]:g} rg /F1 18 Tf 1 0 0 1"
        f" {width - margin - _width(page_number, 18):g} {margin + 8:g} Tm"
        f" ({_escape(page_number)}) Tj ET"
    )
    return _Page(width=width, height=height, operations="\n".join(parts).encode("latin-1")), notes


def _invisible_layer(slide: Slide, width: float, height: float) -> bytes:
    """The slide's words written onto a picture page where nothing paints.

    A deck of five 1080² cards is five photographs to anything that reads it: LinkedIn indexes the text
    of a document post, a screen reader speaks it, and an owner searching the file for a phrase finds
    nothing. PDF's text rendering mode 3 keeps the glyphs in the content stream and out of the picture —
    the same mechanism an OCR layer uses. Only the slide's stored words go in, in reading order, and the
    size is chosen so they cannot spill past the page.
    """
    margin = round(min(width, height) * 0.09, 2)
    box = width - margin * 2
    wanted: list[str] = []
    for value in [slide.kicker, slide.title, *slide.lines, slide.footer]:
        clean, _ = latinise(value)
        if clean:
            wanted.append(clean)
    if not wanted:
        return b""
    blocks: list[list[str]] = []
    # The longest single word sets the starting size. Breaking a URL across lines would leave a space
    # where an owner pastes it, and shrinking to nine points is almost always available before that
    # becomes the choice.
    words = [word for text in wanted for word in text.split()]
    ceiling = min((_fit(word, box, 28.0) for word in words), default=28.0)
    size = 8
    for attempt in range(max(9, int(ceiling)), 8, -1):
        size = attempt
        blocks = [
            _break_long(wrap(text, box, float(size)), box, float(size)) for text in wanted
        ]
        if sum(len(block) for block in blocks) * size * 1.24 <= height - margin * 2:
            break
    parts: list[str] = []
    y = height - margin
    for block in blocks:
        if not block:
            continue
        y -= size
        parts.append(
            f"BT 3 Tr 0 0 0 rg /F1 {size} Tf {round(size * 1.24, 2):g} TL"
            f" 1 0 0 1 {margin:g} {round(y, 2):g} Tm"
            + "".join(f" ({_escape(line)}) Tj T*" for line in block)
            + " ET"
        )
        y -= size * 1.24 * len(block)
    return "\n".join(parts).encode("latin-1")


def _image_page(recipe: Mapping[str, Any], slide: Slide | None = None) -> _Page:
    """Full-bleed page: the drawn card, scaled to the whole box, with the slide's words behind it.

    The box is the image's own pixel size converted to points, so a story card (1080×1920) becomes a
    tall page rather than a square one with the picture squashed into it. Dimensions come from the file
    — :func:`png_header` — not from what the caller hoped the render would be. The invisible layer is
    what stops the deck being five photographs to anything that cannot see.
    """
    width = float(recipe.get("width") or PAGE_WIDTH_PX) * PX_TO_PT
    height = float(recipe.get("height") or PAGE_HEIGHT_PX) * PX_TO_PT
    operations = f"q {width:g} 0 0 {height:g} 0 0 cm /Im1 Do Q".encode("latin-1")
    if slide is not None:
        layer = _invisible_layer(slide, width, height)
        if layer:
            operations += b"\n" + layer
    return _Page(width=width, height=height, image=dict(recipe), operations=operations)


def _pdf_date(value: str) -> str:
    """An ISO timestamp as the PDF date string, or "" when the text is not one.

    PDF writes its dates its own way — ``D:20261212090000+05'30'`` — and a malformed one is a file
    property a viewer shows as blank rather than an error, so an unrecognised value is left out.
    """
    match = re.match(
        r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})([+-])(\d{2}):?(\d{2})?", str(value or "")
    )
    if not match:
        return ""
    body = "".join(match.group(1, 2, 3, 4, 5, 6))
    offset = match.group(8)
    minutes = match.group(9) or "00"
    return f"D:{body}{match.group(7)}{offset}'{minutes}'"


def _dict(body: bytes, stream: bytes = b"") -> bytes:
    """One indirect object: a dictionary, and a stream after it when there are bytes to carry.

    ``/Length`` is the byte count of exactly what sits between ``stream`` and ``endstream``, which is
    the one number a PDF reader cannot recover on its own and therefore the one that must be right.
    """
    if not stream:
        return b"<< " + body + b" >>"
    return (
        b"<< " + body + b" /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n"
        + stream + b"\nendstream"
    )


def _image_object(recipe: Mapping[str, Any], *, smask_id: int = 0) -> bytes:
    """An image XObject from a :func:`png_image` recipe, with its decode parameters."""
    head = (
        b"/Type /XObject /Subtype /Image /Width " + str(int(recipe["width"])).encode("ascii")
        + b" /Height " + str(int(recipe["height"])).encode("ascii")
        + b" /ColorSpace " + str(recipe["colorspace"]).encode("ascii")
        + b" /BitsPerComponent 8 /Filter /FlateDecode"
    )
    predictor = int(recipe.get("predictor") or 0)
    if predictor:
        # /Predictor 15 tells the reader the stream is PNG-filtered scanlines, which is what PNG's
        # IDAT already is. This is why an opaque card never has to be decoded here.
        head += (
            b" /DecodeParms << /Predictor " + str(predictor).encode("ascii")
            + b" /Colors " + str(int(recipe["colors"])).encode("ascii")
            + b" /BitsPerComponent 8 /Columns " + str(int(recipe["width"])).encode("ascii")
            + b" >>"
        )
    if smask_id:
        head += b" /SMask " + str(smask_id).encode("ascii") + b" 0 R"
    return _dict(head, bytes(recipe["stream"]))


def _smask_object(recipe: Mapping[str, Any]) -> bytes:
    return _dict(
        b"/Type /XObject /Subtype /Image /Width " + str(int(recipe["width"])).encode("ascii")
        + b" /Height " + str(int(recipe["height"])).encode("ascii")
        + b" /ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode",
        bytes(recipe["smask"]),
    )


def assemble_pdf(pages: Sequence[_Page], *, title: str = "", created: str = "") -> dict[str, Any]:
    """The whole file as bytes, plus the count of what went into it.

    Object numbers are fixed rather than discovered: 1 catalog, 2 the single /Pages node, 3 and 4 the
    two base-14 fonts, 5 the document information dictionary, and every page's objects after that. A
    /Pages node with a known number is why no page needs a placeholder patched in afterwards — the one
    thing that quietly corrupts a hand-written PDF.
    """
    if not pages:
        raise CarouselError("no pages to write", kind="empty_deck")
    catalog_id, pages_id, font_regular, font_bold, info_id = 1, 2, 3, 4, 5
    objects: dict[int, bytes] = {
        # The base fourteen are the faces every PDF reader ships with, which is why they are not
        # embedded. /WinAnsiEncoding is what the transliteration in :func:`latinise` writes for.
        font_regular: _dict(
            b"/Type /Font /Subtype /Type1 /BaseFont /" + BASE_FONT.encode("ascii")
            + b" /Encoding /WinAnsiEncoding"
        ),
        font_bold: _dict(
            b"/Type /Font /Subtype /Type1 /BaseFont /" + BOLD_FONT.encode("ascii")
            + b" /Encoding /WinAnsiEncoding"
        ),
    }

    next_id = info_id + 1
    page_ids: list[int] = []
    routes: dict[str, int] = {}
    for page in pages:
        image_id = 0
        if page.image:
            if page.image.get("smask"):
                objects[next_id] = _smask_object(page.image)
                smask_id = next_id
                next_id += 1
            else:
                smask_id = 0
            objects[next_id] = _image_object(page.image, smask_id=smask_id)
            image_id = next_id
            next_id += 1
            routes[str(page.image.get("route") or "?")] = (
                routes.get(str(page.image.get("route") or "?"), 0) + 1
            )
        # A /Contents stream is a plain content stream: /Length and nothing else, so it inherits the
        # page's /Resources. Giving it /Subtype /Form would make it an XObject and readers look for it
        # in the wrong place.
        objects[next_id] = _dict(b"", page.operations)
        content_id = next_id
        next_id += 1
        resources = b"/Font << /F1 " + str(font_regular).encode("ascii") + b" 0 R /F2 "
        resources += str(font_bold).encode("ascii") + b" 0 R >>"
        if image_id:
            resources += b" /XObject << /Im1 " + str(image_id).encode("ascii") + b" 0 R >>"
        resources += b" /ProcSet [/PDF /Text" + (b" /ImageC /ImageB]" if image_id else b"]")
        page_id = next_id
        objects[page_id] = _dict(
            b"/Type /Page /Parent " + str(pages_id).encode("ascii") + b" 0 R /MediaBox [0 0 "
            + f"{page.width:g} {page.height:g}".encode("ascii")
            + b"] /Resources << " + resources + b" >> /Contents "
            + str(content_id).encode("ascii") + b" 0 R"
        )
        page_ids.append(page_id)
        next_id += 1

    kids = " ".join(f"{pid} 0 R" for pid in page_ids).encode("ascii")
    objects[pages_id] = _dict(
        b"/Type /Pages /Kids [" + kids + b"] /Count " + str(len(page_ids)).encode("ascii")
    )
    objects[catalog_id] = _dict(
        b"/Type /Catalog /Pages " + str(pages_id).encode("ascii") + b" 0 R"
    )
    safe_title, _ = latinise(title)
    info = b"/Producer (LexBrief lexbrief.distribute.carousel) /Creator (LexBrief)"
    if safe_title:
        info += b" /Title (" + _escape(safe_title).encode("latin-1") + b")"
    stamp = _pdf_date(created)
    if stamp:
        info += b" /CreationDate (" + stamp.encode("ascii") + b")"
    objects[info_id] = _dict(info)

    out = bytearray(PDF_VERSION + b"\n%\xe2\xe3\xcf\xd3\n")
    order = sorted(objects)
    offsets: dict[int, int] = {}
    for number in order:
        offsets[number] = len(out)
        out += f"{number} 0 obj\n".encode("ascii") + objects[number] + b"\nendobj\n"
    highest = order[-1]
    xref_at = len(out)
    out += f"xref\n0 {highest + 1}\n".encode("ascii")
    out += b"0000000000 65535 f \n"
    for number in range(1, highest + 1):
        out += (
            f"{offsets.get(number, 0):010d} 00000 {'n' if number in offsets else 'f'} \n".encode("ascii")
        )
    out += (
        f"trailer\n<< /Size {highest + 1} /Root {catalog_id} 0 R /Info {info_id} 0 R >>\n"
        f"startxref\n{xref_at}\n%%EOF\n".encode("ascii")
    )
    return {
        "bytes": bytes(out),
        "objects": len(order),
        "pages": len(page_ids),
        "routes": routes,
    }


def _object_body(data: bytes, offset: int) -> bytes:
    """What is actually inside an indirect object, read from the offset the table gives.

    A cross-reference entry proves where an object starts; it does not prove the object is the kind of
    thing the file then uses it as. This is how :func:`inspect_pdf` can say "the catalog is not a
    dictionary" instead of leaving that for a viewer to discover.
    """
    window = data[offset : offset + 8192]
    end = window.find(b"endobj")
    body = window if end < 0 else window[:end]
    start = body.find(b"obj")
    return body[start + 3 :].lstrip() if start >= 0 else body.lstrip()


def inspect_pdf(payload: bytes) -> dict[str, Any]:
    """Read the file back the way a viewer's first step does, and report what disagrees.

    No PDF library is involved: the header version, the ``startxref`` pointer, every cross-reference
    entry and the object each one claims to locate are all plain bytes. This is what turns "a PDF-shaped
    file" into a *verified* one, and it is the reason :func:`write_pdf` can say a deck is uploadable
    rather than hopeful.
    """
    data = bytes(payload or b"")
    report: dict[str, Any] = {
        "ok": False,
        "version": "",
        "objects": 0,
        "entries": 0,
        "pages": 0,
        "detail": "",
    }
    if not data.startswith(b"%PDF-"):
        report["detail"] = "the file does not begin with a PDF header"
        return report
    version = re.match(rb"%PDF-(\d+\.\d+)", data)
    report["version"] = version.group(1).decode("ascii") if version else ""
    marker = data.rfind(b"startxref")
    if marker < 0:
        report["detail"] = "no startxref pointer, so nothing can find the cross-reference table"
        return report
    tail = data[marker + len("startxref"):].split()
    if not tail or not tail[0].isdigit():
        report["detail"] = "the startxref pointer is not a number"
        return report
    position = int(tail[0])
    if not data[position : position + 4] == b"xref":
        report["detail"] = f"startxref points at byte {position}, which is not the xref keyword"
        return report
    header_match = re.match(rb"xref\s+(\d+)\s+(\d+)\s", data[position:])
    if not header_match:
        report["detail"] = "the cross-reference table has no readable subsection header"
        return report
    first, count = (int(value) for value in header_match.groups())
    entry_start = position + header_match.end()
    entries: dict[int, tuple[int, str]] = {}
    for offset in range(count):
        window = data[entry_start + offset * 20 : entry_start + (offset + 1) * 20]
        if len(window) < 18:
            report["detail"] = f"cross-reference entry {first + offset} is cut short"
            return report
        fields = window.split()
        if len(fields) < 3:
            report["detail"] = f"cross-reference entry {first + offset} does not parse"
            return report
        entries[first + offset] = (int(fields[0]), fields[2].decode("ascii", "replace"))
    report["entries"] = sum(1 for _, kind in entries.values() if kind == "n")
    trailer_at = entry_start + count * 20
    trailer = data[trailer_at : trailer_at + 600]
    size_match = re.search(rb"/Size\s+(\d+)", trailer)
    root_match = re.search(rb"/Root\s+(\d+)\s+0\s+R", trailer)
    if not size_match or not root_match:
        report["detail"] = "the trailer names no /Size or no /Root"
        return report
    if int(size_match.group(1)) != first + count:
        report["detail"] = (
            f"the trailer claims /Size {int(size_match.group(1))} but the table holds"
            f" {first + count} entries"
        )
        return report
    root = int(root_match.group(1))
    bad: list[str] = []
    for number, (offset, kind) in sorted(entries.items()):
        if kind != "n" or number == 0:
            continue
        if not data[offset : offset + len(f"{number} 0 obj")] == f"{number} 0 obj".encode("ascii"):
            bad.append(str(number))
        report["objects"] += 1
    if bad:
        report["detail"] = "cross-reference offset(s) do not land on their object: " + ", ".join(bad[:6])
        return report
    if entries.get(root, (0, "f"))[1] != "n":
        report["detail"] = f"the trailer's /Root object {root} is missing"
        return report
    # An offset that lands on the right number is not enough: poppler rejects a file whose catalog is
    # "the wrong type", and the only way to catch that before an owner does is to look inside.
    catalog = _object_body(data, entries[root][0])
    if not catalog.startswith(b"<<") or b"/Type /Catalog" not in catalog:
        report["detail"] = f"the trailer's /Root object {root} is not a /Catalog dictionary"
        return report
    pages_match = re.search(rb"/Pages\s+(\d+)\s+0\s+R", catalog)
    if not pages_match:
        report["detail"] = "the catalog does not point at a /Pages node"
        return report
    pages_id = int(pages_match.group(1))
    if entries.get(pages_id, (0, "f"))[1] != "n":
        report["detail"] = f"the catalog's /Pages object {pages_id} is missing"
        return report
    pages_body = _object_body(data, entries[pages_id][0])
    if not pages_body.startswith(b"<<") or b"/Type /Pages" not in pages_body:
        report["detail"] = f"object {pages_id} is not a /Pages dictionary"
        return report
    kids_match = re.search(rb"/Kids\s*\[([^\]]*)\]", pages_body)
    count_match = re.search(rb"/Count\s+(\d+)", pages_body)
    if not kids_match:
        report["detail"] = "the /Pages node lists no /Kids"
        return report
    kids = [int(number) for number in re.findall(rb"(\d+)\s+0\s+R", kids_match.group(1))]
    declared = int(count_match.group(1)) if count_match else -1
    if declared != len(kids):
        report["detail"] = f"the /Pages node counts {declared} but its /Kids hold {len(kids)}"
        return report
    for kid in kids:
        if entries.get(kid, (0, "f"))[1] != "n":
            report["detail"] = f"page object {kid} in /Kids is missing"
            return report
        body = _object_body(data, entries[kid][0])
        if not body.startswith(b"<<") or b"/Type /Page " not in body + b" ":
            report["detail"] = f"object {kid} is listed as a page but is not a /Page dictionary"
            return report
        if not re.search(rb"/Contents\s+\d+\s+0\s+R", body):
            report["detail"] = f"page object {kid} has no /Contents stream to draw"
            return report
    report["pages"] = declared
    report["ok"] = True
    report["detail"] = (
        f"{report['objects']} object(s), {report['pages']} page(s), root at {root} 0 R"
    )
    return report


def write_pdf(slides: Sequence[Slide], path: Path | str, *, title: str = "") -> dict[str, Any]:
    """Write the deck, then read it back: the report says what the file is, not what was intended.

    A slide that has a rendered card gets a page of that image; a slide without one is laid out as
    text, so a machine with no browser — or one that deferred the render for RAM — still produces an
    uploadable file. The unreadable image is reported on the slide rather than passed over.
    """
    items = [slide if isinstance(slide, Slide) else Slide(**dict(slide)) for slide in slides]
    if not items:
        raise CarouselError("no slides to write", kind="empty_deck")
    started = time.monotonic()
    target = Path(path)
    pages: list[_Page] = []
    notes: list[str] = []
    for slide in items:
        if slide.has_image:
            try:
                recipe = png_image(Path(slide.image).read_bytes())
            except (OSError, CarouselError) as exc:
                slide.render_status = slide.render_status or "unreadable"
                slide.notes.append(f"this page was drawn as text instead: {exc}")
                page, page_notes = _text_page(
                    slide, PAGE_WIDTH_PX * PX_TO_PT, PAGE_HEIGHT_PX * PX_TO_PT
                )
                pages.append(page)
                notes.extend(page_notes)
                continue
            pages.append(_image_page(recipe, slide))
            continue
        page, page_notes = _text_page(slide, PAGE_WIDTH_PX * PX_TO_PT, PAGE_HEIGHT_PX * PX_TO_PT)
        pages.append(page)
        notes.extend(page_notes)

    built = assemble_pdf(pages, title=title or items[0].title, created=now_iso())
    payload: bytes = built["bytes"]
    check = inspect_pdf(payload)
    if not check["ok"]:
        # Nothing is written: a deck that a viewer rejects is worse than no deck, because the owner
        # finds out at the platform rather than here.
        raise CarouselError(f"the PDF this build assembled will not open: {check['detail']}", kind="bad_pdf")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    read_back = target.read_bytes()
    if len(read_back) != len(payload):
        raise CarouselError(
            f"wrote {len(payload)} bytes and {target.name} reads back {len(read_back)}",
            kind="write_mismatch",
        )
    reread = inspect_pdf(read_back)
    if not reread["ok"] or reread["pages"] != built["pages"]:
        raise CarouselError(
            f"{target.name} is on disk but does not read back as {built['pages']} page(s):"
            f" {reread['detail'] or 'the page count disagrees'}",
            kind="bad_pdf",
        )
    return {
        "pages": built["pages"],
        "bytes": len(payload),
        "seconds": round(time.monotonic() - started, 3),
        "path": str(target),
        "images": sum(1 for page in pages if page.image),
        "text_pages": sum(1 for page in pages if not page.image),
        "image_routes": built["routes"],
        "objects": built["objects"],
        "notes": sorted(set(notes)),
        "font": BASE_FONT,
        "embedded_font": False,
        "validated": True,
        "validation": reread["detail"],
        "version": reread["version"],
    }


# ------------------------------------------------------------------------------ the deck build

def _values_for(slide: Slide, piece: Mapping[str, Any], brand: str) -> dict[str, Any]:
    """The template slots this slide fills — from the stored text, with nothing added.

    Every slide is one thought, which is what the square template draws: a kicker, a headline at the
    size ladder's largest fitting step, at most a body line. Nothing here reaches past the piece for a
    sentence the brief does not contain, so a slide whose source field is empty simply has no slot.
    """
    domain = clean_text(piece.get("domain"), 40) or "brief"
    if slide.kind == "cover":
        return {
            "kicker": domain,
            "headline": slide.title,
            "body": " ".join(slide.lines),
            "footer": brand,
        }
    if slide.kind == "close":
        return {
            "kicker": "Read the full brief",
            "headline": slide.title,
            "body": " ".join(slide.lines),
            "footer": slide.footer,
        }
    return {
        "kicker": slide.kicker,
        "headline": slide.title,
        "footer": brand,
    }


def build(
    conn: Any,
    settings: Settings,
    *,
    brief_id: str,
    out_dir: Path | str,
    url: str = "",
    limit: int = DEFAULT_SLIDE_LIMIT,
    template_name: str = DEFAULT_CARD_TEMPLATE,
    palette: str = templates.DEFAULT_PALETTE,
    brand: str = templates.WORDMARK,
    render_svg: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Make the deck: slides, one PNG each through the graphics engine, and the PDF.

    ``render_svg`` is the seam :mod:`lexbrief.creative.render` is reached through, because a browser
    launch cannot happen in a test and must not happen at all when the machine is short on memory.
    A slide whose render fails — deferred for RAM, no Chromium, a refused write — is drawn as text and
    says so in its ``notes``; the deck still closes, because a text page the owner can read beats a
    missing file, and the manifest records which pages came from where.
    """
    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    slides_dir = directory / "slides"
    slides = deck(conn, brief_id, limit=limit, url=url)
    try:
        piece = values_for_item(conn, brief_id=brief_id)
    except StudioError:
        piece = {}
    shot = render_svg or rendering.render_svg
    made = 0
    engine = ""
    for slide in slides:
        values = _values_for(slide, piece, brand)
        try:
            card = templates.card(
                values, template_name=template_name, palette=palette, brand=brand
            )
        except templates.TemplateError as exc:
            slide.notes.append(f"the card template refused this slide: {exc}")
            continue
        slides_dir.mkdir(parents=True, exist_ok=True)
        destination = slides_dir / f"slide-{slide.index:02d}.png"
        outcome = shot(
            card.svg,
            destination,
            width=int(card.width),
            height=int(card.height),
            settings=settings,
        )
        status = getattr(outcome, "status", "") or str(outcome)
        slide.render_status = status
        if status == rendering.STATUS_READY and destination.is_file():
            slide.image = str(destination)
            slide.image_bytes = destination.stat().st_size
            facts = rendering.image_facts(destination)
            slide.image_size = (
                int(facts.get("width") or card.width),
                int(facts.get("height") or card.height),
            )
            made += 1
            engine = engine or str(getattr(outcome, "engine", "") or "")
        else:
            detail = str(getattr(outcome, "detail", "") or status)
            slide.notes.append(
                f"this page was drawn as text because the image render did not complete: {detail}"
            )
    report = write_pdf(slides, directory / "carousel.pdf", title=slides[0].title)
    (directory / "alt.txt").write_text(
        "\n".join(alt_lines(slides)) + "\n", encoding="utf-8"
    )
    summary = {
        "platform": PLATFORM,
        "brief_id": str(brief_id or ""),
        "pack_slug": pack_slug(str(brief_id or "")),
        "headline": clean_text(piece.get("headline"), 220),
        "slides": [slide.as_dict() for slide in slides],
        "pdf": report,
        "made_by": {
            "image_slides": made,
            "text_slides": len(slides) - made,
            "engine": engine or "pdf-text",
            "routes": dict(report.get("image_routes") or {}),
        },
        "alt_lines": len(slides),
        "created_at": now_iso(),
        "cost_inr": 0.0,
        "url_used": clean_text(url, 200),
    }
    write_json(directory / "slides.json", summary)
    return summary


# ------------------------------------------------------------------------------- reporting

def render_markdown(data: Mapping[str, Any]) -> list[str]:
    """A deck described in the words its manifest holds, for a report or the panel."""
    payload = dict(data or {})
    pdf = dict(payload.get("pdf") or {})
    made = dict(payload.get("made_by") or {})
    lines = [
        f"**linkedin deck** — {int(pdf.get('pages') or 0)} page(s),"
        f" {int(pdf.get('bytes') or 0)} bytes",
        f"- made by: {made.get('engine') or '—'} · {made.get('image_slides', 0)} image page(s),"
        f" {made.get('text_slides', 0)} text page(s)",
        f"- font: {pdf.get('font') or '—'}"
        + (" (embedded)" if pdf.get("embedded_font") else " (PDF base-14, not embedded)"),
        f"- file: {pdf.get('path') or '—'}",
        f"- read back: {'verified' if pdf.get('validated') else 'not verified'}"
        + (f" — {pdf.get('validation')}" if pdf.get("validation") else ""),
    ]
    if pdf.get("seconds") is not None:
        lines.append(f"- assembled in {pdf['seconds']} s on this machine")
    routes = made.get("routes") or {}
    if routes:
        lines.append(
            "- embedded images: "
            + ", ".join(f"{count} via {route}" for route, count in sorted(routes.items()))
        )
    for slide in payload.get("slides") or []:
        entry = dict(slide or {})
        lines.append(
            f"- page {entry.get('index')} · {entry.get('kind')} · {entry.get('made_by')}"
            f" · {clean_text(entry.get('title'), 70) or '—'}"
        )
        for note in entry.get("notes") or []:
            lines.append(f"    · {note}")
    for note in pdf.get("notes") or []:
        lines.append(f"- text layout: {note}")
    if not payload.get("url_used"):
        lines.append(
            "- the closing page carries no link: no public origin is configured for this install"
        )
    lines.append("- alt text: alt.txt in the same folder")
    lines.append("- cost: 0.00 INR")
    return lines


def deck_for(piece: pieces.Piece) -> str:
    """The one-line reason a deck is worth building for this piece, or why it is not."""
    if not piece.shipable:
        return "the owner has not approved this brief, so there is nothing to package"
    if not clean_text(piece.title, 0):
        return "the stored brief has no headline, so a deck would have nothing to say"
    return f"one page per stored key point of {clean_text(piece.title, 80)}"
